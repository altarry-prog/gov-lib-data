"""국립중앙도서관 사서추천도서 목록(H29 장서평가 대조 목록, 2026-12-07).

원천: 국립중앙도서관 Open API 사서추천도서 https://nl.go.kr/NL/search/openApi/saseoApi.do (키 NL_KEY, Secrets).
- 해마다(기본 2015~올해) 1월 1일~12월 31일로 나눠 받는다. 지난 해는 한 번 받으면 다시 안 받고, 올해만 매번 다시.
- 남기는 칸: 추천번호·분류·서명·출판사·청구기호·발행연도·추천연도·추천월·ISBN·제어번호. 저자 이름은 남기지 않는다(공개 저장소 원칙, culture_api.DROP 과 같음).
  목차·내용 소개 본문은 저작물이라 남기지 않는다.
결과: data/nl_saseo/list.csv, by_year.csv(추천연도×분류 권수), meta.json
망 오류는 그 해만 건너뛰고 기록한 뒤 계속한다.
"""
import argparse
import csv
import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

URL = "https://nl.go.kr/NL/search/openApi/saseoApi.do"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "nl_saseo")
KEEP = {"recom_no": "추천번호", "recom_code": "분류번호", "drCodeName": "분류", "decode": "분류", "recom_title": "서명", "recom_publisher": "출판사",
        "recom_callno": "청구기호", "publish_year": "발행연도", "recom_year": "추천연도", "recom_month": "추천월", "recome_isbn": "ISBN", "recom_isbn": "ISBN",
        "control_no": "제어번호"}
# 실제 응답은 recomNo·drCode·recomtitle·recompublisher·recomcallno·publishYear·recomYear·recomMonth·recomisbn·controlNo 처럼
# 대소문자·밑줄이 섞여 온다(2026-12-07 첫 실행에서 분류만 들어옴). 소문자·밑줄 없앤 이름으로 맞춘다.
NORM = {"recomno": "추천번호", "drcode": "분류번호", "recomcode": "분류번호", "drcodename": "분류", "decode": "분류", "recomtitle": "서명",
        "recompublisher": "출판사", "recomcallno": "청구기호", "publishyear": "발행연도", "recomyear": "추천연도", "recommonth": "추천월",
        "recomisbn": "ISBN", "recomeisbn": "ISBN", "isbn": "ISBN", "controlno": "제어번호"}
SKIP = {"recomauthor", "author", "recomcontens", "recomcontents", "mokchfilepath", "recomfilepath", "recommokchfilepath"}   # 저자·목차·내용·그림


def norm(k):
    return k.replace("_", "").lower()


COLS = ["추천번호", "분류번호", "분류", "서명", "출판사", "청구기호", "발행연도", "추천연도", "추천월", "ISBN", "제어번호"]


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read()


def parse(body):
    """XML 또는 JSON 응답에서 추천 도서 목록과 총 개수를 꺼낸다."""
    txt = body.decode("utf-8", "replace").strip()
    items, total = [], None
    if txt.startswith("{"):
        d = json.loads(txt)
        lst = d.get("list") or d.get("result") or d.get("docs") or []
        items = [x.get("item", x) for x in lst] if isinstance(lst, list) else []
        total = d.get("totalCount")
    else:
        root = ET.fromstring(txt)
        t = root.findtext(".//totalCount")
        total = int(t) if t and t.isdigit() else None
        for it in root.iter("item"):
            items.append({c.tag: (c.text or "").strip() for c in it})
        err = root.findtext(".//error") or root.findtext(".//code")
        if not items and err and err not in ("0", "00"):
            raise RuntimeError(f"원천 오류 {err}: {root.findtext('.//message') or ''}"[:120])
    rows = []
    for it in items:
        r = {}
        for k, v in it.items():
            n = norm(k)
            col = NORM.get(n) if n not in SKIP else None
            if col and v not in (None, ""):
                r[col] = str(v).strip()
        if r:
            rows.append(r)
    return rows, total


def fetch_year(y, key, get=http_get, size=100, wait=0.5, tries=3):
    out, start = [], 1
    while True:
        q = {"key": key, "startRowNumApi": start, "endRowNumApi": start + size - 1, "start_date": f"{y}0101", "end_date": f"{y}1231"}
        last = None
        for i in range(tries):
            try:
                rows, total = parse(get(URL + "?" + urllib.parse.urlencode(q)))
                break
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(wait * 4 * (i + 1))
        else:
            raise RuntimeError(str(last).replace(key, "***")[:150])
        out += rows
        if len(rows) < size or (total is not None and start + size - 1 >= total) or start > 5000:
            return out
        start += size
        time.sleep(wait)


def run(out=OUT, key=None, get=http_get, first=2015, today=None, log=print, wait=0.5):
    key = key or os.environ.get("NL_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    if not key:
        json.dump({"상태": "키 없음", "수집일": today.isoformat()}, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
        log("NL_KEY 없음")
        return {"상태": "키 없음"}
    lp = os.path.join(out, "list.csv")
    old = list(csv.DictReader(open(lp, encoding="utf-8-sig"))) if os.path.exists(lp) else []
    old = [r for r in old if r.get("서명")]   # 서명 없는 줄(첫 실행의 칸 이름 어긋남)은 버리고 그 해를 다시 받는다
    have = {r.get("추천연도") for r in old}
    keep_old = [r for r in old if r.get("추천연도") != str(today.year)]
    got, fails, done = [], [], []
    for y in range(first, today.year + 1):
        if str(y) in have and y != today.year:
            continue
        try:
            rows = fetch_year(y, key, get=get, wait=wait)
            for r in rows:
                r.setdefault("추천연도", str(y))
            got += rows
            done.append(f"{y}:{len(rows)}")
        except Exception as e:  # noqa: BLE001
            fails.append(f"{y}: {e}")
    allrows = {}
    for r in keep_old + got:
        allrows[(r.get("추천번호") or r.get("제어번호") or r.get("서명"), r.get("추천연도"))] = r
    rows = sorted(allrows.values(), key=lambda r: (r.get("추천연도", ""), r.get("추천월", "").zfill(2), r.get("추천번호", "")))
    with open(lp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    agg = {}
    for r in rows:
        k = (r.get("추천연도", ""), r.get("분류", "") or r.get("분류번호", ""))
        agg[k] = agg.get(k, 0) + 1
    with open(os.path.join(out, "by_year.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["추천연도", "분류", "권수"])
        w.writerows([[a, b, n] for (a, b), n in sorted(agg.items())])
    meta = {"자료": "국립중앙도서관 사서추천도서 목록", "원천": "https://www.nl.go.kr/NL/contents/N31101030900.do", "호출": URL, "수집일": today.isoformat(),
            "이용조건": "국립중앙도서관 Open API(출처: 국립중앙도서관). 저자 이름·목차·내용 소개는 남기지 않음", "권수": len(rows),
            "이번에 받은 해": done, "실패": fails[:20], "상태": "일부" if fails else "성공"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"사서추천도서: {len(rows)}권, 이번 {done}, 실패 {len(fails)}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", type=int, default=2015)
    run(first=ap.parse_args().first)
