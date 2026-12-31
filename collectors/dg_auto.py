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
import csv
import datetime as dt
import json
import os
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402
import personal  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "dg_apis.json")
SPECS = os.path.join(ROOT, "catalog", "specs")
OUT = os.path.join(ROOT, "data", "dg")
LICENSES = os.path.join(ROOT, "catalog", "license_portal.json")   # 2026-12-07 H27: collectors/license_check.py 가 포털 화면에서 읽은 이용허락범위
RETRY = os.path.join(ROOT, "catalog", "dg_retry.json")   # 2026-12-23: 한 번 다시 받을 기능(첫 쪽만 받은 것 등)
PRIVATE = os.path.join(ROOT, "catalog", "private_move.json")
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
        gone = [x for x in ("list.csv", "list.csv.gz", "by_sigungu.csv", "latest.csv.gz") if os.path.exists(os.path.join(folder, x))]
        for x in gone:
            os.remove(os.path.join(folder, x))
        meta.update({"정리본": "공개 안 함", "정리본 안 둔 이유": "이용조건이 변경금지(공공누리 3·4유형)라 목록·시군구 집계를 공개하지 않음. 원천에서 직접 받아 쓴다"})
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return bool(gone)
KEY = "DATA_GO_KR_KEY"
REFRESH_DAYS = 30
PAGES = 50   # 한 기능에서 받는 쪽 수의 기본 한도(한 쪽 1,000줄)

KEYP = {"servicekey", "service_key", "authkey", "apikey"}
PAGING = [("pageNo", "numOfRows"), ("page", "perPage"), ("pageIndex", "pageUnit"), ("page_no", "num_of_rows"), ("startPage", "pageSize"),
          # 2026-12-23: 명세에 적힌 이름이 여기 없으면 pageNo·numOfRows 를 보내 첫 쪽만 받았다(계룡·보령·괴산·충주 등)
          ("currentPage", "perPage"), ("pageIndex", "perPage"), ("pageno", "displaylines")]
# 보령·괴산·충주는 이름과 뜻이 거꾸로다: pageIndex 가 '한 페이지 결과 수', firstIndex 가 '페이지 번호'. 명세 설명이 그렇게 적힌 때만 쓴다
SIZE_DESC = re.compile(r"(?:한\s*)?페이지\s*(?:당|결과)|결과\s*수|표출")
ZERO_BASE = re.compile(r"기본\s*(?:값)?\s*:?\s*0")
TYPEP = {"resulttype": "json", "_type": "json", "type": "json", "returntype": "json", "datatype": "JSON", "responsetype": "json"}
# 2026-12-18: 한국관광공사(B551011·visitkorea) 기능은 MobileOS·MobileApp 이 필수인데 스웨거 경로엔 요청 변수가 비어 있어
# 넣지 않고 불렀다 → 12개 기능이 오류 봉투(NO_MANDATORY_REQUEST_PARAMETERS_ERROR1(MobileOS)) 50줄을 '일부'로 저장(12-05부터)
MOBILE = {"mobileos": ("MobileOS", "ETC"), "mobileapp": ("MobileApp", "govlibdata")}
MOBILE_HOST = re.compile(r"(?i)/B551011/|visitkorea\.or\.kr")
ERR_KEYS = ca.ENVELOPE | ca.ERROR_KEYS   # 이 칸뿐이면 자료가 아니다(2026-12-23 넓힘: DATABASE ERROR·인증실패도 1건으로 세던 것)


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
    hints = page_hints(spec, ops)   # 요청 변수가 빈 기능의 쪽 변수(빌려 오기 전에 본다)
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
        hints = page_hints(spec, ops)
    for o in ops:
        if not o["req"] and o["url"] in hints:
            o["page"] = hints[o["url"]]
    return ops


def find_page(fields):
    """[(이름, 설명)] 에서 쪽 번호·쪽 크기 변수. (쪽 번호, 쪽 크기, 첫 쪽 번호) 또는 None. 이름은 명세에 적힌 대소문자 그대로."""
    low = {}
    for n, d in fields:
        low.setdefault(str(n).lower(), (str(n), str(d or "")))
    pairs = [(a, b) for a, b in PAGING if a.lower() in low and b.lower() in low]
    if not pairs and "pageindex" in low and "firstindex" in low and SIZE_DESC.search(low["pageindex"][1]):
        pairs = [("firstIndex", "pageIndex")]
    if not pairs:
        return None
    (a, d), (b, _) = low[pairs[0][0].lower()], low[pairs[0][1].lower()]
    return a, b, 0 if ZERO_BASE.search(d) else 1


def table_fields(spec):
    """화면 '표' 중 요청 변수 표(인증키 줄이 있는 표)의 [(영문 이름, 설명)]. 2026-12-23: 화면에 표만 있는 API 가 많은데 읽지 않았다."""
    for t in spec.get("표", []) or []:
        head = t.get("머리") or []
        if "항목명(영문)" not in head:
            continue
        i = head.index("항목명(영문)")
        rows = [r for r in t.get("줄") or [] if len(r) == len(head) and r[i]]
        if any(r[i].lower() in KEYP for r in rows):
            return [(r[i], r[0] + " " + r[-1]) for r in rows]
    return []


def page_hints(spec, ops):
    """요청 변수가 비어 있는 기능의 쪽 변수를 명세의 다른 곳에서 찾는다: {주소: (쪽 번호, 쪽 크기, 첫 쪽)}.
    1) 화면의 요청 변수 표  2) 같은 API 다른 기능의 요청 변수 — 이 기능의 응답 항목에도 그 이름이 있을 때만(근거 없이 옮기지 않는다)."""
    out = {}
    table = find_page(table_fields(spec))
    near = [x for x in (find_page([(r.get("이름"), r.get("설명")) for r in o["req"] if r.get("이름")]) for o in ops) if x]
    answers = {}
    for m in spec.get("명세", []) or []:
        for p in m.get("경로", []) or []:
            answers[_url(m.get("주소")) + "/" + str(p.get("경로", "")).lstrip("/")] = {str(r.get("이름")) for r in p.get("응답", []) or []}
    for o in ops:
        if o["req"]:
            continue
        hit = next((x for x in near if {x[0], x[1]} <= answers.get(o["url"], set())), None) or table
        if hit:
            out[o["url"]] = hit
    return out


def plan(op):
    """요청 변수를 보고 쪽 넘김·형식 변수를 정한다. 못 채우는 필수 변수가 있으면 그 이름들을 돌려준다."""
    names = [str(r.get("이름", "")).strip() for r in op["req"] if r.get("이름")]
    low = {n.lower(): n for n in names}
    found = find_page([(r.get("이름"), r.get("설명")) for r in op["req"] if r.get("이름")]) or op.get("page") or ("pageNo", "numOfRows", 1)
    page = (found[0], found[1], 1000)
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
    return {"params": params, "page": page, "page_base": found[2], "keyparam": keyparam}, need


def slug(text):
    s = re.sub(r"[^0-9A-Za-z가-힣]+", "-", str(text)).strip("-")
    return s[:40] or "op"


def job_for(item, op, i, setup, max_pages):
    pk = str(item["pk"])
    return {"id": f"{pk}-{i + 1}-{slug(op['url'].rsplit('/', 1)[-1])}", "name": f"{item.get('이름') or pk} · {op['name']}"[:120],
            "kind": "facility", "key": KEY, "url": op["url"], "params": setup["params"], "page": setup["page"], "page_base": setup.get("page_base", 1),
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
            if ca.STUCK in str(r.get("비고")):
                notes.append(f"{y}: {ca.STUCK}")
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
    sweep(state, out, (today or dt.date.today()).isoformat())
    save_state(state, out)
    more = False
    for fn in os.listdir(out):
        if re.fullmatch(r"_state\.shard\d+\.json", fn):
            os.remove(os.path.join(out, fn))
        if re.fullmatch(r"_more\.shard\d+", fn):
            more = True
            os.remove(os.path.join(out, fn))
    return summarize(state, load_catalog(cat), out, today or dt.date.today(), stopped=more)


# 2026-12-30: 네 조각 가운데 둘이 apis.data.go.kr 에 안 닿는 실행기에 걸려, 기능마다 6분씩 100분을 기다리며 37개를 '원천 서버 오류'로 적었다.
# 같은 시각 다른 두 조각은 모두 닿았다. 원천이 아니라 실행기 탓이므로 그만두고, 받아 둔 기능은 앞 상태로 되돌려 다음 실행(다른 실행기)이 받게 한다.
PORTAL = "https://apis.data.go.kr/"
STALLED = re.compile(r"timed out|timeout|Connection refused|unreachable", re.I)
STALL_STOP = 3   # 서로 다른 API 이만큼이 잇달아 안 닿고 그 실행에서 닿은 적도 없으면 그만둔다
STALL_KEEP = 3   # 되돌리기는 기능마다 이만큼까지. 넘으면 실패로 적는다(정말 닫힌 API 가 조각 앞을 계속 막지 않게)
FAIL_RETRY_DAYS = 3   # 2026-12-01: 실패한 기능은 며칠 뒤에만 다시(매번 시간 초과를 기다리며 앞을 막지 않게)


def error_only(rows):
    """원천이 자료 대신 오류 봉투(resultCode·resultMsg·errMsg …)만 돌려줬으면 그 오류 문구를, 아니면 None.
    2026-12-18: 이것을 자료 줄로 세어 '일부 50건'으로 저장했고, '일부'는 다시 받을 대상이라 실행마다 50쪽씩 헛돌았다.
    2026-12-23: errMsg·returnAuthMsg·resultMessage·totalCount 등도 봉투로 본다. 값이 모두 빈 줄도 자료가 아니다."""
    if not rows or not all(isinstance(r, dict) for r in rows):
        return None
    rows = [{k: v for k, v in r.items() if k != "기준연도"} for r in rows]
    if not all(r and ca.envelope_only(r) for r in rows):
        return None
    msg = ca.error_text(rows)
    return ("원천 오류: " + msg)[:200] if msg else "원천 오류(오류 봉투만, 문구 없음)"


def _meta(folder):
    try:
        with open(os.path.join(folder, "meta.json"), encoding="utf-8-sig") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def drop_junk(folder):
    """예전에 오류 봉투나 빈 줄을 자료로 저장한 폴더를 지운다. 진짜 자료가 한 줄이라도 있거나, 목록을 일부러 뺀 폴더는 건드리지 않는다."""
    lp = os.path.join(folder, "list.csv")
    if not os.path.exists(lp):
        return False
    with open(lp, encoding="utf-8-sig") as f:
        head = [h.strip().strip('"').lower() for h in f.readline().strip().split(",") if h.strip()]
    if head and not set(head) - {"기준연도"} <= ERR_KEYS:
        return False
    if head:
        rows = ca.load_rows(folder)
        if rows is None or (rows and error_only(rows) is None):
            return False
    else:   # 칸이 하나도 없는 목록({"item": ""} 한 줄을 1건으로 센 것)
        m = _meta(folder)
        if m.get("정리본") or m.get("비공개로 옮김") or int(m.get("받은건수") or 0) > 1 or {str(x).lower() for x in m.get("필드") or []} - ERR_KEYS:
            return False
    shutil.rmtree(folder)
    return True


HEADER_COLS = {"resultcode", "resultmsg", "resultmessage", "reseultcode", "pageno", "numofrows", "totalcount"}


def private_folders(path=PRIVATE):
    """비공개로 옮기기로 한 폴더 이름(옮기는 쪽이 다루므로 여기서 손대지 않는다)."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            return {x.rsplit("/", 1)[-1] for x in json.load(f).get("더 옮길 자료") or []}
    except (OSError, ValueError):
        return set()


def tidy(folder, today):
    """이미 저장한 목록에서 응답 머리글 줄(resultCode … 만 찬 줄)을 빼고 개인정보 규칙을 다시 댄다. 바꿨으면 뺀 줄 수, 아니면 None.
    2026-12-23: 104개 폴더에 머리글 512줄이 자료로 섞여 있었다. 다시 부르지 않고 고치며, 여러 번 돌려도 같다."""
    name = next((n for n in ("list.csv", "list.csv.gz") if os.path.exists(os.path.join(folder, n))), None)
    meta, sid = _meta(folder), os.path.basename(folder.rstrip("/"))
    if not name or not meta:
        return None
    opener = ca.gzip.open if name.endswith(".gz") else open
    lp = os.path.join(folder, name)
    with opener(lp, "rt", encoding="utf-8-sig", newline="") as f:
        head = next(csv.reader(f), [])
    if not ({h.lower() for h in head} & HEADER_COLS or personal.worth_reading("culture_api", sid, head) or any(not ca.keep_col(h, True) for h in head)):
        return None
    old = ca.load_rows(folder)
    if not old:
        return None
    rows = [r for r in old if not (ca.filled_keys(r) and ca.envelope_only(r))]
    gone = len(old) - len(rows)
    if not rows:   # 오류 봉투뿐인 폴더는 drop_junk 몫
        return None
    empty = {c for c in head if c.lower() in ca.ENVELOPE | ca.ERROR_KEYS and not any((r.get(c) or "").strip() for r in rows)} if gone else set()
    rows = [{k: v for k, v in r.items() if k not in empty and ca.keep_col(k, True)} for r in rows]
    rows, _, why = personal.apply("culture_api", sid, rows)
    if why:
        os.remove(lp)
        meta.update({"정리본": "공개 안 함", "정리본 안 둔 이유": f"{personal.WHY}({why})", "남긴칸": []})
    else:
        cols = [c for c in head if any(c in r for r in rows)]
        if not gone and cols == head and rows == old:
            return None
        with opener(lp, "wt", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        meta["남긴칸"] = cols
        meta["버린칸"] = sorted(set(meta.get("필드") or []) - set(cols) - empty)
    if gone:
        meta["필드"] = [x for x in meta.get("필드") or [] if x not in empty]
        for k in ("건수", "받은건수"):
            if isinstance(meta.get(k), int):
                meta[k] = max(0, meta[k] - gone)
        meta["머리글 줄 뺌"] = {"날짜": today, "줄": gone}
        less_blank(os.path.join(folder, "by_sigungu.csv"), gone, meta)
    with open(os.path.join(folder, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return gone


def less_blank(path, n, meta):
    """시군구 개수에서 지역이 빈 줄(머리글 줄이 여기 세어졌다)을 n 만큼 줄인다."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    out = []
    for r in rows:
        if len(r) == 3 and not r[0] and not r[1] and r[2].isdigit():
            left = int(r[2]) - n
            if left <= 0:
                meta["시군구수"] = max(0, int(meta.get("시군구수") or 1) - 1)
                continue
            r = ["", "", str(left)]
        out.append(r)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(out)


def sweep(state, out, today, mine=None, log=print):
    """저장된 폴더 정리: 오류만 든 폴더는 지우고 상태를 '실패'로, 머리글이 섞인 목록은 그 줄만 뺀다. 나눠 돌릴 때는 자기 몫(mine)만."""
    skip, n_junk, n_tidy = private_folders(), 0, 0
    for name in sorted(os.listdir(out)) if os.path.isdir(out) else []:
        folder = os.path.join(out, name)
        if not os.path.isdir(folder) or name in skip or (mine is not None and name.split("-")[0] not in mine):
            continue
        rec = state.get(name)
        if drop_junk(folder):
            n_junk += 1
            if rec and rec.get("상태") in ("성공", "일부"):
                rec.update({"상태": "실패", "건수": 0, "비고": "오류 답이나 빈 줄을 자료로 셌던 것(폴더 지움): " + str(rec.get("비고", ""))[:120], "원인": "빈 응답"})
            continue
        try:
            gone = tidy(folder, today)
        except (OSError, ValueError, csv.Error) as e:   # 한 폴더 때문에 전체가 멈추지 않게
            log(f"{name}: 정리 못 함 {type(e).__name__}")
            continue
        if gone is not None:
            n_tidy += 1
            if gone and rec and rec.get("상태") in ("성공", "일부") and isinstance(rec.get("건수"), int):
                rec["건수"] = max(0, rec["건수"] - gone)
    if n_junk or n_tidy:
        log(f"저장된 자료 정리: 오류만 든 폴더 {n_junk}개 지움, 머리글 줄·개인정보 칸 뺀 목록 {n_tidy}개")
    return n_junk, n_tidy


def cause(note):
    """실패 비고를 원인 갈래로. 원천 쪽 문제인지 우리가 고칠 것인지 나눈다."""
    n = str(note or "")
    if re.search(r"HTTP_ERROR|DATABASE.ERROR|HTTP Error 5\d\d|timed out|read operation|<!DOCTYPE|WRONG_APPROACH", n):
        return "원천 서버 오류"
    if re.search(r"SIGNUP_REQUIRED|ACCESS_DENIED|접근이 거절|SERVICE_KEY|인증\s?실패|인증이 실패|HTTP Error 40[13]", n):
        return "권한·신청"
    if re.search(r"INVALID_REQUEST|요청이 잘못|값이 없습니다|PARAMETER|HTTP Error 40[046]", n):
        return "요청 변수"
    if "빈 응답" in n:
        return "빈 응답"
    return "기타"


def load_retry(path=RETRY):
    """catalog/dg_retry.json → {기능: 묶음 이름}. 묶음마다 기능을 한 번씩만 다시 받는다(받으면 상태에 '다시' = 묶음 이름)."""
    try:
        with open(path, encoding="utf-8") as f:
            return {k: b["이름"] for b in json.load(f)["묶음"] for k in b["기능"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


# 원천이 더 주지 않아 '일부'인 것(끊긴 것이 아님)은 실행마다(6시간) 다시 부르지 않고 실패처럼 며칠 뒤에
SETTLED = re.compile(r"같은 쪽 반복|전체 건수보다 적음|앞선 것보다 적음")
CUT = re.compile(r"끊김|한도|건너뛴|원천 오류|해석 실패")
CAPPED = re.compile(r"^페이지 한도 (\d+)쪽 도달")


def capped(note, cap):
    """정해 둔 쪽 한도까지 다 받아 '일부'인가. 다시 불러도 같은 쪽만 온다. 그 뒤 catalog '쪽 한도'를 늘렸으면 아니다."""
    m = CAPPED.match(note)
    return bool(m and cap and int(m[1]) >= cap and not re.search(r"끊김|건너뛴", note))


def fresh(rec, today, again="", every=REFRESH_DAYS, cap=None):
    """아직 다시 받을 때가 아닌가. again: 이 기능을 한 번 다시 받으라는 묶음 이름. every: 다 받은 것을 며칠 뒤 다시 받나(catalog '다시 받는 날').
    cap: 지금 쪽 한도. 2027-01-01: 한도에서 잘린 둘(무형유산 사진·비디오물 등급분류)이 6시간마다 같은 50쪽을 다시 받다가,
    한 번 끊기면 '실패'로 적혀 받은 API 수가 오르내렸다 → 한도까지 받은 것은 다 받은 것처럼 쉰다"""
    if not rec or (again and rec.get("다시") != again):
        return False
    st, note = str(rec.get("상태", "")), str(rec.get("비고", ""))
    days = every if st.startswith("성공") or (st.startswith("일부") and capped(note, cap)) else FAIL_RETRY_DAYS if st == "실패" or (
        st.startswith("일부") and SETTLED.search(note) and not CUT.search(note)) else None
    if days is None:
        return False
    try:
        return (today - dt.date.fromisoformat(rec["수집일"])).days < days
    except Exception:  # noqa: BLE001
        return False


def put_back(state, streak):
    """안 닿는 실행기에서 '실패'로 적은 것 가운데 앞서 받아 둔 기능을 앞 상태로 되돌린다. 되돌린 수를 준다."""
    n = 0
    for key, _, before in streak:
        tried = int((before or {}).get("안 닿음") or 0) + 1
        if before and str(before.get("상태", "")).startswith(("성공", "일부")) and tried <= STALL_KEEP:
            state[key] = dict(before, **{"안 닿음": tried})
            n += 1
    return n


def run(only=None, minutes=90, max_pages=PAGES, out=OUT, specs=SPECS, cat=CAT, get=ca.http_get, log=print, today=None, shard=None, licenses=None, retry=None):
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
    sweep(state, out, today.isoformat(), mine, log)
    again = load_retry() if retry is None else retry
    t0, done = time.time(), 0
    reached, streak = False, []   # 이 실행기가 포털에 닿은 적이 있나, 잇달아 안 닿은 (기능, pk, 앞 상태)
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
            # 2026-12-30: 전북도청도서관 도서(150,873건)·외국인 공연추천(61,471건)이 50쪽 한도에서 잘려 실행마다 같은 5만 줄을 다시 받았다
            #   → 큰 것이 확인된 API 만 catalog 에 '쪽 한도'를 적는다. 줄이는 --max-pages(시험용)는 그대로 듣는다
            job = job_for(item, op, i, setup, int(item.get("쪽 한도") or max_pages) if max_pages >= PAGES else max_pages)
            batch = again.get(job["id"], "")
            if fresh(state.get(job["id"]), today, batch, int(item.get("다시 받는 날") or REFRESH_DAYS), job["max_pages"] if max_pages >= PAGES else None):
                continue
            if time.time() - t0 > minutes * 60:
                return finish(True)
            if not need and op["url"].startswith("http://") and (state.get(job["id"]) or {}).get("상태") == "조건 필요" and any(
                    o["url"].startswith("https://apis.data.go.kr/") and o["url"].rsplit("/", 1)[-1] == op["url"].rsplit("/", 1)[-1] for o in ops):
                need = ["(같은 기능을 apis.data.go.kr 로 받음)"]   # 2026-12-23: 쪽 변수를 알게 돼 부를 수 있게 됐지만, 같은 자료를 암호화 안 된 주소로 또 받지 않는다
            years = [n for n in need if YEARP.fullmatch(n)]
            if need and len(years) == len(need) == 1:
                res = run_years(job, years[0], today, get=get, log=log)
            elif need:
                state[job["id"]] = {"상태": "조건 필요", "필요한 변수": need, "수집일": today.isoformat(), "이름": job["name"]}
                if batch:
                    state[job["id"]]["다시"] = batch
                # 2026-12-19: MobileOS 를 채운 뒤 '조건 필요'로 바뀐 관광공사 기능 6개는 옛 오류 봉투 폴더가 그대로 남아
                # 자료처럼 보였다(부르지 않으니 위 실패 갈래의 지우기를 못 탐) → 여기서도 지운다
                if drop_junk(os.path.join(out, job["id"])):
                    log(f"{job['id']}: 예전에 오류 봉투를 자료로 저장한 폴더를 지움(조건 필요)")
                continue
            else:
                res = ca.run_job(job, get=get, log=log)
                if res.get("상태") == "실패" and job["page"][0] != "pageNo" and cause(res.get("비고")) in ("요청 변수", "빈 응답", "기타"):
                    # 2026-12-23: 새로 쓰는 쪽 변수는 한 쪽에 1,000 을 못 주는 원천이나 첫 쪽이 0인 원천(startPage)일 수 있어 한 번씩 더
                    for alt in [{"page": (*job["page"][:2], 100)}] + ([{"page_base": 1 - job["page_base"]}] if job["page"][0] == "startPage" else []):
                        r2 = ca.run_job(dict(job, **alt), get=get, log=log)
                        if r2.get("rows"):
                            res = r2
                            break
            err = error_only(res.get("rows"))
            if err:
                res = {"상태": "실패", "rows": [], "비고": err}
            folder = os.path.join(out, job["id"])
            if res.get("상태") == "실패" and drop_junk(folder):
                log(f"{job['id']}: 예전에 오류 봉투를 자료로 저장한 폴더를 지움")
            if batch and res.get("상태") == "성공":
                # 다시 받은 것이 앞선 것보다 적고 전체 건수로 확인도 안 되면 '일부'로 낮춰, save 가 앞선 정리본을 지키게 한다
                before, total = len(ca.load_rows(folder) or []), res.get("전체건수")
                if before > len(res.get("rows") or []) and not (total and len(res["rows"]) >= total):
                    res = dict(res, 상태="일부", 비고=(str(res.get("비고") or "") + f" / 앞선 것보다 적음({before}줄)").strip(" /"))
            if res.get("상태") in ("성공", "일부") and res.get("rows"):
                ca.save(job, res, root=out, today=today.isoformat())
                apply_license(folder, lic.get(pk, ""))
            before_rec = state.get(job["id"])
            state[job["id"]] = {"상태": res.get("상태"), "건수": len(res.get("rows", []) or []), "수집일": today.isoformat(),
                                "이름": job["name"], "비고": str(res.get("비고", ""))[:200]}
            if batch:
                state[job["id"]]["다시"] = batch
            if res.get("상태") == "실패":
                state[job["id"]]["원인"] = cause(res.get("비고"))
            done += 1
            log(f"{job['id']} {res.get('상태')} {len(res.get('rows', []) or [])}")
            if str(job["url"]).startswith(PORTAL):
                if res.get("상태") == "실패" and STALLED.search(str(res.get("비고"))):
                    streak.append((job["id"], pk, before_rec))
                else:
                    reached, streak = True, []
                if not reached and len({p for _, p, _ in streak}) >= STALL_STOP:
                    log(f"::warning::서로 다른 API {STALL_STOP}개가 잇달아 접속 시간 초과 — 이 실행기에서는 포털에 안 닿음. "
                        f"앞 상태로 되돌린 기능 {put_back(state, streak)}개, 나머지는 다음 실행")
                    return finish(False)   # '남음'으로 하면 포털이 정말 멈춘 날 끝없이 이어 달린다 → 6시간 뒤 예약에 맡긴다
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
    r.add_argument("--max-pages", type=int, default=PAGES)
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
