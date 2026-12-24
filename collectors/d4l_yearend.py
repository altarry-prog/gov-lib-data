"""「부천이 읽은 <해>」 연말 결산용 정보나루 기간 인기대출 (가공 9, [결정] gov-ax-lab #219 1안, 2026-12-19).

원천: 정보나루 Open API(키 DATA4LIB_KEY)
- loanItemSrch       : 부천(경기 31, dtl_region 부천시) × {전체 + 9 연령대} 한 해(1월~끝달) 10번,
                       부천 전체 × 계절(1~2·3~5·6~8·9~11월) 4번, 같은 14조합 전국(지역 없이) 14번 → 상위 100권
- libSrch            : 부천 정보나루 참여 도서관 목록 1번(도서관코드·이름만 남김 — 주소·전화·좌표 안 남김)
- loanItemSrchByLib  : 그 도서관마다 한 해 인기대출 상위 100권(최대 --libs 관)
결과: data/d4l_yearend/ (정보나루 집계 → 비공개 culture-research Release 로 옮김, 공개 쪽에는 meta.json·_state.json 만)
- loan_top.csv : 범위(부천/전국)·구분(한 해/계절)·연령대·시작일·끝일·순위·ISBN·서명·출판사·발행년·KDC·대출건수(저자 안 남김)
- lib_top.csv  : 도서관코드·도서관명·시작일·끝일·순위·ISBN·서명·출판사·발행년·KDC·대출건수
- month_check.csv : 달마다 상위 100권 대출 합(부천·전국 올해, 부천 지난해) — 비어 있는 달이 있는지 보는 표(2026-12-24)
- meta.json, _state.json(이어받기: 받은 조합·실패)
한 번에 약 50번 호출(--calls 로 상한). 한 조합 실패는 건너뛰고 기록하고 끝까지 간다. 키 하루 500건 한도(IP 등록)에 걸리면 그날은 멈춘다.
"""
import argparse
import csv
import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request

API = "http://data4library.kr/api/"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "d4l_yearend")
AGES = {"": "전체", "0": "영유아(0~5)", "6": "유아(6~7)", "8": "초등(8~13)", "14": "청소년(14~19)", "20": "20대", "30": "30대",
        "40": "40대", "50": "50대", "60": "60대 이상"}
SEASONS = {"겨울(1~2월)": (1, 2), "봄(3~5월)": (3, 5), "여름(6~8월)": (6, 8), "가을(9~11월)": (9, 11)}
REGION, DTL, PLACE = "31", "31050", "부천시"   # 정보나루 지역 코드(경기 31, 부천시 31050 — d4l_region 지역 목록과 같음)
BOOK_F = ["순위", "ISBN", "서명", "출판사", "발행년", "KDC", "대출건수"]
TOP_F = ["범위", "구분", "연령대", "시작일", "끝일"] + BOOK_F
LIB_F = ["도서관코드", "도서관명", "시작일", "끝일"] + BOOK_F


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def hide(s, key):
    for v in {key, urllib.parse.quote(key, safe="")} - {""}:
        s = s.replace(v, "***")
    return s


def docs(text):
    d = json.loads(text)
    r = d.get("response") or {}
    if r.get("error"):
        raise RuntimeError(str(r["error"])[:120])
    return [x.get("doc", x.get("lib", x)) if isinstance(x, dict) else x for x in (r.get("docs") or r.get("libs") or [])]


def book(d):
    return {"순위": d.get("ranking", ""), "ISBN": d.get("isbn13", ""), "서명": d.get("bookname", ""), "출판사": d.get("publisher", ""),
            "발행년": d.get("publication_year", ""), "KDC": d.get("class_no", ""), "대출건수": d.get("loan_count", "")}


def month_end(y, m):
    return (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))


def jobs_for(year, last_month):
    """(조합 id, 종류, 범위, 구분, 나이 코드, 시작일, 끝일)"""
    s, e = dt.date(year, 1, 1).isoformat(), month_end(year, last_month).isoformat()
    out = []
    for scope in ("부천", "전국"):
        for a in AGES:
            out.append((f"loan|{scope}|한 해|{a}", "loan", scope, f"한 해(1~{last_month}월)", a, s, e))
        for name, (m1, m2) in SEASONS.items():
            if m2 <= last_month:
                out.append((f"loan|{scope}|{name}|", "loan", scope, name, "", dt.date(year, m1, 1).isoformat(), month_end(year, m2).isoformat()))
    return out, s, e


MONTH_F = ["범위", "달", "권수", "상위 대출 합", "첫째 대출", "물은 날"]


def month_jobs(year, last_month):
    """(조합 id, 범위, 달, 시작일, 끝일): 부천·전국 올해 1~끝달, 부천 지난해 1~12월"""
    todo = [("부천", year, m) for m in range(1, last_month + 1)] + [("전국", year, m) for m in range(1, last_month + 1)]
    todo += [("부천", year - 1, m) for m in range(1, 13)]
    return [(f"month|{sc}|{y}-{m:02d}", sc, f"{y}-{m:02d}", dt.date(y, m, 1).isoformat(), month_end(y, m).isoformat()) for sc, y, m in todo]


def thin_months(rows, low=0.2):
    """부천 ÷ 전국 비율이 가운뎃값의 low 배에도 못 미치는 달. 두 쪽 다 받은 달만 견준다."""
    v = {(r["범위"], r["달"]): float(r["상위 대출 합"] or 0) for r in rows}
    share = {m: v["부천", m] / n for (sc, m), n in v.items() if sc == "전국" and n > 0 and ("부천", m) in v}
    if len(share) < 3:
        return []
    # 빈 달이 절반 가까이여도 흔들리지 않게 가장 높은 달들의 가운데(위쪽 절반의 가운뎃값)와 견준다
    top = sorted(share.values(), reverse=True)[:(len(share) + 1) // 2]
    base = top[len(top) // 2]
    return sorted(m for m, x in share.items() if x < base * low)


def run(out=OUT, key=None, year=None, last_month=None, get=http_get, today=None, log=print, wait=0.2, calls=120, libs=40, retries=3, monthly=False):
    key = key or os.environ.get("DATA4LIB_KEY", "")
    today = today or dt.date.today()
    if year is None or last_month is None:   # 기본: 올해, 지난달까지(정보나루는 달마다 갱신)
        prev = today.replace(day=1) - dt.timedelta(days=1)
        year, last_month = prev.year, prev.month
    jobs, s, e = jobs_for(year, last_month)
    os.makedirs(out, exist_ok=True)
    meta = {"자료": f"「부천이 읽은 {year}」 연말 결산용 정보나루 기간 인기대출(부천·전국 × 연령대·계절, 부천 도서관별)",
            "원천": "정보나루 Open API loanItemSrch·libSrch·loanItemSrchByLib(https://www.data4library.kr)",
            "수집일": today.isoformat(), "기준일": f"{s}~{e} 대출(정보나루 집계)", "지역": f"경기 {PLACE}(dtl_region {DTL})",
            "이용조건": "정보나루 이용약관. 저장소 규칙상 비공개로 둠(정보나루 집계)", "뺀 칸": "저자, 도서관 주소·전화·좌표",
            "결정": "gov-ax-lab handoff/decisions/2026-12-18-부천이-읽은-2026-공개-범위.md (1안: 비공개 미리보기)"}
    if not key:
        meta["상태"] = "키 없음"
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    sp, tp, lp = (os.path.join(out, n) for n in ("_state.json", "loan_top.csv", "lib_top.csv"))
    st = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    if st.get("기간") != f"{s}~{e}":
        st = {"기간": f"{s}~{e}", "받음": [], "실패": {}, "도서관": []}
    top = list(csv.DictReader(open(tp, encoding="utf-8-sig"))) if os.path.exists(tp) and st["받음"] else []
    lib = list(csv.DictReader(open(lp, encoding="utf-8-sig"))) if os.path.exists(lp) and st["받음"] else []
    mp = os.path.join(out, "month_check.csv")
    mon = list(csv.DictReader(open(mp, encoding="utf-8-sig"))) if os.path.exists(mp) and st["받음"] else []
    done, used, stop = set(st["받음"]), [0], [False]

    def call(name, q):
        if used[0] >= calls:
            raise StopIteration()
        last = None
        for i in range(retries):   # 망 오류는 쉬었다 다시, 그래도 안 되면 그 조합만 건너뜀
            used[0] += 1
            try:
                return docs(get(API + name + "?" + urllib.parse.urlencode({"authKey": key, **q, "format": "json"})))
            except Exception as ex:  # noqa: BLE001
                last = ex
                if "IP 등록" in str(ex) or "500건" in str(ex):
                    stop[0] = True
                    raise
                if isinstance(ex, RuntimeError) or used[0] >= calls:
                    raise   # 원천이 오류를 돌려준 것은 다시 해도 같음
                time.sleep(wait * 10 * (i + 1))
        raise last

    def attempt(jid, fn):
        if jid in done or stop[0]:
            return
        try:
            fn()
            done.add(jid)
            st["실패"].pop(jid, None)
        except StopIteration:
            stop[0] = True
        except Exception as ex:  # noqa: BLE001
            if stop[0]:
                log("  하루 500건 한도(IP 등록 필요)에 걸림 — 오늘은 여기까지")
                return
            st["실패"][jid] = hide(str(ex), key)[:120]
        time.sleep(wait)

    for jid, _, scope, kind, age, js, je in jobs:
        def f(scope=scope, kind=kind, age=age, js=js, je=je, jid=jid):
            q = {"startDt": js, "endDt": je, "pageNo": 1, "pageSize": 100}
            if scope == "부천":
                q.update(region=REGION, dtl_region=DTL)
            if age:
                q["age"] = age
            rows = call("loanItemSrch", q)
            top[:] = [r for r in top if (r["범위"], r["구분"], r["연령대"]) != (scope, kind, AGES[age])]
            top.extend({"범위": scope, "구분": kind, "연령대": AGES[age], "시작일": js, "끝일": je, **book(d)} for d in rows)
        attempt(jid, f)

    def find_libs():
        # 2026-12-19 첫 실행: libSrch 에 dtl_region 을 주니 JSON 이 아닌 응답(Expecting value)이 왔다(d4l-region readQt 의 부천 구 코드도 같음).
        #   → dtl_region 으로 안 되면 경기(region 31) 전체를 쪽마다 받아 주소·이름에 '부천'이 든 도서관만 고른다(주소는 고를 때만 쓰고 남기지 않음).
        try:
            rows = call("libSrch", {"region": REGION, "dtl_region": DTL, "pageNo": 1, "pageSize": 100})
        except StopIteration:
            raise
        except Exception as ex:  # noqa: BLE001
            if stop[0]:
                raise
            st["실패"]["libSrch(dtl_region)"] = hide(str(ex), key)[:120]
            rows = []
        if not rows:
            rows = []
            for page in range(1, 6):
                got = call("libSrch", {"region": REGION, "pageNo": page, "pageSize": 500})
                rows += [r for r in got if PLACE[:2] in str(r.get("address", "")) or str(r.get("libName", "")).startswith(PLACE[:2])]
                if len(got) < 500:
                    break
        st["도서관"] = [[str(r.get("libCode", "")), str(r.get("libName", "")).strip()] for r in rows if r.get("libCode")][:libs]
    attempt("libSrch", find_libs)
    for code, name in st["도서관"]:
        def g(code=code, name=name):
            rows = call("loanItemSrchByLib", {"libCode": code, "startDt": s, "endDt": e, "pageNo": 1, "pageSize": 100})
            lib[:] = [r for r in lib if r["도서관코드"] != code]
            lib.extend({"도서관코드": code, "도서관명": name, "시작일": s, "끝일": e, **book(d)} for d in rows)
        attempt(f"lib|{code}", g)

    mjobs = month_jobs(year, last_month) if monthly else []
    for jid, scope, month, js, je in mjobs:
        def h(scope=scope, month=month, js=js, je=je):
            q = {"startDt": js, "endDt": je, "pageNo": 1, "pageSize": 100}
            if scope == "부천":
                q.update(region=REGION, dtl_region=DTL)
            n = [int(float(d.get("loan_count") or 0)) for d in call("loanItemSrch", q)]
            mon[:] = [r for r in mon if (r["범위"], r["달"]) != (scope, month)]
            mon.append({"범위": scope, "달": month, "권수": len(n), "상위 대출 합": sum(n), "첫째 대출": max(n, default=0), "물은 날": today.isoformat()})
        attempt(jid, h)

    st["받음"] = sorted(done)
    for p, fields, rows in ((tp, TOP_F, top), (lp, LIB_F, lib)) + (((mp, MONTH_F, sorted(mon, key=lambda r: (r["범위"], r["달"]))),) if mon else ()):
        with open(p, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
    json.dump(st, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    want = len(jobs) + 1 + len(st["도서관"]) + len(mjobs)
    left = want - len(done if monthly else {j for j in done if not j.startswith("month|")})
    meta.update({"조합": want, "받은 조합": len(done), "남은 조합": left, "실패": len(st["실패"]), "실패 예": list(st["실패"].items())[:5],
                 "이번 호출": used[0], "부천 도서관 수(정보나루 참여)": len(st["도서관"]), "loan_top 줄": len(top), "lib_top 줄": len(lib),
                 "상태": "성공" if left == 0 else "일부"})
    thin = thin_months(mon)
    if mon:   # 공개 쪽에 남는 meta 에는 달 이름만 적는다(정보나루 집계 값은 month_check.csv, 비공개)
        meta["달별 점검"] = {"견준 달": sum(1 for r in mon if r["범위"] == "전국"), "부천이 지나치게 적은 달": thin,
                         "뜻": "부천 상위 100권 대출 합 ÷ 전국 합이 다른 달의 5분의 1에도 못 미치는 달. 원천이 비어 있는 것으로 보고 한 해 합으로 쓰지 않는다"}
    if thin:
        meta["상태"] = f"일부(부천 대출이 비어 보이는 달 {len(thin)}: {'·'.join(thin)})"
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("기준일", "조합", "받은 조합", "남은 조합", "실패", "이번 호출", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int)
    ap.add_argument("--last-month", type=int)
    ap.add_argument("--calls", type=int, default=120)
    a = ap.parse_args()
    run(year=a.year, last_month=a.last_month, calls=a.calls, monthly=True)
