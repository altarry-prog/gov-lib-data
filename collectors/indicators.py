"""근거 숫자 표(H25 엔진, 2026-12-07): 시군구 × 지표 → 값 + 분자·분모 + 기준 + 출처.

정의는 catalog/indicators.json 하나에서만 정한다(무엇을 세고 무엇으로 나누는지). 숫자를 이야기로·성적표·팩트체커·MCP 같은 화면은 이 표를 읽기만 한다.
입력: 국가도서관통계 최근 결과표(data/libsta_ref/tables/<연도>_원자료_분석용.csv.gz), 주민등록 인구(data/population/by_sigungu.csv).
결과: data/indicators/by_sigungu.csv(긴 표), data/indicators/rank_<시도>.csv(시도 안 순위, 경기부터), data/indicators/meta.json.
값이 비거나 분모가 0이면 값을 비우고 '계산 안 됨'으로 남긴다(지어내지 않음).
"""
import csv
import datetime as dt
import glob
import gzip
import io
import json
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DEF = os.path.join(ROOT, "catalog", "indicators.json")
SIDO = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전", "울산광역시": "울산",
        "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원", "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북",
        "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주"}


def num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except ValueError:
        return None


GJ_GU = {"동구", "서구", "남구", "북구", "광산구"}
# 2026 행정구역 개편: 결과표(2025)는 옛 이름, 인구(2026)는 새 이름 → 옛 묶음으로 맞춘다
LIB_GROUP = {("인천", "중구"): ("인천", "중구·동구(제물포구·영종구)"), ("인천", "동구"): ("인천", "중구·동구(제물포구·영종구)"),
             ("인천", "서구"): ("인천", "서구(서해구·검단구)")}
POP_GROUP = {("인천", "제물포구"): ("인천", "중구·동구(제물포구·영종구)"), ("인천", "영종구"): ("인천", "중구·동구(제물포구·영종구)"),
             ("인천", "서해구"): ("인천", "서구(서해구·검단구)"), ("인천", "검단구"): ("인천", "서구(서해구·검단구)")}


def sido(x):
    x = (x or "").strip()
    return SIDO.get(x, x[:2])


def libsta_years(root):
    return sorted(os.path.basename(f)[:4] for f in glob.glob(os.path.join(root, "data", "libsta_ref", "tables", "*_원자료_분석용.csv.gz")))


def libsta(root, year=None):
    ys = libsta_years(root)
    if not ys:
        return [], ""
    year = year or ys[-1]
    p = os.path.join(root, "data", "libsta_ref", "tables", f"{year}_원자료_분석용.csv.gz")
    rows = list(csv.DictReader(io.StringIO(gzip.open(p, "rt", encoding="utf-8-sig").read())))
    return rows, year


def population(root, year=None):
    p = os.path.join(root, "data", "population", "by_sigungu.csv")
    yp = os.path.join(root, "data", "population", f"by_sigungu_{year}12.csv") if year else ""
    if yp and os.path.exists(yp):   # 2026-12-07: 결과표 그 해 연말 인구가 있으면 그것으로 나눈다(해 비교가 맞게)
        p = yp
    out, ym = {}, ""
    if not os.path.exists(p):
        return out, ym
    for r in csv.DictReader(open(p, encoding="utf-8-sig")):
        sg = (r.get("시군구") or "").strip()
        sd = sido(r.get("시도"))
        if (r.get("시도") or "").startswith("세종") and not sg:
            sg = "세종시"
        if (r.get("시도") or "") == "전남광주통합특별시":
            sd = "광주" if sg in GJ_GU else "전남"
        if not sg or " " in sg:   # '부천시 원미구' 같은 구 줄은 빼고 시 줄만
            continue
        ages = {}
        for k, v in r.items():
            m = re.fullmatch(r"(male|feml)(\d+)AgeNmprCnt", k or "")
            if m and num(v) is not None:
                ages[int(m.group(2))] = ages.get(int(m.group(2)), 0) + num(v)
        k = POP_GROUP.get((sd, sg)) or LIB_GROUP.get((sd, sg), (sd, sg))   # 2026-12-25: 연말 인구 파일은 옛 이름(중구·동구·서구)이라 옛 이름도 묶는다
        cur = out.setdefault(k, {"인구": 0, "인구70+": 0, "인구0-19": 0})
        cur["인구"] += num(r.get("총인구") or r.get("totNmprCnt")) or 0
        cur["인구70+"] += sum(v for a, v in ages.items() if a >= 70)
        cur["인구0-19"] += sum(v for a, v in ages.items() if a < 20)
        ym = r.get("statsYm") or r.get("statsYm".lower()) or ym
    return out, ym


def repeated(one, values):
    """'두 번 더해진 값' 한 줄과 그 시군구 관마다의 값 → 뺄 관의 자리. 원표가 적어 둔 모양과 다르면 아무것도 빼지 않는다."""
    hit = {i for i, v in enumerate(values) if v in one["되풀이한 값"]}
    return hit if one["전체"] in values and len(hit) == one["되풀이한 관 수"] else set()


def run(root=ROOT, defs=DEF, today=None, log=print, year=None, latest=True):
    """year: 결과표 연도(없으면 가장 최근). latest=True 면 by_sigungu.csv·rank_경기.csv 도 쓴다. 해마다 by_sigungu_<연도>.csv·rank_경기_<연도>.csv."""
    today = today or dt.date.today().isoformat()
    spec = json.load(open(defs, encoding="utf-8"))
    rows, year = libsta(root, year)
    pop, ym = population(root, year)
    alias = (spec.get("칸 별칭") or {}).get(year, {})
    header = set(rows[0]) if rows else set()

    def col(c):
        return alias.get(c, c)

    def has(cs):   # 정의 칸이 그 해 표에 모두 있어야 계산(없으면 0 이 아니라 '계산 안 됨')
        return all(col(c) in header for c in cs)
    if not rows:
        log("국가도서관통계 결과표 없음")
        return {}
    agg = {}
    for r in rows:
        k = (sido(r.get("지역")), (r.get("시군구") or "").strip())
        k = LIB_GROUP.get(k, k)
        a = agg.setdefault(k, {"@관수": 0})
        a["@관수"] += 1
        for c, v in r.items():
            x = num(v)
            if x is not None:
                a[c] = a.get(c, 0) + x
            else:
                a["#빈:" + str(c)] = a.get("#빈:" + str(c), 0) + 1   # 값이 빈 도서관 수(합계가 작게 나올 수 있음을 알림)
    minus, fixed = {}, []   # 2027-01-01: 한 관이 전체를, 나머지 관이 나눈 값을 또 적은 곳은 나눈 값을 뺀다
    for one in spec.get("두 번 더해진 값", {}).get("줄", []):
        ind = next((i for i in spec["지표"] if i["id"] == one["지표id"]), None)
        if one["해"] != year or not ind or not has(ind["분자"]):
            continue
        k = (one["시도"], one["시군구"])
        vals = [sum(num(r.get(col(c))) or 0 for c in ind["분자"]) for r in rows if (sido(r.get("지역")), (r.get("시군구") or "").strip()) == k]
        hit = repeated(one, vals)
        if hit:
            minus[k, ind["id"]] = sum(vals[i] for i in hit)
            fixed.append({"시도": k[0], "시군구": k[1], "지표": ind["이름"], "뺀 값": minus[k, ind["id"]], "뺀 관": len(hit)})
        elif vals:
            log(f"::warning::두 번 더해진 값 {' '.join(k)} {year} {ind['이름']}: 원표 모양이 달라져 빼지 않음(catalog/indicators.json 확인)")
    long, unmatched = [], []
    for (sd, sg), a in sorted(agg.items()):
        p = pop.get((sd, sg))
        if not p:
            unmatched.append(f"{sd} {sg}")
        base = dict(a, **(p or {}))
        vals = {}
        for ind in spec["지표"]:
            if isinstance(ind["분자"], str):
                numer = base.get(ind["분자"], base.get(ind["분자"].lstrip("@")))
            else:
                numer = sum(base.get(col(c), 0) for c in ind["분자"]) if has(ind["분자"]) else None
            cut = minus.get(((sd, sg), ind["id"]), 0)
            if numer is not None:
                numer -= cut
            denom_key = ind.get("분모")
            if denom_key is None:
                denom = 1
            elif denom_key in vals:   # 앞에서 계산한 지표 값(예: 사서 수)
                denom = vals[denom_key]
            elif denom_key == "loans":
                lc = ("인쇄자료대출_어린이_합계", "인쇄자료대출_청소년_합계", "인쇄자료대출_성인_합계")
                denom = sum(base.get(col(c), 0) for c in lc) if has(lc) else None
            elif denom_key == "budget":
                denom = base.get(col("2025년도 결산액_합계")) if has(["2025년도 결산액_합계"]) else None
            else:
                denom = base.get(denom_key)
            ok = numer is not None and denom not in (None, 0)
            v = round(numer / denom * ind["배수"], 2) if ok else None
            vals[ind["id"]] = v
            long.append({"시도": sd, "시군구": sg, "지표id": ind["id"], "지표": ind["이름"], "값": "" if v is None else v, "단위": ind["단위"],
                         "분자": "" if numer is None else round(numer, 2), "분모": "" if denom in (None,) else round(denom, 2) if denom_key else "",
                         "기준": f"국가도서관통계 {year}년 결과표" + (f" · 주민등록 인구 {ym}" if denom_key == "인구" or str(ind["분자"]).startswith("@인구") else ""),
                         "값 빠진 관": max([a.get("#빈:" + col(c), 0) for c in ind["분자"]] or [0]) if isinstance(ind["분자"], list) else 0,
                         "상태": "" if ok else "계산 안 됨", "비고": f"한 관에 적힌 전체를 다른 관이 나눠 또 적은 {cut:,.0f}을 뺌" if cut else ""})
    out = os.path.join(root, "data", "indicators")
    os.makedirs(out, exist_ok=True)
    fields = ["시도", "시군구", "지표id", "지표", "값", "단위", "분자", "분모", "기준", "값 빠진 관", "상태", "비고"]
    for name in ([f"by_sigungu_{year}.csv"] + (["by_sigungu.csv"] if latest else [])):
        with open(os.path.join(out, name), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(long)
    for sd in ("경기",):   # 시도 안 순위표(경기부터). 순위는 값이 큰 쪽이 1위(사서 1명당 인구는 작은 쪽이 1위)
        sub = [x for x in long if x["시도"] == sd and x["값"] != ""]
        by = {}
        for x in sub:
            by.setdefault(x["지표id"], []).append(x)
        table = {}
        for iid, xs in by.items():
            rev = iid not in ("pop_per_librarian",)
            for i, x in enumerate(sorted(xs, key=lambda x: float(x["값"]), reverse=rev), 1):
                t = table.setdefault(x["시군구"], {"시군구": x["시군구"]})
                t[iid] = x["값"]
                t[iid + "_순위"] = f"{i}/{len(xs)}"
        cols = ["시군구"] + [c for ind in spec["지표"] for c in (ind["id"], ind["id"] + "_순위")]
        for name in ([f"rank_{sd}_{year}.csv"] + ([f"rank_{sd}.csv"] if latest else [])):
            with open(os.path.join(out, name), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(sorted(table.values(), key=lambda t: t["시군구"]))
    meta = {"자료": "근거 숫자 표(시군구 × 지표)", "만든 날": today, "정의": "catalog/indicators.json", "지표 수": len(spec["지표"]),
            "시군구 수": len(agg), "인구와 못 맞춘 시군구": unmatched, "기준": f"국가도서관통계 {year}년 결과표, 주민등록 인구 {ym}",
            "원천": ["https://www.libsta.go.kr", "https://www.data.go.kr/data/15108071/openapi.do"],
            "이용조건": "국가도서관통계 공개 통계(출처: 국립중앙도서관)·주민등록 인구 통계(출처: 행정안전부)",
            "주의": "범위는 공공도서관 결과표(작은도서관·학교도서관 제외). 결과표의 결산은 그 해 결산, 인구는 기준 연월 값이라 해가 다를 수 있음. 인과로 읽지 않는다", "상태": "완료"}
    meta["계산 안 된 지표"] = sorted({x["지표id"] for x in long if x["상태"]})
    if fixed:
        meta["두 번 더해져 뺀 값"] = fixed
    if not str(ym).startswith(str(year)):
        meta["주의"] += f". 인구는 {ym} 한 시점으로 나눔(결과표 {year}년 연말 인구가 아직 없음)"
    json.dump(meta, open(os.path.join(out, "meta.json" if latest else f"meta_{year}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"근거 숫자 표 {year}: 시군구 {len(agg)} · 지표 {len(spec['지표'])} · 인구 못 맞춤 {len(unmatched)}")
    return meta


if __name__ == "__main__":
    ys = libsta_years(ROOT)
    for y in ys[-2:-1]:   # 작년(최근 하나 전) 표 — 작년 비교용(H28 요청 12-07)
        run(year=y, latest=False)
    run()
