"""근거 묶음 엔진(지역 부분): gov-ax-lab scripts/rfp/engine.py(H20, 커밋 4b23b66)에서 지역 근거·표 그리기 함수를 그대로 옮겼다(2026-12-01, H23).

고친 곳은 네 군데뿐이다: ① import(query → rfp.evidence) ④ 지역 찾기에서 '대구 수성구'처럼 앞 낱말이 시도 줄임말인 경우 ② 인구가 없는 시군구(예: 정리층에 인구 줄이 없는 곳)에서 멈추지 않고
비슷한 시·인구 대비 칸을 비워 둠 ③ 작은도서관 실태조사(경기 12개 시)·부천 시설 목록처럼 공개 저장소에 없는 칸은 쓰지 않음.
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
from rfp import evidence as Q  # noqa: E402
from rfp import defs, prism  # noqa: E402

BUNDLE = "bundles/index.json"
BUNDLE_KEYS = {"chongram-museum", "chongram-gallery", "chongram-arts-hall", "chongram-culture-center", "chongram-culture-house", "chongram-lvcl",
               "chongram-literature", "kopis-venues", "indie-bookstores", "used-bookstores", "reading-rooms", "tour-festivals", "tour-culture-venues"}
PER_CAPITA = {"lib_10k", "books_pc", "bgt_pc", "staff_10k", "seat_1k"}
N_SIMILAR = 12


# ---------- 지역 ----------
class Region:
    """bundles/index.json(시군구 229곳, 도서관 지표+인구) + 정리층(문화 지표·연령 인구)."""

    def __init__(self, lib_data):
        self.lib_data = lib_data
        self.b = json.loads(Q.read_text(lib_data, BUNDLE))
        self.U = Q.Unified(lib_data)
        self.by = {(r["시도"], r["시군구"]): r for r in self.b}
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
    """모든 시군구의 값 {(시도,시군구): 값}. src 가 '묶음'이면 bundles 열, 아니면 (자료id, 항목)."""
    out = {}
    if src == "묶음":
        for r in R.b:
            v = _num(r.get(key))
            if v is not None:
                out[(r["시도"], r["시군구"])] = v
        return out, {}
    did, item = key
    dup, agg = {}, {}
    for (s, g, d, it), rows in R.urows.items():
        if d != did or (item is not None and it != item):
            continue
        vs = [v for v in (_num(r["값"]) for r in rows) if v is not None]
        if not vs:
            continue
        if " " in g:                       # 일반구 줄: 시 줄이 없을 때만 시로 합친다
            agg[(s, g.split()[0])] = agg.get((s, g.split()[0]), 0) + max(vs)
            continue
        prev = out.get((s, g))
        allv = ([prev] if prev is not None else []) + vs
        if len(allv) > 1:
            dup[(s, g)] = allv
        out[(s, g)] = max(allv)
    for k, v in agg.items():
        out.setdefault(k, v)
    if did in BUNDLE_KEYS:                 # 정리층에 줄이 없는 시군구는 묶음 값(묶음은 없는 곳을 0으로 셈)
        for r in R.b:
            k = (r["시도"], r["시군구"])
            if k not in out and _num(r.get(did)) is not None:
                out[k] = _num(r[did])
                dup.setdefault("_묶음", set()).add(k)
    return out, dup


def region_evidence(E, R, sido, sgg, field, ld_commit):
    """지역 근거 지표. 지표마다 값·전국 순위·시도 순위·전국/시도/비슷한 시 중앙값·인구 대비·원천 확인 필요 여부."""
    bm = R.by[(sido, sgg)]
    E.source("묶음", "gov-lib-data", BUNDLE, "문화기반시설총람 공공도서관(한국문화정보원, 2024 발간·2023 기준) https://www.data.go.kr/data/15125097/openapi.do + 주민등록 인구",
             "총람 2023 기준 · 인구는 묶음 만든 날 정리층 값", "공공데이터포털 이용허락범위(출처 표시)", ld_commit)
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
        vals, dup = metric_values(R, col, src)
        me = vals.get((sido, sgg))
        if me is None:
            M[key] = {"grp": grp, "이름": name, "단위": unit, "값": None, "메모": "이 지역 값 없음(원천 확인 필요)"}
            continue
        from_bundle = (sido, sgg) in dup.get("_묶음", set())
        sid = "묶음" if src == "묶음" or from_bundle else "정리층"
        cond = f"시도={sido}, 시군구={sgg}, " + (f"열={col}" if src == "묶음" else (f"열={col[0]}(정리층에 줄 없음)" if from_bundle else f"자료id={col[0]}" + (f", 항목={col[1]}" if col[1] else "")))
        m = {"grp": grp, "이름": name, "단위": unit, "메모": memo}
        calc = "원천 값" + (f"(같은 시군구 {len(dup[(sido, sgg)])}줄 중 큰 값)" if (sido, sgg) in dup else "")
        shown = me
        if isinstance(me, float) and not me.is_integer():
            shown, calc = round(me, 2), calc + ", 소수 둘째 반올림(순위는 원래 값으로)"
        m["값"] = E.ev(shown, sid, cond, calc)
        r_, n_ = _rank(list(vals.values()), me)
        m["전국"] = E.ev(f"{r_}/{n_}", sid, f"{col if src == '묶음' else col[0]} 값 있는 시군구 {n_}곳", "큰 값이 1위")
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
            tot = R.unified(sido, sgg, "population", "총인구")
            if tot:
                m["비중"] = E.ev(round(me / _num(tot[0]["값"]) * 100, 1), "정리층", f"{name} ÷ 총인구 × 100", "소수 첫째(%)")
        flag = _flag(me, m.get("비슷중앙"), vals)
        if from_bundle:
            flag = (flag + " · " if flag else "") + "정리층에 이 지역 줄이 없어 묶음 값을 씀(묶음은 없는 곳을 영으로 셈)"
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
