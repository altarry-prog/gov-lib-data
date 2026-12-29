"""학교알리미 OPEN API — 학교도서관 말고 다섯 항목(2026-12-29, 수집-요청 2026-12-22).

원천은 최근 3년만 준다. 해가 바뀌면 가장 오래된 해가 사라지므로 **오래된 해부터** 받아 쌓는다.
- 09 학년별·학급별 학생수 / 59 방과후학교 / 56 동아리 활동 / 20 학교시설 개방 / 27 학교회계 예·결산서(국공립)
- 요청 칸과 학교급은 안내 화면(https://www.schoolinfo.go.kr/ng/go/pnnggo_a01_l0.do, 2026-12-29 봄)대로. 27 은 분류 둘(depthNo 10 예산·20 결산, depthNo2 1~4)이 더 필요하다.
- 칸 이름표: https://www.schoolinfo.go.kr/download/OpenAPI_Output.xlsx
결과: data/schoolinfo/<공시연도>/<학교급>_<항목>.csv.gz (학교마다 한 줄. 학교는 기관이라 이름을 남기고 사람 이름·연락처 칸은 버림),
      by_sigungu.csv(가장 새 해의 시군구 합), meta.json. 키 SCHOOLINFO_KEY(기록에서 가림).
다 받은 묶음은 다시 받지 않는다(올해 것만 25일 뒤 다시). 한 시군구가 끊기면 그 묶음은 '못 채움'으로 남겨 다음 실행이 다시 받는다.
사용: python3 collectors/schoolinfo_more.py --minutes 100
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
import schoolinfo_lib as L  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "schoolinfo")
LEVEL = {**L.KINDS, "06": "그외"}
# (apiType, 이름, 학교급, 더 붙이는 조건)
ITEMS = [("09", "학생수", ("02", "03", "04", "05", "06", "07"), {}),
         ("59", "방과후학교", ("02", "03", "04", "05"), {}),
         ("56", "동아리", ("02", "03", "04"), {}),
         ("20", "시설개방", ("02", "03", "04", "05", "07"), {})]
ITEMS += [("27", n, ("02", "03", "04", "05", "07"), {"depthNo": a, "depthNo2": b})
          for n, a, b in (("회계_세출결산", "20", "4"), ("회계_세입결산", "20", "3"), ("회계_세출예산", "10", "2"), ("회계_세입예산", "10", "1"))]
SKIP_COL = re.compile(r"^(ATPT_OFCDC_ORG_CODE|JU_ORG_CODE|LCTN_SC_CODE)$")
SUMS = {"학생수": {"COL_S_SUM": "학생 수", "COL_C_SUM": "학급 수"}, "방과후학교": {"ASL_PTPT_STDNT_FGR": "방과후학교 참여 학생 수"},
        "동아리": {"STDNT_SLCTL_FGR": "학생 자율동아리 참여 학생 수"}}


def load(p):
    with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def save(p, rows):
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols and not L.DROP.search(k) and not SKIP_COL.search(k)]
    cols.sort(key=lambda c: (c not in ("SCHUL_CODE", "SCHUL_NM", "ADRCD_CD", "ADRCD_NM"), c))
    t = io.StringIO()
    w = csv.DictWriter(t, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(sorted(rows, key=lambda r: str(r.get("SCHUL_CODE", ""))))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as f:   # 내용이 같으면 파일도 같게
        f.write(t.getvalue().encode("utf-8-sig"))
    os.replace(p + ".tmp", p)


def one_each(rows):
    """나뉜 시(화성시 등)는 시 코드와 구 코드로 두 번 온다 → 학교 번호마다 하나."""
    seen = {}
    for i, r in enumerate(rows):
        seen.setdefault(r.get("SCHUL_CODE") or f"줄{i}", r)
    return list(seen.values())


def num(v):
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def by_sigungu(out, years):
    """가장 새 해의 시군구 합. 공시에서 뺀 학교(PBAN_EXCP_YN=Y)는 세지 않는다."""
    agg = {}
    for item, cols in SUMS.items():
        for y in sorted(years, reverse=True):
            files = [(kn, os.path.join(out, str(y), f"{kn}_{item}.csv.gz")) for kn in LEVEL.values()]
            files = [(kn, p) for kn, p in files if os.path.exists(p)]
            if not files:
                continue
            for kn, p in files:
                for r in load(p):
                    code, name = str(r.get("ADRCD_CD") or "")[:5], (r.get("ADRCD_NM") or "").split(" ", 1)
                    if r.get("PBAN_EXCP_YN") == "Y" or len(code) != 5:
                        continue
                    for c, label in cols.items():
                        v = num(r.get(c))
                        if v is not None:
                            k = (name[0], name[1] if len(name) > 1 else "", code, f"{kn} {label}", f"{y}년 공시")
                            agg[k] = agg.get(k, 0) + v
            break
    with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["시도", "시군구", "시군구코드", "항목", "값", "기준일"])
        w.writerows([a, b, c, k, int(v) if v == int(v) else v, d] for (a, b, c, k, d), v in sorted(agg.items()))
    return len(agg)


def run(out=OUT, key=None, get=L.http_get, today=None, log=print, wait=3, sgg=None, minutes=100, clock=time.monotonic):
    key = key or os.environ.get("SCHOOLINFO_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    mp = os.path.join(out, "meta.json")
    try:
        with open(mp, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    if not key:
        log("SCHOOLINFO_KEY 없음")
        return {"상태": "키 없음"}
    sgg = L.load_sgg() if sgg is None else sgg
    counts, stamp = dict(old.get("줄 수") or {}), dict(old.get("받은 날") or {})
    start, bad, late, got_n = clock(), [], 0, 0
    years = range(today.year - 2, today.year + 1)
    for y in years:                       # 오래된 해부터
        for api, item, kinds, more in ITEMS:
            for kc in kinds:
                kn = LEVEL[kc]
                g = f"{y} {kn} {item}"
                p = os.path.join(out, str(y), f"{kn}_{item}.csv.gz")
                if g in stamp and (y < today.year or L.days_since(stamp[g], today) < 25):
                    continue
                if clock() - start > minutes * 60:
                    late += 1
                    continue
                rows, holes, said = [], [], ""
                for sc, sn in L.SIDOS.items():
                    try:
                        part, notes, msg = L.fetch_sido(get, key, wait, list(sgg.get(sc, {})), apiType=api, pbanYr=y, schulKndCode=kc, sidoCode=sc, **more)
                    except Exception as e:  # noqa: BLE001  한 시도가 끊겨도 다음으로
                        holes.append(f"{sn}: {str(e)[:80]}")
                        continue
                    said = said or msg
                    holes += [f"{sn} {n}" for n in notes if not re.search(r"없|존재하지 않|NO_DATA|0건|success", n, re.I)]
                    rows += part
                    time.sleep(0.2 if wait else 0)
                rows = one_each(rows)
                if rows and not (os.path.exists(p) and len(rows) < counts.get(g, 0)):   # 덜 받은 것으로 앞 파일을 덮지 않는다
                    save(p, rows)
                    counts[g] = len(rows)
                    got_n += 1
                if not rows and not holes and not any(v for k, v in counts.items() if k.startswith(f"{y} ")):
                    holes = [f"그 해에 받은 것이 하나도 없음: {said[:80]}"]   # 열쇠가 막힌 답도 '없음'으로 읽힐 수 있어 다 받은 것으로 치지 않는다
                if holes:
                    bad.append(f"{g}: 못 채움 {len(holes)}곳 — {holes[0]}".replace(key, "***")[:200])
                else:
                    stamp[g] = today.isoformat()
                    counts.setdefault(g, 0)
                log(f"{g}: {len(rows):,}줄" + (f", 못 채움 {len(holes)}곳" if holes else "") + (f" ({said[:80]})" if not rows else ""))
    regions = by_sigungu(out, years)
    meta = {"자료": "학교알리미 학생수·방과후학교·동아리·시설 개방·학교회계(학교마다)", "원천": "학교알리미 OpenAPI(apiType 09·59·56·20·27)",
            "원천주소": "https://www.schoolinfo.go.kr/ng/go/pnnggo_a01_l0.do", "호출": L.BASE, "수집일": today.isoformat(),
            "기준일": f"공시연도별({min(counts, default=str(today.year))[:4]}~{max(counts, default=str(today.year))[:4]})", "이용조건": L.LICENSE,
            "건수": sum(counts.values()), "줄 수": counts, "받은 날": stamp, "시군구 줄": regions, "못 채운 묶음": bad[:40], "남은 묶음": late, "이번에 받은 묶음": got_n,
            "칸 이름표": "https://www.schoolinfo.go.kr/download/OpenAPI_Output.xlsx (특수학교는 같은 칸 번호의 뜻이 초·중·고와 다름)",
            "주의": "원천은 최근 3년만 준다. 지난 해 파일은 다시 못 받을 수 있으니 지우지 않는다. by_sigungu.csv 는 가장 새 해, 공시에서 뺀 학교는 세지 않음. 학교회계는 국공립만(사립은 안 받음)",
            "상태": "일부" if bad or late else "성공"}
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("건수", "이번에 받은 묶음", "남은 묶음", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=100)
    run(minutes=ap.parse_args().minutes)
