"""시군구 「정책 근거 묶음」 만들기 — AI 없이, 수집해 둔 공개 자료만으로 수치·비교·출처를 채운 보고서 뼈대.

  python3 tools/bundle.py --all                 # bundles/<시도>/<시군구>.md 전부 + bundles/index.json + bundles/meta.json(자료마다 상태·기준·빈칸 까닭)
  python3 tools/bundle.py --sgg 부천시           # 한 곳만 화면에
  python3 tools/bundle.py --sgg 부천시 --topic 장서

원칙: 수치마다 원천·기준연도를 붙이고, 없는 값은 0 이 아니라 "자료 없음"과 까닭으로, 단위·뜻이 확인 안 된 값은 싣지 않는다.
정보나루·내부 자료는 쓰지 않는다(공개 저장소). 순위는 같은 자료가 있는 곳끼리만 매긴다.
"""
import argparse, csv, json, os, re, statistics, sys
from collections import defaultdict

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "collectors"))
import culture_api as ca  # noqa: E402

DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "bundles")
GWANGJU_GU = {"동구", "서구", "남구", "북구", "광산구"}
RENAMED = {("인천광역시", "남구"): "미추홀구",            # 2018-07 이름 바뀜
           ("인천광역시", "서해구"): "서구", ("인천광역시", "검단구"): "서구"}   # 2026-07 서구가 둘로 나뉨: 둘을 더하면 옛 서구와 꼭 같다
MOVED = {("경상북도", "군위군"): ("대구광역시", "군위군")}   # 2023-07 시도가 바뀜
# 2026-07 옛 중구(영종 뺀 곳)+동구 = 제물포구, 옛 중구의 영종 = 영종구. 새 이름으로 적힌 값은 옛 중구·동구로 나눌 수 없다
SPLIT = {("인천광역시", "제물포구"), ("인천광역시", "영종구")}
SPLIT_OLD = [("인천광역시", "중구"), ("인천광역시", "동구")]
SPLIT_WHY = "원천이 2026-07 바뀐 새 구 이름(제물포구·영종구)으로 적어 옛 중구·동구 값으로 나눌 수 없음"
SIDO_FIX = {"강원도": "강원특별자치도", "전라북도": "전북특별자치도", "제주도": "제주특별자치도", "세종특별시": "세종특별자치시"}


def norm(sido, sgg):
    """시도 이름 통일, "수원시 장안구"·"수원시장안구" 같은 일반구는 시로 합친다(특별·광역시의 자치구는 그대로)."""
    sido = SIDO_FIX.get((sido or "").strip(), (sido or "").strip())
    sgg = (sgg or "").strip()
    if sido.startswith("전남광주"):                          # 2026-07-01 통합: 총람(2024 기준)과 맞추려 옛 시도로 나눈다
        sido = "광주광역시" if sgg in GWANGJU_GU else "전라남도"
    m = re.match(r"^(\S+?시)\s*\S+구$", sgg)
    if m and not sido.endswith(("특별시", "광역시")):
        sgg = m.group(1)
    if sido == "세종특별자치시":                              # 시군구가 없는 단층제: 주소 둘째 낱말은 도로명이다
        sgg = "세종시"
    sgg = RENAMED.get((sido, sgg), sgg)
    return MOVED.get((sido, sgg), (sido, sgg))


FULL_SIDO = sorted(set(ca.SIDO_SHORT.values()) | set(SIDO_FIX) | {"전남광주통합특별시"}, key=len, reverse=True)


def place(sido, sgg, keys):
    """원천이 적은 이름 → 묶음의 시군구. 못 찾으면 None. 뜻이 하나뿐인 잘못 적음만 고친다(2026-12-26, 빠진 시설이 0으로 나가던 것).
    '춘천'(시가 빠짐), '서울특별'(시가 빠짐), '포항시 | 북구'(시도가 빠짐), '강원특별자치도횡성군'(붙여 씀), '부산진구시민공원로'(뒤에 도로명이 붙음)."""
    sido, sgg = (sido or "").strip(), re.sub(r"\s+", " ", (sgg or "").strip())
    tries = [(sido, sgg)]
    for full in FULL_SIDO:
        if sido.startswith(full) and len(sido) > len(full):
            tries.append((full, re.match(r"(\S+?[시군구])?", sido[len(full):]).group(0)))
        elif len(sido) >= 3 and full.startswith(sido) and sido != full:
            tries.append((full, sgg))
    for s, g in tries:
        k = norm(s, g)
        if k in keys or k in SPLIT:
            return k if k in keys else None
        if g and not re.search(r"[시군구]$", g):
            hit = {norm(s, g + e) for e in "시군구"} & set(keys)
            if len(hit) == 1:
                return hit.pop()
            m = re.match(r"^(\S{2,}?[시군구])(?=\S*(?:로|길|번길|읍|면|,)\S*$)", g)
            if m and norm(s, m.group(1)) in keys:
                return norm(s, m.group(1))
    if sido.endswith(("시", "군")):
        hit = [k for k in keys if k[1] == sido]
        if len(hit) == 1:
            return hit[0]
    return None


def is_split(sido, sgg, keys):
    k = norm(sido, sgg)
    return k in SPLIT and k not in keys


def meta(id_):
    try:
        return json.load(open(os.path.join(DATA, id_, "meta.json"), encoding="utf-8"))
    except OSError:
        return {}


def read_csv(path):
    try:
        return list(csv.DictReader(open(path, encoding="utf-8-sig")))
    except OSError:
        return []


def fnum(v):
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


# ── 지표 정의: (키, 이름, 단위, 자료 id, 설명) ──
# 총람 공공도서관 값의 뜻(2026-12-26 확인): 국가도서관통계 결과표와 이름·시도로 이은 도서관마다 맞대 보니 2024년 기준 1,296관, 2023년 기준 1,271관이
# (값이 0 이 아닌 곳 모두) 꼭 같았다. bgtAmt·operBgtDataPhct = 그해 결산액(예산액이 아님), ctmrCnt = 도서관 방문자수, utlzBkCnt = 인쇄자료 대출 권수,
# fcar = 건물 연면적(㎡), fcltLbceCnt = 총 좌석수, clctnBkDataCnt = 국내서+국외서, lbrjCnnmCnt = 정규직 사서직 현원, empCnnmCnt = 정규직 현원.
LIB_SUM = [("lib_cnt", "공공도서관 수", "곳", None), ("clctnBkDataCnt", "인쇄 도서 장서", "권", None),
           ("bgtAmt", "도서관 결산액(인건비+자료구입비+운영비)", "원", None),
           ("operBgtDataPhct", "자료구입비(결산)", "원", None),
           ("lbrjCnnmCnt", "사서직 현원", "명", None), ("crqfOnePstnCnt", "사서 자격 1급", "명", None),
           ("crqfTwoPstnCnt", "사서 자격 2급", "명", None), ("aslbCnt", "준사서", "명", None),
           ("empCnnmCnt", "직원 현원(정규직 전체)", "명", None), ("fcltLbceCnt", "좌석(총 좌석수)", "석", None),
           ("fcar", "시설면적(건물 연면적)", "㎡", None),
           ("ctmrCnt", "도서관 방문자수(한 해)", "명", None), ("utlzBkCnt", "인쇄자료 대출 권수(한 해)", "권", None)]
MONEY = ("bgtAmt", "operBgtDataPhct")                    # 묶음에는 늘 '원'으로 넣는다
# 기준연도(crtrYr)마다 원천의 금액 단위. 국가도서관통계 결산액(천원)과의 비가 2023년은 1,269관 모두 1, 2024년은 1,292관 모두 1,000 이었다
AMOUNT_UNIT = {"2023": "천원", "2024": "원"}
UNIT_WHY = "단위 확인 필요: 총람 새 판의 금액 단위(원·천원)를 확인하지 못해 싣지 않음"
COUNTS = [("chongram-museum", "박물관"), ("chongram-gallery", "미술관"), ("chongram-arts-hall", "문예회관"),
          ("chongram-culture-center", "지방문화원"), ("chongram-culture-house", "문화의집"),
          ("chongram-lvcl", "생활문화센터"), ("chongram-literature", "문학관"), ("chongram-natlib", "국립도서관(총람)"),
          ("kopis-venues", "공연시설(KOPIS)"), ("license-performance-hall", "공연장(지자체 인허가, 영업 중)"),
          ("indie-bookstores", "독립서점"), ("used-bookstores", "중고서점"), ("store_reading", "서점(상가정보)"),
          ("reading-rooms", "공공 열람실"), ("sports-facilities", "공공 체육시설"),
          ("tour-culture-venues", "관광 문화시설"), ("tour-festivals", "축제·행사")]
COUNT_ITEM = {"store_reading": "서점 수"}                 # 한 표에 여러 항목이 든 자료에서 쓸 항목
COUNT_UNIT = {"tour-festivals": "건"}
PARTIAL = {"reading-rooms": "실시간 열람실 정보를 올린 시군구만 실린 자료라, 줄이 없는 것을 0곳으로 볼 수 없음"}   # 나머지는 전국을 다 덮어 줄이 없으면 0
TOPICS = {"장서": ["clctnBkDataCnt", "operBgtDataPhct", "books_pc"], "예산": ["bgtAmt", "operBgtDataPhct", "bgt_pc"],
          "인력": ["lbrjCnnmCnt", "crqfOnePstnCnt", "crqfTwoPstnCnt", "aslbCnt", "empCnnmCnt", "staff_10k"],
          "공간": ["lib_cnt", "fcltLbceCnt", "fcar", "lib_10k", "seat_1k"], "이용": ["ctmrCnt", "utlzBkCnt"],
          "문화": [c[0] for c in COUNTS]}


def load_population():
    """시 전체 줄과 그 아래 일반구 줄이 함께 오면 시 전체 줄만 쓴다(겹쳐 세지 않게). 세종은 시군구 칸이 비어 있다."""
    rows = read_csv(os.path.join(DATA, "population", "by_sigungu.csv"))
    whole, parts = {}, defaultdict(int)
    for r in rows:
        raw = (r.get("시군구") or "").strip()
        if not raw and not (r.get("시도") or "").startswith("세종"):
            continue
        k = norm(r.get("시도", ""), raw)
        n = int(fnum(r.get("총인구")) or 0)
        if raw == k[1]:
            whole[k] = n
        else:
            parts[k] += n
    pop = dict(parts)
    pop.update(whole)
    return pop, meta("population")


def moved(id_, m=None):
    """이용조건 때문에 비공개로 옮긴 자료인가. 수집 직후에는 meta 에 표시가 없을 수 있어 옮길 목록도 본다."""
    x = (meta(id_) if m is None else m).get("비공개로 옮김")
    if isinstance(x, dict) and x.get("그대로 둠"):
        return False
    try:
        conf = json.load(open(os.path.join(ROOT, "catalog", "private_move.json"), encoding="utf-8-sig"))
    except (OSError, ValueError):
        conf = {}
    return bool(x) or f"data/{id_}" in (conf.get("더 옮길 자료") or [])


MOVED_WHY = "원천 이용조건이 분명하지 않아 비공개로 옮긴 자료라 공개 묶음에 싣지 않음. 0곳이라는 뜻이 아님"


def amount_unit(rows):
    """총람 금액 칸의 단위를 기준연도마다 정한다: {연도: (단위 또는 None, 근거)}.
    값의 생김새도 함께 본다. 원 단위 판은 모든 금액이 1,000 의 배수이고 한 관의 가운데값이 몇 억(2024년 695,298,000), 천원 단위 판은 1,000 의 배수가 6%뿐이고
    가운데값이 몇십만(2023년 688,365)이라 천 배 차이가 난다. 확인해 둔 단위와 생김새가 어긋나거나, 새 판의 생김새가 어느 쪽도 아니면 정하지 않는다."""
    by = defaultdict(list)
    for r in rows:
        by[(r.get("crtrYr") or "").strip()].append(r)
    out = {}
    for y, rs in by.items():
        vals = [v for r in rs for v in (fnum(r.get(c)) for c in ("bgtAmt", "lbctCt", "operBgtDataPhct", "operBgtEtcOpct")) if v]
        tot = [v for v in (fnum(r.get("bgtAmt")) for r in rs) if v]
        look = None
        if len(tot) >= 100:
            share, med = sum(v % 1000 == 0 for v in vals) / len(vals), statistics.median(tot)
            look = "원" if share >= 0.99 and med >= 2e7 else "천원" if share < 0.5 and med < 2e7 else "어긋남"
        known = AMOUNT_UNIT.get(y)
        if known and look in (known, None):
            out[y] = (known, "국가도서관통계 결산액과 도서관마다 맞대어 확인")
        elif not known and look in ("원", "천원"):
            out[y] = (look, "값의 크기와 끝자리로 정함(국가도서관통계와 맞대기 전)")
        else:
            out[y] = (None, UNIT_WHY)
    return out


def code_map(rows, keys):
    """총람 시군구코드(sggCd) → 시군구. 공공도서관 목록에서 코드마다 가장 많은 곳."""
    c = defaultdict(lambda: defaultdict(int))
    for r in rows:
        k = place(*ca.region_of(r), keys)
        if k and (r.get("sggCd") or "").strip():
            c[r["sggCd"].strip()][k] += 1
    return {code: max(sorted(v), key=v.get) for code, v in c.items()}


def count_by_place(id_, keys, codes=None):
    """자료 하나를 묶음 시군구마다 센다: ({곳: 수}, 새 구 이름이 나왔나, 자리를 못 찾은 수)."""
    d = os.path.join(DATA, id_)
    rows = []
    if codes and id_.startswith("chongram-"):              # 총람은 목록에 시군구코드가 있어 주소가 잘못 적힌 시설도 자리를 찾는다
        rows = [(*ca.region_of(r), 1, (r.get("sggCd") or "").strip()) for r in read_csv(os.path.join(d, "list.csv"))]
    if not rows:
        item = COUNT_ITEM.get(id_)
        rows = [(r.get("시도", ""), r.get("시군구", ""), fnum(r.get("값")) or 0, "") for r in read_csv(os.path.join(d, "by_sigungu.csv"))
                if not item or r.get("항목") == item]
    out, split, lost = defaultdict(float), False, 0
    for sido, sgg, n, code in rows:
        k = place(sido, sgg, keys)
        if k is None and is_split(sido, sgg, keys):
            split = split or n > 0
            continue
        k = k or (codes or {}).get(code)
        if k:
            out[k] += n
        else:
            lost += n
    return out, split, int(lost)


def build():
    lib = defaultdict(lambda: defaultdict(float))
    libs = defaultdict(list)
    rows = read_csv(os.path.join(DATA, "chongram-lib", "list.csv"))
    units = amount_unit(rows)
    money = bool(units) and all(u for u, _ in units.values())
    for r in rows:
        k = norm(*ca.region_of(r))
        if not k[1]:
            continue
        lib[k]["lib_cnt"] += 1
        libs[k].append(r.get("lbrryNm", ""))
        for key, *_ in LIB_SUM[1:]:
            v = fnum(r.get(key))
            if v is None or (key in MONEY and not money):
                continue
            lib[k][key] += v * (1000 if key in MONEY and units[(r.get("crtrYr") or "").strip()][0] == "천원" else 1)
    valid = set(ca.SIDO_SHORT.values())                    # 주소가 어긋난 줄(시도 이름이 아닌 값)은 뺀다
    # 시군구 목록은 총람 공공도서관에 나오는 곳으로 정한다(다른 자료의 주소 오기로 생긴 이름은 빠짐)
    keys = sorted(k for k in lib if k[0] in valid and k[1])
    codes = code_map(rows, keys)
    years = lambda c: "·".join(sorted({(r.get(c) or "").strip() for r in rows} - {""}))
    cm = meta("chongram-lib")
    info = {"설명": "bundles/index.json 의 자료마다 상태·기준·빈칸 까닭(tools/bundle.py). index.json 의 null 은 0 이 아니라 자료 없음",
            "총람": {"발간연도": years("pblshYr"), "기준연도": years("crtrYr"), "수집일": cm.get("수집일", ""), "금액 단위": "원" if money else "",
                   "원천 금액 단위": {y: u or "확인 필요" for y, (u, _) in sorted(units.items())}, "단위 근거": {y: w for y, (_, w) in sorted(units.items())},
                   "금액 빈칸 까닭": "" if money else UNIT_WHY},
            "자료": {}}
    cnt = defaultdict(dict)
    for id_, name in COUNTS:
        m = meta(id_)
        if not m:
            continue
        d = info["자료"][id_] = {"이름": name, "상태": "있음", "원천": m.get("원천", ""), "수집일": m.get("수집일", ""),
                               "기준": m.get("기준일", "") or (info["총람"]["기준연도"] + "년 기준(" + info["총람"]["발간연도"] + " 발간)" if id_.startswith("chongram-") else ""),
                               "이용조건": m.get("이용조건", "")}
        why = MOVED_WHY if moved(id_, m) else "" if os.path.exists(os.path.join(DATA, id_, "by_sigungu.csv")) else "공개 저장소에 시군구마다 센 표가 없음. 0곳이라는 뜻이 아님"
        if why:
            d.update({"상태": "자료 없음", "까닭": why})
            for k in keys:
                cnt[k][id_] = None
            continue
        got, split, lost = count_by_place(id_, keys, codes)
        d["합"], d["자리를 못 찾은 수"] = int(sum(got.values())), lost
        gone = {" ".join(k): SPLIT_WHY for k in SPLIT_OLD if split and k in keys}
        if id_ in PARTIAL:
            gone.update({" ".join(k): PARTIAL[id_] for k in keys if k not in got and " ".join(k) not in gone})
        if gone:
            d["빈 곳"] = gone
        for k in keys:
            cnt[k][id_] = None if " ".join(k) in gone else got.get(k, 0)
    # 관광 방문자: 시도 칸이 비어 있으면 이름으로 시도를 찾는다(같은 이름이 여러 시도에 있으면 뺀다). 시 전체 줄이 있으면 그 줄만 쓴다(구 줄과 겹침).
    where = defaultdict(set)
    for kk in keys:
        where[kk[1]].add(kk[0])
    vis, city = {}, set()
    for r in read_csv(os.path.join(DATA, "tour-visitors", "by_sigungu.csv")):
        raw = (r.get("시군구") or "").strip()
        base = raw.split()[0] if raw else ""
        sidos = {r["시도"].strip()} if (r.get("시도") or "").strip() else where.get(base, set())   # 2026-12-24 부터 시도 칸이 있음
        if len(sidos) != 1:
            continue
        k = norm(next(iter(sidos)), raw)
        if (k[0], raw) in RENAMED and " " not in raw:         # 나뉜 구의 방문자는 더하면 서로 오간 사람이 겹친다(부천은 구 셋의 합이 시 값보다 5% 큼) → 비워 둔다
            continue
        val = fnum(r.get("값")) or 0
        if raw == k[1] or k[1] == "세종시":
            vis[k] = val; city.add(k)
        elif k not in city:
            vis[k] = vis.get(k, 0) + val
    pop, pmeta = load_population()
    table = {}
    for k in keys:
        v = dict(lib.get(k, {}))
        v.update(cnt.get(k, {}))
        if k in vis:
            v["visitors"] = vis[k]
        p = pop.get(k)
        if p:
            v["pop"] = p
            for key, base, per in PER_POP:
                if v.get(base) is not None:
                    v[key] = v[base] / p * per
        table[k] = v
    return table, libs, pmeta, info


PER_POP = [("lib_10k", "lib_cnt", 10000), ("books_pc", "clctnBkDataCnt", 1), ("bgt_pc", "bgtAmt", 1), ("staff_10k", "lbrjCnnmCnt", 10000),
           ("seat_1k", "fcltLbceCnt", 1000)]
DERIVED = [("pop", "주민등록 인구", "명"), ("lib_10k", "인구 1만 명당 공공도서관", "곳"), ("books_pc", "1인당 장서", "권"),
           ("bgt_pc", "1인당 도서관 결산액", "원"), ("staff_10k", "인구 1만 명당 사서직", "명"),
           ("seat_1k", "인구 1천 명당 좌석", "석"), ("visitors", "최근 30일 방문자 연인원(관광 빅데이터, 그곳 주민 포함)", "명")]
NAMES = {**{k: (n, u) for k, n, u, _ in LIB_SUM}, **{k: (n, COUNT_UNIT.get(k, "곳")) for k, n in COUNTS}, **{k: (n, u) for k, n, u in DERIVED}}


def rank(table, k, key):
    vals = [(kk, v[key]) for kk, v in table.items() if v.get(key) is not None]
    if not vals or table[k].get(key) is None:
        return None
    me = table[k][key]
    same = [x for kk, x in vals if kk[0] == k[0]]
    return {"전국순위": 1 + sum(1 for _, x in vals if x > me), "전국수": len(vals),          # 같은 값은 같은 순위
            "시도순위": 1 + sum(1 for x in same if x > me), "시도수": len(same),
            "전국중위": statistics.median(x for _, x in vals), "시도중위": statistics.median(same)}


def fmt(x, unit=""):
    if x is None:
        return "자료 없음"
    s = f"{x:,.0f}" if abs(x) >= 100 or float(x).is_integer() else f"{x:,.2f}"
    return s


LIB_URL = "https://www.data.go.kr/data/15125097/openapi.do"
SRC_LINES = {"population": "행정안전부 주민등록 인구 https://www.data.go.kr/data/15108072/openapi.do"}


def lib_basis(info):
    """총람 판을 자료에서 읽어 적는다(2026-12-26, 새 판이 들어온 뒤에도 '2024 발간·2023 기준'으로 나가던 것)."""
    c = (info or {}).get("총람") or {}
    return f"{c['발간연도']} 발간·{c['기준연도']} 기준" if c.get("발간연도") and c.get("기준연도") else "발간·기준연도 미확인"


def why_empty(k, key, info):
    """값이 없는 까닭 한 줄. 모르면 ''."""
    info = info or {}
    d = (info.get("자료") or {}).get(key) or {}
    if d:
        return d.get("까닭") or (d.get("빈 곳") or {}).get(" ".join(k), "")
    if key in MONEY + ("bgt_pc",) and (info.get("총람") or {}).get("금액 빈칸 까닭"):
        return info["총람"]["금액 빈칸 까닭"]
    if k in SPLIT_OLD and (key in {x[0] for x in DERIVED}):
        return SPLIT_WHY
    if key == "visitors" and k == ("인천광역시", "서구"):
        return "원천이 서해구·검단구로 나눠 적음. 방문자는 두 구를 오간 사람이 겹쳐 더할 수 없음"
    return ""


def render(k, table, libs, pmeta, topic=None, info=None):
    v = table[k]
    sido, sgg = k
    want = TOPICS.get(topic) if topic else None
    basis = lib_basis(info)
    out = [f"# {sido} {sgg} 도서관·문화 정책 근거 묶음", "",
           "> 공개 자료만으로 자동 작성한 뼈대입니다. 수치는 원천 그대로이며, 정책 판단과 문장은 담당자가 씁니다.", ""]
    def rows(keys):
        r = ["| 지표 | 값 | 단위 | 전국 순위 | 시도 안 순위 | 전국 중위값 | 시도 중위값 |", "|---|---:|---|---:|---:|---:|---:|"]
        empty = {}
        for key in keys:
            if want and key not in want and key != "pop":
                continue
            if key not in NAMES:
                continue
            n, u = NAMES[key]
            rk = rank(table, k, key)
            if rk is None:
                r.append(f"| {n} | 자료 없음 | {u} | | | | |")
                w = why_empty(k, key, info)
                if w:
                    empty.setdefault(w, []).append(n)
            else:
                r.append(f"| {n} | {fmt(v.get(key))} | {u} | {rk['전국순위']}/{rk['전국수']} | {rk['시도순위']}/{rk['시도수']} | {fmt(rk['전국중위'])} | {fmt(rk['시도중위'])} |")
        if empty:
            r += ["", *[f"- 자료 없음({', '.join(ns)}): {w}" for w, ns in empty.items()]]
        return r if len(r) > 2 else []
    out += [f"## 1. 공공도서관 현황(총람 {basis})", ""]
    out += rows(["lib_cnt", "clctnBkDataCnt", "bgtAmt", "operBgtDataPhct", "lbrjCnnmCnt", "crqfOnePstnCnt", "crqfTwoPstnCnt",
                 "aslbCnt", "empCnnmCnt", "fcltLbceCnt", "fcar", "ctmrCnt", "utlzBkCnt"])
    if libs.get(k):
        out += ["", f"총람에 실린 공공도서관 {len(libs[k])}곳: " + ", ".join(sorted(libs[k]))]
    if v.get("pop"):
        r2 = rows(["pop", "lib_10k", "books_pc", "bgt_pc", "staff_10k", "seat_1k"])
        if r2:
            out += ["", "## 2. 인구 대비 지표", ""] + r2
    else:
        w = why_empty(k, "pop", info)
        out += ["", "## 2. 인구 대비 지표", "", f"자료 없음: {w}" if w else "인구 자료가 아직 없습니다(행정안전부 주민등록 인구 수집 뒤 채워짐)."]
    r3 = rows([c[0] for c in COUNTS if v.get(c[0]) is not None or why_empty(k, c[0], info)] + ["visitors"])
    if r3:
        out += ["", "## 3. 지역 문화 여건", ""] + r3
    out += ["", "## 4. 읽는 법·한계", "",
            "- 순위는 같은 자료가 있는 시군구끼리만 매겼습니다(값이 큰 순). 값이 작을수록 좋은 지표는 없습니다. '자료 없음'은 0이 아니며 순위에서 뺐습니다.",
            "- 일반구가 있는 시(수원시 등)는 시 하나로 합쳤습니다. 세종·제주는 시도 단위 그대로입니다.",
            "- 총람의 도서관 값은 국가도서관통계와 같은 값입니다(2023·2024년 기준 판에서 관마다 맞대어 확인). 도서관 결산액·자료구입비는 그해 쓴 돈(결산)으로, 다음 해 예산액과 다릅니다. 금액은 모두 원 단위입니다.",
            "- 직원·사서직 현원은 정규직만입니다(비정규직은 빠짐). 인구 대비 지표는 총람 기준연도와 인구 기준연월이 달라 대략값입니다.",
            "- 서점(상가정보)은 상가업소로 올라 있는 가게 수, 공연장(인허가)은 공연장업 인허가를 받은 영업 중 업소 수입니다. 민간 업소는 개수만 셉니다. KOPIS 공연시설·서점 단체 통계와 정의가 달라 그대로 견주지 않습니다.",
            f"- 총람은 {(info or {}).get('총람', {}).get('기준연도') or '기준연도 미확인'}년 기준이라 그 뒤 바뀐 행정구역은 옛 이름으로 적었습니다. 전남광주통합특별시(2026-07)는 옛 광주·전남으로, 인천 서해구·검단구는 옛 서구로 더했습니다. "
            "인천 제물포구·영종구는 옛 중구·동구로 나눌 수 없어 새 이름으로 적힌 자료는 비워 두었습니다.",
            "", "## 5. 출처", ""]
    out.append(f"- 문화기반시설총람 공공도서관(한국문화정보원, {basis}) {LIB_URL}")
    for id_, n in COUNTS:
        m = meta(id_)
        if m:
            d = ((info or {}).get("자료") or {}).get(id_) or {}
            note = (f", {d['기준']}" if d.get("기준") else "") + (" — 이 묶음에는 싣지 않음" if d.get("상태") == "자료 없음" else "")
            out.append(f"- {n}: {m.get('원천', '')} (수집일 {m.get('수집일', '')}{note})")
    if v.get("pop"):
        out.append(f"- {SRC_LINES['population']} (기준연월 {pmeta.get('기준연월', '')})")
    m = meta("tour-visitors")
    if m:
        t = m.get("기간") or {}
        out.append(f"- 방문자: {m.get('원천', '')} ({t.get('처음', '')}~{t.get('끝', '')} 날마다의 방문자를 더한 값, 수집일 {m.get('수집일', '')})")
    out += ["", "이용 조건: 각 원천의 공공누리·공공데이터 이용허락범위를 따르며 출처를 표시합니다. 자동 작성: altarry-prog/gov-lib-data tools/bundle.py"]
    return "\n".join(out) + "\n"


def find(table, name):
    hits = [k for k in table if k[1] == name or f"{k[0]} {k[1]}" == name]
    if not hits:
        hits = [k for k in table if name in k[1]]
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sgg")
    ap.add_argument("--topic", choices=sorted(TOPICS))
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    table, libs, pmeta, info = build()
    if a.all:
        idx = []
        for k in table:
            d = os.path.join(OUT, k[0]); os.makedirs(d, exist_ok=True)
            p = os.path.join(d, re.sub(r"[\\/:*?\"<>|]", "_", k[1]) + ".md")
            open(p, "w", encoding="utf-8").write(render(k, table, libs, pmeta, info=info))
            idx.append({"시도": k[0], "시군구": k[1], "파일": os.path.relpath(p, ROOT), **{kk: None if vv is None else round(vv, 4) for kk, vv in table[k].items()}})
        json.dump(idx, open(os.path.join(OUT, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        json.dump(info, open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"{len(idx)}곳, 금액 단위 {info['총람']['원천 금액 단위']}, 자료 없음 {[i for i, d in info['자료'].items() if d['상태'] != '있음']}")
        return
    hits = find(table, a.sgg or "")
    if len(hits) != 1:
        print("시군구를 하나로 정해 주세요:", [" ".join(h) for h in hits][:20]); sys.exit(1)
    print(render(hits[0], table, libs, pmeta, a.topic, info))


if __name__ == "__main__":
    main()
