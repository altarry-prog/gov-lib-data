"""공공도서관 건립·공간 지표 (세분화 지도 B1-4, 2026-12-02).

국가도서관통계 결과표(data/libsta_ref/tables, 해마다 도서관별 원표)에서 건물·공간 칸만 뽑아 연도를 잇는다.
- data/library_facility/facilities.csv : 실적연도·도서관명·구분·시도·시군구·설립주체·운영방식·개관년도·부지면적·연면적·서비스면적·총좌석
- data/library_facility/openings.csv   : 최신 실적연도에 있는 도서관의 개관년도 × 시도 개수(건립 흐름 어림)
- data/library_facility/by_sigungu.csv : 공통 틀(시도, 시군구, 시군구코드, 항목, 값, 기준일) — 최신 연도 도서관 수·연면적 합·서비스면적 합·좌석 합
주소·홈페이지·전화는 넣지 않는다(시설 위치는 시군구까지만). 원천은 이미 받은 결과표라 망 요청이 없다.
사용: python3 collectors/lib_facility.py
"""
import csv
import glob
import gzip
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SRC = os.path.join("data", "libsta_ref", "tables")
OUT = os.path.join("data", "library_facility")
SIDO = {"서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시", "광주": "광주광역시", "대전": "대전광역시",
        "울산": "울산광역시", "세종": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도", "충북": "충청북도", "충남": "충청남도",
        "전북": "전북특별자치도", "전남": "전라남도", "경북": "경상북도", "경남": "경상남도", "제주": "제주특별자치도"}
# 칸 이름이 해마다 달라 낱말로 찾는다(앞의 것이 먼저). 편집본은 "…_㎡_합계" 처럼 붙어 있어도 잡힌다.
COLS = [
    ("도서관명", r"도서관명"),
    ("구분", r"^구분"),
    ("시도", r"^지역(_-)?$"),
    ("시군구", r"시군구"),
    ("설립주체", r"^설립주체(_-)?$"),
    ("운영방식", r"^운영방식"),
    ("개관년도", r"개관년도|개관연도"),
    ("부지면적(㎡)", r"부지\s*면적"),
    ("연면적(㎡)", r"건물\s*연면적|연\s*면적"),
    ("서비스면적(㎡)", r"서비스\s*제공\s*면적|서비스\s*면적"),
    ("총좌석", r"총\s*좌석"),
]
OUTCOLS = ["실적연도"] + [c for c, _ in COLS]
NUM = {"부지면적(㎡)", "연면적(㎡)", "서비스면적(㎡)", "총좌석"}


def sido_name(s):
    s = (s or "").strip()
    for k, v in SIDO.items():
        if s.startswith(k) or s == v:
            return v
    if s.startswith("강원"):
        return SIDO["강원"]
    if s.startswith("전라북") or s.startswith("전북"):
        return SIDO["전북"]
    return s


def num(v):
    v = str(v or "").replace(",", "").strip()
    try:
        f = float(v)
    except ValueError:
        return ""
    return int(f) if f.is_integer() else round(f, 2)


def year4(v):
    m = re.search(r"(1[89]\d\d|20\d\d)", str(v or ""))
    return m.group(1) if m else ""


def map_cols(header):
    out = {}
    for name, pat in COLS:
        for i, h in enumerate(header):
            if i in out.values():
                continue
            if re.search(pat, h.strip()):
                out[name] = i
                break
    return out


def read_year(files):
    """한 해의 표들 중 도서관명·연면적이 다 있는 표 하나를 고른다(원자료·원본을 편집본보다 먼저)."""
    files = sorted(files, key=lambda f: (0 if re.search(r"원자료|원본|분석용", f) else 1, f))
    for f in files:
        with gzip.open(f, "rt", encoding="utf-8-sig", newline="") as fh:
            r = csv.reader(fh)
            try:
                header = next(r)
            except StopIteration:
                continue
            m = map_cols(header)
            if "도서관명" not in m or "연면적(㎡)" not in m:
                continue
            rows = []
            for row in r:
                if not row or len(row) <= m["도서관명"]:
                    continue
                name = row[m["도서관명"]].strip()
                if not name or re.search(r"^(합계|총계|계)$", name):
                    continue
                rec = {c: (row[i].strip() if i < len(row) else "") for c, i in m.items()}
                for c in NUM:
                    rec[c] = num(rec.get(c))
                rec["개관년도"] = year4(rec.get("개관년도"))
                rec["시도"] = sido_name(rec.get("시도"))
                rows.append(rec)
            return rows, os.path.basename(f)
    return [], ""


def run(root=ROOT, today=None, log=print):
    import datetime as dt
    today = today or dt.date.today().isoformat()
    by_year = {}
    for f in glob.glob(os.path.join(root, SRC, "*.csv.gz")):
        y = os.path.basename(f)[:4]
        if y.isdigit():
            by_year.setdefault(y, []).append(f)
    out = os.path.join(root, OUT)
    os.makedirs(out, exist_ok=True)
    allrows, used, missing = [], {}, []
    for y in sorted(by_year):
        rows, f = read_year(by_year[y])
        if not rows:
            missing.append(y)
            continue
        used[y] = {"표": f, "도서관": len(rows)}
        for r in rows:
            allrows.append({"실적연도": y, **{c: r.get(c, "") for c, _ in COLS}})
    with open(os.path.join(out, "facilities.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=OUTCOLS)
        w.writeheader()
        w.writerows(allrows)
    latest = max(used) if used else ""
    cur = [r for r in allrows if r["실적연도"] == latest]
    opens = {}
    for r in cur:
        if r["개관년도"]:
            opens[(r["개관년도"], r["시도"])] = opens.get((r["개관년도"], r["시도"]), 0) + 1
    with open(os.path.join(out, "openings.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["개관년도", "시도", "도서관 수", "기준(실적연도)"])
        for (y, s), n in sorted(opens.items()):
            w.writerow([y, s, n, latest])
    codes = None
    cp = os.path.join(root, "data", "codes", "sigungu.csv")
    if os.path.exists(cp):
        import unify
        codes = unify.Codes(list(csv.DictReader(open(cp, encoding="utf-8-sig"))))
    agg = {}
    for r in cur:
        k = (r["시도"], r["시군구"])
        a = agg.setdefault(k, {"공공도서관 수": 0, "건물 연면적 합(㎡)": 0, "서비스 제공 면적 합(㎡)": 0, "총좌석 합": 0})
        a["공공도서관 수"] += 1
        for col, item in (("연면적(㎡)", "건물 연면적 합(㎡)"), ("서비스면적(㎡)", "서비스 제공 면적 합(㎡)"), ("총좌석", "총좌석 합")):
            if r[col] != "":
                a[item] += r[col]
    with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["시도", "시군구", "시군구코드", "항목", "값", "기준일"])
        for (s, g), a in sorted(agg.items()):
            for item, v in a.items():
                w.writerow([s, g, codes.code(s, g) if codes else "", item, round(v, 2) if isinstance(v, float) else v, f"{latest}년 실적"])
    meta = {"자료": "공공도서관 건립·공간 지표(연면적·부지·서비스 면적·좌석·개관년도)", "세분화 칸": "B1-4 공공도서관 > 건립·공간",
            "원천": "국가도서관통계시스템 공공도서관 통계조사 결과표(도서관별)", "원천주소": "https://www.libsta.go.kr/libsta/board/statref",
            "만든 방법": "data/libsta_ref/tables 의 해마다 표에서 칸 이름 낱말로 건물·공간 칸만 골라 이음", "수집일": today,
            "기준일": f"{latest}년 실적(최신)", "연도": used, "칸 못 찾은 연도": missing,
            "이용조건": "국가도서관통계시스템 공개 통계(출처: 국립중앙도서관 국가도서관통계시스템)",
            "뺀 칸": "주소·상세주소·홈페이지·전화(위치는 시군구까지)",
            "주의": "연도마다 조사 칸·정의가 다를 수 있음(예: 서비스 제공 면적은 최근 연도에만). 개관년도별 수는 지금 남아 있는 도서관 기준이라 폐관·통합된 곳은 빠짐",
            "상태": "일부" if missing else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"도서관 시설 지표: 연도 {len(used)}, 줄 {len(allrows)}, 최신 {latest} {len(cur)}관, 칸 못 찾음 {missing}")
    return meta


if __name__ == "__main__":
    run()
