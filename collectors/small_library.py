"""작은도서관 해마다 표(2026-12-26): 전국 작은도서관 7천여 관을 2022·2024·2025년 실태조사와 지금 운영 목록에서 같은 관끼리 잇는다.

판마다 칸 이름이 달라 catalog/small_library.json 의 짝(사람이 눈으로 고른 칸)으로 한 틀에 담는다. 값은 고치지 않고 튀는 값은 '표시'에 적는다. 망 요청은 하지 않는다.
같은 관 잇기(도서관일련번호는 2022·2024년에만 있다)
 1) 2022↔2024: 도서관일련번호. 번호가 바뀐 관은 아래 3)의 규칙으로
 2) 2025↔목록: 시군구·이름, 그다음 시군구·장서(목록의 도서수는 2025년 조사 값을 옮긴 것). 이으면 2025년 줄이 설립주체·개관년도를 얻는다
 3) 1)과 2)를 시군구 안에서 이름·개관년도·설립주체·장서로(RULES 차례). 양쪽 후보가 하나일 때만 잇고, 같은 판에 함께 있는 두 관은 절대 합치지 않는다
 번호를 가리고 2022↔2024 를 3)만으로 이어 번호와 맞대 본 정확도를 meta.json 에 적는다.
'뒤 판에 없음'은 그 판에 없다는 뜻일 뿐이다(폐관·휴관·미응답·이름이 바뀌어 못 이음이 섞임). 폐관이라고 말하지 않는다.
결과
- small_library_years.csv.gz(공개 쪽에 두지 않음)   : 관 × 판 한 줄
- small_library_profile.csv.gz(공개 쪽에 두지 않음) : 관마다 한 줄. 상태, 증감, 활동 정도, 같은 시도·같은 설립주체 안 백분위
  둘 다 --private 폴더에만 쓰고 unify 워크플로가 비공개 culture-research Release 'lib-tables' 에 올린다. 주소는 넣지 않는다
- data/small_library/by_sigungu_year.csv, changes_by_sigungu.csv, columns.csv, meta.json(집계만)
사용: python3 collectors/small_library.py --files ../culture-files [--small <data/libsta_small 이 든 폴더>] [--private <저장소 밖 폴더>]
"""
import argparse
import copy
import csv
import datetime as dt
import difflib
import glob
import gzip
import hashlib
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import indicators as I  # noqa: E402  인구
import library_panel as P  # noqa: E402  지역·이름·수 읽기, 쓰기
import unify as U  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "small_library")
EDITIONS = ["2022", "2024", "2025", "목록"]
LIST = "목록"
FULL = ["2022", "2024"]   # 물은 것이 많은 판(대출·프로그램·운영비가 있음)
HOLD = "2025"
IDENT = ["도서관ID", "판", "도서관일련번호", "도서관명", "시도", "시군구", "시군구코드", "설립주체", "설립주체 근거", "개관년도", "이음 근거", "표시"]
GWANGJU = {"동구", "서구", "남구", "북구", "광산구"}
JOINED = "전남광주통합특별시"
SHORT = re.compile(r"작은도서관|어린이도서관|도서관|새마을문고|마을문고|문고|아파트|apt", re.I)


# ── 지역과 이름 ──
def place(sido, sgg, old):
    """지금 경계의 (시도, 시군구). 목록의 '전남광주통합특별시'는 조사 판과 견주게 옛 광주광역시·전라남도로 되돌린다."""
    sd, g = P.place(sido, sgg, old)
    if sd == JOINED:
        sd = "광주광역시" if g in GWANGJU else "전라남도"
    return sd, g


def short(name):
    """'작은도서관·새마을문고·아파트' 같은 말을 뺀 이름. 다 빠지면 ''."""
    return SHORT.sub("", P.tight(name).replace("@", ""))


# ── 원표 읽기 ──
def read_json(*path):
    with open(os.path.join(*path), encoding="utf-8-sig") as f:
        return json.load(f)


def read_gz(p):
    with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def raw_rows(ed, spec, small, files):
    """판 하나의 원표 줄. 없으면 None."""
    if spec["종류"] == "libsta":
        ps = sorted(glob.glob(os.path.join(small, "data", "libsta_small", ed, "*.csv")))
        return [r for p in ps for r in P.read_csv(p)] or None
    p = os.path.join(files, "data", spec["종류"], "latest.csv.gz")
    return read_gz(p) if os.path.exists(p) else None


def load(ed, conf, raw, old, known, lost):
    """원표 줄 → [{식별 칸, '값', '예', '메모'}]. 짝에 적힌 칸이 원표에 없으면 비우고 lost 에 적는다."""
    spec, have = conf["판"][ed], set(raw[0])
    ident = spec["식별 칸"]
    cols = {}
    for it in conf["항목"] + conf["예·아니오"]:
        want = it["칸"].get(ed)
        if not want:
            continue
        gone = [c for c in want if c not in have]
        lost += [f"{ed} {it['이름']}: {c}" for c in gone]
        if not gone:   # 한 칸이라도 없으면 일부만 더한 수가 되므로 비운다
            cols[it["이름"]] = want
    lost += [f"{ed} {k}: {c}" for k, c in ident.items() if c not in have]
    out = []
    for r in raw:
        cell = lambda k: (r.get(ident[k]) or "").strip() if k in ident else ""  # noqa: E731
        if not cell("도서관명"):
            continue
        vals, yes, memo = {}, {}, []
        for it in conf["항목"]:
            v = []
            for c in cols.get(it["이름"], []):
                x, note = P.number(r[c])
                if note:
                    memo.append(f"{note}({it['이름']})")
                if x is not None:
                    v.append(x)
            if v:
                vals[it["이름"]] = sum(v)
        for it in conf["예·아니오"]:
            for c in cols.get(it["이름"], []):
                a = r[c].strip()
                if a in it["예"] + it["아니오"]:
                    yes[it["이름"]] = a in it["예"]
                elif a:
                    memo.append(f"못 읽은 값({it['이름']})")
        for it in conf["예·아니오"]:   # 관외 대출을 하지 않는 관의 '상호대차 제공'은 세지 않는다
            b = it.get("바탕")
            if b and yes.get(it["이름"]) and yes.get(b) is False:
                yes[it["이름"]] = False
                memo.append(f"{b}은 안 하는데 {it['이름']} '제공'으로 답함")
        if "주소" in ident:
            t = (cell("주소")).split()
            sd, g = place(t[0], t[1], old) if len(t) > 1 else ("", "")
        else:
            sd, g = place(cell("시도"), cell("시군구"), old)
        if (sd, g) not in known:
            g = ""
        opened = re.search(r"(?:19|20)\d\d", cell("개관년도"))
        out.append({"판": ed, "번호": cell("번호"), "도서관명": re.sub(r"\s+", " ", cell("도서관명")), "시도": sd, "시군구": g, "구역": P.unit(sd, g)[0], "설립주체": cell("설립주체"), "개관년도": opened[0] if opened else "",
                    "주체 근거": "원표" if cell("설립주체") else "", "값": vals, "예": yes, "메모": memo, "이음 근거": ""})
    return out


# ── 같은 관 잇기 ──
class Lib:
    def __init__(self, row):
        self.rows, self.names, self.shorts, self.areas = {}, set(), set(), set()
        self.add(row, "")

    def add(self, row, way):
        assert row["판"] not in self.rows   # 같은 판의 두 줄은 합치지 않는다
        self.rows[row["판"]] = row
        if way:
            row["이음 근거"] = way
        self.names |= {P.tight(row["도서관명"])} - {""}
        self.shorts |= {short(row["도서관명"])} - {""}
        self.areas.add(row["구역"])

    def pick(self, field, last=False):
        """처음(last 면 마지막) 판부터 보아 처음 찬 값"""
        for e in (reversed(EDITIONS) if last else EDITIONS):
            if e in self.rows and self.rows[e][field]:
                return self.rows[e][field]
        return ""

    def edge(self, last):
        es = [e for e in EDITIONS if e in self.rows]
        return self.rows[es[-1] if last else es[0]]


def near(a, b, t):
    return bool(a and b and abs(a - b) <= t * max(a, b))


def alike(p, q):
    return max((difflib.SequenceMatcher(None, a, b).ratio() for a in p.shorts for b in q.shorts), default=0)


def holds(p, q):
    return any(min(len(a), len(b)) > 1 and (a in b or b in a) for a in p.shorts for b in q.shorts)


def opened(p, q):
    a, b = p.pick("개관년도", True), q.pick("개관년도")
    return bool(a) and a == b


def owner(p, q, loose=False):
    """설립주체가 같은가. loose: 한쪽이 비면 같은 것으로 본다."""
    a, b = p.pick("설립주체", True), q.pick("설립주체")
    return a == b if a and b else loose


def books(p, q, t):
    return near(p.edge(True)["값"].get("장서"), q.edge(False)["값"].get("장서"), t)


def whole(x):
    """괄호 안까지 붙인 이름('…별찌(무실)'과 '…별찌(반곡)'은 다른 관)"""
    return {re.sub(r"[\s()·ㆍ.,\-_]", "", r["도서관명"]) for r in x.rows.values()} - {""}


def to_the_book(p, q):
    """장서가 한 권까지 같음. 1,000·1,500 같은 어림수는 겹치기 쉬워 뺀다."""
    a, b = p.edge(True)["값"].get("장서"), q.edge(False)["값"].get("장서")
    return bool(a) and a == b and a % 100 != 0


RULES = [   # 앞 판의 관 p, 뒤 판의 관 q. 차례대로, 양쪽 후보가 하나일 때만
    ("괄호까지 이름·개관년도 같음", lambda p, q: bool(whole(p) & whole(q)) and opened(p, q)),
    ("이름·개관년도 같음", lambda p, q: bool(p.names & q.names) and opened(p, q)),
    ("이름 같음", lambda p, q: bool(p.names & q.names)),
    ("줄인 이름·개관년도 같음", lambda p, q: bool(p.shorts & q.shorts) and opened(p, q)),
    ("줄인 이름 같음", lambda p, q: bool(p.shorts & q.shorts) and owner(p, q, True)),
    ("개관년도·설립주체 같고 이름 품음", lambda p, q: opened(p, q) and owner(p, q) and holds(p, q)),
    ("개관년도·설립주체 같고 이름 닮음", lambda p, q: opened(p, q) and owner(p, q) and alike(p, q) >= 0.6),
    ("개관년도·설립주체 같고 장서 비슷·이름 조금 닮음", lambda p, q: opened(p, q) and owner(p, q) and books(p, q, 0.25) and alike(p, q) >= 0.3),
    ("개관년도·설립주체 같고 장서 한 권까지 같음", lambda p, q: opened(p, q) and owner(p, q) and to_the_book(p, q)),
    ("이름 품고 장서 비슷", lambda p, q: owner(p, q, True) and holds(p, q) and books(p, q, 0.25) and not (p.pick("개관년도", True) and q.pick("개관년도"))),   # 개관년도를 모를 때만
]


RULE = dict(RULES)


def pair(ps, qs, rules, ways):
    """[(근거, p, q)]. 시군구가 같고, 같은 판을 함께 갖지 않고, 양쪽 후보가 서로 하나일 때만."""
    out, ps, qs = [], list(ps), list(qs)
    for name, rule in rules:
        by = {}
        for q in qs:
            for a in q.areas:
                by.setdefault(a, []).append(q)
        want, back = {}, {}
        for p in ps:
            c = {id(q): q for a in p.areas if a[1] for q in by.get(a, []) if not set(p.rows) & set(q.rows) and rule(p, q)}
            want[id(p)] = list(c.values())
            for k in c:
                back[k] = back.get(k, 0) + 1
        done = set()
        for p in ps:
            c = want[id(p)]
            if len(c) == 1 and back[id(c[0])] == 1:
                out.append((name, p, c[0]))
                done |= {id(p), id(c[0])}
                ways[name] = ways.get(name, 0) + 1
        ps, qs = [p for p in ps if id(p) not in done], [q for q in qs if id(q) not in done]
    return out


def join(pairs, libs, note=""):
    gone = set()
    for way, p, q in pairs:
        for i, e in enumerate(e for e in EDITIONS if e in q.rows):
            p.add(q.rows[e], note + way if i == 0 else "")
        gone.add(id(q))
    return [x for x in libs if id(x) not in gone]


def same_list_books(p, q):
    """목록의 도서수가 2025년 장서와 한 권까지 같음. 어림수는 이름도 닮아야 한다."""
    return to_the_book(p, q) or (alike(p, q) >= 0.5 and near(p.edge(True)["값"].get("장서"), q.edge(False)["값"].get("장서"), 0))


def link(rows, manual=()):
    ways = {"번호": {}, "2025↔목록": {}, "번호 바뀜": {}, "2024→2025·목록": {}, "2022→2025·목록": {}}
    first, by = [], {}
    for e in FULL:
        for r in rows[e]:
            if r["번호"] in by and e not in by[r["번호"]].rows:
                by[r["번호"]].add(r, "도서관일련번호")
                ways["번호"]["도서관일련번호"] = ways["번호"].get("도서관일련번호", 0) + 1
            else:
                by[r["번호"]] = Lib(r)
                first.append(by[r["번호"]])
    only = lambda e: [x for x in first if set(x.rows) == {e}]  # noqa: E731
    first = join(pair(only("2022"), only("2024"), RULES, ways["번호 바뀜"]), first, "번호 바뀜: ")
    held, listed = [Lib(r) for r in rows[HOLD]], [Lib(r) for r in rows[LIST]]
    exact = [("괄호까지 이름·장서 같음", lambda p, q: bool(whole(p) & whole(q)) and same_list_books(p, q)), ("이름·장서 같음", lambda p, q: bool(p.names & q.names) and same_list_books(p, q)), ("이름 같음", RULE["이름 같음"]), ("장서 한 권까지 같음", same_list_books), ("줄인 이름 같음", RULE["줄인 이름 같음"])]
    later = join(pair(held, listed, exact, ways["2025↔목록"]), held + listed, "")
    for m in manual:   # 사람이 원표를 보고 이은 것
        p, q = by.get(m["앞 번호"]), next((x for x in later if m["뒤 이름"] in {r["도서관명"] for r in x.rows.values()} and x.edge(False)["시군구"] == m["시군구"]), None)
        if p in first and q and not set(p.rows) & set(q.rows):
            later = join([("손으로 이음", p, q)], later)
    for way, has in (("2024→2025·목록", True), ("2022→2025·목록", False)):   # 가까운 판에 있는 관부터
        ps = [x for x in first if ("2024" in x.rows) == has and not {HOLD, LIST} & set(x.rows)]
        later = join(pair(ps, later, RULES, ways[way]), later, "")
    libs = first + later
    for x in libs:
        if not x.edge(False)["이음 근거"]:
            x.edge(False)["이음 근거"] = "처음 나온 판"
    for r in (r for x in libs for r in x.rows.values() if not r["이음 근거"]):
        r["이음 근거"] = "목록과 2025년을 먼저 이음"
    return libs, ways


def blind(rows):
    """번호를 가리고 2022↔2024 를 RULES 만으로 이어 번호와 맞대 본다. 한쪽 번호가 다른 판에 없는 짝은 맞고 틀림을 알 수 없어 따로 센다."""
    ps, qs = ([Lib(copy.copy(r)) for r in rows[e]] for e in FULL)
    a, b = ({r["번호"] for r in rows[e]} for e in FULL)
    out, both = {}, a & b
    for way, p, q in pair(ps, qs, RULES, {}):
        x, y = p.rows["2022"]["번호"], q.rows["2024"]["번호"]
        d = out.setdefault(way, {"맞음": 0, "틀림": 0, "번호가 한쪽에만 있음": 0})
        d["맞음" if x == y else "틀림" if x in both or y in both else "번호가 한쪽에만 있음"] += 1
    good, bad = (sum(d[k] for d in out.values()) for k in ("맞음", "틀림"))
    return {"뜻": "도서관일련번호를 가리고 시군구·이름·개관년도·설립주체·장서만으로 2022↔2024 를 이어 번호와 맞대 봄. 규칙을 같은 자료를 보며 골랐으므로 참 정확도는 이보다 조금 낮을 수 있다",
            "번호가 두 판에 다 있는 관": len(both), "바르게 이음": good, "틀리게 이음": bad, "못 이음": len(both) - good, "이은 것 가운데 맞은 비율(%)": round(good / (good + bad) * 100, 2) if good + bad else None,
            "찾아낸 비율(%)": round(good / len(both) * 100, 2) if both else None, "규칙마다": out}


def settle(libs, conf):
    """2025년 줄의 빈 설립주체·개관년도를 목록 → 앞 판 차례로 채우고 근거를 적는다. 도서관ID 를 붙인다."""
    seen = set()
    for x in libs:
        for e, r in x.rows.items():
            src = [q for q in [LIST, "2024", "2022"] if q in x.rows and q != e]
            for f in ("설립주체", "개관년도"):
                if not r[f]:
                    q = next((q for q in src if x.rows[q][f]), None)
                    if q:
                        r[f] = x.rows[q][f]
                        if f == "설립주체":
                            r["주체 근거"] = "목록에서 옮김" if q == LIST else f"{q}년 원표에서 옮김"
            r["주체 근거"] = r["주체 근거"] or "모름"
        no = [x.rows[e]["번호"] for e in FULL if e in x.rows]
        r, es = x.edge(False), [e for e in EDITIONS if e in x.rows]
        x.id = "S" + no[0] if no else "T" + hashlib.sha256("|".join((*r["구역"], P.tight(r["도서관명"]), r["개관년도"], P.show(r["값"].get("장서")) if P.tight(r["도서관명"]) in x.twins else "")).encode()).hexdigest()[:9]
        if x.id in seen:
            raise ValueError(f"도서관ID 가 겹침: {x.id}")
        seen.add(x.id)
        for a, b in zip(es, es[1:]):   # 이름만으로 이었는데 개관년도가 두 해 넘게 다르면 다른 관일 수도 있다
            if x.rows[b]["이음 근거"].endswith("이름 같음") and x.rows[a]["개관년도"] and x.rows[b]["개관년도"] and abs(int(x.rows[a]["개관년도"]) - int(x.rows[b]["개관년도"])) > 2:
                x.rows[b]["메모"].append("이름은 같지만 개관년도가 달라 다른 관일 수 있음")
        if len(no) == 2 and no[0] == no[1] and x.rows["2022"]["개관년도"] != x.rows["2024"]["개관년도"] and alike(Lib(copy.copy(x.rows["2022"])), Lib(copy.copy(x.rows["2024"]))) < 0.3:
            x.rows["2024"]["메모"].append("번호는 같지만 이름·개관년도가 달라 다른 관일 수 있음")


def twins(libs):
    """번호 없는 관 가운데 시군구·이름·개관년도가 모두 같은 것(도서관ID 에 장서를 더해 가른다)."""
    n = {}
    for x in libs:
        r = x.edge(False)
        k = (r["구역"], P.tight(r["도서관명"]), x.pick("개관년도"))
        n.setdefault(k, []).append(x)
    for k, xs in n.items():
        for x in xs:
            x.twins = {k[1]} if len(xs) > 1 else set()


# ── 튀는 값 ──
def flag(libs, conf):
    """고치지 않고 적기만 한다. 돌려주는 것 {(판, 항목): [줄]}"""
    rule, doubt = conf["튐"], {}
    for x in libs:
        es = [e for e in EDITIONS if e in x.rows and e != LIST]
        for it in conf["항목"]:
            big, n = it.get("튐 살피는 크기"), it["이름"]
            if not big:
                continue
            got = [e for e in es if x.rows[e]["값"].get(n)]
            for e in got:
                a, r = x.rows[e]["값"][n], x.rows[e]
                i = got.index(e)
                around = [x.rows[q]["값"][n] for q in got[max(0, i - 1):i + 2] if q != e]
                young = r["개관년도"] and int(e) - int(r["개관년도"]) <= 2   # 막 문 연 관은 늘게 마련이다
                if around and a >= big and all(a > b * rule["배"] for b in around) and not young:
                    r["메모"].append(f"이웃 판보다 {min(a / b for b in around):.0f}배 큼({n})")
                    doubt.setdefault((e, n), []).append(r)
                if i and x.rows[got[i - 1]]["값"][n] == a and a >= 100 and n in ("이용자", "대출"):
                    r["메모"].append(f"앞 판과 똑같은 값({n})")
        for e in es:
            v, c = x.rows[e]["값"], rule["하루와 한 해가 어긋남"]
            if v.get("하루이용자") and v.get("이용자", 0) > max(c["크기"], c["배"] * v["하루이용자"]):
                x.rows[e]["메모"].append("하루 이용자와 한 해 이용자가 어긋남(이용자)")
                if x.rows[e] not in doubt.setdefault((e, "이용자"), []):
                    doubt[e, "이용자"].append(x.rows[e])
            parts = [v.get(k) for k in ("인건비", "자료구입비", "운영비")]
            if "지출_합계" in v and None not in parts and abs(sum(parts) - v["지출_합계"]) > 1:
                x.rows[e]["메모"].append("원표의 지출 합계가 세 항목 합과 다름")
            if 0 < v.get("자료구입비", 0) < 10000:
                x.rows[e]["메모"].append("자료구입비가 1만 원 아래(단위를 달리 적었을 수 있음)")
    return {k: v for k, v in doubt.items() if v}


def activity(r, conf):
    """(활동 정도, 센 표시들). 물은 것이 많은 판에서만."""
    c = conf["활동"]
    if r["판"] not in FULL:
        return "", ""
    on = [k for k, t in c["표시"].items() if (r["예"].get(k) if t == "예" else (r["값"].get(k) or 0) >= t)]
    return c["이름"][len(on)], " · ".join(on)


def step(v, conf):
    if v is None:
        return ""
    for top, name in conf["활동"]["방문 단계"]:
        if top is None or (v <= 0 if top == 0 else v < top):
            return name


# ── 공개 집계 ──
def cover(have, conf):
    """이 값을 낸 줄들의 합을 보여도 되는가: 셋보다 적거나 사립이 하나뿐이면(설립주체 모르는 줄은 사립으로 본다) 안 된다."""
    return len(have) >= conf["공개"]["적어도"] and sum(1 for r in have if r["설립주체"] != "공립") != 1


def aggregate(rs, ed, conf, keys, pop, src, doubt):
    out, hid = dict(keys, **{"관 수": len(rs), "공립": sum(r["설립주체"] == "공립" for r in rs), "사립": sum(r["설립주체"] == "사립" for r in rs), "설립주체 모름": sum(not r["설립주체"] for r in rs)}), 0
    sums, marks = {}, []

    def put(name, v, have):
        nonlocal hid
        if v is None or not have:
            out[name] = ""
        elif cover(have, conf):
            out[name] = P.show(v)
        else:
            out[name] = ""
            hid += 1
    for it in conf["항목"]:
        if it["공개"] == "안 함":
            continue
        n = it["이름"]
        have = [r for r in rs if n in r["값"]] if ed not in it.get("공개하지 않는 판", []) else []
        put(P.label(it), sum(r["값"][n] for r in have), have)
        sums[n] = out[P.label(it)]
        k = sum(1 for r in doubt.get((ed, n), []) if any(r is q for q in rs))
        if k and sums[n] != "":
            marks.append(f"{n} {k}관")
    for n in ("이용자", "대출"):
        have = [r["값"][n] for r in rs if n in r["값"]]
        out[f"{n} 한 관 가운데값"] = P.show(statistics.median(have)) if len(have) >= 10 else ""
    for it in conf["예·아니오"]:
        have = [r for r in rs if it["이름"] in r["예"]]
        put(it["이름"] + " 하는 관" if it["이름"] in ("관외대출", "상호대차", "프로그램") else it["이름"] + " 받는 관", sum(r["예"][it["이름"]] for r in have), have)
    have = [r for r in rs if "사서" in r["값"]]
    put("사서 있는 관", sum(r["값"]["사서"] > 0 for r in have), have)
    put("사서 있는 관 비율(%)", sum(r["값"]["사서"] > 0 for r in have) / len(have) * 100 if have else None, have)
    have = rs if ed in FULL else []
    put("대출 0권으로 답한 관", sum(r["값"].get("대출") == 0 for r in have), have)
    put("대출 무응답 관", sum("대출" not in r["값"] and r["예"].get("관외대출") is not False for r in have), have)
    put("대출 실적이 없는 관 비율(%)", sum(not r["값"].get("대출") for r in have) / len(have) * 100 if have else None, have)
    have = [r for r in rs if "이용자" in r["값"]]
    put("이용자 0명으로 답한 관", sum(r["값"]["이용자"] == 0 for r in have), have)
    level = [activity(r, conf)[0] for r in rs]
    for n in dict.fromkeys(reversed(conf["활동"]["이름"])):
        put(f"활동 {n} 관", level.count(n), rs if ed in FULL else [])
    out["의심 값이 든 항목"] = " · ".join(marks)
    out["인구"], out["인구 출처"] = (P.show(pop), src) if pop else ("", "")
    out["인구 10만 명당 관"] = P.show(len(rs) / pop * 100000) if pop else ""
    for n, u in (("장서", "권"), ("대출", "권"), ("이용자", "명"), ("자료구입비", "원"), ("운영비", "원")):
        out[f"인구 10만 명당 {n}({u})"] = P.show(float(sums[n]) / pop * 100000) if pop and sums[n] != "" else ""
    out["비고"] = f"관이 적어 비운 칸 {hid}" if hid else ""
    return out


PAIRS = [("2022", "2024"), ("2024", "2025"), ("2025", LIST), ("2022", "2025")]


def changes(libs, a, b, codes_of):
    """앞 판 a 와 뒤 판 b 사이 시군구마다 이어짐·새로 나옴·뒤 판에 없음·옮김. 앞 관 수 = 이어짐+없음+옮겨 감, 뒤 관 수 = 이어짐+새로+옮겨 옴."""
    t = {}
    names = ["앞 판 관 수", "뒤 판 관 수", "이어짐", "새로 나옴", "새로 나옴_공립", "새로 나옴_사립", "새로 나옴_앞 판 뒤에 문 연 곳", "뒤 판에 없음", "뒤 판에 없음_공립", "뒤 판에 없음_사립", "다른 시군구로 옮김", "다른 시군구에서 옮겨 옴",
             "이름 바뀜", "공립에서 사립으로", "사립에서 공립으로"]

    def add(r, *ns):
        d = t.setdefault((r["시도"], P.unit(r["시도"], r["시군구"])[1], r["구역"]), dict.fromkeys(names, 0))
        for n in ns:
            d[n] += 1
    since = int(a) if a != LIST else 0
    for x in libs:
        p, q = x.rows.get(a), x.rows.get(b)
        if p:
            add(p, "앞 판 관 수")
        if q:
            add(q, "뒤 판 관 수")
        if p and q and p["구역"] == q["구역"]:
            add(q, "이어짐")
            if P.tight(p["도서관명"]) != P.tight(q["도서관명"]):
                add(q, "이름 바뀜")
        elif p and q:
            add(p, "다른 시군구로 옮김")
            add(q, "다른 시군구에서 옮겨 옴")
        elif p:
            add(p, "뒤 판에 없음", *([f"뒤 판에 없음_{p['설립주체']}"] if p["설립주체"] else []))
        elif q:
            add(q, "새로 나옴", *([f"새로 나옴_{q['설립주체']}"] if q["설립주체"] else []), *(["새로 나옴_앞 판 뒤에 문 연 곳"] if q["개관년도"] and int(q["개관년도"]) > since else []))
        if p and q and p["설립주체"] and q["설립주체"] and p["설립주체"] != q["설립주체"]:
            add(q, f"{p['설립주체']}에서 {q['설립주체']}으로")
    return [dict({"앞 판": a, "뒤 판": b, "시도": sd, "시군구": g or "(시군구 모름)", **codes_of(sd, g, k)}, **d) for (sd, g, k), d in sorted(t.items(), key=lambda z: z[0][:2])]


# ── 관마다 한 줄 ──
def state(x):
    es = [e for e in EDITIONS if e in x.rows]
    if es[-1] != LIST:
        return "뒤 판에 없음"
    if es[0] != EDITIONS[0]:
        return "새로 나옴"
    return "이어짐" if len(es) == len(EDITIONS) else "빠졌다 다시 나옴"


def why_new(x):
    """새로 나온 관: 앞 판 뒤에 문 연 곳인가."""
    e = x.edge(False)
    i = EDITIONS.index(e["판"])
    if not i:
        return ""
    y = x.pick("개관년도")
    before = int(EDITIONS[i - 1])
    return "모름" if not y else "앞 판 뒤에 문 엶" if int(y) > before else "전부터 있던 곳(쉬었다 엶·늦게 답함·이름이 바뀌어 못 이음)"


def profile(libs, conf, doubt):
    odd = {(id(r), n) for (_, n), rs in doubt.items() for r in rs}
    units = {it["이름"]: it for it in conf["항목"]}

    def change(x, a, b, n):
        p, q = x.rows.get(a), x.rows.get(b)
        if not p or not q or (id(p), n) in odd or (id(q), n) in odd:
            return ""
        return P.percent(q["값"].get(n), p["값"].get(n))
    ranks, c = {}, conf["무리"]
    for n, e in c["항목"].items():
        group = {}
        for x in libs:
            r = x.rows.get(e)
            if r and r["설립주체"] and n in r["값"]:
                group.setdefault((r["시도"], r["설립주체"]), []).append((x.id, r["값"][n]))
        for g in group.values():
            if len(g) >= c["적어도"]:
                vs = [v for _, v in g]
                for i, v in g:
                    ranks[i, n] = (P.rank(v, vs), len(vs))
    out = []
    for x in libs:
        last, es = x.edge(True), [e for e in EDITIONS if e in x.rows]
        full = next((x.rows[e] for e in reversed(FULL) if e in x.rows), None)
        now = x.rows.get(HOLD) or full or last
        row = {"도서관ID": x.id, "도서관일련번호": x.rows["2024"]["번호"] if "2024" in x.rows else x.pick("번호"), "도서관명": last["도서관명"],
               "옛 이름": " · ".join(n for n in dict.fromkeys(x.rows[e]["도서관명"] for e in es) if P.tight(n) != P.tight(last["도서관명"])), "시도": last["시도"], "시군구": last["시군구"], "시군구코드": last["시군구코드"],
               "설립주체": last["설립주체"], "개관년도": x.pick("개관년도", True), "처음 나온 판": es[0], "마지막 나온 판": es[-1], "나온 판": "·".join(es), "상태": state(x), "새로 나온 곳의 갈래": why_new(x) if state(x) == "새로 나옴" else ""}
        lv, on = activity(full, conf) if full else ("", "")
        row.update({"활동 정도": lv, "활동 표시": on, "활동을 본 판": full["판"] if full else "", "방문 단계": step(now["값"].get("이용자"), conf), "방문을 본 판": now["판"] if "이용자" in now["값"] else ""})
        for it in conf["예·아니오"]:
            v = full["예"].get(it["이름"]) if full else None
            row[f"{it['이름']}(활동을 본 판)"] = "" if v is None else "예" if v else "아니오"
        s = next((x.rows[e]["값"]["사서"] for e in (HOLD, "2024") if e in x.rows and "사서" in x.rows[e]["값"]), None)
        row["사서 있음(가장 새 판)"] = "" if s is None else "예" if s else "아니오"
        for n in ("장서", "대출", "이용자", "자료구입비", "운영비", "지출_합계", "프로그램_참가"):
            for e in ("2022", "2024", "2025"):
                if e in units[n]["칸"]:
                    row[f"{e} {P.label(units[n])}"] = P.show(x.rows[e]["값"].get(n)) if e in x.rows else ""
            for a, b in (("2022", "2024"), ("2024", "2025")):
                if a in units[n]["칸"] and b in units[n]["칸"]:
                    row[f"{n} {a}→{b} 증감률(%)"] = change(x, a, b, n)
        for n, e in c["항목"].items():
            row[f"{n} 백분위(같은 시도·설립주체, {e})"], row[f"{n} 견준 관 수"] = ranks.get((x.id, n), ("", ""))
        row["이음 근거"] = " / ".join(f"{e}: {x.rows[e]['이음 근거']}" for e in es)
        row["표시"] = " / ".join(f"{e}: " + " · ".join(dict.fromkeys(x.rows[e]["메모"])) for e in es if x.rows[e]["메모"])
        out.append(row)
    return sorted(out, key=lambda r: (r["시도"], r["시군구"], r["도서관명"], r["도서관ID"]))


# ── 맞대 보기 ──
def check(conf, rows):
    out = {}
    for e, c in conf["공표 값"].items():
        rs, same, bad = rows[e], 0, []
        tot = lambda n: sum(r["값"].get(n, 0) for r in rs)  # noqa: E731
        for k, told in c["값"].items():
            if k == "관":
                v = len(rs)
            elif k in ("공립", "사립"):
                v = sum(r["설립주체"] == k for r in rs)
            elif k == "사서 있는 관":
                v = sum(r["값"].get("사서", 0) > 0 for r in rs)
            elif k.startswith("한 관 평균 "):
                v = tot(k[7:]) / len(rs)
            elif any(k == i["이름"] for i in conf["예·아니오"]):
                v = sum(r["예"].get(k, False) for r in rs)
            else:
                v = tot(k)
            if abs(v - told) <= 1:
                same += 1
            else:
                bad.append(f"{k}: 보고서 {told:,} / 이 표 {P.show(v)}")
        out[e] = {"출처": c["출처"], "주소": c["주소"], "견준 값": len(c["값"]), "같음": same, "다름": bad}
    return out


def rates(libs, rows):
    """판 사이 이음 비율과, 이은 관끼리 장서가 얼마나 비슷한지(이름으로 이은 것이 맞는지 보는 곁증거)."""
    out = {}
    for a, b in PAIRS[:3]:
        both = [x for x in libs if a in x.rows and b in x.rows]
        v = [(x.rows[a]["값"].get("장서"), x.rows[b]["값"].get("장서")) for x in both]
        v = [t for t in v if all(t)]
        way = {}
        for x in both:
            k = x.rows[b]["이음 근거"]
            k = k if k != "목록과 2025년을 먼저 이음" else "이름·장서 등(2025↔목록)"
            way[k] = way.get(k, 0) + 1
        out[f"{a}→{b}"] = {"앞 판": len(rows[a]), "뒤 판": len(rows[b]), "이음": len(both), "앞 판에서 이은 비율(%)": round(len(both) / len(rows[a]) * 100, 1), "장서가 10% 안으로 비슷한 비율(%)": round(sum(near(p, q, .1) for p, q in v) / len(v) * 100, 1) if v else None,
                           "근거": dict(sorted(way.items(), key=lambda t: -t[1]))}
    return out


# ── 쓰기 ──
def run(root=ROOT, small=None, files=None, conf=None, private=None, today=None, log=print):
    conf = conf or read_json(root, "catalog", "small_library.json")
    old = read_json(root, "catalog", "library_panel.json")["옛 시군구"]
    small, files, out = small or root, files or os.path.join(root, "..", "culture-files"), os.path.join(root, OUT)
    codes, group, known = P.codes_for(root)
    known |= {("광주광역시", g) for g in GWANGJU}
    lost, rows, missing, waiting = [], {}, [], []
    for e in EDITIONS:
        try:
            raw = raw_rows(e, conf["판"][e], small, files)
        except (OSError, EOFError, ValueError, csv.Error) as err:
            log(f"::warning::{e} 원표를 못 읽음: {type(err).__name__}")
            raw = None
        yc = conf["판"][e].get("해 칸")
        if raw and yc and {r.get(yc) for r in raw} != {conf["판"][e]["실적연도"]}:   # 파일 하나를 덮어쓰는 자료: 새 해가 들어오면 짝을 맞출 때까지 앞선 표를 지킨다
            waiting.append(f"{conf['판'][e]['종류']} {yc} {sorted({r.get(yc) or '' for r in raw})[-1]}")
            raw = None
        if raw:
            rows[e] = load(e, conf, raw, old, known, lost)
        if not rows.get(e):
            missing.append(e)
    if missing:   # 한 판이라도 없으면 '뒤 판에 없음'이 거짓이 된다
        log(f"::warning::원표가 모자라 쓰지 않음(못 읽은 판 {missing}, 새 판 {waiting})")
        return {}
    waiting += sorted(d for d in os.listdir(os.path.join(small, "data", "libsta_small")) if re.fullmatch(r"\d{4}", d) and d not in EDITIONS and os.listdir(os.path.join(small, "data", "libsta_small", d)))
    tested = blind(rows)
    libs, ways = link(rows, conf["손으로 이은 것"])
    twins(libs)
    settle(libs, conf)
    assert sorted(len(v) for v in rows.values()) == sorted(sum(1 for x in libs if e in x.rows) for e in EDITIONS)
    doubt = flag(libs, conf)
    moved = {}
    for x in libs:   # 인천의 나뉜 구는 목록 주소에만 있다: 그 관의 코드는 목록의 구로
        r = x.rows.get(LIST)
        if r and ("인천", r["시군구"]) in I.POP_GROUP:
            moved[id(x)] = r["시군구"]
        for r in x.rows.values():
            split = (r["시도"], r["시군구"]) in U.LEGACY
            g = (moved.get(id(x)) or U.LEGACY[r["시도"], r["시군구"]]) if split else r["시군구"]
            r["시군구코드"] = codes.code(r["시도"], g) if g else ""
            if split and id(x) not in moved:
                r["메모"].append("시군구코드는 2026년에 나뉜 구 가운데 큰 쪽")

    def codes_of(sd, g, k):
        cs = group.get(k) or [codes.code(sd, g)]
        return {"시군구코드": cs[0] if g else "", "든 코드": "·".join(cs) if g else ""}
    before = P.read_csv(os.path.join(out, "by_sigungu_year.csv"))
    pops = {e: P.population(root, e, old, [dict(r, 실적연도=r["판"]) for r in before]) for e in EDITIONS if e != LIST}
    p, ym = I.population(root)
    pops[LIST] = ({k: v["인구"] for k, v in p.items()}, f"행정안전부 주민등록 인구 {ym}") if p else ({}, "")
    table = []
    for e in EDITIONS:
        cells = {}
        for r in rows[e]:
            cells.setdefault((r["시도"], P.unit(r["시도"], r["시군구"])[1], r["구역"]), []).append(r)
        for (sd, g, k), rs in sorted(cells.items(), key=lambda t: t[0][:2]):
            table.append(aggregate(rs, e, conf, dict({"판": e, "시도": sd, "시군구": g or "(시군구 모름)"}, **codes_of(sd, g, k)), pops[e][0].get(k), pops[e][1], doubt))
    moves = [r for a, b in PAIRS for r in changes(libs, a, b, codes_of)]
    desc = describe(conf)
    prof = profile(libs, conf, doubt)
    os.makedirs(out, exist_ok=True)
    U.write_csv(os.path.join(out, "by_sigungu_year.csv"), table, list(table[0]))
    U.write_csv(os.path.join(out, "changes_by_sigungu.csv"), moves, list(moves[0]))
    U.write_csv(os.path.join(out, "columns.csv"), desc, list(desc[0]))
    nyears = sum(len(v) for v in rows.values())
    if private:
        os.makedirs(private, exist_ok=True)
        each = []
        for x in libs:
            for e in EDITIONS:
                if e in x.rows:
                    r = x.rows[e]
                    lv, on = activity(r, conf)
                    each.append(dict({k: r.get(k, "") for k in IDENT}, **{"도서관ID": x.id, "도서관일련번호": r["번호"], "설립주체 근거": r["주체 근거"], "표시": " · ".join(dict.fromkeys(r["메모"])), "활동 정도": lv, "활동 표시": on, "방문 단계": step(r["값"].get("이용자"), conf)},
                                     **{P.label(it): P.show(r["값"].get(it["이름"])) for it in conf["항목"]}, **{it["이름"]: {True: "예", False: "아니오"}.get(r["예"].get(it["이름"]), "") for it in conf["예·아니오"]}))
        each.sort(key=lambda r: (EDITIONS.index(r["판"]), r["시도"], r["시군구"], r["도서관명"], r["도서관ID"]))
        P.write_gz(os.path.join(private, "small_library_years.csv.gz"), each, list(each[0]))
        P.write_gz(os.path.join(private, "small_library_profile.csv.gz"), prof, list(prof[0]))
    nat = {}
    for e in EDITIONS:
        rs = rows[e]
        nat[e] = {"관": len(rs), "공립": sum(r["설립주체"] == "공립" for r in rs), "사립": sum(r["설립주체"] == "사립" for r in rs), "설립주체 모름": sum(not r["설립주체"] for r in rs)}
        for it in conf["항목"]:
            have = [r for r in rs if it["이름"] in r["값"]]
            if have and it["공개"] != "안 함":
                bad = doubt.get((e, it["이름"]), [])
                nat[e][P.label(it)] = {"합": P.show(sum(r["값"][it["이름"]] for r in have)), **({"의심 값을 뺀 합": P.show(sum(r["값"][it["이름"]] for r in have if not any(r is b for b in bad))), "의심 관": len(bad)} if bad else {}), "값 있는 관": len(have),
                                       "0인 관": sum(r["값"][it["이름"]] == 0 for r in have), "한 관 가운데값": P.show(statistics.median(r["값"][it["이름"]] for r in have))}
        for it in conf["예·아니오"]:
            if any(it["이름"] in r["예"] for r in rs):
                nat[e][it["이름"] + "(관)"] = sum(r["예"].get(it["이름"], False) for r in rs)
        if e in FULL:
            lv = [activity(r, conf)[0] for r in rs]
            nat[e]["활동 정도(관)"] = {n: lv.count(n) for n in dict.fromkeys(reversed(conf["활동"]["이름"]))}
    count = lambda f: dict(sorted(_count(f(x) for x in libs).items(), key=lambda t: -t[1]))  # noqa: E731
    lm = {}
    try:
        lm = read_json(files, "data", conf["판"][LIST]["종류"], "meta.json")
    except (OSError, ValueError):
        pass
    total = {}
    for a, b in PAIRS:
        rs = [r for r in moves if (r["앞 판"], r["뒤 판"]) == (a, b)]
        total[f"{a}→{b}"] = {k: sum(r[k] for r in rs) for k in rs[0] if isinstance(rs[0][k], int)}
    meta = {
        "자료": "작은도서관 해마다 표(시군구 집계와 판 사이 변화, 2022·2024·2025년 조사와 운영 목록)", "세분화 칸": "B2 작은·학교·전문도서관 > 시계열",
        "원천": "국가도서관통계시스템 작은도서관 통계(2022·2024), 문화체육관광부 전국작은도서관통계(2025)·작은도서관 운영 현황(목록)", "원천주소": "https://www.libsta.go.kr · https://www.data.go.kr/data/15072349/fileData.do · https://www.data.go.kr/data/15152519/fileData.do",
        "정의": "catalog/small_library.json", "만든 방법": "collectors/small_library.py. 판마다 다른 칸 이름을 손으로 짝짓고 같은 관끼리 이은 뒤 지금 시군구 경계로 묶음",
        "수집일": today or dt.date.today().isoformat(), "기준일": f"2022·2024·2025년 실적, 목록 {lm.get('기준일', '')}".strip(),
        "이용조건": "국가도서관통계 공개 통계(출처: 국립중앙도서관 국가도서관통계시스템)·문화체육관광부 공공데이터(이용허락 제한 없음)·주민등록 인구 통계(출처: 행정안전부). 가공한 표임을 함께 적는다",
        "상태": "일부" if waiting or lost else "완료", "건수": len(table), "파일": {"by_sigungu_year.csv": len(table), "changes_by_sigungu.csv": len(moves), "columns.csv": len(desc)},
        "비공개 표": {"small_library_years.csv.gz": f"관 × 판 {nyears}줄", "small_library_profile.csv.gz": f"관마다 한 줄 {len(prof)}", "둔 곳": "culture-research(비공개) Release lib-tables. 관마다의 원표가 비공개 자료(data/libsta_small)라 관마다의 줄은 공개하지 않는다"},
        "판": {e: {"무엇": c["무엇인가"], "든 곳": c["든 곳"], "자료": c["자료"], "관 수": len(rows[e])} for e, c in conf["판"].items()}, "짝을 아직 안 맞춘 판": waiting, "원표에서 못 찾은 칸": lost,
        "2023년": "원천이 2023년 관마다의 값을 주지 않아 비어 있다(전국 값은 catalog/small_library.json 「보고서에만 있는 값」)",
        "같은 관 잇기": {"관": len(libs), "이은 근거": ways, "판 사이": rates(libs, rows), "번호를 가린 시험": tested, "2025년 설립주체를 어디서 얻었나": _count(r["주체 근거"] for r in rows[HOLD])},
        "상태마다 관 수": count(state), "새로 나온 곳의 갈래": _count(why_new(x) for x in libs if state(x) == "새로 나옴"), "판 사이 변화(전국)": total, "전국": nat,
        "의심 값": {f"{e} {n}": len(r) for (e, n), r in sorted(doubt.items())}, "인구": {e: pops[e][1] or "없음(인구로 나눈 값을 비움)" for e in EDITIONS},
        "맞대 보기(공표 값)": check(conf, rows), "비운 칸이 있는 시군구 줄": sum(1 for r in table if r["비고"]),
        "읽는 법": [
            "「뒤 판에 없음」은 뒤 판에 그 관이 없다는 뜻일 뿐 문을 닫았다는 뜻이 아니다. 폐관·휴관·조사 미응답과, 이름이 크게 바뀌어 잇지 못한 관이 섞여 있다. 조사 판에는 휴관한 곳이 처음부터 빠져 있다(2024년 휴관 1,137관·폐관 303관)",
            "「새로 나옴」도 새로 문 연 곳만이 아니다. 앞 판 뒤에 문 연 곳은 개관년도로 따로 센다",
            "2022년과 2024년은 두 해, 2024년과 2025년은 한 해 사이다. 그대로 견주지 말고 해로 나눈다. 2025→목록은 2026년 1~11월 등록 변화다",
            "대출·운영비·프로그램·상호대차·순회사서는 2022·2024년에만 있다. 2025년은 장서·이용자·사서·자료구입비 네 값만 관마다 공개됐다. 빈칸은 0이 아니라 값이 없거나 가린 것이다",
            "2025년 공립·사립은 원표에 없어 운영 목록과 2024년 조사에서 옮긴 것이다",
            "대출 빈칸은 무응답이 아니라 관외 대출을 하지 않는 곳이다",
            conf["공개"]["설명"], "활동 정도는 " + conf["활동"]["설명"], "값은 각 관이 스스로 적은 것이다. '의심 값이 든 항목'이 찬 줄은 그 항목의 합 대신 가운데값을 본다",
            "그 판에 작은도서관이 한 곳도 없는 시군구(충청북도 단양군 등)는 줄이 없다",
            "인천은 옛 중구·동구와 옛 서구로 묶는다. 목록의 전남광주통합특별시는 앞 판과 견주게 광주광역시·전라남도로 나눠 적는다"],
    }
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"작은도서관 해마다 표: {nyears}줄 · 관 {len(libs)} · 시군구 줄 {len(table)} · 번호 가린 시험 {tested['이은 것 가운데 맞은 비율(%)']}%/{tested['찾아낸 비율(%)']}%")
    return meta


def _count(xs):
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out


def describe(conf):
    out, cols = [], ["항목", "단위", "뜻", "있는 판", "해 비교", "주의", "어디에", "원표 칸"]
    src = lambda it: " / ".join(f"{k}: " + " + ".join(v) for k, v in it["칸"].items())  # noqa: E731
    for it in conf["항목"]:
        out.append((it["이름"], it["단위"], it["뜻"], "·".join(it["칸"]), it["해 비교"], it.get("주의", ""), "비공개 표에만" if it["공개"] == "안 함" else "공개 집계(관이 적으면 비움)·비공개 표" + "".join(f". {e}은 비공개 표에만" for e in it.get("공개하지 않는 판", [])), src(it)))
    for it in conf["예·아니오"]:
        out.append((it["이름"], "예·아니오", it["뜻"], "·".join(it["칸"]), "2022·2024", it.get("주의", ""), "공개 집계(관 수)·비공개 표", src(it)))
    a = conf["활동"]
    out += [("활동 정도", "", "이용자 {이용자:,}명 이상 · 대출 {대출}권 이상 · 늘어난 책 {장서_증가}권 이상 · 프로그램 함 가운데 몇 개인가".format(**a["표시"]), "2022·2024", "2022·2024", a["설명"], "공개 집계(관 수)·비공개 표", ""),
            ("방문 단계", "", " / ".join(n for _, n in a["방문 단계"]), "2022·2024·2025", "이어짐", "2025년은 대출·프로그램이 없어 방문으로만 본다", "비공개 표에만", ""),
            ("이어짐·새로 나옴·뒤 판에 없음", "관", "두 판에 다 있음 · 뒤 판에만 있음 · 앞 판에만 있음", "판의 짝마다", "", "없음은 폐관이라는 뜻이 아니다(휴관·미응답·못 이음이 섞임)", "changes_by_sigungu.csv", ""),
            ("인구 10만 명당 …", "", "그 해 연말 주민등록 인구로 나누고 10만을 곱함(목록은 가장 새 인구)", "·".join(EDITIONS), "이어짐", "", "공개 집계", ""),
            ("백분위", "0~100", conf["무리"]["설명"], "항목마다 다름", "", "자기보다 작은 곳과 같은 곳의 반", "비공개 표에만", "")]
    out += [(n, "", "", "", "넣지 않음", why, "없음", "") for n, why in conf["넣지 않은 것"]]
    return [dict(zip(cols, r)) for r in out]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", help="data/libsta_small 이 든 폴더(저장소 밖에 풀어 둔 곳). 없으면 저장소")
    ap.add_argument("--files", help="culture-files 폴더. 없으면 ../culture-files")
    ap.add_argument("--private", help="관마다의 표를 쓸 폴더(저장소 밖). 없으면 쓰지 않는다")
    a = ap.parse_args()
    if a.private and os.path.abspath(a.private).startswith(os.path.abspath(ROOT) + os.sep):
        sys.exit("--private 은 저장소 밖이어야 합니다(관마다의 줄은 공개하지 않음)")
    run(small=a.small, files=a.files, private=a.private)
