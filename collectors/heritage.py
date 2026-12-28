"""국가유산청 국가유산 목록·활용 행사 모으기(heritage). 인증키 없음.

원천: 국가유산청 Open API(공개 XML)
- 목록: https://www.khs.go.kr/cha/SearchKindOpenapiList.do  (시도 ccbaCtcd, 쪽 pageIndex, 쪽당 pageUnit)
- 행사: https://www.khs.go.kr/cha/openapi/selectEventListOpenapi.do (searchYear, searchMonth)
안내: https://www.khs.go.kr/html/HtmlPage.do?mn=NS_04_04_03&pg=%2Fpublicinfo%2Fpbinfo3_0201.jsp

저장(CLAUDE.md: 좌표·연락처·개인을 가리키는 칸은 저장하지 않음)
- data/heritage/list.csv : 이름·종목·지정번호·시도·시군구·지정(등록)일 (좌표, 관리자 칸은 버림 — 관리자에 개인 이름이 있을 수 있음)
- data/heritage/by_sigungu.csv : 시도,시군구,종목,값
- data/heritage-events/by_sido.csv : 연월,시도,행사 수 / events.csv : 연월·행사명·시도·시군구·기간·주최(기관) 주소 링크만
- meta.json : 원천·수집일·이용조건·건수·상태

사용: python3 collectors/heritage.py run [--months 3] [--max-pages 400]
"""
import argparse
import collections
import csv
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

LIST = "https://www.khs.go.kr/cha/SearchKindOpenapiList.do"
EVENT = "https://www.khs.go.kr/cha/openapi/selectEventListOpenapi.do"
GUIDE = "https://www.khs.go.kr/html/HtmlPage.do?mn=NS_04_04_03&pg=%2Fpublicinfo%2Fpbinfo3_0201.jsp"
LICENSE = "국가유산청 Open API 공개 자료(이용조건은 안내 화면 기준, 출처 표시). 좌표·관리자 칸은 저장하지 않음"
UA = {"User-Agent": "gov-lib-data heritage (+https://github.com/altarry-prog/gov-lib-data)"}
LIST_KEEP = [("ccbaMnm1", "이름"), ("ccmaName", "종목"), ("crltsnoNm", "지정번호"), ("ccbaCtcdNm", "시도"),
             ("ccsiName", "시군구"), ("ccbaKdcd", "종목코드"), ("ccbaAsno", "관리번호"), ("ccbaCtcd", "시도코드"), ("regDt", "등록일")]
EVENT_KEEP = [("subTitle", "행사명"), ("subTitle1", "부제"), ("sido", "시도"), ("gugun", "시군구"),
              ("sDate", "시작"), ("eDate", "끝"), ("groupName", "주최"), ("subPath", "행사 주소")]
PHONE = re.compile(r"\b0\d{1,2}[-.)\s]\d{3,4}[-.\s]\d{4}\b")


def http_get(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def items(xml_bytes):
    root = ET.fromstring(xml_bytes)
    total = None
    for tag in ("totalCnt", "totalCount"):
        el = root.find(".//" + tag)
        if el is not None and (el.text or "").strip().isdigit():
            total = int(el.text.strip())
    out = []
    for it in root.iter("item"):
        out.append({c.tag: (c.text or "").strip() for c in it})
    return out, total


def fetch_list(get=http_get, unit=100, max_pages=400, delay=0.3, log=print, retries=4, start_page=1, minutes=40, have=0):
    """쪽마다 끊기면 쉬었다가 다시(5·15·30·60초). 그래도 안 되면 그 쪽부터 다음 실행에서 이어 받도록 멈춘 쪽을 돌려준다."""
    rows, total, page, note = [], None, start_page, ""
    t0 = time.time()
    while page <= max_pages:
        if time.time() - t0 > minutes * 60:
            note = f"시간 다 씀: {page}쪽부터 다음 실행"
            break
        q = urllib.parse.urlencode({"pageUnit": unit, "pageIndex": page})
        got = None
        for i in range(retries):
            try:
                got, t = items(get(f"{LIST}?{q}"))
                break
            except Exception as e:  # noqa: BLE001
                err = str(e)[:120]
                time.sleep([5, 15, 30, 60][min(i, 3)] if delay else 0)
        if got is None:
            note = f"{page}쪽에서 끊김(다시 시도 {retries}번): {err}"
            break
        total = t if t is not None else total
        rows += got
        if not got or (total and have + len(rows) >= total):
            page = None
            break
        page += 1
        time.sleep(delay)
    else:
        note = f"페이지 한도 {max_pages}쪽 도달"
    log(f"국가유산 목록 {len(rows)}건(이번, {start_page}쪽부터)/{total} {note}")
    return rows, total, note, page


def fetch_events(months, get=http_get, delay=0.3, log=print, tries=3, wait=10):
    """달마다 받는다. 2026-12-18: 한 달이 한 번 끊겨(2027-02 Remote end closed) 그 달이 통째로 빠졌다 → 세 번까지 다시(쉬었다가).
    그래도 안 되면 그 달만 '실패'로 적고 다음 달로(run 이 앞선 events.csv 의 그 달 줄을 남긴다)."""
    out, notes = [], []
    for y, m in months:
        got = None
        for i in range(tries):
            try:
                got, _ = items(get(f"{EVENT}?{urllib.parse.urlencode({'searchYear': y, 'searchMonth': m})}"))
                break
            except Exception as e:  # noqa: BLE001
                if i == tries - 1:
                    notes.append(f"{y}-{m:02d} 실패: {str(e)[:100]}")
                else:
                    time.sleep(wait * (i + 1))
        if got is None:
            continue
        for r in got:
            r["_ym"] = f"{y}-{m:02d}"
        out += got
        time.sleep(delay)
    log(f"활용 행사 {len(out)}건")
    return out, notes


def clean(v):
    return PHONE.sub("[가림]", v or "")


def write_csv(path, cols, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


MOVED = {("경북", "군위군"): "대구"}   # 다른 시도로 옮겨 간 곳: 원천이 옛 시도와 새 시도에 같은 것을 두 번 싣는다(2026-12-28)


def listed_again(rows):
    """옛 시도 줄 가운데 새 시도에도 같은 종목·이름으로 실린 줄(목록에는 두고 시군구 수에서만 뺀다)."""
    key = lambda r: (r.get("ccsiName", ""), r.get("ccmaName", ""), re.sub(r"\s", "", r.get("ccbaMnm1", "")))  # noqa: E731
    new = collections.Counter((r.get("ccbaCtcdNm", ""),) + key(r) for r in rows if (r.get("ccbaCtcdNm", ""), r.get("ccsiName", "")) not in MOVED)
    out = []
    for r in rows:
        to = MOVED.get((r.get("ccbaCtcdNm", ""), r.get("ccsiName", "")))
        k = (to,) + key(r)
        if to and new[k] > 0:
            new[k] -= 1
            out.append(r)
    return out


def months_from(today, n):
    y, m, out = today.year, today.month, []
    for _ in range(n):
        out.append((y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def run(root=".", get=http_get, months=3, max_pages=400, today=None, log=print, delay=0.3):
    today = today or dt.date.today()
    d = os.path.join(root, "data", "heritage")
    rp = os.path.join(d, "_resume.json")      # 끊긴 쪽부터 이어 받기(다 받으면 지움)
    prev = json.load(open(rp, encoding="utf-8")) if os.path.exists(rp) else {"next_page": 1, "rows": []}
    got, total, note, nxt = fetch_list(get=get, max_pages=max_pages, delay=delay, log=log, start_page=prev["next_page"], have=len(prev["rows"]))
    keys = [s for s, _ in LIST_KEEP] + ["ccbaCtcdNm", "ccsiName", "ccmaName"]
    rows = prev["rows"] + [{k: r.get(k, "") for k in keys} for r in got]
    os.makedirs(d, exist_ok=True)
    if nxt:
        json.dump({"next_page": nxt, "rows": rows}, open(rp, "w", encoding="utf-8"), ensure_ascii=False)
    elif os.path.exists(rp):
        os.remove(rp)
    write_csv(os.path.join(d, "list.csv"), [k for _, k in LIST_KEEP], [[clean(r.get(s, "")) for s, _ in LIST_KEEP] for r in rows])
    cnt = collections.Counter((r.get("ccbaCtcdNm", ""), r.get("ccsiName", ""), r.get("ccmaName", "")) for r in rows)
    again = listed_again(rows)
    cnt -= collections.Counter((r.get("ccbaCtcdNm", ""), r.get("ccsiName", ""), r.get("ccmaName", "")) for r in again)
    write_csv(os.path.join(d, "by_sigungu.csv"), ["시도", "시군구", "종목", "값"], [[a, b, c, n] for (a, b, c), n in sorted(cnt.items())])
    partial = bool(nxt) or (total is not None and len(rows) < total)
    meta = {"자료": "국가유산청 국가유산 목록", "원천": LIST, "안내": GUIDE, "수집일": today.isoformat(), "이용조건": LICENSE,
            "건수": len(rows), "원천전체건수": total, "상태": "일부" if partial and rows else ("성공" if rows else "실패"), "비고": note, "다음 쪽": nxt,
            "시군구 수에서 뺀 줄(옛 시도에 한 번 더 실림)": len(again)}
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    ev, notes = fetch_events(months_from(today, months), get=get, delay=delay, log=log, wait=10 if delay else 0)
    e = os.path.join(root, "data", "heritage-events")
    # 2026-12-18: 실패한 달은 앞선 events.csv 의 그 달 줄을 그대로 둔다(1,205 → 136 줄어듦 알림, 한 달 실패로 그 달이 빈 것)
    failed = {n.split(" ")[0] for n in notes}
    ep = os.path.join(e, "events.csv")
    if failed and os.path.exists(ep):
        with open(ep, encoding="utf-8-sig") as f:
            old_rows = [r for r in csv.DictReader(f) if r.get("연월") in failed]
        for r in old_rows:
            ev.append({"_ym": r["연월"], **{s: r.get(k, "") for s, k in EVENT_KEEP}})
        kept = collections.Counter(r["연월"] for r in old_rows)
        notes = [n + (f" → 앞선 값 {kept[n.split(' ')[0]]}건 유지" if kept.get(n.split(" ")[0]) else " → 앞선 값 없음") for n in notes]
    write_csv(os.path.join(e, "events.csv"), ["연월"] + [k for _, k in EVENT_KEEP],
              [[r["_ym"]] + [clean(r.get(s, "")) if s != "subPath" or r.get(s, "").startswith("http") else "" for s, _ in EVENT_KEEP] for r in ev])
    c2 = collections.Counter((r["_ym"], r.get("sido", "")) for r in ev)
    write_csv(os.path.join(e, "by_sido.csv"), ["연월", "시도", "행사 수"], [[a, b, n] for (a, b), n in sorted(c2.items())])
    meta2 = {"자료": "국가유산청 국가유산 활용 행사", "원천": EVENT, "안내": GUIDE, "수집일": today.isoformat(), "이용조건": LICENSE,
             "건수": len(ev), "기간": [f"{y}-{m:02d}" for y, m in months_from(today, months)],
             "상태": "일부" if notes and ev else ("성공" if ev else "실패"), "비고": notes}
    with open(os.path.join(e, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta2, f, ensure_ascii=False, indent=1)
    return meta, meta2


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--months", type=int, default=3)
    r.add_argument("--max-pages", type=int, default=400)
    a = ap.parse_args(argv)
    m1, m2 = run(months=a.months, max_pages=a.max_pages)
    print(json.dumps({"목록": [m1["상태"], m1["건수"], m1["원천전체건수"]], "행사": [m2["상태"], m2["건수"]]}, ensure_ascii=False))
    return 0 if m1["상태"] != "실패" else 1


if __name__ == "__main__":
    sys.exit(main())
