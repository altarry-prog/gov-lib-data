"""나라별 총인구 — 나라 비교표(intl_compare.py)의 1인당 값을 셈할 분모 (2026-12-26).

통계청 표에 인구가 함께 없는 나라(일본·싱가포르·네덜란드·노르웨이·에스토니아·라트비아·호주)와, 인구 표가 요청 한도에 자주 걸리는 폴란드에 쓴다.
원천: 세계은행 세계개발지표 SP.POP.TOTL. 열쇠 없이 한 번 부른다(2026-12-26 응답과 지표 설명 쪽을 열어 봄).
  GET https://api.worldbank.org/v2/country/JPN;NLD/indicator/SP.POP.TOTL?format=json&per_page=20000&date=1990:2026
  → [{"page": 1, "pages": 1, "total": …, "lastupdated": "2026-12-16"}, [{"countryiso3code": "JPN", "date": "2025", "value": 123366734, …}, …]]
뜻: 그 해 한가운데(7월 1일 무렵)에 그 나라에 사는 모든 사람의 추계(국적·체류 자격 무관). 원천이 해마다 지난 값도 고쳐 낸다.
이용조건 CC BY 4.0(https://databank.worldbank.org/metadataglossary/World-Development-Indicators/series/SP.POP.TOTL 의 License Type).
결과: data/intl/population/population.csv(나라코드·연도·인구), meta.json. 어느 나라를 받을지는 catalog/intl_compare.json 의 '나라'(세 글자 코드만).
덜 온 응답이면 아무것도 바꾸지 않고, 못 받은 나라는 앞서 받은 값을 그대로 둔다.
사용: python3 collectors/intl_population.py
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intl_common as C  # noqa: E402

API = "https://api.worldbank.org/v2/country/{c}/indicator/SP.POP.TOTL?format=json&per_page={n}&date={a}:{b}"
START, SIZE = 1990, 20000
FIELDS = ["나라코드", "연도", "인구"]
CONF = "catalog/intl_compare.json"


def codes(root):
    """비교표의 나라 가운데 세 글자 나라 코드만(CA-QC·GB-ENG 같은 지역은 세계은행에 없다)."""
    with open(os.path.join(root, CONF), encoding="utf-8") as f:
        return [c for c in json.load(f)["나라"] if re.fullmatch(r"[A-Z]{3}", c)]


def parse(js, want):
    """응답 → ({(나라, 연도): 인구}, 원천 갱신일). 덜 왔거나 오류 글이면 RuntimeError."""
    if not isinstance(js, list) or len(js) != 2 or not isinstance(js[1], list):
        raise RuntimeError(f"뜻밖의 응답: {json.dumps(js, ensure_ascii=False)[:120]}")
    head, rows = js
    if head.get("pages") != 1 or len(rows) != head.get("total"):
        raise RuntimeError(f"덜 받음: {len(rows)} / {head.get('total')}줄, {head.get('pages')}쪽")
    out = {}
    for r in rows:
        if (r.get("indicator") or {}).get("id") != "SP.POP.TOTL":
            raise RuntimeError(f"다른 지표: {str(r.get('indicator'))[:80]}")
        c, y, v = r.get("countryiso3code"), str(r.get("date")), r.get("value")
        if v is None or c not in want:
            continue
        if not re.fullmatch(r"\d{4}", y) or not isinstance(v, (int, float)) or v <= 0:
            raise RuntimeError(f"값이 이상함: {c} {y} {str(v)[:30]}")
        out[(c, y)] = round(v)
    return out, str(head.get("lastupdated") or "")


def run(get=C.http, log=print, today=None, root=C.ROOT):
    today = today or dt.date.today().isoformat()
    want = codes(root)
    out = os.path.join(root, "data", "intl", "population")
    p = os.path.join(out, "population.csv")
    have = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig", newline="") as f:
            have = {(r["나라코드"], r["연도"]): int(r["인구"]) for r in csv.DictReader(f)}
    os.makedirs(out, exist_ok=True)
    skipped, done, updated = [], [], ""
    try:
        got, updated = parse(C.load(get(API.format(c=";".join(want), n=SIZE, a=START, b=int(today[:4]))), "세계은행 인구"), set(want))
        done = sorted({c for c, _ in got})
        have = {k: v for k, v in have.items() if k[0] not in done and k[0] in want}   # 받은 나라는 통째로 새 판(지난 값도 고쳐 나온다)
        have.update(got)
        skipped = [f"{c}: 응답에 값 없음" for c in want if c not in done]
    except Exception as e:  # noqa: BLE001
        skipped = [f"세계은행 인구: {str(e)[:160]}"]
    if done:
        rows = [{"나라코드": c, "연도": y, "인구": v} for (c, y), v in sorted(have.items(), key=lambda t: (want.index(t[0][0]), t[0][1]))]
        C.write_csv(p + ".part", FIELDS, rows)
        os.replace(p + ".part", p)
    ys = [y for _, y in have]
    meta = {"자료": "나라별 총인구(나라 비교표의 분모)", "원천": "세계은행 세계개발지표(World Development Indicators) SP.POP.TOTL",
            "원천주소": "https://databank.worldbank.org/metadataglossary/World-Development-Indicators/series/SP.POP.TOTL", "수집일": today,
            "기준일": f"해마다 한가운데(7월 1일 무렵) 추계, {min(ys)}~{max(ys)}년" if ys else "", "원천 갱신일": updated,
            "이용조건": "CC BY 4.0(지표 설명 쪽의 License Type). 출처(World Bank, World Development Indicators) 표시",
            "이용조건 주소": "https://datacatalog.worldbank.org/int/public-licenses#cc-by", "건수": len(have), "나라 수": len({c for c, _ in have}),
            "이번에": done, "건너뜀": skipped, "공간 단위": "나라", "가공함": "세 칸만 남김. 숫자는 고치지 않음",
            "주의": "그 나라에 사는 모든 사람의 추계(국적 무관)라 우리 주민등록 인구와 뜻이 조금 다름. 지난 해 값도 원천이 고쳐 낼 수 있음", "세분화": "해외 지도 INT"}
    C.save_meta(out, meta, len(have))
    log(f"population: {meta['상태']} 나라 {meta['나라 수']}/{len(want)}, 줄 {len(have)}, 건너뜀 {len(skipped)}" + "".join(f"\n  - {s}" for s in skipped))
    return meta


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    run()
