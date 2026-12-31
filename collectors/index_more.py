"""색인 넓히기(2026-12-25): 칸 이름 꼬리표 · 살펴볼 것(질 표시) · 든 지역. 망 요청 없음. unify.py 가 색인을 쓰기 바로 앞에 부른다.

색인(catalog/all_index.json)에 더하는 칸(뜻은 docs/색인-칸-설명.md):
- 칸 수            : 자료의 표들에서 모은 서로 다른 칸 이름 수
- 꼬리표           : 칸 이름을 catalog/tag_rules.json 에 대서 단 뜻(ISBN / 대출 권수 / 달마다 …)
- 자료 연도        : 자료가 말하는 가장 늦은 해. '연도 근거' 에 어디서 읽었는지 적는다(기준일 칸 → 연도 칸 → 연도 범위 → 원천 수정일 → 수집 시점)
- 시군구 수, 부천  : by_sigungu.csv 에 든 서로 다른 시군구 수. 부천은 '시군구 표'(표에 부천시 줄) / '이름'(자료 이름) / '본문 글자'(표 어딘가에 '부천' 글자)
- 같은 자료        : 내용이 완전히 같은 자료 묶음의 대표 폴더(대표 자신도 자기 폴더를 적음)
- 살펴볼 것        : 받지 못함 · 합성데이터 · 0줄 · 빈 파일 · 표로 못 풂 · 정리본 비공개 · 글자 깨짐 · 칸 하나 · 일부만 · 엑셀 한도에서 잘림(어림) · 건수는 가장 큰 표만 · 겹침 · 오래됨 · 머리글 의심(어림) · 앞선 판의 표(어림). 근거가 자료에서 바로 나오는 것만, 점수는 매기지 않는다
함께 쓰는 것: catalog/index_columns.csv — 자료마다 칸 이름 목록(한 줄 = 자료 하나). docs/catalog.html 이 칸 이름으로 찾을 때만 읽는다.

지키는 것
- 비공개로 옮긴 우리 자료(private_move.json)는 unify 가 도는 동안 잠깐 되돌려져 있어도 열지 않는다. 공개 쪽 meta.json 에 이미 적힌 것만 쓴다.
- 비공개 저장소(culture-files·culture-standard)의 칸 이름은 이용조건이 '제한 없음'이거나 '출처표시'(제0·1유형)인 자료만 옮긴다. 나머지는 꼬리표만.
- 칸 이름이 아니라 값이 머리글 자리에 온 것으로 보이면(날짜·전화·주소 모양) 칸 이름을 싣지 않는다.
"""
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import struct
import sys
import time
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import index_cols as X  # noqa: E402

CELLS = ["칸 수", "꼬리표", "자료 연도", "연도 근거", "시군구 수", "부천", "같은 자료", "살펴볼 것"]
OLD = 5                       # 올해에서 이만큼 넘게 지난 자료를 '오래됨'으로 적는다(2026년이면 2021년까지)
EMPTY = 100                   # 원본이 이보다 작고(바이트) 표가 없으면 빈 파일로 본다
MANY = 60                     # 표가 이보다 많은 폴더는 내용 지문을 셈하지 않는다(서로 겹칠 일이 없는 큰 묶음)
OPEN = re.compile(r"제한 없음|출처표시 \(제 1유형\)|자유이용 \(제 0유형\)|공공누리 제1유형")
CLOSED = re.compile(r"변경\s*금지|상업적 이용\s*금지|비영리|제3자 권리|제\s*[234]\s*유형")
UNNAMED = re.compile(r"^칸\d+$")
VALUE = re.compile(r"\d{2,4}-\d{3,4}-\d{4}|@[\w-]+\.|^https?:|^\d{4}[-./]\d{1,2}[-./]\d{1,2}$|^-?\d+\.\d+$|^\d{5,}$|(?:로|길)\s?\d+(?:-\d+)?(?:번지)?$")
BASE_DATE = re.compile(r"^(?:(?:데이터|자료|제공)?(?:작성|제공)?기준(?:일자?|년월일?|연월일?)|reference_?date|(?:info|data_?|tot)?crtr_?ymd|DATA_STDR?_DE|statsYm)(?:\(.*\))?$", re.I)
YEAR_COL = re.compile(r"^(?:연도?|년도|기준년|(?:기준|회계|통계|조사|사업|평가|공시|시행|집계|발생|대상|개최|수상|선정)_?(?:연도|년도)|(?:crtr|fscl|std|sum|base)_?(?:yy|yr|year)|yyyy|year)$", re.I)
WIDE_YEAR = re.compile(r"^((?:19[5-9]|20[0-4])\d)(?:년도?)?(?:$|[_\-/ (]|\d{1,2}월)|_((?:19[5-9]|20[0-4])\d)년?$")
YEAR_AT = re.compile(r"\s*((?:19[5-9]|20[0-4])\d)(?!\d)|\s*((?:19[5-9]|20[0-4])\d)(?=(?:0[1-9]|1[0-2])(?:[0-3]\d)?(?!\d))")
BUCHEON = re.compile(r"(?:(?<![가-힣])|(?<=경기)|(?<=경기도))부천(?!연)")
SYNTHETIC = re.compile(r"합성\s*데이터|\(합성\)")     # 이름에 스스로 적은 것만. 원천이 진짜 값을 닮게 지어낸 자료(2027-01-01)
LOOK = 40_000_000             # 날짜·연도 칸을 읽는 앞부분 크기(글자). 이보다 큰 표는 여기까지만 읽는다


def norm(c):
    return re.sub(r"[\s\ufeff]+", "", str(c or ""))


# ── 꼬리표 ──
def load_tags(root):
    try:
        with open(os.path.join(root, "catalog", "tag_rules.json"), encoding="utf-8-sig") as f:
            rules = json.load(f)["꼬리표"]
    except (OSError, ValueError, KeyError):
        return []
    return [(r["이름"], re.compile(r["칸"], re.I), re.compile(r["빼기"], re.I) if r.get("빼기") else None) for r in rules]


def tags_of(cols, tags):
    names = [c for c in map(norm, cols) if c and len(c) <= 60]
    if {"화", "수", "목"} <= set(names):          # 요일마다 칸이 있는 표의 '월'·'일' 은 달·날짜가 아니다
        names = [c for c in names if c not in ("월", "일")]
    return [t for t, a, b in tags if any(a.search(c) and not (b and b.search(c)) for c in names)]


# ── 표 읽기 ──
def tables(d):
    """폴더(하위까지)의 csv 표. 밑줄로 시작하는 상태 파일과 시군구 집계는 뺀다. 하위에 meta.json 이 있으면 다른 자료라 들어가지 않는다."""
    out = []
    for dp, ds, fs in os.walk(d):
        ds[:] = sorted(x for x in ds if not x.startswith(("_", ".")) and not os.path.exists(os.path.join(dp, x, "meta.json")))
        out += [os.path.join(dp, f) for f in sorted(fs) if f.endswith((".csv", ".csv.gz")) and not f.startswith(("_", ".")) and f != "by_sigungu.csv"]
    return out


def header(p):
    try:
        with X.opener(p) as f:
            return [x.strip() for x in next(csv.reader(f), [])]
    except (OSError, ValueError, csv.Error, EOFError):
        return []


def first_year(v):
    m = YEAR_AT.match(str(v or ""))
    return int(m.group(1) or m.group(2)) if m else 0


def scan(p):
    """표 하나: 내용 지문, 줄이 있는지, 기준일 칸·연도 칸의 가장 늦은 해, '부천' 글자. 못 읽으면 None."""
    try:
        with open(p, "rb") as f:
            b = f.read()
        if p.endswith(".gz"):
            b = gzip.decompress(b)
        if b.startswith(b"\xef\xbb\xbf"):
            b = b[3:]
        head = next(csv.reader(io.StringIO(b[:200_000].decode("utf-8", "replace"), newline="")), [])
        out = {"지문": hashlib.sha256(b).hexdigest(), "칸": [h.strip() for h in head], "줄바꿈": b.count(b"\n"), "기준일": 0, "연도": 0, "부천": False, "깨짐": b.count(b"\xef\xbf\xbd")}
        if "부천".encode() in b:
            out["부천"] = any(BUCHEON.search(line.decode("utf-8", "replace")) for line in b.split(b"\n") if "부천".encode() in line)
        di = [i for i, h in enumerate(head) if BASE_DATE.match(norm(h))]
        yi = [i for i, h in enumerate(head) if YEAR_COL.match(norm(h))]
        rows = csv.reader(io.StringIO(b[:LOOK].decode("utf-8", "replace"), newline=""))
        next(rows, None)
        if not di and not yi:
            out["빈 표"] = not any(any(x.strip() for x in r) for r in rows if r)
            return out
        got, ds, ys = False, set(), set()
        for r in rows:
            got = got or any(x.strip() for x in r)
            ds.update(r[i] for i in di if i < len(r))
            ys.update(r[i] for i in yi if i < len(r))
        out["빈 표"] = not got
        this = dt.date.today().year
        out["기준일"] = max((y for y in map(first_year, ds) if y <= this), default=0)      # 앞날로 잘못 적힌 기준일은 보지 않는다
        out["연도"] = max((y for y in map(first_year, ys) if y <= this + 1), default=0)
        return out
    except (OSError, ValueError, EOFError, csv.Error, struct.error):
        return None


def scan_all(paths, workers=None):
    paths = sorted(paths, key=lambda p: -os.path.getsize(p))
    n = workers or min(4, os.cpu_count() or 1)
    if n < 2 or len(paths) < 200:
        return {p: scan(p) for p in paths}
    with Pool(n) as pool:
        return dict(zip(paths, pool.map(scan, paths, chunksize=8)))


# ── 칸 이름 ──
def meta_columns(m):
    """meta.json 에 적힌 칸 이름(표가 여럿이면 표마다)."""
    out = []
    for k in ("남긴 칸", "남긴칸"):
        if isinstance(m.get(k), list):
            out += m[k]
    for t in m.get("표 목록") or []:
        if isinstance(t, dict) and isinstance(t.get("칸"), list):
            out += t["칸"]
    return out


def uniq(cols):
    out = {}
    for c in cols:
        c = re.sub(r"\s+", " ", str(c or "")).strip()
        if c:
            out.setdefault(norm(c), c)
    return list(out.values())


def bad_header(cols):
    """머리글 자리에 값이 온 듯한가(어림): 이름 없는 칸('칸3')이 절반 이상이거나, 날짜·전화·소수·주소 모양의 칸 이름이 있음."""
    if not cols:
        return ""
    if any(VALUE.search(norm(c)) for c in cols):
        return "값"
    return "이름 없음" if sum(bool(UNNAMED.match(norm(c))) for c in cols) * 2 >= len(cols) else ""


def may_show(repo, lic):
    """칸 이름을 공개 색인에 옮겨도 되나. 우리 저장소 것은 이미 공개, 비공개 저장소 것은 이용조건이 열린 자료만."""
    return repo == "gov-lib-data" or (bool(OPEN.search(str(lic))) and not CLOSED.search(str(lic)))


# ── 지역 ──
JOINED = {"광주광역시": "전남광주통합특별시", "전라남도": "전남광주통합특별시"}   # 코드표(주민등록 인구)가 새 이름으로 적힌 때만 쓴다
RENAMED = {("인천광역시", "남구"): "미추홀구"}


class Region:
    """시도·시군구 글자를 시군구 하나로. 원천마다 '경기도 / 부천시 소사구', '부천시 / 길주로', '경기도 / 경기도 부천시' 처럼 달라 이어 붙인 글에서 아는 이름을 찾는다."""

    def __init__(self, codes, norm_sido, norm_sgg):
        self.codes, self.sgg, self.memo = codes, norm_sgg, {}
        has = {sd for sd, _sg in codes.by}
        self.sido = lambda v: JOINED[norm_sido(v)] if JOINED.get(norm_sido(v)) in has else norm_sido(v)
        self.of = {}
        for (sd, sg), c in codes.by.items():
            self.of.setdefault(sd, []).append((sg, c))
        for v in self.of.values():
            v.sort(key=lambda x: -len(x[0]))

    def __call__(self, sido, sgg):
        k = (sido or "", sgg or "")
        if k not in self.memo:
            self.memo[k] = self._find(*k)
        return self.memo[k]

    def _find(self, sido, sgg):
        sd = self.sido(sido)
        c = self.codes.by.get((sd, RENAMED.get((sd, sgg.strip())) or self.sgg(sd, sgg)), "")
        if c:
            return c
        text = re.sub(r"\(미상\)", "", f"{sido} {sgg}").strip()
        glued = next((x for x in self.of if text.startswith(x) and len(text) > len(x) and text[len(x)] != " "), "")
        text = f"{glued} {text[len(glued):]}" if glued else text      # '경기도부천시길주로'
        m = re.match(r"[가-힣]+", text)
        if not m:
            return ""
        first = self.sido(m[0])
        if first == "세종특별자치시":
            return self.codes.by.get((first, first), "")
        if first in self.of:
            rest = text[m.end():].strip()
            while rest and self.sido(re.match(r"\S+", rest)[0]) == first:      # '경기도 / 경기도 부천시'
                rest = re.sub(r"^\S+\s*", "", rest)
            for sg, c in self.of[first]:
                if rest.startswith(sg):
                    return self.codes.by.get((first, self.sgg(first, sg)), c)   # '용인시 처인구' 는 용인시로
            return self.codes.unique.get(rest, "")                              # 도가 바뀐 곳(경상북도 군위군 → 대구)
        word = re.match(r"[가-힣]+?(?:시|군|구)(?=$|\s|[가-힣]+(?:구|로|길|동|읍|면))", text)
        return self.codes.unique.get(word[0], "") if word else ""


def regions(path, region):
    """by_sigungu.csv 에 값이 0 보다 큰 줄이 있는 시군구 코드 모음."""
    out = set()
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                v = str(r.get("값") if "값" in r else r.get("총인구") or "").strip()
                if v in ("", "0", "0.0"):
                    continue
                c = region(r.get("시도"), r.get("시군구"))
                if c:
                    out.add(c)
    except (OSError, ValueError, csv.Error):
        return set()
    return out


# ── 자료 연도 ──
def year_of(row, cols, scans, this):
    """(가장 늦은 해, 어디서 읽었나). 자료 안에서 읽은 것이 먼저고, 원천 파일을 고친 날은 자료의 해가 아닐 수 있어 맨 뒤."""
    ok = [s for s in scans if s]
    d, y = max((s["기준일"] for s in ok), default=0), max((s["연도"] for s in ok), default=0)
    w = 0 if bad_header(cols) == "값" else max((int(m.group(1) or m.group(2)) for m in (WIDE_YEAR.search(norm(c)) for c in cols) if m), default=0)
    w = w if w <= this + 1 else 0
    best = max(d, y, w)
    if best:
        return best, "기준일 칸" if best == d else "연도 칸" if best == y else "칸 이름의 연도"
    ys = [int(x) for x in re.findall(r"\d{4}", str(row.get("연도 범위") or ""))]
    if ys and max(ys) <= this + 1:
        return max(ys), "연도 범위"
    basis = str(row.get("기준일") or "")
    m = re.search(r"(?<!\d)((?:19[5-9]|20[0-4])\d)", basis)
    if m and int(m[1]) <= this:
        if basis.startswith("수집 시점"):
            return int(m[1]), "수집 시점"
        return int(m[1]), "원천 수정일" if row["저장소"] == "culture-files" else "기준일"
    return "", ""


# ── 살펴볼 것 ──
FULL_SHEET = (65535, 1048575)      # .xls 65,536줄, .xlsx 1,048,576줄에서 머리글 한 줄을 뺀 수


def notes(row, m, cols, scans, year, src, this):
    out = []
    st, n = str(row.get("상태") or ""), row.get("건수")
    ok = [s for s in scans if s]
    failed = st.startswith(("실패", "접속 안 됨", "키 없음", "meta 없음"))
    if failed:
        out.append("받지 못함")
    if SYNTHETIC.search(str(row.get("자료") or "")):      # 2027-01-01: 원천이 진짜 값을 닮게 지어낸 자료. 실적·통계로 쓰면 안 된다
        out.append("합성데이터(실제 값 아님)")
    size = m.get("크기")
    if str(m.get("정리본") or "") == "공개 안 함":
        out.append("정리본 비공개(변경금지)" if "변경금지" in str(m.get("정리본 안 둔 이유")) else "정리본 비공개(개인정보)")
        if n in (0, "0"):
            out.append("0줄")
    elif not ok and "지문" in m and isinstance(size, int) and size < EMPTY:
        out.append(f"빈 파일({size}바이트)")
    elif st.startswith("성공(원본만)") and not ok:
        kind = re.search(r"\.(\w+)$", str(m.get("원본") or ""))
        out.append(f"표로 못 풂({kind[1].lower()})" if kind else "표로 못 풂")
    elif not failed and (n in (0, "0") or (ok and all(s["빈 표"] for s in ok))):
        out.append("0줄")
    if any("\ufffd" in c for c in cols) or any(s["깨짐"] > 2 * s["줄바꿈"] for s in ok if s["줄바꿈"]):
        out.append("글자 깨짐")
    if st.startswith("성공(원본만)") and ok:      # 새로 받은 원본은 못 풀었는데 표가 있으면 앞서 받은 판의 표다
        out.append("앞선 판의 표(어림)")
    if len(cols) == 1:
        out.append("칸 하나")
    whole = m.get("원천전체건수")
    if st.startswith("일부"):      # 상태가 '성공'인데 원천 전체보다 적은 것(인허가)은 문 닫은 곳을 일부러 뺀 것이라 적지 않는다
        out.append(f"일부만({n:,}/{whole:,}줄)" if isinstance(whole, int) and isinstance(n, int) and 0 < n < whole else "일부만")
    if n in FULL_SHEET:      # 2026-12-28: 머리글을 빼면 엑셀 한 장이 담는 줄 수와 똑같음. 원천이 엑셀로 저장하며 뒤가 잘렸을 수 있다
        ls = [t["줄"] for t in m.get("표 목록") or [] if isinstance(t, dict) and t.get("파일") and isinstance(t.get("줄"), int)]
        if len(ls) > 1:      # 2026-12-29: 원천이 한 장이 차서 다음 장(파일)으로 나눠 올린 것일 수 있다. 받은 표가 더 있으면 '잘림' 대신 모두 몇 줄인지 적는다
            out.append(f"건수는 가장 큰 표만({n:,}줄. 표 {len(ls)}개, 모두 {sum(ls):,}줄)")
        else:
            out.append(f"엑셀 한도에서 잘림(어림, {n:,}줄)")
    head = bad_header(cols)
    if head:
        out.append("머리글 의심(어림)")
    if year and year <= this - OLD:
        out.append(f"오래됨({year}년, {src})")
    return out


# ── 겹친 자료 ──
def same_groups(items):
    """[(열쇠들, 줄)] → 내용이 완전히 같은 묶음. 정리한 표들의 지문이 모두 같거나, 표로 못 푼 것은 원본 파일의 지문이 같을 때."""
    by = {}
    for key, row in items:
        if key:
            by.setdefault(key, []).append(row)
    return [v for v in by.values() if len(v) > 1]


def content_key(row, m, scans):
    ok = [s for s in scans if s]
    if ok:
        if len(ok) != len(scans) or len(ok) > MANY or all(s["빈 표"] for s in ok):
            return ""
        return "표:" + ",".join(sorted(s["지문"] for s in ok))
    if not scans and row["저장소"] == "culture-files" and m.get("지문") and (m.get("크기") or 0) >= EMPTY and str(row.get("상태") or "").startswith("성공"):
        return f"원본:{m['지문']}:{m.get('크기')}"
    return ""


def enrich(root, work, codes, norm_sido, norm_sgg, now=None, workers=None, log=print):
    """work = [(색인 줄, meta, 폴더 길, 열지 않을 자료인가)]. 색인 줄에 CELLS 를 채우고 catalog/index_columns.csv 를 쓴다."""
    t0 = time.time()
    this = (now or dt.datetime.now(dt.timezone.utc)).year
    tags, region = load_tags(root), Region(codes, norm_sido, norm_sgg)
    files = {id(row): [] if closed else tables(d) for row, _m, d, closed in work}
    got = scan_all([p for v in files.values() for p in v], workers)
    bucheon = codes.by.get(("경기도", "부천시"), "")
    lines, keys, count = [], [], {}
    for row, m, d, closed in work:
        row.update({c: "" for c in CELLS})
        try:
            ps = files[id(row)]
            scans = [got[p] for p in ps]
            cols = uniq(meta_columns(m) + [c for s in scans if s for c in s["칸"]])
            tg = tags_of(cols, tags)
            year, src = year_of(row, cols, scans, this)
            rs = set() if closed else regions(os.path.join(d, "by_sigungu.csv"), region)
            title = str(row.get("자료"))
            bc = "시군구 표" if bucheon and bucheon in rs else "이름" if BUCHEON.search(title) else "본문 글자" if any(s and s["부천"] for s in scans) else ""
            row.update({"칸 수": len(cols) or "", "꼬리표": " / ".join(tg), "자료 연도": year, "연도 근거": src,
                        "시군구 수": len(rs) or "", "부천": bc, "살펴볼 것": notes(row, m, cols, scans, year, src, this)})
            keys.append((content_key(row, m, scans), row))
            if cols:
                show = may_show(row["저장소"], row.get("이용조건")) and bad_header(cols) != "값"
                lines.append([row["저장소"], row["폴더"], len(cols), " / ".join(tg), " | ".join(c.replace("|", "/")[:60] for c in cols) if show else ""])
        except Exception as e:  # noqa: BLE001  한 자료 때문에 색인 전체가 멈추지 않게
            log(f"::warning::색인 넓히기 {row.get('폴더')}: {type(e).__name__} {e}")
            row["살펴볼 것"] = row["살펴볼 것"] or []
    for g in same_groups(keys):
        lead = sorted(g, key=lambda r: (r["저장소"] != "gov-lib-data", r["폴더"]))
        lead = max(lead, key=lambda r: str(r.get("기준일") or "") if re.match(r"\d{4}-", str(r.get("기준일") or "")) else "")   # 원천이 가장 늦게 고친 것이 대표
        for r in g:
            r["같은 자료"] = f"{lead['저장소']}/{lead['폴더']}"
            r["살펴볼 것"].append(f"겹침({len(g)}곳이 같은 내용)")
    for row, *_ in work:
        for x in row["살펴볼 것"]:
            k = x.split("(")[0]
            count[k] = count.get(k, 0) + 1
        row["살펴볼 것"] = " / ".join(row["살펴볼 것"])
    with open(os.path.join(root, "catalog", "index_columns.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["저장소", "폴더", "칸 수", "꼬리표", "칸 이름"])
        w.writerows(sorted(lines))
    log(f"색인 넓히기: 표 {len(got):,}개, 칸 이름 있는 자료 {len(lines):,}, 부천 {sum(1 for r, *_ in work if r['부천']):,}, 살펴볼 것 {json.dumps(count, ensure_ascii=False)}, {time.time() - t0:.0f}초")
    return count
