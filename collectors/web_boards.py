"""공공 누리집 게시판 목록 수집(세분화 지도용, 2026-12-02).

catalog/web_boards.json 에 적은 게시판마다 목록(제목·날짜·주소)을 받고, 원하면 글 본문에서 정해진 칸(예: 대지면적·연면적)을 뽑는다.
- 국가·지자체·산하기관의 공개 게시판만, robots.txt 가 허용하는 주소만, 요청 사이 쉬기.
- 개인 이름 칸(심사위원·대표자·담당자·전화)은 저장하지 않는다. 본문 원문도 저장하지 않고 정해진 칸만.
- 게시판 하나가 실패해도 다음으로 간다(meta 에 상태 기록).
결과: data/web_boards/<id>/list.csv, meta.json, 그리고 data/web_boards/index.csv(게시판·칸·상태·건수)
사용: python3 collectors/web_boards.py [--only id1,id2] [--max-pages N]
"""
import argparse
import csv
import datetime as dt
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import urllib.robotparser

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "web_boards.json")
OUT = os.path.join(ROOT, "data", "web_boards")
UA = "gov-lib-data/1.0 (+https://github.com/altarry-prog/gov-lib-data; public board list collector)"   # 머리글은 ASCII 만(2026-12-02 첫 실행: 한글 머리글로 latin-1 오류)
DATE = re.compile(r"(20\d\d|19\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})")
PERSONAL = re.compile(r"심사위원|대표자|대표|담당자|전화|연락처|성명|이메일|e-?mail", re.I)


def http(url, timeout=40, tries=3, wait=5):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json,*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
                enc = r.headers.get_content_charset() or "utf-8"
                return b.decode(enc, "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(str(last)[:150])


def robots_ok(url, get=http, cache={}):
    p = urllib.parse.urlsplit(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in cache:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(get(base + "/robots.txt", timeout=15, tries=1).splitlines())
        except Exception:  # noqa: BLE001
            rp.parse([])   # robots.txt 가 없으면 막지 않음
        cache[base] = rp
    return cache[base].can_fetch(UA, url)


_ENTITY = re.compile(r"&(?:#[0-9]+;|#[xX][0-9a-fA-F]+;|[a-zA-Z][a-zA-Z0-9]*;)")
_PAGE = re.compile(r"(?<=[?&])(?:listPage|currentPage|paged)=\d*(?:&|$)")


def href_unescape(s):
    """세미콜론으로 끝난 이름표만 푼다(2026-12-23). html.unescape 는 '&notiType=' 을 '¬iType=' 로, '&currentPage=' 를 '¤tPage=' 로 깨뜨린다."""
    return _ENTITY.sub(lambda m: html.unescape(m.group(0)), s or "")


def clean_url(u):
    """쪽 번호 칸을 뺀 글 주소. 앞선 판이 깨뜨린 주소('¬iType=', '¤tPage=', 물음표가 빠진 '/5787&title=')도 바로잡는다."""
    u = (u or "").replace("¬iType=", "&notiType=").replace("¤tPage=", "&currentPage=")
    if "?" not in u and "&" in u:
        u = u.replace("&", "?", 1)
    return _PAGE.sub("", u).rstrip("?&")


def text(s):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</li>|</tr>|</div>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"[ \t\xa0]+", " ", s).strip()


def ymd(s):
    m = DATE.search(s or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def parse_list(page_html, src, base):
    """목록 쪽에서 글 링크(item 정규식)와 같은 덩어리(<tr>·<li>·<article>) 안의 날짜를 짝짓는다."""
    out, seen = [], set()
    chunks = re.split(r"(?i)<tr[\s>]|<li[\s>]|<article[\s>]", page_html)
    for ch in chunks:
        for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', ch, re.S | re.I):
            href = href_unescape(m.group(1))
            if not re.search(src["item"], href):
                continue
            title = text(m.group(2))
            if len(title) < 2:
                continue
            url = urllib.parse.urljoin(base, href)
            key = clean_url(url)
            if key in seen:
                continue
            seen.add(key)
            out.append({"제목": title, "날짜": ymd(text(ch)), "주소": key})
            break
    return out


def pick_fields(body, fields):
    """본문 글에서 '칸이름: 값' 을 뽑는다(fields: {저장칸: 정규식}). 개인 칸은 이름이 걸러진다."""
    t = text(body)
    rec = {}
    for name, pat in fields.items():
        if PERSONAL.search(name):
            continue
        m = re.search(pat + r"\s*[:：]?\s*([^\n♦●○□▶]{1,80})", t)
        rec[name] = m.group(1).strip(" .") if m else ""
    return rec


def run_board(src, get=http, log=print, max_pages=None, delay=1.0, today=None):
    delay = max(delay, src.get("delay", 0)) if delay else delay
    today = today or dt.date.today().isoformat()
    pages = min(src.get("pages", 1), max_pages or 10**6)
    rows, note = [], ""
    for p in range(1, pages + 1):
        url = src["url"].format(page=p)
        if not robots_ok(url, get=get):
            note = f"robots.txt 가 막음: {url}"
            break
        try:
            got = parse_list(get(url, timeout=src.get("timeout", 40), tries=src.get("tries", 3)), src, url)
        except Exception as e:  # noqa: BLE001
            note = f"{p}쪽 실패: {e}"
            break
        new = [r for r in got if r["주소"] not in {x["주소"] for x in rows}]
        if not new:
            break
        rows += new
        time.sleep(delay)
    rows_before_filter = len(rows)
    if src.get("filter"):
        rows = [r for r in rows if re.search(src["filter"], r["제목"])]
    fields = src.get("fields") or {}
    if fields:
        for r in rows:
            try:
                if robots_ok(r["주소"], get=get):
                    r.update(pick_fields(get(r["주소"], timeout=src.get("timeout", 40), tries=src.get("tries", 3)), fields))
            except Exception as e:  # noqa: BLE001
                r["본문 못 읽음"] = str(e)[:80]
            time.sleep(delay)
    if src.get("filter") and rows_before_filter and not rows and not note:
        note = "거른 뒤 0건(낱말에 맞는 글 없음)"
    status = "실패" if not rows and note and not rows_before_filter else ("일부" if note else "완료")
    return rows, {"상태": status, "비고": note, "건수": len(rows), "수집일": today}


def keep_old(rows, st, d):
    """끝까지 못 받은 실행(망 오류 등)이 앞서 받은 목록을 줄이지 않게 한다(2026-12-23: slibrary-notice 가 시간 초과 한 번에 360 → 0건으로 적힘).
    새로 받은 줄을 앞에 두고, 앞선 목록에만 있는 줄을 뒤에 잇는다. 끝까지 받은 실행('완료')은 새 목록 그대로 쓴다."""
    p = os.path.join(d, "list.csv")
    if st["상태"] == "완료" or not st["비고"] or st["비고"].startswith("거른 뒤 0건") or not os.path.exists(p):
        return rows, st
    with open(p, encoding="utf-8-sig") as f:
        old = [{**r, "주소": clean_url(r.get("주소", ""))} for r in csv.DictReader(f)]
    seen, kept = {r["주소"] for r in rows}, []
    for r in old:
        if r["주소"] not in seen:
            seen.add(r["주소"])
            kept.append(r)
    if not kept:
        return rows, st
    return rows + kept, {**st, "상태": "일부", "건수": len(rows) + len(kept), "이번에 받음": len(rows), "앞선 목록에서 지킨 줄": len(kept)}


def run(only=None, get=http, log=print, max_pages=None, delay=1.0, out=OUT, cat=CAT, today=None):
    today = today or dt.date.today().isoformat()
    boards = json.load(open(cat, encoding="utf-8"))["boards"]
    if only:
        boards = [b for b in boards if b["id"] in set(only.split(","))]
    os.makedirs(out, exist_ok=True)
    idxp = os.path.join(out, "index.csv")
    index = {r["id"]: r for r in csv.DictReader(open(idxp, encoding="utf-8-sig"))} if os.path.exists(idxp) else {}
    for b in boards:
        rows, st = run_board(b, get=get, log=log, max_pages=max_pages, delay=delay, today=today)
        d = os.path.join(out, b["id"])
        os.makedirs(d, exist_ok=True)
        rows, st = keep_old(rows, st, d)
        if rows or not os.path.exists(os.path.join(d, "list.csv")):
            cols = ["제목", "날짜", "주소"] + [k for k in (b.get("fields") or {}) if not PERSONAL.search(k)]
            if any("본문 못 읽음" in r for r in rows):
                cols.append("본문 못 읽음")
            with open(os.path.join(d, "list.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)
        meta = {"자료": b["name"], "기관": b["org"], "세분화 칸": b.get("cells", []), "원천주소": b["url"].format(page=1),
                "이용조건": b.get("license", "원천 누리집 공개 게시물 목록(제목·날짜·주소). 본문·첨부 이용은 원천의 저작권 정책을 따름"),
                "뺀 칸": "심사위원·대표자·담당자 이름, 전화·이메일, 본문 원문", **st}
        json.dump(meta, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        index[b["id"]] = {"id": b["id"], "기관": b["org"], "자료": b["name"], "칸": " ".join(b.get("cells", [])),
                          "상태": st["상태"], "건수": st["건수"], "수집일": today, "비고": st["비고"][:120]}
        log(f"{b['id']}: {st['상태']} {st['건수']} {st['비고']}")
    with open(idxp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "기관", "자료", "칸", "상태", "건수", "수집일", "비고"])
        w.writeheader()
        w.writerows(sorted(index.values(), key=lambda r: r["id"]))
    return index


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--max-pages", type=int)
    a = ap.parse_args()
    run(a.only, max_pages=a.max_pages)
