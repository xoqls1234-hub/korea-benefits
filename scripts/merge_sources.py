#!/usr/bin/env python3
"""새 출처 데이터를 unified_master.json 에 중복 제거·통합하는 스크립트

사용법
  python3 scripts/merge_sources.py assets/new-online.json assets/new-kstartup.json ...

동작
  1) 기존 마스터 16,671건을 읽는다.
  2) 새 항목은 이미 마스터 스키마로 변환돼 있어야 한다(id/title/regionId/sigungu/...).
  3) 중복 판정 키 = (제목 정규화, regionId, sigungu)
       - 제목 정규화: 공백·가운뎃점·쉼표·따옴표·괄호류 특수문자 제거, 소문자
       - 괄호 안 내용은 살린다(예: '자산형성지원사업(희망저축Ⅰ)' 과 '(청년내일저축계좌)'는 다른 사업)
  4) 기존에 있으면 새 항목을 버리고, 없으면 추가한다(기존 데이터가 상세정보가 더 많음).
  5) id 충돌 시 접두어를 붙여 고유화한다.
결과를 assets/unified_master.json 에 저장하고 통계를 출력한다.
"""
import argparse
import json
import os
import re

PUNCT = re.compile(r'[\s·ㆍ,.\-~`^"\'“”‘’<>《》「」『』\[\]{}|/\\:;!?*+=_]')


def norm_title(t):
    t = (t or '').strip()
    t = PUNCT.sub('', t)
    return t.lower()


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='+', help='통합할 새 출처 JSON 파일들')
    ap.add_argument('--master', default=os.path.join(os.path.dirname(root), 'assets', 'unified_master.json'))
    ap.add_argument('--out', default=None)
    args = ap.parse_args()

    with open(args.master, encoding='utf-8') as f:
        master = json.load(f)
    before = len(master)

    keys = {(norm_title(x['title']), x.get('regionId'), x.get('sigungu')) for x in master}
    ids = {x['id'] for x in master}

    added_per_src = {}
    skipped_per_src = {}
    for path in args.files:
        with open(path, encoding='utf-8') as f:
            items = json.load(f)
        src = os.path.basename(path)
        added = skipped = 0
        for it in items:
            label = it.get('sourceLabel') or src
            key = (norm_title(it['title']), it.get('regionId'), it.get('sigungu'))
            if key in keys:
                skipped += 1
                continue
            if it['id'] in ids:
                it['id'] = f"{it['sourceLabel'].lower()[:4]}-{it['id']}" if it.get('sourceLabel') else f"x-{it['id']}"
                n = 2
                base = it['id']
                while it['id'] in ids:
                    it['id'] = f'{base}-{n}'
                    n += 1
            keys.add(key)
            ids.add(it['id'])
            master.append(it)
            added += 1
        added_per_src[label] = added_per_src.get(label, 0) + added
        skipped_per_src[label] = skipped_per_src.get(label, 0) + skipped
        print(f'{src}: 추가 {added:,} / 중복 제외 {skipped:,}')

    out = args.out or args.master
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(master, f, ensure_ascii=False)

    print(f'통합 완료: {before:,} → {len(master):,} (+{len(master) - before:,})')
    for label in added_per_src:
        print(f'  {label}: +{added_per_src[label]:,} (중복 {skipped_per_src[label]:,})')


if __name__ == '__main__':
    main()
