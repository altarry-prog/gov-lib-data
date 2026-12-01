"""문화셈터(문화체육관광부 통계포털, stat.mcst.go.kr) 통계표 목록·통계보고서 목록·통계표 자료.

원천: 문화셈터 누리집이 화면을 그릴 때 부르는 공개 주소(로그인 없음)와 통계표 Open API.
- 통계표 목록: /portal/api/menu/sub/items?type=STBL&upMgmNo=<상위>  (분야 6개 → 조사 → 표, 2,800여 개)
- 통계보고서 목록: /portal/api/statReport/home/list?count=1000  (조사 보고서 340여 건, 제목·등록일)
- 통계표 자료: /portal/openapi/stats/getStatsInfo?statsType=01&statsMngNo=<표>&ctfcnVl=<인증값>
  인증값은 문화셈터 '자료 공유 > Open API'에서 사람이 발급해 Actions Secrets MCST_STAT_KEY 에 넣는다.
  키가 없으면 목록만 받고 자료는 건너뛴다(실패로 치지 않음).

지킬 것(CLAUDE.md):
- 원천 응답의 담당자 칸(등록자·수정자·변경 이력 등)은 남기지 않는다. 표 이름·분류·단위·주석만 둔다.
- 망 오류는 3번 다시 시도하고, 그래도 안 되면 그 건만 건너뛰고 기록한 뒤 계속한다.
- 자료는 시간 안에서 받을 만큼만 받고, 남으면 _resume.json 을 남겨 다음 실행이 잇는다.
- 실패한 표는 _failed.json 에 적고 맨 뒤로 미룬다(7일 지나야 다시 시도).

사용: python3 collectors/mcst_stat.py run [--minutes 40] [--no-data]
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import time
import urllib.parse
import urllib.request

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
KEEP_INFO = {"tblMgmNo": "관리번호", "tblKorNm": "표이름", "upPath": "분류경로", "svyMgmNm": "조사",
             "tblKndNm": "통계종류", "tblTypeNm": "작성유형", "cmmtDesc": "주석"}


def http_get(u, timeout=60):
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
        for k in ("err", "error", "resultCode", "code", "errorCode"):
            v = d.get(k)
            if v and str(v) not in ("NORMAL_SERVICE", "00", "0", "200", "SUCCESS"):
                return str(d.get("errMsg") or d.get("message") or v)
    return ""


def write_csv(p, rows, cols=None):
    cols = cols or sorted({k for r in rows for k in r})
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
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


def fetch_data(get, key, tables, out, minutes, log=print, today=None, wait=2):
    today = today or dt.date.today()
    dd = os.path.join(out, "tables")
    os.makedirs(dd, exist_ok=True)
    fp = os.path.join(out, "_failed.json")
    failed = json.load(open(fp, encoding="utf-8")) if os.path.exists(fp) else {}
    sp = os.path.join(out, "_state.json")
    state = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    t0, got, fails, left = time.time(), 0, 0, 0
    for t in order(tables, failed, today):
        tid = t["관리번호"]
        if tid in state and (today - dt.date.fromisoformat(state[tid])).days < 30:
            continue
        if time.time() - t0 > minutes * 60:
            left += 1
            continue
        u = f"{BASE}/portal/openapi/stats/getStatsInfo?" + urllib.parse.urlencode(
            {"statsType": "01", "statsMngNo": tid, "ctfcnVl": key})
        try:
            d = get_json(get, u, key=key, wait=wait)
            err = api_error(d)
            if err:
                raise RuntimeError(err)
            rows = flatten(d)
            if rows:
                write_csv(os.path.join(dd, f"{tid}.csv"), rows)
            state[tid] = today.isoformat()
            failed.pop(tid, None)
            got += 1
        except Exception as e:  # noqa: BLE001
            failed[tid] = {"날짜": today.isoformat(), "오류": str(e).replace(key, "***")[:200]}
            fails += 1
            log(f"  자료 건너뜀 {tid}: {failed[tid]['오류'][:80]}")
    json.dump(state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    json.dump(failed, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {"받음": got, "실패": fails, "남음": left, "누적": len(state)}


def run(out=OUT, get=http_get, key=None, minutes=40, data=True, log=print, today=None, wait=2):
    key = os.environ.get("MCST_STAT_KEY", "") if key is None else key
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    meta = {"원천": "문화체육관광부 문화셈터", "원천주소": SRC, "수집일": today.isoformat(), "이용조건": LICENSE,
            "주소": {"통계표목록": f"{BASE}/portal/api/menu/sub/items?type=STBL&upMgmNo=<상위>",
                   "보고서목록": f"{BASE}/portal/api/statReport/home/list?count=1000",
                   "통계표자료": f"{BASE}/portal/openapi/stats/getStatsInfo?statsType=01&statsMngNo=<표>&ctfcnVl=<인증값>"}}
    tables, skipped = walk(get, log=log, wait=wait)
    if tables:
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
        r = fetch_data(get, key, tables, out, minutes, log=log, today=today, wait=wait)
        meta["통계표자료"] = r
        if r["남음"]:
            json.dump({"남음": r["남음"], "날짜": today.isoformat()}, open(rp_resume, "w", encoding="utf-8"), ensure_ascii=False)
        elif os.path.exists(rp_resume):
            os.remove(rp_resume)
        meta["상태"] = "일부" if r["남음"] or r["실패"] else "완료"
    else:
        meta["통계표자료"] = "인증값(MCST_STAT_KEY) 없음 — 목록만 받음" if not key else "건너뜀"
        meta["상태"] = "일부"
        if os.path.exists(rp_resume):
            os.remove(rp_resume)
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"문화셈터: 통계표 {len(tables)}개, 보고서 {meta['통계보고서']}, 자료 {meta['통계표자료']}")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--no-data", action="store_true")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    run(out=a.out, minutes=a.minutes, data=not a.no_data)


if __name__ == "__main__":
    main()
