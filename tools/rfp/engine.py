"""근거 묶음 엔진(지역 부분): gov-ax-lab scripts/rfp/engine.py(H20, 커밋 4b23b66)에서 지역 근거·표 그리기 함수를 그대로 옮겼다(2026-12-01, H23).

고친 곳: ① import(query → rfp.evidence) ④ 지역 찾기에서 '대구 수성구'처럼 앞 낱말이 시도 줄임말인 경우 ② 인구가 없는 시군구(예: 정리층에 인구 줄이 없는 곳)에서 멈추지 않고
비슷한 시·인구 대비 칸을 비워 둠 ③ 작은도서관 실태조사(경기 12개 시)·부천 시설 목록처럼 공개 저장소에 없는 칸은 쓰지 않음.
⑤ (2026-12-26) 이름이 바뀐 시군구(전남광주통합특별시, 인천 서해구·검단구)를 묶음 이름으로 맞춘 뒤 더하고, 순위는 묶음 시군구끼리만 매김.
비공개로 옮긴 자료와 그 지역 줄이 없는 자료는 0 이 아니라 '값 없음'과 까닭으로 둠. 총람의 판·단위는 bundles/meta.json 에서 읽음.
모든 숫자는 Evidence.ev() 로 만든다. 같은 입력·같은 원자료면 같은 결과.
"""
import json
import math
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import bundle  # noqa: E402  (tools/bundle.py: 시군구 이름 맞추기·빈칸 까닭)
from rfp import evidence as Q  # noqa: E402
from rfp import defs, prism  # noqa: E402

BUNDLE = "bundles/index.json"
BUNDLE_META = "bundles/meta.json"
BUNDLE_KEYS = {k for k, _ in bundle.COUNTS}    # 묶음이 시군구마다 센 자료(정리층 대신 묶음 값을 쓴다: 주소가 잘못 적힌 시설까지 자리를 찾아 셈)
NONE = "이 지역 값 없음"
PER_CAPITA = {"lib_10k", "books_pc", "bgt_pc", "staff_10k", "seat_1k"}
N_SIMILAR = 12


# ---------- 지역 ----------
class Region:
    """bundles/index.json(시군구 229곳, 도서관 지표+인구) + 정리층(문화 지표·연령 인구)."""

    def __init__(self, lib_data):
        self.lib_data = lib_data
        self.b = json.loads(Q.read_text(lib_data, BUNDLE))
        try:
            self.info = json.loads(Q.read_text(lib_data, BUNDLE_META))
        except OSError:                    # 옛 묶음(12-26 앞): 단위·판을 모르므로 금액은 싣지 않는다
            self.info = {"총람": {"금액 빈칸 까닭": bundle.UNIT_WHY}, "자료": {}}
        self.U = Q.Unified(lib_data)
        self.by = {(r["시도"], r["시군구"]): r for r in self.b}
        self.std = {}                      # 표준데이터 개수(rfp_pack 이 채움): {자료id: {"값", "까닭", "겹침", "meta"}}
        self.urows = {}
        for r in self.U.rows:
            self.urows.setdefault((r["시도"], r["시군구"], r["자료id"], r["항목"]), []).append(r)

    def resolve(self, text):
        """'부천시', '부천', '경기도 부천시', '부천 작은도서관 …' → (시도, 시군구). 못 찾으면 ('', '')."""
        sido, sgg, _ = prism.parse_region(text)
        names = [(s, g) for s, g in self.by]
        if sgg:
            hit = [(s, g) for s, g in names if g == sgg and (not sido or s == sido)]
            if len(hit) == 1:
                return hit[0]
        for m in re.finditer(r"([가-힣]{1,4}(?:시|군|구))(?=\s|$|의|립)", text):   # H23: '대구 수성구'처럼 앞 낱말이 시도 줄임말이면 다음 낱말
            hit = [(s, g) for s, g in names if g == m.group(1) and (not sido or s == sido)]
            if len(hit) == 1:
                return hit[0]
        for tok in re.findall(r"[가-힣]{2,4}", text):
            hit = [(s, g) for s, g in names if g in (tok + "시", tok + "군") and (not sido or s == sido)]
            if len(hit) == 1:
                return hit[0]
        if sido:
            return sido, ""
        return "", ""

    def similar(self, sido, sgg, n=N_SIMILAR):
        """인구가 가장 비슷한 같은 종류(시·군·구) 시군구 n곳. 인구 로그 거리 → 이름 순."""
        me = self.by[(sido, sgg)]
        if not me.get("pop"):              # 인구 없는 곳: 비슷한 시를 고를 수 없음(H23)
            return []
        kind = sgg[-1]
        c = [r for r in self.b if r.get("pop") and r["시군구"][-1] == kind and (r["시도"], r["시군구"]) != (sido, sgg)]
        c.sort(key=lambda r: (abs(math.log(r["pop"]) - math.log(me["pop"])), r["시도"], r["시군구"]))
        return c[:n]

    def unified(self, sido, sgg, did, item):
        if item is None:
            ks = [k for k in self.urows if k[0] == sido and k[1] == sgg and k[2] == did]
            rows = [r for k in ks for r in self.urows[k]]
        else:
            rows = self.urows.get((sido, sgg, did, item), [])
        return rows

    def gu_rows(self, sido, sgg):
        """일반구(예: 부천시 원미구) 인구 줄."""
        out = {}
        for (s, g, did, item), rows in self.urows.items():
            if s == sido and g.startswith(sgg + " ") and did == "population":
                out.setdefault(g, {})[item] = rows[0]
        return out


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return int(v) if v.is_integer() else v


def _rank(vals, me):
    """큰 값이 1위. 같은 값은 같은 순위."""
    order = sorted(vals, reverse=True)
    return order.index(me) + 1, len(vals)


def metric_values(R, key, src):
    """묶음 시군구의 값. {"값": {곳: 값}, "까닭": 곳 → 빈 까닭, "줄": {곳: 겹친 값들}, "출처": 'bundle'|'std'|'unified', "더함": {곳: 이름이 다른 줄 값들}}.
    순위·중앙값이 이 값으로만 나오므로 묶음에 없는 이름(옛·새 구 이름, 도로명 등)은 넣지 않는다."""
    if src == "묶음":
        why = lambda k: bundle.why_empty(k, key, R.info)
        blocked = key in bundle.MONEY + ("bgt_pc",) and (R.info.get("총람") or {}).get("금액 빈칸 까닭")
        out = {} if blocked else {k: _num(r.get(key)) for k, r in R.by.items() if _num(r.get(key)) is not None}
        return {"값": out, "까닭": why, "줄": {}, "더함": {}, "출처": "bundle"}
    did, item = key
    if did in BUNDLE_KEYS:
        out = {k: _num(r.get(did)) for k, r in R.by.items() if _num(r.get(did)) is not None}
        d = (R.info.get("자료") or {}).get(did) or {}
        if d.get("상태") != "있음":
            out = {}
        return {"값": out, "까닭": lambda k: bundle.why_empty(k, did, R.info) or "공개 저장소에 이 자료가 없음", "줄": {}, "더함": {}, "출처": "bundle"}
    if did in R.std:
        d = R.std[did]
        from rfp import standard
        return {"값": dict(d["값"]), "까닭": lambda k: d["까닭"].get(k) or standard.ONLY_LISTED, "줄": {}, "더함": {}, "출처": "std"}
    whole, gu, dup, split, seen = {}, {}, {}, False, False
    for (s, g, d, it), rows in R.urows.items():
        if d != did or (item is not None and it != item):
            continue
        vs = [v for v in (_num(r["값"]) for r in rows) if v is not None]
        if not vs:
            continue
        seen = True
        k = bundle.place(s, g, R.by)
        if k is None:
            split = split or bundle.is_split(s, g, R.by)
            continue
        if len(vs) > 1:
            dup[k] = vs
        if " " in g:                       # 일반구 줄: 시 줄이 없을 때만 시로 합친다
            gu.setdefault(k, {})[(s, g)] = max(vs)
        else:                              # 이름이 다른 줄(광주광역시 북구 + 전남광주통합특별시 북구, 서해구 + 검단구)은 더한다
            whole.setdefault(k, {})[(s, g)] = max(vs)
    out = {k: sum(v.values()) for k, v in gu.items()}
    out.update({k: sum(v.values()) for k, v in whole.items()})
    more = {k: sorted(v.values(), reverse=True) for k, v in whole.items() if len(v) > 1}
    if split:
        for k in bundle.SPLIT_OLD:
            out.pop(k, None)
    m = bundle.meta(did)

    def why(k):
        if not seen:
            return bundle.MOVED_WHY if m and bundle.moved(did, m) else "공개 정리층에 이 자료가 없음"
        if split and k in bundle.SPLIT_OLD:
            return bundle.SPLIT_WHY
        return "이 자료에 이 지역 줄이 없음(지자체가 올린 것만 실려 0이라고 볼 수 없음)" if did != "population" else "원천 수집 확인 필요"
    return {"값": out, "까닭": why, "줄": dup, "더함": more, "출처": "unified"}


def metric_source(E, R, kind, src, did, commit):
    """지표 값의 출처 번호표. 묶음이 센 자료와 표준데이터는 자료마다 따로 적는다(기준일이 서로 다르므로)."""
    if kind == "unified":
        return "정리층"
    if src == "묶음":
        return "묶음"
    if kind == "std":
        m = R.std[did]["meta"]
        sid = "도서관표준" if did == "lbrry" else "표준:" + did
        if sid not in E.sources:
            E.source(sid, "culture-standard", f"data/{did}/latest.csv.gz", f"공공데이터포털 {m.get('자료') or did} {m.get('원천', '')}", f"수집 {m.get('수집일', '')}", m.get("이용조건", ""), commit)
        return sid
    d = R.info["자료"][did]
    sid = "묶음:" + did
    if sid not in E.sources:
        E.source(sid, "gov-lib-data", BUNDLE, f"{d['이름']} {d['원천']}", (f"{d['기준']} · " if d.get("기준") else "") + f"수집 {d['수집일']}", d["이용조건"], commit)
    return sid


def region_evidence(E, R, sido, sgg, field, ld_commit):
    """지역 근거 지표. 지표마다 값·전국 순위·시도 순위·전국/시도/비슷한 시 중앙값·인구 대비·원천 확인 필요 여부."""
    bm = R.by[(sido, sgg)]
    E.source("묶음", "gov-lib-data", BUNDLE, f"문화기반시설총람 공공도서관(한국문화정보원, {bundle.lib_basis(R.info)}) {bundle.LIB_URL} + 주민등록 인구",
             f"총람 {(R.info.get('총람') or {}).get('기준연도') or '기준연도 미확인,'} 기준 · 인구는 묶음 만든 날 정리층 값", "공공데이터포털 이용허락범위(출처 표시)", ld_commit)
    E.source("정리층", "gov-lib-data", Q.UNIFIED, "줄마다 원천 칸(공공데이터포털·문화데이터광장·KOPIS 등)", "줄마다 기준일·수집일 칸", "줄마다 이용조건 칸", ld_commit)
    sim = R.similar(sido, sgg)
    simkeys = [(r["시도"], r["시군구"]) for r in sim]
    short = {v: k for k, v in prism.SIDO_SHORT.items()}
    M = {"_similar": E.ev(", ".join(f"{g}({short.get(s, s[:2])})" for s, g in simkeys), "묶음", f"{sgg}와 같은 종류(끝 글자 '{sgg[-1]}'), 인구 있는 곳",
                          f"인구 로그 차이가 작은 {N_SIMILAR}곳"),
         "_pop": E.ev(bm["pop"], "묶음", f"시군구={sgg}", "pop") if bm.get("pop") else (None, 0),
         "_n": E.ev(len(simkeys), "묶음", "위 비슷한 시 목록", "곳 수")}
    defs_all = []
    if field == "도서관·독서·출판":
        defs_all += [("LIB",) + m for m in defs.LIB_METRICS]
    defs_all += [("POP",) + m for m in defs.POP_METRICS] + [("CULTURE",) + m for m in defs.CULTURE_METRICS]
    pop_all = {(r["시도"], r["시군구"]): r["pop"] for r in R.b if r.get("pop")}
    for grp, key, name, unit, src, col, memo in defs_all:
        D = metric_values(R, col, src)
        vals, dup = D["값"], D["줄"]
        me = vals.get((sido, sgg))
        if me is None:
            why = D["까닭"]((sido, sgg)) or "원천 확인 필요"
            M[key] = {"grp": grp, "이름": name, "단위": unit, "값": None, "메모": f"{NONE} — {why}"}
            continue
        did = col if src == "묶음" else col[0]
        sid = metric_source(E, R, D["출처"], src, did, ld_commit)
        cond = f"시도={sido}, 시군구={sgg}, " + (f"열={did}" if D["출처"] == "bundle" else f"자료id={did}" + (f", 항목={col[1]}" if col[1] else ""))
        m = {"grp": grp, "이름": name, "단위": unit, "메모": memo}
        twice = R.std[did]["겹침"].get((sido, sgg), 0) if D["출처"] == "std" else 0
        more = D["더함"].get((sido, sgg))
        calc = "원천 값" + (f"(같은 시군구 {len(dup[(sido, sgg)])}줄 중 큰 값)" if (sido, sgg) in dup else "") \
            + (f"(두 번 올린 {twice}줄은 한 번만 셈)" if twice else "") + (f"(이름이 다른 {len(more)}줄을 더함: {' + '.join(Q.fmt(v) for v in more)})" if more else "")
        shown = me
        if isinstance(me, float) and not me.is_integer():
            shown, calc = round(me, 2), calc + ", 소수 둘째 반올림(순위는 원래 값으로)"
        m["값"] = E.ev(shown, sid, cond, calc)
        r_, n_ = _rank(list(vals.values()), me)
        m["전국"] = E.ev(f"{r_}/{n_}", sid, f"{did} 값 있는 시군구 {n_}곳", "큰 값이 1위")
        sv = {k: v for k, v in vals.items() if k[0] == sido}
        r_, n_ = _rank(list(sv.values()), me)
        m["시도"] = E.ev(f"{r_}/{n_}", sid, f"{sido} 안 시군구 {n_}곳", "큰 값이 1위")
        m["전국중앙"] = E.ev(_round(statistics.median(vals.values())), sid, f"값 있는 시군구 {len(vals)}곳", "중앙값")
        simv = [vals[k] for k in simkeys if k in vals]
        if len(simv) >= 3:
            m["비슷중앙"] = E.ev(_round(statistics.median(simv)), sid, f"비슷한 시 {len(simv)}곳(근거 [{M['_similar'][1]}])", "중앙값")
            r_, n_ = _rank(simv + [me], me)
            m["비슷순위"] = E.ev(f"{r_}/{n_}", sid, f"비슷한 시 {len(simv)}곳 + {sgg}", "큰 값이 1위")
        if grp == "CULTURE" and unit in ("곳", "건") and (sido, sgg) in pop_all:
            pc = {k: v / pop_all[k] * 100000 for k, v in vals.items() if k in pop_all}
            m["10만당"] = E.ev(round(pc[(sido, sgg)], 2), sid, f"{name} ÷ 인구(묶음 pop) × 10만", "소수 둘째")
            r_, n_ = _rank(list(pc.values()), pc[(sido, sgg)])
            m["10만당전국"] = E.ev(f"{r_}/{n_}", sid, f"인구 있는 시군구 {n_}곳의 10만 명당 값", "큰 값이 1위")
        if grp == "POP" and key != "pop":
            tot = metric_values(R, ("population", "총인구"), "정리층")["값"].get((sido, sgg))
            if tot:
                m["비중"] = E.ev(round(me / tot * 100, 1), "정리층", f"{name} ÷ 총인구 × 100", "소수 첫째(%)")
        flag = _flag(me, m.get("비슷중앙"), vals)
        if more and grp != "POP":
            flag = (flag + " · " if flag else "") + "옛 이름과 새 이름으로 나뉜 줄을 더한 값이라 같은 것이 두 번 들었을 수 있음"
        if (sido, sgg) in dup:
            flag = (flag + " · " if flag else "") + f"같은 시군구에 {len(dup[(sido, sgg)])}줄({', '.join(Q.fmt(v) for v in dup[(sido, sgg)])}) — 큰 값을 씀"
        if flag:
            m["확인"] = "원천 확인 필요: " + flag
        M[key] = m
    gus = R.gu_rows(sido, sgg)
    M["_gu"] = {}
    for g in sorted(gus):
        d = {}
        for item, r in gus[g].items():
            d[item] = E.ev(_num(r["값"]), "정리층", f"시군구={g}, 자료id=population, 항목={item}", "주민등록 인구")
        M["_gu"][g] = d
    return M


def _flag(me, simmed, vals):
    """원천에서 빠졌을 수 있는 값: 비슷한 시 중앙값의 1/3 미만(중앙값 3 이상), 또는 0인데 전국 중앙값이 1 이상."""
    med_all = statistics.median(vals.values())
    if simmed and simmed[0] >= 3 and me < simmed[0] / 3:
        return "비슷한 시 중앙값의 1/3 미만(원천 누락 가능)"
    if me == 0 and med_all >= 1:
        return "0인데 전국 중앙값은 1 이상(원천 누락 가능)"
    return ""


def _round(v):
    if float(v).is_integer() or abs(v) >= 100:
        return int(round(v))
    return round(v, 2)


def _fmt(v):
    if isinstance(v, float) and not v.is_integer() and abs(v) >= 1000:
        return f"{v:,}"
    return Q.fmt(v)


def _v(x):
    v, n = x
    return f"{_fmt(v)}<sup>[{n}]</sup>"


def _rk(x, unit="곳"):
    r_, n_ = x[0].split("/")
    return f"{n_}{unit} 중 {r_}위<sup>[{x[1]}]</sup>"



def weak_points(X, k=6):
    """숫자만 보고 고르는 '아래쪽 지표': 인구 대비 지표는 전국 또는 비슷한 시에서 하위 1/3, 개수 지표는 비슷한 시에서 하위 1/3.
    원천 확인이 필요한 값은 뺀다. [(점수, 이름, 값 ev, 비교 문구)]"""
    out = []

    def low(x):
        r_, n_ = map(int, x[0].split("/"))
        return r_ / n_ if r_ > n_ * 2 / 3 else 0
    only = X.get("주제설정", {}).get("배경 묶음")
    if not only and X["분야"] == "도서관·독서·출판" and X["유형"]["id"] not in ("plan", "research"):
        only = ["LIB"]       # 도서관 단일 과제는 도서관 지표만(문화 여건은 중장기 계획에서)
    for key, m in sorted(X["M"].items()):
        if key.startswith("_") or not isinstance(m, dict) or m.get("값") is None or m["grp"] == "POP" or m.get("확인"):
            continue
        if only and m["grp"] not in only:
            continue
        if key in PER_CAPITA:
            sc = max(low(m["전국"]), low(m["비슷순위"]) if "비슷순위" in m else 0)
            if sc:
                out.append((sc, m["grp"], m["이름"], m["값"], f"전국 {_rk(m['전국'])}" + (f", 비슷한 시 {_rk(m['비슷순위'])}" if "비슷순위" in m else "")))
            continue
        if "10만당" in m and low(m["10만당전국"]):
            out.append((low(m["10만당전국"]), m["grp"], f"인구 10만 명당 {m['이름']}", m["10만당"], f"전국 {_rk(m['10만당전국'])}"))
        elif "비슷순위" in m and low(m["비슷순위"]):
            out.append((low(m["비슷순위"]), m["grp"], m["이름"], m["값"], f"비슷한 시 중앙값 {_v(m['비슷중앙'])}, {_rk(m['비슷순위'])}"))
    out.sort(key=lambda x: (x[1] != "LIB", -x[0], x[2]))   # 도서관 분야면 도서관 지표를 앞에
    return [(sc, name, val, cmp_) for sc, _, name, val, cmp_ in out[:k]]


def metric_row(m):
    if m.get("값") is None:
        return f"| {m['이름']} | — | | | | {m['메모']} |"
    sim = f"{_v(m['비슷중앙'])} ({_rk(m['비슷순위'])})" if "비슷중앙" in m else "—"
    extra = []
    if "10만당" in m:
        extra.append(f"10만 명당 {_v(m['10만당'])}({_rk(m['10만당전국'])})")
    if "비중" in m:
        extra.append(f"인구의 {_v(m['비중'])}%")
    note = " · ".join([x for x in [m.get("메모", ""), m.get("확인", "")] if x])
    return (f"| {m['이름']} ({m['단위']}) | **{_v(m['값'])}**{(' · ' + ' · '.join(extra)) if extra else ''} | 전국 {_rk(m['전국'])} · {X_SIDO[0]} {_rk(m['시도'])} | "
            f"{_v(m['전국중앙'])} | {sim} | {('⚠ ' if m.get('확인') else '') + note} |")


X_SIDO = [""]


def evidence_table(X, keys):
    X_SIDO[0] = X["시도"][:2]
    L = ["| 지표 | 값 | 순위 | 전국 중앙값 | 비슷한 시 중앙값(순위) | 메모 |", "|---|---|---|---|---|---|"]
    n = 0
    for k in keys:
        m = X["M"].get(k)
        if not m:
            continue
        L.append(metric_row(m))
        n += 1
    return L if n else []



def gu_table(X):
    G = X["M"]["_gu"]
    L = ["**구별 인구(주민등록)**", "", "| 구 | 총인구 | 0~9세 | 10~19세 | 60세 이상 | 70세 이상 |", "|---|---|---|---|---|---|"]
    for g, d in G.items():
        L.append(f"| {g.split()[-1]} | " + " | ".join(_v(d[k]) if k in d else "—" for k in ("총인구", "0~9세", "10~19세", "60세 이상", "70세 이상")) + " |")
    return L + [""]
