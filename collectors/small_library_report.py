"""작은도서관 운영 실태조사 보고서의 표(2026-12-26): 문화체육관광부가 해마다 낸 보고서 PDF 12권(2012~2025년도)에서 시군구·시도·전국 표를 읽는다.

data/small_library 는 관마다의 원표가 공개된 2022·2024·2025년만 있다. 여기서는 보고서 부록의 시군구 표로 2014~2025년(2015·2018년도 책은 없음)을 잇는다.
표 제목·칸 뜻·단위·책마다의 차이는 catalog/small_library_report.json 에 사람이 책을 펴 보고 적었다. 망 요청은 하지 않는다. 표준 라이브러리와 pdftotext 만 쓴다.

읽는 법
 - PDF 의 글자를 pdftotext -layout 으로 꺼내 '이름 + 수 몇 개' 꼴의 줄만 읽는다. 수의 개수가 표의 칸 수와 다르면 같은 표 다른 줄의 자리에 맞춰 빈 칸을 찾는다
원문을 가려내는 법(원문이 틀린 곳이 많다)
 - 공립+사립=합계, 관당 평균은 공립·사립 값을 관 수로 무게 둬 셈한 값과 합계, 시군구 줄의 무게 평균과 시도 줄, 부록과 본문, 책과 책을 맞댄다
 - 어느 칸이 틀렸는지 가려지면 그 칸을 비우고 '확인' 칸에 원문 값과 셈한 값을 적는다. 못 가리면 원문대로 두고 '확인' 칸에만 적는다. 틀린 값을 셈한 값으로 바꿔 넣지 않는다
결과 data/small_library_report/
 - by_sigungu_year.csv : 해 × 시군구 한 줄(지금 경계·지금 코드). data/small_library/by_sigungu_year.csv 와 시도·시군구·시군구코드가 같은 꼴이라 이어 쓴다
 - incheon_old_gu.csv  : 인천 옛 중구·동구의 원문 줄(위 표에는 2026년 개편에 맞춰 둘을 묶어 넣음)
 - by_sigungu.csv      : 가장 가까운 해의 공통 틀(시도, 시군구, 시군구코드, 항목, 값, 기준일). 더할 수 있는 항목만
 - by_sido_year.csv(2010~2025), national_year.csv(2010~2025, 항목마다 한 줄), columns.csv, source_errors.csv(원문에서 맞지 않는 곳 전부), meta.json
사용: python3 collectors/small_library_report.py --src <원본 묶음(15152501.xlsx, 속은 zip) 또는 PDF 폴더>
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library_panel as P  # noqa: E402  지금 경계 이름·코드
import unify as U  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "small_library_report")
CONF = os.path.join("catalog", "small_library_report.json")
SELF = os.path.join("data", "small_library", "by_sigungu_year.csv")
SHORT = {"서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시", "광주": "광주광역시", "대전": "대전광역시", "울산": "울산광역시", "세종": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도",
         "충북": "충청북도", "충남": "충청남도", "전북": "전북특별자치도", "전남": "전라남도", "경북": "경상북도", "경남": "경상남도", "제주": "제주특별자치도"}
FULL = {**{v: v for v in SHORT.values()}, "강원도": "강원특별자치도", "전라북도": "전북특별자치도", "세종특별시": "세종특별자치시", "제주특별자치시": "제주특별자치도"}   # 뒤의 둘은 원문 오타
TOTAL = {"전체", "총합", "총계", "합계"}
PARTS = ("공립", "사립", "합계")
AVG = ["한 관 면적", "한 관 장서", "한 관 운영일", "한 관 대출", "한 관 직원", "한 관 자원봉사자", "한 관 지출"]
SUMS = {"장서(어림)": "한 관 장서", "대출(어림)": "한 관 대출", "지출(어림)": "한 관 지출"}
BIG = {"한 관 장서", "한 관 대출", "한 관 지출"}
ROUGH = {"한 관 직원", "한 관 자원봉사자"}   # 원문이 정수로만 적어 무게 평균을 다시 만들 수 없는 것
HEAD = re.compile(r"^[<〈] ?(표|부록) ?([\d-]+) ?[>〉] ?(.*)$")
NUM = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|-")
ROW = re.compile(r"^\s*(\S.*?[가-힣])\s+([\d.,%-]+(?:\s+[\d.,%-]+)*)\s*$")
CHECK = ["책", "쪽", "표", "시도", "시군구", "항목", "부분", "원문 값", "셈한 값", "갈래", "처리", "까닭"]


# ── 원본 ──
def read_json(*path):
    with open(os.path.join(*path), encoding="utf-8") as f:
        return json.load(f)


def books(src, conf, work):
    """{책: PDF 자리}. src 는 묶음(zip) 하나이거나 PDF 가 든 폴더."""
    want = {b["파일"]: y for y, b in conf["책"].items()}
    out = {}
    if os.path.isdir(src):
        for dp, _, fs in os.walk(src):
            for f in fs:
                y = want.get(f) or next((y for n, y in want.items() if f in (f"{y}.pdf",)), None)
                if y:
                    out[y] = os.path.join(dp, f)
        return out
    with zipfile.ZipFile(src) as z:
        for i in z.infolist():
            n = i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949", "replace")
            y = want.get(n.rsplit("/", 1)[-1])
            if y:
                out[y] = os.path.join(work, f"{y}.pdf")
                with z.open(i) as f, open(out[y], "wb") as g:
                    shutil.copyfileobj(f, g)
    return out


def pages(pdf, crop=None):
    """쪽마다의 글. crop=(왼쪽, 너비)면 그 띠만(한 장에 두 쪽을 앉힌 책)."""
    area = ["-x", str(crop[0]), "-y", "0", "-W", str(crop[1]), "-H", "2000"] if crop else []
    r = subprocess.run(["pdftotext", "-layout", *area, pdf, "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=300, check=True)
    return r.stdout.decode("utf-8", "replace").split("\f")


# ── 수 ──
def value(tok, whole=True):
    """(수 또는 None, 꼴). 꼴: '' 바름 / '점' 천 단위를 점으로 찍음 / '깨짐' 쉼표 자리가 틀려 못 읽음. '-'와 빈칸은 (None, '')."""
    t = (tok or "").strip()
    if t in ("", "-"):
        return None, ""
    t = t.rstrip("%")
    if whole and re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        return float(t.replace(".", "")), "점"
    if re.fullmatch(r"\d+|\d{1,3}(,\d{3})+", t) or (not whole and re.fullmatch(r"\d+\.\d*|\d{1,3}(,\d{3})+\.\d+", t)):
        return float(t.replace(",", "")), ""
    return None, "깨짐"


def show(v):
    if v is None or v == "":
        return ""
    r = round(float(v), 1)
    return str(int(r)) if r == int(r) else str(r)


def comma(v):
    return "" if v is None else f"{round(v, 1):,}".removesuffix(".0")


def place_gaps(line, count, full):
    """수가 모자란 줄: 같은 표에서 칸이 다 찬 줄들의 자리(가운데)와 맞춰 빈 칸을 ''로 채운다. 못 맞추면 None."""
    mid = lambda s: [(m.start() + m.end()) / 2 for m in re.finditer(r"[\d.,%-]+", s)]   # noqa: E731
    spots, toks = mid(line), [m[0] for m in re.finditer(r"[\d.,%-]+", line)]
    ref = [mid(s) for s in full]
    ref = [r for r in ref if len(r) == count]
    if not ref or not 0 < len(toks) < count:
        return None
    at = [sorted(r[i] for r in ref)[len(ref) // 2] for i in range(count)]
    best = {}   # (토큰 수, 칸 수) → (거리, 고른 칸)
    for j in range(count + 1):
        best[0, j] = (0, ())
    for i in range(1, len(toks) + 1):
        for j in range(i, count + 1):
            c = [(best[i - 1, j - 1][0] + abs(spots[i - 1] - at[j - 1]), best[i - 1, j - 1][1] + (j - 1,))]
            if (i, j - 1) in best and j - 1 >= i:
                c.append(best[i, j - 1])
            best[i, j] = min(c)
    out = [""] * count
    for t, j in zip(toks, best[len(toks), count][1]):
        out[j] = t
    return out


# ── 부록의 시군구 표 ──
class Table:
    def __init__(self, book, kind, sido, page, number):
        self.book, self.kind, self.sido_raw, self.page, self.number = book, kind, sido, page, number
        self.sido, self.rows, self.total, self.lines, self.short = FULL[sido], [], None, [], []


def heading(line, book, conf, ctx):
    """부록 표의 머리글이면 (종류, 시도, 표 번호), 다른 표의 머리글이면 (None, None, 번호), 아니면 None."""
    s = re.sub(r"\s+", " ", line).strip()
    m = HEAD.match(s)
    if m:
        for sd in sorted(FULL, key=len, reverse=True):
            if m[3].startswith(sd):
                for k in reversed(conf["부록 표"]):
                    if k["제목 낱말"] in m[3]:
                        return k["종류"], sd, f"{m[1]} {m[2]}"
        return None, None, m[2]
    if conf["책"][book]["부록 제목"] == "머리글":
        if s.startswith("□"):
            ctx["종류"] = next((k["종류"] for k in reversed(conf["부록 표"]) if k.get("2017년 머리글") and re.match(r"□ (전국 )?" + k["2017년 머리글"], s)), None)
            return (None, None, "")
        m = re.fullmatch(r"¡ ?(\S+)", s)
        if m and ctx.get("종류") and m[1] in FULL:
            return ctx["종류"], m[1], ""
    return None


def appendix(book, pp, conf, log):
    """책 한 권의 시도 × 종류 표들."""
    size = {k["종류"]: k["수"] for k in conf["부록 표"]}
    out, cur, ctx = [], None, {}
    for n, page in enumerate(pp, 1):
        for line in page.split("\n"):
            h = heading(line, book, conf, ctx)
            if h:
                cur = Table(book, h[0], h[1], n, h[2]) if h[0] else None
                if cur:
                    out.append(cur)
                continue
            m = ROW.match(line) if cur else None
            if not m:
                continue
            name, toks = m[1].split()[-1], m[2].split()
            if not (name in TOTAL or re.search(r"[시군구]$", name)) or name == "기초":
                continue
            if len(toks) > size[cur.kind] or len(toks) < 2:
                continue
            row = {"이름": name, "토큰": toks, "쪽": n, "줄": line}
            if name in TOTAL:
                cur.total = row
                cur = None
            else:
                out[-1].rows.append(row)
    for t in out:
        rows = t.rows + ([t.total] if t.total else [])
        full = [r["줄"] for r in rows if len(r["토큰"]) == size[t.kind]]
        for r in rows:
            if len(r["토큰"]) != size[t.kind]:
                r["칸 없음"] = " ".join(r["토큰"])
                r["토큰"] = place_gaps(r["줄"], size[t.kind], full) or [""] * size[t.kind]
    return [t for t in out if t.rows]


class Log(list):
    """원문에서 맞지 않는 곳의 목록과, 결과 표의 '확인' 칸에 적을 말."""
    def __init__(self):
        super().__init__()
        self.notes = {}

    def say(self, where, kind, *, item="", part="", raw="", calc=None, what="", why="", note=None):
        book, page, no, sido, sgg = where
        self.append(dict(zip(CHECK, (book, page, no, sido, sgg, item, part, raw, comma(calc), kind, what, why))))
        if note:
            self.notes.setdefault((book, sido, sgg), []).append(note)


def cells(t, conf, log):
    """표의 토큰 → {항목: {부분: 수}}. 꼴이 이상한 수를 적는다."""
    spec = next(k for k in conf["부록 표"] if k["종류"] == t.kind)
    for r in t.rows + ([t.total] if t.total else []):
        where = (t.book, r["쪽"], t.number or t.kind, t.sido, "" if r is t.total else r["이름"])
        v, raw = {}, {}
        if t.kind in ("현황", "지원"):
            heads = [(c, "") for c in spec["칸"]] if t.kind == "현황" else [("관", p) for p in PARTS] + [(c, p) for p in PARTS for c in spec["칸"][1:]]
        else:
            heads = [(c, p) for c in spec["칸"] for p in PARTS]
        for (c, p), tok in zip(heads, r["토큰"]):
            x, bad = value(tok, not c.endswith("%"))
            v.setdefault(c, {})[p], raw.setdefault(c, {})[p] = x, tok
            if bad == "점":
                log.say(where, "원문 오타(천 단위를 점으로 찍음)", item=c, part=p, raw=tok, calc=x, what="쉼표로 보고 읽음", why="정수로 적는 칸이다")
            elif bad:
                r.setdefault("깨진 칸", []).append((c, p))
        if t.kind == "현황":
            v = {"관": {"공립": v["공립"][""], "사립": v["사립"][""], "합계": v["합계"][""]}, "%": {"공립": v["공립 %"][""], "사립": v["사립 %"][""]}, "인구": {"합계": v["인구"][""]}, "한 관당 인구": {"합계": v["한 관당 인구"][""]}}
            raw = {"관": dict(zip(PARTS, (raw["공립"][""], raw["사립"][""], raw["합계"][""]))), "%": {"공립": raw["공립 %"][""], "사립": raw["사립 %"][""]}, "인구": {"합계": raw["인구"][""]}, "한 관당 인구": {"합계": raw["한 관당 인구"][""]}}
        r["값"], r["원문"], r["곳"] = v, raw, where
        if r.get("칸 없음"):
            log.say(where, "원문에 빈 칸", raw=r["칸 없음"], what="자리로 맞춰 읽음", why=f"수가 {spec['수']}개여야 하는 줄에 {len(r['칸 없음'].split())}개만 있다")


def trio(r):
    g = r["값"]["관"]
    return tuple(int(g[p] or 0) for p in PARTS)


def rename(t, base, log):
    """이름 줄이 어긋난 표(2019년도 경남 지원 표): 관 수 세 개가 현황 표와 안 맞는 줄들이 자리만 바뀐 것이면 관 수로 되잇는다."""
    want = {r["이름"]: trio(r) for r in base.rows}
    off = [r for r in t.rows if trio(r) != want.get(r["이름"])]
    if len(off) < 3:
        return
    by = {}
    for n in (r["이름"] for r in off):
        by.setdefault(want.get(n), []).append(n)
    if any(len(v) > 1 for v in by.values()) or sorted(by, key=str) != sorted((trio(r) for r in off), key=str):
        return
    for r in off:
        now = by[trio(r)][0]
        where = (*r["곳"][:4], now)
        log.say(where, "원문 이름 줄이 어긋남", item="지원받는 관", raw=f"원문 이름 {r['이름']}", what="관 수로 되이음", why="공립·사립·합계 관 수가 현황 표의 이 시군구와 똑같고 한 줄도 겹치지 않는다", note=f"지원받는 관: 원문은 {r['이름']} 줄에 적혀 있으나 관 수로 보아 {now}의 값")
        r["이름"], r["곳"] = now, where


def settle_counts(tables, log):
    """관 수: 공립+사립=합계. 틀린 칸은 관당 평균이 맞아떨어지는 쪽으로 가린다. → {(시도, 이름): (공, 사, 합)}, 비울 칸"""
    good, blank = {}, {}
    for sido in {t.sido for t in tables}:
        mine = {t.kind: t for t in tables if t.sido == sido}
        base = mine["현황"]
        for r in base.rows:
            a, b, n = trio(r)
            if a + b != n:
                rows = [x for t in mine.values() if t.kind not in ("현황", "지원") for x in t.rows if x["이름"] == r["이름"]]
                fit = {}
                for part, c in (("공립", (n - b, b, n)), ("사립", (a, n - a, n)), ("합계", (a, b, a + b))):
                    if min(c) >= 0:
                        fit[part] = sum(abs(mean(x["값"][k], c) - (x["값"][k]["합계"] or 0)) <= 1.01 for x in rows for k in AVG if k in x["값"]), c
                top = max(fit.values())[0]
                win = [p for p in fit if fit[p][0] == top]
                if len(win) == 1:
                    part, c = win[0], fit[win[0]][1]
                    calc = c[PARTS.index(part)]
                    log.say(r["곳"], "원문 합이 안 맞음", item="관 수", part=part, raw=r["원문"]["관"][part], calc=float(calc), what="비움", why="관당 평균 값들이 이 칸만 고쳤을 때 맞아떨어진다", note=f"{part}: 원문 {r['원문']['관'][part]}, 셈하면 {calc}")
                    blank[sido, r["이름"]] = part
                    a, b, n = c
                else:
                    log.say(r["곳"], "원문 합이 안 맞음", item="관 수", raw=f"{a}+{b}≠{n}", what="그대로 둠", why="어느 칸이 틀렸는지 가리지 못함", note=f"관 수: 원문의 공립 {a}+사립 {b}이 합계 {n}과 다름")
            good[sido, r["이름"]] = (a, b, n)
        if base.total:
            s = tuple(sum(good[sido, r["이름"]][i] for r in base.rows) for i in range(3))
            x = trio(base.total)
            if s != x:
                log.say(base.total["곳"], "원문 합이 안 맞음", item="관 수", raw="·".join(map(str, x)), calc=None, what="시군구 줄의 합을 씀", why="시군구 합은 " + "·".join(map(str, s)), note=f"관 수: 원문 시도 줄은 공립·사립·합계 {'·'.join(map(str, x))}, 시군구를 더하면 {'·'.join(map(str, s))}")
            good[sido, ""] = s
        for t in mine.values():
            for r in t.rows + ([t.total] if t.total else []):
                k = (sido, "" if r is t.total else r["이름"])
                if t.kind != "현황" and trio(r) != good.get(k) and trio(r) != trio(next((x for x in base.rows if x["이름"] == r["이름"]), base.total)):
                    log.say(r["곳"], "표끼리 다름", item="관 수", raw="·".join(map(str, trio(r))), what="현황 표의 관 수를 씀", why="현황 표는 " + "·".join(map(str, good.get(k, ()))))
    return good, blank


def mean(v, n):
    """공립·사립 관당 평균을 관 수로 무게 둔 합계."""
    return ((v["공립"] or 0) * n[0] + (v["사립"] or 0) * n[1]) / n[2] if n[2] else 0


def implied(v, n, part, top=float("inf")):
    """나머지 두 칸이 맞다면 이 칸은 얼마여야 하나. 셈할 수 없거나 있을 수 없는 값(음수, 366일 넘음)이면 None."""
    a, b, t = n
    if part == "합계":
        return mean(v, n)
    k, o = (a, b) if part == "공립" else (b, a)
    x = None if not k else ((v["합계"] or 0) * t - (v["사립" if part == "공립" else "공립"] or 0) * o) / k
    return x if x is not None and x >= 0 and x <= top else None


def slip(a, b):
    """a 를 손으로 치다 b 로 틀릴 만한가: 숫자 하나가 다르거나 빠지거나 더 들어감."""
    a, b = re.sub(r"\D", "", str(a)), re.sub(r"\D", "", str(b))
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if abs(len(a) - len(b)) != 1:
        return False
    s, g = sorted((a, b), key=len)
    return any(g[:i] + g[i + 1:] == s for i in range(len(g)))


def judge(rows, total, item, good, sido):
    """관당 평균 한 항목(시도 표 하나). → [(줄, 틀린 부분 또는 '', 갈래, 셈한 값)]. 틀린 부분이 ''면 못 가림."""
    key = lambda r: good[sido, "" if r is total else r["이름"]]   # noqa: E731
    got = lambda r, p: r["값"][item][p]   # noqa: E731
    need = lambda r, p: implied(r["값"][item], key(r), p, 366 if item == "한 관 운영일" else float("inf"))   # noqa: E731
    slack = lambda r, p: 1.01 if p == "합계" else 1.01 * key(r)[2] / max(key(r)[PARTS.index(p)], 1)   # noqa: E731  반올림 때문에 벌어질 수 있는 만큼
    have = [r for r in rows if key(r)[2]]
    bad = [r for r in have if abs(mean(r["값"][item], key(r)) - (got(r, "합계") or 0)) > 1.01 or any(c == item for c, _ in r.get("깨진 칸", []))]
    out, left = [], []
    for r in bad:   # 1) 쉼표 자리가 깨져 못 읽은 칸은 그 칸이 틀린 것
        broke = [p for c, p in r.get("깨진 칸", []) if c == item]
        if broke:
            out.append((r, broke[0], "원문 오타(쉼표 자리)", need(r, broke[0]) if len(broke) == 1 else None))
        else:
            left.append(r)
    if not left:
        return out
    whole = lambda p, why: out + [(r, p, why, need(r, p)) for r in left]   # noqa: E731
    order = [r["이름"] for r in rows]
    for p in ("사립", "공립"):   # 2) 합계 칸에 공립이나 사립 값을 되풀이함
        if len(left) >= 2 and all(got(r, "합계") == got(r, p) and min(key(r)[:2]) for r in left):
            return whole("합계", f"원문 합계 칸에 {p} 값이 들어감")
    if len(left) >= 3:   # 3) 한 열이 통째로 한 줄 밀림
        for p in PARTS:
            for step in (1, -1):
                hit = 0
                for r in left:
                    x, j = need(r, p), order.index(r["이름"]) + step
                    y = got(rows[j], p) if 0 <= j < len(rows) else None
                    hit += x is not None and y is not None and abs(x - y) <= slack(r, p) + .5
                if hit >= .7 * len(left):
                    return whole(p, "원문 열이 한 줄 밀림")
    if item in ("한 관 면적", "한 관 장서"):   # 4) 관이 있는데 0으로 적은 칸
        for r in list(left):
            zero = [p for i, p in enumerate(PARTS) if key(r)[i] and not got(r, p)]
            if len(zero) == 1:
                out.append((r, zero[0], "원문이 0으로 적음", need(r, zero[0])))
                left.remove(r)
        if not left:
            return out
    if len(left) == 2:   # 5) 두 줄이 서로 바뀜
        a, b = left
        win = [p for p in PARTS if None not in (need(a, p), need(b, p), got(a, p), got(b, p)) and abs(need(a, p) - got(b, p)) <= slack(a, p) + .5 and abs(need(b, p) - got(a, p)) <= slack(b, p) + .5]
        if len(win) == 1:
            return whole(win[0], "원문 두 줄의 값이 서로 바뀜")
    if len(left) >= 8:   # 6) 한 열의 줄 차례가 뒤섞임: 셈한 값들과 적힌 값들을 크기 차례로 하나씩 짝지음
        share = {}
        for p in PARTS:
            x, y = sorted((need(r, p), slack(r, p)) for r in left if need(r, p) is not None), sorted(got(r, p) for r in rows if got(r, p))
            hit = j = 0
            for v, w in x:
                while j < len(y) and y[j] < v - w - .5:
                    j += 1
                if j < len(y) and y[j] <= v + w + .5:
                    hit, j = hit + 1, j + 1
            share[p] = hit / len(left)
        top = max(PARTS, key=share.get)
        if share[top] >= .9 and all(share[p] <= share[top] - .25 for p in PARTS if p != top):
            return whole(top, "원문 열의 줄 차례가 뒤섞임")
    if len(left) >= 2 and item in BIG:   # 7) 값이 큰 항목은 적은 줄로도
        for p in PARTS:
            pool = [got(r, p) for r in rows if got(r, p)] + ([got(total, p)] if total else [])
            if sum(need(r, p) is not None and any(abs(need(r, p) - y) <= slack(r, p) + .5 for y in pool if y and y != got(r, p)) for r in left) >= max(2, .7 * len(left)):
                return whole(p, "원문 열의 줄 차례가 뒤섞임")

    def gap(part, fixed=()):
        i = PARTS.index(part)
        s = sum((need(r, part) or 0 if any(r is f for f in fixed) else got(r, part) or 0) * key(r)[i] for r in have)
        n = sum(key(r)[i] for r in have)
        return abs(s / n - (got(total, part) or 0)) if n and total else 0
    if total and len(left) < len(have):   # 8) 한 열만 고치면 시도 줄과 맞아떨어짐
        lim = max(1.01, .002 * (got(total, "합계") or 0))
        win = [p for p in PARTS if gap(p) > lim and gap(p, left) <= lim and all(gap(q) <= lim for q in PARTS if q != p)]
        if len(win) == 1 and all(need(r, win[0]) is not None for r in left):
            return whole(win[0], "원문 값이 틀림(시도 줄과 맞대 가림)")
    for r in left:   # 9) 숫자 하나를 잘못 친 꼴
        w = []
        for p in PARTS:
            x = need(r, p)
            if x is not None and got(r, p) is not None and (len(left) <= 2 or got(r, p) >= 1000) and any(slip(int(x + d), int(got(r, p))) for d in (0, .5, 1)):
                w.append((p, x))
        out.append((r, w[0][0], "원문 오타(숫자 하나)", w[0][1]) if len(w) == 1 else (r, "", "원문 세 칸이 서로 안 맞음", mean(r["값"][item], key(r))))
    return out


def averages(tables, good, before, log):
    """관당 평균 표들을 가려 r['비움'](항목, 부분)을 채운다. before: 앞 책의 {(시도, 시군구, 항목): {부분: 값}}"""
    for t in tables:
        if t.kind in ("현황", "지원"):
            continue
        for item in [k for k in t.rows[0]["값"] if k in AVG]:
            same = [r for r in t.rows if r["값"][item]["공립"] and r["값"][item]["공립"] == r["값"][item]["사립"] == r["값"][item]["합계"]]
            both = [r for r in t.rows if min(good[t.sido, r["이름"]][:2]) > 0]
            if item in BIG and len(same) >= 3 and len(same) == len(both):
                for r in t.rows + ([t.total] if t.total else []):   # 세 칸에 같은 수가 든 표
                    for p in PARTS:
                        r.setdefault("비움", set()).add((item, p))
                    log.say(r["곳"], "원문 공립·사립·합계가 모두 같은 수", item=item, raw=r["원문"][item]["합계"], what="세 칸을 비움", why="이 시도 표의 모든 줄이 그렇다. 공립 평균을 세 칸에 되풀이한 것으로 보인다", note=f"{item}: 원문의 공립·사립·합계가 모두 같은 수({r['원문'][item]['합계']})라 비움")
                continue
            copied = {}
            for p in PARTS:
                w = [(r["값"][item][p], before[t.sido, r["이름"], item][p]) for r in t.rows if (t.sido, r["이름"], item) in before and r["값"][item][p] and before[t.sido, r["이름"], item][p]]
                if item in BIG and len(w) >= 4 and sum(a == b for a, b in w) >= .6 * len(w):
                    copied[p] = f"{len(w)}곳 가운데 {sum(a == b for a, b in w)}곳이 앞 책과 똑같음"
            found = judge(t.rows, t.total, item, good, t.sido)
            if copied and len(found) > .5 * len(t.rows):   # 앞 책의 열이 그대로 남은 표
                for r in t.rows + ([t.total] if t.total else []):
                    for p, why in copied.items():
                        r.setdefault("비움", set()).add((item, p))
                        log.say(r["곳"], "원문 열이 앞 책의 값", item=item, part=p, raw=r["원문"][item][p], what="비움", why=why, note=f"{item} {p}: 원문 {r['원문'][item][p]}은 앞 책의 값이 남은 것으로 보여 비움")
                continue
            for p, why in copied.items():
                log.say((*t.rows[0]["곳"][:4], ""), "앞 책과 같은 값이 많음", item=item, part=p, what="그대로 둠", why=why)
                t.copied = getattr(t, "copied", {})
                t.copied[item] = p
            for r, p, why, x in found:
                n = r["원문"][item]
                if p:
                    r.setdefault("비움", set()).add((item, p))
                    log.say(r["곳"], why, item=item, part=p, raw=n[p], calc=x, what="비움", why="나머지 두 칸과 관 수로 셈함", note=f"{item} {p}: 원문 {n[p]}, 셈하면 {comma(round(x)) if x is not None else '모름'}({why.replace('원문 ', '')})")
                else:
                    log.say(r["곳"], why, item=item, raw=" / ".join(n[q] or "-" for q in PARTS), calc=x, what="그대로 둠", why="어느 칸이 틀렸는지 가리지 못함. 셈한 값은 공립·사립이 맞을 때의 합계", note=f"{item}: 공립·사립·합계 원문 {' / '.join(n[q] or '-' for q in PARTS)}(으)로 서로 안 맞음")
            if t.total and good[t.sido, ""][2]:   # 시도 줄 자체
                x, n = t.total["값"][item], good[t.sido, ""]
                off = [p for p in PARTS if (item, p) not in t.total.get("비움", set())]
                fixed = {}
                for p in off:
                    i = PARTS.index(p)
                    use = [r for r in t.rows if good[t.sido, r["이름"]][i]]
                    if use and x[p] is not None and all((item, p) not in r.get("비움", set()) for r in use):
                        s = sum((r["값"][item][p] or 0) * good[t.sido, r["이름"]][i] for r in use) / n[i]
                        if abs(s - x[p]) > max(1.01, .002 * x[p]):
                            fixed[p] = s
                if found and any(p == "" for _, p, *_ in found):
                    fixed = {}
                for p, s in fixed.items():
                    if item in ROUGH and abs(s - x[p]) <= 1.51:
                        continue
                    t.total.setdefault("비움", set()).add((item, p))
                    log.say(t.total["곳"], "원문 시도 줄이 시군구 줄과 안 맞음", item=item, part=p, raw=t.total["원문"][item][p], calc=s, what="시도 줄의 이 칸을 비움", why="시군구 줄은 관 수로 무게 둔 평균", note=f"{item} {p}: 원문 {t.total['원문'][item][p]}, 시군구 줄로 셈하면 {comma(round(s))}")


def ratios(tables, good, log):
    """쓰지 않는 칸(비율, 한 관당 인구)과 지원 관 수의 합을 맞대 본다."""
    done = {}
    for t in tables:
        rows = t.rows + ([t.total] if t.total else [])
        if t.kind == "현황":
            for r in rows:
                a, b, n = good[t.sido, "" if r is t.total else r["이름"]]
                for p, k in (("공립", a), ("사립", b)):
                    x = r["값"]["%"][p]
                    if x is not None and n and abs(x - 100 * k / n) > (.51 if "." not in r["원문"]["%"][p] else .06):
                        log.say(r["곳"], "원문 비율이 안 맞음", item="비율(%)", part=p, raw=r["원문"]["%"][p], calc=100 * k / n, what="결과에 넣지 않는 칸", why="관 수로 다시 셈함")
                pop, per = r["값"]["인구"]["합계"], r["값"]["한 관당 인구"]["합계"]
                if pop and n and (per is None or abs(per - pop / n) > 1.01):
                    r.setdefault("비움", set()).add(("한 관당 인구", "합계"))
                    log.say(r["곳"], "원문 한 관당 인구가 안 맞음", item="한 관당 인구", part="합계", raw=r["원문"]["한 관당 인구"]["합계"], calc=pop / n, what="비움", why="총인구 ÷ 관 수", note=f"한 관당 인구: 원문 {r['원문']['한 관당 인구']['합계']}, 셈하면 {comma(round(pop / n))}")
            s = sum(r["값"]["인구"]["합계"] or 0 for r in t.rows)
            if t.total and any(r["값"]["인구"]["합계"] is None for r in t.rows) is False and s != t.total["값"]["인구"]["합계"]:
                log.say(t.total["곳"], "원문 시도 줄이 시군구 줄과 안 맞음", item="인구", part="합계", raw=t.total["원문"]["인구"]["합계"], calc=s, what="그대로 둠", why="시군구 인구를 더한 값과 다름(없는 시군구 줄이 있거나 오타)", note=f"인구: 시군구를 더하면 {comma(s)}")
        elif t.kind == "지원":
            for r in rows:
                n, v = good[t.sido, "" if r is t.total else r["이름"]], r["값"]
                g = v["지원받는 관"]
                if (g["공립"] or 0) + (g["사립"] or 0) != (g["합계"] or 0):
                    log.say(r["곳"], "원문 합이 안 맞음", item="지원받는 관", raw=" / ".join(r["원문"]["지원받는 관"][p] for p in PARTS), what="그대로 둠", why="공립+사립이 합계와 다름", note="지원받는 관: 공립+사립이 합계와 다름")
                for i, p in enumerate(PARTS):
                    x, k = v["지원받는 관 %"][p], trio(r)[i]
                    if k and abs((x or 0) - 100 * (g[p] or 0) / k) > .06:
                        done.setdefault((t.book, r["쪽"], t.number, t.sido, p), []).append((r["곳"][4] or "시도 줄", r["원문"]["지원받는 관 %"][p], 100 * (g[p] or 0) / k))
    for (book, page, no, sido, p), w in done.items():
        log.say((book, page, no, sido, w[0][0] if len(w) == 1 else f"{len(w)}줄"), "원문 비율이 안 맞음", item="지원받는 관 비율(%)", part=p, raw=w[0][1] if len(w) == 1 else "여러 값", calc=w[0][2] if len(w) == 1 else None, what="결과에 넣지 않는 칸", why="관 수로 다시 셈함")


# ── 본문의 시도·전국 표 ──
def blocks(pp, title, start, minus=None):
    """제목이 맞는 본문 표들 → (쪽, 표 번호, 제목, 줄들). 목차(끝이 쪽 번호)는 뺀다. 표는 다음 표·그림·소제목에서 끝난다."""
    for n, page in enumerate(pp, 1):
        cur = None
        for line in page.split("\n"):
            s = re.sub(r"\s+", " ", line).strip()
            m = HEAD.match(s)
            if m or re.match(r"[□¡◇◦❯○]|\[그림|[<〈]그림|- [가-힣]|\d+\. [가-힣]", s):
                if cur:
                    yield cur
                cur = None
                if m and n >= start and re.search(title, m[3]) and not re.search(r"\.{3}|\s\d+$", m[3]) and not (minus and re.search(minus, s)):
                    cur = (n, m[2], m[3], [])
            elif cur and s:
                cur[3].append(line)
        if cur:
            yield cur


def numbers(line):
    """줄의 수 토큰. 붙어 나온 수(17,478,22712,589,610)는 쉼표 자리로 가르고 '2019년'·'1관당'·'2인' 같은 글 속의 수는 뺀다."""
    s = re.sub(r"20\d\d ?년(도)?|\d+ ?관 ?당|\d+인( 이상)?", " ", line)
    t = NUM.findall(s)
    return t[1:] if t and re.match(r"\s*20[12]\d\s", s) and re.fullmatch(r"20[12]\d", t[0]) else t


def years_in(lines):
    out = []
    for x in lines:
        found = re.findall(r"(20[12]\d) ?년", x) or (re.findall(r"20[12]\d", x) if re.fullmatch(r"[\s\d가-힣]*?(\s*20[12]\d){2,}\s*", x) else [])
        out += [int(y) for y in found if int(y) not in out]
    return out


def product(axes, years):
    """축 [이름, 값들] 들을 곱해 칸마다의 {축: 값}."""
    out = [{}]
    for name, vals in axes:
        out = [dict(o, **{name: v}) for o in out for v in (years if vals is None else vals)]
    return out


def national(text, conf, log):
    """전국 표들 → {(해, 항목, 단위): {책: {부분: 값, '쪽', '표'}}}"""
    out, lost = {}, []
    for spec in conf["본문 전국 표"]:
        for y in map(str, spec["책"]):
            if y not in text:
                continue
            years = spec.get("해") or conf["책"][y]["본문 표의 해"]
            pp = text[y] if "자르기" not in spec else text[y, tuple(spec["자르기"])]
            hit = next(blocks(pp, spec["제목"], conf["책"][y].get("본문 표 시작 쪽", 1), spec.get("제목 빼기")), None)
            if not hit:
                lost.append(f"{y} {spec['이름']}: 표를 못 찾음")
                continue
            n, no, title, lines = hit
            seen = years_in(lines) or years_in([title])
            if seen and not set(years) <= set(seen):
                fixed = any(f["책"] == y and f["표"] == spec["이름"] for f in conf["머리글을 고쳐 읽은 표"])
                log.say((y, n, no, "전국", ""), "원문 머리글의 해가 이상함", item=spec["이름"], raw="·".join(map(str, seen)), what="·".join(map(str, years)) + "년으로 읽음", why=next((f["까닭"] for f in conf["머리글을 고쳐 읽은 표"] if fixed and f["책"] == y and f["표"] == spec["이름"]), "확인 필요"))
            for g in spec["묶음"]:
                rows = product(g["줄"], years)
                cols = g.get("칸 그대로") or product(g["칸"], years)
                got = [t for t in (numbers(x) for x in lines if not g.get("줄 낱말") or re.search(r"\d" + g["줄 낱말"], x)) if len(t) == g["수"]]
                if len(got) < len(rows):
                    lost.append(f"{y} {spec['이름']}: 수 {g['수']}개인 줄이 {len(got)}개(필요 {len(rows)})")
                    continue
                for r, toks in zip(rows, got):
                    for c, tok in zip(cols, toks):
                        if isinstance(c, list):
                            c = {"해" if isinstance(c[0], int) else "항목": c[0], "부분": c[1]}
                        k = {**r, **(c or {})}
                        if c is None or not k.get("항목") or not k.get("부분") or not k.get("해"):
                            continue
                        x, bad = value(tok, False)
                        name, unit = k["항목"].split("|")
                        e = out.setdefault((k["해"], name, unit), {}).setdefault(y, {"쪽": n, "표": no})
                        e[k["부분"]] = x
    return out, lost


def provinces(text, conf, log):
    """본문 시도 표 → {(해, 시도 또는 '전국', 항목): {책: {부분: 값, '쪽', '표'}}}"""
    out, lost = {}, []
    for spec in conf["본문 시도 표"]:
        for y in map(str, spec["책"]):
            if y not in text:
                continue
            seen = 0
            for n, no, title, lines in blocks(text[y], spec["제목"], conf["책"][y].get("본문 표 시작 쪽", 1)):
                years = [int(re.match(r"(20\d\d)", title)[1])] if spec.get("끝 칸") else [int(x) for x in re.findall(r"20\d\d", title)] if spec["해"] == "제목" else conf["책"][y]["본문 표의 해"]
                rows = 0
                for line in lines:
                    m = ROW.match(line)
                    name = m[1].split()[-1].split(".")[-1] if m else ""
                    if name not in SHORT and name not in TOTAL:
                        continue
                    toks = numbers(m[2])
                    if spec.get("끝 칸"):
                        if name in TOTAL or len(toks) < 7:
                            continue
                        got = [(years[0], "합계", toks[-1])]
                    elif len(toks) != spec["수"]:
                        continue
                    else:
                        got = [(years[c[0]], c[1], tok) for c, tok in zip(spec["칸"], toks) if c[1]]
                    rows += 1
                    for yr, p, tok in got:
                        x, _ = value(tok, False)
                        out.setdefault((yr, SHORT.get(name, "전국"), spec["이름"]), {}).setdefault(y, {"쪽": n, "표": no})[p] = x
                seen += rows >= 17
                if rows < 17:
                    lost.append(f"{y} {title}: 시도 {rows}곳만 읽음")
            if not seen:
                lost.append(f"{y} 시도 {spec['이름']}: 표를 못 찾음")
    return out, lost


def latest(e):
    """여러 책이 같은 해 값을 적었을 때 가장 뒤 책의 값(고친 값일 수 있음). (책, 값, 다른 책 가운데 다르게 적은 것들)"""
    y = max(e)
    pick = lambda v: tuple(v.get(p) for p in PARTS)   # noqa: E731
    same = lambda a, b: all(p is None or q is None or abs(p - q) <= .051 or (abs(p - q) <= .51 and (p == int(p)) != (q == int(q))) for p, q in zip(a, b))   # noqa: E731
    return y, e[y], [(k, pick(e[k])) for k in sorted(e) if k != y and not same(pick(e[k]), pick(e[y]))]


# ── 한 줄 표 ──
def heads():
    out = [("관 수", "관 수", "합계", ""), ("공립", "관 수", "공립", ""), ("사립", "관 수", "사립", ""), ("인구", "인구", "합계", "명"), ("한 관당 인구", "한 관당 인구", "합계", "명")]
    unit = {"한 관 면적": "㎡", "한 관 장서": "권", "한 관 운영일": "일", "한 관 대출": "권", "한 관 직원": "명", "한 관 자원봉사자": "명", "한 관 지출": "원", "지원받는 관": "관"}
    for n, u in unit.items():
        out += [(n if p == "합계" else f"{n}_{p}", n, p, u) for p in ("합계", "공립", "사립")]
    out += [(n, n, "합계", "권" if "지출" not in n else "원") for n in SUMS]
    return [(h if not u else f"{h[:-4]}({u}, 어림)" if h.endswith("(어림)") else f"{h}({u})", n, p) for h, n, p, u in out]


HEADS = heads()


def merge(rows):
    """인천 옛 중구·동구처럼 지금 한 묶음인 줄을 관 수로 무게 둬 더한다. 직원·자원봉사자는 정수라 비운다."""
    if len(rows) == 1:
        return rows[0]
    out = {"값": {}, "쪽": rows[0]["쪽"], "이름": "·".join(r["이름"] for r in rows), "원문 시도": rows[0]["원문 시도"]}
    get = lambda r, n, p: r["값"].get(n, {}).get(p)   # noqa: E731
    for n in ("관 수", "인구", "지원받는 관"):
        out["값"][n] = {p: None if any(get(r, n, p) is None for r in rows) else sum(get(r, n, p) for r in rows) for p in PARTS}
    for n in AVG:
        if n not in ROUGH:
            out["값"][n] = {}
            for p in PARTS:
                w = [(r["값"]["관 수"][p], get(r, n, p)) for r in rows if r["값"]["관 수"][p]]
                out["값"][n][p] = None if not w or any(x is None for _, x in w) else round(sum(k * x for k, x in w) / sum(k for k, _ in w))
    a, b = out["값"]["인구"]["합계"], out["값"]["관 수"]["합계"]
    out["값"]["한 관당 인구"] = {"합계": round(a / b) if a and b else None}
    return out


def line(r, first, notes):
    v = {k: dict(x) for k, x in r["값"].items()}
    n = v["관 수"]["합계"]
    for s, a in SUMS.items():
        x = v.get(a, {}).get("합계")
        v[s] = {"합계": x * n if x is not None and n else None}
    out = dict(first)
    for h, name, p in HEADS:
        x = v.get(name, {}).get(p)
        if name in AVG and not v["관 수"].get(p) and not x:   # 관이 없는데 적힌 0
            x = None
        out[h] = show(x)
    return dict(out, **{"책 쪽": r["쪽"], "확인": " · ".join(dict.fromkeys(notes))})


def gather(tables, good, blank):
    """표들 → {(시도, 시군구 이름 또는 ''): {'값', '쪽', '원문 시도'}}"""
    out = {}
    for t in tables:
        for r in t.rows + ([t.total] if t.total else []):
            k = (t.sido, "" if r is t.total else r["이름"])
            e = out.setdefault(k, {"값": {}, "쪽들": {}, "이름": r["이름"], "원문 시도": t.sido_raw})
            e["쪽들"][t.kind] = r["쪽"]
            for n, v in r["값"].items():
                if n == "관":
                    if t.kind == "현황":
                        e["값"]["관 수"] = {p: None if blank.get(k) == p else x for p, x in zip(PARTS, good[k])}
                elif n not in ("%", "지원받는 관 %"):
                    e["값"][n] = {p: None if (n, p) in r.get("비움", ()) else x for p, x in v.items()}
    for e in out.values():
        e["쪽"] = "·".join(f"{k} {n}" for k, n in e.pop("쪽들").items())
        if e["값"]["관 수"]["합계"] and "지원받는 관" in e["값"]:
            e["값"]["지원받는 관"] = {p: 0 if x is None else x for p, x in e["값"]["지원받는 관"].items()}
    return out


def compare(rows, root):
    """data/small_library(관마다의 원표로 센 2022·2024·2025년)와 맞댄다. 관당 평균은 그쪽 합 ÷ 관 수."""
    p = os.path.join(root, SELF)
    if not os.path.exists(p):
        return {}
    other = {(r["판"], r["시도"], r["시군구"]): r for r in P.read_csv(p)}
    pairs = [("관 수", "관 수", 0), ("공립", "공립", 0), ("사립", "사립", 0), ("인구(명)", "인구", 0), ("한 관 장서(권)", "장서(권)", 1), ("한 관 면적(㎡)", "건물면적(㎡)", 1), ("한 관 대출(권)", "대출(권)", 1), ("한 관 지출(원)", "지출_합계(원)", 1), ("한 관 직원(명)", "직원(명)", 1), ("지원받는 관(관)", "지원 받는 관", 0)]
    out = {}
    for y in sorted({k[0] for k in other} & {r["실적연도"] for r in rows}):
        mine = {(r["시도"], r["시군구"]): r for r in rows if r["실적연도"] == y}
        theirs = {k[1:]: r for k, r in other.items() if k[0] == y}
        e = out[y] = {"둘 다 있는 시군구": len(set(mine) & set(theirs)), "이 표에만": sorted(" ".join(k) for k in set(mine) - set(theirs) if mine[k]["관 수"] not in ("", "0")), "그쪽에만": sorted(" ".join(k) for k in set(theirs) - set(mine))}
        for h, o, per in pairs:
            w = [(k, float(mine[k][h]), float(theirs[k][o]) / (float(theirs[k]["관 수"]) if per else 1)) for k in sorted(set(mine) & set(theirs)) if mine[k].get(h) and theirs[k].get(o)]
            if w:
                off = [(k, a, b) for k, a, b in w if abs(a - b) > (1.01 if per else 0)]
                e[h] = {"견준 시군구": len(w), "같음": len(w) - len(off), "다름": [f"{' '.join(k)} {comma(a)} / {comma(round(b, 1))}" for k, a, b in off[:8]] + ([f"… 모두 {len(off)}곳"] if len(off) > 8 else [])}
    return out


def run(src, root=ROOT, conf=None, today=None, log=print, text=None):
    """text 를 주면(시험) PDF 대신 {책: 쪽마다의 글} 을 쓴다."""
    conf = conf or read_json(root, CONF)
    out = os.path.join(root, OUT)
    if text is None:
        with tempfile.TemporaryDirectory() as work:
            pdf = books(src, conf, work)
            with ThreadPoolExecutor(6) as pool:
                text = dict(zip(pdf, pool.map(pages, pdf.values())))
            for s in conf["본문 전국 표"]:
                for y in map(str, s["책"]) if "자르기" in s else ():
                    if y in pdf:
                        text[y, tuple(s["자르기"])] = pages(pdf[y], s["자르기"])
    missing = [y for y in conf["책"] if y not in text]
    if missing:
        log(f"::warning::책이 모자라 쓰지 않음: {missing}")
        return {}
    old = read_json(root, "catalog", "library_panel.json")["옛 시군구"]
    codes, group, known = P.codes_for(root)
    known |= {("광주광역시", g) for g in ("동구", "서구", "남구", "북구", "광산구")}
    errs = Log()
    body, lost = provinces(text, conf, errs)
    nat, lost2 = national(text, conf, errs)
    lost += lost2
    table, extra, sido_rows, read, before, unknown = [], [], [], {}, {}, []
    kinds = {k["종류"]: k for k in conf["부록 표"]}
    for y, b in conf["책"].items():
        if b["부록 제목"] == "없음":
            continue
        tables = appendix(y, text[y], conf, errs)
        need = [k for k in kinds if k != "지원" or int(y) >= 2019]
        short = [f"{y} {k} {len([t for t in tables if t.kind == k])}/17" for k in need if len({t.sido for t in tables if t.kind == k and t.total}) != 17]
        if short:
            lost += short
            continue
        for t in tables:
            cells(t, conf, errs)
        for t in tables:
            if t.kind != "현황":
                rename(t, next(x for x in tables if x.sido == t.sido and x.kind == "현황"), errs)
        good, blank = settle_counts(tables, errs)
        averages(tables, good, before, errs)
        ratios(tables, good, errs)
        before = {(t.sido, r["이름"], i): r["값"][i] for t in tables for r in t.rows for i in r["값"] if i in AVG}
        flat = gather(tables, good, blank)
        read[y] = {"시군구": sum(1 for k in flat if k[1]), "표": len(tables), "시군구 줄": sum(len(t.rows) for t in tables)}
        for sd in sorted({k[0] for k in flat}):   # 부록의 시도 줄과 본문 표
            e = flat[sd, ""]
            for name, kind in (("관 수", ""), ("한 관 장서", "시설"), ("한 관 면적", "시설")):
                ref = body.get((int(y), sd, name))
                if not ref:
                    continue
                bk, v, _ = latest(ref)
                for p in PARTS if name == "관 수" else ("합계",):
                    a = e["값"][name].get(p)
                    raw = next(t.total for t in tables if t.sido == sd and t.kind == (kind or "현황"))
                    shown = raw["원문"]["관" if name == "관 수" else name][p]
                    a = a if a is not None else value(shown)[0]
                    if a is None or v.get(p) is None or abs(a - v[p]) <= (0 if name == "관 수" else 1.01):
                        continue
                    where = (y, raw["쪽"], raw["곳"][2], sd, "")
                    errs.say(where, "부록과 본문이 다름", item=name, part=p, raw=shown, calc=v[p], what="시도 표에는 본문 값을 씀. 시군구 줄은 그대로 둠", why=f"{bk}년도 책 본문 표 {v['표']}({v['쪽']}쪽)의 값", note=f"{name}: 부록 시도 줄 {shown}, 본문 {comma(v[p])}")
                    if name != "관 수":
                        for k in flat:
                            if k[0] == sd and k[1] and flat[k]["값"]["관 수"]["합계"] and flat[k]["값"][name]["합계"] is not None:
                                errs.notes.setdefault((y, *k), []).append(f"{name}: 이 시도의 부록 평균({shown})이 본문({comma(v[p])})과 달라 고치기 전 값일 수 있음")
        spots = {}
        for (sd, name), e in flat.items():
            if name:
                a, g = P.place(sd, "세종특별자치시" if name == "세종시" else name, old)
                if (a, g) not in known:
                    unknown.append(f"{y} {sd} {name}")
                spots.setdefault((a, P.unit(a, g)), []).append(((sd, name), g, e))
        for (a, (_, g)), w in sorted(spots.items(), key=lambda t: (t[0][0], t[0][1][1])):
            notes = [f"{k[1]} {n}" if len(w) > 1 else n for k, _, e in w for n in errs.notes.get((y, *k), [])]
            cs = codes_of(a, w[0][1], group, codes)
            first = {"실적연도": y, "시도": a, "시군구": g, **cs, "원문 시도": w[0][2]["원문 시도"], "원문 시군구": "·".join(e["이름"] for _, _, e in w)}
            if len(w) > 1:
                notes.insert(0, "원문 두 줄을 관 수로 무게 둬 묶음(원문 줄은 incheon_old_gu.csv)")
                for k, _, e in w:
                    extra.append(line(e, {"실적연도": y, "시도": a, "시군구": e["이름"], "시군구코드": "", "든 코드": "", "원문 시도": e["원문 시도"], "원문 시군구": e["이름"]}, errs.notes.get((y, *k), [])))
            table.append(line(merge([e for *_, e in w]), first, notes))
        for sd in {k[0] for k in flat}:
            sido_rows.append((y, sd, flat[sd, ""], errs.notes.get((y, sd, ""), [])))
    if lost or unknown:
        log(f"::warning::못 읽은 표가 있어 쓰지 않음: {lost[:12]} · 모르는 시군구 {unknown[:12]}")
        return {}
    done = by_sido(sido_rows, body, conf)
    series, clash = by_nation(nat, body, errs)
    return write(root, out, conf, table, extra, done, series, errs, read, clash, today, log)


def codes_of(sd, g, group, codes):
    cs = group.get(P.unit(sd, g)[0]) or [codes.code(sd, g)]
    return {"시군구코드": cs[0], "든 코드": "·".join(cs)}


def by_sido(rows, body, conf):
    """시도 × 해. 부록이 없는 해(2010~2013, 2015, 2018)는 본문 표의 관 수와 관당 평균(합계)만 있다."""
    mine = {(int(y), sd): (e, notes) for y, sd, e, notes in rows}
    out = []
    for yr, sd in sorted({k[:2] for k in body if k[1] != "전국"} | set(mine)):
        e, notes = mine.get((yr, sd), (None, []))
        e = e or {"값": {"관 수": {p: None for p in PARTS}}, "쪽": ""}
        v, src, notes = {k: dict(x) for k, x in e["값"].items()}, [], list(notes)
        for name in ("관 수", "한 관 장서", "한 관 면적", "한 관 열람석"):
            ref = body.get((yr, sd, name))
            if not ref:
                continue
            bk, b, other = latest(ref)
            v.setdefault(name, {}).update({p: b[p] for p in PARTS if b.get(p) is not None})
            if name == "관 수" and None in v[name].values() and v[name].get("합계") is not None:   # 옛 표의 '-'는 0관
                v[name] = {p: x or 0 for p, x in v[name].items()}
            src.append(f"{name} {bk}년도 책 {b['쪽']}쪽")
            notes += [f"{name}: {k}년도 책에는 {' / '.join(comma(x) for x in w if x is not None)}" for k, w in other]
        r = line({"값": v, "쪽": e["쪽"]}, {"실적연도": yr, "시도": sd}, notes)
        r["한 관 열람석(석)"] = show(v.get("한 관 열람석", {}).get("합계"))
        r["본문 표"] = " · ".join(src)
        r["책 쪽"], r["확인"] = r.pop("책 쪽"), r.pop("확인")
        out.append(r)
    return out


def by_nation(nat, body, errs):
    """항목 × 해. 여러 책이 적은 해는 가장 뒤 책의 값을 쓰고 다르게 적은 책을 함께 적는다."""
    out, clash = [], 0
    for (yr, sd, name), e in body.items():
        if sd == "전국" and name == "관 수":
            for k, v in e.items():
                nat.setdefault((yr, "관 수", "관"), {}).setdefault(k, v)
    count = {yr: latest(e)[1] for (yr, n, _), e in nat.items() if n == "관 수"}
    order = {n: i for i, n in enumerate(dict.fromkeys(k[1] for k in nat))}
    first = ["관 수", "기준 미달", "폐관", "휴관", "조사에서 빠진 관"]
    nat = {k: e for k, e in nat.items() if any(v.get(p) is not None for v in e.values() for p in PARTS)}
    for (yr, name, unit), e in sorted(nat.items(), key=lambda t: ((0, first.index(t[0][1])) if t[0][1] in first else (1, order[t[0][1]]), t[0][0])):
        bk, v, other = latest(e)
        v, notes, where = dict(v), [f"{k}년도 책에는 {' / '.join(comma(x) if x is not None else '-' for x in w)}" for k, w in other], (bk, v["쪽"], v["표"], "전국", "")
        clash += bool(other)
        a, b, t = (v.get(p) for p in PARTS)
        n = tuple((count.get(yr) or {}).get(p) for p in PARTS)
        if unit == "관" or not name.startswith(("한 관", "대출하는 한 관")):
            if name == "지원받는 관" and a is None and t is not None and t == b:
                notes.append("공립은 묻지 않은 해라 합계를 비움(원문은 합계 칸에 사립 수를 적음)")
                v["합계"] = None
            elif None not in (a, b, t) and abs(a + b - t) > 5e-7 * t + 1:
                calc = t - b
                notes.append(f"공립+사립이 합계와 다름(원문 공립 {comma(a)}, 합계에서 사립을 빼면 {comma(calc)})")
                same = [m for (y2, m, _), x in nat.items() if y2 == yr and m != name and latest(x)[1].get("공립") == a and a]
                errs.say(where, "원문 합이 안 맞음", item=f"{yr}년 {name}", part="공립", raw=comma(a), calc=calc, what="공립을 비움" if same else "그대로 둠", why=f"{same[0]}의 공립 값과 똑같다" if same else "")
                if same:
                    notes[-1] += f". 원문 값은 {same[0]}의 공립 값이라 비움"
                    v["공립"] = None
        elif name.startswith("한 관") and None not in (a, b, t) and None not in n:
            calc = mean({"공립": a, "사립": b}, n)
            twin = next((m for (y2, m, u), x in nat.items() if y2 == yr and m != name and u in ("권", "명") and a >= 1000 and latest(x)[1].get("공립") == a), "")
            w = latest(nat[yr, name.removeprefix("한 관 "), unit])[1] if (yr, name.removeprefix("한 관 "), unit) in nat else {}
            whole = None not in [w.get(p) for p in PARTS] and abs(w["공립"] + w["사립"] - w["합계"]) <= 5
            off = [(p, w[p] / n[i]) for i, p in enumerate(PARTS) if w.get(p) is not None and abs(w[p] / n[i] - v[p]) > max(1.01, .001 * v[p])]
            if twin:   # 다른 항목의 공립 값이 들어감
                x = implied({"공립": a, "사립": b, "합계": t}, n, "공립")
                notes.append(f"공립: 원문 {comma(a)}은 「{twin}」의 공립 값이라 비움. 합계와 사립으로 셈하면 {comma(round(x))}")
                errs.say(where, "원문 합이 안 맞음", item=f"{yr}년 {name}", part="공립", raw=comma(a), calc=x, what="비움", why=f"「{twin}」의 공립 값과 똑같다")
                v["공립"] = None
            elif off:
                for p, x in off:
                    notes.append(f"{p}: 원문 {comma(v[p])}, 총수 ÷ 관 수는 {comma(round(x))}" + ("" if whole else "(총수도 공립+사립이 합계와 다름)"))
                    errs.say(where, "원문 평균이 총수 ÷ 관 수와 다름", item=f"{yr}년 {name}", part=p, raw=comma(v[p]), calc=x, what="비움" if whole else "그대로 둠", why="같은 책의 총수를 관 수로 나눔")
                    if whole:
                        v[p] = None
            elif abs(calc - t) > max(.16, .02 * t):
                notes.append(f"공립·사립을 관 수로 무게 두면 {comma(round(calc, 1))}(원문 합계 {comma(t)})")
                errs.say(where, "원문 합이 안 맞음", item=f"{yr}년 {name}", raw=" / ".join(comma(x) for x in (a, b, t)), calc=calc, what="그대로 둠", why="공립·사립 평균을 관 수로 무게 둔 값과 합계가 다름")
        out.append({"실적연도": yr, "항목": name, "단위": unit, **{p: show(v.get(p)) for p in PARTS}, "책": bk, "쪽": v["쪽"], "표": v["표"], "확인": " · ".join(notes)})
    return out, clash


def describe(conf, series):
    out = []
    for it in conf["항목"]:
        cols = [h for h, n, p in HEADS if n == it["이름"] or (it["이름"] in ("공립", "사립") and h == it["이름"])]
        if it["이름"] == "관 수":
            cols = ["관 수"]
        if it["이름"] == "한 관 열람석":
            cols = ["한 관 열람석(석)"]
        out.append({"항목": it["이름"], "단위": it["단위"], "뜻": it["뜻"], "시군구 표에 있는 해": it["시군구 표에 있는 해"], "해 비교": it["해 비교"], "주의": it["주의"], "어디서": {"부록": "부록의 시군구 표", "본문": "본문의 시도 표", "셈": "이 표에서 셈"}[it["어디서"]], "칸 이름": " · ".join(cols)})
    have = {it["이름"] for it in conf["항목"]}
    for n in dict.fromkeys(r["항목"] for r in series):
        rs = [r for r in series if r["항목"] == n]
        if n not in have:
            out.append({"항목": n, "단위": rs[0]["단위"], "뜻": conf["전국에만 있는 항목"].get(n, ["", ""])[0], "시군구 표에 있는 해": "", "해 비교": conf["전국에만 있는 항목"].get(n, ["", "", "이어짐"])[2], "주의": conf["전국에만 있는 항목"].get(n, ["", ""])[1], "어디서": f"본문의 전국 표(national_year.csv {rs[0]['실적연도']}~{rs[-1]['실적연도']})", "칸 이름": ""})
    return out


def write(root, out, conf, table, extra, sido, series, errs, read, clash, today, log):
    last = max(r["실적연도"] for r in table)
    plain = [("관 수", "작은도서관 수", "관"), ("공립", "공립 작은도서관 수", "관"), ("사립", "사립 작은도서관 수", "관"), ("지원받는 관(관)", "지자체·공공도서관 지원을 받는 작은도서관 수", "관"), ("장서(권, 어림)", "작은도서관 장서(관당 평균 × 관 수)", "권"), ("대출(권, 어림)", "작은도서관 대출(관당 평균 × 관 수)", "권"), ("지출(원, 어림)", "작은도서관 지출(관당 평균 × 관 수)", "원")]
    # 정리층(collectors/unify.py)이 옛 인천 구를 새 구에 붙이는 이름 그대로 적는다: 묶은 줄 대신 원문 줄
    now = [r for r in table if r["실적연도"] == last and "·" not in r["원문 시군구"]] + [r for r in extra if r["실적연도"] == last]
    names = {id(r): r["원문 시군구"] if "(" in r["시군구"] else r["시군구"] for r in now}
    codes = U.Codes(U.build_codes(root))
    common = [{"시도": r["시도"], "시군구": names[id(r)], "시군구코드": codes.code(r["시도"], U.norm_sgg(r["시도"], names[id(r)])), "항목": n, "값": r[h], "단위": u, "기준일": last} for r in sorted(now, key=lambda r: (r["시도"], names[id(r)])) for h, n, u in plain if r[h] != ""]
    desc = describe(conf, series)
    os.makedirs(out, exist_ok=True)
    files = {"by_sigungu_year.csv": table, "incheon_old_gu.csv": extra, "by_sigungu.csv": common, "by_sido_year.csv": sido, "national_year.csv": series, "columns.csv": desc, "source_errors.csv": list(errs)}
    for n, rows in files.items():
        U.write_csv(os.path.join(out, n), rows, list(rows[0]) if rows else CHECK)
    kinds = {}
    for r in errs:
        kinds[r["갈래"]] = kinds.get(r["갈래"], 0) + 1
    tested = checked(table, sido)
    s = conf["원천"]
    meta = {
        "자료": "작은도서관 운영 실태조사 보고서의 해마다 표(시군구 2014~2025, 시도·전국 2010~2025)", "세분화 칸": "B2 작은·학교·전문도서관 > 시계열",
        "원천": f"{s['이름']}(공공데이터포털 {s['공공데이터포털 번호']}, PDF 12권)", "원천주소": s["주소"], "원본 둔 곳": s["원본"], "정의": CONF.replace(os.sep, "/"),
        "만든 방법": "collectors/small_library_report.py. PDF 글자층을 pdftotext 로 꺼내 부록의 시군구 표와 본문의 연도별 표를 읽고, 합·무게 평균·시도 줄·본문·다른 해 책과 맞대 원문이 틀린 칸을 비움. 표를 가공한 것임을 함께 적는다",
        "수집일": today or dt.date.today().isoformat(), "기준일": f"{last}년 실적(그해 12월 말 현황)", "이용조건": s["이용조건"], "상태": "완료", "건수": len(table),
        "파일": {n: len(rows) for n, rows in files.items()},
        "책": {y: {"조사 기간": b["조사 기간"], **({"시군구 표": read[y]} if y in read else {"시군구 표": "없음"}), **({"주의": b["주의"]} if b.get("주의") else {})} for y, b in conf["책"].items()},
        "없는 해": "2015·2018년도 책은 원천 묶음에 없다. 그 두 해는 이웃 책의 연도별 표로 시도·전국 값만 있고 시군구 값은 없다",
        "맞대 본 결과": tested, "원문에서 맞지 않는 곳(source_errors.csv)": dict(sorted(kinds.items(), key=lambda t: -t[1])), "책마다 다르게 적은 전국 값": clash,
        "data/small_library 와 맞대 보기(이 표 / 그쪽)": compare(table, root),
        "읽는 법": [
            "실적연도는 책의 '○○년도'와 같다. 그해 1~12월 실적과 12월 말 현황이고 책은 이듬해 나왔다",
            "관당 평균(한 관 …)이 원문의 값이다. '어림' 칸은 평균에 관 수를 곱한 것으로 원문에 없다",
            "'확인' 칸이 찬 줄은 원문이 서로 안 맞거나 고쳐 읽은 곳이 있다는 뜻이다. 빈 값은 0이 아니라 원문이 틀려 비웠거나, 관이 없거나, 그해에 묻지 않은 것이다",
            "관 수는 휴관·폐관을 뺀 수라 해마다의 증감에는 쉬었다 다시 연 곳이 섞인다. 늘고 준 것을 개관·폐관으로 읽지 않는다",
            "한 관 직원·자원봉사자는 원문이 정수로만 적어 견주는 데 쓰지 않는다",
            "인천은 옛 중구·동구와 옛 서구로 묶는다(data/small_library 와 같은 이름). 군위군은 2022년까지 원문이 경상북도에 적었으나 지금 경계인 대구광역시로 옮겨, 시군구를 더한 값이 그해 시도 줄과 다르다",
            "대출은 2022·2024년에 관마다의 표로 되셈해 보니 모든 관 수로 나눈 것이다. 본문의 '대출하는 한 관 대출'과 다르다",
            "이용자·사서·프로그램·상호대차는 부록에 없어 시군구 값이 없다. 전국 값만 national_year.csv 에 있다",
            "관이 한두 곳뿐인 시군구의 값도 원문이 공개한 대로 두었다"],
    }
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"작은도서관 보고서 표: 시군구 줄 {len(table)} · 시도 줄 {len(sido)} · 전국 {len(series)} · 원문 안 맞는 곳 {len(errs)}")
    return meta


def checked(table, sido):
    """결과 표에 남은 값으로 다시 맞댄 수(비운 칸은 빠짐)."""
    f = lambda r, h: float(r[h]) if r.get(h) not in (None, "") else None   # noqa: E731
    out = {}
    lines = [r for r in table if "·" not in r["원문 시군구"]]   # 묶은 줄은 직원 칸을 일부러 비워 뺀다
    spot = [(r, h) for r in lines for h, n, p in HEADS if n in AVG and f(r, "관 수" if p == "합계" else p)]
    out["원문이 틀려 비운 관당 평균 칸"] = f"{sum(r[h] == '' for r, h in spot)}/{len(spot)}칸"
    w = [r for r in table if None not in (f(r, "관 수"), f(r, "공립"), f(r, "사립"))]
    out["공립+사립=관 수"] = f"{sum(f(r, '공립') + f(r, '사립') == f(r, '관 수') for r in w)}/{len(w)}줄"
    for h, n, p in HEADS:
        if n in AVG and p == "합계":
            u = h[len(n):]
            v = [(r, {q: f(r, f"{n}_{q}{u}") for q in ("공립", "사립")}, f(r, h)) for r in w]
            v = [(r, d, t) for r, d, t in v if t is not None and all(d[q] is not None or not f(r, q) for q in d)]
            out[f"{n}: 공립·사립 무게 평균=합계"] = f"{sum(abs(mean(d, (f(r, '공립'), f(r, '사립'), f(r, '관 수'))) - t) <= 1.01 for r, d, t in v)}/{len(v)}줄"
    years = sorted({str(r["실적연도"]) for r in table})
    here = {(str(r["실적연도"]), r["시도"]): r for r in sido}
    for name in ("관 수", "공립", "사립"):
        ok = n = 0
        for y in years:
            for (yy, sd), r in here.items():
                if yy == y:
                    rows = [x for x in table if x["실적연도"] == y and FULL[x["원문 시도"]] == sd]
                    if all(x[name] != "" for x in rows):
                        n += 1
                        ok += sum(int(x[name]) for x in rows) == int(r[name])
        out[f"시군구를 더한 {name}=시도 {name}"] = f"{ok}/{n}"
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="원본 묶음(15152501.xlsx, 속은 zip)이나 PDF 폴더")
    a = ap.parse_args()
    if not run(a.src):
        sys.exit(1)
