"""장애인편의시설 현황에서 도서관만 골라 편의시설(기구표) 유무를 남긴다 (H25 보강 12, 2026-12-07).

원천: 공공데이터포털 15092317 「한국사회보장정보원_장애인편의시설 현황」(이용허락범위 제한 없음, 키 DATA_GO_KR_KEY).
- 목록 기능: 포털 화면이 목록조회(35912) 설명을 보여 주지 않아 예전 판 이름 getDisConvFaclList 로 부른다(미확인).
  응답이 목록이 아니면 '목록 기능 확인 필요'로 남기고 응답 앞부분(키 가림)을 meta 에 적어 다음에 고친다.
- 기구표 기능: getFacInfoOpenApiJpEvalInfoList?wfcltId=… (명세 확인) → 경사로·승강기·장애인 화장실 등 목록.
- 남기는 칸: 시설ID·시설명·시설유형·시도·시군구·기구표(편의시설 목록). 주소 상세·좌표·대표자·연락처는 남기지 않는다.
결과: data/access_facility/library.csv, by_sigungu.csv(시군구별 도서관 수·편의시설별 갖춘 곳 수), meta.json
망 오류는 그 건만 건너뛰고 기록한 뒤 계속한다.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
BASE = "https://apis.data.go.kr/B554287/DisabledPersonConvenientFacility/"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "access_facility")
SIDOS = ["서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시", "울산광역시", "세종특별자치시", "경기도",
         "강원특별자치도", "충청북도", "충청남도", "전북특별자치도", "전라남도", "경상북도", "경상남도", "제주특별자치도"]
LIB = re.compile(r"도서관|도서실|책방|북카페")
ITEMS = ["주출입구 접근로", "주출입구 높이차이 제거", "주출입구(문)", "승강기", "장애인사용가능화장실", "장애인전용주차구역", "점자블록", "유도 및 안내설비",
         "경사로", "장애인사용가능객실", "관람석/열람석", "접수대 및 작업대", "매표소/판매기/음료대", "피난설비", "임산부휴게시설"]


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def redact(s, key):
    for v in {key, urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key)} - {""}:
        s = s.replace(v, "***")
    return s


def items_of(text):
    """XML/JSON 응답에서 item 묶음을 사전 목록으로."""
    text = text.strip()
    if text.startswith("{"):
        d = json.loads(text)
        def walk(x):
            if isinstance(x, list) and x and isinstance(x[0], dict):
                return x
            if isinstance(x, dict):
                for k in ("item", "items", "servList", "list", "row"):
                    if k in x:
                        v = x[k]
                        v = [v] if isinstance(v, dict) else v
                        r = walk(v) if not (isinstance(v, list) and v and isinstance(v[0], dict)) else v
                        if r:
                            return r
                for v in x.values():
                    r = walk(v)
                    if r:
                        return r
            return []
        return walk(d)
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text)
    out = []
    for tag in ("servList", "item", "row"):
        for it in root.iter(tag):
            if len(list(it)):
                out.append({c.tag: (c.text or "").strip() for c in it})
        if out:
            break
    return out


def call(get, key, op, tries=3, wait=3, **q):
    u = BASE + op + "?" + urllib.parse.urlencode({"serviceKey": key, **q})
    last = None
    for i in range(tries):
        try:
            return get(u)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(redact(str(last), key)[:150])


def sgg_of(addr, sido):
    m = re.search(r"(\S+[시군구])(?:\s|$)", (addr or "").replace(sido, "", 1).strip())
    return m.group(1) if m else ""


def run(out=OUT, key=None, get=http_get, minutes=40, today=None, log=print, wait=3):
    key = key or os.environ.get("DATA_GO_KR_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    meta = {"자료": "장애인편의시설 현황 중 도서관(편의시설 기구표)", "원천": "https://www.data.go.kr/data/15092317/openapi.do", "수집일": today.isoformat(),
            "이용조건": "공공데이터포털 이용허락범위 제한 없음(출처: 한국사회보장정보원)", "뺀 칸": "상세 주소·좌표·대표자·연락처"}
    if not key:
        meta["상태"] = "키 없음"
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    t0, libs, fails, probe = time.time(), {}, [], ""
    lp, mp = os.path.join(out, "library.csv"), os.path.join(out, "meta.json")
    if os.path.exists(lp):   # 이어받기(2026-12-07: 하루 호출 한도 429 로 시도 14곳이 빠짐)
        libs = {r["시설ID"]: r for r in csv.DictReader(open(lp, encoding="utf-8-sig"))}
    old_meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    done = set(old_meta.get("다 받은 시도") or []) if old_meta.get("수집일", "")[:7] == today.isoformat()[:7] else set()
    if not done:
        libs = {k: v for k, v in libs.items() if v.get("기구표")}   # 새 달이면 목록을 다시 받되, 받아 둔 기구표는 쓴다
        keep_eval = {k: v.get("기구표") for k, v in libs.items()}
        libs = {}
    else:
        keep_eval = {}
    limited = False
    for sido in SIDOS:
        if sido in done or limited:
            continue
        page, ok = 1, True
        while page <= 400:
            if time.time() - t0 > minutes * 60:
                fails.append("시간 다 됨")
                break
            try:
                txt = call(get, key, "getDisConvFaclList", siDoNm=sido, pageNo=page, numOfRows=500, wait=wait)
            except Exception as e:  # noqa: BLE001
                fails.append(f"{sido} {page}쪽: {e}")
                ok, limited = False, "429" in str(e)
                break
            try:
                rows = items_of(txt)
            except Exception:  # noqa: BLE001
                rows = []
            if not rows:
                probe = probe or redact(txt, key)[:300]
                break
            for r in rows:
                nm = r.get("faclNm", "")
                if LIB.search(nm) and r.get("wfcltId"):
                    libs[r["wfcltId"]] = {"기구표": keep_eval.get(r["wfcltId"], ""), **{"시설ID": r["wfcltId"], "시설명": nm, "시설유형": r.get("faclTyCd", "") or r.get("faclTyNm", ""), "시도": sido,
                                          "시군구": sgg_of(r.get("lcMnad", "") or r.get("addr", ""), sido)}}
            if len(rows) < 500:
                break
            page += 1
        if ok and not (fails and fails[-1] == "시간 다 됨"):
            done.add(sido)
            time.sleep(1 if wait else 0)
    for lid, row in list(libs.items()):
        if row.get("기구표") or limited:
            continue
        if time.time() - t0 > minutes * 60:
            fails.append("시간 다 됨(기구표)")
            break
        try:
            its = items_of(call(get, key, "getFacInfoOpenApiJpEvalInfoList", wfcltId=lid, wait=wait))
            row["기구표"] = ", ".join(x.get("evalInfo", "") for x in its if x.get("evalInfo"))
        except Exception as e:  # noqa: BLE001
            fails.append(f"기구표 {lid}: {e}")
            if "429" in str(e):
                limited = True
        time.sleep(1 if wait else 0)
    rows = sorted(libs.values(), key=lambda r: (r["시도"], r["시군구"], r["시설명"]))
    with open(os.path.join(out, "library.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["시설ID", "시설명", "시설유형", "시도", "시군구", "기구표"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    agg = {}
    for r in rows:
        k = (r["시도"], r["시군구"] or "(미상)")
        a = agg.setdefault(k, {"도서관 수": 0, **{i: 0 for i in ITEMS}})
        a["도서관 수"] += 1
        for i in ITEMS:
            a[i] += i in (r.get("기구표") or "")
    with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["시도", "시군구", "항목", "값", "기준일"])
        for (sd, sg), a in sorted(agg.items()):
            for k, v in a.items():
                w.writerow([sd, sg, k if k == "도서관 수" else f"{k} 갖춘 도서관 수", v, today.isoformat()])
    meta.update({"도서관": len(rows), "실패": fails[:30], "다 받은 시도": [x for x in SIDOS if x in done],
                 "기구표 받은 곳": sum(1 for r in rows if r.get("기구표")), "호출 한도에 걸림": bool(limited), "상태": ("목록 기능 확인 필요" if not rows and probe else ("일부" if (fails or len(done) < len(SIDOS)) else "성공"))})
    if probe:
        meta["목록 응답 앞부분"] = probe
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"장애인편의시설 도서관: {len(rows)}곳, 실패 {len(fails)}, 상태 {meta['상태']}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=40)
    run(minutes=ap.parse_args().minutes)
