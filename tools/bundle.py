"""시군구 「정책 근거 묶음」 만들기 — AI 없이, 수집해 둔 공개 자료만으로 수치·비교·출처를 채운 보고서 뼈대.

  python3 tools/bundle.py --all                 # bundles/<시도>/<시군구>.md 전부 + bundles/index.json
  python3 tools/bundle.py --sgg 부천시           # 한 곳만 화면에
  python3 tools/bundle.py --sgg 부천시 --topic 장서

원칙: 수치마다 원천·기준연도를 붙이고, 없는 값은 "자료 없음", 뜻이 확인 안 된 칸은 "(정의 미확인)"으로 적는다.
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
RENAMED = {("인천광역시", "남구"): "미추홀구"}            # 2018-07 이름 바뀜
SIDO_FIX = {"강원도": "강원특별자치도", "전라북도": "전북특별자치도", "제주도": "제주특별자치도"}


def norm(sido, sgg):
    """시도 이름 통일, "수원시 장안구"·"수원시장안구" 같은 일반구는 시로 합친다(특별·광역시의 자치구는 그대로)."""
    sido = SIDO_FIX.get(sido, sido)
    sgg = (sgg or "").strip()
    if sido.startswith("전남광주"):                          # 2026-07-01 통합: 총람(2023 기준)과 맞추려 옛 시도로 나눈다
        sido = "광주광역시" if sgg in GWANGJU_GU else "전라남도"
    m = re.match(r"^(\S+?시)\s*\S+구$", sgg)
    if m and not sido.endswith(("특별시", "광역시")):
        sgg = m.group(1)
    if sido == "세종특별자치시":                              # 시군구가 없는 단층제: 주소 둘째 낱말은 도로명이다
        sgg = "세종시"
    sgg = RENAMED.get((sido, sgg), sgg)
    return sido, sgg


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
LIB_SUM = [("lib_cnt", "공공도서관 수", "곳", None), ("clctnBkDataCnt", "인쇄 도서 장서", "권", None),
           ("bgtAmt", "도서관 예산(인건비+자료구입비+기타운영비)", "총람 단위(천원으로 보임, 확인 필요)", None),
           ("operBgtDataPhct", "자료구입비", "총람 단위(천원으로 보임, 확인 필요)", None),
           ("lbrjCnnmCnt", "사서직 현원", "명", None), ("crqfOnePstnCnt", "사서 자격 1급", "명", None),
           ("crqfTwoPstnCnt", "사서 자격 2급", "명", None), ("aslbCnt", "준사서", "명", None),
           ("empCnnmCnt", "직원 현원(전체)", "명", None), ("fcltLbceCnt", "열람석", "석", None),
           ("fcar", "시설면적", "총람 단위(㎡로 보임, 확인 필요)", None),
           ("ctmrCnt", "이용자수", "명(정의 미확인)", None), ("utlzBkCnt", "이용도서수", "권(정의 미확인)", None)]
COUNTS = [("chongram-museum", "박물관"), ("chongram-gallery", "미술관"), ("chongram-arts-hall", "문예회관"),
          ("chongram-culture-center", "지방문화원"), ("chongram-culture-house", "문화의집"),
          ("chongram-lvcl", "생활문화센터"), ("chongram-literature", "문학관"), ("chongram-natlib", "국가·대학 등 기타 도서관(총람)"),
          ("kopis-venues", "공연시설(KOPIS)"), ("indie-bookstores", "독립서점"), ("used-bookstores", "중고서점"),
          ("reading-rooms", "공공 열람실"), ("sports-facilities", "공공 체육시설"),
          ("tour-culture-venues", "관광 문화시설"), ("tour-festivals", "축제·행사")]
TOPICS = {"장서": ["clctnBkDataCnt", "operBgtDataPhct", "books_pc"], "예산": ["bgtAmt", "operBgtDataPhct", "bgt_pc"],
          "인력": ["lbrjCnnmCnt", "crqfOnePstnCnt", "crqfTwoPstnCnt", "aslbCnt", "empCnnmCnt", "staff_10k"],
          "공간": ["lib_cnt", "fcltLbceCnt", "fcar", "lib_10k", "seat_1k"], "이용": ["ctmrCnt", "utlzBkCnt"],
          "문화": [c[0] for c in COUNTS]}


def load_population():
    """시 전체 줄과 그 아래 일반구 줄이 함께 오면 시 전체 줄만 쓴다(겹쳐 세지 않게)."""
    rows = read_csv(os.path.join(DATA, "population", "by_sigungu.csv"))
    whole, parts = {}, defaultdict(int)
    for r in rows:
        raw = (r.get("시군구") or "").strip()
        if not raw:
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


def build():
    lib = defaultdict(lambda: defaultdict(float))
    libs = defaultdict(list)
    for r in read_csv(os.path.join(DATA, "chongram-lib", "list.csv")):
        k = norm(*ca.region_of(r))
        if not k[1]:
            continue
        lib[k]["lib_cnt"] += 1
        libs[k].append(r.get("lbrryNm", ""))
        for key, *_ in LIB_SUM[1:]:
            v = fnum(r.get(key))
            if v is not None:
                lib[k][key] += v
    cnt = defaultdict(dict)
    for id_, _ in COUNTS:
        for r in read_csv(os.path.join(DATA, id_, "by_sigungu.csv")):
            k = norm(r.get("시도", ""), r.get("시군구", ""))
            if k[1]:
                cnt[k][id_] = cnt[k].get(id_, 0) + (fnum(r.get("값")) or 0)
    # 관광 방문자: 시도 칸이 비어 있으면 이름으로 시도를 찾는다(같은 이름이 여러 시도에 있으면 뺀다). 시 전체 줄이 있으면 그 줄만 쓴다(구 줄과 겹침).
    where = defaultdict(set)
    for kk in set(lib) | set(cnt):
        where[kk[1]].add(kk[0])
    vis, city = {}, set()
    for r in read_csv(os.path.join(DATA, "tour-visitors", "by_sigungu.csv")):
        raw = (r.get("시군구") or "").strip()
        base = raw.split()[0] if raw else ""
        sidos = {r["시도"].strip()} if (r.get("시도") or "").strip() else where.get(base, set())   # 2026-12-24 부터 시도 칸이 있음
        if len(sidos) != 1:
            continue
        k = norm(next(iter(sidos)), raw)
        val = fnum(r.get("값")) or 0
        if raw == k[1]:
            vis[k] = val; city.add(k)
        elif k not in city:
            vis[k] = vis.get(k, 0) + val
    pop, pmeta = load_population()
    valid = set(ca.SIDO_SHORT.values())                    # 주소가 어긋난 줄(시도 이름이 아닌 값)은 뺀다
    # 시군구 목록은 총람 공공도서관에 나오는 곳으로 정한다(다른 자료의 주소 오기로 생긴 이름은 빠짐)
    keys = sorted(k for k in lib if k[0] in valid and k[1])
    have = [id_ for id_, _ in COUNTS if meta(id_)]        # 받아 둔 자료에 없으면 0곳
    for k in keys:
        for id_ in have:
            cnt[k].setdefault(id_, 0)
    table = {}
    for k in keys:
        v = dict(lib.get(k, {}))
        v.update(cnt.get(k, {}))
        if k in vis:
            v["visitors"] = vis[k]
        p = pop.get(k)
        if p:
            v["pop"] = p
            if v.get("lib_cnt"):
                v["lib_10k"] = v["lib_cnt"] / p * 10000
            if v.get("clctnBkDataCnt"):
                v["books_pc"] = v["clctnBkDataCnt"] / p
            if v.get("bgtAmt"):
                v["bgt_pc"] = v["bgtAmt"] / p
            if v.get("lbrjCnnmCnt"):
                v["staff_10k"] = v["lbrjCnnmCnt"] / p * 10000
            if v.get("fcltLbceCnt"):
                v["seat_1k"] = v["fcltLbceCnt"] / p * 1000
        table[k] = v
    return table, libs, pmeta


DERIVED = [("pop", "주민등록 인구", "명"), ("lib_10k", "인구 1만 명당 공공도서관", "곳"), ("books_pc", "1인당 장서", "권"),
           ("bgt_pc", "1인당 도서관 예산", "총람 단위/명"), ("staff_10k", "인구 1만 명당 사서직", "명"),
           ("seat_1k", "인구 1천 명당 열람석", "석"), ("visitors", "최근 30일 방문자(관광 빅데이터)", "명")]
NAMES = {**{k: (n, u) for k, n, u, _ in LIB_SUM}, **{k: (n, "곳") for k, n in COUNTS}, **{k: (n, u) for k, n, u in DERIVED}}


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


SRC_LINES = {
    "chongram-lib": "문화기반시설총람 공공도서관(한국문화정보원, 2024 발간·2023 기준) https://www.data.go.kr/data/15125097/openapi.do",
    "population": "행정안전부 주민등록 인구 https://www.data.go.kr/data/15108072/openapi.do",
}


def render(k, table, libs, pmeta, topic=None):
    v = table[k]
    sido, sgg = k
    want = TOPICS.get(topic) if topic else None
    out = [f"# {sido} {sgg} 도서관·문화 정책 근거 묶음", "",
           "> 공개 자료만으로 자동 작성한 뼈대입니다. 수치는 원천 그대로이며, 정책 판단과 문장은 담당자가 씁니다.", ""]
    def rows(keys):
        r = ["| 지표 | 값 | 단위 | 전국 순위 | 시도 안 순위 | 전국 중위값 | 시도 중위값 |", "|---|---:|---|---:|---:|---:|---:|"]
        for key in keys:
            if want and key not in want and key != "pop":
                continue
            if key not in NAMES:
                continue
            n, u = NAMES[key]
            rk = rank(table, k, key)
            if rk is None:
                r.append(f"| {n} | 자료 없음 | {u} | | | | |")
            else:
                r.append(f"| {n} | {fmt(v.get(key))} | {u} | {rk['전국순위']}/{rk['전국수']} | {rk['시도순위']}/{rk['시도수']} | {fmt(rk['전국중위'])} | {fmt(rk['시도중위'])} |")
        return r if len(r) > 2 else []
    out += ["## 1. 공공도서관 현황", ""]
    out += rows(["lib_cnt", "clctnBkDataCnt", "bgtAmt", "operBgtDataPhct", "lbrjCnnmCnt", "crqfOnePstnCnt", "crqfTwoPstnCnt",
                 "aslbCnt", "empCnnmCnt", "fcltLbceCnt", "fcar", "ctmrCnt", "utlzBkCnt"])
    if libs.get(k):
        out += ["", f"총람에 실린 공공도서관 {len(libs[k])}곳: " + ", ".join(sorted(libs[k]))]
    if v.get("pop"):
        r2 = rows(["pop", "lib_10k", "books_pc", "bgt_pc", "staff_10k", "seat_1k"])
        if r2:
            out += ["", "## 2. 인구 대비 지표", ""] + r2
    else:
        out += ["", "## 2. 인구 대비 지표", "", "인구 자료가 아직 없습니다(행정안전부 주민등록 인구 수집 뒤 채워짐)."]
    r3 = rows([c[0] for c in COUNTS] + ["visitors"])
    if r3:
        out += ["", "## 3. 지역 문화 여건", ""] + r3
    out += ["", "## 4. 읽는 법·한계", "",
            "- 순위는 같은 자료가 있는 시군구끼리만 매겼습니다(값이 큰 순). 값이 작을수록 좋은 지표는 없습니다.",
            "- 일반구가 있는 시(수원시 등)는 시 하나로 합쳤습니다. 세종·제주는 시도 단위 그대로입니다.",
            "- 총람의 이용자수·이용도서수는 원천 명세에 정의가 없어 대출·방문 중 무엇인지 확인이 필요합니다. 금액·면적 단위도 원문 총람과 대조가 필요합니다.",
            "- 독립·중고서점, 인허가 업소는 민간 업소라 개수만 셉니다.",
            "- 총람은 2023년 기준이라 그 뒤 바뀐 행정구역(2026-07 전남광주통합특별시, 인천 중구·동구·서구 개편)은 옛 이름으로 적었습니다. 인천 개편 구는 인구 대비 지표가 비어 있습니다.",
            "", "## 5. 출처", ""]
    out.append(f"- {SRC_LINES['chongram-lib']}")
    for id_, n in COUNTS:
        m = meta(id_)
        if m:
            out.append(f"- {n}: {m.get('원천', '')} (수집일 {m.get('수집일', '')})")
    if v.get("pop"):
        out.append(f"- {SRC_LINES['population']} (기준연월 {pmeta.get('기준연월', '')})")
    m = meta("tour-visitors")
    if m:
        out.append(f"- 방문자: {m.get('원천', '')} (수집일 {m.get('수집일', '')})")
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
    table, libs, pmeta = build()
    if a.all:
        idx = []
        for k in table:
            d = os.path.join(OUT, k[0]); os.makedirs(d, exist_ok=True)
            p = os.path.join(d, re.sub(r"[\\/:*?\"<>|]", "_", k[1]) + ".md")
            open(p, "w", encoding="utf-8").write(render(k, table, libs, pmeta))
            idx.append({"시도": k[0], "시군구": k[1], "파일": os.path.relpath(p, ROOT), **{kk: round(vv, 4) for kk, vv in table[k].items()}})
        json.dump(idx, open(os.path.join(OUT, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"{len(idx)}곳")
        return
    hits = find(table, a.sgg or "")
    if len(hits) != 1:
        print("시군구를 하나로 정해 주세요:", [" ".join(h) for h in hits][:20]); sys.exit(1)
    print(render(hits[0], table, libs, pmeta, a.topic))


if __name__ == "__main__":
    main()
