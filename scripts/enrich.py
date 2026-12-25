#!/usr/bin/env python3
"""korea-benefits 데이터 보강 스크립트

dist/data/*.json 의 각 혜택 항목에 아래 3개 필드를 채워 넣는다.
  - supportType : 지원유형 뱃지용 ('현금지급' / '감면·할인' / '이용권·바우처' / '현물지원' /
                   '융자·보증' / '교육·훈련' / '서비스·상담')
  - updatedAt   : 등록·수정일 'YYYY-MM-DD' (없으면 null) — '최근 등록·수정 혜택' 정렬용
  - targets     : 대상별 필터 태그 배열
                   ('청년','어르신','임신·육아','소상공인','저소득','다자녀·한부모','장애인')
  - contactTel  : 문의처 문자열에서 대표 전화번호 하나로 정리

근거 데이터(1차 원문)
  - assets/gov24_all.json        : 지원유형 / 수정일시 / 사용자구분
  - assets/bokjiro_national.json : srvPvsnNm / svcfrstRegTs / lifeArray
  - assets/bokjiro_local.json    : srvPvsnNm / lastModYmd / lifeNmArray
  - assets/bizinfo.json          : updtPnttm / creatPnttm / trgetNm

사용법
  python3 scripts/enrich.py                 # 기본: ../../assets
  python3 scripts/enrich.py --assets /path  # 다른 경로의 원문 사용
"""
import argparse
import json
import os
import re

TYPE_MAP = {
    # gov24 지원유형
    '현금': '현금지급',
    '현금(보험)': '현금지급',
    '현금(장학금)': '현금지급',
    '현금(감면)': '감면·할인',
    '현금(융자)': '융자·보증',
    '현물': '현물지원',
    '이용권': '이용권·바우처',
    '시설이용': '서비스·상담',
    '서비스(의료)': '서비스·상담',
    '서비스(돌봄)': '서비스·상담',
    '서비스(일자리)': '서비스·상담',
    '의료지원': '서비스·상담',
    '상담/법률지원': '서비스·상담',
    '문화/여가지원': '이용권·바우처',
    '기타(상담)': '서비스·상담',
    '기타(교육)': '교육·훈련',
    '기술지원': '서비스·상담',
    '기타': '서비스·상담',
    # 복지로 서비스 제공 유형
    '현금지급': '현금지급',
    '지역화폐': '현금지급',
    '현물지급': '현물지원',
    '현물대여': '현물지원',
    '전자바우처(바우처)': '이용권·바우처',
    '실물바우처': '이용권·바우처',
    '감면': '감면·할인',
    '현금대여(융자)': '융자·보증',
    '프로그램/서비스(서비스)': '서비스·상담',
    '시설입소': '서비스·상담',
    '자원봉사': '서비스·상담',
}

TARGET_CODES = ['청년', '어르신', '임신·육아', '소상공인', '저소득', '다자녀·한부모', '장애인']

TARGET_RULES = [
    ('청년', re.compile(r'청년|만\s*1[89]\s*[~\-]\s*3[0-9]|만\s*2[0-9]\s*[~\-]\s*3[0-9]')),
    ('어르신', re.compile(r'어르신|노인|고령|경로당|만\s*(6[0-9]|7[0-9]|8[0-9])\s*세\s*이상')),
    ('임신·육아', re.compile(r'임신|출산|육아|보육|영유아|신생아|산모|난임|양육|아동수당')),
    ('소상공인', re.compile(r'소상공인|자영업|소기업|골목상권|전통시장')),
    ('저소득', re.compile(r'저소득|기초생활|수급자|차상위|중위소득|긴급복지')),
    ('다자녀·한부모', re.compile(r'다자녀|한부모|미혼모|미혼부|셋째|3자녀|세\s*자녀')),
    ('장애인', re.compile(r'장애인|장애아|중증장애|발달장애')),
]

LIFE_MAP = {
    '청년': '청년',
    '노년': '어르신',
    '임신 · 출산': '임신·육아',
    '임신·출산': '임신·육아',
    '영유아': '임신·육아',
    '아동': '임신·육아',
}


def load_sources(assets_dir):
    def load(name):
        path = os.path.join(assets_dir, name)
        with open(path, encoding='utf-8') as f:
            return json.load(f)

    gov = {i['서비스ID']: i for i in load('gov24_all.json')}
    bnat = {i['servId']: i for i in load('bokjiro_national.json')}
    bloc = {i['servId']: i for i in load('bokjiro_local.json')}
    biz = {i['pblancId']: i for i in load('bizinfo.json')}
    return gov, bnat, bloc, biz


def to_date(value):
    if not value:
        return None
    m = re.match(r'(\d{4})[-.]?(\d{2})[-.]?(\d{2})', str(value).strip())
    if not m:
        return None
    y, mo, d = m.groups()
    if not (2000 <= int(y) <= 2030 and 1 <= int(mo) <= 12 and 1 <= int(d) <= 31):
        return None
    return f'{y}-{mo}-{d}'


def raw_type(item, gov, bnat, bloc, biz):
    sid = item['id']
    if sid in gov and gov[sid].get('지원유형'):
        return gov[sid]['지원유형'].split('||')[0].strip()
    for src in (bloc, bnat):
        if sid in src and src[sid].get('srvPvsnNm'):
            return src[sid]['srvPvsnNm'].split(',')[0].strip()
    return None


def support_type(item, gov, bnat, bloc, biz):
    raw = raw_type(item, gov, bnat, bloc, biz)
    title = item.get('title') or ''
    # 제목이 '감면·면제·할인'이면 원문 분류(문화/여가 등)와 무관하게 감면으로 표기
    if re.search(r'감면|경감|면제|할인', title):
        return '감면·할인'
    if raw and raw in TYPE_MAP:
        return TYPE_MAP[raw]
    text = ' '.join([title, item.get('amountDetail') or '', item.get('whoShort') or ''])
    if re.search(r'융자|보증|대출', text):
        return '융자·보증'
    if re.search(r'감면|경감|면제|할인', text):
        return '감면·할인'
    if re.search(r'바우처|이용권|쿠폰|상품권', text):
        return '이용권·바우처'
    if re.search(r'물품|현물|지급품|키트|꾸러미', text):
        return '현물지원'
    if re.search(r'상담|교육|프로그램|서비스', text):
        return '서비스·상담'
    return '현금지급'


def updated_at(item, gov, bnat, bloc, biz):
    sid = item['id']
    if sid in gov:
        return to_date(gov[sid].get('수정일시'))
    if sid in bloc:
        return to_date(bloc[sid].get('lastModYmd'))
    if sid in bnat:
        return to_date(bnat[sid].get('svcfrstRegTs'))
    if sid in biz:
        return to_date(biz[sid].get('updtPnttm') or biz[sid].get('creatPnttm'))
    return None


def clean_tel(raw):
    """문의처 문자열에서 대표 전화번호 하나만 뽑는다(2026-12-14 라이브 정리 기준과 동일)."""
    s = raw or ''
    # 055-211-5245, 02-1234-5678, 1588-0000 같은 전체 번호를 우선
    m = re.search(r'(0\d{1,2}[-\s]\d{3,4}[-\s]\d{4}|1\d{3}[-\s]\d{4})', s)
    if m:
        return m.group(1).replace(' ', '-')
    # 그다음 110, 129, 1350 같은 대표번호
    m2 = re.search(r'\b(1[0-9]{2,3})\b', s)
    if m2:
        return m2.group(1)
    return '110'


def targets(item, gov, bnat, bloc, biz):
    sid = item['id']
    tags = set()
    for src in (bloc, bnat):
        if sid not in src:
            continue
        raw = src[sid].get('lifeNmArray') or src[sid].get('lifeArray') or ''
        for part in raw.split(','):
            code = LIFE_MAP.get(part.strip())
            if code:
                tags.add(code)
    if sid in biz and biz[sid].get('trgetNm') == '소상공인':
        tags.add('소상공인')
    if sid in gov and '소상공인' in (gov[sid].get('사용자구분') or ''):
        tags.add('소상공인')

    text = ' '.join([
        item.get('title') or '',
        item.get('whoShort') or '',
        item.get('fullTarget') or '',
        item.get('ageLabel') or '',
    ])
    for code, rx in TARGET_RULES:
        if rx.search(text):
            tags.add(code)
    return [c for c in TARGET_CODES if c in tags]


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    default_assets = os.path.join(os.path.dirname(os.path.dirname(here)), 'assets')
    ap = argparse.ArgumentParser()
    ap.add_argument('--assets', default=default_assets)
    ap.add_argument('--data', default=os.path.join(os.path.dirname(here), 'dist', 'data'))
    args = ap.parse_args()

    gov, bnat, bloc, biz = load_sources(args.assets)

    files = sorted(f for f in os.listdir(args.data) if f.endswith('.json') and f != 'meta.json')
    total = 0
    for name in files:
        path = os.path.join(args.data, name)
        with open(path, encoding='utf-8') as f:
            items = json.load(f)
        for item in items:
            item['supportType'] = support_type(item, gov, bnat, bloc, biz)
            item['updatedAt'] = updated_at(item, gov, bnat, bloc, biz)
            item['targets'] = targets(item, gov, bnat, bloc, biz)
            item['contactTel'] = clean_tel(item.get('contactTel'))
            total += 1
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False)
        print(f'{name}: {len(items)}건 보강')

    print(f'완료: 총 {total}건')


if __name__ == '__main__':
    main()
