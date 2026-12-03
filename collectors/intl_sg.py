"""싱가포르 정부 공개자료(data.gov.sg) 문화·도서관·체육·관광 표를 받는다(세분화 표 해외 SG). 키 없음.

원천: data.gov.sg API (2026-12-03 확인)
- 목록: https://api-production.data.gov.sg/v2/public/api/datasets?page=N  (쪽 562개, 약 5,600건)
- 받기: https://api-open.data.gov.sg/v1/public/api/datasets/<id>/poll-download → 서명된 CSV 주소
- 이용조건: Singapore Open Data Licence(https://data.gov.sg/open-data-licence)

고르는 법: 문화 관련 기관(국립도서관위원회 NLB, 문화공동체청년부 MCCY, 관광청 STB, 스포츠청 SportSG, 예술위원회 NAC,
국가유산위원회 NHB, 정보통신미디어개발청 IMDA)의 표 + 통계청(SingStat) 표 중 이름에 문화·도서관·관광·체육 낱말이 있는 것.
옛 신문 목록·디지털 소장 주제별 목록(자료 목록이지 통계가 아님)과 지도(GEOJSON)는 뺀다.
저장: data/intl/sg/<id>.csv(이름·전화·주소·좌표 칸 뺌), catalog.csv, meta.json. 바뀌지 않은 표(lastUpdatedAt 같음)는 다시 받지 않는다.
사용: python3 collectors/intl_sg.py [--max 300]
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intl_ods as io_  # noqa: E402  (http·clean_csv·DROP 를 함께 쓴다)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "intl", "sg")
LIST = "https://api-production.data.gov.sg/v2/public/api/datasets?page={p}"
DL = "https://api-open.data.gov.sg/v1/public/api/datasets/{i}/poll-download"
SRC = "https://data.gov.sg/datasets/{i}/view"
LICENSE = "Singapore Open Data Licence v1.0 (https://data.gov.sg/open-data-licence) — 출처 표시"
AGENCIES = re.compile(r"National Library Board|Culture, Community and Youth|Tourism Board|Sport Singapore|National Arts Council|"
                      r"National Heritage Board|Info-?communications Media", re.I)
WORDS = re.compile(r"\barts?\b|cultur|librar|museum|heritage|touris|visitor arrivals|\bsports?\b|recreation|cinema|\bfilm|"
                   r"reading|\bbooks?\b|performing|festival|volunteer", re.I)
SKIP = re.compile(r"^Newspapers-|Digital Collection by Subject|Digitised|Name Authorit|Mode of Transport|Difficult", re.I)
MEDIA = re.compile(r"film|video|game|classification|media|broadcast|publication|\barts?\b", re.I)


def pick(ds):
    if ds.get("format", "CSV").upper() != "CSV" or ds.get("isDeprecated") or SKIP.search(ds.get("name", "")):
        return False
    ag = ds.get("managedByAgencyName", "")
    if re.search(r"Info-?communications", ag):   # 통신 요금·이동전화 표는 빼고 영상·게임·심의 표만
        return bool(MEDIA.search(ds.get("name", "")))
    if AGENCIES.search(ag):
        return True
    return "Statistics" in ag and bool(WORDS.search(ds.get("name", "")))


TEXTY = re.compile(r"title|synopsis|company|venue|advice|description|organi[sz]er|producer|director|cast", re.I)
KEEP = re.compile(r"^(year|month|language|event_?type|rating(_decision)?|genre|classification|type|platform|category|medium)$", re.I)


def squash(header, body):
    """제목·줄거리·회사 칸이 있는 심의 목록(사람·영세업체 이름이 섞임)은 범주 칸별 건수로만 남긴다."""
    if not any(TEXTY.search(h) for h in header) or not any(KEEP.match(h) for h in header):
        return header, body, ""
    idx = [i for i, h in enumerate(header) if KEEP.match(h)]
    cnt = {}
    for r in body:
        k = tuple(r[i] if i < len(r) else "" for i in idx)
        cnt[k] = cnt.get(k, 0) + 1
    return [header[i] for i in idx] + ["건수"], [list(k) + [n] for k, n in sorted(cnt.items())], "범주별 건수로 줄임(제목·줄거리·회사 칸 뺌)"


def catalog(get=io_.http, wait=0.2, log=print):
    out, p, pages = [], 1, 1
    while p <= pages:
        d = json.loads(get(LIST.format(p=p)))["data"]
        pages = d.get("pages") or 1
        out += d.get("datasets") or []
        p += 1
        time.sleep(wait)
    log(f"목록 {len(out)}건 / {pages}쪽")
    return out


def run(get=io_.http, log=print, today=None, max_n=300, wait=0.3, out=OUT):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    cp = os.path.join(out, "catalog.csv")
    old = {}
    if os.path.exists(cp):
        with open(cp, encoding="utf-8-sig") as f:
            old = {r["id"]: r for r in csv.DictReader(f)}
    try:
        allds = catalog(get=get, wait=wait / 2, log=log)
    except Exception as e:  # noqa: BLE001
        meta = {"자료": "싱가포르 data.gov.sg 문화·도서관·체육·관광 표", "수집일": today, "상태": "접속 안 됨", "비고": str(e)[:200], "이용조건": LICENSE}
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    chosen = [d for d in allds if pick(d)]
    rows, done, skipped, fails = [], 0, 0, []
    for ds in chosen:
        i = ds["datasetId"]
        rec = {"id": i, "이름": ds.get("name", ""), "기관": ds.get("managedByAgencyName", ""), "갱신": ds.get("lastUpdatedAt", ""),
               "원천": SRC.format(i=i), "파일": "", "줄": "", "받은날": "", "처리": ""}
        prev = old.get(i)
        f = os.path.join(out, f"{i}.csv")
        if prev and prev.get("갱신") == rec["갱신"] and (os.path.exists(f) or os.path.exists(f + ".gz")):
            rows.append(prev)
            skipped += 1
            continue
        if done >= max_n:
            rows.append(prev or rec)
            continue
        try:
            link = json.loads(get(DL.format(i=i)))["data"]["url"]
            header, body = io_.clean_csv(get(link))
            header, body, rec["처리"] = squash(header, body)
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(header)
            w.writerows(body)
            data = buf.getvalue().encode("utf-8-sig")
            if len(data) > io_.MAX_BYTES:   # 개별 응답 자료(설문 원자료 등)처럼 큰 것은 두지 않는다
                raise RuntimeError(f"너무 큼 {len(data) // 1048576}MB — 두지 않음")
            if len(data) > 5 * 1024 * 1024:
                with gzip.open(f + ".gz", "wb") as g:
                    g.write(data)
                rec["파일"] = f"{i}.csv.gz"
            else:
                open(f, "wb").write(data)
                rec["파일"] = f"{i}.csv"
            rec["줄"], rec["받은날"] = len(body), today
            done += 1
        except Exception as e:  # noqa: BLE001  한 건 실패로 멈추지 않는다
            fails.append(f"{i}: {str(e)[:100]}")
            rec = prev or rec
        rows.append(rec)
        time.sleep(wait)
    with open(cp, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "이름", "기관", "갱신", "원천", "파일", "줄", "받은날", "처리"])
        w.writeheader()
        w.writerows(rows)
    left = sum(1 for r in rows if not r.get("파일"))
    meta = {"자료": "싱가포르 data.gov.sg 문화·도서관·체육·관광 표(NLB·MCCY·STB·SportSG·NAC·NHB·IMDA + 통계청 문화 표)",
            "원천주소": "https://data.gov.sg", "수집일": today, "이용조건": LICENSE, "전체 목록": len(allds), "고른 표": len(chosen),
            "이번에 받음": done, "그대로": skipped, "실패": fails[:30], "남은 것": left,
            "상태": "성공" if not left and not fails else "일부", "뺀 칸": "이름·전화·주소·좌표(intl_ods.DROP)"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("고른 표", "이번에 받음", "그대로", "남은 것", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=300)
    a = ap.parse_args()
    run(max_n=a.max)
