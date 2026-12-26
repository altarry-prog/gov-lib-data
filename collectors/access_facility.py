"""장애인편의시설 현황에서 도서관만 골라 편의시설(기구표) 유무를 남긴다 (H25 보강 12, 2026-12-07).

원천: 공공데이터포털 15092317 「한국사회보장정보원_장애인편의시설 현황」(이용허락범위 제한 없음, 키 DATA_GO_KR_KEY).
- 목록 기능: 포털 화면이 목록조회(35912) 설명을 보여 주지 않아 예전 판 이름 getDisConvFaclList 로 부른다(미확인).
  응답이 목록이 아니면 '목록 기능 확인 필요'로 남기고 응답 앞부분(키 가림)을 meta 에 적어 다음에 고친다.
- 기구표 기능: getFacInfoOpenApiJpEvalInfoList?wfcltId=… (명세 확인) → 경사로·승강기·장애인 화장실 등 목록.
- 남기는 칸: 시설ID·시설명·시설유형·시도·시군구·기구표(편의시설 목록). 주소 상세·좌표·대표자·연락처는 남기지 않는다.
결과: data/access_facility/library.csv, by_sigungu.csv(시군구별 도서관 수·편의시설별 갖춘 곳 수), meta.json
망 오류는 그 건만 건너뛰고 기록한 뒤 계속한다.
이어받기(2026-12-07): 다 받은 시도는 meta '끝난 시도'에, 기구표를 본 도서관은 library.csv '기구표확인'에 적어 다음 실행이 남은 것만 부른다.
by_sigungu.csv 의 '갖춘 도서관 수'는 기구표를 받은 도서관에서만 센다(2026-12-26). 한 곳도 못 받은 시군구와, 원천이 어느 도서관에도 낸 적 없는 기구는 0 이 아니라 빈칸.
몇 곳에서 센 것인지는 '기구표 받은 도서관 수' 줄에 적는다. 망 없이 다시 세기만: python3 collectors/access_facility.py --recount
앞선 실행의 줄은 지우지 않는다. 호출 한도(429)면 그 자리에서 멈춘다(계속 부르면 한도만 더 쓴다). 다 받은 뒤 25일이 지나면 처음부터 다시.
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
# 같은 기구를 원천이 달리 적은 이름(빈칸을 뗀 꼴 → 우리 이름). 빈칸만 다른 것은 적지 않아도 맞춘다
SAME = {"주출입문": "주출입구(문)", "주출입구높이차이제거(경사로)": "주출입구 높이차이 제거", "안내설비": "유도 및 안내설비"}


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
    if getattr(last, "code", None) == 429:
        raise Limit("호출 한도(429)")
    raise RuntimeError(redact(str(last), key)[:150])


class Limit(RuntimeError):
    """호출 한도(429)"""


REFRESH_DAYS = 25


def uniq_items(names):
    """기구 이름을 처음 나온 순서대로 한 번씩만(2026-12-17: 원천이 같은 기구 목록을 두세 번 되풀이해 줌 — 부천 송내 8종×2 등)."""
    seen, out = set(), []
    for n in names:
        n = (n or "").strip()
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


def item_name(n):
    """원천이 적은 기구 이름 → ITEMS 의 이름. 모르는 이름은 빈 글."""
    flat = re.sub(r"\s", "", n or "")
    return SAME.get(flat) or next((i for i in ITEMS if re.sub(r"\s", "", i) == flat), "")


def write_sigungu(rows, out, day):
    """시군구별 갖춘 곳 수. 기구표를 받은 도서관만 세고, 하나도 못 받은 시군구는 비운다. → meta 에 적을 것"""
    agg, seen, other = {}, set(), set()
    for r in rows:
        a = agg.setdefault((r["시도"], r["시군구"] or "(미상)"), {"도서관 수": 0, "기구표 받은 도서관 수": 0, "갖춤": {}})
        a["도서관 수"] += 1
        names = uniq_items((r.get("기구표") or "").split(","))
        if not names:
            continue                                  # 아직 안 물었거나 빈 답: 없는 것이 아니라 모르는 것(다시 받는 중인 곳은 앞서 받은 기구표로 셈)
        a["기구표 받은 도서관 수"] += 1
        got = {item_name(n) for n in names}
        other |= {n for n in names if not item_name(n)}
        seen |= got - {""}
        for i in got - {""}:
            a["갖춤"][i] = a["갖춤"].get(i, 0) + 1
    with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["시도", "시군구", "항목", "값", "기준일"])
        for (sd, sg), a in sorted(agg.items()):
            n = a["기구표 받은 도서관 수"]
            w.writerow([sd, sg, "도서관 수", a["도서관 수"], day])
            w.writerow([sd, sg, "기구표 받은 도서관 수", n, day])
            for i in ITEMS:
                w.writerow([sd, sg, f"{i} 갖춘 도서관 수", a["갖춤"].get(i, 0) if n and i in seen else "", day])
    note = {"기구표 받은 도서관": sum(a["기구표 받은 도서관 수"] for a in agg.values()),
            "기구표를 하나도 못 받은 시군구": sum(not a["기구표 받은 도서관 수"] for a in agg.values()), "기구표를 일부만 받은 시군구": sum(0 < a["기구표 받은 도서관 수"] < a["도서관 수"] for a in agg.values()),
            "원천이 낸 적 없는 기구(빈칸)": [i for i in ITEMS if i not in seen],
            "읽는 법": "by_sigungu.csv 의 '갖춘 도서관 수'는 '기구표 받은 도서관 수' 안에서 센 것. 빈칸은 0 이 아니라 모름(기구표를 못 받은 시군구, 원천이 낸 적 없는 기구). 나눌 때 분모는 '도서관 수'가 아니라 '기구표 받은 도서관 수'",
            "이름 맞춤": "같은 기구를 달리 적은 이름을 합침: " + ", ".join(f"{k}→{v}" for k, v in SAME.items()) + ". '주출입문'·'안내설비' 꼴로 온 도서관은 여덟 기구가 모두 똑같이 적혀 있어 실제 갖춤이 아니라 서식일 수 있음(확인 못 함)"}
    if other:
        note["세지 않은 기구 이름"] = sorted(other)
    return note


def recount(out=OUT, log=print):
    """받아 둔 library.csv 로 시군구 표만 다시 센다(망 요청 없음). 기준일은 받은 날 그대로."""
    with open(os.path.join(out, "library.csv"), encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    with open(os.path.join(out, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    meta.update(write_sigungu(rows, out, meta["수집일"]))
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"장애인편의시설 다시 셈: 도서관 {len(rows)}곳 가운데 기구표 {meta['기구표 받은 도서관']}곳")
    return meta


def load_prev(out, today):
    """앞선 실행의 (도서관 줄, 끝난 시도). 다 받고 25일이 지났으면 줄은 지키고 시도·기구표는 처음부터."""
    try:
        with open(os.path.join(out, "library.csv"), encoding="utf-8-sig", newline="") as f:
            libs = {r["시설ID"]: dict(r) for r in csv.DictReader(f) if r.get("시설ID")}
    except OSError:
        libs = {}
    try:
        with open(os.path.join(out, "meta.json"), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        m = {}
    for r in libs.values():
        if r.get("기구표"):
            r["기구표"] = ", ".join(uniq_items(r["기구표"].split(",")))   # 앞서 받은 되풀이도 다시 받지 않고 정리
        if r.get("기구표") and not r.get("기구표확인"):
            r["기구표확인"] = m.get("수집일", "")
    done = dict(m.get("끝난 시도") or {})
    last = max(done.values(), default="")
    if m.get("상태") == "성공" and last and (today - dt.date.fromisoformat(last)).days >= REFRESH_DAYS:
        done = {}
        for r in libs.values():
            r["기구표확인"] = ""
    return libs, done


def sgg_of(addr, sido):
    m = re.search(r"(\S+[시군구])(?:\s|$)", (addr or "").replace(sido, "", 1).strip())
    return m.group(1) if m else ""


def run(out=OUT, key=None, get=http_get, minutes=40, today=None, log=print, wait=3):
    key = key or os.environ.get("DATA_GO_KR_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    meta = {"자료": "장애인편의시설 현황 중 도서관(편의시설 기구표)", "원천": "https://www.data.go.kr/data/15092317/openapi.do", "수집일": today.isoformat(),
            "이용조건": "공공데이터포털 이용허락범위 제한 없음(출처: 한국사회보장정보원)", "뺀 칸": "상세 주소·좌표·대표자·연락처",
            "비고": "기구표: 원천(getFacInfoOpenApiJpEvalInfoList)이 한 시설에 같은 기구 목록을 순서만 바꿔 여러 항목으로 줌(쪽 넘김·합치기 탓 아님) → 기구 이름을 한 번씩만 남김(2026-12-17)"}
    if not key:
        meta["상태"] = "키 없음"
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    t0, fails, probe, limit = time.time(), [], "", False
    libs, done = load_prev(out, today)
    have = {r["시도"] for r in libs.values()}
    left = sorted((s for s in SIDOS if s not in done), key=lambda s: s in have)   # 한 곳도 없는 시도 먼저
    for sido in left:
        if limit:
            break
        page, seen, ok = 1, set(), False
        while page <= 400:
            if time.time() - t0 > minutes * 45:   # 시간의 1/4은 기구표 몫
                fails.append(f"{sido} {page}쪽: 시간 다 됨")
                break
            try:
                txt = call(get, key, "getDisConvFaclList", siDoNm=sido, pageNo=page, numOfRows=500, wait=wait)
            except Limit as e:
                fails.append(f"{sido} {page}쪽: {e}")
                limit = True
                break
            except Exception as e:  # noqa: BLE001
                fails.append(f"{sido} {page}쪽: {e}")
                break
            try:
                rows = items_of(txt)
            except Exception:  # noqa: BLE001
                rows = []
            if not rows:
                probe = probe or redact(txt, key)[:300]
                ok = page > 1   # 앞쪽을 받았으면 빈 쪽은 끝, 첫 쪽부터 비었으면 다음에 다시
                break
            for r in rows:
                nm = r.get("faclNm", "")
                if LIB.search(nm) and r.get("wfcltId"):
                    seen.add(r["wfcltId"])
                    old = libs.get(r["wfcltId"], {})
                    libs[r["wfcltId"]] = {"기구표": old.get("기구표", ""), "기구표확인": old.get("기구표확인", ""), "시설ID": r["wfcltId"], "시설명": nm, "시설유형": r.get("faclTyCd", "") or r.get("faclTyNm", ""), "시도": sido,
                                          "시군구": sgg_of(r.get("lcMnad", "") or r.get("addr", ""), sido)}
            if len(rows) < 500:
                ok = True
                break
            page += 1
            time.sleep(0.3 if wait else 0)
        if ok:
            done[sido] = today.isoformat()
            for k in [k for k, r in libs.items() if r["시도"] == sido and k not in seen]:   # 끝까지 받은 시도만 원천에서 빠진 곳을 뺀다
                del libs[k]
    for lid, row in list(libs.items()):
        if limit:
            break
        if row.get("기구표확인"):
            continue
        if time.time() - t0 > minutes * 60:
            fails.append("시간 다 됨(기구표)")
            break
        try:
            its = items_of(call(get, key, "getFacInfoOpenApiJpEvalInfoList", wfcltId=lid, wait=wait))
            row["기구표"] = ", ".join(uniq_items(n for x in its for n in (x.get("evalInfo") or "").split(",")))
            row["기구표확인"] = today.isoformat()
        except Limit as e:
            fails.append(f"기구표 {lid}: {e}")
            limit = True
        except Exception as e:  # noqa: BLE001
            fails.append(f"기구표 {lid}: {e}")
        time.sleep(0.2 if wait else 0)
    rows = sorted(libs.values(), key=lambda r: (r["시도"], r["시군구"], r["시설명"]))
    with open(os.path.join(out, "library.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["시설ID", "시설명", "시설유형", "시도", "시군구", "기구표", "기구표확인"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    meta.update(write_sigungu(rows, out, today.isoformat()))
    wait_sido = [s for s in SIDOS if s not in done]
    wait_item = sum(1 for r in rows if not r.get("기구표확인"))
    meta.update({"끝난 시도": done, "남은 시도": wait_sido, "기구표 남은 도서관": wait_item})
    meta.update({"도서관": len(rows), "실패": fails[:30], "상태": ("목록 기능 확인 필요" if not rows and probe else ("일부" if fails or wait_sido or wait_item else "성공"))})
    if probe:
        meta["목록 응답 앞부분"] = probe
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"장애인편의시설 도서관: {len(rows)}곳, 실패 {len(fails)}, 상태 {meta['상태']}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=40)
    ap.add_argument("--recount", action="store_true", help="받아 둔 library.csv 로 시군구 표만 다시 셈")
    a = ap.parse_args()
    recount() if a.recount else run(minutes=a.minutes)
