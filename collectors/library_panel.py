"""도서관 해마다 표(2026-12-26): 국가도서관통계 공공도서관 결과표 2007~2025 실적을 한 관·한 해 한 줄로 잇는다.

해마다 칸 이름·단위·조사 항목이 달라 한 해씩밖에 못 보던 원표를 catalog/library_panel.json 의 짝(사람이 해마다 눈으로 고른 칸)으로 한 틀에 담는다.
짝에 없는 칸은 짐작하지 않고 비운다. 값은 고치지 않고, 튀는 값은 '표시' 칸에 적는다. 망 요청은 하지 않는다.

같은 도서관 잇기(원표에 도서관코드가 2007~2013, 2019~2025 에만 있다):
 1) 도서관코드가 같음  2) 지금 시군구와 이름이 같음(빈칸·괄호를 뺀 것, 코드 있는 해의 옛 이름까지)  3) 시군구와 줄인 이름이 같음(시립·도서관 같은 말을 뺀 것)
 4) 시군구·개관년도·연면적이 같음  5) 시군구와 개관년도가 같고 한쪽 이름이 다른 쪽을 품음  6) 손으로 이은 것(catalog)
 어느 것이든 양쪽 후보가 하나일 때만 잇고, 같은 해에 함께 있는 두 관은 절대 합치지 않는다. 근거는 줄마다 '이음 근거'에 적는다.
결과
- library_panel.csv.gz(공개 쪽에 두지 않음)   : 관 × 해 한 줄. --private 폴더에만 쓰고 unify 워크플로가 비공개 culture-research Release 'lib-tables' 에 올린다
- library_profile.csv.gz(공개 쪽에 두지 않음) : 가장 가까운 해의 관마다 한 줄. 5년·10년 앞과 견준 증감, 견주는 무리 안의 백분위
- library_peers.csv.gz(공개 쪽에 두지 않음)   : 관마다 바탕이 가장 닮은 열 관과 거리
- data/library_panel/by_sigungu_year.csv     : 시군구 × 해 합과 인구로 나눈 값(지금 경계). 관이 하나뿐인 시군구는 data/indicators 가 이미 내는 항목만 둔다
- data/library_panel/by_sido_year.csv, national_year.csv(해 × 항목 긴 표, 의심 값을 뺀 합 함께), columns.csv(칸의 뜻·있는 해·원표 칸·끊김), meta.json
사용: python3 collectors/library_panel.py [--private <폴더>]
"""
import argparse
import csv
import datetime as dt
import glob
import gzip
import hashlib
import io
import json
import math
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import facility_link as FL  # noqa: E402  줄인 이름(시립·도서관 같은 말 빼기)
import indicators as I  # noqa: E402  인구·인천 묶음
import unify as U  # noqa: E402  시도·시군구 이름과 코드

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SRC = os.path.join("data", "libsta_ref", "tables")
OUT = os.path.join("data", "library_panel")
IDENT = ["도서관ID", "도서관코드", "실적연도", "도서관명", "구분", "시도", "시군구", "시군구코드", "설립주체", "운영방식", "개관년도", "이음 근거", "표시"]
SEJONG = "세종특별자치시"
KOSIS_POP = re.compile(r"(?:인구 천명당 외국인수|인구 십만명당 문화기반시설수): 주민등록인구 \(B\)")
WAYS = ["이름 같음", "줄인 이름 같음", "개관년도·연면적 같음", "개관년도 같고 이름 품음"]
MINUS = re.compile(r"\((?:구|옛|前|전)[.\s:]*([^()]*)\)")   # '(구 원주평생교육정보관)'


# ── 글과 수 ──
def number(v):
    """(수 또는 None, 표시). 빈칸과 '-'는 값 없음. '2430㎡', '280788//까닭' 처럼 수 뒤에 단위·설명이 붙은 것은 수만 읽고 표시한다."""
    s = str(v or "").replace(",", "").strip()
    if not s or s == "-":
        return None, ""
    try:
        f = float(s)
    except ValueError:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:㎡|//.*)", s)
        return (float(m[1]), "글이 섞인 값") if m else (None, "" if re.search(r"통계항목|공공\(", s) else "못 읽은 값")
    return (f, "") if math.isfinite(f) else (None, "못 읽은 값")


def show(v):
    if v is None or v == "":
        return ""
    r = round(float(v), 2)
    return str(int(r)) if r == int(r) else str(r)


def years_of(key):
    """'2007~2010' → 2007…2010, '2011' → 2011"""
    a, _, b = key.partition("~")
    return [str(y) for y in range(int(a), int(b or a) + 1)]


def by_year(table):
    return {y: v for k, v in table.items() for y in years_of(k)}


def read_table(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return (rows[0], rows[1:]) if rows else ([], [])


def read_csv(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_gz(p, rows, cols):
    """내용이 같으면 파일도 같게(압축 머리에 시각을 넣지 않음)."""
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    with open(p, "wb") as f, gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as g:
        g.write(("\ufeff" + s.getvalue()).encode("utf-8"))


# ── 지역과 이름 ──
def place(sido, sgg, old):
    """원표의 시도·시군구 → 지금 경계의 (시도, 시군구). 일반구는 시로. 인천 옛 구(중구·동구·서구)는 이름 그대로 둔다. 시군구가 비면 ''."""
    sd = U.norm_sido(sido)
    g = re.sub(r"\s+", " ", (sgg or "").strip())
    if sd == SEJONG:
        return SEJONG, SEJONG
    t = g.split(" ")
    if len(t) > 1 and t[0].endswith("시") and t[1].endswith("구"):
        g = t[0]
    now = old.get(f"{sd} {g}", g)
    if " " in now:
        sd, now = now.split(" ", 1)
    return sd, now


def from_address(addr, sido, old, known):
    """시군구 칸이 빈 줄: 주소의 둘째 낱말이 그 시도의 시군구일 때만 읽는다."""
    t = (addr or "").split()
    if len(t) > 1:
        sd, g = place(sido, t[1], old)
        if (sd, g) in known:
            return sd, g
    return U.norm_sido(sido), ""


def tight(name):
    return re.sub(r"[\s·ㆍ.,\-_]", "", re.sub(r"\([^()]*\)", "", name or ""))


def names_of(name):
    """이 줄이 가리키는 이름들: 지금 이름, '(구 옛이름)', 괄호까지 붙인 이름."""
    out = {tight(name), re.sub(r"[\s()·ㆍ.,\-_]", "", name or "")}
    out |= {tight(m) for m in MINUS.findall(name or "")}
    return out - {""}


def loose(name, sgg):
    """줄인 이름. 한 글자 아래로 줄면 쓰지 않는다(다른 관과 겹치기 쉬움)."""
    n = re.sub(r"\([^()]*\)", "", name or "")
    n = re.sub(r"^(?:\S*?(?:특별자치도|특별자치시|광역시|특별시|경상[남북]도|전라[남북]도|충청[남북]도|경기도|강원도|제주도))", "", n.replace(" ", ""))
    n = re.sub(r"교육지원청|교육청|교육도서관|교육문화회관|문화도서관사업소|문화도서관본부|도서관본부|도서관사업소|정보도서관", lambda m: "도서관" if m[0].endswith("도서관") else "", n)
    k = FL.key(n, sgg)
    return k if len(k) > 1 else ""


# ── 원표 읽기 ──
def load_year(root, year, conf, lost):
    """한 해 원표 → [{식별 칸, '값': {항목: 수}, '메모': [..]}]. 짝에 적힌 칸이 원표에 없으면 비우고 lost 에 적는다."""
    tables = []
    for name in conf["표"][year]:
        p = os.path.join(root, SRC, name + ".csv.gz")
        if not os.path.exists(p):
            return None
        tables.append(read_table(p))
    head, first = tables[0]
    ident = {k: head.index(c) for k, c in by_year(conf["식별 칸"])[year].items() if c in head}
    if "도서관명" not in ident:
        lost.append(f"{year} 도서관명")
        return []
    rows = [[r] for r in first if len(r) > ident["도서관명"] and r[ident["도서관명"]].strip()]   # 표 아래 '수정이력' 줄은 이름이 비어 있다
    if len(tables) > 1:   # 두 장은 도서관코드로 잇는다
        h2, second = tables[1]
        c1, c2 = head.index("도서관코드"), h2.index("도서관코드")
        other = {r[c2]: r for r in second if len(r) > c2}
        rows = [[r[0], other.get(r[0][c1], [])] for r in rows]
    spots = {}
    for it in conf["항목"]:
        cols = by_year(it.get("칸", {})).get(year)
        if not cols:
            continue
        got = []
        for c in cols:
            m = re.match(r"([12]):(.*)", c, re.S) if len(tables) > 1 else None
            t, c = (int(m[1]) - 1, m[2]) if m else (0, c)
            if c in tables[t][0]:
                got.append((t, tables[t][0].index(c)))
            else:
                lost.append(f"{year} {it['이름']}: {c}")
        if len(got) == len(cols):   # 한 칸이라도 없으면 일부만 더한 수가 되므로 비운다
            spots[it["이름"]] = got
    out = []
    for r in rows:
        cell = lambda k: r[0][ident[k]].strip() if k in ident and ident[k] < len(r[0]) else ""  # noqa: E731
        vals, memo = {}, []
        for name, where in spots.items():
            v = []
            for t, i in where:
                x, note = number(r[t][i] if i < len(r[t]) else "")
                if note:
                    memo.append(f"{note}({name})")
                if x is not None:
                    v.append(x)
            if v:
                vals[name] = sum(v)
        for it in conf["항목"]:
            parts = [vals[p] for p in it.get("더한 항목", []) if p in vals]
            if parts:
                vals[it["이름"]] = sum(parts)
        owner = re.sub(r"\(.*", "", cell("설립주체"))
        opened = re.search(r"(?:1[89]|20)\d\d", cell("개관년도"))
        out.append({"실적연도": year, "도서관코드": cell("도서관코드").split(".")[0], "도서관명": re.sub(r"\s+", " ", cell("도서관명")), "구분": "어린이" if "어린이" in cell("구분") else "일반",
                    "설립주체": owner, "운영방식": cell("운영방식"), "개관년도": opened[0] if opened else "", "원시도": cell("시도"), "원시군구": cell("시군구"), "주소": cell("주소"),
                    "값": vals, "메모": sorted(set(memo))})
    return out


def locate(rows, old, known):
    for r in rows:
        r["시도"], r["시군구"] = place(r["원시도"], r["원시군구"], old)
        if not r["시군구"]:
            r["시도"], r["시군구"] = from_address(r["주소"], r["원시도"], old, known)


# ── 같은 도서관 잇기 ──
class Lib:
    """한 도서관. rows 는 해마다 한 줄뿐이다(같은 해 두 줄이면 잇지 않음)."""

    def __init__(self, row):
        self.rows, self.codes, self.hand = {}, [], False
        self.names, self.loose, self.areas = set(), set(), set()
        self.add(row, "")

    def add(self, row, way):
        assert row["실적연도"] not in self.rows
        self.rows[row["실적연도"]] = row
        row["관"] = self
        if way:
            row["이음 근거"] = way
        self.learn(row)

    def learn(self, row):
        if row["도서관코드"] and row["도서관코드"] not in self.codes:
            self.codes.append(row["도서관코드"])
        self.names |= names_of(row["도서관명"])
        self.loose |= {loose(row["도서관명"], row["시군구"])} - {""}
        self.areas |= {(row["시도"], row["시군구"])}

    def opened(self):
        return {r["개관년도"] for r in self.rows.values()} - {""}

    def near(self, year):
        """그 해에서 가장 가까운 해의 줄"""
        return self.rows[min(self.rows, key=lambda y: (abs(int(y) - int(year)), y))]


def same_size(a, b):
    x, y = a["값"].get("연면적"), b["값"].get("연면적")
    return bool(x and y and x > 100 and abs(x - y) <= 0.01 * max(x, y))


def fits(way, row, lib):
    if row["실적연도"] in lib.rows or not row["시군구"] or (row["시도"], row["시군구"]) not in lib.areas:
        return False
    if way == 0:
        return bool(names_of(row["도서관명"]) & lib.names)
    k = loose(row["도서관명"], row["시군구"])
    if way == 1:
        return k in lib.loose
    if row["개관년도"] not in lib.opened():
        return False
    if way == 2:
        near = lib.near(row["실적연도"])
        return same_size(row, near) and row["설립주체"] == near["설립주체"]
    return bool(k) and any(k in x or x in k for x in lib.loose)


def attach(rows, libs, log_way):
    """rows(같은 해, 아직 안 이은 것)를 libs 에. 양쪽 후보가 하나일 때만."""
    done = 0
    by_area = {}
    for lib in libs:
        for a in lib.areas:
            by_area.setdefault(a, []).append(lib)
    for way in range(len(WAYS)):
        left = [r for r in rows if "관" not in r]
        want = {id(r): [x for x in by_area.get((r["시도"], r["시군구"]), []) if fits(way, r, x)] for r in left}
        back = {}
        for r in left:
            for x in want[id(r)]:
                back.setdefault(id(x), []).append(r)
        for r in left:
            c = want[id(r)]
            if len(c) == 1 and len(back[id(c[0])]) == 1:
                c[0].add(r, WAYS[way])
                log_way[WAYS[way]] = log_way.get(WAYS[way], 0) + 1
                done += 1
    return done


def link(rows_by_year, manual=()):
    """해마다의 줄 → [Lib]. 코드가 있는 해를 먼저 묶고, 코드 없는 해를 가까운 해부터 붙인다."""
    libs, by_code, ways = [], {}, {}
    for y in sorted(rows_by_year):
        for r in rows_by_year[y]:
            c = r["도서관코드"]
            if not c:
                continue
            if c in by_code and y not in by_code[c].rows:
                by_code[c].add(r, "도서관코드")
            else:
                by_code[c] = Lib(r)
                r["이음 근거"] = "도서관코드"
                libs.append(by_code[c])
    for m in manual:   # 손으로 확인한 것: 같은 건물에서 이름과 코드가 함께 바뀐 관
        a, b = by_code.get(m["앞 코드"]), by_code.get(m["뒤 코드"])
        if a and b and a is not b and not set(a.rows) & set(b.rows):
            for y in sorted(b.rows):
                a.add(b.rows[y], "손으로 이음(같은 건물)" if y == min(b.rows) else "도서관코드")
            libs.remove(b)
            by_code[m["뒤 코드"]] = a
            ways["손으로 이음(같은 건물)"] = ways.get("손으로 이음(같은 건물)", 0) + 1
    libs = recode(libs, ways)
    blank = [y for y in sorted(rows_by_year) if any("관" not in r for r in rows_by_year[y])]
    while True:   # 한 번 이으면 그 이름을 배우므로 더 이을 것이 없을 때까지
        n = sum(attach([r for r in rows_by_year[y] if "관" not in r], libs, ways) for y in blank)
        if not n:
            break
    for y in blank:   # 코드 있는 해에 없던 도서관: 코드 없는 해끼리 잇는다
        rest = [r for r in rows_by_year[y] if "관" not in r]
        attach(rest, [x for x in libs if not x.codes], ways)
        for r in rest:
            if "관" not in r:
                libs.append(Lib(r))
                r["이음 근거"] = "이은 앞 해 없음"
    return recode(libs, ways), ways


def recode(libs, ways):
    """시군구와 이름이 같은(또는 줄인 이름과 개관년도가 같은) 묶음들이 해가 하나도 겹치지 않으면 코드가 바뀐 같은 관으로 본다. 하나라도 겹치면 모두 그대로 둔다."""
    def same(a, b):
        return bool(a.areas & b.areas) and (bool(a.names & b.names) or bool(a.loose & b.loose and a.opened() & b.opened()))
    by_area, near = {}, {}
    for x in libs:
        for a in x.areas:
            if a[1]:
                by_area.setdefault(a, []).append(x)
    for group in by_area.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if same(a, b):
                    near.setdefault(id(a), {})[id(b)] = b
                    near.setdefault(id(b), {})[id(a)] = a
    gone, seen = set(), set()
    for x in libs:
        if id(x) in seen or id(x) not in near:
            continue
        cluster, todo = {}, [x]
        while todo:
            a = todo.pop()
            if id(a) not in cluster:
                cluster[id(a)] = a
                todo += near[id(a)].values()
        seen |= set(cluster)
        parts = sorted(cluster.values(), key=lambda a: min(a.rows))
        if len({y for a in parts for y in a.rows}) != sum(len(a.rows) for a in parts):
            continue
        for b in parts[1:]:
            for y in sorted(b.rows):
                parts[0].add(b.rows[y], "코드 바뀜(이름 같음)" if y == min(b.rows) else b.rows[y]["이음 근거"])
            gone.add(id(b))
            ways["코드 바뀜(이름 같음)"] = ways.get("코드 바뀜(이름 같음)", 0) + 1
    return [x for x in libs if id(x) not in gone]


def number_ids(libs):
    """도서관ID: 처음 쓴 도서관코드 앞에 L(data/facility_link 의 연결id 와 같은 꼴). 코드가 한 번도 없던 관은 N + 시군구·이름·개관년도 지문."""
    seen = set()
    for x in libs:
        if x.codes:
            x.id = "L" + x.codes[0]
        else:
            r = x.rows[min(x.rows)]
            x.id = "N" + hashlib.sha256("|".join((r["시도"], r["시군구"], tight(r["도서관명"]), r["개관년도"])).encode()).hexdigest()[:9]
        if x.id in seen:
            raise ValueError(f"도서관ID 가 겹침: {x.id}")
        seen.add(x.id)


def fill_places(libs):
    """시군구가 빈 줄은 같은 관의 가까운 해에서 채운다."""
    n = 0
    for x in libs:
        for y, r in x.rows.items():
            if not r["시군구"]:
                got = [q for q in x.rows.values() if q["시군구"]]
                if got:
                    q = min(got, key=lambda q: abs(int(q["실적연도"]) - int(y)))
                    r["시도"], r["시군구"] = q["시도"], q["시군구"]
                    r["메모"].append("시군구는 다른 해에서 채움")
                    n += 1
    return n


# ── 튀는 값 표시 ──
def flag(libs, conf):
    """고치지 않고 적기만 한다. 문 연 해·앞선 기록이 없는 첫해·마지막 해의 작은 값과, 개관일수가 200일이 안 되는 해의 작은 이용 값은 까닭이 있으므로 뺀다. 돌려주는 것: {(해, 항목): [의심 줄]} — 집계에서 '의심 값을 뺀 합'을 낼 때 쓴다."""
    rule, doubt = conf["튐"], {}
    for it in conf["항목"]:
        big, name = it.get("튐 살피는 크기"), it["이름"]
        if not big:
            continue
        for x in libs:
            v = {int(y): r["값"][name] for y, r in x.rows.items() if r["값"].get(name)}
            for y, a in v.items():
                before = next((v[y - k] for k in range(1, rule["이웃 해"] + 1) if y - k in v and str(y - k) not in x.opened()), None)   # 문 연 해는 몇 달치라 견주지 않는다
                after = next((v[y + k] for k in range(1, rule["이웃 해"] + 1) if y + k in v), None)
                both = [b for b in (before, after) if b]
                r = x.rows[str(y)]
                covid = it.get("코로나") and y in (2020, 2021)
                if v.get(y - 1) == a and a >= max(big / 10, 100) and name.startswith(("대출", "방문자")):
                    r["메모"].append(f"앞 해와 똑같은 값({name})")
                if not both:
                    continue
                times = rule["배"] if len(both) == 2 else rule["한쪽 배"]
                opened = r["개관년도"] and int(r["개관년도"]) >= y - 1
                excused = len(both) < 2 or opened or (it.get("코로나") and r["값"].get("개관일수", 300) < 200)
                if a >= big and all(a > b * times for b in both):
                    r["메모"].append(f"앞뒤 해보다 {min(a / b for b in both):.0f}배 큼({name})")
                    doubt.setdefault((str(y), name), []).append(r)
                elif min(both) >= big and all(b > a * times for b in both) and not covid and not excused:
                    r["메모"].append(f"앞뒤 해의 {min(b / a for b in both):.0f}분의 1({name})")
                    doubt.setdefault((str(y), name), []).append(r)
                elif before and v.get(y - 1) and str(y - 1) not in x.opened() and max(a, v[y - 1]) >= big and not covid and not excused and not (it.get("코로나") and y == 2022):
                    t = max(a / v[y - 1], v[y - 1] / a)
                    if t > rule["배"]:
                        r["메모"].append(f"앞 해에서 {t:.0f}배 {'늚' if a > v[y - 1] else '줆'}({name})")
    for (y, name), rs in list(doubt.items()):   # 나눠 적은 항목의 의심은 더한 항목에도 이어진다
        for it in conf["항목"]:
            if name in it.get("더한 항목", []):
                have = doubt.setdefault((y, it["이름"]), [])
                have += [r for r in rs if r not in have]
    return doubt


# ── 집계 ──
def population(root, year, old, before):
    """(그 해 연말 주민등록 인구 {집계 열쇠: 명}, 출처). 없으면 ({}, ''). before: 앞선 by_sigungu_year.csv 줄."""
    if os.path.exists(os.path.join(root, "data", "population", f"by_sigungu_{year}12.csv")):
        p, ym = I.population(root, year)
        if p and str(ym) == f"{year}12":
            return {k: v["인구"] for k, v in p.items()}, f"행정안전부 주민등록 인구 {ym}"
    got = {}
    for f in ("by_sigungu.csv", "by_sigungu_before.csv"):   # KOSIS e-지방지표의 분모(같은 연말 주민등록 인구. 2024·2025년 전국 합이 위 자료와 한 명까지 같음을 확인함)
        for r in read_csv(os.path.join(root, "data", "region_profile", f)):
            n = number(r["값"])[0]
            if r["기준일"] == year and r["구분"] != "일반구" and KOSIS_POP.fullmatch(r["항목"]) and n:
                k, one = unit(*place(r["시도"], r["시군구"], old))[0], got.setdefault(r["항목"], {})
                one[k] = one.get(k, 0) + n
    for v in got.values():
        if len(v) > 200:
            return v, f"KOSIS e-지방지표의 주민등록 인구 {year}12"
    was = [r for r in before if r["실적연도"] == year and r.get("인구")]   # KOSIS 표는 해마다 '5년 전'이 바뀌므로 앞서 쓴 인구를 이어 쓴다
    return ({unit(r["시도"], r["시군구"])[0]: float(r["인구"]) for r in was}, was[0]["인구 출처"]) if was else ({}, "")


def unit(sido, sgg):
    """(집계 열쇠 (시도 줄임, 시군구), 보일 이름). 인천 옛 구는 data/indicators 와 같은 묶음."""
    s = I.sido(sido)
    g = "세종시" if sido == SEJONG else sgg
    k = I.LIB_GROUP.get((s, g)) or I.POP_GROUP.get((s, g)) or (s, g)
    return k, (sgg if sido == SEJONG else k[1])


def codes_for(root):
    rows = U.build_codes(root)
    codes, group = U.Codes(rows), {}
    for r in rows:
        g = I.POP_GROUP.get((I.sido(r["시도"]), r["시군구"]))
        if g:
            group.setdefault(g, []).append(r["시군구코드"])
    known = {(r["시도"], r["시군구"]) for r in rows if " " not in r["시군구"]}
    for a, b in U.MERGED.items():   # 코드표는 합친 시도 이름을 쓰고 원표는 옛 이름을 쓴다
        known |= {(a, g) for s, g in known if s == b}
    known |= {("인천광역시", g) for _, g in I.LIB_GROUP}
    return codes, group, known


def new_districts(root):
    """{도서관코드: 새 구 이름}: 인천은 2026년에 나뉜 구마다의 파일(data/libsta/<해>/인천-검단구.csv …)에 도서관코드가 있어 관마다 지금 구를 안다. 없으면 빈 표."""
    out = {}
    for p in sorted(glob.glob(os.path.join(root, "data", "libsta", "2*", "인천-*.csv"))):
        name = os.path.basename(p)[3:-4]
        if ("인천", name) in I.POP_GROUP:
            out.update({r["libCode"]: name for r in read_csv(p) if r.get("libCode")})
    return out


PER = [("1인당 장서", "장서_도서", "권", 1), ("1인당 대출", "대출", "권", 1), ("1인당 방문", "방문자", "회", 1), ("회원 등록률", "회원", "%", 100), ("1인당 자료구입비", "결산_자료구입비", "원", 1000),
       ("1인당 결산", "결산_합계", "원", 1000), ("인구 천 명당 좌석", "좌석", "석", 1000), ("인구 천 명당 도서 증가", "도서_증가", "권", 1000), ("인구 천 명당 프로그램 참가", "프로그램_참가", "명", 1000), ("1인당 전자자료 이용", "전자자료_이용", "회", 1)]


def label(it):
    return f"{it['이름']}({it['단위']})"


def head_of(it):
    return ("한 관 평균 " if it["집계"] == "평균" else "") + label(it)


def drop_repeated(root, rows_by_year, log=print):
    """한 관이 시군구 전체를, 나머지 관이 나눈 값을 또 적은 곳(catalog/indicators.json 「두 번 더해진 값」): 나눈 값을 적은 줄을 합에서 뺀다. 관마다의 값은 그대로 두고 표시만 한다."""
    try:
        with open(os.path.join(root, "catalog", "indicators.json"), encoding="utf-8") as f:
            known = json.load(f)["두 번 더해진 값"]["줄"]
    except (OSError, KeyError, ValueError):
        return []
    out = []
    for one in known:
        y, name = one["해"], one["항목"]
        rows = [r for r in rows_by_year.get(y, []) if unit(r["시도"], r["시군구"])[0] == (one["시도"], one["시군구"]) and name in r["값"]]
        hit = I.repeated(one, [r["값"][name] for r in rows])
        if rows and not hit:
            log(f"::warning::두 번 더해진 값 {one['시도']} {one['시군구']} {y} {name}: 원표 모양이 달라져 빼지 않음(catalog/indicators.json 확인)")
        for i in hit:
            rows[i].setdefault("합에서 뺌", set()).add(name)
            rows[i]["메모"].append(f"다른 관에 적힌 시군구 전체를 나눠 또 적은 값({name}), 합에서 뺌")
        if hit:
            out.append({"실적연도": y, "시도": rows[0]["시도"], "시군구": one["시군구"], "항목": name, "뺀 값": sum(rows[i]["값"][name] for i in hit), "뺀 관": len(hit)})
    return out


def total(rows, it):
    v = [r["값"][it["이름"]] for r in rows if it["이름"] in r["값"] and it["이름"] not in r.get("합에서 뺌", ())]
    if not v:
        return None
    return sum(v) / len(v) if it["집계"] == "평균" else sum(v)


def aggregate(rows, conf, keys, pop, src, doubt, hide=False):
    """줄 묶음 하나 → 공개 표 한 줄."""
    out = dict(keys, **{"도서관 수": len(rows)})
    marks = []
    for it in conf["항목"]:
        if it["집계"] == "없음":
            continue
        out[head_of(it)] = "" if hide and it["공개"] != "늘" else show(total(rows, it))
        year, name = rows[0]["실적연도"], it["이름"]
        n = sum(1 for r in doubt.get((year, name), []) if any(r is q for q in rows))
        if n:
            marks.append(f"{name} {n}관")
    out["의심 값이 든 항목"] = " · ".join(marks)
    out["인구"], out["인구 출처"] = (show(pop), src) if pop else ("", "")
    out["인구 10만 명당 도서관(관)"] = show(len(rows) / pop * 100000) if pop else ""
    for name, item, u, mult in PER:
        t = total(rows, next(i for i in conf["항목"] if i["이름"] == item)) if pop else None
        out[f"{name}({u})"] = show(t / pop * mult) if t is not None else ""
    lib = sum(r["값"].get("정규직_사서", 0) for r in rows)
    out["정규직 사서 1명당 인구(명)"] = show(pop / lib) if pop and lib else ""
    return out


def percent(new, old):
    return show(round((new - old) / old * 100, 1)) if new is not None and old else ""


# ── 한 관 한 줄 프로필·닮은 도서관 ──
def kind(sido, sgg):
    if sido in ("서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시", "울산광역시"):
        return "특별·광역시"
    return "군" if sgg.endswith("군") else "시"


def groups(libs, year, conf):
    """견주는 무리: 구분 × 지역 갈래 × 연면적 크기. 열 관이 안 되면 넓힌다."""
    cut, least = conf["연면적 나눔"], conf["적어도"]
    def size(r):
        a = r["값"].get("연면적")
        if not a:
            return "크기 모름"
        i = sum(a >= c for c in cut)
        return (f"{cut[0]}㎡ 아래" if i == 0 else f"{cut[-1]}㎡ 위" if i == len(cut) else f"{cut[i - 1]}~{cut[i]}㎡")
    keys = {}
    for x in libs:
        r = x.rows[year]
        full = (r["구분"], kind(r["시도"], r["시군구"]), size(r))
        keys[x.id] = [" · ".join(full), " · ".join((full[0], full[2])), full[0]]
    count = {}
    for k in keys.values():
        for i, g in enumerate(k):
            count[i, g] = count.get((i, g), 0) + 1
    pick = {i: next((n for n, g in enumerate(k) if count[n, g] >= least), 2) for i, k in keys.items()}
    member = {}
    for i, k in keys.items():
        for n, g in enumerate(k):
            member.setdefault((n, g), []).append(i)
    return {i: (keys[i][n], member[n, keys[i][n]]) for i, n in pick.items()}


def rank(v, xs):
    """백분위(0~100): 자기보다 작은 곳 + 같은 곳의 반."""
    below, same = sum(1 for x in xs if x < v), sum(1 for x in xs if x == v)
    return round((below + same / 2) / len(xs) * 100)


def profiles(libs, year, conf, doubt=None):
    """증감률은 어느 한쪽이 의심 값이면 비운다. 코로나19 두 해(2020·2021)와 견주게 되는 이용 항목은 그 칸을 비우고 2019년과 견준 칸을 따로 둔다."""
    p = conf["프로필"]
    odd = {(id(r), n) for (_, n), rs in (doubt or {}).items() for r in rs}

    def change(r, q, n):
        if not q or (id(r), n) in odd or (id(q), n) in odd:
            return ""
        return percent(r["값"].get(n), q["값"].get(n))
    now = [x for x in libs if year in x.rows]
    group = groups(now, year, p["무리"])
    units = {it["이름"]: it for it in conf["항목"]}
    value = {n: {x.id: x.rows[year]["값"][n] for x in now if n in x.rows[year]["값"]} for n in p["항목"]}
    out = []
    for x in now:
        r = x.rows[year]
        g, mates = group[x.id]
        row = dict({k: r.get(k, "") for k in IDENT if k != "이음 근거"}, **{"도서관ID": x.id, "도서관코드": x.codes[-1] if x.codes else "", "이어진 첫 해": min(x.rows), "이어진 해 수": len(x.rows),
                   "옛 이름": " · ".join(dict.fromkeys(q["도서관명"] for _, q in sorted(x.rows.items()) if q["도서관명"] != r["도서관명"])), "견주는 무리": g, "무리 관 수": len(mates)})
        for n in p["항목"]:
            v, u = value[n].get(x.id), units[n]
            row[label(u)] = show(v)
            for k in (5, 10):
                past = str(int(year) - k)
                row[f"{n} {k}년 증감률(%)"] = "" if u.get("코로나") and past in ("2020", "2021") else change(r, x.rows.get(past), n)
            if u.get("코로나"):
                row[f"{n} 2019년 대비 증감률(%)"] = change(r, x.rows.get("2019"), n)
            xs = [value[n][i] for i in mates if i in value[n]]
            row[f"{n} 무리 안 백분위"] = rank(v, xs) if v is not None and len(xs) >= p["무리"]["적어도"] else ""
        out.append(row)
    return out


def base_traits(x, year, pop, count):
    r = x.rows[year]
    v = r["값"]
    k = unit(r["시도"], r["시군구"])[0]
    staff = (v.get("정규직") or 0) + (v.get("비정규직") or 0)
    return {"연면적": v.get("연면적"), "장서_도서": v.get("장서_도서"), "좌석": v.get("좌석"), "직원": staff or None, "시군구 인구": pop.get(k),
            "관당 인구": pop[k] / count[k] if pop.get(k) else None, "개관년도": float(r["개관년도"]) if r["개관년도"] else None}


def peers(libs, year, conf, pop):
    p = conf["닮은 도서관"]
    now = [x for x in libs if year in x.rows]
    count = {}
    for x in now:
        k = unit(x.rows[year]["시도"], x.rows[year]["시군구"])[0]
        count[k] = count.get(k, 0) + 1
    raw = {x.id: base_traits(x, year, pop, count) for x in now}
    z = {i: {} for i in raw}
    for name, s in p["칸"].items():
        v = {i: (math.log10(t[name]) if s["로그"] else t[name]) for i, t in raw.items() if t[name] and (t[name] > 0)}
        if len(v) < 3:
            continue
        m, sd = statistics.mean(v.values()), statistics.pstdev(v.values())
        for i, a in v.items():
            z[i][name] = max(-3.0, min(3.0, (a - m) / sd)) if sd else 0.0   # 아주 큰 한두 관이 거리를 다 차지하지 않게
    out = []
    for x in now:
        r, near = x.rows[year], []
        for b in now:
            q = b.rows[year]
            if b is x or q["구분"] != r["구분"] or q["설립주체"] != r["설립주체"]:
                continue
            both = [n for n in z[x.id] if n in z[b.id]]
            if len(both) < p["적어도 있는 칸"]:
                continue
            w = sum(p["칸"][n]["무게"] for n in both)
            d = math.sqrt(sum(p["칸"][n]["무게"] * (z[x.id][n] - z[b.id][n]) ** 2 for n in both) / w)
            near.append((d + (p["지역 다르면"] if kind(r["시도"], r["시군구"]) != kind(q["시도"], q["시군구"]) else 0), b.id, b, len(both)))
        for i, (d, _, b, n) in enumerate(sorted(near, key=lambda t: t[:2])[:p["곳"]], 1):
            q = b.rows[year]
            row = {"실적연도": year, "도서관ID": x.id, "도서관명": r["도서관명"], "시도": r["시도"], "시군구": r["시군구"], "차례": i, "닮은 도서관ID": b.id, "닮은 도서관명": q["도서관명"], "닮은 시도": q["시도"],
                   "닮은 시군구": q["시군구"], "거리": f"{d:.3f}", "견준 칸 수": n}
            for k in ("연면적", "장서_도서", "직원", "관당 인구", "개관년도"):
                row["닮은 곳 " + k] = "" if raw[b.id][k] is None else show(round(raw[b.id][k]))
            for k in ("대출", "방문자"):
                row["닮은 곳 " + k] = show(q["값"].get(k))
            out.append(row)
    return out


# ── 맞대 보기 ──
def check_published(root, conf, rows_by_year):
    """편집본 칸 이름 끝에 적힌 전국 합과 우리 합."""
    out = {}
    for y, name in conf["공표 합계가 든 표"].items():
        p = os.path.join(root, SRC, name + ".csv.gz")
        if y not in rows_by_year or not os.path.exists(p):
            continue
        told = {float(m[1]) for c in read_table(p)[0] for m in [re.search(r"_(\d+(?:\.\d+)?)$", c)] if m}
        head, rows = read_table(os.path.join(root, SRC, conf["표"][y][0] + ".csv.gz"))
        cols = sorted({c for it in conf["항목"] for c in by_year(it.get("칸", {})).get(y, [])} & set(head))
        bad = []
        for c in cols:
            i = head.index(c)
            t = sum(number(r[i])[0] or 0 for r in rows if i < len(r))
            if not {math.floor(t), math.ceil(t)} & told and not any(abs(t - x) < 0.006 for x in told):   # 공표 합은 정수로 반올림해 적은 칸이 있다
                bad.append(f"{c}={show(t)}")
        out[y] = {"견준 원표 칸": len(cols), "공표 합과 같음": len(cols) - len(bad), "다름": bad}
    return out


SAME = {"lib_count": "도서관 수", "lib_per_100k": "인구 10만 명당 도서관(관)", "books_pc": "1인당 장서(권)", "loans_pc": "1인당 대출(권)", "visits_pc": "1인당 방문(회)", "members_rate": "회원 등록률(%)",
        "acq_pc": "1인당 자료구입비(원)", "budget_pc": "1인당 결산(원)", "librarians": "정규직_사서(명)", "pop_per_librarian": "정규직 사서 1명당 인구(명)", "seats_per_1k": "인구 천 명당 좌석(석)",
        "program_per_1k": "인구 천 명당 프로그램 참가(명)", "new_books_per_1k": "인구 천 명당 도서 증가(권)", "e_use_pc": "1인당 전자자료 이용(회)"}


def check_indicators(root, table):
    """data/indicators/by_sigungu_<해>.csv 와 같은 값인가(반올림 두 자리)."""
    ours = {(r["실적연도"], unit(r["시도"], r["시군구"])[0]): r for r in table}
    out = {}
    for p in sorted(glob.glob(os.path.join(root, "data", "indicators", "by_sigungu_2*.csv"))):
        y = re.search(r"(\d{4})\.csv", p)[1]
        n, bad = 0, []
        for r in read_csv(p):
            if r["지표id"] not in SAME:
                continue
            g = (r["시도"], r["시군구"])
            q = ours.get((y, g), {}).get(SAME[r["지표id"]])
            a, b = number(r["값"])[0], number(q)[0]
            n += 1
            if a != b and not (a is not None and b is not None and abs(a - b) <= 0.0101):
                bad.append(f"{g[0]} {g[1]} {r['지표']}: {r['값'] or '빈칸'} / {q or '빈칸'}")
        if n:
            out[y] = {"견준 값": n, "다름": len(bad), "보기": bad[:10]}
    return out


# ── 쓰기 ──
def run(root=ROOT, conf=None, private=None, today=None, log=print):
    conf = conf or json.loads(open(os.path.join(root, "catalog", "library_panel.json"), encoding="utf-8").read())
    out = os.path.join(root, OUT)
    lost, rows_by_year = [], {}
    codes, group, known = codes_for(root)
    old = conf["옛 시군구"]
    missing = []
    for y in sorted(conf["표"]):
        try:
            rows = load_year(root, y, conf, lost)
        except (OSError, EOFError, ValueError, csv.Error) as e:   # 한 해 표가 깨져도 나머지는 계속
            log(f"::warning::{y} 원표를 못 읽음: {type(e).__name__} {e}")
            rows = None
        if not rows:
            missing.append(y)
            continue
        locate(rows, old, known)
        rows_by_year[y] = rows
    if len(missing) > 1 or not rows_by_year:   # 원표를 되돌리지 못한 날: 앞선 표를 지킨다
        log(f"::warning::원표가 모자라 쓰지 않음(못 읽은 해 {missing})")
        return {}
    waiting = sorted({m[1] for f in glob.glob(os.path.join(root, SRC, "*.csv.gz")) for m in [re.match(r"(\d{4})_", os.path.basename(f))] if m} - set(conf["표"]))
    libs, ways = link(rows_by_year, conf["손으로 이은 것"])
    number_ids(libs)
    filled = fill_places(libs)
    doubt = flag(libs, conf)
    twice = drop_repeated(root, rows_by_year, log)
    last = max(rows_by_year)
    panel, moved = [], new_districts(root)
    for x in libs:
        now = next((moved[c] for c in reversed(x.codes) if c in moved), "")
        for y, r in sorted(x.rows.items()):
            split = (r["시도"], r["시군구"]) in U.LEGACY
            g = (now or U.LEGACY[r["시도"], r["시군구"]]) if split else r["시군구"]
            r["도서관ID"], r["시군구코드"], r["표시"] = x.id, codes.code(r["시도"], g) if r["시군구"] else "", " · ".join(r["메모"])
            if split and not now:
                r["표시"] = " · ".join(filter(None, [r["표시"], "시군구코드는 2026년에 나뉜 구 가운데 큰 쪽"]))
            r["출력"] = dict({k: r.get(k, "") for k in IDENT}, **{label(it): show(r["값"].get(it["이름"])) for it in conf["항목"]})
            r["출력"]["도서관코드"] = r["도서관코드"]
            panel.append(r)
    panel.sort(key=lambda r: (r["실적연도"], r["시도"], r["시군구"], r["도서관명"], r["도서관ID"]))
    before = read_csv(os.path.join(out, "by_sigungu_year.csv"))
    pops = {y: population(root, y, old, before) for y in rows_by_year}
    sgg_rows, sido_rows, nat = [], [], []
    for y in sorted(rows_by_year):
        pop, src = pops[y]
        cells, sidos = {}, {}
        for r in rows_by_year[y]:
            k, name = unit(r["시도"], r["시군구"])
            cells.setdefault((r["시도"], name, k), []).append(r)
            sidos.setdefault(r["시도"], []).append(r)
        for (sd, name, k), rs in sorted(cells.items(), key=lambda t: t[0][:2]):
            cs = group.get(k) or [codes.code(sd, name)]
            keys = {"실적연도": y, "시도": sd, "시군구": name or "(시군구 모름)", "시군구코드": cs[0] if name else "", "든 코드": "·".join(cs) if name else ""}
            row = aggregate(rs, conf, keys, pop.get(k), src, doubt, hide=len(rs) == 1)
            if len(rs) == 1:
                row["비고"] = "도서관이 하나뿐이라 근거 숫자 표가 이미 내는 항목만 둠"
            cut = [x for x in twice if (x["실적연도"], x["시도"], x["시군구"]) == (y, sd, name)]
            if cut:
                row["비고"] = " · ".join(filter(None, [row.get("비고"), *(f"{x['항목']}: 한 관에 적힌 전체를 다른 {x['뺀 관']}관이 나눠 또 적은 {show(x['뺀 값'])}을 뺌" for x in cut)]))
            sgg_rows.append(row)
        for sd, rs in sorted(sidos.items()):
            here = [n for k, n in pop.items() if k[0] == I.sido(sd)]
            sido_rows.append(aggregate(rs, conf, {"실적연도": y, "시도": sd}, sum(here) or None, src, doubt))
        people = sum(pop.values())
        nat.append({"실적연도": y, "항목": "도서관 수", "단위": "관", "셈": "합", "값": len(rows_by_year[y]), "의심 값을 뺀 값": len(rows_by_year[y]), "의심 관 수": 0, "값 있는 관": len(rows_by_year[y]), "0인 관": 0, "빈 관": 0,
                    "한 관 가운데값": "", "인구 1인당(의심 값 뺌)": ""})
        for it in conf["항목"]:
            have = [r for r in rows_by_year[y] if it["이름"] in r["값"]]
            if not have or it["집계"] == "없음":
                continue
            bad = doubt.get((y, it["이름"]), [])
            good = [r for r in have if not any(r is b for b in bad)]
            clean = total(good, it)
            nat.append({"실적연도": y, "항목": it["이름"], "단위": it["단위"], "셈": it["집계"], "값": show(total(have, it)), "의심 값을 뺀 값": show(clean), "의심 관 수": len(bad), "값 있는 관": len(have),
                        "0인 관": sum(1 for r in have if not r["값"][it["이름"]]), "빈 관": len(rows_by_year[y]) - len(have), "한 관 가운데값": show(statistics.median(r["값"][it["이름"]] for r in have))})
            for name, item, u, mult in PER:
                if item == it["이름"] and people:
                    nat.append({"실적연도": y, "항목": name, "단위": u, "셈": "비율", "값": show(total(have, it) / people * mult), "의심 값을 뺀 값": show(clean / people * mult), "의심 관 수": len(bad), "값 있는 관": len(have),
                                "0인 관": "", "빈 관": "", "한 관 가운데값": ""})
    desc = describe(conf, rows_by_year, pops)
    os.makedirs(out, exist_ok=True)
    head = ["실적연도", "시도", "시군구", "시군구코드", "든 코드"]
    cols = [c for c in sgg_rows[0] if c not in head and c != "비고"]
    U.write_csv(os.path.join(out, "by_sigungu_year.csv"), [dict({"비고": ""}, **r) for r in sgg_rows], head + cols + ["비고"])
    U.write_csv(os.path.join(out, "by_sido_year.csv"), sido_rows, ["실적연도", "시도"] + cols)
    U.write_csv(os.path.join(out, "national_year.csv"), nat, list(nat[0]))
    U.write_csv(os.path.join(out, "columns.csv"), desc, list(desc[0]))
    prof = profiles(libs, last, conf, doubt)
    near = peers(libs, last, conf, pops[last][0])
    if private:
        os.makedirs(private, exist_ok=True)
        write_gz(os.path.join(private, "library_panel.csv.gz"), [r["출력"] for r in panel], IDENT + [label(it) for it in conf["항목"]])
        write_gz(os.path.join(private, "library_profile.csv.gz"), prof, list(prof[0]))
        if near:
            write_gz(os.path.join(private, "library_peers.csv.gz"), near, list(near[0]))
    meta = describe_run(root, conf, today, rows_by_year, libs, ways, filled, doubt, missing, waiting, lost, pops, sgg_rows, sido_rows, nat, desc, prof, near)
    meta["두 번 더해져 뺀 값"] = twice
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"도서관 해마다 표: {min(rows_by_year)}~{last} · {len(panel)}줄 · 도서관 {len(libs)} · 시군구 줄 {len(sgg_rows)} · 이음 {meta['같은 도서관 잇기']['코드 없는 해']}")
    return meta


def describe(conf, rows_by_year, pops):
    """columns.csv: 항목마다 뜻·있는 해·원표 칸·끊김."""
    ys, out = sorted(rows_by_year), []
    where = lambda it: {"늘": "공개 집계(시군구·시도·전국)", "둘부터": "공개 집계(관이 하나뿐인 시군구는 비움)"}.get(it.get("공개"), "비공개 표에만")  # noqa: E731
    for it in conf["항목"]:
        have = [y for y in ys if any(it["이름"] in r["값"] for r in rows_by_year[y])]
        src = " / ".join(f"{k}: " + " + ".join(re.sub(r"\s+", " ", c) for c in v) for k, v in it.get("칸", {}).items()) or "이 표의 " + " + ".join(it.get("더한 항목", []))
        out.append({"항목": it["이름"], "단위": it["단위"], "뜻": it["뜻"], "있는 해": spans(have), "없는 해": spans([y for y in ys if y not in have]), "해 비교": it["해 비교"], "주의": it.get("주의", ""), "집계": it["집계"],
                    "어디에": where(it), "원표 칸(해: 칸 이름, 앞의 숫자는 표 장 번호)": src})
    with_pop = [y for y in ys if pops[y][0]]
    for name, item, u, mult in PER + [("인구 10만 명당 도서관", "도서관 수", "관", 100000), ("정규직 사서 1명당 인구", "정규직_사서", "명", 1)]:
        out.append({"항목": name, "단위": u, "뜻": f"{item} ÷ 그 해 연말 주민등록 인구" + (f" × {mult:,}" if mult != 1 else "") if name != "정규직 사서 1명당 인구" else "그 해 연말 주민등록 인구 ÷ 정규직_사서",
                    "있는 해": spans(with_pop), "없는 해": spans([y for y in ys if y not in with_pop]), "해 비교": f"{item} 와 같음", "주의": "인구를 구하지 못한 해는 비웠다. 셈은 data/indicators(근거 숫자 표)와 같다" + (". 결산 천원에 1,000 을 곱해 원" if u == "원" else ""),
                    "집계": "비율", "어디에": "공개 집계(시군구·시도)", "원표 칸(해: 칸 이름, 앞의 숫자는 표 장 번호)": ""})
    for name, why in conf["넣지 않은 것"]:
        out.append({"항목": name, "단위": "", "뜻": "", "있는 해": "", "없는 해": "", "해 비교": "넣지 않음", "주의": why, "집계": "", "어디에": "없음", "원표 칸(해: 칸 이름, 앞의 숫자는 표 장 번호)": ""})
    return out


def spans(ys):
    out = []
    for y in map(int, ys):
        if out and out[-1][1] == y - 1:
            out[-1][1] = y
        else:
            out.append([y, y])
    return ", ".join(str(a) if a == b else f"{a}~{b}" for a, b in out)


def describe_run(root, conf, today, rows_by_year, libs, ways, filled, doubt, missing, waiting, lost, pops, sgg_rows, sido_rows, nat, desc, prof, near):
    ys = sorted(rows_by_year)
    blind = [y for y in ys if not any(r["도서관코드"] for r in rows_by_year[y])]
    every = sum(len(rows_by_year[y]) for y in blind)
    tied = sum(1 for y in blind for r in rows_by_year[y] if r["관"].codes)
    alone = sum(1 for x in libs if len(x.rows) == 1)
    full = sum(1 for x in libs if len(x.rows) == int(max(x.rows)) - int(min(x.rows)) + 1)
    return {
        "자료": "공공도서관 해마다 표(시군구·시도·전국 집계, 2007~)", "세분화 칸": "B1 공공도서관 > 시계열",
        "원천": "국가도서관통계시스템 공공도서관 통계조사 결과표(도서관별)", "원천주소": "https://www.libsta.go.kr/libsta/board/statref",
        "정의": "catalog/library_panel.json", "만든 방법": "collectors/library_panel.py. 해마다 다른 칸 이름을 손으로 짝지어 잇고 지금 시군구 경계로 묶음",
        "수집일": today or dt.date.today().isoformat(), "기준일": f"{ys[0]}~{ys[-1]}년 실적",
        "이용조건": "국가도서관통계 공개 통계(출처: 국립중앙도서관 국가도서관통계시스템)·주민등록 인구 통계(출처: 행정안전부). 가공한 표임을 함께 적는다",
        "상태": "일부" if missing or waiting or lost else "완료", "건수": len(sgg_rows),
        "파일": {"by_sigungu_year.csv": len(sgg_rows), "by_sido_year.csv": len(sido_rows), "national_year.csv": len(nat), "columns.csv": len(desc)},
        "비공개 표": {"library_panel.csv.gz": f"관 × 해 {sum(len(v) for v in rows_by_year.values())}줄", "library_profile.csv.gz": f"{ys[-1]}년 관마다 한 줄 {len(prof)}", "library_peers.csv.gz": f"닮은 도서관 {len(near)}줄",
                    "둔 곳": "culture-research(비공개) Release lib-tables. 관마다의 원표가 비공개 자료(data/libsta_ref)라 관마다의 줄은 공개하지 않는다"},
        "해마다 도서관 수": {y: len(rows_by_year[y]) for y in ys}, "못 읽은 해": missing, "짝을 아직 안 맞춘 해": waiting, "원표에서 못 찾은 칸": lost,
        "같은 도서관 잇기": {"도서관": len(libs), "코드 있는 해": spans([y for y in ys if y not in blind]), "코드 없는 해": f"{spans(blind)} {every}줄 가운데 {tied}줄({tied / every * 100:.1f}%)을 도서관코드가 있는 관에 이음" if every else "없음",
                       "이은 근거(줄)": ways, "코드 있는 관에 못 이은 줄": every - tied, "한 해만 나오는 도서관": alone, "가운데 빠진 해가 없는 도서관": full, "시군구를 다른 해에서 채운 줄": filled},
        "의심 값(앞뒤 해와 다섯 배 넘게 다름)": {f"{y} {n}": len(r) for (y, n), r in sorted(doubt.items())},
        "인구": {y: pops[y][1] or "없음(1인당 값을 비움)" for y in ys},
        "맞대 보기": {"공표 전국 합(편집본 칸 이름에 적힌 수)": check_published(root, conf, rows_by_year), "근거 숫자 표(data/indicators)": check_indicators(root, sgg_rows)},
        "읽는 법": [
            "빈칸은 0이 아니라 값이 없는 것이다. 원표의 0 은 그대로 0 으로 두었는데, 앞선 해일수록 '모름'을 0 으로 적은 곳이 섞여 있다",
            "앞선 해의 도서관도 지금 시군구 경계로 묶었다(청원군은 청주시, 연기군은 세종, 군위군은 대구, 마산·진해는 창원). 인천은 옛 중구·동구와 옛 서구로 묶는다",
            "값은 원표 그대로다(다만 한 관에 적힌 시군구 전체를 다른 관이 나눠 또 적은 것은 합에서 뺐다. '두 번 더해져 뺀 값'과 줄의 비고). '의심 값이 든 항목'이 찬 줄은 그 항목의 합을 해끼리 견주지 않는다. national_year.csv 의 '의심 값을 뺀 값'은 그 관들을 빼고만 더한 것이라 참값보다 작다(메워 넣지 않음)",
            "결산은 실적연도의 결산, 예산은 그다음 해 예산이다(천원)",
            "2020~2021년은 코로나19로 휴관·이용 제한이 있었다. 이 두 해를 기준으로 증감률을 내지 않는다",
            "항목마다 끊긴 해가 다르다. 두 해를 견주기 전에 columns.csv 의 '해 비교'와 '주의'를 본다",
            "도서관이 하나뿐인 시군구는 data/indicators 가 이미 내는 항목만 두고 나머지를 비웠다"],
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--private", help="관마다의 표를 쓸 폴더(저장소 밖). 없으면 쓰지 않는다")
    a = ap.parse_args()
    if a.private and os.path.abspath(a.private).startswith(os.path.abspath(ROOT) + os.sep):
        sys.exit("--private 은 저장소 밖이어야 합니다(관마다의 줄은 공개하지 않음)")
    run(private=a.private)
