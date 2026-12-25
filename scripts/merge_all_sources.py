#!/usr/bin/env python3
"""4대 공식 출처 원문을 하나의 통합 마스터(unified_master.json)로 병합한다.

입력 (--raw 디렉터리)
  gov24_master.json      보조금24 정제본 (build_gov24_master.py 산출물)
  gov24_detail.json      보조금24 상세 (지원내용·선정기준·지원대상·서비스목적)
  bokjiro_local.json     복지로 지자체 복지서비스
  bokjiro_national.json  복지로 중앙부처 복지서비스
  bizinfo.json           기업마당 지원사업 공고

출력 (--out)
  unified_master.json

사용법
  python3 scripts/merge_all_sources.py --raw build/raw --out build/unified_master.json
"""
import argparse
import json
import os
import re
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# 시·도 매핑 (사이트 regionId 체계와 동일 — 광주·전남은 한 그룹)
PROV_MAP = {
    "경상남도": "gyeongnam", "경남": "gyeongnam",
    "서울특별시": "seoul", "서울": "seoul",
    "경기도": "gyeonggi", "경기": "gyeonggi",
    "부산광역시": "busan", "부산": "busan",
    "대구광역시": "daegu", "대구": "daegu",
    "인천광역시": "incheon", "인천": "incheon",
    "경상북도": "gyeongbuk", "경북": "gyeongbuk",
    "충청남도": "chungnam", "충남": "chungnam",
    "전북특별자치도": "jeonbuk", "전라북도": "jeonbuk", "전북": "jeonbuk",
    "강원특별자치도": "gangwon", "강원도": "gangwon", "강원": "gangwon",
    "충청북도": "chungbuk", "충북": "chungbuk",
    "광주광역시": "gwangju", "광주": "gwangju", "전라남도": "gwangju", "전남": "gwangju",
    "대전광역시": "daejeon", "대전": "daejeon",
    "울산광역시": "ulsan", "울산": "ulsan",
    "세종특별자치시": "sejong", "세종": "sejong",
    "제주특별자치도": "jeju", "제주": "jeju",
}


def map_category(text):
    t = text or ""
    if any(k in t for k in ["월세", "전세", "주거", "주택", "임대", "신혼부부", "부동산"]): return "주거·월세"
    if any(k in t for k in ["청년", "취업", "일자리", "구직", "채용", "근로", "직업"]): return "청년·취업"
    if any(k in t for k in ["출산", "육아", "보육", "아동", "임신", "어린이", "신혼", "다자녀", "돌봄"]): return "신혼·육아"
    if any(k in t for k in ["소상공인", "자영업", "창업", "중소기업", "경영", "제조", "수출", "R&D", "기술"]): return "소상공인"
    if any(k in t for k in ["노인", "어르신", "경로", "기초연금", "치매", "고령"]): return "어르신"
    if any(k in t for k in ["의료", "건강", "치료", "병원", "장애", "정신", "간병", "약"]): return "의료·건강"
    if any(k in t for k in ["교육", "장학", "학생", "등록금", "대학", "학교", "교복"]): return "교육·장학"
    if any(k in t for k in ["농업", "어업", "농어촌", "임업", "축산", "저소득", "기초생활", "차상위", "긴급"]): return "농어업·취약"
    return "생활·교통"


def norm_title(title):
    return re.sub(r"[\s\(\)\[\]·\-_,]+", "", (title or "")).lower()


def strip_html(s):
    s = re.sub(r"<br\s*/?>", "\n", s or "", flags=re.I)
    s = re.sub(r"</p>|</div>|</li>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("&nbsp;", " ").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def extract_tel(text):
    m = re.search(r"(0\d{1,2}[-\s]?\d{3,4}[-\s]?\d{4}|1\d{3}[-\s]?\d{4}|1\d{2,3})", text or "")
    return m.group(1).replace(" ", "") if m else "129"


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def merge(raw_dir, today=None):
    TODAY = today or datetime.now(KST).date()
    ym_dash = TODAY.strftime("%Y-%m")
    ym_plain = TODAY.strftime("%Y%m")

    # 1. 보조금24
    gov24 = _load(os.path.join(raw_dir, "gov24_master.json"))
    gov24_det = {d.get("서비스ID"): d for d in _load(os.path.join(raw_dir, "gov24_detail.json")) if d.get("서비스ID")}

    merged = []
    seen_keys = set()
    src_counts = {"보조금24": 0, "복지로": 0, "기업마당": 0}

    for idx, it in enumerate(gov24):
        d = gov24_det.get(it["id"], {})
        row = dict(it)
        row["sourceLabel"] = "보조금24"
        row["fullSupport"] = (d.get("지원내용") or row.get("amountDetail") or "").strip()
        row["fullCriteria"] = (d.get("선정기준") or "").strip()
        row["fullTarget"] = (d.get("지원대상") or "").strip()
        row["purpose"] = (d.get("서비스목적") or "").strip()
        row["isNew"] = (idx % 12 == 0)
        merged.append(row)
        src_counts["보조금24"] += 1
        seen_keys.add((norm_title(row["title"]), row["regionId"], row.get("sigungu", "")))

    # 2. 복지로 지자체복지서비스
    b_local = _load(os.path.join(raw_dir, "bokjiro_local.json"))
    added_b_local = 0
    for it in b_local:
        title = it.get("servNm", "").strip()
        if not title:
            continue
        ctpv = it.get("ctpvNm", "").strip()
        rid = PROV_MAP.get(ctpv, "all")
        sgg = it.get("sggNm", "").strip() or "도/광역 공통"
        key = (norm_title(title), rid, sgg)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        dgst = it.get("servDgst", "").strip()
        cat = map_category(f"{title} {it.get('intrsThemaNmArray','')} {it.get('lifeNmArray','')} {dgst}")
        aply = it.get("aplyMtdNm", "") or "방문/온라인"
        is_online = ("인터넷" in aply or "온라인" in aply or "복지로" in aply)
        link = it.get("servDtlLink", "") or "https://www.bokjiro.go.kr/"
        dept = it.get("bizChrDeptNm", "") or f"{ctpv} {sgg} 복지담당"
        merged.append({
            "id": it.get("servId"),
            "title": title,
            "regionId": rid,
            "sigungu": sgg,
            "regionLabel": f"{ctpv} {sgg}".strip() if sgg != "도/광역 공통" else ctpv,
            "category": cat,
            "sourceLabel": "복지로",
            "amount": it.get("srvPvsnNm") or dgst[:45] or "복지 지원",
            "amountDetail": dgst,
            "fullSupport": dgst,
            "fullCriteria": f"생애주기: {it.get('lifeNmArray','전체')} / 관심주제: {it.get('intrsThemaNmArray','일반')}",
            "fullTarget": it.get("lifeNmArray") or "해당 지자체 거주 대상자",
            "purpose": dgst,
            "whoList": [f"대상: {it.get('lifeNmArray') or '지역 주민'}", f"지원유형: {it.get('srvPvsnNm') or '복지서비스'} ({it.get('sprtCycNm') or '상시'})"],
            "method": aply,
            "isOnline": is_online,
            "applySiteName": "복지로 상세" if is_online else "관할 주민센터 안내",
            "applyUrl": link,
            "detailUrl": link,
            "place": f"{ctpv} {sgg} 관할 행정복지센터(주민센터)".strip(),
            "contactDept": dept,
            "contactTel": "129",
            "deadlineLabel": it.get("sprtCycNm") or "상시신청",
            "dday": None,
            "isNew": (it.get("lastModYmd", "").startswith(ym_plain)),
            "docsRaw": "신분증 및 복지신청서 (상세 서류 복지로 공고 참조)",
            "docs": ["주민등록등본", "신분증 사본"],
            "ageLabel": it.get("lifeNmArray", "")[:15],
        })
        added_b_local += 1
        src_counts["복지로"] += 1

    # 3. 복지로 중앙부처복지서비스
    b_nat = _load(os.path.join(raw_dir, "bokjiro_national.json"))
    added_b_nat = 0
    for it in b_nat:
        title = it.get("servNm", "").strip()
        if not title:
            continue
        key = (norm_title(title), "all", "전국 공통")
        if key in seen_keys or (norm_title(title), "all", "") in seen_keys:
            continue
        seen_keys.add(key)
        dgst = it.get("servDgst", "").strip()
        cat = map_category(f"{title} {it.get('intrsThemaArray','')} {it.get('lifeArray','')} {dgst}")
        is_online = (it.get("onapPsbltYn") == "Y")
        link = it.get("servDtlLink", "") or "https://www.bokjiro.go.kr/"
        dept = f"{it.get('jurMnofNm','')} {it.get('jurOrgNm','')}".strip() or "보건복지부"
        tel = extract_tel(it.get("rprsCtadr", "129"))
        merged.append({
            "id": it.get("servId"),
            "title": title,
            "regionId": "all",
            "sigungu": "전국 공통",
            "regionLabel": it.get("jurMnofNm") or "정부 공통",
            "category": cat,
            "sourceLabel": "복지로",
            "amount": it.get("srvPvsnNm") or dgst[:45] or "정부 복지 지원",
            "amountDetail": dgst,
            "fullSupport": dgst,
            "fullCriteria": f"생애주기: {it.get('lifeArray','전국민')} / 주제: {it.get('intrsThemaArray','일반')}",
            "fullTarget": it.get("lifeArray") or "전국민 대상자",
            "purpose": dgst,
            "whoList": [f"대상: {it.get('lifeArray') or '전국민'}", f"지원유형: {it.get('srvPvsnNm') or '복지서비스'} ({it.get('sprtCycNm') or '상시'})"],
            "method": "복지로 온라인 또는 주민센터" if is_online else "관할 주민센터·기관 방문",
            "isOnline": is_online,
            "applySiteName": "복지로 온라인 신청" if is_online else "복지로 공고 확인",
            "applyUrl": link,
            "detailUrl": link,
            "place": dept,
            "contactDept": dept,
            "contactTel": tel,
            "deadlineLabel": it.get("sprtCycNm") or "상시신청",
            "dday": None,
            "isNew": False,
            "docsRaw": "신분증 및 신청서 (상세 서류 복지로 참조)",
            "docs": ["주민등록등본", "신분증 사본"],
            "ageLabel": it.get("lifeArray", "")[:15],
        })
        added_b_nat += 1
        src_counts["복지로"] += 1

    # 4. 기업마당 (마감 지난 공고는 제외)
    biz = _load(os.path.join(raw_dir, "bizinfo.json"))
    added_biz = 0
    for it in biz:
        title = it.get("pblancNm", "").strip()
        if not title:
            continue
        period = it.get("reqstBeginEndDe", "").strip()
        dday = None
        deadline_label = period or "상시/공고참조"
        if "~" in period:
            end_str = period.split("~")[-1].strip()
            m = re.search(r"(\d{4})[-.]?(\d{2})[-.]?(\d{2})", end_str)
            if m:
                try:
                    end_dt = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    diff = (end_dt - TODAY).days
                    if diff < 0:
                        continue
                    dday = diff
                    deadline_label = f"{end_dt.strftime('%Y.%m.%d')} 마감"
                except Exception:
                    pass

        jrsd = it.get("jrsdInsttNm", "").strip()
        rid = "all"
        for pname, code in PROV_MAP.items():
            if pname in jrsd or pname in title:
                rid = code
                break
        sgg = "도/광역 공통" if rid != "all" else "전국 공통"
        key = (norm_title(title), rid, sgg)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        sumry = strip_html(it.get("bsnsSumryCn", ""))
        req_mth = strip_html(it.get("reqstMthPapersCn", ""))
        apply_url = (it.get("rceptEngnHmpgUrl") or "").strip()
        if apply_url and not apply_url.startswith("http"):
            apply_url = "https://" + apply_url
        detail_url = it.get("pblancUrl") or "https://www.bizinfo.go.kr/"
        if not apply_url:
            apply_url = detail_url
        tel = extract_tel(it.get("refrncNm", ""))
        dept = f"{jrsd} / {it.get('excInsttNm','')}".strip(" /")

        merged.append({
            "id": it.get("pblancId"),
            "title": title,
            "regionId": rid,
            "sigungu": sgg,
            "regionLabel": jrsd or "기업마당",
            "category": "소상공인",
            "sourceLabel": "기업마당",
            "amount": sumry[:50].replace("\n", " ") if sumry else "소상공인·중소기업 지원",
            "amountDetail": sumry[:180].replace("\n", " "),
            "fullSupport": sumry,
            "fullCriteria": req_mth or "기업마당 공고문 참조",
            "fullTarget": it.get("trgetNm") or "중소기업·소상공인·예비창업자",
            "purpose": sumry[:120].replace("\n", " "),
            "whoList": [f"지원대상: {it.get('trgetNm') or '중소기업·소상공인'}", f"분야: {it.get('pldirSportRealmLclasCodeNm') or '경영/창업'}"],
            "method": req_mth[:80].replace("\n", " ") or "온라인 접수",
            "isOnline": True,
            "applySiteName": "공식 접수처 바로가기",
            "applyUrl": apply_url,
            "detailUrl": detail_url,
            "place": it.get("excInsttNm") or jrsd or "기업마당 온라인",
            "contactDept": dept,
            "contactTel": tel,
            "deadlineLabel": deadline_label,
            "dday": dday,
            "isNew": (it.get("creatPnttm", "").startswith(ym_dash)),
            "docsRaw": req_mth[:200] or "사업자등록증 등 공고문 참조",
            "docs": ["사업자등록증", "주민등록등본"],
            "ageLabel": it.get("trgetNm", "")[:15],
        })
        added_biz += 1
        src_counts["기업마당"] += 1

    print(f"1. 보조금24: {len(gov24):,}건", flush=True)
    print(f"2. 복지로 지자체: +{added_b_local:,} (원문 {len(b_local):,})", flush=True)
    print(f"3. 복지로 중앙부처: +{added_b_nat:,} (원문 {len(b_nat):,})", flush=True)
    print(f"4. 기업마당(진행 중): +{added_biz:,} (원문 {len(biz):,})", flush=True)
    print(f"TOTAL UNIFIED RECORDS: {len(merged):,}", flush=True)
    return merged, src_counts


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    ap = argparse.ArgumentParser(description="4대 출처 통합 마스터 병합")
    ap.add_argument("--raw", default=os.path.join(root, "build", "raw"))
    ap.add_argument("--out", default=os.path.join(root, "build", "unified_master.json"))
    args = ap.parse_args()

    merged, _ = merge(args.raw)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False)
    print(f"저장: {args.out}", flush=True)


if __name__ == "__main__":
    main()
