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
# 2026-12-02 두 번째 실행: 시도만 주면 "시군구 코드(sggCode)는 필수 정보입니다" → 안내 화면 기본값 '전체'(00000)를 먼저 주고,
# 그래도 시군구를 요구하면 그 시도의 시군구마다 부른다(목록 catalog/schoolinfo_sgg.json, 안내 화면 선택지에서 뽑음)
SGG_ALL = "00000"
SGG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "schoolinfo_sgg.json")
NEED_SGG = re.compile(r"sggCode")
BUDGET = 20 * 60   # 초. 시군구마다 부르게 되면 오래 걸리므로 이만큼만 하고 나머지는 다음 실행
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


def load_sgg(path=SGG_FILE):
    try:
        return json.load(open(path, encoding="utf-8")).get("시도", {})
    except (OSError, ValueError):
        return {}


def fetch_sido(get, key, wait, sggs, **q):
    """시도 하나: 먼저 시군구 '전체', 시군구를 요구하면 시군구마다. (목록, 못 받은 까닭 목록, 첫 빈 응답) 을 돌려준다."""
    d = call(get, key, wait=wait, sggCode=SGG_ALL, **q)
    got = find_list(d)
    msg = "" if got else json.dumps(d, ensure_ascii=False)[:200].replace(key, "***")
    if got or not NEED_SGG.search(msg) or not sggs:
        return [dict(r, 시군구코드_조회=SGG_ALL) for r in got], ([msg] if msg else []), msg
    rows, notes = [], []
    for gc in sggs:
        try:
            d = call(get, key, wait=wait, sggCode=gc, **q)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{gc}: {str(e)[:80]}")
            continue
        g = find_list(d)
        if g:
            rows += [dict(r, 시군구코드_조회=gc) for r in g]
        else:
            m = json.dumps(d, ensure_ascii=False)[:120].replace(key, "***")
            if not re.search(r"없|존재하지 않|NO_DATA|0건|success", m, re.I):   # 그 구에 특수학교가 없는 것 등은 빈칸이지 실패가 아님
                notes.append(f"{gc}: {m}")
        time.sleep(0.2 if wait else 0)
    return rows, notes, msg


def holes(p, kn):
    """이미 받은 파일에 한 곳도 없는 시도(초·중·고만. 특수·각종은 없는 시도가 있을 수 있다).
    2026-12-29: 2024 초등·중학교 여섯 파일에 광주·전남(조회 코드 12)이 통째로 없음 — 옛 코드로 받은 뒤 지난 해라 다시 안 받았다. 원천은 최근 3년만 주므로 해가 바뀌면 못 채운다."""
    if kn not in ("초등", "중학교", "고등학교"):
        return []
    with open(p, encoding="utf-8-sig", newline="") as f:
        d = csv.DictReader(f)
        if "시도코드_조회" not in (d.fieldnames or []):
            return []
        have = {x["시도코드_조회"] for x in d}
    return [v for k, v in SIDOS.items() if k not in have]


def days_since(d, today):
    return (today - dt.date.fromisoformat(d)).days if d else 10 ** 6


def run(out=OUT, key=None, get=http_get, today=None, log=print, wait=3, sgg=None, budget=BUDGET, clock=time.monotonic):
    key = key or os.environ.get("SCHOOLINFO_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    if not key:
        log("SCHOOLINFO_KEY 없음")
        json.dump({"상태": "키 없음", "수집일": today.isoformat()}, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
        return {"상태": "키 없음"}
    counts, skipped, first_reply = {}, [], ""
    sgg = load_sgg() if sgg is None else sgg
    start, out_of_time = clock(), False
    try:
        _om = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
        got_on = {**{k: _om.get("수집일", "2000-01-01") for k in (_om.get("줄 수") or {})}, **(_om.get("받은 날") or {})}
    except (OSError, ValueError):
        _om, got_on = {}, {}
    stamp = {}
    for y in range(today.year - 2, today.year + 1):
        for kc, kn in KINDS.items():
            for dc, dn in DEPTHS.items():
                p = os.path.join(out, str(y), f"{kn}_{dn}.csv")
                gk = f"{y} {kn} {dn}"
                recent = gk in got_on and (today - dt.date.fromisoformat(got_on[gk])).days < 25
                again = os.path.exists(p) and y < today.year - 1 and days_since((_om.get("받은 날") or {}).get(gk), today) >= 25 and holes(p, kn)
                if os.path.exists(p) and not again and (y < today.year - 1 or recent):   # 2026-12-03: 올해·지난해 묶음을 매번 다시 받느라 20분 안에 못 넘어가던 것 → 25일 안에 받은 것은 건너뜀
                    continue
                if clock() - start > budget:
                    out_of_time = True
                    skipped.append(f"{y} {kn} {dn}: 시간 다 됨(다음 실행에서 이어서)")
                    continue
                rows, part = [], False
                for sc, sn in SIDOS.items():
                    try:
                        got, notes, msg = fetch_sido(get, key, wait, list(sgg.get(sc, {})), pbanYr=y, schulKndCode=kc, depthNo=dc, sidoCode=sc)
                    except Exception as e:  # noqa: BLE001
                        skipped.append(f"{y} {kn} {dn} {sn}: {str(e)[:100]}")
                        part = True
                        continue
                    if msg:
                        first_reply = first_reply or msg
                    for n in notes:
                        if not re.search(r"없|NO_DATA|0건|success", n, re.I):
                            skipped.append(f"{y} {kn} {dn} {sn}: {n}")
                            part = True
                    rows += [dict(r, 시도코드_조회=sc) for r in got]
                    time.sleep(0.3 if wait else 0)
                if not rows or part and os.path.exists(p) and y < today.year:
                    continue   # 다 못 받은 지난해 묶음은 예전 파일을 덮지 않는다
                if again:
                    with open(p, encoding="utf-8-sig", newline="") as f:
                        had = len({x.get("SCHUL_CODE") for x in csv.DictReader(f)})
                    if len({r.get("SCHUL_CODE") for r in rows}) < had:
                        skipped.append(f"{gk}: 다시 받은 학교가 앞 파일보다 적어 앞 파일을 둠")
                        continue
                    log(f"{gk}: {', '.join(again)} 이 없어 다시 받음 — 학교 {had:,} → {len({r.get('SCHUL_CODE') for r in rows}):,}")
                cols = []
                for r in rows:
                    cols += [k for k in r if k not in cols and not DROP.search(k)]
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                    w.writeheader()
                    w.writerows(rows)
                counts[f"{y} {kn} {dn}"] = len(rows)
                stamp[f"{y} {kn} {dn}"] = today.isoformat()
    old = {}
    try:
        old = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    # 2026-12-07: 앞선 실행이 남긴 파일인데 '줄 수'에 빠진 묶음(2024 초등·중학교 6개)은 파일에서 세어 채운다 — 현황판이 39/45로 멈춰 보였음
    disk = {}
    for y in range(today.year - 2, today.year + 1):
        for kn in KINDS.values():
            for dn in DEPTHS.values():
                p = os.path.join(out, str(y), f"{kn}_{dn}.csv")
                gk = f"{y} {kn} {dn}"
                if gk not in counts and gk not in (old.get("줄 수") or {}) and os.path.exists(p):
                    with open(p, encoding="utf-8-sig") as f:
                        disk[gk] = max(0, sum(1 for _ in f) - 1)
    meta = {"원천": "학교알리미 OpenAPI 학교도서관 현황(apiType 58)", "원천주소": "https://www.schoolinfo.go.kr/ng/go/pnnggo_a01_l0.do",
            "호출": BASE, "수집일": today.isoformat(), "이용조건": LICENSE, "분류": DEPTHS, "학교급": KINDS,
            "줄 수": {**disk, **old.get("줄 수", {}), **counts}, "받은 날": {**old.get("받은 날", {}), **stamp}, "건너뜀": skipped[:40], "빈 응답 예": first_reply,
            "주의": "최근 3년만 제공. 학교 이름은 기관이라 남기고 사람 이름·연락처 칸은 버림",
            "시간 다 됨": out_of_time, "이번에 받은 묶음": len(counts),   # 이어 달리기는 이 둘로 정한다(다시 받기는 묶음 수가 안 늘어 묶음 수로는 못 가림)
            "상태": "일부" if skipped else ("완료" if counts or disk or old.get("줄 수") else "자료 없음")}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"학교도서관: {len(counts)}묶음, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
