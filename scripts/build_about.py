#!/usr/bin/env python3
"""korea-benefits 소개페이지(/about) 생성 스크립트

dist/data/*.json (사이트가 실제로 서빙하는 데이터)을 읽어
scripts/about.template.html 의 자리표시자를 실제 값으로 채워 dist/about.html 을 만든다.
→ 건수·출처·기관명이 모두 '실데이터'에서 자동 계산되므로, 새 출처를 통합하면
   build_data.py 로 데이터만 다시 만들고 이 스크립트를 다시 돌리면 숫자가 맞춰진다.

사용법
  python3 scripts/build_about.py
"""
import json
import os
import re
from datetime import datetime

# 출처 라벨 → (기관명, 데이터명, 링크)
SOURCE_META = {
    '보조금24': ('행정안전부', '대한민국 공공서비스(혜택) 정보', 'https://www.gov.kr/'),
    '복지로': ('보건복지부·한국사회보장정보원', '복지로 중앙부처·지자체 복지서비스', 'https://www.bokjiro.go.kr/'),
    '기업마당': ('중소벤처기업부', '기업마당 지원사업 공고', 'https://www.bizinfo.go.kr/'),
    '온통청년': ('고용노동부·한국고용정보원', '온통청년 청년정책', 'https://www.youthcenter.go.kr/'),
    'K-Startup': ('중소벤처기업부·창업진흥원', 'K-Startup 사업공고', 'https://www.k-startup.go.kr/'),
    '마이홈': ('국토교통부', '마이홈포털 공공주택 모집공고', 'https://www.myhome.go.kr/'),
    '장학재단': ('교육부·한국장학재단', '학자금지원정보(대학생)', 'https://www.kosaf.go.kr/'),
    '소상공인': ('중소벤처기업부·소상공인시장진흥공단', '외부지원사업공고', 'https://www.sbiz.or.kr/'),
}

TARGET_LABELS = {
    '청년': '청년',
    '어르신': '어르신',
    '임신·육아': '임신·육아',
    '소상공인': '소상공인',
    '저소득': '저소득',
    '다자녀·한부모': '다자녀·한부모',
    '장애인': '장애인',
}
TARGET_ORDER = list(TARGET_LABELS.keys())

SIDO_TOTAL = 17  # 전국 시·도 수(세종 포함) — meta 의 지역 수와 함께 검증

# meta 지역 id → 실제 시·도 (광주·전남은 사이트에서 한 그룹으로 묶여 있음)
SIDO_BY_REGION = {
    'seoul': ['서울'], 'busan': ['부산'], 'daegu': ['대구'], 'incheon': ['인천'],
    'gwangju': ['광주', '전남'], 'daejeon': ['대전'], 'ulsan': ['울산'], 'sejong': ['세종'],
    'gyeonggi': ['경기'], 'gangwon': ['강원'], 'chungbuk': ['충북'], 'chungnam': ['충남'],
    'jeonbuk': ['전북'], 'gyeongbuk': ['경북'], 'gyeongnam': ['경남'], 'jeju': ['제주'],
}


def load_all(data_dir):
    items = []
    for name in sorted(os.listdir(data_dir)):
        if not name.endswith('.json') or name == 'meta.json':
            continue
        with open(os.path.join(data_dir, name), encoding='utf-8') as f:
            items.extend(json.load(f))
    return items


def fmt(n):
    return f'{n:,}'


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    data_dir = os.path.join(root, 'dist', 'data')
    tpl_path = os.path.join(here, 'about.template.html')
    out_path = os.path.join(root, 'dist', 'about.html')

    items = load_all(data_dir)
    with open(os.path.join(data_dir, 'meta.json'), encoding='utf-8') as f:
        meta = json.load(f)

    total = len(items)

    # 출처별 건수
    src_counts = {}
    for it in items:
        label = it.get('sourceLabel') or '기타'
        src_counts[label] = src_counts.get(label, 0) + 1
    src_counts = {k: v for k, v in sorted(src_counts.items(), key=lambda kv: -kv[1]) if v}

    # 지역 커버리지
    regions = [r for r in meta.get('regions', []) if r.get('id') != 'all']
    sido = set()
    for r in regions:
        sido.update(SIDO_BY_REGION.get(r.get('id'), []))
    region_count = len(sido) if sido else SIDO_TOTAL
    sigungu = set()
    for r in regions:
        for s in r.get('sigungus', []):
            name = (s.get('name') or '').strip()
            if name and name not in ('-', '공통', '도/광역 공통'):
                sigungu.add((r.get('id'), name))

    # 대상 태그 집계 (태그가 있는 항목만)
    target_counts = {}
    for it in items:
        for t in it.get('targets') or []:
            target_counts[t] = target_counts.get(t, 0) + 1
    target_list = ' · '.join(t for t in TARGET_ORDER if target_counts.get(t))
    if not target_list:
        target_list = '청년 · 어르신 · 임신·육아 · 소상공인 · 저소득 · 다자녀·한부모 · 장애인'

    # 갱신 시각
    updated = (meta.get('updatedAt') or '').strip()
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})[ T]?(\d{2})?:?(\d{2})?', updated or datetime.now().strftime('%Y-%m-%d %H:%M'))
    if m:
        y, mo, d, hh, mi = m.groups()
        updated_date = f'{y}.{mo}.{d}'
        updated_dt = f'{y}-{mo}-{d} {hh or "05"}:{mi or "00"}'
    else:
        updated_date = updated_dt = updated

    # 출처 행 HTML
    rows = []
    for label, cnt in src_counts.items():
        org, ds, _link = SOURCE_META.get(label, (label, '공공데이터', 'https://www.data.go.kr/'))
        rows.append(
            '        <div class="src-row">'
            f'<span class="src-badge">🏛️ {label}</span>'
            f'<span class="src-name">{org} · {ds}</span>'
            f'<span class="src-count">{fmt(cnt)}<small>건</small></span>'
            '</div>'
        )

    # 기관 목록 HTML (실제 연동된 출처만, 중복 기관은 묶음)
    inst_rows = []
    seen_org = set()
    for label in src_counts:
        org, ds, link = SOURCE_META.get(label, (label, '공공데이터', 'https://www.data.go.kr/'))
        if org in seen_org:
            continue
        seen_org.add(org)
        inst_rows.append(
            f'        <a class="inst" href="{link}" target="_blank" rel="noopener">'
            '<span class="dot"></span>'
            '<span class="inst-txt">'
            f'<span class="inst-org">{org}</span>'
            f'<span class="inst-ds">{ds} · {label}</span>'
            '</span>'
            '<span class="go">↗</span>'
            '</a>'
        )
    inst_rows.append(
        '        <a class="inst" href="https://www.data.go.kr/" target="_blank" rel="noopener">'
        '<span class="dot"></span>'
        '<span class="inst-txt">'
        '<span class="inst-org">공공데이터포털</span>'
        '<span class="inst-ds">data.go.kr · 공공데이터 개방 포털</span>'
        '</span>'
        '<span class="go">↗</span>'
        '</a>'
    )

    with open(tpl_path, encoding='utf-8') as f:
        html = f.read()

    repl = {
        '{{TOTAL}}': fmt(total),
        '{{REGION_COUNT}}': str(region_count),
        '{{SIGUNGU_COUNT}}': fmt(len(sigungu)),
        '{{SOURCE_COUNT}}': str(len(src_counts)),
        '{{UPDATED_DATE}}': updated_date,
        '{{UPDATED_DATETIME}}': updated_dt,
        '{{TARGET_LIST}}': target_list,
        '{{SOURCE_ROWS}}': '\n'.join(rows),
        '{{INSTITUTIONS}}': '\n'.join(inst_rows),
    }
    for k, v in repl.items():
        html = html.replace(k, v)

    left = re.findall(r'\{\{[A-Z_]+\}\}', html)
    if left:
        raise SystemExit(f'치환되지 않은 자리표시자: {sorted(set(left))}')

    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(html)

    print(f'dist/about.html 생성 완료')
    print(f'  총 {fmt(total)}건 / 출처 {len(src_counts)}종 / 시·도 {region_count}개 / 시·군·구 {len(sigungu)}곳')
    for label, cnt in src_counts.items():
        print(f'  - {label}: {fmt(cnt)}건')
    print(f'  갱신: {updated_dt}')


if __name__ == '__main__':
    main()
