#!/usr/bin/env python3
"""korea-benefits 일일 자동 갱신 파이프라인 (GitHub Actions 04:37·07:23 KST 실행용)

  1) 4대 공식 API 원문 수집 (보조금24 3종 · 복지로 2종 · 기업마당)
  2) 보조금24 정제 → 4대 출처 통합 마스터 병합
  3) 안전장치: 원문/통합 건수가 기준 미만이거나 전일 대비 급감하면
     dist/data 를 건드리지 않고 실패 종료
  3-1) 타임아웃 안전 폴백: 복지로 지자체복지서비스(4/6) 수집만 예외(타임아웃 등)로
     실패하면 중단하지 않고, 직전 dist/data 의 복지로 지자체 항목을 원문으로 역변환해
     그대로 유지한다(경고 로그 + meta.json warnings). 직전 데이터가 0건이거나 복원 불가면
     기존처럼 실패 종료.
  4) 임시 폴더에서 build_data.py → enrich.py 로 빌드 후 dist/data 교체
  5) build_about.py 로 /about 갱신

환경변수
  DATA_GO_KR_API_KEY  공공데이터포털 일반 인증키 (GitHub Actions secret)

사용법
  python3 scripts/update_benefits.py                # 수집부터 전체 실행
  python3 scripts/update_benefits.py --skip-fetch   # 이미 받아 둔 build/raw 재사용
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import fetch_sources  # noqa: E402
import merge_all_sources  # noqa: E402

KST = timezone(timedelta(hours=9))

# --- 안전장치 기준 -----------------------------------------------------------
# 원문 최소 건수 (2026-12-26 기준 실제: gov24 10,850 / 지자체 4,838 / 중앙 461 / 기업마당 1,044)
MIN_RAW = {
    'gov24_all': 8000,
    'gov24_detail': 8000,
    'gov24_conditions': 8000,
    'bokjiro_local': 3000,
    'bokjiro_national': 300,
    'bizinfo': 400,
}
# 통합 마스터 최소 건수 (2026-12-14 기준 16,671건 → 05시 자동 갱신 시에도 비슷한 규모 유지)
MIN_MERGED_TOTAL = 5000
MIN_MERGED_SOURCE = {'보조금24': 8000, '복지로': 2500, '기업마당': 200}
# 전일(기존 라이브) 대비 이 비율 미만으로 급감하면 덮어쓰지 않는다
MAX_DROP_RATIO = 0.7

# 복지로 지자체복지서비스(bokjiro_local) 타임아웃 안전 폴백용 역변환 상수
BOKJIRO_LOCAL = 'bokjiro_local'
# merge_all_sources.py 가 복지로 지자체 항목의 fullCriteria 를 만드는 표식
# (중앙부처 항목은 '생애주기: … / 주제: …' 라 구분된다)
BOKJIRO_LOCAL_CRITERIA_MARK = '/ 관심주제: '
BOKJIRO_LOCAL_DEFAULT_LINK = 'https://www.bokjiro.go.kr/'


def _local_from_dist_item(item):
    """dist/data 의 복지로 지자체 항목 1건 → bokjiro_local 원문 형식 1건으로 역변환."""
    if item.get('sourceLabel') != '복지로':
        return None
    criteria = item.get('fullCriteria') or ''
    if BOKJIRO_LOCAL_CRITERIA_MARK not in criteria:
        return None
    serv_id = str(item.get('id') or '').strip()
    title = str(item.get('title') or '').strip()
    if not serv_id or not title:
        return None

    rid = str(item.get('regionId') or 'all').strip()
    sgg = str(item.get('sigungu') or '').strip()
    region_label = str(item.get('regionLabel') or '').strip()
    if sgg and sgg != '도/광역 공통':
        suffix = ' ' + sgg
        ctpv = region_label[:-len(suffix)] if region_label.endswith(suffix) else region_label
    else:
        ctpv = region_label
        sgg = ''
    if not ctpv or merge_all_sources.PROV_MAP.get(ctpv, 'all') != rid:
        # regionLabel 이 없거나 어긋나면 regionId 로 시·도명을 되찾는다. 알 수 없으면 제외.
        ctpv = next((name for name, code in merge_all_sources.PROV_MAP.items() if code == rid), '')
        if not ctpv:
            return None

    life = str(item.get('fullTarget') or '').strip()
    if life == '해당 지자체 거주 대상자':
        life = ''
    theme = criteria.split(BOKJIRO_LOCAL_CRITERIA_MARK, 1)[1].strip()
    if theme == '일반':
        theme = ''

    srv = ''
    who = item.get('whoList') or []
    if len(who) > 1:
        m = re.match(r'^지원유형: (.*) \(.*\)$', str(who[1] or ''))
        if m:
            srv = m.group(1).strip()
    if srv == '복지서비스':  # merge_all_sources 의 기본값
        srv = ''
    deadline = str(item.get('deadlineLabel') or '').strip()
    cycle = '' if deadline in ('', '상시신청') else deadline

    method = str(item.get('method') or '').strip()
    aply = '' if method in ('', '방문/온라인') else method
    link = str(item.get('applyUrl') or '').strip()
    if link == BOKJIRO_LOCAL_DEFAULT_LINK:
        link = ''
    dept = str(item.get('contactDept') or '').strip()
    if dept == f'{ctpv} {sgg or "도/광역 공통"} 복지담당'.strip():
        dept = ''
    updated = str(item.get('updatedAt') or '').strip()
    last_mod = updated.replace('-', '') if re.match(r'^\d{4}-\d{2}-\d{2}$', updated) else ''
    dgst = str(item.get('amountDetail') or item.get('fullSupport') or item.get('purpose') or '').strip()

    record = {
        'servId': serv_id,
        'servNm': title,
        'ctpvNm': ctpv,
        'sggNm': sgg,
        'servDgst': dgst,
        'srvPvsnNm': srv,
        'sprtCycNm': cycle,
        'lifeNmArray': life,
        'intrsThemaNmArray': theme,
        'aplyMtdNm': aply,
        'servDtlLink': link,
        'bizChrDeptNm': dept,
        'lastModYmd': last_mod,
    }
    # 원문 API 응답에서 값이 없는 필드는 아예 태그가 없다(merge_all_sources 는 키가 없을 때만
    # '전체'·'일반' 같은 기본값을 쓴다) → 빈 값은 키를 빼서 원문과 똑같이 맞춘다.
    return {k: v for k, v in record.items() if v or k in ('servId', 'servNm', 'ctpvNm')}


def restore_bokjiro_local(data_dir):
    """직전 dist/data 에서 복지로 지자체복지서비스 원문(bokjiro_local.json)을 역변환해 복원한다.

    dist/data 항목은 merge_all_sources.py 가 bokjiro_local 원문으로 만든 산출물이라
    필요한 원문 필드를 거꾸로 읽어낼 수 있다. 읽지 못한 파일·항목은 경고 후 건너뛰고,
    하나도 복원하지 못하면 빈 리스트를 돌려준다(호출자가 중단).
    """
    if not os.path.isdir(data_dir):
        return []
    records = []
    seen = set()
    for name in sorted(os.listdir(data_dir)):
        if not name.endswith('.json') or name == 'meta.json':
            continue
        try:
            with open(os.path.join(data_dir, name), encoding='utf-8') as f:
                items = json.load(f)
        except Exception as exc:  # noqa: BLE001
            print(f'! [경고] 직전 데이터 읽기 실패({name}): {exc}', flush=True)
            continue
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            rec = _local_from_dist_item(item)
            if rec and rec['servId'] not in seen:
                seen.add(rec['servId'])
                records.append(rec)
    return records


def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def fail(msg):
    print(f'[중단] {msg}', file=sys.stderr, flush=True)
    sys.exit(1)


def run(cmd):
    print('$ ' + ' '.join(os.path.basename(c) if i else c for i, c in enumerate(cmd)), flush=True)
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser(description='korea-benefits 일일 자동 갱신')
    ap.add_argument('--work', default=os.path.join(ROOT, 'build'), help='작업(임시) 폴더')
    ap.add_argument('--data', default=os.path.join(ROOT, 'dist', 'data'), help='사이트 데이터 폴더')
    ap.add_argument('--skip-fetch', action='store_true', help='이미 받아 둔 원문 재사용')
    args = ap.parse_args()

    key = (os.environ.get('DATA_GO_KR_API_KEY') or '').strip()
    if not key and not args.skip_fetch:
        fail('DATA_GO_KR_API_KEY 환경변수가 비어 있습니다. GitHub 저장소 Settings → Secrets and variables → Actions 에 '
             'DATA_GO_KR_API_KEY 시크릿을 등록해야 합니다.')

    work = args.work
    raw = os.path.join(work, 'raw')
    staging = os.path.join(work, 'out')
    os.makedirs(work, exist_ok=True)

    started = datetime.now(KST)
    print(f'== korea-benefits 자동 갱신 시작 {started:%Y-%m-%d %H:%M} KST ==', flush=True)

    # 0) 기존 라이브 데이터 상태 (급감 비교 기준)
    prev_total = 0
    meta_path = os.path.join(args.data, 'meta.json')
    if os.path.isfile(meta_path):
        try:
            prev_meta = read_json(meta_path)
            prev_total = int(prev_meta.get('totalCount') or 0)
            print(f'기존 데이터: {prev_total:,}건 / updatedAt {prev_meta.get("updatedAt")}', flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f'기존 meta.json 읽기 실패(무시): {exc}', flush=True)

    # 1) 원문 수집
    failed_sources = {}
    fallback_warnings = []
    if args.skip_fetch:
        print('원문 수집 건너뜀 (--skip-fetch)', flush=True)
        counts = {}
        for name in ('gov24_all', 'gov24_detail', 'gov24_conditions', 'bokjiro_local', 'bokjiro_national', 'bizinfo'):
            p = os.path.join(raw, f'{name}.json')
            if not os.path.isfile(p):
                fail(f'원문 파일이 없습니다: {p}')
            counts[name] = len(read_json(p))
    else:
        if os.path.isdir(raw):
            shutil.rmtree(raw)
        try:
            counts, failed_sources = fetch_sources.fetch_all(raw, key)
        except Exception as exc:  # noqa: BLE001
            fail(f'원문 수집 실패: {fetch_sources._clean(exc, key)[:300]}')

        # 1-1) 복지로 지자체복지서비스(4/6)만 예외로 실패 → 직전 dist/data 데이터로 안전 폴백
        if failed_sources.get(BOKJIRO_LOCAL):
            restored = restore_bokjiro_local(args.data)
            if not restored:
                fail('복지로 지자체복지서비스 수집 실패 + 직전 데이터가 0건이거나 복원 불가 → 중단')
            os.makedirs(raw, exist_ok=True)
            with open(os.path.join(raw, 'bokjiro_local.json'), 'w', encoding='utf-8') as f:
                json.dump(restored, f, ensure_ascii=False)
            counts[BOKJIRO_LOCAL] = len(restored)
            print(f'! [경고] 복지로 지자체복지서비스 수집 실패 → 직전 데이터 {len(restored):,}건 유지', flush=True)
            fallback_warnings.append(
                f'복지로 지자체복지서비스 수집 실패 → 직전 데이터 {len(restored):,}건 유지'
            )

    too_few = {k: counts.get(k, 0) for k, minimum in MIN_RAW.items() if counts.get(k, 0) < minimum}
    if too_few:
        fail('원문 건수가 안전기준 미만입니다: ' +
             ', '.join(f'{k} {v:,}건<{MIN_RAW[k]:,}' for k, v in too_few.items()))

    # 2) 보조금24 정제
    run([sys.executable, os.path.join(HERE, 'build_gov24_master.py'), '--raw', raw])

    # 3) 4대 출처 병합
    unified_path = os.path.join(work, 'unified_master.json')
    run([sys.executable, os.path.join(HERE, 'merge_all_sources.py'), '--raw', raw, '--out', unified_path])
    merged = read_json(unified_path)
    total = len(merged)
    by_src = Counter(it.get('sourceLabel') for it in merged)

    if total < MIN_MERGED_TOTAL:
        fail(f'통합 건수 {total:,}건이 최소 기준 {MIN_MERGED_TOTAL:,}건 미만입니다. dist/data 를 덮어쓰지 않았습니다.')
    for src, minimum in MIN_MERGED_SOURCE.items():
        if by_src.get(src, 0) < minimum:
            fail(f'출처 {src} {by_src.get(src, 0):,}건이 최소 기준 {minimum:,}건 미만입니다. dist/data 를 덮어쓰지 않았습니다.')
    if prev_total and total < prev_total * MAX_DROP_RATIO:
        fail(f'통합 건수가 기존 {prev_total:,}건 대비 {total:,}건({total / prev_total:.0%})으로 급감했습니다. '
             f'dist/data 를 덮어쓰지 않았습니다.')

    # 4) 임시 폴더에 빌드 (원본 dist/data 는 검증 통과 후에만 교체)
    if os.path.isdir(staging):
        shutil.rmtree(staging)
    os.makedirs(staging)
    run([sys.executable, os.path.join(HERE, 'build_data.py'), '--assets', work, '--data', staging])
    run([sys.executable, os.path.join(HERE, 'enrich.py'), '--assets', raw, '--data', staging])

    new_meta = read_json(os.path.join(staging, 'meta.json'))
    if int(new_meta.get('totalCount') or 0) != total:
        fail(f'빌드 결과 건수({new_meta.get("totalCount")})가 통합 건수({total:,})와 다릅니다.')
    if fallback_warnings:
        # index.html 은 meta.regions·meta.totalCount 만, build_about 은 regions·updatedAt 만 읽는다.
        # 추가 필드는 기존 UI 와 호환된다(정상 복구되면 build_data 가 다시 만들며 사라짐).
        new_meta['warnings'] = fallback_warnings
        with open(os.path.join(staging, 'meta.json'), 'w', encoding='utf-8') as f:
            json.dump(new_meta, f, ensure_ascii=False)

    # 5) dist/data 교체
    os.makedirs(args.data, exist_ok=True)
    replaced = 0
    for name in sorted(os.listdir(staging)):
        if name.endswith('.json'):
            shutil.copyfile(os.path.join(staging, name), os.path.join(args.data, name))
            replaced += 1
    print(f'dist/data 교체: {replaced}개 JSON', flush=True)

    # 6) /about 갱신
    run([sys.executable, os.path.join(HERE, 'build_about.py')])

    elapsed = (datetime.now(KST) - started).total_seconds()
    print('== 완료 ==', flush=True)
    print(f'  총 {total:,}건 (기존 {prev_total:,}건 → 변동 {total - prev_total:+,}건)', flush=True)
    print('  출처별: ' + ', '.join(f'{k} {v:,}' for k, v in sorted(by_src.items(), key=lambda kv: -kv[1])), flush=True)
    print(f'  updatedAt: {new_meta.get("updatedAt")} / 소요 {elapsed:.0f}초', flush=True)
    for warn in fallback_warnings:
        print(f'! [경고] {warn}', flush=True)


if __name__ == '__main__':
    main()
