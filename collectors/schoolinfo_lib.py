"""학교알리미 OPEN API — 학교도서관 현황(apiType 58) (2026-12-02).

원천: https://www.schoolinfo.go.kr/ng/go/pnnggo_a01_l0.do  키 SCHOOLINFO_KEY(Secrets, 기록에서 가림)
요청: http://www.schoolinfo.go.kr/openApi.do?apiKey=&apiType=58&pbanYr=YYYY&schulKndCode=02|03|04|05|07&depthNo=10|20|30
  depthNo 10 자료보유 / 20 운영현황 / 30 이용현황. 최근 3년만 제공(그 이전은 에듀데이터서비스 신청).
결과: data/schoollib/<공시연도>/<학교급>_<분류>.csv (학교마다 한 줄, 원천 칸 그대로 — 학교는 기관이라 이름 남김),
      meta.json(연도·학교급·분류별 줄 수). 사람 이름·연락처 칸이 보이면 버린다.
지난 공시연도는 한 번 받으면 다시 안 받는다(올해·작년은 매번). 망 오류는 그 묶음만 건너뛰고 기록.
이용허락: 출처표시(학교알리미 OpenAPI 안내).
사용: python3 collectors/schoolinfo_lib.py run
"""
import csv
import datetime as dt
import json
import os
import re
import time
import urllib.parse
import urllib.request

BASE = "https://www.schoolinfo.go.kr/openApi.do"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "schoollib")
KINDS = {"02": "초등", "03": "중학교", "04": "고등학교", "05": "특수", "07": "각종"}
DEPTHS = {"10": "자료보유", "20": "운영현황", "30": "이용현황"}
# 2026-12-02 첫 실행: "시도 코드(sidoCode)는 필수 정보입니다" → 시도마다 불러 합친다(학교알리미 안내 화면의 선택지)
SIDOS = {"11": "서울", "12": "전남광주", "26": "부산", "27": "대구", "28": "인천", "30": "대전", "31": "울산", "36": "세종",
         "41": "경기", "43": "충북", "44": "충남", "47": "경북", "48": "경남", "50": "제주", "51": "강원", "52": "전북"}
DROP = re.compile(r"전화|팩스|FAX|TEL|이메일|EMAIL|담당자|성명|_NM_PSN|CHRG", re.I)
LICENSE = "학교알리미 공시정보 OpenAPI(출처: 교육부·한국교육학술정보원 학교알리미). 출처표시 후 자유 이용"


def http_get(u, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data schoolinfo"}), timeout=timeout) as r:
        return r.read()


def find_list(d):
    if isinstance(d, list) and d and all(isinstance(x, dict) for x in d):
        return d
    if isinstance(d, dict):
        for v in d.values():
            got = find_list(v)
            if got:
                return got
    return []


def call(get, key, tries=3, wait=3, **q):
    u = BASE + "?" + urllib.parse.urlencode({"apiKey": key, "apiType": "58", **q})
    last = ""
    for i in range(tries):
        try:
            raw = get(u)
            d = json.loads(raw)
            if isinstance(d, str):
                d = json.loads(d)
            return d
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


CODES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "codes", "sigungu.csv")
# 학교알리미 시도 코드 → 행정 시군구 코드 앞 두 자리(통합·개편 시도는 옛 코드도 함께)
SGG_PREFIX = {"12": ("12", "29", "46"), "51": ("42", "51"), "52": ("45", "52")}


def sgg_codes(sido, path=CODES):
    pre = SGG_PREFIX.get(sido, (sido,))
    try:
        with open(path, encoding="utf-8-sig") as f:
            return sorted({r["시군구코드"] for r in csv.DictReader(f) if str(r.get("시군구코드", "")).startswith(pre)})
    except OSError:
        return []


def run(out=OUT, key=None, get=http_get, today=None, log=print, wait=3):
    key = key or os.environ.get("SCHOOLINFO_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    if not key:
        log("SCHOOLINFO_KEY 없음")
        json.dump({"상태": "키 없음", "수집일": today.isoformat()}, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
        return {"상태": "키 없음"}
    counts, skipped, first_reply = {}, [], ""
    for y in range(today.year - 2, today.year + 1):
        for kc, kn in KINDS.items():
            for dc, dn in DEPTHS.items():
                p = os.path.join(out, str(y), f"{kn}_{dn}.csv")
                if y < today.year - 1 and os.path.exists(p):
                    continue
                rows = []
                for sc, sn in SIDOS.items():
                    try:
                        d = call(get, key, wait=wait, pbanYr=y, schulKndCode=kc, depthNo=dc, sidoCode=sc)
                    except Exception as e:  # noqa: BLE001
                        skipped.append(f"{y} {kn} {dn} {sn}: {str(e)[:100]}")
                        continue
                    got = find_list(d)
                    if not got and "sggCode" in json.dumps(d, ensure_ascii=False):
                        # 2026-12-03: 큰 시도(서울·경기 등)는 시군구 코드까지 필수 → 그 시도의 시군구마다 불러 합친다
                        got = []
                        for gc in sgg_codes(sc):
                            try:
                                dd = call(get, key, wait=wait, pbanYr=y, schulKndCode=kc, depthNo=dc, sidoCode=sc, sggCode=gc)
                            except Exception as e:  # noqa: BLE001
                                skipped.append(f"{y} {kn} {dn} {sn} {gc}: {str(e)[:80]}")
                                continue
                            got += [dict(r, 시군구코드_조회=gc) for r in find_list(dd)]
                            time.sleep(0.2 if wait else 0)
                    if not got:
                        msg = json.dumps(d, ensure_ascii=False)[:200].replace(key, "***")
                        first_reply = first_reply or msg
                        if not re.search(r"없|NO_DATA|0건|success", msg, re.I):
                            skipped.append(f"{y} {kn} {dn} {sn}: {msg}")
                        continue
                    rows += [dict(r, 시도코드_조회=sc) for r in got]
                    time.sleep(0.3 if wait else 0)
                if not rows:
                    continue
                cols = []
                for r in rows:
                    cols += [k for k in r if k not in cols and not DROP.search(k)]
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                    w.writeheader()
                    w.writerows(rows)
                counts[f"{y} {kn} {dn}"] = len(rows)
    old = {}
    try:
        old = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    meta = {"원천": "학교알리미 OpenAPI 학교도서관 현황(apiType 58)", "원천주소": "https://www.schoolinfo.go.kr/ng/go/pnnggo_a01_l0.do",
            "호출": BASE, "수집일": today.isoformat(), "이용조건": LICENSE, "분류": DEPTHS, "학교급": KINDS,
            "줄 수": {**old.get("줄 수", {}), **counts}, "건너뜀": skipped[:40], "빈 응답 예": first_reply,
            "주의": "최근 3년만 제공. 학교 이름은 기관이라 남기고 사람 이름·연락처 칸은 버림",
            "상태": "일부" if skipped else ("완료" if counts else "자료 없음")}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"학교도서관: {len(counts)}묶음, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
