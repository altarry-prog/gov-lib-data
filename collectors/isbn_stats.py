"""국립중앙도서관 ISBN 서지정보 Open API로 월별 신간 발행 통계를 만든다(isbn-stats).

원천: 국립중앙도서관 ISBN 서지정보(seoji) Open API
- 요청: https://www.nl.go.kr/seoji/SearchApi.do?cert_key=&result_style=json&page_no=N&page_size=1000
        &start_publish_date=YYYYMMDD&end_publish_date=YYYYMMDD (2026-12-03 확인, 한 달 3~4만 건, 쪽당 1000건)
- 안내: https://www.nl.go.kr/NL/contents/N31101030900.do
- 키는 Secrets NL_KEY. 파일·기록에 남기지 않는다(오류 문장에서도 지움).

저장(공개 저장소 원칙: 책 제목·출판사·저자는 남기지 않는다 — 1인 출판사는 개인을 가리킬 수 있음)
- data/isbn/by_month.csv : 연월, 주제(KDC 대분류), 형태(종이책·전자책·오디오북 등), 독자대상(부가기호 첫 자리), 가격(유료·비매품), 권수
- data/isbn/_state.json  : 받은 달과 권수(이어받기), 실패한 달
- data/isbn/meta.json    : 원천·수집일·이용조건·상태

달마다 받는다. 최근 3개월은 매번 다시 받는다(늦게 등록되는 ISBN). 한 달이 망 오류로 끝내 안 되면 그 달만 건너뛰고 기록한다.
사용: python3 collectors/isbn_stats.py run [--since 2020-01] [--minutes 50]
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "isbn")
KEY = "NL_KEY"
API = "https://www.nl.go.kr/seoji/SearchApi.do"
SRC = "https://www.nl.go.kr/NL/contents/N31101030900.do"
LICENSE = "국립중앙도서관 Open API 이용약관(https://www.nl.go.kr/NL/contents/N31101020000.do). 서지 원문이 아닌 월별 집계만 둔다."
SIZE = 1000
RECENT = 3

KDC = {"0": "총류", "1": "철학", "2": "종교", "3": "사회과학", "4": "자연과학", "5": "기술과학",
       "6": "예술", "7": "언어", "8": "문학", "9": "역사"}
READER = {"0": "교양", "1": "실용", "2": "여성", "4": "청소년", "5": "학습참고(중고)", "6": "학습참고(초등)",
          "7": "아동", "8": "(예비)", "9": "전문"}
FIELDS = ["연월", "주제", "형태", "독자대상", "가격", "권수"]


def redact(text, key):
    return str(text).replace(key, "***") if key else str(text)


def months(since, today):
    y, m = since
    out = []
    while (y, m) <= (today.year, today.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def bounds(ym):
    y, m = map(int, ym.split("-"))
    nxt = dt.date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return f"{y:04d}{m:02d}01", (nxt - dt.timedelta(days=1)).strftime("%Y%m%d")


def classify(doc):
    s = str(doc.get("SUBJECT") or "").strip()[:1]
    add = re.sub(r"\D", "", str(doc.get("EA_ADD_CODE") or ""))[:1]
    price = str(doc.get("PRE_PRICE") or "")
    return (KDC.get(s, "미상"), str(doc.get("FORM") or "").strip() or "미상", READER.get(add, "미상"),
            "비매품" if re.search("비매|무료", price) else "유료")


def get_json(url, key, get, tries=4):
    last = ""
    for i in range(tries):
        try:
            return json.loads(get(url))
        except Exception as e:  # noqa: BLE001
            last = redact(e, key)[:150]
            time.sleep(3 * (i + 1))
    raise RuntimeError(last)


def fetch_month(ym, key, get=ca.http_get, sleep=0.2):
    """한 달을 끝까지 받아 (분류별 권수, 전체 건수)를 돌려준다. 실패하면 RuntimeError."""
    a, b = bounds(ym)
    cnt, total, page, seen = collections.Counter(), None, 0, 0
    while True:
        page += 1
        q = urllib.parse.urlencode({"cert_key": key, "result_style": "json", "page_no": page, "page_size": SIZE,
                                    "start_publish_date": a, "end_publish_date": b})
        j = get_json(f"{API}?{q}", key, get)
        if total is None:
            total = int(j.get("TOTAL_COUNT") or 0)
        docs = j.get("docs") or []
        for d in docs:
            cnt[classify(d)] += 1
        seen += len(docs)
        if not docs or seen >= total or page > 200:
            break
        time.sleep(sleep)
    return cnt, total


def load(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def read_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def run(since=(2020, 1), minutes=50, get=ca.http_get, out=OUT, today=None, log=print, sleep=0.2):
    today = today or dt.date.today()
    key = os.environ.get(KEY, "").strip()
    if not key:
        raise SystemExit("NL_KEY 가 없습니다(Secrets).")
    os.makedirs(out, exist_ok=True)
    sp, cp = os.path.join(out, "_state.json"), os.path.join(out, "by_month.csv")
    state = load(sp, {"받은 달": {}, "실패": {}})
    rows = {(r["연월"], r["주제"], r["형태"], r["독자대상"], r["가격"]): int(r["권수"]) for r in read_rows(cp)}
    allm = months(since, today)
    recent = set(allm[-RECENT:])
    todo = [m for m in allm if m not in state["받은 달"] or m in recent]
    # 실패한 달은 맨 끝으로(앞을 막지 않게)
    todo.sort(key=lambda m: (m in state["실패"], m))
    t0, done = time.time(), 0
    for ym in todo:
        if time.time() - t0 > minutes * 60:
            break
        try:
            cnt, total = fetch_month(ym, key, get=get, sleep=sleep)
        except RuntimeError as e:
            state["실패"][ym] = {"날짜": today.isoformat(), "오류": str(e)[:150]}
            log(f"{ym} 실패(건너뜀): {e}")
            continue
        for k in [k for k in rows if k[0] == ym]:
            rows.pop(k)
        for (s, f, r, p), n in cnt.items():
            rows[(ym, s, f, r, p)] = n
        state["받은 달"][ym] = {"권수": sum(cnt.values()), "원천 전체": total, "수집일": today.isoformat()}
        state["실패"].pop(ym, None)
        done += 1
        log(f"{ym} {sum(cnt.values())}/{total}")
        with open(cp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(FIELDS)
            for k in sorted(rows):
                w.writerow([*k, rows[k]])
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)
    left = [m for m in allm if m not in state["받은 달"]]
    meta = {"자료": "국립중앙도서관 ISBN 신간 월별 통계(주제·형태·독자대상·가격별 권수)", "원천": SRC, "호출주소": API,
            "수집일": today.isoformat(), "기준": "발행(예정)일 기준 월", "기간": f"{allm[0]}~{allm[-1]}",
            "받은 달": len(state["받은 달"]), "남은 달": len(left), "실패한 달": sorted(state["실패"]),
            "상태": "성공" if not left else "일부", "남은 것": len(left), "이용조건": LICENSE,
            "비고": "책 제목·출판사·저자는 저장하지 않음. 주제는 KDC 대분류, 독자대상은 ISBN 부가기호 첫 자리."}
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)
    log(f"이번에 {done}달, 남은 달 {len(left)}")
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--since", default="2020-01")
    r.add_argument("--minutes", type=int, default=50)
    a = ap.parse_args(argv)
    y, m = map(int, a.since.split("-"))
    print(json.dumps(run(since=(y, m), minutes=a.minutes), ensure_ascii=False))


if __name__ == "__main__":
    main()
