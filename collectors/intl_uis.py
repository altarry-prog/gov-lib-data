"""UNESCO 통계연구소(UIS) 문화 지표 — 나라별 비교 (세분화 해외 지도 ⑤ 국제기구, 2026-12-02).

원천 API(키 없음): https://api.uis.unesco.org/api/public
- 지표 목록  /definitions/indicators              (theme 이 CULTURE 인 것만: 문화 고용, 영화관 수, 문화·자연유산 지출 등 약 30개)
- 자료       /data/indicators?indicator=<코드>      (모든 나라·연도)
결과: data/intl/uis/culture.csv.gz(지표코드·지표명·나라·연도·값), indicators.csv(지표 목록·갱신일·건수), meta.json
지표 하나 실패해도 계속. 이용조건: UIS 자료는 CC BY-SA 3.0 IGO(출처 UNESCO Institute for Statistics).
사용: python3 collectors/intl_uis.py
"""
import csv
import datetime as dt
import gzip
import json
import os
import time
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
API = "https://api.uis.unesco.org/api/public"
LICENSE = "UNESCO Institute for Statistics(UIS) — CC BY-SA 3.0 IGO, 출처 표시"


def http(url, timeout=120, tries=3, wait=5):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gov-lib-data intl", "Accept": "application/json"}), timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(str(last)[:150])


def run(get=http, log=print, today=None, wait=5, root=ROOT):
    today = today or dt.date.today().isoformat()
    out = os.path.join(root, "data", "intl", "uis")
    os.makedirs(out, exist_ok=True)
    try:
        defs = [d for d in json.loads(get(f"{API}/definitions/indicators", wait=wait)) if d.get("theme") == "CULTURE"]
    except Exception as e:  # noqa: BLE001
        json.dump({"자료": "UNESCO UIS 문화 지표", "상태": "접속 안 됨", "비고": str(e)[:200], "수집일": today},
                  open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return {"상태": "접속 안 됨"}
    rows, skipped, ind = [], [], []
    for d in defs:
        code = d.get("indicatorCode", "")
        try:
            data = json.loads(get(f"{API}/data/indicators?indicator={urllib.parse.quote(code)}", wait=wait))
            recs = data.get("records") or []
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{code}: {str(e)[:80]}")
            recs = []
        for r in recs:
            rows.append([code, d.get("name", ""), r.get("geoUnit", ""), r.get("year", ""), r.get("value", "")])
        ind.append({"지표코드": code, "지표명": d.get("name", ""), "갱신": d.get("lastDataUpdate", ""), "건수": len(recs)})
        time.sleep(0.3)
    with gzip.open(os.path.join(out, "culture.csv.gz"), "wt", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["지표코드", "지표명", "나라(ISO3)", "연도", "값"])
        w.writerows(rows)
    with open(os.path.join(out, "indicators.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["지표코드", "지표명", "갱신", "건수"])
        w.writeheader()
        w.writerows(ind)
    kor = sum(1 for r in rows if r[2] == "KOR")
    meta = {"자료": "UNESCO UIS 문화 지표(문화 고용·영화관·문화유산 지출 등)", "원천주소": "https://api.uis.unesco.org", "수집일": today,
            "이용조건": LICENSE, "지표": len(defs), "줄": len(rows), "한국 줄": kor, "건너뜀": skipped[:20], "세분화": "해외 지도 INT",
            "상태": "일부" if skipped else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"uis: 지표 {len(defs)}, 줄 {len(rows)}, 한국 {kor}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    run()
