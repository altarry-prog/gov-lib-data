"""열린재정(기획예산처·한국재정정보원) 중앙정부 세부사업별 예산 — 도서관·독서·디지털 포용 사업 국비 확인용(H24-5).

원천: 열린재정 OPEN API https://openapi.openfiscaldata.go.kr/<서비스>?Key=&Type=json&pIndex=&pSize=  (키 OPENFISCAL_KEY, 기록에서 가림)
- ExpenditureBudgetInit5 : 세부사업 예산편성현황(총액)  (요청인자 FSCL_YY 회계연도, OFFC_NM 소관, FSCL_NM 회계)
- ExpenditureBudgetAdd7  : 세출 세부사업 예산편성현황(추경 포함) (FSCL_YY)
  서비스 이름·요청인자는 열린재정 데이터 상세의 샘플 URL 로 확인(2026-12-01). 응답 칸 이름은 첫 실행에서 확인.
결과(data/openfiscal/): <서비스>/<연도>_<소관>.csv(그 소관 전체), focus.csv(도서관·독서·디지털 포용 낱말이 든 사업), meta.json.
망 오류는 3번 다시 시도하고, 그래도 안 되면 그 (서비스·연도·소관)만 건너뛰고 기록한다.
사용: python3 collectors/openfiscal.py run [--years 2020-2027]
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import time
import urllib.parse
import urllib.request

BASE = "https://openapi.openfiscaldata.go.kr/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "openfiscal")
SERVICES = {"ExpenditureBudgetInit5": "세부사업 예산편성현황(총액)", "ExpenditureBudgetAdd7": "세출 세부사업 예산편성현황(추경 포함)"}
OFFICES = ["문화체육관광부", "과학기술정보통신부", "교육부", "행정안전부"]
FOCUS = re.compile(r"도서관|독서|책\s*읽|출판|디지털배움터|디지털\s*역량|디지털\s*포용|정보격차|작은도서관|지역문화|문화기반|생활문화|"
                   r"실감형|창작공간|메이커|인공지능\s*(교육|체험|활용)|AI\s*(교육|체험)")
LICENSE = "열린재정 공공데이터(출처: 기획예산처·한국재정정보원 열린재정). 공공누리 제3유형(출처표시+변경금지) — 원값을 고치지 않고 출처를 붙여 씀"


def http_get(u, timeout=90):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def rows_total(d, svc):
    """열린국회식 응답({svc: [{head: [...]}, {row: [...]}]}) 과 그 밖의 모양을 함께 읽는다."""
    blk = d.get(svc) if isinstance(d, dict) else None
    if isinstance(blk, list):
        total, rows, msg = None, [], ""
        for b in blk:
            for h in b.get("head", []) if isinstance(b, dict) else []:
                if "list_total_count" in h:
                    total = int(h["list_total_count"])
                if "RESULT" in h:
                    msg = str(h["RESULT"].get("MESSAGE", ""))
            if isinstance(b, dict) and isinstance(b.get("row"), list):
                rows = b["row"]
        return rows, total, msg
    res = d.get("RESULT") if isinstance(d, dict) else None
    if isinstance(res, dict) and res.get("MESSAGE"):
        return [], 0, f"{res.get('CODE', '')} {res.get('MESSAGE')}"
    return [], 0, "응답 모양 모름: " + json.dumps(d, ensure_ascii=False)[:200]


def call(get, key, svc, **q):
    u = BASE + svc + "?" + urllib.parse.urlencode({"KEY": key, "Type": "json", **q})   # 2026-12-01: 열린국회와 같은 KEY
    last = ""
    for i in range(3):
        try:
            d = json.loads(get(u))
            if isinstance(d, str):   # 2026-12-01 실제 응답: JSON 이 문자열로 한 번 더 싸여 옴
                d = json.loads(d)
            return d
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(2 * (i + 1))
    raise RuntimeError(last or "응답 없음")


def fetch(get, key, svc, year, office, size=1000, max_pages=50):
    """추경(ExpenditureBudgetAdd7)은 추경차수 SBUDG_DGR 가 필수(2026-12-02 명세 확인) → 1차부터 빈 차수가 나올 때까지."""
    if svc != "ExpenditureBudgetAdd7":
        return fetch_one(get, key, svc, {"FSCL_YY": year, **({"OFFC_NM": office} if office else {})}, size, max_pages)
    out, note = [], ""
    for dgr in range(1, 6):
        rows, note = fetch_one(get, key, svc, {"FSCL_YY": year, "SBUDG_DGR": dgr, **({"OFFC_NM": office} if office else {})}, size, max_pages)
        if not rows:
            break
        out += rows
    return out, ("" if out else note)


def fetch_one(get, key, svc, q, size, max_pages):
    out, page = [], 1
    while page <= max_pages:
        rows, total, msg = rows_total(call(get, key, svc, pIndex=page, pSize=size, **q), svc)
        if not rows:
            return out, (msg if not out else "")
        out += rows
        if total is not None and page * size >= total:
            break
        page += 1
        time.sleep(0.3)
    return out, ""


def write(p, rows):
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def run(out=OUT, key=None, get=http_get, years=None, offices=OFFICES, log=print, today=None):
    key = key or os.environ.get("OPENFISCAL_KEY", "")
    today = today or dt.date.today()
    years = years or list(range(2020, today.year + 2))
    os.makedirs(out, exist_ok=True)
    if not key:
        log("OPENFISCAL_KEY 없음")
        return {"상태": "키 없음"}
    focus, done, skipped = [], [], []
    for svc in SERVICES:
        for y in years:
            for off in offices:
                try:
                    rows, note = fetch(get, key, svc, y, off)
                except Exception as e:  # noqa: BLE001
                    skipped.append(f"{svc} {y} {off}: {str(e)[:100]}")
                    continue
                if not rows:
                    if note and "없" not in note:
                        skipped.append(f"{svc} {y} {off}: {note.replace(key, '***')[:220]}")
                    continue
                write(os.path.join(out, svc, f"{y}_{off}.csv"), rows)
                done.append(f"{svc} {y} {off} {len(rows)}")
                for r in rows:
                    text = " ".join(str(v) for v in r.values())
                    if FOCUS.search(text):
                        focus.append({"서비스": SERVICES[svc], "연도": y, "소관": off, **r})
    if focus:
        write(os.path.join(out, "focus.csv"), focus)
    meta = {"원천": "열린재정 OPEN API", "원천주소": "https://www.openfiscaldata.go.kr/op/ko/ds/UOPKODSA06", "호출": [BASE + s for s in SERVICES],
            "수집일": today.isoformat(), "이용조건": LICENSE, "연도": f"{min(years)}~{max(years)}", "소관": offices,
            "받음": len(done), "관심 사업 줄": len(focus), "관심 낱말": FOCUS.pattern, "건너뜀": skipped[:40],
            "상태": "일부" if skipped else ("완료" if done else "자료 없음")}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"열린재정: {len(done)}묶음, 관심 사업 {len(focus)}줄, 건너뜀 {len(skipped)}")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--years", default="")
    a = ap.parse_args()
    ys = None
    if a.years:
        lo, _, hi = a.years.partition("-")
        ys = list(range(int(lo), int(hi or lo) + 1))
    run(years=ys)


if __name__ == "__main__":
    main()
