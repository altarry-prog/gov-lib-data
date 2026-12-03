"""일본 e-Stat — 문부과학성 사회교육조사(도서관 조사) · 학교도서관 현황 조사 통계표 (2026-12-02).

원천: e-Stat API 3.0 (앱 ID: ESTAT_APPID, Secrets — 기록에서 가림)  https://www.e-stat.go.jp/api/
- 표 목록  /rest/3.0/app/json/getStatsList?appId=&statsCode=<정부통계코드>[&searchWord=]
- 표 자료  /rest/3.0/app/json/getStatsData?appId=&statsDataId=&metaGetFlg=Y&cntGetFlg=N&limit=100000
고르는 것: 社会教育調査(00400004) 중 제목에 '図書館' 이 든 표, 学校図書館の現状に関する調査(00400204) 전부.
결과: data/intl/estat/<표ID>.csv.gz (분류 코드를 이름으로 바꾼 긴 표: 분류칸들 + 시점 + 값 + 단위), index.csv(표ID·조사·제목·조사일·갱신일·줄 수)
원천 갱신일이 그대로면 다시 받지 않는다. 한 표 실패는 건너뛰고 기록. 한 번에 최대 --max 표.
이용조건: e-Stat 이용규약(출처 표시, 상업 이용 가능). API 이용 화면에 "이 서비스는 e-Stat API 기능을 사용하지만 내용은 국가가 보증하지 않음" 고지 필요.
사용: python3 collectors/intl_estat.py run [--max 400]
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import time
import urllib.parse
import urllib.request

API = "https://api.e-stat.go.jp/rest/3.0/app/json/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "intl", "estat")
SURVEYS = [("00400004", "図書館"), ("00400204", "")]   # (정부통계코드, 제목 낱말)
CREDIT = "このサービスは、政府統計総合窓口(e-Stat)のAPI機能を使用していますが、サービスの内容は国によって保証されたものではありません。"
LICENSE = "e-Stat 이용규약(출처: 政府統計の総合窓口 e-Stat, 文部科学省). 출처 표시 후 이용. " + CREDIT


def http(u, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data estat"}), timeout=timeout) as r:
        return r.read()


def call(get, path, key, tries=3, wait=3, **q):
    u = API + path + "?" + urllib.parse.urlencode({"appId": key, **q})
    last = ""
    for i in range(tries):
        try:
            return json.loads(get(u))
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def aslist(x):
    return x if isinstance(x, list) else ([] if x is None else [x])


def text(x):
    return x.get("$", "") if isinstance(x, dict) else (x or "")


def tables(get, key, code, word, wait=3):
    q = {"statsCode": code, "limit": 1000}
    if word:
        q["searchWord"] = word
    d = call(get, "getStatsList", key, wait=wait, **q)
    res = d.get("GET_STATS_LIST", {})
    st = res.get("RESULT", {}).get("STATUS")
    if st not in (0, "0"):
        raise RuntimeError(f"목록 {code}: {st} {res.get('RESULT', {}).get('ERROR_MSG', '')}")
    out = []
    for t in aslist(res.get("DATALIST_INF", {}).get("TABLE_INF")):
        out.append({"표ID": t.get("@id"), "조사": text(t.get("STATISTICS_NAME")), "제목": text(t.get("TITLE")),
                    "조사일": str(t.get("SURVEY_DATE", "")), "갱신일": str(t.get("UPDATED_DATE", "")), "정부통계코드": code})
    return out


def flatten(d):
    sd = d.get("GET_STATS_DATA", {}).get("STATISTICAL_DATA", {})
    labels = {}
    names = {}
    for obj in aslist(sd.get("CLASS_INF", {}).get("CLASS_OBJ")):
        oid = obj.get("@id")
        names[oid] = obj.get("@name", oid)
        labels[oid] = {c.get("@code"): c.get("@name", "") for c in aslist(obj.get("CLASS"))}
    rows, cols = [], []
    for v in aslist(sd.get("DATA_INF", {}).get("VALUE")):
        rec = {}
        for k, val in v.items():
            if k.startswith("@") and k not in ("@unit",):
                oid = k[1:]
                col = names.get(oid, oid)
                rec[col] = labels.get(oid, {}).get(val, val)
        rec["값"] = v.get("$", "")
        rec["단위"] = v.get("@unit", "")
        for c in rec:
            if c not in cols:
                cols.append(c)
        rows.append(rec)
    return cols, rows


def run(out=OUT, key=None, get=http, log=print, today=None, max_tables=400, wait=3):
    key = key or os.environ.get("ESTAT_APPID", "")
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    if not key:
        json.dump({"상태": "키 없음", "수집일": today}, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
        log("ESTAT_APPID 없음")
        return {"상태": "키 없음"}
    idxp = os.path.join(out, "index.csv")
    old = {}
    if os.path.exists(idxp):
        old = {r["표ID"]: r for r in csv.DictReader(open(idxp, encoding="utf-8-sig"))}
    skipped, done, index, empty = [], [], {}, []
    for code, word in SURVEYS:
        try:
            ts = tables(get, key, code, word, wait=wait)
        except Exception as e:  # noqa: BLE001
            if "該当データはありません" in str(e):   # 2026-12-03: '정상 종료, 해당 자료 없음'은 빈 목록이지 실패가 아님
                empty.append(f"{code}: 해당 자료 없음")
                continue
            skipped.append(str(e)[:150])
            continue
        for t in ts:
            tid = t["표ID"]
            p = os.path.join(out, f"{tid}.csv.gz")
            prev = old.get(tid, {})
            if prev.get("갱신일") == t["갱신일"] and os.path.exists(p):
                index[tid] = prev
                continue
            if len(done) >= max_tables:
                if prev:
                    index[tid] = prev
                continue
            try:
                cols, rows = flatten(call(get, "getStatsData", key, wait=wait, statsDataId=tid, metaGetFlg="Y", cntGetFlg="N", limit=100000))
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{tid}: {str(e)[:100]}")
                if prev:
                    index[tid] = prev
                continue
            if not rows:
                skipped.append(f"{tid}: 자료 없음")
                continue
            with gzip.open(p, "wt", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerows(rows)
            index[tid] = {**t, "줄 수": len(rows), "원천주소": f"https://www.e-stat.go.jp/dbview?sid={tid}", "받은날": today}
            done.append(tid)
            time.sleep(0.5)
    with open(idxp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["표ID", "정부통계코드", "조사", "제목", "조사일", "갱신일", "줄 수", "원천주소", "받은날"], extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(index.values(), key=lambda r: (r.get("정부통계코드", ""), r.get("조사일", ""), r["표ID"])))
    meta = {"원천": "e-Stat API(文部科学省 社会教育調査·学校図書館の現状に関する調査)", "원천주소": "https://www.e-stat.go.jp/", "수집일": today,
            "이용조건": LICENSE, "표": len(index), "이번에": len(done), "건너뜀": skipped[:40], "빈 목록": empty,
            "주의": "일본 회계·조사 기준(사회교육조사는 3년마다, 시설은 10월 1일·이용은 전년도). 한국 비교 때 정의 차이 확인",
            "상태": "일부" if skipped else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"e-Stat: 표 {len(index)}, 이번에 {len(done)}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--max", type=int, default=400)
    a = ap.parse_args()
    run(max_tables=a.max)
