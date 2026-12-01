"""문화 분야 공공기관 발간 보고서 목록: 한국출판문화산업진흥원(KPIPA), 한국문화관광연구원(KCTI).

원천(공개 게시판 읽기만, 로그인 없음)
- KPIPA 조사연구보고서 https://www.kpipa.or.kr/p/g3_1 , KPIPA 출판 보고서 /p/g3_2
  목록 쪽(?page=N)에서 글 번호·제목·날짜, 글 화면(/p/g3_1/<번호>)에서 첨부 주소(/p/download/...)를 읽는다.
- KCTI 연구보고서 https://www.kcti.re.kr/web/board/boardContentsListPage.do?board_id=2
  목록(POST /web/board/boardContentsList.do)에서 카테고리·제목·작성일·발간년도·구분·첨부 파일 ID를 읽는다.

남기는 것: 기관, 게시판, 글ID, 제목, 날짜(발간년도), 분류, 원천 화면 주소, 첨부 주소, 첨부 형식.
남기지 않는 것(CLAUDE.md): 저자·작성자·담당자 이름, 연락처, 첨부 파일 이름(저자 이름이 들어 있음), 본문·요약 글.
보고서 원문은 공개 저장소에 두지 않는다(필요하면 비공개 culture-research 로 따로 옮김).

망 오류는 3번 다시 시도하고, 그래도 안 되면 그 쪽·그 글만 건너뛰고 기록한 뒤 계속한다.
이미 받은 글은 다시 읽지 않는다(첨부 주소가 비었던 글만 다시 본다).

사용: python3 collectors/agency_reports.py run [--minutes 30] [--only kpipa,kcti]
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

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "agency_reports")
COLS = ["기관", "게시판", "글ID", "제목", "날짜", "발간년도", "분류", "구분", "원천주소", "첨부주소", "첨부형식", "수집일"]
KPIPA = "https://www.kpipa.or.kr"
KCTI = "https://www.kcti.re.kr"
LICENSE = {
    "kpipa": "한국출판문화산업진흥원 누리집 공개 게시물 목록(제목·날짜·주소만). 보고서 이용은 원천 누리집의 저작권 정책을 따름",
    "kcti": "한국문화관광연구원 누리집 공개 연구보고서 목록(제목·날짜·주소만). 보고서 이용은 원천 누리집의 저작권 정책을 따름",
}
KPIPA_BOARDS = {"g3_1": "조사연구보고서", "g3_2": "KPIPA 출판 보고서"}
KCTI_BOARDS = {"2": "연구보고서"}
UA = {"User-Agent": "gov-lib-data (public report list collector)"}


def http(u, data=None, timeout=60):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    h = dict(UA)
    if body is not None:
        h["Content-Type"] = "application/x-www-form-urlencoded"
    with urllib.request.urlopen(urllib.request.Request(u, data=body, headers=h), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch(get, u, data=None, tries=3, wait=2):
    last = ""
    for i in range(tries):
        try:
            return get(u, data) if data is not None else get(u)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def ext_of(name):
    m = re.search(r"\.([A-Za-z0-9]{2,5})\s*$", text(name))
    return m.group(1).lower() if m else ""


def kpipa_date(s):
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{2})", s or "")
    return f"20{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else text(s)


# ---------- KPIPA ----------
ROW = re.compile(r"<li[^>]*>\s*<div class=\"fz-num\">.*?</li>", re.S)


def kpipa_list(page_html, board):
    out = []
    for li in ROW.findall(page_html):
        a = re.search(r"href=['\"]/p/%s/(\d+)[^'\"]*['\"][^>]*>(.*?)</a>" % re.escape(board), li, re.S)
        if not a:
            continue
        d = re.search(r"class=\"fz-date\">(.*?)</div>", li, re.S)
        out.append({"글ID": a.group(1), "제목": text(a.group(2)), "날짜": kpipa_date(d.group(1) if d else "")})
    return out


def kpipa_files(detail_html, board, wid):
    """첨부 주소: 새 글은 /p/download/..., 예전 글은 e.kpipa.or.kr fileDown.do. 파일 이름 인자(file_nm)는 버린다."""
    out = []
    for u, n in re.findall(r"href=[\"']([^\"']+)[\"'][^>]*class=[\"']view_file_download[\"'][^>]*>\s*<strong>(.*?)</strong>",
                           detail_html, re.S):
        u = html.unescape(u)
        if u.startswith("/"):
            u = KPIPA + u
        pu = urllib.parse.urlsplit(u)
        q = [(k, v) for k, v in urllib.parse.parse_qsl(pu.query) if k.lower() not in ("file_nm", "filename", "orignl_file_nm")]
        u = urllib.parse.urlunsplit((pu.scheme, pu.netloc, pu.path, urllib.parse.urlencode(q), ""))
        out.append((u, ext_of(n)))
    return out


def kpipa(get, have, minutes, log, today, wait=2, max_pages=60):
    rows, skipped, t0 = [], [], time.time()
    for board, bname in KPIPA_BOARDS.items():
        seen = set()
        for page in range(1, max_pages + 1):
            try:
                items = kpipa_list(fetch(get, f"{KPIPA}/p/{board}?page={page}", wait=wait), board)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"KPIPA {board} {page}쪽: {str(e)[:120]}")
                log(f"  건너뜀 KPIPA {board} {page}쪽")
                continue
            new = [i for i in items if i["글ID"] not in seen]
            if not new:
                break
            for it in new:
                seen.add(it["글ID"])
                key = ("kpipa", board, it["글ID"])
                old = have.get(key)
                if old and old.get("첨부주소"):
                    rows.append(old)
                    continue
                files = []
                if time.time() - t0 < minutes * 60:
                    try:
                        files = kpipa_files(fetch(get, f"{KPIPA}/p/{board}/{it['글ID']}", wait=wait), board, it["글ID"])
                    except Exception as e:  # noqa: BLE001
                        skipped.append(f"KPIPA {board}/{it['글ID']}: {str(e)[:120]}")
                rows.append({"기관": "한국출판문화산업진흥원", "게시판": bname, "글ID": it["글ID"], "제목": it["제목"],
                             "날짜": it["날짜"], "발간년도": it["날짜"][:4], "분류": "출판·독서", "구분": "",
                             "원천주소": f"{KPIPA}/p/{board}/{it['글ID']}",
                             "첨부주소": " ".join(u for u, _ in files), "첨부형식": " ".join(sorted({e for _, e in files if e})),
                             "수집일": (old or {}).get("수집일") or today})
    return rows, skipped


# ---------- KCTI ----------
LI = re.compile(r"<li>\s*(?:<div class=\"thumbnaillist_img\">.*?</div>)?\s*<a href=\"javascript:contentsView\('([0-9A-Za-z_]+)'\)\"(.*?)</a>\s*</li>", re.S)


def dl_pairs(block):
    return {text(k): v for k, v in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", block, re.S)}


def kcti_list(page_html, board):
    out = []
    for cid, body in LI.findall(page_html):
        h4 = re.search(r"<h4>(.*?)</h4>", body, re.S)
        kv = dl_pairs(body)
        fids = re.findall(r"data-id=\"([0-9A-Fa-f]+)\"", body)
        out.append({"글ID": cid, "제목": text(h4.group(1) if h4 else ""), "분류": text(kv.get("카테고리", "")),
                    "날짜": text(kv.get("작성일", "")), "발간년도": text(kv.get("발간년도", "")), "구분": text(kv.get("구분", "")),
                    "첨부주소": " ".join(f"{KCTI}/commonfile/fileidDownLoad.do?file_id={f}&board_id={board}&contents_id={cid}"
                                     for f in fids)})
    return out


def kcti_files(detail_html, board, cid):
    ids = re.findall(r"fileidDownLoad\.do\?file_id=([0-9A-Za-z_]+)&(?:amp;)?board_id=%s&(?:amp;)?contents_id=%s"
                     % (re.escape(board), re.escape(cid)), detail_html)
    seen = []
    for f in ids:
        if f not in seen:
            seen.append(f)
    return " ".join(f"{KCTI}/commonfile/fileidDownLoad.do?file_id={f}&board_id={board}&contents_id={cid}" for f in seen)


def kcti(get, have, minutes, log, today, wait=2, size=50, max_pages=200):
    rows, skipped, t0 = [], [], time.time()
    for board, bname in KCTI_BOARDS.items():
        seen = set()
        for page in range(1, max_pages + 1):
            if time.time() - t0 > minutes * 60:
                skipped.append(f"KCTI {board}: 시간이 다 돼 {page}쪽부터 다음에")
                break
            try:
                items = kcti_list(fetch(get, f"{KCTI}/web/board/boardContentsList.do", wait=wait,
                                        data={"board_id": board, "miv_pageNo": str(page), "miv_pageSize": str(size),
                                              "searchkey": "ALL", "searchtxt": ""}), board)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"KCTI {board} {page}쪽: {str(e)[:120]}")
                log(f"  건너뜀 KCTI {page}쪽")
                continue
            new = [i for i in items if i["글ID"] not in seen]
            if not new:
                break
            for it in new:
                seen.add(it["글ID"])
                old = have.get(("kcti", board, it["글ID"])) or {}
                if not it["첨부주소"]:
                    it["첨부주소"] = old.get("첨부주소", "")
                if not it["첨부주소"] and time.time() - t0 < minutes * 60:
                    try:
                        it["첨부주소"] = kcti_files(fetch(get, f"{KCTI}/web/board/boardContentsView.do?board_id={board}"
                                                          f"&contents_id={it['글ID']}", wait=wait), board, it["글ID"])
                    except Exception as e:  # noqa: BLE001
                        skipped.append(f"KCTI {it['글ID']}: {str(e)[:120]}")
                rows.append({"기관": "한국문화관광연구원", "게시판": bname, **it,
                             "원천주소": f"{KCTI}/web/board/boardContentsView.do?board_id={board}&contents_id={it['글ID']}",
                             "첨부형식": "pdf" if it["첨부주소"] else "", "수집일": old.get("수집일") or today})
    return rows, skipped


SOURCES = {"kpipa": kpipa, "kcti": kcti}


def run(out=OUT, get=http, minutes=30, only=None, log=print, today=None, wait=2):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    meta = {"수집일": today, "원천": {}, "상태": "완료"}
    for name, fn in SOURCES.items():
        if only and name not in only:
            continue
        p = os.path.join(out, f"{name}.csv")
        have = {}
        if os.path.exists(p):
            for r in csv.DictReader(open(p, encoding="utf-8-sig")):
                bkey = next((k for k, v in (KPIPA_BOARDS if name == "kpipa" else KCTI_BOARDS).items() if v == r["게시판"]), "")
                have[(name, bkey, r["글ID"])] = r
        try:
            rows, skipped = fn(get, have, minutes, log, today, wait=wait)
        except Exception as e:  # noqa: BLE001
            rows, skipped = [], [f"{name} 전체: {str(e)[:120]}"]
        # 이번에 못 본 예전 글은 지우지 않고 남긴다(원천에서 내려갔을 수도 있으니 표시만)
        got = {(r["게시판"], r["글ID"]) for r in rows}
        for r in have.values():
            if (r["게시판"], r["글ID"]) not in got:
                rows.append(r)
        rows.sort(key=lambda r: (r["게시판"], r.get("날짜", "")), reverse=True)
        if rows:
            with open(p, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)
        meta["원천"][name] = {"건수": len(rows), "첨부있음": sum(1 for r in rows if r.get("첨부주소")),
                            "건너뜀": skipped, "이용조건": LICENSE[name],
                            "원천주소": KPIPA + "/p/g3_1" if name == "kpipa" else KCTI + "/web/board/boardContentsListPage.do?board_id=2"}
        if skipped:
            meta["상태"] = "일부"
        log(f"{name}: {len(rows)}건, 건너뜀 {len(skipped)}")
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    run(out=a.out, minutes=a.minutes, only=set(filter(None, a.only.split(","))) or None)


if __name__ == "__main__":
    main()
