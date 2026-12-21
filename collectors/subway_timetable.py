"""부천을 지나는 지하철(1호선 경인선·7호선) 역별 열차 시간표를 받아 열차별 운행표로 묶는다.

원천: 서울 열린데이터광장 OpenAPI
  - SearchInfoBySubwayNameService (역 이름 → 역코드)
  - SearchSTNTimeTableByIDService  (역코드·요일·상하행 → 열차번호·도착·출발 시각)
  한국철도공사 구간(부천·송내 등)도 들어 있음(2026-12-21 시험 키로 확인). 서해선 역(원종·소사 등)은 시간표가 없음(INFO-200).
키: 환경변수 SEOUL_KEY(열린데이터광장 일반 인증키). 파일·로그에 쓰지 않는다.
결과: data/subway_timetable/bucheon.json, meta.json
  lines[ref] = {"name", "stations":[역 이름(노선 순서)], "days": {"1"평일|"2"토|"3"휴일: {"1"상행|"2"하행: [[열차번호, 급행표시, 종착역, [[역 번호, 도착초, 출발초], ...]], ...]}}}
  시각은 그날 0시부터 초. 새벽 3시 전 시각은 24시를 더함(자정 넘는 열차). 원천에서 00:00:00 은 '없음'(출발역 도착·종착역 출발).

사용: python3 collectors/subway_timetable.py [out_dir]
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

BASE = "http://openapi.seoul.go.kr:8088/{k}/json/{svc}/{a}/{b}/{rest}"
# 노선 순서(상행 방향: 1호선 인천→서울, 7호선 석남→장암). 앞뒤 한 역(부평·오류동, 굴포천·광명사거리)은 열차가 들어오고 나가는 데 씀
LINES = {
    "1": {"name": "1호선", "num": "01호선", "stations": ["부평", "부개", "송내", "중동", "부천", "소사", "역곡", "온수", "오류동"]},
    "7": {"name": "7호선", "num": "07호선", "stations": ["굴포천", "삼산체육관", "상동", "부천시청", "신중동", "춘의", "부천종합운동장", "까치울", "온수", "천왕", "광명사거리"]},
}
WEEK = ("1", "2", "3")
INOUT = ("1", "2")
SRC = "서울 열린데이터광장 SearchSTNTimeTableByIDService(서울시 역코드로 지하철역별 열차 시간표 정보), SearchInfoBySubwayNameService"
LICENSE = "서울 열린데이터광장 이용약관(공공누리 제1유형: 출처표시)"


def _get(url, key, tries=4):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gov-lib-data"}), timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***")
            time.sleep(min(20, 2 * (i + 1)))
    raise RuntimeError(last)


def call(key, svc, rest, a=1, b=1000, get=_get):
    url = BASE.format(k=urllib.parse.quote(key, safe=""), svc=svc, a=a, b=b, rest=rest)
    j = get(url, key)
    body = j.get(svc) or {}
    code = (body.get("RESULT") or j.get("RESULT") or {}).get("CODE", "")
    return body.get("row") or [], code


def secs(t):
    if not t or t == "00:00:00":
        return -1
    h, m, s = (int(x) for x in t.split(":"))
    if h < 3:
        h += 24
    return h * 3600 + m * 60 + s


def collect(key, get=_get, log=print):
    out = {"lines": {}}
    fails = []
    for ref, L in LINES.items():
        codes = {}
        for nm in L["stations"]:
            try:
                rows, _ = call(key, "SearchInfoBySubwayNameService", urllib.parse.quote(nm) + "/", 1, 20, get)
            except Exception as e:  # noqa: BLE001
                fails.append(f"{ref} {nm} 역코드: {e}")
                continue
            for r in rows:
                if r.get("LINE_NUM") == L["num"] and r.get("STATION_NM") == nm:
                    codes[nm] = r["STATION_CD"]
        trips = {}
        for si, nm in enumerate(L["stations"]):
            cd = codes.get(nm)
            if not cd:
                fails.append(f"{ref} {nm}: 역코드 없음")
                continue
            for w in WEEK:
                for io in INOUT:
                    try:
                        rows, code = call(key, "SearchSTNTimeTableByIDService", f"{cd}/{w}/{io}/", 1, 1000, get)
                    except Exception as e:  # noqa: BLE001
                        fails.append(f"{ref} {nm} {w}/{io}: {e}")
                        continue
                    if code not in ("INFO-000", "INFO-200", ""):
                        fails.append(f"{ref} {nm} {w}/{io}: {code}")
                    for r in rows:
                        a, d = secs(r.get("ARRIVETIME")), secs(r.get("LEFTTIME"))
                        if a < 0 and d < 0:
                            continue
                        k = (w, io, r.get("TRAIN_NO", ""))
                        t = trips.setdefault(k, {"x": r.get("EXPRESS_YN", ""), "e": r.get("SUBWAYENAME", ""), "s": {}})
                        t["s"][si] = [si, a, d]
            log(f"{L['name']} {nm} 끝")
        days = {}
        for (w, io, no), t in trips.items():
            stops = sorted(t["s"].values(), key=lambda q: q[2] if q[2] >= 0 else q[1])
            if len(stops) < 2:
                continue
            days.setdefault(w, {}).setdefault(io, []).append([no, t["x"], t["e"], stops])
        for w in days.values():
            for io in w:
                w[io].sort(key=lambda tr: tr[3][0][2] if tr[3][0][2] >= 0 else tr[3][0][1])
        out["lines"][ref] = {"name": L["name"], "stations": L["stations"], "days": days}
    return out, fails


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "data/subway_timetable"
    key = os.environ.get("SEOUL_KEY", "").strip()
    if not key:
        print("SEOUL_KEY 없음")
        return 1
    res, fails = collect(key)
    n = sum(len(v) for L in res["lines"].values() for d in L["days"].values() for v in d.values())
    os.makedirs(out_dir, exist_ok=True)
    if n == 0:
        print("받은 열차 없음 — 앞 결과를 그대로 둠", fails[:5])
        return 1
    with open(os.path.join(out_dir, "bucheon.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    meta = {"원천": SRC, "원천 주소": "https://data.seoul.go.kr/dataList/OA-101/A/1/datasetView.do",
            "수집일": dt.date.today().isoformat(), "기준일": dt.date.today().isoformat(), "이용조건": LICENSE,
            "상태": "일부" if fails else "전체", "열차 운행 수": n, "못 받은 것": fails[:50],
            "범위": "부천을 지나는 1호선(부평~오류동)·7호선(굴포천~광명사거리). 서해선은 원천에 시간표 없음",
            "지문": __import__("hashlib").sha256(json.dumps(res, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print("열차 운행", n, "못 받은 것", len(fails))
    return 0


if __name__ == "__main__":
    sys.exit(main())
