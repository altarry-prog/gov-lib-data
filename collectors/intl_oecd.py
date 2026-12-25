"""OECD 기능별 정부 지출(COFOG) 가운데 문화·여가·종교(GF08) — 한국과 약 38개 나라, 일반정부·지방정부 (2026-12-25).

Eurostat(gov_10a_exp)에는 한국이 없다. 여기서는 한국과 같은 잣대로 '나라 살림에서 문화·여가에 쓰는 몫'과 '그 가운데 지방정부가 쓰는 몫'을 견준다.
한국은 GF08(문화·여가·종교 합)만 내고 문화서비스(GF0802, 도서관이 들어가는 칸)는 비어 있다(2026-12-25 응답에서 봄) → 도서관 예산 비교로 쓰지 않는다.

원천 API(열쇠 없음, SDMX): https://sdmx.oecd.org/public/rest/data/OECD.SDD.NAD,DSD_NASEC10@DF_TABLE11,1.1/<열쇠>?format=jsondata
이용조건: OECD 이용 약관 — 출처를 적으면 상업 이용까지 자유(자료 묶음에 다른 제한이 적혀 있지 않은 한).
결과: data/intl/oecd/cofog_culture.csv.gz(한 줄 = 값 하나, 백만 자국통화), share.csv(비중, 우리가 셈), meta.json. 새 응답이 앞보다 크게 적으면 앞 표를 지킨다.
사용: python3 collectors/intl_oecd.py
"""
import argparse
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intl_common as C  # noqa: E402

FLOW = "https://sdmx.oecd.org/public/rest/data/OECD.SDD.NAD,DSD_NASEC10@DF_TABLE11,1.1/"
FUNC = {"_T": "총지출", "GF08": "문화·여가·종교", "GF0801": "여가·체육 서비스", "GF0802": "문화서비스(도서관 포함)", "GF0803": "방송·출판 서비스",
        "GF0804": "종교·그 밖의 공동체 서비스", "GF0805": "문화·여가·종교 연구개발", "GF0806": "그 밖의 문화·여가·종교"}
SECTOR = {"S13": "일반정부", "S1313": "지방정부"}
# 차원 차례: FREQ.REF_AREA.SECTOR.COUNTERPART.ENTRY.TRANSACTION.INSTR.EXPENDITURE.UNIT.VALUATION.PRICE.TRANSFORMATION.TABLE
KEY = ".".join(["A", "", "+".join(SECTOR), "", "", "OTE", "", "+".join(FUNC), "XDC", "", "V", "N", ""])
START = 2000


def flatten(js):
    """SDMX-JSON(AllDimensions) → 줄. 열쇠 '0:1:…' 의 자리를 차원 값으로 바꾼다."""
    d = js.get("data") or js
    st = d.get("structure") or (d.get("structures") or [{}])[0]
    dims = sorted(st["dimensions"]["observation"], key=lambda x: x.get("keyPosition", 99))
    atts = [a["id"] for a in st["attributes"]["observation"]]
    avals = {a["id"]: a.get("values") or [] for a in st["attributes"]["observation"]}
    pos = {x["id"]: i for i, x in enumerate(dims)}
    rows = []
    for key, o in d["dataSets"][0]["observations"].items():
        if not o or o[0] is None:
            continue
        ix = [int(k) for k in key.split(":")]
        v = {n: dims[i]["values"][ix[i]] for n, i in pos.items()}
        a = {}
        for n, k in zip(atts, o[1:]):
            a[n] = avals[n][k]["id"] if isinstance(k, int) and k < len(avals[n]) else ""
        mult = int(a.get("UNIT_MULT") or 6)
        rows.append({"나라코드": v["REF_AREA"]["id"], "나라": v["REF_AREA"].get("name", ""), "정부코드": v["SECTOR"]["id"], "정부": SECTOR.get(v["SECTOR"]["id"], ""),
                     "기능코드": v["EXPENDITURE"]["id"], "기능": FUNC.get(v["EXPENDITURE"]["id"], ""), "연도": v["TIME_PERIOD"]["id"],
                     "값(백만 자국통화)": o[0] if mult == 6 else o[0] * 10 ** (mult - 6), "통화": a.get("CURRENCY", ""), "표시": a.get("OBS_STATUS", "")})
    return sorted(rows, key=lambda r: (r["나라코드"], r["정부코드"], r["기능코드"], r["연도"]))


def shares(rows):
    v = {(r["나라코드"], r["정부코드"], r["기능코드"], r["연도"]): float(r["값(백만 자국통화)"]) for r in rows}
    name = {r["나라코드"]: r["나라"] for r in rows}

    def pct(a, b):
        return "" if a is None or not b else round(100 * a / b, 2)
    out = []
    for c, y in sorted({(k[0], k[3]) for k in v}):
        g = lambda s, f: v.get((c, s, f, y))  # noqa: E731, B023
        r = {"나라코드": c, "나라": name[c], "연도": y, "총지출 가운데 문화·여가·종교(%)": pct(g("S13", "GF08"), g("S13", "_T")),
             "총지출 가운데 문화서비스(%)": pct(g("S13", "GF0802"), g("S13", "_T")),
             "지방정부 총지출 가운데 문화·여가·종교(%)": pct(g("S1313", "GF08"), g("S1313", "_T")),
             "문화·여가·종교 지출 가운데 지방정부 몫(%)": pct(g("S1313", "GF08"), g("S13", "GF08"))}
        if any(r[k] != "" for k in list(r)[3:]):
            out.append(r)
    return out


def run(get=C.http, log=print, today=None, wait=10, root=C.ROOT):
    today = today or dt.date.today().isoformat()
    out = os.path.join(root, "data", "intl", "oecd")
    os.makedirs(out, exist_ok=True)
    f = os.path.join(out, "cofog_culture.csv.gz")
    mp = os.path.join(out, "meta.json")
    old = {}
    if os.path.exists(mp) and os.path.exists(f):
        with open(mp, encoding="utf-8") as fh:
            old = C.load(fh.read())
    skipped, got = [], {}
    try:
        rows = flatten(C.load(get(f"{FLOW}{KEY}?startPeriod={START}&dimensionAtObservation=AllDimensions&format=jsondata", wait=wait), "OECD"))
        if not any(r["나라코드"] == "KOR" for r in rows):
            raise RuntimeError(f"한국 줄 없음(받은 줄 {len(rows)})")
        if len(rows) < 0.8 * int(old.get("건수") or 0):
            raise RuntimeError(f"덜 받음: 앞서 {old['건수']}줄, 이번 {len(rows)}줄 — 앞 표를 지킴")
        C.write_gz(f, list(rows[0]), [list(r.values()) for r in rows])
        sh = shares(rows)
        C.write_csv(os.path.join(out, "share.csv"), list(sh[0]), sh)
        kor = [r["연도"] for r in rows if r["나라코드"] == "KOR"]
        got = {"수집일": today, "기준일": f"{min(r['연도'] for r in rows)}~{max(r['연도'] for r in rows)}년(한국 {min(kor)}~{max(kor)}년)", "건수": len(rows),
               "나라 수": len({r["나라코드"] for r in rows}), "한국에 있는 기능": sorted({r["기능코드"] for r in rows if r["나라코드"] == "KOR"})}
    except Exception as e:  # noqa: BLE001
        skipped.append(str(e)[:200])
        got = {k: old[k] for k in ("수집일", "기준일", "건수", "나라 수", "한국에 있는 기능") if k in old} or {"수집일": today}
        got["마지막 실패"] = f"{today} {str(e)[:150]}"
    meta = {"자료": "OECD 나라별 문화·여가·종교 정부 지출(COFOG GF08, 한국 포함)", "원천": "OECD Data Explorer, Annual government expenditure by function (COFOG), DSD_NASEC10@DF_TABLE11",
            "원천주소": "https://sdmx.oecd.org/public/rest/dataflow/OECD.SDD.NAD/DSD_NASEC10@DF_TABLE11", **got,
            "이용조건": "OECD 이용 약관: 출처 표시 후 자유 이용(상업 이용 포함). 출처 표시와 가공 표시", "이용조건 주소": "https://www.oecd.org/en/about/terms-conditions.html",
            "건너뜀": skipped, "공간 단위": "나라", "가공함": "share.csv 의 비중은 OECD 값으로 우리가 셈(소수 둘째 자리). cofog_culture 의 숫자는 고치지 않음",
            "주의": "한국은 문화서비스(GF0802)를 내지 않아 GF08 합만 견줄 수 있음(체육·방송·종교가 함께 듦). 도서관 예산 비교로 쓰지 않음. 정부 사이 이전 때문에 지방정부 몫은 어림",
            "세분화": "해외 지도 INT"}
    C.save_meta(out, meta, int(os.path.exists(f)))
    log(f"oecd: {meta['상태']} 줄 {meta.get('건수', 0)}, 건너뜀 {skipped}")
    return meta


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    run()
