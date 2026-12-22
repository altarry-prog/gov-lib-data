"""지방재정365 OPEN API — 지자체 도서관·독서 세부사업 예산·지출, 시도별 분야 세출예산 (2026-12-02).

원천: https://www.lofin365.go.kr/portal/LF5100000.do  키 LOFIN_KEY(Secrets, 기록에서 가림)
- 세부사업별 세출현황 QWGJK (fyr, exe_ymd 필수, dbiz_nm 으로 거름): 사업명에 '도서관'·'독서' 가 든 세부사업
  해마다 12월 31일 기준(올해는 어제 기준). 예산현액·국비·시도비·시군구비·지출액·편성액, 분야·부문.
  → data/lofin/library_projects/<연도>.csv  (2016~올해, 한 해 3,500줄 남짓)
- 공공시설운영현황 HHRNV(2024~)·RHDTJF(2021~2023): 건립비 일정 이상 공공시설(공립도서관·문화예술회관·박물관 등)의
  시설마다 연간 이용인원·관리인력·비용(인건비·유지관리비)·수익(입장료·대관료) → data/lofin/public_facilities.csv (2026-12-02 추가)
- 기능별 단체별 세출예산 BEDDH (fyr) : 시도 × 분야(문화및관광 등) 세출예산 총계·순계 → data/lofin/function_by_sido.csv (2008~올해)
담당자·전화 칸은 원천에 없음. 부서코드는 남긴다(공개 행정코드).
지난해까지는 한 번 받으면 다시 안 받는다(올해만 매번). 망 오류는 3번 다시 시도, 안 되면 그 해만 건너뛰고 기록.
2026-11-30 무렵 "막힘" 기록이 있어 첫 실행은 응답 앞부분(키 가림)을 meta 에 남긴다.
사용: python3 collectors/lofin.py run
"""
import csv
import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request

BASE = "https://www.lofin365.go.kr/lf/hub/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "lofin")
WORDS = ["도서관", "독서"]
LICENSE = "지방재정365 공공데이터(출처: 행정안전부 지방재정365). 출처표시 후 이용"


def http_get(u, timeout=90):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data lofin"}), timeout=timeout) as r:
        return r.read()


def call(get, key, svc, tries=3, wait=3, **q):
    u = BASE + svc + "?" + urllib.parse.urlencode({"Key": key, "Type": "json", **q})
    last = ""
    for i in range(tries):
        try:
            d = json.loads(get(u))
            if isinstance(d, str):
                d = json.loads(d)
            return d
        except Exception as e:  # noqa: BLE001
            last = (str(e).replace(key, "***") if key else str(e))
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def rows_total(d, svc):
    blk = d.get(svc) if isinstance(d, dict) else None
    if isinstance(blk, list):
        total, rows = 0, []
        for b in blk:
            for h in b.get("head", []) if isinstance(b, dict) else []:
                if "list_total_count" in h:
                    total = int(h["list_total_count"])
            if isinstance(b, dict) and isinstance(b.get("row"), list):
                rows = b["row"]
        return rows, total, ""
    res = d.get("RESULT") if isinstance(d, dict) else None
    if isinstance(res, list) and res:
        res = res[0]
    if isinstance(res, dict):
        return [], 0, f"{res.get('CODE', '')} {res.get('MESSAGE', '')}"
    return [], 0, "응답 모양 모름: " + json.dumps(d, ensure_ascii=False)[:200]


def fetch_all(get, key, svc, size=1000, max_pages=60, wait=3, **q):
    out, page, note = [], 1, ""
    while page <= max_pages:
        rows, total, note = rows_total(call(get, key, svc, wait=wait, pIndex=page, pSize=size, **q), svc)
        if not rows:
            break
        out += rows
        if page * size >= total:
            break
        page += 1
        time.sleep(0.3)
    return out, ("" if out else note)


def write(p, rows):
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def keep_or_write(out, meta):
    """한 줄도 못 받은 실행(접속 안 됨·키 없음)의 meta 쓰기.

    2026-12-22: 12-20 예약이 해외 서버에서 접속이 안 되자, PC 로 받아 둔 좋은 meta(건수·연도별·이용조건)를 '접속 안 됨'으로 덮어
    색인·현황판이 0% 가 됐다(자료 파일은 비공개 Release 에 그대로). → 앞서 받은 것이 있으면 그 meta 를 두고 '마지막 실패'만 더한다."""
    p = os.path.join(out, "meta.json")
    try:
        old = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if isinstance(old, dict) and str(old.get("상태", "")).startswith(("성공", "완료", "일부")):
        meta = dict(old, **{"마지막 실패": {"날짜": meta["수집일"], "상태": meta["상태"], "비고": meta.get("비고", "")}})
    with open(p, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta


def run(out=OUT, key=None, get=http_get, today=None, log=print, first_year=2016, wait=3):
    key = key or os.environ.get("LOFIN_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    if not key:
        log("LOFIN_KEY 없음")
        keep_or_write(out, {"상태": "키 없음", "수집일": today.isoformat()})
        return {"상태": "키 없음"}
    # 2026-12-02 첫 실행: GitHub(해외) 서버에서는 응답 없이 45분을 기다리다 끝남 → 먼저 한 번 짧게 찔러 보고 막혔으면 바로 끝낸다
    try:
        call(lambda u: get(u) if get is not http_get else http_get(u, timeout=25), key, "BEDDH", tries=1, wait=0, pIndex=1, pSize=1, fyr=today.year - 1)
    except Exception as e:  # noqa: BLE001
        meta = {"원천": "지방재정365 OPEN API", "수집일": today.isoformat(), "상태": "접속 안 됨",
                "비고": "지방재정365 가 이 서버(GitHub, 해외)의 접속에 답하지 않음 — 국내 PC 에서 돌려야 함. " + str(e)[:120].replace(key, "***")}
        keep_or_write(out, meta)
        log(meta["비고"])
        return meta
    done, skipped, counts = [], [], {}
    lp = os.path.join(out, "library_projects")
    for y in range(first_year, today.year + 1):
        p = os.path.join(lp, f"{y}.csv")
        if y < today.year and os.path.exists(p):
            continue
        ymd = f"{y}1231" if y < today.year else (today - dt.timedelta(days=1)).strftime("%Y%m%d")
        seen, rows = set(), []
        try:
            for w in WORDS:
                got, note = fetch_all(get, key, "QWGJK", wait=wait, fyr=y, exe_ymd=ymd, dbiz_nm=w)
                if note and "없" not in note:
                    skipped.append(f"세부사업 {y} {w}: {note.replace(key, '***')[:200]}")
                for r in got:
                    k = (r.get("laf_cd"), r.get("acnt_dv_cd"), r.get("dbiz_cd"))
                    if k not in seen:
                        seen.add(k)
                        rows.append(r)
        except Exception as e:  # noqa: BLE001
            skipped.append(f"세부사업 {y}: {str(e)[:120]}")
            continue
        if rows:
            write(p, rows)
            counts[str(y)] = len(rows)
            done.append(f"세부사업 {y} {len(rows)}")
    fn = []
    for y in range(2008, today.year + 1):
        try:
            got, note = fetch_all(get, key, "BEDDH", wait=wait, fyr=y)
        except Exception as e:  # noqa: BLE001
            skipped.append(f"분야 {y}: {str(e)[:120]}")
            continue
        if note and "없" not in note:
            skipped.append(f"분야 {y}: {note.replace(key, '***')[:200]}")
        fn += got
    if fn:
        write(os.path.join(out, "function_by_sido.csv"), fn)
        done.append(f"분야 {len(fn)}")
    fac = []
    for y in range(2021, today.year + 1):
        svc = "HHRNV" if y >= 2024 else "RHDTJF"
        try:
            got, note = fetch_all(get, key, svc, wait=wait, fyr=y)
        except Exception as e:  # noqa: BLE001
            skipped.append(f"공공시설 {y}: {str(e)[:120]}")
            continue
        if note and "없" not in note:
            skipped.append(f"공공시설 {y}: {note.replace(key, '***')[:200]}")
        fac += [dict(r, 원천=svc) for r in got]
    if fac:
        write(os.path.join(out, "public_facilities.csv"), fac)
        done.append(f"공공시설 {len(fac)}")
    old = {}
    try:
        old = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    meta = {"원천": "지방재정365 OPEN API", "원천주소": "https://www.lofin365.go.kr/portal/LF5100000.do",
            "호출": [BASE + "QWGJK", BASE + "BEDDH", BASE + "HHRNV", BASE + "RHDTJF"], "수집일": today.isoformat(), "이용조건": LICENSE,
            "세부사업 낱말": WORDS, "세부사업 기준일": "해마다 12월 31일(올해는 어제)",
            "세부사업 연도별 줄": {**old.get("세부사업 연도별 줄", {}), **counts},
            "분야별(시도) 줄": len(fn), "공공시설 줄": len(fac), "받음": done, "건너뜀": skipped[:40],
            "주의": "세부사업은 사업명 낱말로 고른 것이라 '도서관'이 이름에 없는 도서관 사업(예: 청사관리 이름이 다른 것)은 빠질 수 있음",
            "상태": "일부" if skipped else ("완료" if done else "자료 없음")}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"지방재정365: {done}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
