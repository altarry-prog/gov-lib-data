"""색인(catalog/all_index.json) 칸 넓히기와 후보 대조표(2026-12-23 목록 세션, 과제 H45). 망 요청 없음. unify.py 가 부른다.

더하는 칸(뜻은 docs/색인-칸-설명.md):
- 기준일 빈칸 규칙 : meta 에 기준일이 없을 때만 채운다. 원천이 준 날짜로 꾸미지 않고 어떻게 정한 것인지 글자로 드러낸다.
    1) meta 의 '연도'·'기간'(글자)  2) catalog/meta_fill.json '기준일'  3) 기준연도 칸의 값, 없으면 줄마다 기준일자 칸이 있으면 '줄마다 다름(칸 이름)'
    4) 목록 API(호출주소·원천전체건수 칸이 있는 meta)는 '수집 시점(수집일)'. 받은 줄이 0 이면 채우지 않는다.
- 공간 단위 : 한 줄이 가리키는 곳 — 시설 / 읍면동 / 시군구 / 시도·전국 / 표마다 다름 / 해당 없음(글·문서 목록) / 미확인 (meta_fill '공간 단위'가 먼저, 다음 칸 이름 어림)
- 연도 범위 : '2019', '2016~2025', 사이가 비면 '2022·2024'. meta 글자·연도 칸 값·칸 이름·자료 이름에서 연도가 읽힐 때만, 아니면 빈칸
- 코드 붙은 줄 : 시군구 한 표(data/unified/by_sigungu.csv)에 시군구코드가 붙어 들어간 줄 수
- 비공개로 옮김 : '예' 면 본문은 비공개 Release 에 있고 공개 쪽에는 meta 만
건수(2026-12-24): meta 의 건수가 {이름: 수} 표여도 색인에는 수 하나로 적는다(count_of·count_at). 표로 두면 변경 기록이 크게 준 자료를 못 잡는다.
과제 후보 대조(2026-12-24): catalog/candidates_tasks.json(과제 H14·H21 의 후보와 받은 폴더)을 같은 대조표 뒤에 붙인다.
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
FACILITY = re.compile(r"주소|소재지|^(시설|도서관|박물관|미술관|공연장|사업장|업소|상호|기관)명$|addr|adres|rdnm|LOTNO|ROAD_?NM|BPLC_NM|BIZPLC_NM|place_nm|fcltyNm|FCLTY_NM|lbrryNm|LBRRY_NM|^fcltsNm$|^culName$|^pblibNm$|^LIBRARY_ID$|^(LC|locplc|FCLTY_LC)$", re.I)
# 물건·글·작품을 한 줄씩 적은 목록(2026-12-24). 곳을 가리키는 칸이 하나도 없을 때만 자료 이름으로 가린다. 통계·현황·신청처럼 수를 세는 자료 이름이면 쓰지 않는다
ITEMS = re.compile(r"문화유산\(|소장품|소장유물|소장자료|유물|추천도서|권장도서|읽을만한책|세종도서|새로들어온책|신간|희망도서|도서정보|도서 현황|_도서\(|전자책|출판물|보고서|정책연구|평가통계연구|논총|정책동향|보도자료|시정뉴스|저작물|사진|영상 정보|비디오물 등급분류|음원|구술|해설서|향토지|생물도감|사서의 책장|이미지")
# 책·작품을 적은 칸(2026-12-27)과 문화데이터광장 공통 틀의 칸(글·작품·행사 한 건이 한 줄). 곳을 가리키는 칸이 없을 때만 본다
ITEM_COL = re.compile(r"^(서명|도서명|책이름|청구기호|ISBN|작품명|collectionDb|localId|LOCAL_ID)$", re.I)
# 곳을 가리키는 다른 이름의 칸과 글 목록의 칸(2026-12-28). 위의 것으로 못 정한 자료에만 본다
PLACE_COL = re.compile(r"^(장소|위치|장소\s?명|(교육|강의|강습|행사|공연|전시|개최|대회|운영|이용)\s?장소|도서관|시설|센터|센터명|(시설|도서관)\s?구분|(사용|대관)\s?시설|업장명|공연장|전시실|체육관|경기장|경기장명|관명)$|도서관명$|시설명$")
POST_COL = re.compile(r"^(제목|글제목|게시글?\s?제목|콘텐츠명|콘텐츠\s?제목|논문명|저자|파일명|질문|검색어|키워드|상품명|브랜드명)$")
# 띄어 쓴 칸 이름('시 설 명'·'소 재 지')과 위에서 못 읽은 이름의 칸(2026-12-29). 앞의 규칙으로 모두 못 정한 자료에만, 띄어쓰기를 없앤 이름으로 본다
SGG_LATE = re.compile(r"^(시군|시군별|군구|군구명|군구별|소재군구|지자체명)$")
PLACE_LATE = re.compile(r"^(장소명칭|(모임|상세|대관|강좌|상영|촬영|설치)장소|설치위치|(주요)?관광지명|관광지점명|영업장명|개방시설명|베뉴이름|상점가명|시장명|매장명|건물명|시설물명|공원명|사찰명|문화원명|수목원명|식당명|화장실명|도서관이름|역명)$")
POST_LATE = re.compile(r"^((게시물|책|영화|문서|컨텐츠|수록도서|해제|동영상|공지사항|기록물철|전시|작품)제목|제목명|게시글명|게시물명|간행물명|잡지명|영화명|유물명|에셋명|구분설명)$")
# 강좌·행사·대회·전시처럼 한 건이 한 줄인 목록(2026-12-30). 위의 규칙으로 모두 못 정한 자료에만 본다. 어디서 하는지 적은 칸이 있으면 그것이 먼저
PLACE_EVENT = re.compile(r"^((운영|주관|개최|소장|담당)도서관|(평생)?교육기관명?|작은도서관이름|정거장명|사업장|영업장|장소\(지역\)|(impl|edc|event|evnt|pfm)_?place(name)?|place|cors_?plc_?nm|librnm)$", re.I)
EVENT_COL = re.compile(r"^((강좌|강의|강습|프로그램|교육|교육과정|과정|행사|축제|대회|공연|전시|전시회|동아리|동호회|코스)명|(cors|lctre|event|evnt|edu_?crse)_?nm)$", re.I)
COUNTED = re.compile(r"통계 정보|통계정보|집계|건수|이용현황|대출현황")
DONG = re.compile(r"읍면동|행정동|법정동|^동\s*명$|^dongNm$|admmCd|^emd|^[HB]JD_CDE?$", re.I)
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


def count_of(n):
    """건수 하나로. {파일.csv: 줄 수} 표는 더한다. 그 밖의 표는 겹쳐 센 수가 섞일 수 있어(예: '그중 문화') 더하지 않고 빈칸 — meta_fill '건수 칸'으로 정한다."""
    if not isinstance(n, dict):
        return n
    vs = list(n.values())
    ok = vs and all(isinstance(v, int) and not isinstance(v, bool) for v in vs) and all(re.search(r"\.(csv|json)(\.gz)?$", str(k)) for k in n)
    return sum(vs) if ok else ""


def count_at(meta, spec):
    """meta_fill '건수 칸'이 가리키는 수. 칸 이름 그대로, 또는 '결과/*/줄'처럼 안쪽 길(* 는 모두 더함). 목록이면 저마다 읽어 더한다. 하나라도 정수가 아니면 빈칸."""
    if isinstance(spec, list):
        vs = [count_at(meta, x) for x in spec]
        return sum(vs) if vs and all(isinstance(v, int) for v in vs) else ""
    if spec in meta:
        v = meta[spec]
        return v if isinstance(v, int) and not isinstance(v, bool) else ""
    now = [meta]
    for k in str(spec).split("/"):
        if not now or not all(isinstance(x, dict) and (k == "*" or k in x) for x in now):
            return ""
        now = [v for x in now for v in (x.values() if k == "*" else [x[k]])]
    return sum(now) if now and all(isinstance(v, int) and not isinstance(v, bool) for v in now) else ""


def space_unit(meta, cols, coded, fill="", title=""):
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
    if any(PLACE_COL.search(c) for c in cols):
        return "시설"
    if len(cols) > 1 and any(POST_COL.search(c) for c in cols) and not COUNTED.search(str(title)):
        return "해당 없음"
    if cols and (ITEMS.search(str(title)) or any(ITEM_COL.search(c) for c in cols)) and not COUNTED.search(str(title)):
        return "해당 없음"
    tight = [re.sub(r"\s+", "", c) for c in cols]
    for rule, unit in ((FACILITY, "시설"), (DONG, "읍면동"), (SGG, "시군구"), (SGG_LATE, "시군구"), (SIDO, "시도·전국"), (PLACE_COL, "시설"), (PLACE_LATE, "시설"), (PLACE_EVENT, "시설")):
        if any(rule.search(c) for c in tight):
            return unit
    if len(cols) > 1 and any(POST_COL.search(c) or ITEM_COL.search(c) or POST_LATE.search(c) for c in tight) and not COUNTED.search(str(title)):
        return "해당 없음"
    if len(cols) > 1 and any(EVENT_COL.search(c) for c in tight) and not COUNTED.search(str(title)):
        return "해당 없음"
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
    if got and ("호출주소" in meta or "원천전체건수" in meta or str(meta.get("상태", "")).startswith("성공")):   # 2026-12-26: 원천이 수정일을 안 준 파일데이터 18종도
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


def task_rows(tasks, index, kosis=()):
    """과제 문서의 후보(목록번호가 없는 것) ↔ 받은 폴더. 폴더는 사람이 색인에서 찾아 적은 것이고, 판정·건수·상태는 그때그때 색인에서 읽는다.
    'KOSIS 낱말'이 있으면 KOSIS 통계명·표 이름에서 그 낱말이 든 표를 세어 메모에 적는다."""
    by = {f"{r.get('저장소')}/{r.get('폴더')}": r for r in index}
    out = []
    for t in tasks:
        want = t.get("폴더") or []
        rs = [by[f] for f in want if f in by]
        nums = [r["건수"] for r in rs if isinstance(r.get("건수"), int)]
        word = t.get("KOSIS 낱말", "")
        k = sum(1 for x in kosis if word in x) if word else 0
        if not rs:
            v = "KOSIS 표 있음" if k else ("색인에 없음" if want else "후보만")
        elif t.get("일부만"):
            v = "일부만"
        elif sum(nums) > 0:
            v = "받음"
        else:
            v = "받음(건수 모름)" if len(nums) < len(rs) else "0줄"
        note = " / ".join(x for x in (t.get("메모", ""), f"KOSIS 통계명·표 이름에 '{word}' {k}개" if word else "") if x)
        out.append({"pk": "", "이름": t.get("이름", ""), "판정": v, "폴더": " · ".join(want[:3]) + (f" 외 {len(want) - 3}" if len(want) > 3 else ""),
                    "건수": sum(nums) if rs else "", "상태": " / ".join(sorted({str(r.get("상태", "")) for r in rs})),
                    "쓰는 곳": f"과제 {t.get('과제', '')}", "메모": note})
    return out


def load_tasks(root):
    try:
        tasks = json.load(open(os.path.join(root, "catalog", "candidates_tasks.json"), encoding="utf-8-sig"))["후보"]
    except (OSError, ValueError, KeyError):
        return [], []
    try:
        with open(os.path.join(root, "data", "kosis", "tables.csv"), encoding="utf-8-sig", newline="") as f:
            names = [f"{r.get('통계명') or ''} {r.get('표이름') or ''}" for r in csv.DictReader(f)]
    except (OSError, ValueError, csv.Error):
        names = []
    return tasks, names


def write_candidates(root, index):
    try:
        cands = json.load(open(os.path.join(root, "catalog", "candidates.json"), encoding="utf-8-sig"))["candidates"]
    except (OSError, ValueError, KeyError):
        return {}
    tasks, names = load_tasks(root)
    rows = candidate_rows(cands, index) + task_rows(tasks, index, names)
    with open(os.path.join(root, "catalog", "candidates_status.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAND_COLS)
        w.writeheader()
        w.writerows(rows)
    out = {}
    for r in rows:
        out[r["판정"]] = out.get(r["판정"], 0) + 1
    return out
