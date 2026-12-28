#!/usr/bin/env python3
"""4대 공식 공공데이터 API 원문 수집 스크립트

환경변수 DATA_GO_KR_API_KEY (공공데이터포털 일반 인증키) 하나로
아래 4개 출처(총 6개 엔드포인트)를 전부 내려받는다.

  1. 보조금24 (행정안전부, odcloud)  serviceList / serviceDetail / supportConditions
  2. 복지로 지자체복지서비스         apis.data.go.kr B554287 LocalGovernmentWelfareInformations
  3. 복지로 중앙부처복지서비스       apis.data.go.kr B554287 NationalWelfareInformationsV001
  4. 기업마당 지원사업 공고          apis.data.go.kr 1421000 bizinfo/pblancBsnsService

출력 (--out 디렉터리)
  gov24_all.json         보조금24 목록
  gov24_detail.json      보조금24 상세 (구비서류·온라인신청URL 등)
  gov24_conditions.json  보조금24 지원조건 (연령 등)
  bokjiro_local.json     복지로 지자체 복지서비스
  bokjiro_national.json  복지로 중앙부처 복지서비스
  bizinfo.json           기업마당 지원사업 공고

인증키는 요청 URL에만 쓰며 화면·파일에 출력하지 않는다.

타임아웃 안전 폴백
  4/6 복지로 지자체복지서비스만 예외(타임아웃 등)로 실패해도 수집 전체를 중단하지 않는다.
  실패하면 경고를 남기고 bokjiro_local.json 을 저장하지 않은 채 5/6·6/6 을 계속 수집하며,
  fetch_all 은 (건수 dict, 실패 dict) 를 돌려준다. 나머지 5개 엔드포인트는 기존처럼
  예외를 그대로 올린다.

사용법
  DATA_GO_KR_API_KEY=... python3 scripts/fetch_sources.py --out build/raw
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

USER_AGENT = 'korea-benefits-updater/1.0'
RETRIES = 5
TIMEOUT = 90


def _clean(msg, key):
    """오류 문구에 인증키가 섞여 나오지 않도록 가린다."""
    text = str(msg)
    for token in (key, urllib.parse.quote(key, safe=''), urllib.parse.quote(key)):
        if token:
            text = text.replace(token, '***')
    return text


def _get(url, key, timeout=TIMEOUT):
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return res.read()
        except Exception as exc:  # noqa: BLE001 - 실패 사유를 남기고 재시도
            last = exc
            print(f'  ! 요청 실패 ({attempt}/{RETRIES}): {type(exc).__name__}: {_clean(exc, key)[:160]}', flush=True)
            if attempt < RETRIES:
                time.sleep(2 * attempt)
    raise RuntimeError(f'요청이 {RETRIES}회 모두 실패했습니다: {type(last).__name__}: {_clean(last, key)[:200]}')


def fetch_odcloud(endpoint, key, per_page=1000, max_pages=80):
    """보조금24 odcloud 엔드포인트 페이지네이션 수집."""
    rows = []
    total = 0
    page = 1
    while page <= max_pages:
        url = (
            f'https://api.odcloud.kr/api/gov24/v3/{endpoint}'
            f'?page={page}&perPage={per_page}&serviceKey={urllib.parse.quote(key)}'
        )
        raw = _get(url, key)
        res = json.loads(raw.decode('utf-8'))
        data = res.get('data') or []
        total = int(res.get('totalCount') or total or 0)
        if not data:
            break
        rows.extend(data)
        print(f'  [gov24/{endpoint}] page {page}: +{len(data)} ({len(rows):,}/{total:,})', flush=True)
        if total and len(rows) >= total:
            break
        page += 1
        time.sleep(0.2)
    if total and len(rows) < total:
        print(f'  ! [gov24/{endpoint}] 경고: 전체 {total:,}건 중 {len(rows):,}건만 받음', flush=True)
    return rows


def _fetch_xml_list(url_builder, key, per_page, max_pages, row_tag, label):
    """XML 목록 API 페이지네이션 수집 (복지로 2종)."""
    items = []
    total = 0
    page = 1
    while page <= max_pages:
        url = url_builder(page, per_page)
        text = _get(url, key).decode('utf-8', errors='replace')
        root = ET.fromstring(text)
        total = int(root.findtext('totalCount') or 0)
        code = (root.findtext('resultCode') or '0').strip()
        if code not in ('0', ''):
            raise RuntimeError(f'[{label}] API 오류 resultCode={code} {root.findtext("resultMessage") or ""}'.strip())
        rows = root.findall(row_tag)
        if not rows:
            break
        for row in rows:
            items.append({child.tag: (child.text or '').strip() for child in row})
        print(f'  [{label}] page {page}: +{len(rows)} ({len(items):,}/{total:,})', flush=True)
        if len(items) >= total:
            break
        page += 1
        time.sleep(0.15)
    if total and len(items) < total:
        print(f'  ! [{label}] 경고: 전체 {total:,}건 중 {len(items):,}건만 받음', flush=True)
    return items


def fetch_bokjiro_local(key, per_page=500, max_pages=80):
    enc = urllib.parse.quote(key, safe='')

    def url(page, rows):
        return (
            'https://apis.data.go.kr/B554287/LocalGovernmentWelfareInformations/LcgvWelfarelist'
            f'?serviceKey={enc}&numOfRows={rows}&pageNo={page}'
        )

    return _fetch_xml_list(url, key, per_page, max_pages, 'servList', 'bokjiro_local')


def fetch_bokjiro_national(key, per_page=500, max_pages=20):
    enc = urllib.parse.quote(key, safe='')

    def url(page, rows):
        return (
            'https://apis.data.go.kr/B554287/NationalWelfareInformationsV001/NationalWelfarelistV001'
            f'?serviceKey={enc}&callTp=L&pageNo={page}&numOfRows={rows}&srchKeyCode=003'
        )

    return _fetch_xml_list(url, key, per_page, max_pages, 'servList', 'bokjiro_national')


def fetch_bizinfo(key, per_page=500, max_pages=40):
    enc = urllib.parse.quote(key, safe='')
    items = []
    total = 0
    page = 1
    while page <= max_pages:
        url = (
            'https://apis.data.go.kr/1421000/bizinfo/pblancBsnsService'
            f'?serviceKey={enc}&numOfRows={per_page}&pageNo={page}'
        )
        text = _get(url, key).decode('utf-8', errors='replace')
        root = ET.fromstring(text)
        total = int(root.findtext('.//totalCount') or 0)
        code = (root.findtext('.//resultCode') or '00').strip()
        if code not in ('00', '0', ''):
            raise RuntimeError(f'[bizinfo] API 오류 resultCode={code} {root.findtext(".//resultMsg") or ""}'.strip())
        rows = root.findall('.//item')
        if not rows:
            break
        for row in rows:
            items.append({child.tag: (child.text or '').strip() for child in row})
        print(f'  [bizinfo] page {page}: +{len(rows)} ({len(items):,}/{total:,})', flush=True)
        if total and len(items) >= total:
            break
        if total == 0 and len(rows) < per_page:
            break
        page += 1
        time.sleep(0.15)
    return items


def _save(out_dir, name, payload):
    path = os.path.join(out_dir, name)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False)
    return path


def fetch_all(out_dir, key=None):
    """4대 출처를 모두 수집해 out_dir 에 저장하고, (건수 dict, 실패 dict) 를 돌려준다.

    4/6 복지로 지자체복지서비스만 예외를 삼키고 failed['bokjiro_local'] 에 오류 요약을 담는다.
    (호출자 update_benefits.py 가 직전 데이터로 폴백한다.)
    """
    key = (key or os.environ.get('DATA_GO_KR_API_KEY') or '').strip()
    if not key:
        raise SystemExit('DATA_GO_KR_API_KEY 환경변수가 비어 있습니다. (GitHub Actions: Repository secret 등록 필요)')
    os.makedirs(out_dir, exist_ok=True)
    failed = {}

    print('1/6 보조금24 serviceList 수집', flush=True)
    gov24_all = fetch_odcloud('serviceList', key)
    _save(out_dir, 'gov24_all.json', gov24_all)

    print('2/6 보조금24 serviceDetail 수집', flush=True)
    gov24_detail = fetch_odcloud('serviceDetail', key)
    _save(out_dir, 'gov24_detail.json', gov24_detail)

    print('3/6 보조금24 supportConditions 수집', flush=True)
    gov24_conditions = fetch_odcloud('supportConditions', key)
    _save(out_dir, 'gov24_conditions.json', gov24_conditions)

    print('4/6 복지로 지자체복지서비스 수집', flush=True)
    bokjiro_local = []
    try:
        bokjiro_local = fetch_bokjiro_local(key)
        _save(out_dir, 'bokjiro_local.json', bokjiro_local)
    except Exception as exc:  # noqa: BLE001 - 4/6 전용 타임아웃 안전 폴백
        failed['bokjiro_local'] = f'{type(exc).__name__}: {_clean(exc, key)[:200]}'
        print(f'  ! [경고] 복지로 지자체복지서비스(4/6) 수집 실패: {failed["bokjiro_local"]}', flush=True)
        print('  ! [경고] bokjiro_local.json 은 저장하지 않고 5/6·6/6 수집을 계속합니다.', flush=True)

    print('5/6 복지로 중앙부처복지서비스 수집', flush=True)
    bokjiro_national = fetch_bokjiro_national(key)
    _save(out_dir, 'bokjiro_national.json', bokjiro_national)

    print('6/6 기업마당 지원사업 공고 수집', flush=True)
    bizinfo = fetch_bizinfo(key)
    _save(out_dir, 'bizinfo.json', bizinfo)

    counts = {
        'gov24_all': len(gov24_all),
        'gov24_detail': len(gov24_detail),
        'gov24_conditions': len(gov24_conditions),
        'bokjiro_local': len(bokjiro_local),
        'bokjiro_national': len(bokjiro_national),
        'bizinfo': len(bizinfo),
    }
    label = '수집 완료(4/6 실패)' if failed else '수집 완료'
    print(label + ': ' + ', '.join(f'{k} {v:,}' for k, v in counts.items()), flush=True)
    return counts, failed


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    ap = argparse.ArgumentParser(description='4대 공식 API 원문 수집')
    ap.add_argument('--out', default=os.path.join(root, 'build', 'raw'), help='원문 JSON 저장 폴더')
    args = ap.parse_args()
    try:
        _counts, failed = fetch_all(args.out)
    except Exception as exc:  # noqa: BLE001
        print(f'수집 실패: {_clean(exc, os.environ.get("DATA_GO_KR_API_KEY", ""))}', file=sys.stderr)
        sys.exit(1)
    if failed:
        print('일부 원문 수집 실패: ' + ', '.join(failed), file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
