"""전국 시군구 × 연령대 인기대출과 지역 독서량 (H31, 독서 수요 진단·장서진단 보강, 2026-12-08).

원천: 정보나루 Open API(키 DATA4LIB_KEY)
- loanItemSrch : 시군구(dtl_region) × 연령대 × 기간(지난달) 인기대출 상위 100권
- readQt       : 시군구 독서량·독서율(가능한 칸만)
- 시군구 코드는 정보나루 /dtlAreaJson(누리집, 키 없음)에서 지역마다 받는다.
결과: data/d4l_region/ (비공개 culture-research 로 옮김 — 정보나루 집계)
- loan_top.csv : 기준월·시도·시군구·연령대·순위·ISBN·서명·출판사·발행년·KDC·대출건수(저자는 남기지 않음)
- read_qt.csv  : 기준월·시도·시군구·칸·값
- loan_top-<연월>.csv, read_qt-<연월>.csv : 지난달들. 달이 바뀌면 앞 달 표를 이 이름으로 남긴다(2027-01-02: 12월을 받기 시작하며 11월 표를 지웠다)
- meta.json, _state.json(이어받기: 받은 조합)
하루 호출 예산(--calls, 기본 400 — 정보나루는 키당 하루 500건을 넘으면 IP 등록이 필요하고, 같은 키를 다른 수집도 씀)을 넘지 않는다. 한 조합 실패는 건너뛰고 기록, 남은 조합은 다음 실행에.
"""
import argparse
import csv
import datetime as dt
import http.cookiejar
import json
import os
import re
import time
import urllib.parse
import urllib.request

API = "http://data4library.kr/api/"
SITE = "https://www.data4library.kr"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "d4l_region")
CUT_STOP = 15   # 잇달아 이만큼 끊기면 그날은 그만둔다
READ_STOP = 10  # 독서량이 잇달아 이만큼 빈 답이면 그날은 인기대출만 묻는다(2027-01-02: 40번 물어 모두 빈 답, 하루 한도만 씀)
REFILL = ("2026-11",)   # 잃어서 다시 받을 지난달. 그달 것을 한 바퀴 다 물은 날 남은 호출로 인기대출만 받는다(독서량은 기간을 고를 수 없어 지난달을 다시 못 받음)
REFILL_TRIES = 3
AGES = {"0": "영유아(0~5)", "6": "유아(6~7)", "8": "초등(8~13)", "14": "청소년(14~19)", "20": "20대", "30": "30대", "40": "40대", "50": "50대", "60": "60대 이상"}
READ_F = ["기준월", "시도", "시군구", "칸", "값"]
TOP_F = ["기준월", "시도", "시군구", "연령대", "순위", "ISBN", "서명", "출판사", "발행년", "KDC", "대출건수"]


def http_get(u, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def hide(s, key):
    for v in {key, urllib.parse.quote(key, safe="")} - {""}:
        s = s.replace(v, "***")
    return s


def areas(get_site=None, tries=3, pause=20):
    """{(시도코드, 시도명): [(시군구코드, 시군구명), ...]} — 정보나루 누리집 지역 목록. 끊기면 세 번까지 다시"""
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", "gov-lib-data")]

    def once(path, data=None):
        if get_site:
            return get_site(path, data)
        body = urllib.parse.urlencode(data).encode() if data else None
        with op.open(SITE + path, body, timeout=60) as r:
            return r.read().decode("utf-8", "replace")

    def g(path, data=None):
        for i in range(tries):
            try:
                return once(path, data)
            except OSError:   # URLError·시간 초과도 여기에 든다
                if i == tries - 1:
                    raise
                time.sleep(pause * (i + 1))
    page = g("/openDataL")
    csrf = (re.search(r'name="_csrf" value="([^"]+)', page) or [None, ""])[1]
    out = {}
    for c, n in re.findall(r'<option value="(\d{2})"[^>]*>([^<]+)', page):
        try:
            js = json.loads(g("/dtlAreaJson", {"_csrf": csrf, "region": c}))
            out[(c, n.strip())] = [(str(x["code"]), x["areaName"].strip()) for x in js]
        except Exception as e:  # noqa: BLE001
            out[(c, n.strip())] = []
            if isinstance(e, OSError):
                tries = 1   # 세 번 다 끊겼으면 남은 시도는 한 번씩만(시도 17곳에서 한 시간을 쓰지 않게)
    return out


def area_list(st, get_areas, log=print):
    """이번에 받은 지역 목록. 통째로 또는 한 시도만 못 받았으면 _state.json 에 적어 둔 앞 목록으로 채운다.
    2026-12-30: 누리집 첫 화면이 한 번 시간 초과되어 실행이 통째로 실패. 한 시도만 비면 그 시도가 조합에서 빠진 채 '성공'이 될 수 있었다."""
    saved = {(rc, rn): [tuple(s) for s in subs] for rc, rn, subs in st.get("지역목록") or []}
    try:
        got, why = get_areas(), ""
    except OSError as e:
        got, why = {}, str(e)[:80]
        if not saved:
            raise
    if not got and not saved:
        raise RuntimeError("지역 목록이 비었음(누리집 화면이 바뀌었는지 볼 것)")
    blank = {rc for (rc, _), subs in got.items() if not subs}   # 이번 목록에서 아예 사라진 시도(통합)는 되살리지 않는다
    filled = {k: v for k, v in saved.items() if not got or k[0] in blank}
    known = {rc for rc, _ in filled}
    out = {k: v for k, v in got.items() if k[0] not in known}
    out.update(filled)
    empty = [rn for (_, rn), subs in out.items() if not subs]
    if filled:
        log(f"  지역 목록: 시도 {len(filled)}곳은 앞서 적어 둔 목록을 씀 {why}")
    st["지역목록"] = [[rc, rn, [list(s) for s in subs]] for (rc, rn), subs in sorted(out.items()) if subs]
    return out, empty


def docs(text):
    d = json.loads(text)
    r = d.get("response") or {}
    if r.get("error"):
        raise RuntimeError(str(r["error"])[:120])
    return [x.get("doc", x) for x in (r.get("docs") or [])]


def read_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_rows(path, cols, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def keep_months(path, cols, rows, month):
    """이번 달이 아닌 줄을 달마다 <이름>-<연월>.csv 로 옮겨 적고 이번 달 줄만 준다. 이미 있는 지난달 표가 더 길면 그대로 둔다."""
    old = {}
    for r in rows:
        if r["기준월"] != month:
            old.setdefault(r["기준월"], []).append(r)
    for m, rs in old.items():
        p = f"{path[:-4]}-{m}.csv"
        if len(rs) > len(read_rows(p)):
            write_rows(p, cols, rs)
    return [r for r in rows if r["기준월"] == month]


def month_range(month):
    a = dt.date.fromisoformat(month + "-01")
    b = (a + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    return a.isoformat(), b.isoformat()


def loan_rows(get, key, month, rc, rn, sc, sn, age):
    start, end = month_range(month)
    q = {"authKey": key, "startDt": start, "endDt": end, "region": rc, "dtl_region": sc, "age": age, "pageNo": 1, "pageSize": 100, "format": "json"}
    return [{"기준월": month, "시도": rn, "시군구": sn, "연령대": AGES[age], "순위": d.get("ranking", ""), "ISBN": d.get("isbn13", ""),
             "서명": d.get("bookname", ""), "출판사": d.get("publisher", ""), "발행년": d.get("publication_year", ""),
             "KDC": d.get("class_no", ""), "대출건수": d.get("loan_count", "")} for d in docs(get(API + "loanItemSrch?" + urllib.parse.urlencode(q)))]


def refill(out, st, key, months, jobs, used, calls, get, time_up, log, wait):
    """잃은 지난달 인기대출을 남은 호출로 이어 받는다. 부른 수를 더한 값을 준다."""
    for month in months:
        rec = st.setdefault("지난달", {}).setdefault(month, {"받음": [], "실패": {}})
        path = os.path.join(out, f"loan_top-{month}.csv")
        rows, done, cut, stop = read_rows(path), set(rec["받음"]), 0, False
        if done and not rows:   # 표를 잃었으면 상태도 처음부터
            done, rec["실패"] = set(), {}
        todo = [j for j in jobs if f"{j[3]}|{j[5]}" not in done and rec["실패"].get(f"{j[3]}|{j[5]}", 0) < REFILL_TRIES]
        for _, rc, rn, sc, sn, age in sorted(todo, key=lambda j: f"{j[3]}|{j[5]}" in rec["실패"]):
            if used >= calls or time_up():
                stop = True
                break
            jid = f"{sc}|{age}"
            used += 1
            try:
                rows += loan_rows(get, key, month, rc, rn, sc, sn, age)
                done.add(jid)
                rec["실패"].pop(jid, None)
                cut = 0
            except Exception as e:  # noqa: BLE001  한 조합 실패는 건너뛴다
                if "IP 등록" in str(e):
                    stop = True
                    break
                cut = cut + 1 if isinstance(e, OSError) else 0
                if cut >= CUT_STOP:
                    stop = True
                    break
                rec["실패"][jid] = rec["실패"].get(jid, 0) + 1
            time.sleep(wait)
        rec["받음"] = sorted(done)
        if rows:
            write_rows(path, TOP_F, rows)
        log(f"  지난달 {month} 다시 받기: 조합 {len(done)}/{len(jobs)}, 실패 {len(rec['실패'])}")
        if stop:
            break
    return used


def run(out=OUT, key=None, calls=400, get=http_get, area_map=None, today=None, log=print, wait=0.15, minutes=55, months=REFILL):
    key = key or os.environ.get("DATA4LIB_KEY", "")
    today = today or dt.date.today()
    first = today.replace(day=1)
    last = first - dt.timedelta(days=1)
    month = last.strftime("%Y-%m")
    os.makedirs(out, exist_ok=True)
    meta = {"자료": "전국 시군구 × 연령대 인기대출 상위 100권, 시군구 독서량", "원천": "정보나루 Open API loanItemSrch·readQt(https://www.data4library.kr)",
            "수집일": today.isoformat(), "기준월": month, "이용조건": "정보나루 이용약관. 저장소 규칙상 비공개로 둠", "뺀 칸": "저자"}
    if not key:
        meta["상태"] = "키 없음"
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    sp = os.path.join(out, "_state.json")
    tp, rp = os.path.join(out, "loan_top.csv"), os.path.join(out, "read_qt.csv")
    st = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    if st.get("받음") and not os.path.exists(tp):
        # 비공개 묶음을 못 되돌린 날 그대로 받으면, 오늘 받은 몇 줄이 앞서 받은 표를 덮는다
        raise SystemExit("앞서 받은 표(loan_top.csv)가 없음 — 비공개 묶음을 되돌리지 못한 것으로 보고 받지 않음(다음 실행에 다시)")
    if st.get("기준월") != month:
        st = {"기준월": month, "받음": [], "실패": {}, "지역목록": st.get("지역목록") or [], "지난달": st.get("지난달") or {}}
    st["실패"] = {k: v for k, v in st["실패"].items() if "IP 등록" not in v}   # 한도 탓 실패는 실패로 치지 않는다
    top = keep_months(tp, TOP_F, read_rows(tp), month)
    rq = keep_months(rp, READ_F, read_rows(rp), month)
    amap, no_area = (area_map, []) if area_map is not None else area_list(st, areas, log)
    jobs = []
    for (rc, rn), subs in sorted(amap.items()):
        for sc, sn in subs:
            jobs.append(("read", rc, rn, sc, sn, ""))
            jobs += [("loan", rc, rn, sc, sn, a) for a in AGES]
    done, used, cut, blank = set(st["받음"]), 0, 0, 0
    t0, stopped = time.time(), False

    def save():
        st["받음"] = sorted(done)
        write_rows(tp, TOP_F, top)
        write_rows(rp, READ_F, rq)
        json.dump(st, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    for kind, rc, rn, sc, sn, age in sorted(jobs, key=lambda j: f"{j[0]}|{j[3]}|{j[5]}" in st["실패"]):   # 2027-01-02: 이름표 꼴이 달라 실패가 뒤로 안 갔다
        jid = f"{kind}|{sc}|{age}"
        if jid in done or (kind == "read" and blank >= READ_STOP):
            continue
        if used >= calls or time.time() - t0 > minutes * 60:   # 12-09: 70분 단계 한도에 걸려 받은 것을 다 잃음 → 시간 예산
            stopped = True
            break
        if used and used % 200 == 0:
            save()
        try:
            if kind == "loan":
                used += 1
                top += loan_rows(get, key, month, rc, rn, sc, sn, age)
            else:
                q = {"authKey": key, "region": rc, "dtl_region": sc, "format": "json"}
                used += 1
                r = json.loads(get(API + "readQt?" + urllib.parse.urlencode(q))).get("response") or {}
                if r.get("error"):
                    raise RuntimeError(str(r["error"])[:120])
                for k, v in r.items():
                    if isinstance(v, (int, float, str)) and k not in ("request",) and re.search(r"(?i)rate|quantity|qt|read", k):
                        rq.append({"기준월": month, "시도": rn, "시군구": sn, "칸": k, "값": v})
                for item in (r.get("results") or []):
                    res = item.get("result", item)
                    for k, v in res.items():
                        if isinstance(v, (int, float, str)):
                            rq.append({"기준월": month, "시도": rn, "시군구": sn, "칸": k, "값": v})
                blank = 0
            done.add(jid)
            cut = 0
            st["실패"].pop(jid, None)
        except Exception as e:  # noqa: BLE001  한 조합 실패는 건너뛴다
            if "IP 등록" in str(e):   # 12-09: 키 하루 500건 넘으면 IP 등록 필요(Actions 는 IP가 바뀜) → 그날은 멈추고 다음 날 이어서
                log("  하루 500건 한도(IP 등록 필요)에 걸림 — 오늘은 여기까지")
                stopped = True
                break
            st["실패"][jid] = hide(str(e), key)[:120]
            if kind == "read" and not isinstance(e, OSError):
                blank += 1
                if blank == READ_STOP:
                    log(f"::warning::독서량(readQt)이 잇달아 {blank}번 빈 답 — 오늘은 인기대출만 받음")
            cut = cut + 1 if isinstance(e, OSError) else 0
            if cut >= CUT_STOP:   # 원천이 안 닿는 날: 한 건에 30초씩 55분을 쓰지 않고 다음 날로
                log(f"  잇달아 {cut}번 끊김 — 오늘은 여기까지")
                stopped = True
                break
        time.sleep(wait)
    loans = [j for j in jobs if j[0] == "loan"]
    if not stopped:
        used = refill(out, st, key, [m for m in months if m < month], loans, used, calls, get, lambda: time.time() - t0 > minutes * 60, log, wait)
    save()
    left = len([j for j in jobs if f"{j[0]}|{j[3]}|{j[5]}" not in done])
    meta.update({"조합": len(jobs), "받은 조합": len(done), "남은 조합": left, "실패": len(st["실패"]), "이번 호출": used,
                 "실패 예": list(st["실패"].items())[:5], "상태": "성공" if left == 0 and not no_area else "일부"})
    past = sorted({f[9:16] for f in os.listdir(out) if re.fullmatch(r"loan_top-\d{4}-\d{2}\.csv", f)})
    if past:
        meta["남아 있는 지난달"] = past
    short = {m: f"{len(st.get('지난달', {}).get(m, {}).get('받음', []))}/{len(loans)}" for m in months if m < month}
    if short:
        meta["다시 받는 지난달(인기대출만)"] = short
    if no_area:
        meta["지역 목록을 못 받은 시도"] = no_area
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("기준월", "조합", "받은 조합", "남은 조합", "실패", "이번 호출", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--calls", type=int, default=400)
    ap.add_argument("--minutes", type=int, default=55)
    a = ap.parse_args()
    run(calls=a.calls, minutes=a.minutes)
