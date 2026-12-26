"""정책용역 근거 묶음(H23): 시군구 229곳마다 '용역 근거'를 미리 계산해 bundles/rfp/ 에 JSON 으로 둔다.

키 없는 MCP(gov-ax-mcp, Cloudflare)가 이 JSON 을 읽어 과제 유형·선행 연구·지역 근거·시설 확인·법정 기준·
과업지시서/보고서 뼈대/검증표·숫자 대조를 돌려준다. 엔진은 gov-ax-lab scripts/rfp(H20)를 tools/rfp/ 로 옮긴 것이다.

  python3 tools/rfp_pack.py --culture-standard ../culture-standard            # bundles/rfp/ 전부
  python3 tools/rfp_pack.py --culture-standard ../culture-standard --only 부천시 --out /tmp/rfp

만드는 파일
  bundles/rfp/index.json           시군구 목록(파일 경로·인구·빈칸 수)
  bundles/rfp/rules.json           판별 규칙·보고서 틀(과제 유형·분야·장·장별 과업·표준 목차 셈)
  bundles/rfp/prism.json           프리즘 과제 목록 요약(선행 연구 찾기용, 공개 목록 칸만)
  bundles/rfp/<시도>/<시군구>.json  지역 근거·시설·법정 기준·검증 기준값·근거표·빈칸

넣지 않는 것: 보고서 원문·장 제목(culture-research), 정보나루 집계, 부천 내부 자료, 개인정보, 시설 전화·좌표·주소.
같은 원자료면 같은 결과(오늘 날짜·커밋 번호를 넣지 않는다 → 자료가 안 바뀌면 커밋도 안 생김).
"""
import argparse
import csv
import gzip
import io
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from rfp import defs, engine, frame, prism, standard  # noqa: E402
from rfp import evidence as Q  # noqa: E402
import bundle  # noqa: E402  (tools/bundle.py: 시도·시군구 이름 맞추기 규칙을 같이 쓴다)

LIBFIELD = "도서관·독서·출판"
STD_REL = "data/lbrry/latest.csv.gz"
STD_META = "data/lbrry/meta.json"
VERSION = 1

# 부천(경기 12개 시)에만 있는 칸: 다른 곳에서는 '자료 없음'으로 분명히 보인다(H23 5번).
SMALL_LIBS_NOTE = ("작은도서관 실태조사 표(공립·사립별 대출·예산·지원 비율)는 경기 12개 시 보고서 부록만 정리돼 있고 공개 저장소에 없다. "
                   "작은도서관 수·좌석·장서·면적은 아래 '시설 확인'(전국도서관표준데이터)으로만 본다.")


# ---------- 전국도서관표준데이터 ----------
def norm_lib(ctprvn, signgu, addr=""):
    """표준데이터 시도·시군구 → 묶음 이름(tools/bundle.py norm 과 같은 규칙) + 일반구.
    '서울특별시 도봉구'처럼 시도가 붙은 칸, '창원시 마산합포구'·'용인시처인구' 같은 일반구, 전남광주통합특별시 표기를 맞춘다."""
    g = (signgu or "").strip()
    for p in (ctprvn.strip(), bundle.SIDO_FIX.get(ctprvn.strip(), "")):
        if p and g.startswith(p):
            g = g[len(p):].strip()
    sido, sgg = bundle.norm(ctprvn.strip(), g)
    gu = ""
    m = re.match(r"^\S+?시\s*(\S+구)$", g)
    if m and sgg != g:
        gu = m.group(1)
    elif sgg.endswith("시") and sido != "세종특별자치시":
        toks = (addr or "").split()
        gu = next((t for t in toks[1:4] if t.endswith("구") and t != sgg), "")
    return sido, sgg, gu


def load_std(std_dir, keys=None):
    """표준데이터를 (시도, 시군구) 별 목록으로. 전화·좌표는 원천에서 이미 빠졌고, 주소는 구를 읽고 같은 도서관을 가리는 데만 쓰고 내보내지 않는다.
    keys(묶음 시군구)를 주면 주소가 잘못 적힌 줄은 올린 기관으로 자리를 찾고, 인천 제물포구·영종구 줄은 같은 주소의 옛 중구·동구 줄로 자리를 찾는다.
    같은 도서관을 두 번 올린 줄은 한 줄로 합친다(2026-12-26). culture-standard 를 못 받았으면 빈 목록(시설·법정 칸이 '자료 없음'으로 나오고 나머지는 그대로 만든다)."""
    if not std_dir or not os.path.exists(os.path.join(std_dir, STD_REL)):
        print(f"주의: {std_dir}/{STD_REL} 없음 — 시설·법정 기준 칸은 '자료 없음'", file=sys.stderr)
        return {}, {"수집일": "", "원천": "", "이용조건": ""}
    with gzip.open(os.path.join(std_dir, STD_REL), "rt", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    meta = json.load(open(os.path.join(std_dir, STD_META), encoding="utf-8"))
    out = {}
    for r in rows:
        sido, sgg, gu = norm_lib(r["CTPRVN_NM"], r["SIGNGU_NM"], r["RDNMADR"])
        if keys and (sido, sgg) not in keys and (sido, sgg) not in bundle.SPLIT:
            sido, sgg = bundle.place(sido, sgg, keys) or standard.owner(r, keys) or (sido, sgg)
        out.setdefault((sido, sgg), []).append({
            "이름": r["LBRRY_NM"].strip(), "구분": r["LBRRY_SE"].strip(), "구": gu,
            "좌석": _n0(r["SEAT_CO"]), "도서": _n0(r["BOOK_CO"]), "비도서": _n0(r["NONE_BOOK_CO"]), "연속간행물": _n0(r["PBLICTN_CO"]),
            "면적": _n0(r["BULD_AR"]), "기준일": r["REFERENCE_DATE"], "원천시도": r["CTPRVN_NM"], "_길": standard.road(r["RDNMADR"]), "_주소": r["RDNMADR"].split()[:2]})
    if keys:
        old = {d["_길"]: k for k in bundle.SPLIT_OLD if k in keys for d in out.get(k, []) if d["_길"]}
        for new in sorted(bundle.SPLIT - set(keys)):
            left = []
            for d in out.pop(new, []):
                a = bundle.norm(*d["_주소"]) if len(d["_주소"]) == 2 else None
                k = a if a in bundle.SPLIT_OLD else old.get(d["_길"])
                (out.setdefault(k, []) if k else left).append(d)
            if left:
                out[new] = left
    for k in out:
        out[k], n = standard.merge_libraries(out[k])
        for d in out[k]:
            d.pop("_길"), d.pop("_주소")
        if n:
            meta.setdefault("겹침", {})[k] = n
        out[k].sort(key=lambda d: (d["구"], d["구분"], d["이름"]))
    return out, meta


def std_library_counts(std, meta, keys):
    """도서관 수(표준데이터). 옛 중구·동구로 나누지 못한 제물포구·영종구 줄이 남으면 두 구는 비운다."""
    why = {k: bundle.SPLIT_WHY for k in bundle.SPLIT_OLD if k in keys} if any(k in std for k in bundle.SPLIT - set(keys)) else {}
    return {"값": {k: len(v) for k, v in std.items() if k in keys and k not in why}, "까닭": why, "겹침": meta.get("겹침", {}), "meta": meta}


def _n0(x):
    v = engine._num(x)
    return v if v is not None else 0


# ---------- 지역 묶음 ----------
def weak_variants(M):
    """'아래쪽 지표' 세 가지(받는 쪽이 과제 분야·유형으로 고름): 전체(도서관 분야 중장기·일반), 도서관만(도서관 단일 과제), 문화(다른 분야)."""
    out = {}
    for name, only, drop_lib in (("전체", None, False), ("도서관", ["LIB"], False), ("문화", None, True)):
        MM = {k: v for k, v in M.items() if not (drop_lib and isinstance(v, dict) and v.get("grp") == "LIB")}
        X = {"M": MM, "분야": LIBFIELD if not drop_lib else "문화 일반", "유형": {"id": "plan"}, "주제설정": {"배경 묶음": only} if only else {}}
        out[name] = [{"이름": n, "값": list(v), "비교": c} for _, n, v, c in engine.weak_points(X)]
    return out


def facility(E, sido, sgg, libs, std_meta, M, split_left=False):
    """시설 확인: 도서관 목록(이름·구분·구·좌석·장서·면적), 종류별 합, 구별 공급과 인구 대비, 구 순위."""
    if not libs:
        return {"상태": "자료 없음", "사유": f"전국도서관표준데이터에 {sido} {sgg} 줄이 없음(지자체 등록분만 실림)" if not split_left else bundle.SPLIT_WHY}
    refs = sorted({d["기준일"] for d in libs if d["기준일"]})
    note = ""
    if any(d["원천시도"] == "전남광주통합특별시" for d in libs):
        note = " · 원천 시도 표기 '전남광주통합특별시'를 묶음 이름으로 맞춤"
    twice = (std_meta.get("겹침") or {}).get((sido, sgg), 0)
    if twice:
        note += f" · 같은 도서관을 두 번 올린 {twice}줄은 한 줄로 합침"
    E.source("도서관표준", "culture-standard", STD_REL, f"공공데이터포털 전국도서관표준데이터 {std_meta['원천']}",
             f"수집 {std_meta['수집일']} · 데이터 기준일 {refs[0] if refs else '미확인'}~{refs[-1] if refs else ''}{note}", std_meta["이용조건"])
    F = {"상태": "있음", "목록": []}
    for d in libs:
        c = f"이름={d['이름']}"
        F["목록"].append({"이름": d["이름"], "구분": d["구분"], "구": d["구"], "기준일": d["기준일"],
                         "좌석": list(E.ev(d["좌석"], "도서관표준", c, "SEAT_CO")),
                         "장서": list(E.ev(d["도서"], "도서관표준", c, "BOOK_CO(도서)")),
                         "면적": list(E.ev(d["면적"], "도서관표준", c, "BULD_AR(건물면적 ㎡)")),
                         "자료합": list(E.ev(d["도서"] + d["비도서"] + d["연속간행물"], "도서관표준", c, "BOOK_CO + NONE_BOOK_CO + PBLICTN_CO"))})
    kinds = {}
    for d in libs:
        kinds[d["구분"]] = kinds.get(d["구분"], 0) + 1
    F["종류"] = {k: list(E.ev(v, "도서관표준", f"{sgg}, LBRRY_SE={k}", "행 수")) for k, v in sorted(kinds.items())}
    pub = [d for d in libs if d["구분"] == "공공도서관"]
    F["공공_좌석"] = list(E.ev(sum(d["좌석"] for d in pub), "도서관표준", f"{sgg}, LBRRY_SE=공공도서관", "SEAT_CO 합"))
    F["공공_면적"] = list(E.ev(round(sum(d["면적"] for d in pub), 1), "도서관표준", f"{sgg}, LBRRY_SE=공공도서관", "BULD_AR 합(㎡)"))
    pop = M["_pop"][0]
    if pop:
        F["공공_좌석_1천"] = list(E.ev(round(F["공공_좌석"][0] / pop * 1000, 2), "도서관표준", f"공공도서관 좌석 ÷ 인구(근거 [{M['_pop'][1]}]) × 1천", "소수 둘째"))
        F["작은_1만"] = list(E.ev(round(kinds.get("작은도서관", 0) / pop * 10000, 2), "도서관표준", f"작은도서관 수 ÷ 인구(근거 [{M['_pop'][1]}]) × 1만", "소수 둘째"))
    lc = M.get("lib_cnt", {}).get("값")
    if lc and lc[0] is not None and len(pub) != lc[0]:
        F["총람차이"] = f"표준데이터 공공도서관 {len(pub)}곳 · 총람 {engine._fmt(lc[0])}곳(근거 [{lc[1]}]) — 기준 시점·등록 범위가 달라 원천 확인 필요"
    # 구별(일반구가 있는 시)
    gus = sorted({d["구"] for d in libs if d["구"]})
    popg = M.get("_gu", {})
    G = {}
    for g in gus:
        rs = [d for d in libs if d["구"] == g]
        d = {"공공도서관_수": list(E.ev(sum(x["구분"] == "공공도서관" for x in rs), "도서관표준", f"구={g}, LBRRY_SE=공공도서관", "행 수")),
             "공공도서관_좌석": list(E.ev(sum(x["좌석"] for x in rs if x["구분"] == "공공도서관"), "도서관표준", f"구={g}, LBRRY_SE=공공도서관", "SEAT_CO 합")),
             "공공도서관_면적": list(E.ev(round(sum(x["면적"] for x in rs if x["구분"] == "공공도서관"), 1), "도서관표준", f"구={g}, LBRRY_SE=공공도서관", "BULD_AR 합(㎡)")),
             "작은도서관_수": list(E.ev(sum(x["구분"] == "작은도서관" for x in rs), "도서관표준", f"구={g}, LBRRY_SE=작은도서관", "행 수"))}
        pk = f"{sgg} {g}"
        if pk in popg and "총인구" in popg[pk]:
            p = popg[pk]["총인구"][0]
            d["인구"] = list(popg[pk]["총인구"])
            d["좌석_1천"] = list(E.ev(round(d["공공도서관_좌석"][0] / p * 1000, 2), "도서관표준", f"{g} 공공도서관 좌석 ÷ {g} 인구 × 1천", "소수 둘째"))
            d["면적_1인"] = list(E.ev(round(d["공공도서관_면적"][0] / p, 3), "도서관표준", f"{g} 공공도서관 건물면적 ÷ {g} 인구", "㎡/명, 소수 셋째"))
            d["작은_1만"] = list(E.ev(round(d["작은도서관_수"][0] / p * 10000, 2), "도서관표준", f"{g} 작은도서관 수 ÷ {g} 인구 × 1만", "소수 둘째"))
            if "0~9세" in popg[pk] and d["작은도서관_수"][0]:
                d["아동_작은"] = list(E.ev(round(popg[pk]["0~9세"][0] / d["작은도서관_수"][0]), "도서관표준", f"{g} 0~9세 ÷ {g} 작은도서관 수", "반올림"))
        G[g] = d
    F["구별"] = G
    ranks = {}
    for k, lab in (("좌석_1천", "인구 1천 명당 공공도서관 좌석"), ("면적_1인", "1인당 공공도서관 면적"), ("작은_1만", "인구 1만 명당 작은도서관")):
        vals = {g: d[k][0] for g, d in G.items() if k in d}
        if len(vals) >= 2:
            for g, v in vals.items():
                r_, n_ = engine._rank(list(vals.values()), v)
                ranks.setdefault(g, {})[k] = list(E.ev(f"{r_}/{n_}", "도서관표준", f"{sgg} {n_}개 구의 {lab}", "큰 값이 1위"))
    F["구순위"] = ranks
    return F


def legal(E, sido, sgg, libs, sido_pub, sido_pop, M, law, lib_year="기준연도 미확인"):
    """도서관법 시행령 별표 2(공공도서관 등록요건)와 표준데이터 대조: 시설 면적·자료·법정 최소 사서."""
    L = law["도서관법 시행령 별표 2"]
    E.source("법령", "gov-lib-data", "tools/rfp/law.json", f"국가법령정보센터 도서관법 시행령 [별표 2] {L['원문']}", f"개정 {L['개정']} · 원문 확인 {L['원문 확인']}", "법령(저작권 보호 대상 아님)")
    out = {"기준": {"이름": f"도서관법 시행령 [별표 2] {L['이름']}", "개정": L["개정"], "원문": L["원문"], "확인할 것": L["확인할 것"], "특례": L["특례"]}}
    if not libs:
        out["상태"] = "자료 없음"
        out["사유"] = "전국도서관표준데이터에서 이 지역 도서관 줄을 가려낼 수 없어 대조할 수 없음"
        return out
    out["상태"] = "있음"
    a_pub, a_small = L["시설_㎡"]["국공립 공공도서관"], L["시설_㎡"]["작은도서관"]
    out["면적기준"] = list(E.ev(a_pub, "법령", "시설: 국공립 공공도서관", "㎡ 이상"))
    out["작은면적기준"] = list(E.ev(a_small, "법령", "시설: 작은도서관", "㎡ 이상"))
    out["작은자료기준"] = list(E.ev(L["자료_점"]["작은도서관"], "법령", "자료: 작은도서관", "점 이상"))
    if sido_pop and sido_pub:
        per = round(sido_pop / sido_pub)
        out["공공도서관당인구"] = list(E.ev(per, "법령", f"{sido} 인구(주민등록 시군구 합 {engine._fmt(sido_pop)}) ÷ {sido} 표준데이터 공공도서관 {sido_pub}곳",
                                      "반올림 — 정의는 원문 비고 대조 필요"))
        thr = next(b["점"] for b in L["자료_점"]["국공립 공공도서관"] if b["공공도서관당 인구 미만"] is None or per < b["공공도서관당 인구 미만"])
        out["자료기준"] = list(E.ev(thr, "법령", f"자료: 국공립, 공공도서관당 인구 {engine._fmt(per)}명 구간", "점 이상"))
    else:
        per = None
        out["공공도서관당인구"] = None
        out["자료기준"] = None
        out["빈칸"] = f"{sido} 인구가 정리층에 없어 '공공도서관당 인구'(자료·사서 기준)를 셈하지 못함"
    S = L["사서"]
    pubs, smalls = [], []
    for d in libs:
        c = f"이름={d['이름']}"
        if d["구분"] == "공공도서관":
            row = {"이름": d["이름"], "구": d["구"]}
            row["면적"] = "미확인(0·빈칸)" if not d["면적"] else ("충족" if d["면적"] >= a_pub else "미달")
            tot = d["도서"] + d["비도서"] + d["연속간행물"]
            row["자료"] = "미확인(0·빈칸)" if not tot else ("—" if per is None else ("충족" if tot >= out["자료기준"][0] else "미달"))
            if per is not None:
                need = S["기본"] + max(0, (per - S["인구 단위"])) // S["인구 단위"] + (max(0, d["면적"] - S["면적 단위"]) // S["면적 단위"] if d["면적"] else 0)
                row["최소사서"] = list(E.ev(int(need), "법령", c + f", 공공도서관당 인구 {engine._fmt(per)}, 면적 {engine._fmt(d['면적'])}㎡",
                                         "4 + ⌊(인구−2만)÷2만⌋ + ⌊(면적−330)÷330⌋"))
            pubs.append(row)
        elif d["구분"] == "작은도서관":
            tot = d["도서"] + d["비도서"] + d["연속간행물"]
            smalls.append({"이름": d["이름"], "구": d["구"],
                           "면적": "미확인(0·빈칸)" if not d["면적"] else ("충족" if d["면적"] >= a_small else "미달"),
                           "자료": "미확인(0·빈칸)" if not tot else ("충족" if tot >= L["자료_점"]["작은도서관"] else "미달")})
    def cnt(rows, k, v):
        return sum(r[k] == v for r in rows)
    out["공공"] = {"수": list(E.ev(len(pubs), "도서관표준", f"{sgg}, LBRRY_SE=공공도서관", "행 수")),
                 "면적미달": list(E.ev(cnt(pubs, "면적", "미달"), "법령", f"공공도서관 BULD_AR < {a_pub}㎡", "곳 수")),
                 "면적미확인": list(E.ev(cnt(pubs, "면적", "미확인(0·빈칸)"), "법령", "공공도서관 BULD_AR 0·빈칸", "곳 수")),
                 "목록": pubs}
    if per is not None:
        out["공공"]["자료미달"] = list(E.ev(cnt(pubs, "자료", "미달"), "법령", f"공공도서관 자료합 < {engine._fmt(out['자료기준'][0])}점", "곳 수"))
        out["공공"]["최소사서합"] = list(E.ev(sum(r["최소사서"][0] for r in pubs), "법령", f"{sgg} 공공도서관 {len(pubs)}곳의 법정 최소 사서", "합"))
        sv = M.get("lbrjCnnmCnt", {}).get("값")
        if sv and sv[0] is not None:
            out["공공"]["사서현원"] = list(sv)
            out["공공"]["사서메모"] = f"총람 사서직 현원({lib_year} 기준)과 표준데이터(최근) 도서관 목록의 시점이 달라 참고로만 견줌"
    out["작은"] = {"수": list(E.ev(len(smalls), "도서관표준", f"{sgg}, LBRRY_SE=작은도서관", "행 수")),
                 "면적미달": list(E.ev(cnt(smalls, "면적", "미달"), "법령", f"작은도서관 BULD_AR < {a_small}㎡", "곳 수")),
                 "자료미달": list(E.ev(cnt(smalls, "자료", "미달"), "법령", f"작은도서관 자료합 < {L['자료_점']['작은도서관']}점", "곳 수")),
                 "미달목록": [s for s in smalls if "미달" in (s["면적"], s["자료"])][:20]}
    return out


def verify_base(X):
    """검증표 기준값(지역 지표). 시설·구 칸은 받는 쪽이 대상 구에 맞춰 더한다."""
    out = []
    for key, m in X["M"].items():
        if key.startswith("_") or not isinstance(m, dict) or m.get("값") is None:
            continue
        r = X["E"].rows[m["값"][1] - 1]
        out.append({"키": key, "grp": m["grp"], "항목": m["이름"], "단위": m["단위"], "원자료 값": m["값"][0], "근거": m["값"][1],
                    "기준": r["기준"], "확인": m.get("확인", "")})
    return out


def gaps(sido, sgg, M, F, LG):
    """이 지역에서 비는 칸(사람이 읽는 문장)."""
    g = []
    if not M["_pop"][0]:
        why = bundle.SPLIT_WHY if (sido, sgg) in bundle.SPLIT_OLD else "원천 수집 확인 필요"
        g.append(f"주민등록 인구가 정리층에 없음 → 인구 대비 지표·비슷한 시 비교·연령 인구를 셈하지 못함({why})")
    empty = [m for k, m in M.items() if not k.startswith("_") and isinstance(m, dict) and m.get("값") is None]
    if empty:
        g.append("이 지역 값이 없는 지표: " + ", ".join(m["이름"] for m in empty))
        whys = {}
        for m in empty:
            whys.setdefault(m["메모"].removeprefix(engine.NONE + " — "), []).append(m["이름"])
        g += [f"값이 없는 까닭({', '.join(ns)}): {w}" for w, ns in whys.items()]
    flags = [m["이름"] for k, m in M.items() if not k.startswith("_") and isinstance(m, dict) and m.get("확인")]
    if flags:
        g.append("원천 확인이 필요한 값: " + ", ".join(flags))
    if F.get("상태") != "있음":
        g.append("시설 목록 없음: " + F.get("사유", ""))
    else:
        if F.get("총람차이"):
            g.append(F["총람차이"])
        n_small = F["종류"].get("작은도서관", [0])[0]
        if n_small < 3:
            g.append(f"표준데이터에 작은도서관이 {n_small}곳뿐 — 지자체가 등록한 것만 실려 누락 가능(작은도서관 누리집 목록과 대조 필요)")
    if LG.get("빈칸"):
        g.append(LG["빈칸"])
    g.append("작은도서관 실태조사(공립·사립별 대출·예산·지원 비율): 자료 없음 — " + SMALL_LIBS_NOTE.split(" 작은도서관 수")[0])
    g.append("관별 이용·대출 통계(정보나루 등)·예산 세부·조직 인력·이전 계획 실적: 공개 묶음에 없음 → 발주 부서 제공 자료")
    return g


def region_pack(R, sido, sgg, std, std_meta, sido_pub, sido_pop, law):
    E = Q.Evidence()
    M = engine.region_evidence(E, R, sido, sgg, LIBFIELD, "")
    engine.X_SIDO[0] = sido[:2]
    for k, m in M.items():
        if not k.startswith("_") and isinstance(m, dict):
            m["줄"] = engine.metric_row(m)
    X = {"M": M, "E": E}
    libs = std.get((sido, sgg), [])
    if (sido, sgg) in R.std.get("lbrry", {}).get("까닭", {}):     # 새 구 이름 줄을 옛 구로 나누지 못한 곳: 남은 줄만으로는 모자라 목록도 내지 않는다
        libs = []
    F = facility(E, sido, sgg, libs, std_meta, M, split_left=(sido, sgg) in R.std.get("lbrry", {}).get("까닭", {}))
    LG = legal(E, sido, sgg, libs, sido_pub.get(sido, 0), sido_pop.get(sido), M, law, (R.info.get("총람") or {}).get("기준연도") or "기준연도 미확인")
    gu_md = engine.gu_table(X) if M.get("_gu") else []
    pack = {
        "버전": VERSION, "시도": sido, "시군구": sgg, "종류": sgg[-1],
        "인구": list(M["_pop"]), "비슷한시": list(M["_similar"]), "비슷한시수": list(M["_n"]),
        "지표": {k: _jsonable(m) for k, m in M.items() if not k.startswith("_")},
        "약점": weak_variants(M),
        "구인구": {g: {i: list(v) for i, v in d.items()} for g, d in M.get("_gu", {}).items()},
        "구인구표": "\n".join(gu_md),
        "시설": F,
        "법정": LG,
        "작은도서관": {"상태": "자료 없음", "사유": SMALL_LIBS_NOTE},
        "검증": verify_base(X),
        "빈칸": gaps(sido, sgg, M, F, LG),
        "출처": list(E.sources.values()),
        "근거": [[r["번호"], r["값"], r["출처"], r["조건"], r["계산"]] for r in E.rows],
    }
    return pack


def _jsonable(m):
    d = {}
    for k, v in m.items():
        d[k] = list(v) if isinstance(v, tuple) else v
    return d


# ---------- 공통 파일 ----------
def rules():
    tj = frame.load_json("types.json")
    stats = {t["id"]: {k: v for k, v in t.items() if k not in ("id", "이름", "판별", "설명", "과업", "필요자료")} for t in tj["유형"]}
    types = [dict(t, 통계=stats.get(t["id"], {})) for t in defs.TYPES] + [dict(defs.DEFAULT_TYPE, 통계=stats.get("research", {}))]
    toc = frame.load_json("toc_counts.json")
    return {
        "버전": VERSION, "설명": "정책용역 도구 판별 규칙·보고서 틀(gov-lib-data tools/rfp, 원본 gov-ax-lab scripts/rfp H20). 정규식은 위에서부터 처음 맞은 것.",
        "유형": types, "분야": [{"이름": n, "판별": p} for n, p in defs.FIELDS], "기본분야": "문화 일반",
        "불용어": sorted(defs.STOPWORDS), "도서관종류": defs.KINDS,
        "장": [{"키": k, "이름": n, "판별": p} for k, n, p in defs.SECTIONS], "장순서": defs.ORDER, "장이름": defs.SECTION_NAME,
        "필수장": defs.REQUIRED, "주제": defs.TOPICS, "장별과업": frame.SECTION_TASKS, "장별근거": frame.SECTION_EVIDENCE,
        "인구대비": sorted(engine.PER_CAPITA), "도서관분야": LIBFIELD,
        "시도": prism.SIDO, "시도줄임": prism.SIDO_SHORT,
        "표준목차": toc["유형"], "표준목차원천": toc["원천"],
        "유형사전원천": tj["원천"],
    }


PRISM_COLS = ["과제번호", "과제명", "발주기관", "연구시작", "연구종료", "진행상태", "분야", "보고서", "원천", "유형", "시도", "시군구", "끝", "개월"]
PRISM_URL = "https://www.prism.go.kr/homepage/asmt/"   # 원천 주소가 이 꼴이면 칸을 비워 크기를 줄인다(받는 쪽이 과제번호로 만듦)


def prism_slim(rows, meta):
    data = [[r["과제번호"], r["과제명"], r["발주기관"], r["연구시작"], r["연구종료"], r["진행상태"], r["분야"], 1 if r["_보고서"] else 0,
             "" if r["원천"] == PRISM_URL + r["과제번호"] else r["원천"], r["_유형"], r["_시도"], r["_시군구"], r["_끝"], prism.months(r)] for r in rows]
    return {"버전": VERSION, "원천": "정책연구관리시스템(프리즘) https://www.prism.go.kr", "파일": prism.PRISM, "수집일": meta.get("수집일", ""),
            "이용조건": meta.get("이용조건", ""), "원천주소": PRISM_URL + "{과제번호}", "칸": PRISM_COLS, "줄": data}


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=False)
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if old != s:
        with open(path, "w", encoding="utf-8") as f:
            f.write(s)


def build(lib_data, std_dir, out, only=None):
    R = engine.Region(lib_data)
    std, std_meta = load_std(std_dir, set(R.by))
    if std:
        R.std = dict(standard.counts(std_dir, R.by), lbrry=std_library_counts(std, std_meta, R.by))
    law = frame.load_json("law.json")
    # 시도 합: 시군구로 나눌 수 없는 줄(인천 제물포구·영종구)도 시도 합에는 넣는다. 묶음 시군구에 있는 시도만
    sidos = {s for s, _ in R.by}
    sido_pub, sido_pop = {}, {}
    for (s, g), libs in std.items():
        if s in sidos:
            sido_pub[s] = sido_pub.get(s, 0) + sum(d["구분"] == "공공도서관" for d in libs)
    for (s, g, did, item), rs in R.urows.items():
        k = bundle.norm(s, g)
        if did == "population" and item == "총인구" and " " not in g and k[0] in sidos:
            sido_pop[k[0]] = sido_pop.get(k[0], 0) + engine._num(rs[0]["값"])
    for k, r in R.by.items():               # 인구 줄이 빠진 시군구가 있는 시도는 합을 쓰지 않는다(시군구로 나눌 수 없을 뿐인 곳은 시도 합에 들어 있음)
        if not r.get("pop") and k not in bundle.SPLIT_OLD:
            sido_pop[k[0]] = None
    rows = prism.load(lib_data)
    pm = json.loads(Q.read_text(lib_data, prism.PRISM_META))
    write_json(os.path.join(out, "rules.json"), rules())
    write_json(os.path.join(out, "prism.json"), prism_slim(rows, pm))
    index = []
    for sido, sgg in sorted(R.by):
        if only and sgg not in only and f"{sido} {sgg}" not in only:
            continue
        p = region_pack(R, sido, sgg, std, std_meta, sido_pub, sido_pop, law)
        rel = f"{sido}/{sgg}.json"
        write_json(os.path.join(out, rel), p)
        index.append({"시도": sido, "시군구": sgg, "파일": rel, "인구": p["인구"][0], "도서관(표준)": len(std.get((sido, sgg), [])), "빈칸": len(p["빈칸"])})
    if not only:
        write_json(os.path.join(out, "index.json"), {"버전": VERSION, "설명": "정책용역 근거 묶음 목록(tools/rfp_pack.py)", "자료": {
            "묶음": engine.BUNDLE, "정리층": Q.UNIFIED, "도서관표준": f"culture-standard {STD_REL} (수집 {std_meta['수집일'] or '못 받음'})",
            "프리즘": f"{prism.PRISM} (수집 {pm.get('수집일', '')})"}, "시군구": index})
    return index


GOLDEN_CASES = [  # MCP(자바스크립트로 옮긴 판별·선행 연구)가 파이썬과 같은 답을 내는지 맞춰 보는 본보기
    ("도서관 중장기 발전계획", "대구광역시 수성구"), ("도서관 중장기 발전계획", "충청북도 옥천군"), ("도서관 중장기 발전계획", "광주광역시 북구"), ("도서관 중장기 발전계획", "대구 수성구"), ("작은도서관 조성", "울산 북구"),
    ("부천시 도서관 중장기 발전계획", "부천시"), ("부천 작은도서관 운영 활성화", ""), ("소사도서관 건립 타당성", "부천시"),
    ("작은도서관 운영 활성화 방안", "옥천군"), ("수성구립 범어도서관 리모델링 기본구상", "수성구"), ("2027 독서문화 실태조사", "광주 북구"),
    ("공공도서관 민간위탁 운영방안", "강릉시"), ("문화예술 축제 활성화 연구", "전주시"), ("아무 낱말", "세종시"),
    ("어린이도서관 프로그램 개발", "창원시"), ("생활문화센터 운영성과 평가", "서울특별시 중구"),
]


def golden(lib_data):
    R = engine.Region(lib_data)
    rows = prism.load(lib_data)
    out = []
    for title, reg in GOLDEN_CASES:
        sido, sgg = R.resolve(reg or title)
        ty = defs.classify(title)
        field = defs.field_of(title)
        _, _, erase = prism.parse_region(title)
        subj = defs.subject_words(title, erase + [sgg, sgg[:-1]], drop=ty["판별"]) if sgg else []
        P_, info = prism.prior(rows, title, sido, sgg, n=10, ty=ty["id"], field=field, subj=subj)
        med, nm, scope = prism.duration(rows, ty["id"], field)
        sk, n_toc, toc_scope, _ = frame.skeleton(ty["id"], field)
        same = [r for r in rows if r["_유형"] == ty["id"] and field in r["분야"]]
        out.append({"과제명": title, "지역": reg, "시도": sido, "시군구": sgg, "유형": ty["id"], "분야": field, "주제": subj,
                    "주제설정": defs.topic_of(subj), "시설명": defs.facility_name(title),
                    "선행": [[p["과제번호"], p["관련도"], p["지역"]] for p in P_], "후보수": info["후보 수"],
                    "기간": [med, nm, scope], "목차": [c["장"] for c in sk], "목차표본": n_toc, "목차범위": toc_scope,
                    "같은유형": len(same), "같은유형최근": sum(r["_끝"][:4] >= "2023" for r in same), "같은유형보고서": sum(r["_보고서"] for r in same),
                    "지역선행": [p["과제번호"] for p in prism.local_prior(rows, sido, sgg, field)] if sgg else []})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lib-data", default=ROOT)
    ap.add_argument("--culture-standard", default=os.path.join(os.path.dirname(ROOT), "culture-standard"))
    ap.add_argument("--out", default=os.path.join(ROOT, "bundles", "rfp"))
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--golden", help="MCP 시험용 본보기 JSON 을 이 경로에 쓰고 끝냄")
    a = ap.parse_args()
    if a.golden:
        write_json(a.golden, golden(a.lib_data))
        print(f"본보기 {len(GOLDEN_CASES)}건 → {a.golden}")
        return
    idx = build(a.lib_data, a.culture_standard, a.out, a.only)
    print(f"근거 묶음 {len(idx)}곳 → {a.out}")


if __name__ == "__main__":
    main()
