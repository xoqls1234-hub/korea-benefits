#!/usr/bin/env python3
"""korea-benefits 데이터 빌드 스크립트

assets/unified_master.json (통합 마스터) → dist/data/*.json + meta.json 재생성.

  - all.json          : regionId == 'all' (전국 공통) 항목
  - <region>.json     : regionId == <region> 항목 (그 시·도 자체 사업)
  - meta.json         : 지역 목록·건수·시군구 분포·총건수·갱신시각

사용법
  python3 scripts/build_data.py            # 빌드
  python3 scripts/build_data.py --assets /path/to/assets
빌드 후에는 반드시 python3 scripts/enrich.py 로 supportType/updatedAt/targets 를 채운다.
"""
import argparse
import json
import os
from datetime import datetime, timedelta, timezone

# 시·도 표시 순서/이름 (사이트 기존 순서 유지)
REGION_ORDER = [
    ('gyeongnam', '경남', '경상남도'),
    ('seoul', '서울', '서울특별시'),
    ('gyeonggi', '경기', '경기도'),
    ('busan', '부산', '부산광역시'),
    ('daegu', '대구', '대구광역시'),
    ('incheon', '인천', '인천광역시'),
    ('gyeongbuk', '경북', '경상북도'),
    ('chungnam', '충남', '충청남도'),
    ('jeonbuk', '전북', '전북특별자치도'),
    ('gangwon', '강원', '강원특별자치도'),
    ('chungbuk', '충북', '충청북도'),
    ('gwangju', '광주·전남', '전남광주'),
    ('daejeon', '대전', '대전광역시'),
    ('ulsan', '울산', '울산광역시'),
    ('sejong', '세종', '세종특별자치시'),
    ('jeju', '제주', '제주특별자치도'),
]

PROV_SIGUNGU = ('도/광역 공통',)


def build(master_path, out_dir):
    with open(master_path, encoding='utf-8') as f:
        items = json.load(f)

    by_region = {}
    for it in items:
        by_region.setdefault(it.get('regionId') or 'all', []).append(it)

    os.makedirs(out_dir, exist_ok=True)

    def write(name, payload):
        with open(os.path.join(out_dir, name), 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)

    nat = by_region.get('all', [])
    write('all.json', nat)

    regions_meta = []
    for rid, short, label in REGION_ORDER:
        rows = by_region.get(rid, [])
        write(f'{rid}.json', rows)
        cnt = {}
        for it in rows:
            sg = (it.get('sigungu') or '-').strip() or '-'
            cnt[sg] = cnt.get(sg, 0) + 1
        prov = sum(v for k, v in cnt.items() if k in PROV_SIGUNGU)
        # '도/광역 공통'은 provCount 로 따로 세고, 시군구 목록에는 넣지 않는다(기존 meta 형식 유지)
        sigungus = [{'name': k, 'count': v} for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])
                    if k not in PROV_SIGUNGU]
        regions_meta.append({
            'id': rid,
            'short': short,
            'label': label,
            'provCount': prov,
            'sidoTotalCount': len(rows),
            'natCount': len(nat),
            'sigungus': sigungus,
        })

    kst = timezone(timedelta(hours=9))
    meta = {
        'regions': regions_meta,
        'totalCount': len(items),
        'updatedAt': datetime.now(kst).strftime('%Y-%m-%d %H:%M'),
    }
    write('meta.json', meta)

    print(f'dist/data 빌드 완료: 총 {len(items):,}건 (전국 공통 {len(nat):,}건 + 지역 {len(items) - len(nat):,}건)')
    for r in regions_meta:
        print(f"  {r['short']:<6} {r['sidoTotalCount']:>5,}건 (광역공통 {r['provCount']:,})")
    return meta


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    ap = argparse.ArgumentParser()
    ap.add_argument('--assets', default=os.path.join(os.path.dirname(root), 'assets'))
    ap.add_argument('--data', default=os.path.join(root, 'dist', 'data'))
    args = ap.parse_args()
    build(os.path.join(args.assets, 'unified_master.json'), args.data)


if __name__ == '__main__':
    main()
