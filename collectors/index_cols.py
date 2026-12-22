"""색인(catalog/all_index.json) 칸 넓히기와 후보 대조표(2026-12-23 목록 세션, 과제 H45). 망 요청 없음. unify.py 가 부른다.

더하는 칸(뜻은 docs/색인-칸-설명.md):
- 기준일 빈칸 규칙 : meta 에 기준일이 없을 때만 채운다. 원천이 준 날짜로 꾸미지 않고 어떻게 정한 것인지 글자로 드러낸다.
    1) meta 의 '연도'·'기간'(글자)  2) catalog/meta_fill.json '기준일'  3) 기준연도 칸의 값, 없으면 줄마다 기준일자 칸이 있으면 '줄마다 다름(칸 이름)'
    4) 목록 API(호출주소·원천전체건수 칸이 있는 meta)는 '수집 시점(수집일)'. 받은 줄이 0 이면 채우지 않는다.
- 공간 단위 : 한 줄이 가리키는 곳 — 시설 / 읍면동 / 시군구 / 시도·전국 / 표마다 다름 / 해당 없음(글·문서 목록) / 미확인 (meta_fill '공간 단위'가 먼저, 다음 칸 이름 어림)
- 연도 범위 : '2019', '2016~2025', 사이가 비면 '2022·2024'. meta 글자·연도 칸 값·칸 이름·자료 이름에서 연도가 읽힐 때만, 아니면 빈칸
- 코드 붙은 줄 : 시군구 한 표(data/unified/by_sigungu.csv)에 시군구코드가 붙어 들어간 줄 수
- 비공개로 옮김 : '예' 면 본문은 비공개 Release 에 있고 공개 쪽에는 meta 만
후보 대조표: catalog/candidates_status.csv — catalog/candidates.json 줄마다 받음/0줄/못 받음/후보만.
"""
import csv
import gzip
import json
import os
import re

COLS = ["공간 단위", "연도 범위", "코드 붙은 줄", "비공개로 옮김"]
UNITS = ("시설", "읍면동", "시군구", "시도·전국", "표마다 다름", "해당 없음", "미확인")
YEAR = re.compile(r"(?<!\d)((?:19[5-9]|20[0-4])\d)(?!\d)")
YEAR6 = re.compile(r"(?<!\d)((?:19[5-9]|20[0-4])\d)(?:0[1-9]|1[0-2])(?:[0-3]\d)?(?!\d)")   # 202610, 20231231
RANGE = re.compile(r"(?<!\d)(\d{4})(?:-\d\d){0,2}\s*년?\s*~\s*(?:FY)?(\d{4})(?!\d)")
YEAR_COL = re.compile(r"^(연도|년도|기준\s*(연도|년도)|회계\s*(연도|년도)|통계\s*(연도|년도)|조사\s*(연도|년도)|crtrYr|추천연도)$")
BASE_YEAR = re.compile(r"^(기준\s*(연도|년도)|crtrYr)$")
ROW_DATE = re.compile(r"^(데이터\s*기준\s*일자|데이터기준일|기준일자?|referenceDate|crtrYmd|infoCrtrYmd|dataCrtrYmd|totCrtrYmd|DATA_STD_DE|DATA_STDR_DE)$", re.I)
FACILITY = re.compile(r"주소|소재지|^(시설|도서관|박물관|미술관|공연장|사업장|업소|상호|기관)명$|addr|adres|rdnm|LOTNO|ROAD_?NM|BPLC_NM|BIZPLC_NM|place_nm|fcltyNm|FCLTY_NM|lbrryNm|LBRRY_NM", re.I)
DONG = re.compile(r"읍면동|행정동|법정동|^동\s*명$|^dongNm$|admmCd|^emd", re.I)
SGG = re.compile(r"시군구|시군\s*명|자치구|구군|^sgg|signgu|sigungu|^SIGUN_", re.I)
SIDO = re.compile(r"^시도|^지역$|ctpv|^sido|^지역명$", re.I)


def columns(meta, d):
    """받은 표의 칸 이름: meta 의 '남긴 칸'·'남긴칸' → 없으면 list.csv·latest.csv.gz 첫 줄."""
    for k in ("남긴 칸", "남긴칸"):
        v = meta.get(k)
        if isinstance(v, list) and v:
            return [str(x).strip() for x in v]
    p = table(d)
    if not p:
        return []
    try:
        with opener(p) as f:
            return [x.strip() for x in next(csv.reader(f), [])]
    except (OSError, ValueError, csv.Error, EOFError):
        return []


def table(d):
    for n in ("list.csv", "list.csv.gz", "latest.csv.gz"):
        p = os.path.join(d, n)
        if os.path.exists(p):
            return p
    return ""


def opener(p):
    return gzip.open(p, "rt", encoding="utf-8-sig", newline="") if p.endswith(".gz") else open(p, encoding="utf-8-sig", newline="")


def years_in(v):
    """글자에서 읽힌 연도들. '2016~2025'·'FY1992~FY2024'·'2023-04~2024-03' 은 사이 해도 넣는다. 자료의 연도가 아닌 말(빈 해, 빠진 도, 원천 고친 날)은 뺀다."""
    t = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v or "")
    t = re.sub(r"빈 해[^)]*|원천 고침[^)]*|\(\d{4} 빠진[^)]*", "", t)
    out = {int(x) for x in YEAR.findall(t)} | {int(x) for x in YEAR6.findall(t)}
    for a, b in RANGE.findall(t):
        if int(a) <= int(b):
            out |= set(range(int(a), int(b) + 1))
    return out


def span(ys):
    """이어진 해는 '2016~2025', 사이가 빈 해가 있고 다섯 해 이하면 '2022·2024', 더 많으면 처음~끝."""
    if not ys:
        return ""
    a, b = min(ys), max(ys)
    if a == b:
        return str(a)
    if len(ys) != b - a + 1 and len(ys) <= 5:
        return "·".join(str(y) for y in sorted(ys))
    return f"{a}~{b}"


def column_years(d, col):
    """연도 칸의 값(서로 다른 연도). 칸이 비었거나 연도가 아니면 빈 집합."""
    out = set()
    p = table(d)
    if not p:
        return out
    try:
        with opener(p) as f:
            for r in csv.DictReader(f):
                m = re.match(r"\s*((?:19[5-9]|20[0-4])\d)(?!\d)", str(r.get(col) or ""))
                if m:
                    out.add(int(m.group(1)))
    except (OSError, ValueError, csv.Error, EOFError):
        return set()
    return out


def year_range(meta, title, basis, cols, d):
    """연도 범위. 먼저 읽힌 것 하나를 쓴다: meta 연도·기간·연도별 → 연도 칸 값 → 원천이 준 기준일 글자 → 칸 이름 → 자료 이름."""
    for k in ("연도", "기간", "연도별", "연도별 줄", "결과표 연도"):
        v = meta.get(k)
        ys = years_in(list(v) if isinstance(v, dict) else v)   # {연도: 값} 이면 연도만
        if ys:
            return span(ys)
    c = next((x for x in cols if YEAR_COL.match(x)), "")
    if c:
        ys = column_years(d, c)
        if ys:
            return span(ys)
    given = basis if not str(basis).startswith(("수집 시점", "줄마다", "표마다", "글마다")) else ""
    ys = years_in(given)
    if len(ys) > 1 or (ys and re.search(r"실적|조사|연도|회계", str(given))):   # 날짜 하나(파일 수정일)는 자료의 연도가 아님
        return span(ys)
    ys = set().union(*[years_in(x) for x in cols]) if cols else set()
    if ys:
        return span(ys)
    t = re.sub(r"id\s*\d+", "", str(title))
    ys = years_in(t)
    if ys and re.search(r"\d{4}\s*~\s*\)", t):   # '(…, 2020~)' 처럼 지금까지 이어지는 자료는 수집한 해까지
        ys |= set(range(min(ys), max(years_in(meta.get("수집일")) | ys) + 1))
    return span(ys)


def space_unit(meta, cols, coded, fill=""):
    if fill:
        return fill
    if any(FACILITY.search(c) for c in cols):
        return "시설"
    if any(DONG.search(c) for c in cols):
        return "읍면동"
    if coded or any(SGG.search(c) for c in cols):
        return "시군구"
    if any(SIDO.search(c) for c in cols):
        return "시도·전국"
    return "미확인"


def basis_of(meta, basis, got, cols, n, fill="", d=""):
    """기준일 빈칸 채우기. meta 에 있으면 그대로."""
    if basis not in (None, ""):
        return basis
    for k in ("연도", "기간"):
        v = meta.get(k)
        if isinstance(v, str) and v:
            return v
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            return v[0] if len(v) == 1 else f"{v[0]}~{v[-1]}"
    if fill:
        return fill.replace("{수집일}", str(got or "날짜 모름"))
    if n in (0, "0") or str(meta.get("상태", "")).startswith(("실패", "접속 안 됨")):
        return ""   # 받은 줄이 없는 자료에 날짜를 붙이지 않는다
    c = next((x for x in cols if BASE_YEAR.match(x)), "")   # 문화기반시설 총람 crtrYr 처럼 원천이 준 기준연도 칸
    ys = column_years(d, c) if c and d else set()
    if ys:
        return f"{span(ys)}년({c} 칸)"
    c = next((x for x in cols if ROW_DATE.match(x)), "")
    if c:
        return f"줄마다 다름({c} 칸)"
    if got and ("호출주소" in meta or "원천전체건수" in meta):
        return f"수집 시점({got})"
    return ""


def is_private(meta, folder, conf):
    m = meta.get("비공개로 옮김")
    if isinstance(m, dict) and m.get("그대로 둠"):
        return ""
    return "예" if m or folder in set(conf.get("더 옮길 자료") or []) else ""


def load_conf(root):
    try:
        return json.load(open(os.path.join(root, "catalog", "private_move.json"), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


# ── 후보 ↔ 색인 대조표 ──
CAND_COLS = ["pk", "이름", "판정", "폴더", "건수", "상태", "쓰는 곳", "메모"]


def candidate_rows(cands, index):
    """후보 pk(공공데이터포털 목록번호)를 색인의 원천 주소·폴더 이름과 잇는다. 여러 폴더면 건수 합과 폴더들을 적는다."""
    by = {}
    for r in index:
        ks = set(re.findall(r"data\.go\.kr/data/(\d{6,})", str(r.get("원천", ""))))
        m = re.match(r"(\d{6,})(?:-|$)", str(r.get("폴더", "")).rstrip("/").split("/")[-1])
        if m:
            ks.add(m.group(1))
        for k in ks:
            by.setdefault(k, []).append(r)
    out = []
    for c in cands:
        rs = by.get(str(c.get("pk", "")), [])
        nums = [int(r["건수"]) for r in rs if str(r.get("건수", "")).isdigit()]
        if not rs:
            v = "후보만"
        elif sum(nums) > 0:
            v = "받음"
        elif all(str(r.get("상태", "")).startswith(("실패", "접속 안 됨")) for r in rs):
            v = "못 받음"
        elif len(nums) < len(rs):
            v = "받음(건수 모름)"
        else:
            v = "0줄"
        fs = [f"{r.get('저장소')}/{r.get('폴더')}" for r in rs]
        out.append({"pk": c.get("pk", ""), "이름": c.get("이름", ""), "판정": v,
                    "폴더": " · ".join(fs[:3]) + (f" 외 {len(fs) - 3}" if len(fs) > 3 else ""), "건수": sum(nums) if rs else "",
                    "상태": " / ".join(sorted({str(r.get("상태", "")) for r in rs})), "쓰는 곳": c.get("쓰는 곳", ""), "메모": c.get("메모", "")})
    return out


def write_candidates(root, index):
    try:
        cands = json.load(open(os.path.join(root, "catalog", "candidates.json"), encoding="utf-8-sig"))["candidates"]
    except (OSError, ValueError, KeyError):
        return {}
    rows = candidate_rows(cands, index)
    with open(os.path.join(root, "catalog", "candidates_status.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAND_COLS)
        w.writeheader()
        w.writerows(rows)
    out = {}
    for r in rows:
        out[r["판정"]] = out.get(r["판정"], 0) + 1
    return out
