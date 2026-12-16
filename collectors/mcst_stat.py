"""문화셈터(문화체육관광부 통계포털, stat.mcst.go.kr) 통계표 목록·통계보고서 목록·통계표 자료.

원천: 문화셈터 누리집이 화면을 그릴 때 부르는 공개 주소(로그인 없음)와 통계표 Open API.
- 통계표 목록: /portal/api/menu/sub/items?type=STBL&upMgmNo=<상위>  (분야 6개 → 조사 → 표, 2,800여 개)
- 통계보고서 목록: /portal/api/statReport/home/list?count=1000  (조사 보고서 340여 건, 제목·등록일)
- 통계표 자료: /portal/openapi/stats/getStatsInfo?statsType=01&statsMngNo=<표>&ctfcnVl=<인증값>
  인증값: Secrets MCST_STAT_KEY 가 있으면 그것을, 없으면 실행할 때마다 누리집의 발급 주소
  (POST /portal/openapi/accessKey/issue, 소속·사용목적만 넣음, 누리집 Open API 단추와 같은 방식)로 새로 받아 그 실행에서만 쓴다.
  키는 파일·기록 어디에도 남기지 않는다(오류 문구에서도 가림). 발급이 안 되면 목록만 받는다.
- 표 자료는 길게 편 표(년도·행·열·값)로 data/mcst/tables/<표>.csv.gz 에 둔다. 정렬용 칸은 버린다.
  저장소 크기를 지키려고 tables/ 가 MAX_MB 를 넘으면 그 실행은 자료 받기를 멈추고 meta 에 적는다.

지킬 것(CLAUDE.md):
- 원천 응답의 담당자 칸(등록자·수정자·변경 이력 등)은 남기지 않는다. 표 이름·분류·단위·주석만 둔다.
- 망 오류는 3번 다시 시도하고, 그래도 안 되면 그 건만 건너뛰고 기록한 뒤 계속한다.
- 자료는 시간 안에서 받을 만큼만 받고, 남으면 _resume.json 을 남겨 다음 실행이 잇는다.
- 실패한 표는 _failed.json 에 적고 맨 뒤로 미룬다(7일 지나야 다시 시도).

- MDSS(조사 원자료 서비스) 목록·항목정의(코드북):
  /portal/api/mdss/selectMdssFileList?anlClsId=<번호> 로 조사·연도·제공 파일을 찾고(번호 1~MDSS_MAX),
  Open API getArtclList(statsId=번호, statsYr=연도)로 문항·변수명·보기 코드를 받는다 → data/mcst/mdss/.
  응답자 단위 원자료(데이터 파일)는 정식 요청(이용약관 동의)이 필요해 여기서는 받지 않는다. 받는 일은 mdss-files 워크플로가
  정식 요청서로 해서 비공개 culture-research mdss/ 에 둔다(2026-12-01).

사용: python3 collectors/mcst_stat.py run [--minutes 40] [--no-data] [--no-mdss]
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcst_mdss_files as MF  # noqa: E402  (2026-12-16 서비스 목록 판정)

BASE = "https://stat.mcst.go.kr"
SRC = "https://stat.mcst.go.kr/portal/main"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "mcst")
LICENSE = "문화체육관광부 문화셈터 공개 통계(출처 표시: 문화체육관광부 문화셈터). 개별 통계는 작성기관의 이용 조건을 따름"
# 통계 목록 맨 위 분야(누리집 메뉴 기준). 처음 보는 분야가 생기면 meta 의 '분야' 에 드러난다.
TOPS = {"STBL-1014250": "문화", "STBL-1030638": "예술", "STBL-1014252": "콘텐츠",
        "STBL-1014253": "관광", "STBL-1014255": "체육", "STBL-1030639": "종합"}
# 정책 근거에 먼저 쓰는 표부터 받는다(이름에 이 낱말이 든 조사·표가 앞).
FIRST = re.compile(r"도서관|독서|지역문화|문화예술활동|문화예술교육|여가|문화기반|박물관|미술관|공연")
# 원천 칸 중 사람을 가리키는 것: 남기지 않는다.
PERSON = re.compile(r"Nm$|NmString$|userMgm|chgHis|fstReg|lstChn|userName", re.I)
ORG = "부천시립상동도서관"
PURPOSE = "문화정책 근거 통계 수집(공공 통계 원자료 정리)"
MAX_MB = 450
SORT = re.compile(r"_SORT$|^SORT_ORD$", re.I)
KEEP_INFO = {"tblMgmNo": "관리번호", "tblKorNm": "표이름", "upPath": "분류경로", "svyMgmNm": "조사",
             "tblKndNm": "통계종류", "tblTypeNm": "작성유형", "cmmtDesc": "주석"}


def http_get(u, timeout=45):
    req = urllib.request.Request(u, headers={"User-Agent": "gov-lib-data (public stats collector)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_json(get, u, key="", tries=3, wait=2):
    last = ""
    for i in range(tries):
        try:
            return json.loads(get(u))
        except Exception as e:  # noqa: BLE001
            last = str(e)
            if key:
                last = last.replace(key, "***")
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def issue_key(post, tries=3, wait=2):
    """누리집 Open API 단추와 같은 발급 주소로 인증값을 받는다. 실패하면 빈 문자열."""
    for i in range(tries):
        try:
            raw = post(f"{BASE}/portal/openapi/accessKey/issue",
                       json.dumps({"organization": ORG, "purpose": PURPOSE}).encode("utf-8"))
            k = raw.decode("utf-8", "replace").strip().strip('"')
            if re.fullmatch(r"[A-Za-z0-9]{8,64}", k):
                return k
        except Exception:  # noqa: BLE001
            pass
        time.sleep(wait * (i + 1))
    return ""


def http_post(u, body, timeout=60):
    req = urllib.request.Request(u, data=body, headers={"User-Agent": "gov-lib-data (public stats collector)",
                                                         "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def children(get, up, wait=2):
    d = get_json(get, f"{BASE}/portal/api/menu/sub/items?type=STBL&upMgmNo={up}", wait=wait)
    return d.get("data") or []


def walk(get, log=print, wait=2, max_nodes=20000):
    """분야 → 조사 → 표를 넓이 우선으로 돈다. 한 가지에서 오류가 나면 그 가지만 건너뛴다."""
    tables, skipped = [], []
    q = [(m, [t]) for m, t in TOPS.items()]
    seen = 0
    while q and seen < max_nodes:
        up, path = q.pop(0)
        try:
            ch = children(get, up, wait=wait)
        except Exception as e:  # noqa: BLE001
            skipped.append({"상위": up, "경로": ">".join(path), "오류": str(e)[:200]})
            log(f"  건너뜀 {'>'.join(path)}: {str(e)[:80]}")
            continue
        for c in ch:
            seen += 1
            title = (c.get("title") or "").strip()
            if c.get("lowerLevelYn") == "Y":
                q.append((c["mgmNo"], path + [title]))
            else:
                tables.append({"관리번호": c["mgmNo"], "표이름": title, "분야": path[0],
                               "조사": path[1] if len(path) > 1 else "", "분류경로": ">".join(path),
                               "KOSIS연계": c.get("kosisYn") or ""})
    return tables, skipped


def reports(get, wait=2):
    d = get_json(get, f"{BASE}/portal/api/statReport/home/list?count=1000", wait=wait)
    rows = d if isinstance(d, list) else (d.get("data") or [])
    return [{"보고서ID": r.get("reportId", ""), "제목": (r.get("title") or "").strip(),
             "등록일": r.get("createDate", ""), "첨부ID": r.get("attachmentId", "")} for r in rows]


def table_rows(d):
    """getStatsInfo 응답(rspnsResult.rspnsData[].artcVlList)을 년도·행·열·값 줄로 편다."""
    out = []
    data = ((d or {}).get("rspnsResult") or {}).get("rspnsData") or []
    for t in data if isinstance(data, list) else []:
        for r in t.get("artcVlList") or []:
            row = {k: v for k, v in r.items() if not SORT.search(str(k)) and not isinstance(v, (dict, list))
                   and not PERSON.search(str(k))}
            if "artcDataVl" in row:
                row["값"] = row.pop("artcDataVl")
            out.append(row)
    return out or flatten(d)


def flatten(d):
    """Open API 응답에서 줄(사전) 목록을 찾아 낸다. 모양을 모를 때도 가장 긴 사전 목록을 고른다."""
    best = []

    def visit(x):
        nonlocal best
        if isinstance(x, list):
            if x and all(isinstance(i, dict) for i in x) and len(x) > len(best):
                best = x
            for i in x:
                visit(i)
        elif isinstance(x, dict):
            for v in x.values():
                visit(v)
    visit(d)
    return [{k: v for k, v in r.items() if not isinstance(v, (dict, list)) and not PERSON.search(str(k))} for r in best]


def api_error(d):
    if isinstance(d, dict):
        rr = d.get("rspnsResult")
        if isinstance(rr, dict) and str(rr.get("rspnsCd", "0")) not in ("0", "00"):
            return str(rr.get("rspnsMsg") or rr.get("rspnsCd"))
        for k in ("err", "error", "resultCode", "code", "errorCode"):
            v = d.get(k)
            if v and str(v) not in ("NORMAL_SERVICE", "00", "0", "200", "SUCCESS"):
                return str(d.get("errMsg") or d.get("message") or v)
    return ""


def write_csv(p, rows, cols=None):
    cols = cols or sorted({k for r in rows for k in r})
    opener = (lambda: gzip.open(p, "wt", encoding="utf-8-sig", newline="")) if p.endswith(".gz") else \
        (lambda: open(p, "w", encoding="utf-8-sig", newline=""))
    with opener() as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def order(tables, failed, today):
    def k(t):
        f = failed.get(t["관리번호"])
        late = 1 if f else 0
        return (late, 0 if FIRST.search(t["조사"] + t["표이름"]) else 1, t["관리번호"])
    out = []
    for t in sorted(tables, key=k):
        f = failed.get(t["관리번호"])
        if f and (today - dt.date.fromisoformat(f["날짜"])).days < 7:
            continue
        out.append(t)
    return out


MDSS_MAX = 600
UPLOAD = re.compile(r"(_\d{10,})?\.upload$")


def mdss_catalog(get, log=print, wait=1, max_id=MDSS_MAX, deadline=None, done_ids=()):
    rows, skipped = [], []
    for i in range(1, max_id + 1):
        if str(i) in done_ids:
            continue
        if deadline and time.time() > deadline:
            skipped.append({"번호": i, "오류": "시간 다 됨(다음 실행에서 이어서)"})
            break
        try:
            d = get_json(get, f"{BASE}/portal/api/mdss/selectMdssFileList?anlClsId={i}", wait=wait)
        except Exception as e:  # noqa: BLE001
            skipped.append({"번호": i, "오류": str(e)[:120]})
            continue
        for f in d.get("data") or []:
            name = UPLOAD.sub("", (f.get("fileNm") or "").strip())
            rows.append({"번호": str(i), "연도": f.get("creTme") or "", "파일종류": f.get("cdNm") or "",
                         "파일이름": name, "크기": f.get("fileSize") or "", "형식코드": f.get("fileType") or ""})
    return rows, skipped


def survey_name(fname):
    n = re.sub(r"^(항목정의서|원시자료|데이터)_", "", fname)
    n = re.split(r"_(?:\d{4}|항목정의서|데이터)", n)[0]
    return re.sub(r"\.(txt|xlsx?|zip|csv)$", "", n)


def codebook(get, key, sid, yr, wait=1):
    u = f"{BASE}/portal/openapi/mdss/getArtclList?" + urllib.parse.urlencode({"statsId": sid, "statsYr": yr, "ctfcnVl": key})
    d = get_json(get, u, key=key, wait=wait)
    err = api_error(d)
    if err:
        raise RuntimeError(err)
    data = ((d or {}).get("rspnsResult") or {}).get("rspnsData") or []
    return [{"문항ID": r.get("artcId", ""), "문항": r.get("artcNm", ""), "변수명": r.get("vrblNm", ""),
             "코드값": r.get("cdVl", ""), "코드명": r.get("cdNm", "")} for r in data if isinstance(r, dict)]


def run_mdss(get, key, out, log=print, today=None, wait=1, max_id=MDSS_MAX, minutes=10):
    today = today or dt.date.today()
    md = os.path.join(out, "mdss")
    os.makedirs(os.path.join(md, "codebook"), exist_ok=True)
    deadline = time.time() + minutes * 60
    fp = os.path.join(md, "files.csv")
    old = list(csv.DictReader(open(fp, encoding="utf-8-sig"))) if os.path.exists(fp) else []
    mp = os.path.join(md, "_listed.json")
    listed = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    if listed.get("날짜") and (today - dt.date.fromisoformat(listed["날짜"])).days >= 30:
        listed, old = {}, []
    done_ids = set(listed.get("번호", []))
    new, skipped = mdss_catalog(get, log=log, wait=wait, max_id=max_id, deadline=deadline, done_ids=done_ids)
    last = max([int(x["번호"]) for x in skipped if "시간" in x.get("오류", "")] or [max_id + 1])
    done_ids |= {str(i) for i in range(1, last) if str(i) not in {str(x["번호"]) for x in skipped}}
    json.dump({"날짜": listed.get("날짜") or today.isoformat(), "번호": sorted(done_ids, key=int)}, open(mp, "w", encoding="utf-8"))
    rows = old + new
    # 2026-12-16 문화셈터 운영사 회신·사용자 결정: 마이크로데이터 서비스 목록(catalog/mdss_allow.json) 밖은
    # 문항 정의·파일 목록도 두지 않는다(받은 코드북도 지움). 판정은 mdss-files 와 같은 함수
    allow = MF.load_allow()
    ok_set = {(r["번호"], r["연도"]) for r in rows if MF.allowed(r["파일이름"], r["연도"], allow)}
    gone = sorted({f"{r['번호']}_{r['연도']}" for r in rows if (r["번호"], r["연도"]) not in ok_set})
    rows = [r for r in rows if (r["번호"], r["연도"]) in ok_set]
    for g in gone:
        cp = os.path.join(md, "codebook", f"{g}.csv.gz")
        if os.path.exists(cp):
            os.remove(cp)
    sets = {}
    for r in rows:
        k = (r["번호"], r["연도"])
        s = sets.setdefault(k, {"번호": r["번호"], "연도": r["연도"], "조사": "", "제공파일": [], "원자료크기": ""})
        s["제공파일"].append(r["파일종류"])
        if not s["조사"] or r["형식코드"] == "01":
            s["조사"] = survey_name(r["파일이름"])
        if r["형식코드"] in ("02", "06", "07"):
            s["원자료크기"] = r["크기"]
    got, fail = 0, []
    for (sid, yr), s in sorted(sets.items(), key=lambda kv: (0 if FIRST.search(kv[1]["조사"]) else 1, kv[0])):
        s["제공파일"] = " · ".join(dict.fromkeys(s["제공파일"]))
        p = os.path.join(md, "codebook", f"{sid}_{yr}.csv.gz")
        if os.path.exists(p):
            s["코드북"] = "있음"
            continue
        if not key or time.time() > deadline:
            s["코드북"] = ""
            continue
        try:
            cb = codebook(get, key, sid, yr, wait=wait)
            if cb:
                write_csv(p, cb, ["문항ID", "문항", "변수명", "코드값", "코드명"])
                s["코드북"] = "있음"
                got += 1
            else:
                s["코드북"] = "비어 있음"
        except Exception as e:  # noqa: BLE001
            s["코드북"] = "실패"
            fail.append(f"{sid}_{yr}: {str(e).replace(key, '***')[:100]}")
    lst = list(sets.values())
    if rows or gone:
        write_csv(os.path.join(md, "files.csv"), rows, ["번호", "연도", "파일종류", "파일이름", "크기", "형식코드"])
        write_csv(os.path.join(md, "catalog.csv"), lst, ["번호", "연도", "조사", "제공파일", "원자료크기", "코드북"])
    return {"조사연도": len(lst), "파일": len(rows), "코드북새로": got, "코드북실패": fail[:30],
            "코드북누적": sum(1 for x in lst if x.get("코드북") == "있음"), "건너뜀": skipped[:30],
            "목록 밖이라 뺌(번호_연도)": gone,
            "원자료": "이 수집은 목록만. 원자료 파일은 mdss-files 워크플로가 정식 요청으로 받아 비공개 culture-research mdss/ 에 둠"}


def dir_mb(d):
    return sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d)) / 1e6 if os.path.isdir(d) else 0


def fetch_data(get, key, tables, out, minutes, log=print, today=None, wait=2, max_mb=MAX_MB, workers=3):
    today = today or dt.date.today()
    dd = os.path.join(out, "tables")
    os.makedirs(dd, exist_ok=True)
    fp = os.path.join(out, "_failed.json")
    failed = json.load(open(fp, encoding="utf-8")) if os.path.exists(fp) else {}
    sp = os.path.join(out, "_state.json")
    state = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    t0, got, fails, left, full = time.time(), 0, 0, 0, False
    size = dir_mb(dd)
    todo = [t for t in order(tables, failed, today)
            if not (t["관리번호"] in state and (today - dt.date.fromisoformat(state[t["관리번호"]])).days < 30)]

    def one(t):
        tid = t["관리번호"]
        u = f"{BASE}/portal/openapi/stats/getStatsInfo?" + urllib.parse.urlencode(
            {"statsType": "01", "statsMngNo": tid, "ctfcnVl": key})
        d = get_json(get, u, key=key, wait=wait)
        err = api_error(d)
        if err:
            raise RuntimeError(err)
        return tid, table_rows(d)

    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        pending = {}
        it = iter(todo)
        while True:
            while len(pending) < workers and not full and time.time() - t0 < minutes * 60:
                t = next(it, None)
                if t is None:
                    break
                pending[ex.submit(one, t)] = t
            if not pending:
                break
            done_, _ = cf.wait(pending, return_when=cf.FIRST_COMPLETED)
            for fu in done_:
                t = pending.pop(fu)
                tid = t["관리번호"]
                try:
                    _, rows = fu.result()
                    if rows:
                        fp_ = os.path.join(dd, f"{tid}.csv.gz")
                        cols = ["년도"] + sorted(k for k in {k for r in rows for k in r} if k not in ("년도", "값")) + ["값"]
                        write_csv(fp_, rows, [c for c in cols if any(c in r for r in rows)])
                        size += os.path.getsize(fp_) / 1e6
                        if size > max_mb:
                            full = True
                            log(f"  tables/ 가 {max_mb}MB 를 넘어 이번 실행은 자료 받기를 멈춤")
                    state[tid] = today.isoformat()
                    failed.pop(tid, None)
                    got += 1
                    if got % 50 == 0:   # 도중에 끊겨도 받은 만큼은 남게
                        json.dump(state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
                        log(f"  {got}개 받음({round(size, 1)}MB, {round((time.time() - t0) / 60)}분)")
                except Exception as e:  # noqa: BLE001
                    failed[tid] = {"날짜": today.isoformat(), "오류": str(e).replace(key, "***")[:200]}
                    fails += 1
                    log(f"  자료 건너뜀 {tid}: {failed[tid]['오류'][:80]}")
    left = len(todo) - got - fails
    json.dump(state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    json.dump(failed, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {"받음": got, "실패": fails, "남음": 0 if full else left, "누적": len(state), "용량MB": round(size, 1),
            "용량초과": full}


def run(out=OUT, get=http_get, key=None, minutes=40, data=True, log=print, today=None, wait=2, post=http_post,
        mdss=True, mdss_max=MDSS_MAX):
    t_start = time.time()
    key = os.environ.get("MCST_STAT_KEY", "") if key is None else key
    how = "Secrets" if key else ""
    if (data or mdss) and not key and post is not None:
        key = issue_key(post, wait=wait)
        how = "실행 때 발급" if key else ""
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    meta = {"원천": "문화체육관광부 문화셈터", "원천주소": SRC, "수집일": today.isoformat(), "이용조건": LICENSE,
            "주소": {"통계표목록": f"{BASE}/portal/api/menu/sub/items?type=STBL&upMgmNo=<상위>",
                   "보고서목록": f"{BASE}/portal/api/statReport/home/list?count=1000",
                   "통계표자료": f"{BASE}/portal/openapi/stats/getStatsInfo?statsType=01&statsMngNo=<표>&ctfcnVl=<인증값>"}}
    tp = os.path.join(out, "tables.csv")
    mp = os.path.join(out, "meta.json")
    prev = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    fresh = prev.get("목록일") and (today - dt.date.fromisoformat(prev["목록일"])).days < 30 and os.path.exists(tp)
    if fresh:   # 이어 달리기 때마다 9,500개 목록을 다시 돌지 않는다(30일 안이면 지난 목록을 씀)
        tables = list(csv.DictReader(open(tp, encoding="utf-8-sig")))
        skipped = prev.get("건너뛴가지", [])
        meta["목록일"] = prev["목록일"]
    else:
        tables, skipped = walk(get, log=log, wait=wait)
        meta["목록일"] = today.isoformat()
    if tables and not fresh:
        write_csv(os.path.join(out, "tables.csv"), tables,
                  ["관리번호", "표이름", "분야", "조사", "분류경로", "KOSIS연계"])
    meta["통계표"] = len(tables)
    meta["분야"] = {k: sum(1 for t in tables if t["분야"] == k) for k in TOPS.values()}
    meta["건너뛴가지"] = skipped
    try:
        rp = reports(get, wait=wait)
        write_csv(os.path.join(out, "reports.csv"), rp, ["보고서ID", "제목", "등록일", "첨부ID"])
        meta["통계보고서"] = len(rp)
    except Exception as e:  # noqa: BLE001
        meta["통계보고서"] = f"실패: {str(e)[:120]}"
        log(f"  보고서 목록 건너뜀: {str(e)[:80]}")
    rp_resume = os.path.join(out, "_resume.json")
    if data and key and tables:
        left_min = max(1.0, minutes - (time.time() - t_start) / 60 - (8 if mdss else 0))   # 목록 도는 시간까지 한 예산으로
        r = fetch_data(get, key, tables, out, left_min, log=log, today=today, wait=wait)
        meta["통계표자료"] = r
        meta["인증값"] = how
        if r["남음"]:
            json.dump({"남음": r["남음"], "날짜": today.isoformat()}, open(rp_resume, "w", encoding="utf-8"), ensure_ascii=False)
        elif os.path.exists(rp_resume):
            os.remove(rp_resume)
        meta["상태"] = "일부" if r["남음"] or r["실패"] else "완료"
    else:
        meta["통계표자료"] = "인증값 없음(발급 실패) — 목록만 받음" if not key else "건너뜀"
        meta["상태"] = "일부"
        if os.path.exists(rp_resume):
            os.remove(rp_resume)
    if mdss:
        try:
            meta["MDSS"] = run_mdss(get, key, out, log=log, today=today, wait=wait, max_id=mdss_max,
                                    minutes=max(2.0, minutes - (time.time() - t_start) / 60))
        except Exception as e:  # noqa: BLE001
            meta["MDSS"] = f"실패: {str(e)[:120]}"
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"문화셈터: 통계표 {len(tables)}개, 보고서 {meta['통계보고서']}, 자료 {meta['통계표자료']}")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--no-data", action="store_true")
    ap.add_argument("--no-mdss", action="store_true")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    run(out=a.out, minutes=a.minutes, data=not a.no_data, mdss=not a.no_mdss)


if __name__ == "__main__":
    main()
