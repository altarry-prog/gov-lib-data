"""KOPIS(공연예술통합전산망) 지역별·장르별 공연 통계를 달마다 모아 시계열로 쌓는다.

원천: KOPIS 오픈API prfstsArea(지역별), prfstsCate(장르별). 키 KOPIS_KEY(환경변수, 기록에서 가림).
결과: data/kopis/area_monthly.csv(연월·지역·공연건수·상연횟수·매출액·관객수 등), genre_monthly.csv, meta.json
이미 받은 달은 다시 받지 않는다(지난 2달은 늦게 고쳐질 수 있어 다시 받음).
"""
import argparse, csv, datetime as dt, json, os, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

BASE = "http://www.kopis.or.kr/openApi/restful/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "kopis")
NAMES = {"prfprocnt": "공연건수", "prfdtcnt": "상연횟수", "amount": "매출액", "nmrs": "예매수", "totnmrs": "총티켓판매수",
         "seatcnt": "좌석수", "prfcnt": "개막편수", "nmrcancl": "취소수", "fcltycnt": "공연시설수", "prfplccnt": "공연장수", "area": "지역", "cate": "장르"}

# 2026-12-24: 지역 표에 시도 줄과 그것을 묶은 줄(경기/인천·경상도…)·합계 줄이 함께 와서, 그대로 더하면 세 번 센다 → '지역 구분' 칸으로 가른다
GROUPS = {"경기/인천", "경상도", "전라도", "충청도"}


def area_kind(name):
    return "합계" if name == "합계" else "묶음" if name in GROUPS or "/" in name else "시도"


def fetch(op, key, st, ed, get=None, tries=3):
    u = BASE + op + "?" + urllib.parse.urlencode({"service": key, "stdate": st, "eddate": ed})
    for i in range(tries):
        try:
            if get:
                b = get(u)
            else:
                with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=60) as r:
                    b = r.read()
            root = ET.fromstring(b)
            return [{NAMES.get(c.tag, c.tag): (c.text or "").strip() for c in item} for item in root]
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***")
            time.sleep(3 * (i + 1))
    raise RuntimeError(last)


def months(start, end):
    y, m = start
    while (y, m) <= end:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def last_day(y, m):
    return (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).day


def load(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def run(out=OUT, key=None, start=(2020, 1), today=None, get=None, log=print):
    key = key or os.environ.get("KOPIS_KEY", "")
    today = today or dt.date.today()
    end = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    os.makedirs(out, exist_ok=True)
    res = {}
    for op, fn, kind in (("prfstsArea", "area_monthly.csv", "지역"), ("prfstsCate", "genre_monthly.csv", "장르")):
        p = os.path.join(out, fn)
        rows = load(p)
        have = {r["연월"] for r in rows}
        recent = {f"{y}-{m:02d}" for y, m in list(months(start, end))[-2:]}
        rows = [r for r in rows if r["연월"] not in recent]
        fails = []
        for y, m in months(start, end):
            ym = f"{y}-{m:02d}"
            if ym in have and ym not in recent:
                continue
            try:
                got = fetch(op, key, f"{y}{m:02d}01", f"{y}{m:02d}{last_day(y, m):02d}", get=get)
            except Exception as e:  # noqa: BLE001
                fails.append(f"{ym}: {str(e)[:80]}")
                continue
            rows += [{"연월": ym, **g} for g in got]
            time.sleep(0.3)
        for r in rows:   # 앞서 받은 줄도 칸 이름을 맞춘다
            if "prfplccnt" in r:
                r["공연장수"] = r.pop("prfplccnt") or r.get("공연장수", "")
            if kind == "지역":
                r["지역 구분"] = area_kind(r.get("지역", ""))
        cols = ["연월", kind] + sorted({k for r in rows for k in r} - {"연월", kind})
        rows.sort(key=lambda r: (r["연월"], r.get(kind, "")))
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader(); w.writerows(rows)
        res[fn] = {"줄": len(rows), "달": len({r['연월'] for r in rows}), "실패": fails}
        log(fn, res[fn]["줄"], "줄", res[fn]["달"], "달", "실패", len(fails))
    meta = {"자료": "KOPIS 공연 통계(지역별·장르별, 월별)", "원천": "https://www.kopis.or.kr/por/cs/openapi/openApiInfo.do", "호출": [BASE + "prfstsArea", BASE + "prfstsCate"],
            "수집일": today.isoformat(), "기준일": f"{end[0]}-{end[1]:02d}까지 월별(최근 2달은 다시 받아 고침)", "이용조건": "KOPIS 오픈API 이용약관(출처: 공연예술통합전산망 KOPIS 표시)",
            "상태": "일부" if any(v["실패"] for v in res.values()) else "성공", "결과": res, "칸 뜻": NAMES,
            "더할 때": "area_monthly.csv 는 '지역 구분'이 '시도'인 줄만 더한다('묶음'은 시도를 묶은 줄, '합계'는 전국). 강원도·제주도는 묶음과 시도가 같아 한 줄뿐이라 시도로 둔다",
            "미확인": "공연장수(prfplccnt)는 칸 이름으로 본 뜻, 원천 명세와는 아직 대조 안 함"}
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--start", default="2020-01"); a = ap.parse_args()
    y, m = map(int, a.start.split("-"))
    run(start=(y, m))
