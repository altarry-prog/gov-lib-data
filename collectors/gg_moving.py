"""경기도 유동인구를 행정동 × 시간대, 행정동 × 요일로 받아 작은 표로 묶는다(경기데이터드림 오픈API, catalog/gg_moving.json).

왜: 도서관 여는 시간·찾아가는 시간을 '사람이 실제로 있는 때'와 견주려고(2026-12-26).
- 원본(다섯 서비스 약 106만 줄)은 남기지 않고 집계만 둔다. 받은 쪽은 --work 폴더에 두었다가 다음 실행이 이어 받는다(워크플로의 cache).
- 표마다 따로 끝낸다. 줄 수가 원천 전체와 다르거나, 같은 칸에 다른 값이 있거나, 중간에 전체가 바뀌면 그 표는 쓰지 않는다(앞서 받은 좋은 표는 그대로).
- 원천 전체 줄 수가 지난번과 같으면 다시 받지 않는다(원천이 '1회성 데이터'). --force 면 다시 받는다.
- 무엇이 왜 안 됐는지는 data/gg_moving/_last_run.json 에 원천이 준 말 그대로 적는다(키는 지움).
- 단위 주의: 원천은 유동인구수가 하루 평균인지 한 달 합인지, TZ01 이 몇 시인지 적지 않았다. 그래서 시간대는 '하루 가운데 몫(%)'을 앞세운다.
결과(data/gg_moving/, 표는 비공개 culture-research Release 로 옮기고 공개 쪽에는 meta.json·_last_run.json 만. gov-ax-lab H21: 유동인구를 공개 저장소에 둘지는 사용자에게 묻는다):
  dong_time.csv, bucheon_dong_time_month.csv   행정동 시간대. 원천이 시군구 값을 동마다 되풀이해 받지 않는다(정의의 「받지 않음」). --only 로 이름을 대면 다시 확인한다
  dong_weekday.csv            경기 모든 행정동, 최근 12달 평균, 월~일과 토일÷평일
  dong_year.csv               경기 모든 행정동, 해마다 평균(요일 자료)
  bucheon_dong_weekday_month.csv   부천 행정동 달마다 전부
  sgg_time.csv, sgg_age.csv   시군구, 최근 12달 평균
  cross.json                  표끼리 맞대 본 값(단위와 시간대코드를 가릴 실마리)
  bucheon_hour.csv            부천시 0~69살, 평일/토요일/일요일·공휴일 × 한 시간 × 나이대(원천이 낸 기간만)
키: GG_KEY(Secrets).  사용: python3 collectors/gg_moving.py run [--work 폴더] [--only "행정동 요일"] [--force]
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402
import gg  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "gg_moving.json")
OUT = os.path.join(ROOT, "data", "gg_moving")
PAGE, SPLIT = 1000, 5          # 한 번에 1,000줄(원천 상한). 안 되면 같은 자리를 200줄씩 다섯 번
WINDOW = 12                    # '최근' = 자료에 있는 마지막 열두 달
MAX_BAD = 0.1                  # 값이 두 벌인 날이 이보다 많으면 표를 쓰지 않는다
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
DAY_KO = dict(zip(DAYS, "월화수목금토일"))
AGE_KO = dict(zip(["10", "15", "20", "25", "30", "35", "40", "45", "50", "55", "60", "65", "70"],
                  ["0~9살", "10~14살", "15~19살", "20~24살", "25~29살", "30~34살", "35~39살", "40~44살", "45~49살", "50~54살", "55~59살", "60~64살", "65~69살"]))
UNIT_NOTE = ("원천이 유동인구수의 단위(하루 평균인지 한 달 합인지)와 시간대코드(TZ01…)가 몇 시인지 적지 않았다. "
             "표가 다르면 수를 서로 견주지 말고, 같은 표 안의 몫·지수로만 읽는다. 통신 자료로 어림한 값이라 실제 사람 수와 다를 수 있다.")


class Stop(Exception):
    """이 표는 그만(까닭을 그대로 적는다)."""


class KeyProblem(Stop):
    """키 문제: 다른 표도 더 묻지 않는다."""


class Changed(Stop):
    """받아 둔 쪽을 못 쓰게 됨(원천이 바뀌었거나 순서가 흔들림)."""


# ---------- 받기 ----------
def http(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "gov-lib-data", "Accept": "application/json, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def ask(res, key, p, size, get, sleep=time.sleep, tries=4):
    """한 쪽. 망 오류도 본문에 든 오류도 쉬었다 다시 묻고, 키 오류면 바로 멈춘다. → (줄, 전체)"""
    q = urllib.parse.urlencode({"KEY": key, "Type": "json", "pIndex": p, "pSize": size})
    why = ""
    for i in range(tries):
        try:
            rows, total, err = gg.parse(get(f"https://openapi.gg.go.kr/{res}?{q}"), res)
        except Exception as e:  # noqa: BLE001
            why = f"{type(e).__name__}: {e}"
        else:
            if not err and total is not None:
                return rows, total
            why = err or "응답에 전체 줄 수가 없음"
            if "인증키" in why or "ERROR-290" in why:
                raise KeyProblem(ca.redact(why, key)[:200])
        if i < tries - 1:
            sleep(5 * (i + 1))
    raise Stop(ca.redact(f"{size}줄씩 {p}쪽: {why}", key)[:250])


def page(res, key, p, total, get, sleep=time.sleep, slow=None):
    """p쪽(1,000줄). 안 되거나 모자라게 오면 같은 자리를 200줄씩 나눠 묻는다.
    1,000줄이 세 번 안 되면(slow) 그 뒤로는 처음부터 나눠 묻는다(gg.py 도 1,000줄에서 시간 초과가 있었다)."""
    slow = slow if slow is not None else {"안 됨": 0}
    want = min(PAGE, total - (p - 1) * PAGE)

    def one(pp, size, need, tries):
        rows, t = ask(res, key, pp, size, get, sleep, tries)
        if t != total:
            raise Changed(f"받는 사이 원천 전체 줄 수가 바뀜({total}→{t}). 다음 실행에서 처음부터")
        if len(rows) != need:
            raise Stop(f"{size}줄씩 {pp}쪽에 {need}줄이어야 하는데 {len(rows)}줄")
        return rows
    if slow["안 됨"] < 3:
        try:
            return one(p, PAGE, want, 2)
        except (KeyProblem, Changed):
            raise
        except Stop:
            slow["안 됨"] += 1
    small, rows = PAGE // SPLIT, []
    for k in range(SPLIT):
        need = min(small, want - k * small)
        if need > 0:
            rows += one((p - 1) * SPLIT + 1 + k, small, need, 4)
    return rows


def compact(row, t):
    try:
        k = [str(row[c]).strip() if row[c] is not None else "" for c in t["열쇠"]]
        v = [float(row[c]) if row[c] not in (None, "") else None for c in t["값"]]
    except (KeyError, ValueError, TypeError) as e:
        raise Stop(f"원천 칸이 정의와 다름: {type(e).__name__} {e}") from None
    return [k, v, str(row.get(t.get("이름 칸"), "") or "") if t.get("이름 칸") else ""]


def read_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def write_gz(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with gzip.open(path + ".tmp", "wt", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def one_pass(t, key, total, folder, get, deadline, clock, sleep, log):
    """모든 쪽. 앞 실행이 받아 둔 쪽은 다시 묻지 않는다."""
    pages, out, asked, slow = -(-total // PAGE), [], 0, {"안 됨": 0}
    for p in range(1, pages + 1):
        path = os.path.join(folder, f"{p:05d}.json.gz")
        try:
            got = read_gz(path)
        except (OSError, ValueError, EOFError):
            if clock() > deadline:
                have = sum(os.path.exists(os.path.join(folder, f"{i:05d}.json.gz")) for i in range(1, pages + 1))
                raise Stop(f"시간 한도: {pages}쪽 가운데 {have}쪽 받음. 다음 실행에서 이어 받음") from None
            got = [compact(r, t) for r in page(t["res"], key, p, total, get, sleep, slow)]
            write_gz(path, got)
            asked += 1
            if asked % 50 == 0:
                log(f"  {t['이름']} {p}/{pages}쪽")
            sleep(0.2)
        out += got
    return out


def merge(rows, seen, bad=None):
    """열쇠마다 하나. 같은 열쇠에 다른 값이면 멈춘다. bad(집합)를 주면 멈추지 않고 그 날(열쇠의 첫 칸)을 적는다. → 똑같은 줄 수
    까닭 글에는 원천의 값을 적지 않는다(_last_run.json 은 공개 쪽에 남는다)."""
    same = 0
    for k, v, name in rows:
        k = tuple(k)
        if k in seen:
            if seen[k][0] != v:
                if bad is None:
                    raise Stop(f"같은 칸에 다른 값: {'/'.join(k)}")
                bad.add(k[0])
                continue
            same += 1
        else:
            seen[k] = (v, name)
    return same


def fetch(t, key, total, work, get, deadline, clock=time.monotonic, sleep=time.sleep, log=print):
    """→ ({열쇠: (값, 이름)}, 원천에 겹친 줄 수). 다 받지 못했으면 Stop."""
    folder = os.path.join(work, t["res"])
    mark = os.path.join(folder, "total.json")
    if load(mark) != {"전체": total, "칸": t["열쇠"] + t["값"]}:
        shutil.rmtree(folder, ignore_errors=True)   # 원천이 바뀌었으면 앞서 받은 쪽은 못 쓴다
        os.makedirs(folder, exist_ok=True)
        with open(mark, "w", encoding="utf-8") as f:
            json.dump({"전체": total, "칸": t["열쇠"] + t["값"]}, f, ensure_ascii=False)
    seen, bad = {}, set() if t.get("값이 갈리는 날은 뺌") else None
    try:
        rows = one_pass(t, key, total, os.path.join(folder, "1"), get, deadline, clock, sleep, log)
        if len(rows) != total:
            raise Stop(f"받은 줄 {len(rows)} 과 원천 전체 {total} 이 다름")
        merge(rows, seen, bad)
        if len(seen) < total:
            # 겹친 줄이 있으면 둘 중 하나: 원천에 똑같은 줄이 있거나, 쪽마다 순서가 흔들려 빠진 줄이 있거나. 한 번 더 받아 가린다
            before = len(seen)
            log(f"  {t['이름']}: 겹친 줄 {total - before} → 한 번 더 받아 맞대 봄")
            merge(one_pass(t, key, total, os.path.join(folder, "2"), get, deadline, clock, sleep, log), seen, bad)
            if before != len(seen) < total:
                raise Changed(f"쪽마다 순서가 흔들려 빠진 줄이 있음(두 번 받아 {len(seen)}/{total})")
    except Changed:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    same = total - len(seen)
    if bad:   # 한 날짜에 서로 다른 값이 두 벌이면 어느 쪽이 그날인지 알 수 없다. 몇 날뿐이면 그 날들만 빼고, 많으면 자료를 못 믿는다
        days = {k[0] for k in seen}
        if len(bad) > MAX_BAD * len(days):
            raise Stop(f"{len(days)}날 가운데 {len(bad)}날에 서로 다른 값이 두 벌씩 있음")
        seen = {k: x for k, x in seen.items() if k[0] not in bad}
    t["_뺀 날"] = sorted(bad or [])
    return seen, same


# ---------- 셈 ----------
def num(x, d=2):
    return "" if x is None else (f"{x:.{d}f}".rstrip("0").rstrip(".") if d else f"{x:.0f}")


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def cube(seen, drop=("TOT",)):
    """{(달, 지역): {코드: 값}}, {지역: 이름}, 코드 목록. 코드가 하나라도 비면 그 (달, 지역)은 빠짐에 센다."""
    c, names = {}, {}
    for (ym, area, code), (v, name) in seen.items():
        if not (len(ym) == 6 and ym.isdigit() and 1 <= int(ym[4:]) <= 12 and area.isdigit()):
            raise Stop(f"달이나 지역 코드 꼴이 다름: {ym}/{area}")
        if v[0] is not None and v[0] < 0:
            raise Stop(f"0보다 작은 수: {ym}/{area}/{code} {v[0]}")
        c.setdefault((ym, area), {})[code] = v[0]
        if name:
            names[area] = name
    codes = sorted({k for x in c.values() for k in x} - set(drop))
    full = {k: x for k, x in c.items() if all(x.get(q) is not None for q in codes)}
    if len(full) < 0.8 * len(c):   # 드문 코드 하나 때문에 거의 다 버려지면 표가 아니라 코드 이해가 틀린 것
        n = {q: sum(q in x for x in c.values()) for q in codes}
        raise Stop(f"코드가 다 있는 (달, 지역)이 {len(full)}/{len(c)} 뿐. 코드마다 수 {n}")
    return full, names, codes, len(c) - len(full)


def recent(full):
    return sorted({ym for ym, _ in full})[-WINDOW:]


def averages(full, codes, months):
    """최근 달 평균 {지역: (달 수, {코드: 평균})}"""
    by = {}
    for (ym, area), x in full.items():
        if ym in months:
            by.setdefault(area, []).append(x)
    return {a: (len(xs), {q: mean([x[q] for x in xs]) for q in codes}) for a, xs in by.items()}


def rate_check(seen, tol=0.5):
    """원천 비율(%)이 우리가 다시 센 몫과 맞는지. → (본 칸, 어긋난 칸)"""
    tot, n, bad = {}, 0, 0
    for (ym, area, code), (v, _) in seen.items():
        if code != "TOT" and v[0] is not None:
            tot[(ym, area)] = tot.get((ym, area), 0) + v[0]
    for (ym, area, code), (v, _) in seen.items():
        if code != "TOT" and v[0] is not None and v[1] is not None and tot[(ym, area)]:
            n += 1
            bad += abs(v[0] / tot[(ym, area)] * 100 - v[1]) > tol
    return n, bad


def to_csv(head, rows):
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow(head)
    w.writerows(rows)
    return "\ufeff" + b.getvalue()


def copied(full):
    """행정동 자료라면서 시군구의 값을 동마다 되풀이한 것인지. 한 (달, 시군구) 안의 동 넷 이상이 모두 같은 값인 곳이 절반을 넘으면 멈춘다(동마다의 표가 아니다)."""
    by = {}
    for (ym, a), x in full.items():
        by.setdefault((ym, a[:5]), []).append(tuple(sorted(x.items())))
    many = [v for v in by.values() if len(v) >= 4]
    same = sum(len(set(v)) == 1 for v in many)
    if same * 2 > len(many):
        raise Stop(f"행정동마다 다른 값이 아님: (달, 시군구) {len(many)}곳 가운데 {same}곳에서 모든 동의 값이 똑같음")


def shape_dong_time(seen, sgg, conf):
    full, names, codes, short = cube(seen)
    copied(full)
    months = recent(full)
    av = averages(full, codes, months)
    rows = []
    for a, (n, x) in sorted(av.items()):
        s = sum(x.values())
        top = max(codes, key=lambda q: x[q])
        rows.append([a[:5], sgg.get(a[:5], ""), a, names.get(a, ""), n, num(s, 0), top if s else ""] + [num(x[q] / s * 100) if s else "" for q in codes])
    bu = [[ym, a[:5], sgg.get(a[:5], ""), a, names.get(a, "")] + [num(x[q], 0) for q in codes] for (ym, a), x in sorted(full.items()) if a.startswith("4119")]
    n, bad = rate_check(seen)
    info = {"달": [min(y for y, _ in full), months[-1]], "최근": [months[0], months[-1]], "시간대코드": codes, "행정동 수(최근)": len(av),
            "부천 행정동 수(최근)": sum(a.startswith("4119") for a in av), "부천 달마다 행정동 수": per_month(full), "시간대가 다 있지 않아 뺀 (달, 동)": short,
            "원천 비율과 맞대 봄": f"{n}칸 가운데 {bad}칸이 0.5%p 넘게 다름"}
    return {"dong_time.csv": to_csv(["시군구코드", "시군구", "행정동코드", "행정동", "달 수", "유동인구수 합(최근 12달 평균, 단위 미확인)", "가장 많은 시간대"] + [f"몫 {q}(%)" for q in codes], rows),
            "bucheon_dong_time_month.csv": to_csv(["달", "시군구코드", "시군구", "행정동코드", "행정동"] + [f"유동인구수 {q}" for q in codes], bu)}, info


def per_month(full):
    c = {}
    for ym, a in full:
        if a.startswith("4119"):
            c[ym] = c.get(ym, 0) + 1
    out = []
    for ym, n in sorted(c.items()):   # 바뀐 때만 적는다(부천은 2019-07~2023-12 광역동 10곳이던 때가 있다)
        if not out or out[-1][1] != n:
            out.append([ym, n])
    return out


def shape_dong_weekday(seen, sgg, conf):
    codes_all = {k[2] for k in seen}
    if not set(DAYS) <= codes_all <= set(DAYS) | {"TOT"}:
        raise Stop(f"요일 코드가 다름: {sorted(codes_all)}")
    full, _, codes, short = cube(seen)
    copied(full)
    months = recent(full)
    av = averages(full, DAYS, months)
    names = conf.get("_이름") or {}

    def line(x):
        wk, we = mean([x[d] for d in DAYS[:5]]), mean([x[d] for d in DAYS[5:]])
        return [num(x[d], 0) for d in DAYS] + [num(wk, 0), num(we, 0), num(we / wk * 100, 1) if wk else ""]
    head = [DAY_KO[d] for d in DAYS] + ["평일 평균", "토일 평균", "토일÷평일(%)"]
    rows = [[a[:5], sgg.get(a[:5], ""), a, names.get(a, ""), n] + line(x) for a, (n, x) in sorted(av.items())]
    bu = [[ym, a[:5], sgg.get(a[:5], ""), a, names.get(a, "")] + line(x) for (ym, a), x in sorted(full.items()) if a.startswith("4119")]
    yr = {}
    for (ym, a), x in full.items():
        yr.setdefault((ym[:4], a), []).append(mean([x[d] for d in DAYS]))
    years = [[y, a[:5], sgg.get(a[:5], ""), a, names.get(a, ""), len(v), num(mean(v), 0)] for (y, a), v in sorted(yr.items())]
    tn = tb = 0
    for x in full.values():
        if x.get("TOT"):
            tn += 1
            tb += abs(mean([x[d] for d in DAYS]) / x["TOT"] - 1) > 0.02
    info = {"달": [min(y for y, _ in full), months[-1]], "최근": [months[0], months[-1]], "행정동 수(최근)": len(av), "부천 행정동 수(최근)": sum(a.startswith("4119") for a in av),
            "부천 달마다 행정동 수": per_month(full), "요일이 다 있지 않아 뺀 (달, 동)": short,
            "원천 TOT 과 맞대 봄": f"일곱 요일 평균과 2% 넘게 다른 것 {tb}/{tn}" if tn else "TOT 없음"}
    base = ["시군구코드", "시군구", "행정동코드", "행정동"]
    return {"dong_weekday.csv": to_csv(base + ["달 수"] + head, rows), "bucheon_dong_weekday_month.csv": to_csv(["달"] + base + head, bu),
            "dong_year.csv": to_csv(["연도"] + base + ["달 수", "유동인구수(요일 평균)"], years)}, info


def age_ko(c):
    sex = {"M": "남", "F": "여"}.get(c[:1])
    if c == "TOT":
        return "모두"
    if not sex:
        return ""
    r = c[1:]
    if not r:
        return sex + " 모두"
    if r.endswith("O") and r[:-1].isdigit():
        return f"{sex} {r[:-1]}살 이상"
    return f"{sex} {r}대" if r.isdigit() and int(r) else ""


def shape_sgg(seen, sgg, conf, kind):
    full, _, codes, short = cube(seen, drop=() if kind == "age" else ("TOT",))
    months = recent(full)
    av = averages(full, codes, months)
    rows = []
    for a, (n, x) in sorted(av.items()):
        s = x.get("TOT") if kind == "age" else sum(x.values())
        for q in codes:
            rows.append([a, sgg.get(a, ""), q] + ([age_ko(q)] if kind == "age" else []) + [n, num(x[q], 0), num(x[q] / s * 100) if s else ""])
    info = {"달": [min(y for y, _ in full), months[-1]], "최근": [months[0], months[-1]], "코드": codes, "시군구 수(최근)": len(av), "다 있지 않아 뺀 (달, 시군구)": short}
    if kind != "age":
        n, bad = rate_check(seen)
        info["원천 비율과 맞대 봄"] = f"{n}칸 가운데 {bad}칸이 0.5%p 넘게 다름"
    name = "sgg_age.csv" if kind == "age" else "sgg_time.csv"
    return {name: to_csv(["시군구코드", "시군구", *(["성연령코드", "뜻"] if kind == "age" else ["시간대코드"]), "달 수", "유동인구수(최근 12달 평균, 단위 미확인)", "몫(%)"], rows)}, info


def shape_hour(seen, sgg, conf):
    cols = next(t for t in conf["표"] if t["이름"] == "부천 시간별")["값"]
    hol, days, hours = set(conf.get("공휴일") or []), {}, set()
    for (ymd, city, h, forn), (v, _) in seen.items():
        if city[:4] != "4119" or not h.isdigit():
            raise Stop(f"부천이 아니거나 시간 꼴이 다름: {city}/{h}")
        if any(x is None for x in v):
            raise Stop(f"빈 값: {ymd}/{h}/{forn}")
        d = days.setdefault(ymd, {})
        cur = d.setdefault((int(h), forn), [0.0] * len(cols))   # 구가 따로 있으면 부천시로 더함
        d[(int(h), forn)] = [a + b for a, b in zip(cur, v)]
        hours.add(int(h))
    forns = sorted({f for d in days.values() for _, f in d})
    good = {k: d for k, d in days.items() if len(d) == len(hours) * len(forns)}

    def kind(ymd):
        w = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:])).weekday()
        return "일요일·공휴일" if ymd in hol or w == 6 else ("토요일" if w == 5 else "평일")
    groups = {}
    for ymd, d in good.items():
        groups.setdefault(kind(ymd), []).append(d)
    if not groups:
        raise Stop("시간이 다 있는 날이 없음")
    ages, rows = list(AGE_KO), []
    for g in ("평일", "토요일", "일요일·공휴일"):
        ds = groups.get(g, [])
        for h in sorted(hours):
            for f in forns + ["모두"]:
                if not ds:
                    continue
                m = [mean([sum(d[(h, ff)][i] for ff in (forns if f == "모두" else [f])) for d in ds]) for i in range(len(cols))]
                x = dict(zip(cols, m))
                rows.append([g, len(ds), h, f, num(sum(m), 0), num(sum(v for c, v in x.items() if c[0] == "M"), 0), num(sum(v for c, v in x.items() if c[0] == "F"), 0)]
                            + [num(x[f"M_{a}_CNT"] + x[f"F_{a}_CNT"], 0) for a in ages])
    info = {"날": [min(good), max(good)], "날 수": len(good), "시간이 다 있지 않아 뺀 날": len(days) - len(good), "시간코드": [min(hours), max(hours)],
            "주의": "나이는 0~69살까지만 있음(70살부터는 원천에 칸이 없음). 시간코드 n 이 n시부터인지 n시까지인지 원천에 적혀 있지 않음"}
    return {"bucheon_hour.csv": to_csv(["요일", "날 수", "시간코드", "내외국인", "모두(0~69살)", "남", "여"] + [AGE_KO[a] for a in ages], rows)}, info


SHAPE = {"부천 시간별": shape_hour, "행정동 시간대": shape_dong_time, "행정동 요일": shape_dong_weekday,
         "시군구 시간대": lambda s, g, c: shape_sgg(s, g, c, "time"), "시군구 성·나이": lambda s, g, c: shape_sgg(s, g, c, "age")}


# ---------- 쓰기 ----------
def rows_of(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def dong_names(out, root=ROOT):
    """요일 자료에는 동 이름이 없다 → 시간대 표에서, 거기 없으면 읍면동 프로필에서."""
    n = {r.get("행정기관코드", ""): r.get("읍면동", "") for r in rows_of(os.path.join(root, "data", "dong_profile", "profile.csv"))}
    for f in ("bucheon_dong_time_month.csv", "dong_time.csv"):
        n.update({r["행정동코드"]: r["행정동"] for r in rows_of(os.path.join(out, f)) if r.get("행정동")})
    n.pop("", None)
    return n


def fill_names(out, names):
    """동 이름이 빈 줄만 채운다(시간대 표가 나중 실행에서 들어온 때)."""
    for f in ("dong_weekday.csv", "bucheon_dong_weekday_month.csv", "dong_year.csv"):
        rows = rows_of(os.path.join(out, f))
        if any(not r["행정동"] and names.get(r["행정동코드"]) for r in rows):
            write(os.path.join(out, f), to_csv(list(rows[0]), [[(v or names.get(r["행정동코드"], "")) if k == "행정동" else v for k, v in r.items()] for r in rows]))


def cross(out):
    """표끼리 맞대 본 값(단위를 짐작할 실마리). 판단은 적지 않는다."""
    r = {}
    t = {x["행정동코드"]: float(x["유동인구수 합(최근 12달 평균, 단위 미확인)"] or 0) for x in rows_of(os.path.join(out, "dong_time.csv"))}
    w = {x["행정동코드"]: (float(x["평일 평균"] or 0) * 5 + float(x["토일 평균"] or 0) * 2) / 7 for x in rows_of(os.path.join(out, "dong_weekday.csv"))}
    q = sorted(t[a] / w[a] for a in t if w.get(a))
    if q:
        r["행정동: 시간대 합 ÷ 요일 평균(가운데값, 10%·90% 자리)"] = [round(q[len(q) // 2], 2), round(q[len(q) // 10], 2), round(q[len(q) * 9 // 10], 2)]
    st, sa = {}, {}
    for x in rows_of(os.path.join(out, "sgg_time.csv")):
        st[x["시군구코드"]] = st.get(x["시군구코드"], 0) + float(x["유동인구수(최근 12달 평균, 단위 미확인)"] or 0)
    for x in rows_of(os.path.join(out, "sgg_age.csv")):
        if x["성연령코드"] == "TOT":
            sa[x["시군구코드"]] = float(x["유동인구수(최근 12달 평균, 단위 미확인)"] or 0)
    q = sorted(st[a] / sa[a] for a in st if sa.get(a))
    if q:
        r["시군구: 시간대 합 ÷ 성·나이 TOT(가운데값)"] = round(q[len(q) // 2], 2)
    # 시간대코드가 몇 시인지 가릴 실마리: 부천 세 구의 시간대 몫(최근 12달)과 부천 시간별 몫(2023-12~2024-01)을 나란히
    m = [x for x in rows_of(os.path.join(out, "sgg_time.csv")) if x["시군구코드"].startswith("4119")]
    h = [x for x in rows_of(os.path.join(out, "bucheon_hour.csv")) if x["내외국인"] == "모두"]
    if m and h:
        s = {}
        for x in m:
            s[x["시간대코드"]] = s.get(x["시간대코드"], 0) + float(x["유동인구수(최근 12달 평균, 단위 미확인)"] or 0)
        d = {}
        for x in h:
            d[x["시간코드"]] = d.get(x["시간코드"], 0) + float(x["모두(0~69살)"]) * int(x["날 수"])
        r["부천 시간대코드마다 몫(%)"] = {k: round(v / sum(s.values()) * 100, 2) for k, v in s.items()} if sum(s.values()) else {}
        r["부천 시간별 자료의 시간코드마다 몫(%)"] = {k: round(v / sum(d.values()) * 100, 2) for k, v in sorted(d.items(), key=lambda z: int(z[0]))}
    return r


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def run(work, only=None, force=False, get=http, out=OUT, cat=CAT, root=ROOT, today=None, budget_min=None, clock=time.monotonic, sleep=time.sleep, log=print):
    key = os.environ.get("GG_KEY", "")
    if not key:
        raise SystemExit("GG_KEY 가 없습니다(Secrets).")
    today = (today or dt.date.today()).isoformat()
    deadline = clock() + 60 * float(budget_min if budget_min is not None else os.environ.get("GG_MOVING_BUDGET_MIN") or 110)
    conf = load(cat)
    sgg = {r["시군구코드"]: r["시군구"] for r in rows_of(os.path.join(root, "data", "codes", "sigungu.csv")) if r["시군구코드"].startswith("41")}
    meta = load(os.path.join(out, "meta.json"))
    done, last, dead = dict(meta.get("표") or {}), {}, ""
    skip = {t["이름"]: t["받지 않음"] for t in conf["표"] if t.get("받지 않음") and t["이름"] not in (only or [])}   # 이름을 대면 받는다(원천이 고쳐졌는지 볼 때)
    stale = {f for nm in skip for f in (done.pop(nm, {}).get("파일") or {})}
    for f in stale:   # 앞서 받아 둔 표는 읽지 않는다. 비공개 묶음에는 옛 파일이 남으므로 끝에 안내 글로 덮는다
        if os.path.exists(os.path.join(out, f)):
            os.remove(os.path.join(out, f))
    for t in conf["표"]:
        nm = t["이름"]
        if nm in skip or only and nm not in only:
            continue
        old = done.get(nm) or {}
        try:
            if dead:
                raise Stop(dead)
            _, total = ask(t["res"], key, 1, 1, get, sleep)
            files_ok = old.get("파일") and all(os.path.exists(os.path.join(out, f)) for f in old["파일"])
            if not force and files_ok and old.get("원천 줄 수") == total:
                last[nm] = {"상태": "그대로", "비고": f"원천 줄 수가 {old['수집일']} 과 같음({total:,}). 다시 받지 않음"}
                log(f"{nm}: 그대로 {total:,}줄")
                continue
            if total < 1:
                raise Stop("원천이 0줄")
            if old.get("원천 줄 수", 0) > 2 * total:
                raise Stop(f"원천이 {old['원천 줄 수']:,}줄에서 {total:,}줄로 크게 줄어 앞 표를 지킴")
            seen, same = fetch(t, key, total, work, get, deadline, clock, sleep, log)
            files, info = SHAPE[nm](seen, sgg, {**conf, "_이름": dong_names(out, root)})
            for f, text in files.items():
                write(os.path.join(out, f), text)
            done[nm] = {"원천 이름": t["제목"], "서비스": t["res"], "원천주소": f"https://data.gg.go.kr/portal/data/service/selectServicePage.do?infId={t['inf']}",
                        "공공데이터포털": f"https://www.data.go.kr/data/{t['pk']}/fileData.do", "이용조건": t["이용조건"], "수집일": today, "원천 줄 수": total, "원천에 겹친 줄": same, **({"값이 두 벌이라 뺀 날": t["_뺀 날"]} if t.get("_뺀 날") else {}),
                        "파일": {f: {"줄": x.count("\n") - 1, "sha256": hashlib.sha256(x.encode("utf-8")).hexdigest()} for f, x in files.items()}, **info}
            shutil.rmtree(os.path.join(work, t["res"]), ignore_errors=True)   # 다 묶었으면 원본 쪽은 두지 않는다
            last[nm] = {"상태": "성공", "비고": f"{total:,}줄 모두 받음"}
            log(f"{nm}: 성공 {total:,}/{total:,}줄 → {', '.join(files)}")
        except Exception as e:  # noqa: BLE001  한 표가 안 돼도 다음 표로
            why = ca.redact(str(e) if isinstance(e, Stop) else f"{type(e).__name__}: {e}", key)[:300]
            if isinstance(e, KeyProblem):
                dead = why
            last[nm] = {"상태": "못 받음(앞 표 유지)" if old else "못 받음", "비고": why}
            log(f"::warning::{nm}: {why}")
    names = dong_names(out, root)
    fill_names(out, names)
    for d in done.values():   # 이름을 채운 뒤의 지문
        for f, x in d["파일"].items():
            with open(os.path.join(out, f), encoding="utf-8", newline="") as fh:
                x["sha256"] = hashlib.sha256(fh.read().encode("utf-8")).hexdigest()
    write(os.path.join(out, "_last_run.json"), json.dumps({"실행일": today, "결과": last}, ensure_ascii=False, indent=1))
    if done:
        ends = [d["달"][1] for d in done.values() if d.get("달")]
        missing = [t["이름"] for t in conf["표"] if t["이름"] not in done and t["이름"] not in skip]
        m = {"자료": "경기도 유동인구(행정동 × 시간대·요일, 시군구 × 성·나이, 부천 시간별)", "원천": "https://data.gg.go.kr/portal/data/service/selectServicePage.do?infId=N9U1IT30H9BAN9DGRE3738304208",
             "원천 모두": "경기도 '데이터분석 유동인구' 네 서비스와 '분석갤러리 유동인구(부천시)'(경기데이터드림 오픈API). 표마다 '표' 칸",
             "수집일": max(d["수집일"] for d in done.values()), "기준일": f"{max(ends)[:4]}-{max(ends)[4:]}" if ends else "", "상태": "일부" if missing else "성공", "못 받은 표": missing, "받지 않는 표": skip,
             "건수": sum(x["줄"] for d in done.values() for x in d["파일"].values()), "원천전체건수": sum(d["원천 줄 수"] for d in done.values()),
             "이용조건": "출처 표시(공공누리 제1유형). 부천 시간별은 이용허락범위 제한 없음. 출처: 경기도, 경기데이터드림 data.gg.go.kr. 가공한 표임을 함께 적는다",
             "저장방식": "집계만(원본 줄은 두지 않음)", "주의": UNIT_NOTE, "시간대 뜻": conf.get("시간대 뜻") or "미확인(catalog/gg_moving.json '시간대 뜻 주의')", "표끼리 맞대 봄": "cross.json(표와 함께 비공개)", "표": done}
        write(os.path.join(out, "cross.json"), json.dumps(cross(out), ensure_ascii=False, indent=1))
        write(os.path.join(out, "meta.json"), json.dumps(m, ensure_ascii=False, indent=1))
    for f in stale:
        write(os.path.join(out, f), to_csv(["쓰지 않는 표"], [[x] for x in skip.values()]))
    log("끝: " + " · ".join(f"{k} {v['상태']}" for k, v in last.items()))
    return last


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--work", default=os.path.join(ROOT, "_work_gg_moving"))
    r.add_argument("--only", default="")
    r.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    run(a.work, only=[x.strip() for x in a.only.split(",") if x.strip()] or None, force=a.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
