"""KOBIS(영화관입장권통합전산망) 지역별 주간 박스오피스(상위 10편)를 2020년부터 쌓는다.

원천: KOBIS 오픈API searchWeeklyBoxOfficeList(wideAreaCd 지역별, 지역 없으면 전국). 키 KOBIS_KEY(환경변수, 기록에서 가림).
결과: data/kobis/area_weekly.csv(주, 지역, 순위, 영화, 관객수, 매출액 …), meta.json.
키 하나의 하루 호출 한도(3,000회)를 넘지 않게 날마다 최대 2,400회만 부르고(data/kobis/_calls.json), 남으면 다음 날 이어 받는다.
이미 받은 (주, 지역)은 다시 받지 않는다(최근 2주는 늦게 고쳐질 수 있어 다시 받음).
"""
import argparse, csv, datetime as dt, json, os, time, urllib.parse, urllib.request

BASE = "https://www.kobis.or.kr/kobisopenapi/webservice/rest/"
SRC = "https://www.kobis.or.kr/kobisopenapi/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "kobis")
DAY_LIMIT = 2400
COLS = ["주", "기간", "지역코드", "지역", "순위", "영화코드", "영화", "개봉일", "관객수", "매출액", "누적관객수", "누적매출액", "스크린수", "상영횟수"]
MAP = {"rank": "순위", "movieCd": "영화코드", "movieNm": "영화", "openDt": "개봉일", "audiCnt": "관객수", "salesAmt": "매출액",
       "audiAcc": "누적관객수", "salesAcc": "누적매출액", "scrnCnt": "스크린수", "showCnt": "상영횟수"}


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read()


def call(get, key, path, **q):
    u = BASE + path + "?" + urllib.parse.urlencode({"key": key, **q})
    last = ""
    for i in range(3):
        try:
            d = json.loads(get(u))
            if "faultInfo" in d:
                raise RuntimeError(d["faultInfo"].get("message", "fault"))
            return d
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(2 * (i + 1))
    raise RuntimeError(last)


def areas(get, key):
    d = call(get, key, "code/searchCodeList.json", comCode="0105000000")
    return [("", "전국")] + [(c["fullCd"], c["korNm"]) for c in d["codes"]]


def weeks(start, today):
    d = start - dt.timedelta(days=start.weekday()) + dt.timedelta(days=6)   # 그 주 일요일
    while d < today - dt.timedelta(days=1):
        yield d
        d += dt.timedelta(days=7)


def load(p):
    return list(csv.DictReader(open(p, encoding="utf-8-sig"))) if os.path.exists(p) else []


def run(out=OUT, key=None, get=http_get, start=dt.date(2020, 1, 1), today=None, minutes=60, log=print, limit=DAY_LIMIT):
    key = key or os.environ.get("KOBIS_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    cp = os.path.join(out, "_calls.json")
    calls = json.load(open(cp)) if os.path.exists(cp) else {}
    used = calls.get(today.isoformat(), 0)
    p = os.path.join(out, "area_weekly.csv")
    rows = load(p)
    ws = list(weeks(start, today))
    recent = {w.strftime("%Y%m%d") for w in ws[-2:]}
    rows = [r for r in rows if r["주"] not in recent]
    have = {(r["주"], r["지역코드"]) for r in rows}
    ar = areas(get, key)
    used += 1
    t0, fails, stop = time.time(), [], ""
    for w in ws:
        ws_ = w.strftime("%Y%m%d")
        for cd, nm in ar:
            if (ws_, cd) in have:
                continue
            if used >= limit:
                stop = "하루 호출 한도"
                break
            if time.time() - t0 > minutes * 60:
                stop = "시간"
                break
            q = {"targetDt": ws_, "weekGb": "0"}
            if cd:
                q["wideAreaCd"] = cd
            try:
                d = call(get, key, "boxoffice/searchWeeklyBoxOfficeList.json", **q)
                used += 1
            except Exception as e:  # noqa: BLE001
                used += 1
                fails.append(f"{ws_} {nm}: {str(e)[:60]}")
                continue
            b = d.get("boxOfficeResult", {})
            lst = b.get("weeklyBoxOfficeList", [])
            if not lst:                                   # 그 주 자료 없음도 받은 것으로 남김
                rows.append({"주": ws_, "기간": b.get("showRange", ""), "지역코드": cd, "지역": nm, "순위": ""})
            for x in lst:
                rows.append({"주": ws_, "기간": b.get("showRange", ""), "지역코드": cd, "지역": nm, **{v: x.get(k, "") for k, v in MAP.items()}})
            time.sleep(0.15)
        if stop:
            break
    calls = {today.isoformat(): used}
    json.dump(calls, open(cp, "w"))
    rows.sort(key=lambda r: (r["주"], r["지역코드"], int(r["순위"] or 0)))
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(rows)
    done = {(r["주"], r["지역코드"]) for r in rows}
    left = len(ws) * len(ar) - len(done)
    meta = {"자료": "KOBIS 지역별 주간 박스오피스(상위 10편, 2020~)", "원천": SRC, "호출": BASE + "boxoffice/searchWeeklyBoxOfficeList.json",
            "수집일": today.isoformat(), "기준일": f"{ws[-1]:%Y-%m-%d} 끝나는 주까지(최근 2주는 다시 받음)",
            "이용조건": "KOBIS 오픈API 이용약관(출처: 영화진흥위원회 영화관입장권통합전산망 표시)", "상태": "일부" if left > 0 else "성공",
            "지역": [n for _, n in ar], "받은 (주,지역)": len(done), "남은 (주,지역)": max(left, 0), "멈춘 까닭": stop, "오늘 호출": used, "실패": fails[:20]}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"KOBIS 받음 {len(done)}, 남음 {max(left, 0)}, 오늘 호출 {used}, 멈춤 {stop or '-'}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--minutes", type=int, default=60); a = ap.parse_args()
    run(minutes=a.minutes)
