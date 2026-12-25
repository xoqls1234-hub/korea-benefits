#!/usr/bin/env python3
"""보조금24 원문 3종(목록·상세·지원조건)을 사이트 공통 마스터 필드로 정제한다.

입력 (--raw 디렉터리)
  gov24_all.json         serviceList 목록
  gov24_detail.json      serviceDetail 상세
  gov24_conditions.json  supportConditions 지원조건

출력
  <raw>/gov24_master.json

사용법
  python3 scripts/build_gov24_master.py --raw build/raw
"""
import argparse
import json
import os
import re
from collections import defaultdict

SIDO_KEYWORDS = [
    ("seoul", ["서울특별시", "서울시", "노원", "강남", "강동", "강북", "강서구", "관악", "광진", "구로", "금천", "도봉", "동대문", "동작", "마포", "서대문", "서초", "성동", "성북", "송파", "양천", "영등포", "용산", "은평", "종로", "중랑"]),
    ("gyeonggi", ["경기도", "수원", "성남", "용인", "부천", "안산", "안양", "남양주", "화성", "평택", "의정부", "시흥", "파주", "김포", "광명", "하남", "군포", "오산", "이천", "안성", "구리", "포천", "의왕", "양주", "여주", "동두천", "과천", "연천", "가평", "양평"]),
    ("gyeongnam", ["경상남도", "경남", "창원", "진주", "통영", "사천", "김해", "밀양", "거제", "양산", "의령", "함안", "창녕", "고성군", "남해", "하동", "산청", "함양", "거창", "합천"]),
    ("busan", ["부산광역시", "부산"]),
    ("daegu", ["대구광역시", "대구", "달서", "달성"]),
    ("incheon", ["인천광역시", "인천", "남동", "부평"]),
    ("gyeongbuk", ["경상북도", "경북", "포항", "경주", "김천", "안동", "구미", "영주", "영천", "상주", "문경", "경산", "의성", "청송", "영양", "영덕", "청도", "고령", "성주", "칠곡", "예천", "봉화", "울진", "울릉"]),
    ("chungnam", ["충청남도", "충남", "천안", "공주", "보령", "아산", "서산", "논산", "계룡", "당진", "금산", "부여", "서천", "청양", "홍성", "예산", "태안"]),
    ("jeonbuk", ["전북특별자치도", "전라북도", "전북", "전주", "군산", "익산", "정읍", "남원", "김제", "완주", "진안", "무주", "장수", "임실", "순창", "고창", "부안"]),
    ("gangwon", ["강원특별자치도", "강원도", "강원", "춘천", "원주", "강릉", "동해", "태백", "속초", "삼척", "홍천", "횡성", "영월", "평창", "정선", "철원", "화천", "양구", "인제", "고성", "양양"]),
    ("chungbuk", ["충청북도", "충북", "청주", "충주", "제천", "보은", "옥천", "영동", "증평", "진천", "괴산", "음성", "단양"]),
    ("gwangju", ["전남광주", "광주광역시", "전라남도", "전남", "목포", "여수", "순천", "나주", "광양", "담양", "곡성", "구례", "고흥", "보성", "화순", "장흥", "강진", "해남", "영암", "무안", "함평", "영광", "장성", "완도", "진도", "신안"]),
    ("daejeon", ["대전광역시", "대전"]),
    ("ulsan", ["울산광역시", "울산"]),
    ("sejong", ["세종특별자치시", "세종"]),
    ("jeju", ["제주특별자치도", "제주"]),
]


def map_sido_sigungu(organ, otype):
    o = (organ or "").strip()
    sido = "all"
    for code, kws in SIDO_KEYWORDS:
        if any(kw in o for kw in kws):
            sido = code
            break
    if sido == "all":
        return "all", "전국 공통"

    tokens = o.split()
    sigungu = "도/광역 공통"
    for tok in reversed(tokens):
        if tok.endswith(("시", "군", "구")) and not tok.endswith(("특별시", "광역시", "특별자치시", "특별자치도")):
            sigungu = tok
            break
    return sido, sigungu


def map_category(field, title):
    f = field or ""
    t = title or ""
    if "주거" in f or "월세" in t or "전세" in t or "주택" in t: return "주거·월세"
    if "고용" in f or "창업" in f or "청년" in t or "구직" in t or "일자리" in t: return "청년·취업"
    if "임신" in f or "출산" in f or "보육" in f or "양육" in t: return "신혼·육아"
    if "소상공인" in t or "자영업" in t or "중소기업" in t: return "소상공인"
    if "어르신" in t or "노인" in t or "경로" in t: return "어르신"
    if "보건" in f or "의료" in f or "건강" in t or "병원" in t: return "의료·건강"
    if "교육" in f or "장학" in t or "학교" in t: return "교육·장학"
    if "농림" in f or "축산" in f or "어업" in f or "농업" in t: return "농어업·취약"
    return "생활·교통"


def extract_docs_from_text(docs_text, cat, title):
    found = []
    t = (docs_text or "") + " " + title
    checks = [
        ("주민등록등본", ["등본", "주민등록"]),
        ("주민등록초본", ["초본"]),
        ("가족관계증명서", ["가족관계"]),
        ("소득금액증명원", ["소득", "과세표준", "원천징수"]),
        ("건강보험료 납부확인서", ["건강보험", "건보"]),
        ("지방세 세목별 과세증명서", ["지방세", "재산세", "세목별"]),
        ("사업자등록증명", ["사업자등록"]),
        ("졸업/재학증명서", ["졸업", "재학"]),
        ("고용보험 피보험자격 내역", ["고용보험"]),
        ("임대차계약서 사본", ["임대차", "전월세", "계약서"]),
        ("통장 사본", ["통장", "계좌"]),
        ("신분증 사본", ["신분증"]),
    ]
    for name, kws in checks:
        if any(k in t for k in kws):
            found.append(name)
    if not found:
        if cat == "주거·월세": found = ["주민등록등본", "소득금액증명원", "임대차계약서 사본"]
        elif cat == "소상공인": found = ["사업자등록증명", "소득금액증명원", "통장 사본"]
        elif cat == "신혼·육아": found = ["주민등록등본", "가족관계증명서", "통장 사본"]
        else: found = ["주민등록등본", "신분증 사본", "통장 사본"]
    return found[:4]


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build(raw_dir):
    lst = _load(os.path.join(raw_dir, "gov24_all.json"))
    det_map = {d["서비스ID"]: d for d in _load(os.path.join(raw_dir, "gov24_detail.json")) if d.get("서비스ID")}
    cond_map = {c["서비스ID"]: c for c in _load(os.path.join(raw_dir, "gov24_conditions.json")) if c.get("서비스ID")}

    master = []
    sido_prov_counts = defaultdict(int)
    sigungu_counts = defaultdict(lambda: defaultdict(int))
    nat_count = 0

    lst_sorted = sorted(lst, key=lambda x: int(x.get("조회수") or 0), reverse=True)

    for item in lst_sorted:
        sid = item["서비스ID"]
        d = det_map.get(sid, {})
        c = cond_map.get(sid, {})

        organ = item.get("소관기관명") or ""
        otype = item.get("소관기관유형") or ""
        sido, sigungu = map_sido_sigungu(organ, otype)

        if sido == "all":
            nat_count += 1
        elif sigungu == "도/광역 공통":
            sido_prov_counts[sido] += 1
        else:
            sigungu_counts[sido][sigungu] += 1

        title = item.get("서비스명") or ""
        cat = map_category(item.get("서비스분야"), title)

        online_url = (d.get("온라인신청사이트URL") or "").strip()
        if online_url and not online_url.startswith("http"):
            online_url = "https://" + online_url
        detail_url = item.get("상세조회URL") or "https://www.gov.kr/"

        method = (d.get("신청방법") or item.get("신청방법") or "온라인/방문").replace("\r\n", " ").strip()
        place = (d.get("접수기관명") or item.get("접수기관") or organ or "관할 주민센터").strip()
        docs_raw = (d.get("구비서류") or "").replace("\r\n", " ").strip()

        min_age = c.get("JA0110")
        max_age = c.get("JA0111")
        age_label = None
        if min_age and max_age:
            age_label = f"만 {min_age}~{max_age}세"
        elif min_age:
            age_label = f"만 {min_age}세 이상"
        elif max_age:
            age_label = f"만 {max_age}세 이하"

        amt = d.get("지원내용") or item.get("지원내용") or item.get("서비스목적요약") or "상세 공고 참조"
        amt_short = amt.split("\n")[0].strip()[:45] + ("..." if len(amt) > 45 else "")
        who = d.get("지원대상") or item.get("지원대상") or item.get("선정기준") or "전국민 대상"
        who_short = who.split("\n")[0].strip()[:45] + ("..." if len(who) > 45 else "")
        tel = re.sub(r"[^0-9\-,/ ]", "", d.get("문의처") or item.get("전화문의") or "").strip()[:35] or "110 (정부민원)"
        dl = (d.get("신청기한") or item.get("신청기한") or "상시신청").replace("\r\n", " ").strip()[:28]
        dday = 3 if ("2026.12.1" in dl or "2026-12-1" in dl) else (7 if ("2026.12.2" in dl or "2026-12-2" in dl) else None)

        is_online = bool(online_url) or ("온라인" in method or "인터넷" in method or "홈택스" in method or "복지로" in method or "정부24" in method)

        master.append({
            "id": sid,
            "title": title,
            "regionLabel": organ,
            "regionId": sido,
            "sigungu": sigungu,
            "category": cat,
            "method": method[:38],
            "place": place[:38],
            "isOnline": is_online,
            "ageLabel": age_label,
            "amount": amt_short,
            "amountDetail": amt[:320],
            "whoShort": who_short,
            "whoList": [w.strip() for w in who.split("\n") if w.strip()][:3] or ["공식 공고문 지원자격 확인"],
            "dday": dday,
            "deadlineLabel": dl,
            "isNew": False,
            "docs": extract_docs_from_text(docs_raw, cat, title),
            "docsRaw": docs_raw[:220] if docs_raw and docs_raw != "해당없음" else None,
            "contactDept": item.get("부서명") or organ,
            "contactTel": tel,
            "applyUrl": online_url if online_url else detail_url,
            "detailUrl": detail_url,
            "applySiteName": "공식 온라인 신청" if online_url else "정부24 공고 상세",
        })

    out_path = os.path.join(raw_dir, "gov24_master.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(master, f, ensure_ascii=False)

    print(f"gov24_master 생성: {len(master):,}건 (전국 {nat_count:,})", flush=True)
    return master


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    ap = argparse.ArgumentParser(description="보조금24 원문 정제")
    ap.add_argument("--raw", default=os.path.join(root, "build", "raw"), help="원문 JSON 폴더")
    args = ap.parse_args()
    build(args.raw)


if __name__ == "__main__":
    main()
