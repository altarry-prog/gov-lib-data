"""문화기반시설 건립·공간 지표 — 박물관·미술관·공연장·지방문화원·문화의집·생활문화센터·문학관 등 (세분화 지도 B3~B7-4, 2026-12-02).

문체부 「전국 문화기반시설 총람」 API 로 이미 받은 시설 목록(data/chongram-*/list.csv)에서 공간·규모 칸만 골라 한 표로 잇는다.
- data/facility_space/facilities.csv : 시설종류·시설명·시도·시군구·시군구코드·연면적(㎡)·부지면적(㎡)·직원 수·연간 이용(관람)자·기준연도
- data/facility_space/by_sigungu.csv : 공통 틀(시도, 시군구, 시군구코드, 항목, 값, 기준일) — 시설종류별 개수·연면적 합
주소는 시군구까지만(도로명 주소·홈페이지는 넣지 않음). 망 요청 없음.
칸 뜻(총람 API 칸 이름): fcar 건물 연면적, siar 부지 면적, empCnt 직원 수, fyerVwngNope·fyerVstNope·ctmrCnt·fyerCtmrCnt 연간 관람·이용자, crtrYr 기준연도.
사용: python3 collectors/facility_space.py
"""
import csv
import datetime as dt
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "facility_space")
# 폴더: (시설종류, 세분화 칸, 이름 칸)
KINDS = {
    "chongram-museum": ("박물관", "B3", "msmNm"),
    "chongram-gallery": ("미술관", "B4", "arglNm"),
    "chongram-arts-hall": ("공연장(문예회관)", "B5", "clcnNm"),
    "chongram-culture-center": ("지방문화원", "B6", "lclcNm"),
    "chongram-culture-house": ("문화의집", "B6", "clhsNm"),
    "chongram-lvcl": ("생활문화센터", "B7", "lvclCntrNm"),
    "chongram-literature": ("문학관", "B7", "ltrmNm"),
    "chongram-foundation": ("지역문화재단", "H1", "lcclFndtNm"),
    "chongram-lib": ("공공도서관(총람)", "B1", "lbrryNm"),
}
METRO = {"지역문화재단": "광역문화재단"}   # 시도 줄에 쓰는 이름(시군구 수와 섞이지 않게)
USERS = ("fyerVwngNope", "fyerVstNope", "ctmrCnt", "fyerCtmrCnt")
COLS = ["시설종류", "세분화 칸", "시설명", "시도", "시군구", "시군구코드", "연면적(㎡)", "부지면적(㎡)", "직원 수", "연간 이용(관람)자", "기준연도"]


def num(v):
    v = str(v or "").replace(",", "").strip()
    try:
        f = float(v)
    except ValueError:
        return ""
    return int(f) if f.is_integer() else round(f, 2)


def one_name(rows, codes):
    """코드표에 없는 코드는 주소로 이름을 붙이므로, 다른 시에 있는 건물이 한 코드에 두 이름을 만든다(2026-12-29: 신안문화원은 목포에 있어 46910 이 '목포시').
    코드는 관할이라 그대로 두고, 이름은 같은 코드에서 절반 넘게 쓰인 것으로 맞춘다. 고친 시설 수를 돌려준다."""
    by = {}
    for r in rows:
        if r["시군구코드"] not in codes and len(r["시군구코드"]) == 5 and r["시군구"]:
            by.setdefault(r["시군구코드"], Counter())[(r["시도"], r["시군구"])] += 1
    n = 0
    for r in rows:
        c = by.get(r["시군구코드"])
        if not c or not r["시군구"]:
            continue
        (name, k), = c.most_common(1)
        if k * 2 > sum(c.values()) and (r["시도"], r["시군구"]) != name:
            r["시도"], r["시군구"] = name
            n += 1
    return n


def run(root=ROOT, today=None, log=print):
    today = today or dt.date.today().isoformat()
    codes = {}
    cp = os.path.join(root, "data", "codes", "sigungu.csv")
    if os.path.exists(cp):
        codes = {r["시군구코드"]: (r["시도"], r["시군구"]) for r in csv.DictReader(open(cp, encoding="utf-8-sig"))}
    rows, used, missing, noarea = [], {}, [], {}
    for folder, (kind, cell, name_col) in KINDS.items():
        p = os.path.join(root, "data", folder, "list.csv")
        if not os.path.exists(p):
            missing.append(folder)
            continue
        n = 0
        for r in csv.DictReader(open(p, encoding="utf-8-sig")):
            sgg = str(r.get("sggCd", "")).strip()[:5]
            sido, gu = codes.get(sgg, ("", ""))
            metro = len(sgg) == 5 and sgg.endswith("000")   # 2026-12-25: 원천이 시도 코드로 준 곳(광역 문화재단 17) — 시도 줄로 둔다
            if not sido:   # 코드표에 없으면 주소 앞 두 낱말만(도로명은 버림)
                parts = (r.get("instAddr") or r.get("addr") or "").split()
                sido, gu = (parts + ["", ""])[:2]
            if metro:
                gu = ""
            area = num(r.get("fcar")) or ""   # 2026-12-26: 원천의 0㎡ 는 없는 건물이 아니라 안 적은 것 → 빈칸
            noarea[kind] = noarea.get(kind, 0) + (area == "")
            users = next((num(r[k]) for k in USERS if num(r.get(k)) != ""), "")
            rows.append({"시설종류": METRO.get(kind, kind) if metro else kind, "세분화 칸": cell, "시설명": (r.get(name_col) or "").strip(), "시도": sido, "시군구": gu,
                         "시군구코드": sgg, "연면적(㎡)": area, "부지면적(㎡)": num(r.get("siar")), "직원 수": num(r.get("empCnt")),
                         "연간 이용(관람)자": users, "기준연도": r.get("crtrYr", "")})
            n += 1
        used[kind] = n - sum(r["시설종류"] == METRO.get(kind) for r in rows)
        if used[kind] < n:
            used[METRO[kind]] = n - used[kind]
    renamed = one_name(rows, codes)
    out = os.path.join(root, OUT)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "facilities.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    agg = {}
    for r in rows:
        k = (r["시도"], r["시군구"], r["시군구코드"], r["시설종류"])
        a = agg.setdefault(k, [0, "", r["기준연도"]])
        a[0] += 1
        if r["연면적(㎡)"] != "":
            a[1] = (a[1] or 0) + r["연면적(㎡)"]
    with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["시도", "시군구", "시군구코드", "항목", "값", "기준일"])
        for (s, g, c, kind), (n, area, y) in sorted(agg.items()):
            w.writerow([s, g, c, f"{kind} 수", n, f"{y}년"])
            w.writerow([s, g, c, f"{kind} 연면적 합(㎡)", "" if area == "" else round(float(area), 2), f"{y}년"])
    meta = {"자료": "문화기반시설 건립·공간 지표(연면적·부지·직원·이용자)", "세분화 칸": sorted({v[1] + "-4" for v in KINDS.values()}),
            "원천": "문화체육관광부 전국 문화기반시설 총람(공공데이터포털 API, data/chongram-* 로 받은 것)",
            "원천주소": "https://www.mcst.go.kr/kor/s_policy/dept/deptView.jsp?pDataCD=0406000000", "수집일": today,
            "시설종류별 수": used, "연면적을 안 적은 시설 수": {k: v for k, v in noarea.items() if v}, "관할 이름으로 맞춘 시설 수": renamed, "없는 폴더": missing, "기준일": "총람 기준연도(crtrYr, 시설마다)",
            "이용조건": "공공데이터포털 문화기반시설 총람(각 원천 화면의 이용허락범위)", "뺀 칸": "도로명 주소·홈페이지(위치는 시군구까지)",
            "주의": "총람 칸 뜻은 API 칸 이름으로 판단(fcar 연면적, siar 부지 면적). 기관마다 입력 단위 차이가 있을 수 있어 이상치 확인 필요. 연면적 0 은 안 적은 것으로 보고 비웠고, 연면적 합은 적은 시설만 더한 것(한 곳도 안 적었으면 빈칸)",
            "상태": "일부" if missing else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"문화기반시설 공간: {len(rows)}곳 {used} 없음 {missing}")
    return meta


if __name__ == "__main__":
    run()
