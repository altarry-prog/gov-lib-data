"""전국 시군구 × 연령대 인기대출과 지역 독서량 (H31, 독서 수요 진단·장서진단 보강, 2026-12-08).

원천: 정보나루 Open API(키 DATA4LIB_KEY)
- loanItemSrch : 시군구(dtl_region) × 연령대 × 기간(지난달) 인기대출 상위 100권
- readQt       : 시군구 독서량·독서율(가능한 칸만)
- 시군구 코드는 정보나루 /dtlAreaJson(누리집, 키 없음)에서 지역마다 받는다.
결과: data/d4l_region/ (비공개 culture-research 로 옮김 — 정보나루 집계)
- loan_top.csv : 기준월·시도·시군구·연령대·순위·ISBN·서명·출판사·발행년·KDC·대출건수(저자는 남기지 않음)
- read_qt.csv  : 기준월·시도·시군구·칸·값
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
AGES = {"0": "영유아(0~5)", "6": "유아(6~7)", "8": "초등(8~13)", "14": "청소년(14~19)", "20": "20대", "30": "30대", "40": "40대", "50": "50대", "60": "60대 이상"}
TOP_F = ["기준월", "시도", "시군구", "연령대", "순위", "ISBN", "서명", "출판사", "발행년", "KDC", "대출건수"]


def http_get(u, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def hide(s, key):
    for v in {key, urllib.parse.quote(key, safe="")} - {""}:
        s = s.replace(v, "***")
    return s


def areas(get_site=None):
    """{(시도코드, 시도명): [(시군구코드, 시군구명), ...]} — 정보나루 누리집 지역 목록"""
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", "gov-lib-data")]

    def g(path, data=None):
        if get_site:
            return get_site(path, data)
        body = urllib.parse.urlencode(data).encode() if data else None
        with op.open(SITE + path, body, timeout=60) as r:
            return r.read().decode("utf-8", "replace")
    page = g("/openDataL")
    csrf = (re.search(r'name="_csrf" value="([^"]+)', page) or [None, ""])[1]
    out = {}
    for c, n in re.findall(r'<option value="(\d{2})"[^>]*>([^<]+)', page):
        try:
            js = json.loads(g("/dtlAreaJson", {"_csrf": csrf, "region": c}))
            out[(c, n.strip())] = [(str(x["code"]), x["areaName"].strip()) for x in js]
        except Exception:  # noqa: BLE001
            out[(c, n.strip())] = []
    return out


def docs(text):
    d = json.loads(text)
    r = d.get("response") or {}
    if r.get("error"):
        raise RuntimeError(str(r["error"])[:120])
    return [x.get("doc", x) for x in (r.get("docs") or [])]


def run(out=OUT, key=None, calls=400, get=http_get, area_map=None, today=None, log=print, wait=0.15, minutes=55):
    key = key or os.environ.get("DATA4LIB_KEY", "")
    today = today or dt.date.today()
    first = today.replace(day=1)
    last = first - dt.timedelta(days=1)
    month = last.strftime("%Y-%m")
    start, end = last.replace(day=1).isoformat(), last.isoformat()
    os.makedirs(out, exist_ok=True)
    meta = {"자료": "전국 시군구 × 연령대 인기대출 상위 100권, 시군구 독서량", "원천": "정보나루 Open API loanItemSrch·readQt(https://www.data4library.kr)",
            "수집일": today.isoformat(), "기준월": month, "이용조건": "정보나루 이용약관. 저장소 규칙상 비공개로 둠", "뺀 칸": "저자"}
    if not key:
        meta["상태"] = "키 없음"
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    sp = os.path.join(out, "_state.json")
    st = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    if st.get("기준월") != month:
        st = {"기준월": month, "받음": [], "실패": {}}
    st["실패"] = {k: v for k, v in st["실패"].items() if "IP 등록" not in v}   # 한도 탓 실패는 실패로 치지 않는다
    tp, rp = os.path.join(out, "loan_top.csv"), os.path.join(out, "read_qt.csv")
    top = [r for r in csv.DictReader(open(tp, encoding="utf-8-sig"))] if os.path.exists(tp) else []
    top = [r for r in top if r["기준월"] == month]
    rq = [r for r in csv.DictReader(open(rp, encoding="utf-8-sig"))] if os.path.exists(rp) else []
    rq = [r for r in rq if r["기준월"] == month]
    amap = area_map if area_map is not None else areas()
    jobs = []
    for (rc, rn), subs in sorted(amap.items()):
        for sc, sn in subs:
            jobs.append(("read", rc, rn, sc, sn, ""))
            jobs += [("loan", rc, rn, sc, sn, a) for a in AGES]
    done, used = set(st["받음"]), 0
    t0 = time.time()

    def save():
        st["받음"] = sorted(done)
        with open(tp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=TOP_F)
            w.writeheader()
            w.writerows(top)
        with open(rp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["기준월", "시도", "시군구", "칸", "값"])
            w.writeheader()
            w.writerows(rq)
        json.dump(st, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    for kind, rc, rn, sc, sn, age in sorted(jobs, key=lambda j: f"{j[1]}{j[3]}{j[5]}{j[0]}" in st["실패"]):
        jid = f"{kind}|{sc}|{age}"
        if jid in done:
            continue
        if used >= calls or time.time() - t0 > minutes * 60:   # 12-09: 70분 단계 한도에 걸려 받은 것을 다 잃음 → 시간 예산
            break
        if used and used % 200 == 0:
            save()
        try:
            if kind == "loan":
                q = {"authKey": key, "startDt": start, "endDt": end, "region": rc, "dtl_region": sc, "age": age, "pageNo": 1, "pageSize": 100, "format": "json"}
                used += 1
                for d in docs(get(API + "loanItemSrch?" + urllib.parse.urlencode(q))):
                    top.append({"기준월": month, "시도": rn, "시군구": sn, "연령대": AGES[age], "순위": d.get("ranking", ""), "ISBN": d.get("isbn13", ""),
                                "서명": d.get("bookname", ""), "출판사": d.get("publisher", ""), "발행년": d.get("publication_year", ""),
                                "KDC": d.get("class_no", ""), "대출건수": d.get("loan_count", "")})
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
            done.add(jid)
            st["실패"].pop(jid, None)
        except Exception as e:  # noqa: BLE001  한 조합 실패는 건너뛴다
            if "IP 등록" in str(e):   # 12-09: 키 하루 500건 넘으면 IP 등록 필요(Actions 는 IP가 바뀜) → 그날은 멈추고 다음 날 이어서
                log("  하루 500건 한도(IP 등록 필요)에 걸림 — 오늘은 여기까지")
                break
            st["실패"][jid] = hide(str(e), key)[:120]
        time.sleep(wait)
    save()
    left = len([j for j in jobs if f"{j[0]}|{j[3]}|{j[5]}" not in done])
    meta.update({"조합": len(jobs), "받은 조합": len(done), "남은 조합": left, "실패": len(st["실패"]), "이번 호출": used,
                 "실패 예": list(st["실패"].items())[:5], "상태": "성공" if left == 0 else "일부"})
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("기준월", "조합", "받은 조합", "남은 조합", "실패", "이번 호출", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--calls", type=int, default=400)
    ap.add_argument("--minutes", type=int, default=55)
    a = ap.parse_args()
    run(calls=a.calls, minutes=a.minutes)
