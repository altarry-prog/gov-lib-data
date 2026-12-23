"""SGIS 통계지리정보 OPEN API — 읍면동별 인구·가구(인구주택총조사 등록센서스) (2026-12-02).

원천: https://sgis.mods.go.kr/developer/html/newOpenApi/api/dataApi/census.html
- 인증  https://sgisapi.mods.go.kr/OpenAPI3/auth/authentication.json?consumer_key=&consumer_secret=  → result.accessToken
- 인구  /OpenAPI3/stats/searchpopulation.json?accessToken=&year=&adm_cd=<시도 2자리>&low_search=2  (읍면동)
- 가구  /OpenAPI3/stats/household.json (같은 인자)
키: SGIS_KEY(서비스 ID) + SGIS_SECRET(보안 Key) — Secrets, 기록에 남기지 않음.
결과: data/sgis/emd_<연도>.csv (시도코드, 행정구역코드, 행정구역명, 인구, 가구, 평균가구원수), meta.json
도서관 서비스권역(도서관 없는 동, 1관당 인구) 분석용. 지난 연도는 한 번 받으면 다시 안 받는다.
행정구역코드는 SGIS 체계(시도 2자리: 서울 11, 경기 31 …)라 행안부 코드와 다르다 — 정리층에서 맞춤.
사용: python3 collectors/sgis_pop.py run
"""
import csv
import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request

API = "https://sgisapi.mods.go.kr/OpenAPI3/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "sgis")
LICENSE = "SGIS 통계지리정보서비스 OpenAPI(출처: 국가데이터처 SGIS). 출처표시 후 이용"


def http_get(u, timeout=90):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data sgis"}), timeout=timeout) as r:
        return r.read()


def call(get, path, tries=3, wait=3, hide=(), **q):
    u = API + path + "?" + urllib.parse.urlencode(q)
    last = ""
    for i in range(tries):
        try:
            d = json.loads(get(u))
            return d
        except Exception as e:  # noqa: BLE001
            last = str(e)
            for h in hide:
                if h:
                    last = last.replace(h, "***")
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def token(get, key, secret, wait=3):
    d = call(get, "auth/authentication.json", wait=wait, hide=(key, secret), consumer_key=key, consumer_secret=secret)
    tok = (d.get("result") or {}).get("accessToken")
    if not tok:
        raise RuntimeError(f"인증 실패: {d.get('errCd')} {d.get('errMsg')}")
    return tok


def year_rows(out):
    """폴더에 있는 연도별 표의 줄 수(앞선 meta 가 지워졌어도 파일에서 다시 센다)."""
    c = {}
    for f in sorted(os.listdir(out)):
        if f.startswith("emd_") and f.endswith(".csv"):
            with open(os.path.join(out, f), encoding="utf-8-sig") as h:
                c[f[4:-4]] = sum(1 for _ in csv.DictReader(h))
    return c


def fail_meta(out, state, today, note=""):
    """이번 실행이 인증도 못 하고 끝났을 때: 앞서 받은 표가 있으면 meta 를 지우지 않고 '마지막 실패'만 적는다
    (2026-12-23: 시간 초과 한 번에 6년치 meta 가 '인증 실패' 한 줄로 덮여 현황판이 0년치로 셈)."""
    p, old, have = os.path.join(out, "meta.json"), {}, year_rows(out)
    try:
        with open(p, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        pass
    fail = {"상태": state, "날짜": today.isoformat(), "비고": note[:200]}
    if have and old.get("원천"):
        meta = {**old, "연도별 줄": {**old.get("연도별 줄", {}), **have}, "마지막 실패": fail}
    else:
        meta = {"상태": state, "수집일": today.isoformat(), "비고": note[:200]}
    with open(p, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return {**meta, "이번 상태": state}


def run(out=OUT, key=None, secret=None, get=http_get, years=None, today=None, log=print, wait=3):
    key = key or os.environ.get("SGIS_KEY", "")
    secret = secret or os.environ.get("SGIS_SECRET", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    if not (key and secret):
        log("SGIS_KEY/SGIS_SECRET 없음")
        return fail_meta(out, "키 없음", today)
    years = years or list(range(2020, today.year))
    skipped, counts = [], {}
    try:
        tok = token(get, key, secret, wait=wait)
    except Exception as e:  # noqa: BLE001
        state = "인증 실패" if str(e).startswith("인증 실패") else "접속 실패(망 오류)"   # 시간 초과는 키 문제가 아니다
        log(f"{state}: {str(e)[:200]}")
        return fail_meta(out, state, today, str(e))
    for y in sorted(years, reverse=True):
        p = os.path.join(out, f"emd_{y}.csv")
        if os.path.exists(p) and y != max(years):   # 지난 연도는 한 번만, 가장 최근 연도는 매번
            continue
        sido = call(get, "stats/searchpopulation.json", wait=wait, hide=(tok,), accessToken=tok, year=y, low_search=1)
        if sido.get("errCd") not in (0, "0"):
            if str(sido.get("errCd")) in ("-401", "-100"):
                skipped.append(f"{y}: {sido.get('errCd')} {sido.get('errMsg')}")
            continue
        rows, sgg_names = [], {}
        for s in sido.get("result") or []:
            cd = s.get("adm_cd")
            try:
                pop = call(get, "stats/searchpopulation.json", wait=wait, hide=(tok,), accessToken=tok, year=y, adm_cd=cd, low_search=2)
                hh = call(get, "stats/household.json", wait=wait, hide=(tok,), accessToken=tok, year=y, adm_cd=cd, low_search=2)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{y} {cd}: {str(e)[:100]}")
                continue
            try:   # 2026-12-07: 시군구 이름(SGIS 코드는 행안부와 달라 이름 없이는 시군구로 묶을 수 없음) — 실패해도 계속
                sg = call(get, "stats/searchpopulation.json", wait=wait, hide=(tok,), accessToken=tok, year=y, adm_cd=cd, low_search=1)
                sgg_names.update({str(r.get("adm_cd")): r.get("adm_nm", "") for r in sg.get("result") or [] if len(str(r.get("adm_cd", ""))) == 5})
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{y} {cd} 시군구 이름: {str(e)[:80]}")
            hmap = {r.get("adm_cd"): r for r in hh.get("result") or []}
            for r in pop.get("result") or []:
                h = hmap.get(r.get("adm_cd"), {})
                rows.append({"연도": y, "시도코드": cd, "시도": s.get("adm_nm", ""), "시군구코드": str(r.get("adm_cd", ""))[:5],
                             "시군구": sgg_names.get(str(r.get("adm_cd", ""))[:5], ""), "행정구역코드": r.get("adm_cd", ""), "행정구역명": r.get("adm_nm", ""),
                             "인구": r.get("population", ""), "가구": h.get("household_cnt", ""), "평균가구원수": h.get("avg_family_member_cnt", "")})
            time.sleep(0.3)
        if rows:
            with open(p, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
            counts[str(y)] = len(rows)
    names = {}
    have = sorted(y for y in years if os.path.exists(os.path.join(out, f"emd_{y}.csv")))
    if have:   # 2026-12-07: 최근 연도가 원천에 아직 없으면(예 2025) 새 파일이 안 생겨 이름을 못 얻음 → 있는 가장 최근 연도로 시군구 이름만 따로 받는다
        top = list(csv.DictReader(open(os.path.join(out, f"emd_{have[-1]}.csv"), encoding="utf-8-sig")))
        if top and not (top[0].get("시군구") or ""):
            try:
                sd = call(get, "stats/searchpopulation.json", wait=wait, hide=(tok,), accessToken=tok, year=have[-1], low_search=1)
                for s_ in sd.get("result") or []:
                    sg = call(get, "stats/searchpopulation.json", wait=wait, hide=(tok,), accessToken=tok, year=have[-1], adm_cd=s_.get("adm_cd"), low_search=1)
                    names.update({str(r.get("adm_cd")): r.get("adm_nm", "") for r in sg.get("result") or [] if len(str(r.get("adm_cd", ""))) == 5})
                    time.sleep(0.2 if wait else 0)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"시군구 이름: {str(e)[:80]}")
    for y in sorted(years, reverse=True):   # 가장 최근 연도 파일의 시군구 이름으로, 이름 칸이 없는 지난 연도 파일을 채운다(코드가 같은 곳만)
        p = os.path.join(out, f"emd_{y}.csv")
        if not os.path.exists(p):
            continue
        rs = list(csv.DictReader(open(p, encoding="utf-8-sig")))
        if rs and rs[0].get("시군구"):
            names = names or {r["시군구코드"]: r["시군구"] for r in rs if r.get("시군구")}
        elif rs and names:
            for r in rs:
                r["시군구코드"] = str(r.get("행정구역코드", ""))[:5]
                r["시군구"] = names.get(r["시군구코드"], "")
            cols = ["연도", "시도코드", "시도", "시군구코드", "시군구", "행정구역코드", "행정구역명", "인구", "가구", "평균가구원수"]
            with open(p, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(rs)
    old = {}
    try:
        old = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    meta = {"원천": "SGIS 통계지리정보서비스 OpenAPI(인구주택총조사)", "원천주소": "https://sgis.mods.go.kr/developer/html/newOpenApi/api/dataApi/census.html",
            "호출": [API + "stats/searchpopulation.json", API + "stats/household.json"], "수집일": today.isoformat(), "이용조건": LICENSE,
            "단위": "읍면동", "연도별 줄": {**old.get("연도별 줄", {}), **year_rows(out)}, "건너뜀": skipped[:40],
            "주의": "행정구역코드는 SGIS 체계(행안부 코드와 다름). 시군구 이름은 SGIS 시군구 목록(가장 최근 연도)으로 붙임", "상태": "일부" if skipped else ("완료" if year_rows(out) else "자료 없음")}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"SGIS 읍면동 인구: {counts}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
