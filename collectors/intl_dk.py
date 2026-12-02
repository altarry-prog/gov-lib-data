"""덴마크 통계청 StatBank — 도서관·박물관·문화 통계표 (세분화 해외 지도 DK, 2026-12-02).

원천 API(키 없음, https://api.statbank.dk/v1):
- 표 목록  /tables?lang=en&format=JSON            (id·text·updated·variables)
- 표 정보  /tableinfo/{id}?lang=en&format=JSON     (변수 id)
- 자료     /data/{id}/CSV?lang=en&delimiter=Semicolon&{변수}=*   (모든 값)
표 제목(영문)에 library·museum·culture·theatre·music·cinema·book·art·heritage·archive·zoo 등이 든 표만 받는다.
결과: data/intl/dk/<표ID>.csv.gz, catalog.csv(표ID·제목·갱신일·받음), meta.json. 갱신일이 그대로면 다시 안 받음. 표 하나 실패해도 계속.
이용조건: Statistics Denmark 자료는 출처 표시 후 자유 이용(Statistics Denmark terms of use).
사용: python3 collectors/intl_dk.py [--max 200]
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
API = "https://api.statbank.dk/v1"
WORDS = re.compile(r"librar|museum|cultur|theatre|theater|music|cinema|film|book|\barts?\b|heritage|archive|concert|zoo|literature|reading|leisure", re.I)
MAX_BYTES = 20 * 1024 * 1024
LICENSE = "Statistics Denmark — 출처 표시 후 자유 이용(Danmarks Statistik 이용 조건)"


def http(url, timeout=120, tries=3, wait=5):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gov-lib-data intl"}), timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(str(last)[:150])


def run(get=http, log=print, today=None, max_n=200, wait=5, root=ROOT):
    today = today or dt.date.today().isoformat()
    out = os.path.join(root, "data", "intl", "dk")
    os.makedirs(out, exist_ok=True)
    cp = os.path.join(out, "catalog.csv")
    old = {r["표ID"]: r for r in csv.DictReader(open(cp, encoding="utf-8-sig"))} if os.path.exists(cp) else {}
    try:
        tables = json.loads(get(f"{API}/tables?lang=en&format=JSON", wait=wait))
    except Exception as e:  # noqa: BLE001
        json.dump({"자료": "덴마크 통계청 StatBank 문화 표", "상태": "접속 안 됨", "비고": str(e)[:200], "수집일": today},
                  open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log(f"dk: 접속 안 됨 {e}")
        return {"상태": "접속 안 됨"}
    pick = [t for t in tables if WORDS.search(t.get("text", ""))]
    cat, done, skipped = [], 0, []
    for t in pick:
        tid = t.get("id", "")
        row = {"표ID": tid, "제목": t.get("text", ""), "갱신일": t.get("updated", ""), "받음": old.get(tid, {}).get("받음", "")}
        cat.append(row)
        f = os.path.join(out, f"{tid}.csv.gz")
        if old.get(tid, {}).get("갱신일") == row["갱신일"] and os.path.exists(f):
            continue
        if done >= max_n:
            continue
        try:
            info = json.loads(get(f"{API}/tableinfo/{urllib.parse.quote(tid)}?lang=en&format=JSON", wait=wait))
            q = "&".join(f"{urllib.parse.quote(v['id'])}=*" for v in info.get("variables") or [])
            raw = get(f"{API}/data/{urllib.parse.quote(tid)}/CSV?lang=en&delimiter=Semicolon&{q}", wait=wait)
            text = raw.decode("utf-8-sig", "replace")
            rows = list(csv.reader(io.StringIO(text), delimiter=";"))
            if len(rows) < 2:
                row["받음"] = "빈 표"
                continue
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
                s = io.StringIO()
                csv.writer(s).writerows(rows)
                gz.write(s.getvalue().encode("utf-8-sig"))
            if buf.tell() > MAX_BYTES:
                row["받음"] = "목록만(20MB 넘음)"
                continue
            open(f, "wb").write(buf.getvalue())
            row["받음"] = today
            done += 1
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{tid}: {str(e)[:80]}")
            row["받음"] = "실패"
        time.sleep(0.5)
    with open(cp, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["표ID", "제목", "갱신일", "받음"])
        w.writeheader()
        w.writerows(cat)
    meta = {"자료": "덴마크 통계청 StatBank 도서관·박물관·문화 통계표", "원천주소": "https://www.statbank.dk", "수집일": today, "이용조건": LICENSE,
            "목록": len(cat), "이번에 받음": done, "건너뜀": skipped[:30], "세분화": "해외 지도 DK", "상태": "일부" if skipped else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"dk: 표 {len(cat)}, 받음 {done}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=200)
    run(max_n=ap.parse_args().max)
