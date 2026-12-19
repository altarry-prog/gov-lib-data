"""공공데이터포털 문화 오픈API를 명세대로 자동으로 받는다(dg-auto).

2026-11-30 활용신청이 승인된 문화 API 159건(catalog/dg_apis.json)을 하나씩 수집기를 짜지 않고 받으려는 것이다.
- 호출 주소·요청 변수는 spec_fetch 가 모은 명세(catalog/specs/<pk>.json)에서 읽는다. 짐작하지 않는다.
- 쪽 넘김·응답 형식 변수만 채운다. 그 밖에 '필수' 변수가 있는 기능은 받지 않고 "조건 필요"로 남긴다(사람이 값을 정함).
- 받기·저장은 culture_api.run_job / save 를 그대로 쓴다(전화·좌표·사람 이름 칸 빼기, 시군구 개수).
- 키는 Secrets DATA_GO_KR_KEY 하나. 키는 어떤 파일·기록에도 남기지 않는다.
- 한 번에 --minutes 분까지. 남은 것은 다음 실행에서(_state.json 으로 이어받기).

사용: python3 collectors/dg_auto.py run [--minutes 90] [--only 15063500] [--max-pages 50]
      python3 collectors/dg_auto.py missing-specs   # 명세가 아직 없는 pk 를 쉼표로
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "dg_apis.json")
SPECS = os.path.join(ROOT, "catalog", "specs")
OUT = os.path.join(ROOT, "data", "dg")
LICENSES = os.path.join(ROOT, "catalog", "license_portal.json")   # 2026-12-07 H27: collectors/license_check.py 가 포털 화면에서 읽은 이용허락범위
NO_DERIV = re.compile(r"제\s*[34]\s*유형|변경\s*금지")


def load_licenses(path=LICENSES):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def apply_license(folder, lic):
    """meta.json 이용조건을 포털 값으로 적고, 3·4유형(변경금지)이면 공개 목록·시군구 집계를 지운다. 지웠으면 True."""
    mp = os.path.join(folder, "meta.json")
    if not lic or lic.startswith("읽기 실패") or not os.path.exists(mp):
        return False
    meta = json.load(open(mp, encoding="utf-8"))
    meta["이용조건"] = f"공공데이터포털 이용허락범위: {lic}"
    gone = []
    if NO_DERIV.search(lic):
        gone = [x for x in ("list.csv", "by_sigungu.csv", "latest.csv.gz") if os.path.exists(os.path.join(folder, x))]
        for x in gone:
            os.remove(os.path.join(folder, x))
        meta.update({"정리본": "공개 안 함", "정리본 안 둔 이유": "이용조건이 변경금지(공공누리 3·4유형)라 목록·시군구 집계를 공개하지 않음. 원천에서 직접 받아 쓴다"})
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return bool(gone)
KEY = "DATA_GO_KR_KEY"
REFRESH_DAYS = 30

KEYP = {"servicekey", "service_key", "authkey", "apikey"}
PAGING = [("pageNo", "numOfRows"), ("page", "perPage"), ("pageIndex", "pageUnit"), ("page_no", "num_of_rows"), ("startPage", "pageSize")]
TYPEP = {"resulttype": "json", "_type": "json", "type": "json", "returntype": "json", "datatype": "JSON", "responsetype": "json"}
# 2026-12-18: 한국관광공사(B551011·visitkorea) 기능은 MobileOS·MobileApp 이 필수인데 스웨거 경로엔 요청 변수가 비어 있어
# 넣지 않고 불렀다 → 12개 기능이 오류 봉투(NO_MANDATORY_REQUEST_PARAMETERS_ERROR1(MobileOS)) 50줄을 '일부'로 저장(12-05부터)
MOBILE = {"mobileos": ("MobileOS", "ETC"), "mobileapp": ("MobileApp", "govlibdata")}
MOBILE_HOST = re.compile(r"(?i)/B551011/|visitkorea\.or\.kr")
ERR_KEYS = {"responsetime", "resultcode", "resultmsg"}


def load_catalog(path=CAT):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["목록"]


def load_spec(pk, specs=SPECS):
    p = os.path.join(specs, f"{pk}.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _url(u):
    u = (u or "").strip().split("?")[0].rstrip("/")
    if u and not u.startswith("http"):
        u = "https://" + u
    return u.replace("http://apis.data.go.kr", "https://apis.data.go.kr")


def operations(spec):
    """명세에서 (주소, 기능 이름, 요청 변수 목록) 을 뽑는다. 같은 주소는 한 번만."""
    ops, seen = [], set()
    for o in spec.get("기능", []) or []:
        u = _url(o.get("주소"))
        if u and u not in seen:
            seen.add(u)
            ops.append({"url": u, "name": o.get("기능") or u.rsplit("/", 1)[-1], "req": o.get("요청", []) or []})
    for s in spec.get("명세", []) or []:
        base = _url(s.get("주소"))
        for p in s.get("경로", []) or []:
            if str(p.get("방식", "GET")).upper() != "GET":
                continue
            u = base + "/" + str(p.get("경로", "")).lstrip("/")
            if u not in seen:
                seen.add(u)
                ops.append({"url": u, "name": p.get("요약") or u.rsplit("/", 1)[-1], "req": p.get("요청", []) or []})
    # 2026-12-03: 명세(스웨거) 경로는 요청 변수가 비어 있는데 화면의 '기능' 표에는 같은 기능의 필수 변수(YY 등)가 있는 경우가 있다.
    # 끝 이름이 같은 기능의 요청 변수를 빌려 온다(필수 변수를 몰라 빈 응답을 자료로 세던 문제).
    by_tail = {o["url"].rsplit("/", 1)[-1].lower(): o["req"] for o in ops if o["req"]}
    for o in ops:
        if not o["req"]:
            o["req"] = by_tail.get(o["url"].rsplit("/", 1)[-1].lower(), [])
    if not ops:   # 2026-11-30: 명세 표가 비어 있는 화면이 많음(159건 중 84건) → 화면의 "주소 후보" 중 기능까지 붙은 주소를 쓴다
        cands = [_url(u) for u in spec.get("주소 후보", []) or [] if u]
        for u in cands:
            if any(o != u and o.startswith(u + "/") for o in cands):   # 다른 후보의 앞부분(서비스 주소)이면 건너뜀
                continue
            if u not in seen and u.count("/") >= 4:
                seen.add(u)
                ops.append({"url": u, "name": u.rsplit("/", 1)[-1], "req": []})
    return ops


def plan(op):
    """요청 변수를 보고 쪽 넘김·형식 변수를 정한다. 못 채우는 필수 변수가 있으면 그 이름들을 돌려준다."""
    names = [str(r.get("이름", "")).strip() for r in op["req"] if r.get("이름")]
    low = {n.lower(): n for n in names}
    page = ("pageNo", "numOfRows", 1000)
    for a, b in PAGING:
        if a.lower() in low and b.lower() in low:
            page = (low[a.lower()], low[b.lower()], 1000)
            break
    params = {}
    for k, v in TYPEP.items():
        if k in low:
            params[low[k]] = v
    for k, (name, v) in MOBILE.items():   # 관광공사 필수 변수: 명세에 있거나 관광공사 주소면 채운다
        if k in low:
            params[low[k]] = v
        elif MOBILE_HOST.search(op.get("url", "")):
            params[name] = v
    filled = {n.lower() for n in params} | {page[0].lower(), page[1].lower()} | KEYP
    need = [str(r.get("이름")).strip() for r in op["req"]
            if "필수" in str(r.get("구분", "")) and str(r.get("이름", "")).strip().lower() not in filled]
    keyparam = next((low[k] for k in KEYP if k in low), "serviceKey")
    return {"params": params, "page": page, "keyparam": keyparam}, need


def slug(text):
    s = re.sub(r"[^0-9A-Za-z가-힣]+", "-", str(text)).strip("-")
    return s[:40] or "op"


def job_for(item, op, i, setup, max_pages):
    pk = str(item["pk"])
    return {"id": f"{pk}-{i + 1}-{slug(op['url'].rsplit('/', 1)[-1])}", "name": f"{item.get('이름') or pk} · {op['name']}"[:120],
            "kind": "facility", "key": KEY, "url": op["url"], "params": setup["params"], "page": setup["page"],
            "keyparam": setup["keyparam"], "max_pages": max_pages, "grow": True, "src": f"https://www.data.go.kr/data/{pk}/openapi.do"}


YEARP = re.compile(r"(?i)yy|yyyy|year|searchyear|baseyear|stdryear|crtryr|crtr_yr|bsyy|bsnsyear|bsns_year")
YEAR_BACK = 10


def run_years(job, name, today, get=ca.http_get, log=print, back=YEAR_BACK):
    """연도가 필수인 통계 기능: 최근 back 년을 한 해씩 받아 '기준연도' 칸을 붙여 합친다."""
    rows, fields, notes, ok = [], set(), [], 0
    for y in range(today.year - back, today.year + 1):
        j = dict(job, params=dict(job.get("params") or {}, **{name: str(y)}))
        r = ca.run_job(j, get=get, log=log)
        got = r.get("rows") or []
        if got:
            ok += 1
            for it in got:
                it.setdefault("기준연도", str(y))
            rows += got
            fields.update(r.get("fields") or [])
        elif r.get("상태") == "실패" and "빈 응답" not in str(r.get("비고")):
            notes.append(f"{y}: {str(r.get('비고'))[:60]}")
    fields.add("기준연도")
    if not rows:
        return {"상태": "실패", "rows": [], "fields": [], "url": job["url"], "비고": ("연도별 모두 빈 응답 " + " ".join(notes))[:300]}
    return {"상태": "일부" if notes else "성공", "rows": rows, "fields": sorted(fields), "url": job["url"],
            "비고": f"{name} {today.year - back}~{today.year} 중 {ok}개 연도" + (" / " + " ".join(notes) if notes else "")}


def load_state(out=OUT):
    """_state.json 에 나눠 돌린 조각(_state.shard<i>.json)을 덧씌워 읽는다(2026-12-02 나눠 돌리기)."""
    state = {}
    p = os.path.join(out, "_state.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            state = json.load(f)
    if os.path.isdir(out):
        for fn in sorted(os.listdir(out)):
            if re.fullmatch(r"_state\.shard\d+\.json", fn):
                with open(os.path.join(out, fn), encoding="utf-8") as f:
                    state.update(json.load(f))
    return state


def save_state(state, out=OUT, shard=None, keys=None):
    """나눠 돌릴 때는 자기 조각 파일에 자기 몫(keys)만 쓴다 — 여러 작업이 같은 파일을 고쳐 부딪히지 않게."""
    os.makedirs(out, exist_ok=True)
    if shard is None:
        name, body = "_state.json", state
    else:
        name, body = f"_state.shard{shard[0]}.json", {k: state[k] for k in sorted(keys or ()) if k in state}
    with open(os.path.join(out, name), "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, indent=1, sort_keys=True)


def merge(out=OUT, cat=CAT, today=None):
    """조각을 _state.json 하나로 합치고 조각 파일을 지운 뒤 요약을 쓴다(나눠 돌린 작업이 다 끝난 뒤 한 번)."""
    state = load_state(out)
    save_state(state, out)
    more = False
    for fn in os.listdir(out):
        if re.fullmatch(r"_state\.shard\d+\.json", fn):
            os.remove(os.path.join(out, fn))
        if re.fullmatch(r"_more\.shard\d+", fn):
            more = True
            os.remove(os.path.join(out, fn))
    return summarize(state, load_catalog(cat), out, today or dt.date.today(), stopped=more)


FAIL_RETRY_DAYS = 3   # 2026-12-01: 실패한 기능은 며칠 뒤에만 다시(매번 시간 초과를 기다리며 앞을 막지 않게)


def error_only(rows):
    """원천이 자료 대신 오류 봉투(responseTime·resultCode·resultMsg)만 돌려줬으면 그 오류 문구를, 아니면 None.
    2026-12-18: 이것을 자료 줄로 세어 '일부 50건'으로 저장했고, '일부'는 다시 받을 대상이라 실행마다 50쪽씩 헛돌았다."""
    if not rows:
        return None
    if not all(isinstance(r, dict) and r and ({str(k).lower() for k in r} - {"기준연도"}) <= ERR_KEYS for r in rows):
        return None
    msgs = sorted({str(v) for r in rows for k, v in r.items() if str(k).lower() == "resultmsg" and v})
    return ("원천 오류: " + " ".join(msgs))[:200] if msgs else "원천 오류(오류 봉투만, 문구 없음)"


def drop_junk(folder):
    """예전에 오류 봉투를 자료로 저장한 폴더(list.csv 머리줄이 오류 칸뿐)를 지운다. 진짜 자료 폴더는 건드리지 않는다."""
    lp = os.path.join(folder, "list.csv")
    if not os.path.exists(lp):
        return False
    with open(lp, encoding="utf-8-sig") as f:
        head = [h.strip().lower() for h in f.readline().strip().split(",") if h.strip()]
    if not head or not set(head) <= ERR_KEYS:
        return False
    shutil.rmtree(folder)
    return True


def cause(note):
    """실패 비고를 원인 갈래로. 원천 쪽 문제인지 우리가 고칠 것인지 나눈다."""
    n = str(note or "")
    if re.search(r"HTTP_ERROR|HTTP Error 5\d\d|timed out|read operation|<!DOCTYPE|WRONG_APPROACH", n):
        return "원천 서버 오류"
    if re.search(r"SIGNUP_REQUIRED|ACCESS_DENIED|접근이 거절|SERVICE_KEY|HTTP Error 40[13]", n):
        return "권한·신청"
    if re.search(r"INVALID_REQUEST|요청이 잘못|값이 없습니다|PARAMETER|HTTP Error 40[046]", n):
        return "요청 변수"
    if "빈 응답" in n:
        return "빈 응답"
    return "기타"


def fresh(rec, today):
    if not rec:
        return False
    st = str(rec.get("상태", ""))
    days = REFRESH_DAYS if st.startswith("성공") else FAIL_RETRY_DAYS if st == "실패" else None
    if days is None:
        return False
    try:
        return (today - dt.date.fromisoformat(rec["수집일"])).days < days
    except Exception:  # noqa: BLE001
        return False


def run(only=None, minutes=90, max_pages=50, out=OUT, specs=SPECS, cat=CAT, get=ca.http_get, log=print, today=None, shard=None, licenses=None):
    """shard=(i, n): 목록의 i번째 몫(순번 % n == i)만 맡는다. 결과 폴더는 API 마다 달라 서로 부딪히지 않는다."""
    today = today or dt.date.today()
    all_items = load_catalog(cat)
    items = all_items
    if only:
        items = [x for x in items if str(x["pk"]) in set(only)]
    if shard:
        items = [x for n, x in enumerate(items) if n % shard[1] == shard[0]]
    mine = {str(x["pk"]) for x in items}
    state = load_state(out)

    def keys():
        return [k for k in state if k.split("-")[0] in mine]

    def save():
        save_state(state, out, shard=shard, keys=keys() if shard else None)

    def finish(stopped):
        save()
        if shard:   # 요약은 merge 가 전체를 보고 쓴다
            return {"남음": stopped, "조각": f"{shard[0]}/{shard[1]}", "맡은 API": len(items)}
        return summarize(state, all_items if not only else items, out, today, stopped=stopped)
    lic = load_licenses(licenses) if licenses is not None else load_licenses()
    purged = 0
    for name in sorted(os.listdir(out)) if os.path.isdir(out) else []:
        if os.path.isdir(os.path.join(out, name)) and name.split("-")[0] in lic:
            purged += apply_license(os.path.join(out, name), lic[name.split("-")[0]])
    if purged:
        log(f"이용조건(변경금지) 때문에 공개 목록을 뺀 기능 {purged}개")
    t0, done = time.time(), 0
    for item in items:
        pk = str(item["pk"])
        if item.get("제외"):   # 문화 정책과 관계없는 API(발전소·교통 시설 등) — 승인은 받았지만 받지 않는다
            state[pk] = {"상태": "제외", "사유": item["제외"], "수집일": today.isoformat(), "이름": item.get("이름", "")}
            for k in [k for k in state if k.startswith(pk + "-")]:
                state.pop(k)
            continue
        spec = load_spec(pk, specs)
        if spec is None:
            state[pk] = {"상태": "명세 없음", "수집일": today.isoformat(), "이름": item.get("이름", "")}
            continue
        ops = operations(spec)
        if not ops:
            state[pk] = {"상태": "호출 주소 없음", "수집일": today.isoformat(), "이름": item.get("이름", ""), "명세 상태": spec.get("상태")}
            continue
        state.pop(pk, None)   # 예전에 "명세 없음/호출 주소 없음"으로 남긴 줄은 기능별 줄로 바뀌었으니 지운다(요약 숫자가 부풀지 않게)
        for i, op in enumerate(ops):
            setup, need = plan(op)
            fixed = {k: str(v) for k, v in (item.get("고정 변수") or {}).items()}   # 사람이 catalog 에 정한 값(예: 소관 문화체육관광부)
            if fixed:
                setup = dict(setup, params=dict(setup["params"], **fixed))
                need = [n for n in need if n not in fixed]
            job = job_for(item, op, i, setup, max_pages)
            if fresh(state.get(job["id"]), today):
                continue
            if time.time() - t0 > minutes * 60:
                return finish(True)
            years = [n for n in need if YEARP.fullmatch(n)]
            if need and len(years) == len(need) == 1:
                res = run_years(job, years[0], today, get=get, log=log)
            elif need:
                state[job["id"]] = {"상태": "조건 필요", "필요한 변수": need, "수집일": today.isoformat(), "이름": job["name"]}
                # 2026-12-19: MobileOS 를 채운 뒤 '조건 필요'로 바뀐 관광공사 기능 6개는 옛 오류 봉투 폴더가 그대로 남아
                # 자료처럼 보였다(부르지 않으니 위 실패 갈래의 지우기를 못 탐) → 여기서도 지운다
                if drop_junk(os.path.join(out, job["id"])):
                    log(f"{job['id']}: 예전에 오류 봉투를 자료로 저장한 폴더를 지움(조건 필요)")
                continue
            else:
                res = ca.run_job(job, get=get, log=log)
            err = error_only(res.get("rows"))
            if err:
                res = {"상태": "실패", "rows": [], "비고": err}
                if drop_junk(os.path.join(out, job["id"])):
                    log(f"{job['id']}: 예전에 오류 봉투를 자료로 저장한 폴더를 지움")
            if res.get("상태") in ("성공", "일부") and res.get("rows"):
                ca.save(job, res, root=out, today=today.isoformat())
                apply_license(os.path.join(out, job["id"]), lic.get(pk, ""))
            state[job["id"]] = {"상태": res.get("상태"), "건수": len(res.get("rows", []) or []), "수집일": today.isoformat(),
                                "이름": job["name"], "비고": str(res.get("비고", ""))[:200]}
            if res.get("상태") == "실패":
                state[job["id"]]["원인"] = cause(res.get("비고"))
            done += 1
            log(f"{job['id']} {res.get('상태')} {len(res.get('rows', []) or [])}")
            save()
    return finish(False)


def summarize(state, items, out, today, stopped):
    count = {}
    for v in state.values():
        count[v.get("상태")] = count.get(v.get("상태"), 0) + 1
    ok = {k.split("-")[0] for k, v in state.items() if v.get("상태") in ("성공", "일부")}
    causes, gaps = {}, []
    for k, v in state.items():
        if v.get("상태") != "실패":
            continue
        c = "다른 기능으로 받음" if k.split("-")[0] in ok else (v.get("원인") or cause(v.get("비고")))
        causes[c] = causes.get(c, 0) + 1
        if c != "다른 기능으로 받음":
            gaps.append(f"{k} {c}")
    s = {"갱신": today.isoformat(), "대상 API": len(items), "기능별 상태": count, "실패 원인": causes, "못 받은 기능": sorted(gaps), "남음": stopped,
         "이용조건": ca.LICENSE, "설명": "공공데이터포털 문화 오픈API 자동 수집(collectors/dg_auto.py). 폴더 이름은 <pk>-<순번>-<기능>"}
    with open(os.path.join(out, "_summary.json"), "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    return s


def missing_specs(cat=CAT, specs=SPECS):
    return [str(x["pk"]) for x in load_catalog(cat) if load_spec(x["pk"], specs) is None]


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--minutes", type=int, default=90)
    r.add_argument("--max-pages", type=int, default=50)
    r.add_argument("--only", default="")
    r.add_argument("--shard", default="", help="i/n — n개로 나눠 돌릴 때 i번째 몫(0부터)")
    sub.add_parser("missing-specs")
    sub.add_parser("merge")
    a = ap.parse_args(argv)
    if a.cmd == "missing-specs":
        print(",".join(missing_specs()))
        return 0
    if a.cmd == "merge":
        m = merge()
        print(json.dumps(m, ensure_ascii=False)[:500])
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(f"more={'true' if m['남음'] else 'false'}\n")
        return 0
    sh = tuple(int(x) for x in a.shard.split("/")) if a.shard else None
    s = run(only=[x for x in a.only.split(",") if x.strip()] or None, minutes=a.minutes, max_pages=a.max_pages, shard=sh)
    print(json.dumps(s, ensure_ascii=False))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"more={'true' if s['남음'] else 'false'}\n")
    if sh and s["남음"]:   # 나눠 돌릴 때: 남은 조각 표시(merge 작업이 보고 다음 실행을 부름)
        open(os.path.join(OUT, f"_more.shard{sh[0]}"), "w").write("1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
