"""초등학교 통학구역과 공공도서관(2026-12-26): 도서관 둘레에 어느 학교 아이들이 사는가, 학교에서 가까운 도서관은 어디인가(data/school_zones).

  python3 collectors/school_zones.py --geo <행정동 경계 geojson> --standard ../culture-standard --files ../culture-files --points <비공개 도서관 자리 폴더>
                                     [--zip <통학구역 원본>] [--link <학교학구도연계정보 csv.gz>] [--force]

정의(칸 이름·뜻·문턱)는 catalog/school_zones.json, 도서관을 고르고 자리를 찾는 법은 읍면동 프로필(collectors/dong_profile.py, catalog/dong_profile.json)과 같다.
원천
- 통학구역 경계: 한국교육시설안전원 초등학교통학구역(15159265, shp 묶음). file-bulk 가 받아 비공개 Release(files-날짜)에 둔 원본을 culture-files 의 meta 에 적힌 이름·크기·지문으로 찾는다
- 구역과 학교의 이음: 학교학구도연계정보(15159266, 공개 저장소 edu-data)
원본(35MB)은 경계·학교·도서관·정의 가운데 하나라도 바뀐 때만 받는다(meta 의 '입력 지문'). 못 받았거나 이상하면 앞선 표를 그대로 둔다. 경계는 저장하지 않는다.
결과(data/school_zones/): zones.csv(구역마다) · schools.csv(국공립 초등학교마다) · libraries.csv(공공도서관마다) · columns.csv · meta.json
원천에서 구역은 땅을 겹치지 않게 나눈 조각이다: 한 학교만 가는 곳은 '통학구역', 여러 학교 가운데 고르는 곳은 '공동통학구역'. 한 학교의 아이가 사는 땅은 그 둘을 합친 것이다.
빈칸은 0 이 아니라 모르는 값이고 까닭을 '빈칸 까닭' 칸에 적는다. 주소와 도서관 좌표, 사립 작은도서관은 싣지 않는다.
"""
import argparse
import array
import bisect
import csv
import datetime as dt
import gzip
import hashlib
import heapq
import io
import json
import math
import os
import re
import statistics
import struct
import sys
import tempfile
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dong_profile as D  # noqa: E402  도서관·경계·거리
import library_points as L  # noqa: E402  평면 좌표
import unify as U  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "school_zones")
CONF = os.path.join("catalog", "school_zones.json")
VER = 1   # 셈하는 법이 바뀌면 올린다(원본을 다시 받아 만든다)
TABLES = ("zones.csv", "schools.csv", "libraries.csv")
SEP = "·"


# ── shp 묶음 읽기 ──

def read_dbf(b, enc):
    """dbf → 줄 목록. 지운 줄('*')도 차례를 지키려고 None 으로 둔다."""
    n, start, size = struct.unpack("<IHH", b[4:12])
    cols, p = [], 32
    while b[p] != 13:
        cols.append((b[p:p + 11].split(b"\0")[0].decode("ascii"), b[p + 16]))
        p += 32
    out = []
    for i in range(n):
        r, q, o = b[start + i * size:start + (i + 1) * size], 1, {}
        if len(r) < size:
            raise ValueError("dbf 가 중간에 끊김")
        for name, w in cols:
            o[name] = r[q:q + w].decode(enc).strip(" \0")
            q += w
        out.append(None if r[:1] == b"*" else o)
    return out


def read_shp(b):
    """shp 다각형 → 줄마다 [고리]. 고리는 (x, y) 목록이고 첫 점 = 끝 점."""
    p = 100
    while p < len(b):
        n = struct.unpack(">i", b[p + 4:p + 8])[0] * 2
        r, p = b[p + 8:p + 8 + n], p + 8 + n
        if len(r) < n:
            raise ValueError("shp 가 중간에 끊김")
        kind = struct.unpack("<i", r[:4])[0]
        if kind == 0:
            yield []
            continue
        if kind not in (5, 15, 25):
            raise ValueError(f"다각형이 아닌 도형 {kind}")
        parts, points = struct.unpack("<ii", r[36:44])
        at = list(struct.unpack(f"<{parts}i", r[44:44 + 4 * parts])) + [points]
        a = array.array("d")
        a.frombytes(r[44 + 4 * parts:44 + 4 * parts + 16 * points])
        if sys.byteorder == "big":
            a.byteswap()
        pts = list(zip(a[::2], a[1::2]))
        yield [pts[u:v] for u, v in zip(at, at[1:])]


def plane_of(prj):
    """prj 글 → 횡축 메르카토르 값(library_points.to_plane 의 꼴). 다른 투영이면 ValueError."""
    if "Transverse_Mercator" not in prj:
        raise ValueError("모르는 좌표계")
    g = {k: float(v) for k, v in re.findall(r'PARAMETER\["(\w+)",([-\d.]+)\]', prj)}
    m = re.search(r'SPHEROID\["[^"]*",([\d.]+),([\d.]+)', prj)
    return (float(m[1]), 1 / float(m[2]), g["Latitude_Of_Origin"], g["Central_Meridian"], g["Scale_Factor"], g["False_Easting"], g["False_Northing"])


def open_zip(path):
    """(dbf 줄, 도형 차례로 내는 것, 평면 좌표 값)."""
    with zipfile.ZipFile(path) as z:
        part = {}
        for n in z.namelist():
            part.setdefault(os.path.splitext(n)[1].lower(), []).append(n)
        for e in (".shp", ".dbf", ".prj"):
            if len(part.get(e, [])) != 1:
                raise ValueError(f"묶음 안 {e} 가 하나가 아님")
        enc = z.read(part[".cpg"][0]).decode("ascii").strip().lower() if part.get(".cpg") else "cp949"
        rows = read_dbf(z.read(part[".dbf"][0]), "cp949" if enc in ("euc-kr", "euckr", "949", "ansi 949") else enc)
        return rows, read_shp(z.read(part[".shp"][0])), plane_of(z.read(part[".prj"][0]).decode("ascii"))


def turn(r):
    x0, y0 = r[0]
    return sum((a[0] - x0) * (b[1] - y0) - (b[0] - x0) * (a[1] - y0) for a, b in zip(r, r[1:]))


def polygons(rings):
    """고리들 → [[바깥, 구멍 …]]. 가장 큰 고리와 도는 쪽이 같으면 바깥, 다르면 그것을 품은 가장 작은 바깥의 구멍."""
    t = [(turn(r), r) for r in rings if len(r) > 3]
    t = [x for x in t if x[0]]
    if not t:
        return []
    way = max(t, key=lambda x: abs(x[0]))[0] > 0
    outer = sorted(([abs(a), [r]] for a, r in t if (a > 0) == way), key=lambda x: x[0])
    for a, r in t:
        if (a > 0) != way:
            home = next((o for o in outer if o[0] >= abs(a) and D.in_ring(*r[0], o[1][0])), None)
            if home:
                home[1].append(r)
    return [o[1] for o in outer]


# ── 겹친 넓이: 가로줄을 그어 두 땅이 함께 덮는 길이를 더함 ──

def rows_of(polys, y0, h, n):
    """가로줄 번호 → 줄이 경계를 지나는 x 들(작은 것부터). 줄 j 의 높이는 y0+(j+.5)h."""
    out = {}
    for poly in polys:
        for r in poly:
            x1, y1 = r[-1][0], r[-1][1]
            for q in r:
                x2, y2 = q[0], q[1]
                if y1 != y2:
                    lo, hi = (y1, y2) if y1 < y2 else (y2, y1)
                    for j in range(max(0, math.ceil((lo - y0) / h - 0.5)), min(n, math.ceil((hi - y0) / h - 0.5))):
                        out.setdefault(j, []).append(x1 + (x2 - x1) * (y0 + (j + 0.5) * h - y1) / (y2 - y1))
                x1, y1 = x2, y2
    for v in out.values():
        v.sort()
    return out


def common(a, b):
    """두 줄의 [들어감, 나옴 …] 이 함께 덮는 길이."""
    s, i, j = 0.0, 0, 0
    while i + 1 < len(a) and j + 1 < len(b):
        lo, hi = max(a[i], b[j]), min(a[i + 1], b[j + 1])
        if hi > lo:
            s += hi - lo
        if a[i + 1] < b[j + 1]:
            i += 2
        else:
            j += 2
    return s


def box(polys):
    xs, ys = [q[0] for p in polys for q in p[0]], [q[1] for p in polys for q in p[0]]
    return min(xs), min(ys), max(xs), max(ys)


def shares(polys, b, lands, lines):
    """구역 넓이 가운데 땅마다의 몫 {번호: 0~1} 과 가로줄로 잰 넓이. lands = [(네모, 다각형들)]."""
    h = (b[3] - b[1]) / lines
    me = rows_of(polys, b[1], h, lines)
    whole = sum(v[k + 1] - v[k] for v in me.values() for k in range(0, len(v) - 1, 2))
    out = {}
    for i, (c, land) in enumerate(lands):
        if c[0] > b[2] or c[2] < b[0] or c[1] > b[3] or c[3] < b[1]:
            continue
        t = rows_of(land, b[1], h, lines)
        s = sum(common(v, t[j]) for j, v in me.items() if j in t)
        if s > 0 and whole > 0:
            out[i] = s / whole
    return out, whole * h


def edge(x, y, polys):
    """점에서 다각형 둘레까지의 가장 짧은 거리(평면)."""
    best = math.inf
    for p in polys:
        for r in p:
            for a, b in zip(r, r[1:]):
                dx, dy = b[0] - a[0], b[1] - a[1]
                t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
                best = min(best, math.hypot(a[0] + t * dx - x, a[1] + t * dy - y))
    return best


def near(y, x, items, k, within):
    """((거리 km, 이름, 번호) 가까운 k 곳, within 안에 든 것 모두). items = [(y, x, 이름)]."""
    c = math.cos(math.radians(y))
    t = [(((b - x) * c) ** 2 + (a - y) ** 2, i) for i, (a, b, _) in enumerate(items)]
    lim = (within / 110.0) ** 2
    pick = {i for d, i in heapq.nsmallest(k + 3, t)} | {i for d, i in t if d <= lim}
    got = sorted((D.km(y, x, items[i][0], items[i][1]), items[i][2], i) for i in pick)
    return got[:k], [g for g in got if g[0] <= within]


# ── 모으기 ──

def public_libraries(root, standard, files, points, places, dongs, dong_conf):
    """자리를 아는 공공도서관(읍면동 프로필과 같은 길)과 자리를 모르는 관 수 {(시도, 시): 수}. 국가도서관통계에 있는 관이면 줄에 '코드' 를 붙인다."""
    std, small = (D.read_csv(os.path.join(d, "data", n, "latest.csv.gz")) for d, n in ((standard, "lbrry"), (files, "15152519")))
    if not std or not small:
        raise ValueError("도서관 표준데이터나 작은도서관 목록을 못 읽음")
    pub, _, _ = D.libraries(std, D.read_csv(os.path.join(root, "data", "reading-rooms", "list.csv")), small, D.read_csv(os.path.join(files, "data", "15072611", "latest.csv.gz")), places, dongs, dong_conf)
    D.same_building(pub, dong_conf, standard, places, dongs)
    listed = D.load_points(points, places)[1]
    lost = {}
    for (a, b), n in D.add_public(pub, listed, places, dongs)[1].items():
        lost[D.city(a, b)] = lost.get(D.city(a, b), 0) + n
    pub.sort(key=lambda p: (dongs[p["동"]]["행정기관코드"], p["보일 이름"], p["y"], p["x"]))
    codes_of(pub, listed, dongs)
    return pub, lost


def codes_of(pub, listed, dongs):
    """국가도서관통계의 도서관코드를 붙인다: 같은 시에서 ① 같은 이름 ② 같은 주소 ③ 한쪽 이름이 다른 쪽에 든 것. 서로 하나씩만 맞을 때만."""
    left = {}
    for r in listed:
        if r["도서관코드"]:
            left.setdefault(D.city(r["시도"], r["시군구"]), {})[r["도서관코드"]] = r
    core = lambda n: n.removesuffix("도서관")  # noqa: E731
    for same in (lambda p, r: p["이름"] == r["이름"], lambda p, r: p["주소열쇠"] and p["주소열쇠"] == r["주소열쇠"],
                 lambda p, r: min(len(core(p["이름"])), len(core(r["이름"]))) > 1 and (core(p["이름"]) in r["이름"] or core(r["이름"]) in p["이름"])):
        hit, back = {}, {}
        for i, p in enumerate(pub):
            for c, r in left.get(dongs[p["동"]]["시"], {}).items():
                if not p.get("코드") and same(p, r):
                    hit.setdefault(i, []).append(c)
                    back.setdefault(c, []).append(i)
        for i, c in hit.items():
            if len(c) == 1 and len(back[c[0]]) == 1:
                pub[i]["코드"] = c[0]
                del left[dongs[pub[i]["동"]]["시"]][c[0]]


def elementary(root, standard, places):
    """({학교ID: 줄}, 사립 수, 공시 연도). 줄 = 운영 중인 초등학교. 학생 수는 같은 시·같은 이름이 하나뿐일 때만 잇는다."""
    base = os.path.join(root, "data", "schoollib")
    year = max((y for y in os.listdir(base) if y.isdigit()), default="") if os.path.isdir(base) else ""
    kids, same = {}, {}
    for r in D.read_csv(os.path.join(base, year, "초등_자료보유.csv")):
        a = (r["ADRCD_NM"].strip() + " ").split(" ", 1)
        kids.setdefault(D.city(a[0], a[1]) + (r["SCHUL_NM"].strip(),), []).append(D.num(r["PBAN_YR_ALL_STDNT_FGR"]))
    out = {}
    for r in D.rows_open(D.read_csv(os.path.join(standard, "data", "school-location", "latest.csv.gz"))):
        if r["SCHOOL_SE"] != "초등학교":
            continue
        y, x = D.num(r["LATITUDE"]), D.num(r["LONGITUDE"])
        k = D.address(r["RDNMADR"] or r["LNMADR"])[:2] + (r["SCHOOL_NM"].strip(),)
        same[k] = same.get(k, 0) + 1
        out[r["SCHOOL_ID"]] = {"이름": k[2], "설립": r["FOND_TYPE"], "본분교": r["BNHH_SE"], "지원청": r["EDC_SPORT"], "y": y, "x": x, "열쇠": k, "동": places.find(x, y) if y and x else None}
    for s in out.values():
        v = kids.get(s["열쇠"], [])
        s["학생"] = v[0] if len(v) == 1 and same[s["열쇠"]] == 1 else None
    return out, year


def by_name(name, office, schools):
    """연계정보에 줄이 없는 구역: 이름을 '…초' 로 잘라 같은 교육지원청 학교와 하나씩 맞으면 잇는다. 하나라도 못 맞추면 []."""
    parts = [p for p in re.split(r"(?<=초)", re.sub(r"(공동|광역)?(\(일방\))?통학구역.*$", "", name)) if p]
    out = []
    for p in parts:
        hit = [i for i, s in schools.items() if s["지원청"] == office and s["이름"] == p + "등학교"]
        if len(hit) != 1:
            return []
        out += hit
    return out


def kind_of(name, joint):
    """공동통학구역의 종류. 원천에 칸이 없어 이름에 적힌 말로만 가른다."""
    if not joint:
        return ""
    return next((k for k in ("일방", "광역", "제한적") if k in name), "공동")


# ── 표 만들기 ──

def build(root, standard, conf, dong_conf, dongs, places, libraries, zip_path, link_rows):
    pub, lost = libraries
    schools, year = elementary(root, standard, places)
    names = {r["시군구코드"]: r for r in D.read_csv(os.path.join(root, "data", "codes", "sigungu.csv"))}
    rows, shapes, plane = open_zip(zip_path)
    near_km, far_km = conf["가까움(km)"]
    link = {}
    for r in link_rows:
        if r["학교급구분"] == "초등학교":
            link.setdefault(r["학구ID"], {})[r["학교ID"]] = r["학교명"].strip()
    lands = []
    for d in dongs:
        g = [[[L.to_plane(q[1], q[0], plane)[:2] for q in r] for r in p] for p in d["경계"]]
        lands.append((box(g), g))
    spots = sorted([L.to_plane(p["y"], p["x"], plane) + ("관", i) for i, p in enumerate(pub)] + [L.to_plane(s["y"], s["x"], plane) + ("학교", i) for i, s in schools.items() if s["y"] and s["x"]], key=lambda t: t[:2])
    xs = [t[0] for t in spots]
    libs = [(p["y"], p["x"], p["보일 이름"]) for p in pub]
    have = {}
    for p in pub:
        c = dongs[p["동"]]["시"]
        have[c] = have.get(c, 0) + 1

    def blind(i):
        """그 동의 시에서 자리를 모르는 공공도서관: (주의 글, 거리를 비울 만큼 많은가)."""
        c = dongs[i]["시"] if i is not None else None
        n, h = lost.get(c, 0), have.get(c, 0)
        return (f"시군구 공공도서관 {n + h}관 가운데 {n}관의 자리를 몰라 실제로는 더 가까운 곳이 있을 수 있음", h / (n + h) < dong_conf["도서관"]["적어도 덮는 비율"]) if n else ("", False)

    beside, pad = {}, conf["바로 옆으로 볼 거리(km)"] * 1000   # 도서관마다 (구역까지 거리, 학구ID, 구역)
    at, zones, st = {}, [], {"도형": 0, "빈 도형": 0, "학교를 못 이은 구역": [], "이름으로 이은 구역": [], "이름과 이은 학교가 다른 구역": [], "넓이를 두 길로 재어 가장 크게 다른 비율(%)": 0.0}
    for r, rings in zip(rows, shapes):
        if r is None:
            continue
        st["도형"] += 1
        polys = polygons(rings)
        if not polys:
            st["빈 도형"] += 1
            continue
        code, joint = r["SD_CD"] + r["SGG_CD"], {"0": False, "1": True}[r["HAKGUDO_GB"]]
        if code not in names:
            raise ValueError(f"시군구 코드표에 없는 코드 {code}")
        b = box(polys)
        z = {"id": r["HAKGUDO_ID"], "이름": r["HAKGUDO_NM"], "공동": joint, "코드": code, "곳": names[code], "지원청": r["EDU_NM"], "고친 날": r["UPD_DT"], "관": [], "기준": r["BASE_DT"]}
        z["넓이"] = sum(D.poly_area(p)[0] for p in polys) / 1e6
        x, y, _ = D.point_of(polys)
        z["y"], z["x"] = L.to_degrees(x, y, plane)
        z["몫"], scan = shares(polys, b, lands, conf["가로줄 수"])
        if z["넓이"]:
            st["넓이를 두 길로 재어 가장 크게 다른 비율(%)"] = max(st["넓이를 두 길로 재어 가장 크게 다른 비율(%)"], round(abs(scan / 1e6 / z["넓이"] - 1) * 100, 2))
        for t in spots[bisect.bisect_left(xs, b[0] - pad):bisect.bisect_right(xs, b[2] + pad)]:
            if t[2] == "관" and b[1] - pad <= t[1] <= b[3] + pad:
                far = edge(t[0], t[1], polys)
                if far <= pad and (far, z["id"]) < beside.get(t[3], (math.inf, ""))[:2]:
                    beside[t[3]] = (far, z["id"], z)
            if b[0] <= t[0] <= b[2] and b[1] <= t[1] <= b[3] and any(D.in_poly(t[0], t[1], p) for p in polys):
                at.setdefault(t[2:], []).append(z)
                if t[2] == "관":
                    z["관"].append(t[3])
        got = link.get(z["id"], {})
        z["학교"], z["없는 학교"], z["이름으로"] = sorted(i for i in got if i in schools), sorted({n for i, n in got.items() if i not in schools}), False
        if not got:
            z["학교"] = by_name(z["이름"], r["EDU_CD"], schools)
            z["이름으로"] = bool(z["학교"])
            st["이름으로 이은 구역" if z["학교"] else "학교를 못 이은 구역"].append(f"{z['id']} {z['이름']}")
        elif not joint and not any(a in b or b in a for a in [z["이름"].removesuffix("통학구역")] for b in [re.sub(r"\(.*?\)", "", n).replace("초등학교", "초") for n in got.values()]):
            st["이름과 이은 학교가 다른 구역"].append(f"{z['id']} {z['이름']} ↔ {SEP.join(got.values())}")
        zones.append(z)
    zones.sort(key=lambda z: z["id"])
    if len({z["id"] for z in zones}) != len(zones):
        raise ValueError("학구ID 가 겹침")

    land = {}
    for d in dongs:
        land[d["시도"]] = land.get(d["시도"], 0) + d["면적"]
    cover = {}
    for z in zones:
        cover[z["곳"]["시도"]] = cover.get(z["곳"]["시도"], 0) + z["넓이"]
    st["구역이 덮은 땅(시도 넓이의 %)"] = {k: round(cover.get(k, 0) / v * 100, 1) for k, v in sorted(land.items())}
    hide, out = conf["학생 가림(명 미만)"], {t: [] for t in TABLES}
    d2 = lambda v: D.cell(v, 2)  # noqa: E731
    pupils = lambda s: "" if s["학생"] is None or s["학생"] < hide else str(int(s["학생"]))  # noqa: E731
    why_pupils = lambda s: "학생 수: 학교 공시와 이름을 하나로 못 이음" if s["학생"] is None else f"학생 수: {hide}명이 안 되어 가림" if s["학생"] < hide else ""  # noqa: E731
    label = lambda i, c: dongs[i]["읍면동"] if dongs[i]["시"] == c else f"{dongs[i]['시군구']} {dongs[i]['읍면동']}"  # noqa: E731
    mine = {}
    for z in zones:
        for i in z["학교"]:
            mine.setdefault(i, []).append(z)

    for z in zones:
        top = sorted(z["몫"].items(), key=lambda t: (-t[1], t[0]))
        here = top[0][0] if top else None
        note, skip = blind(here)
        c, why, warn = D.city(z["곳"]["시도"], z["곳"]["시군구"]), [], [note]
        a = near(z["y"], z["x"], libs, 1, 0)[0]
        r = {"학구ID": z["id"], "통학구역": z["이름"], "구분": "공동통학구역" if z["공동"] else "통학구역", "공동 종류": kind_of(z["이름"], z["공동"]), "시도": z["곳"]["시도"], "시군구": z["곳"]["시군구"],
             "시군구코드": z["코드"], "교육지원청": z["지원청"], "학교 수": str(len(z["학교"])), "학교": SEP.join(schools[i]["이름"] for i in z["학교"]), "학교ID": SEP.join(z["학교"]),
             "면적": D.cell(z["넓이"], 3), "대표점 위도": D.cell(z["y"], 4), "대표점 경도": D.cell(z["x"], 4), "구역 안 공공도서관 수": str(len(z["관"])), "구역 안 공공도서관": SEP.join(libs[i][2] for i in sorted(z["관"])),
             "대표점에서 가까운 공공도서관": a[0][1] if a and not skip else "", "대표점에서 거리": d2(a[0][0]) if a and not skip else "",
             "겹치는 읍면동": SEP.join(f"{label(i, c)} {v * 100:.0f}%" for i, v in top if v >= conf["겹침으로 볼 몫"]),
             "겹치는 읍면동 코드": SEP.join(f"{dongs[i]['행정기관코드']}:{v * 100:.1f}" for i, v in top if v >= conf["겹침으로 볼 몫"]),
             "읍면동 경계 밖": D.cell(max(0.0, 1 - sum(z["몫"].values())) * 100, 1), "구역 고친 날": z["고친 날"]}
        if skip:
            why.append("거리: " + note)
        if not z["학교"]:
            r["학교 수"] = ""
            why.append("학교: 연계정보에 이 구역의 줄이 없고 이름으로도 못 이음" if not z["없는 학교"] else "학교: 이은 학교가 모두 지금 학교 목록에 없음")
        elif len(z["학교"]) == 1:
            s = schools[z["학교"][0]]
            if s["y"] and s["x"]:
                q = near(s["y"], s["x"], libs, 1, 0)[0]
                r.update({} if skip or not q else {"학교에서 가까운 공공도서관": q[0][1], "학교에서 거리": d2(q[0][0])})
            r["학교 학생 수"] = "" if z["공동"] else pupils(s)
        if z["공동"]:
            why.append("학교 학생 수: 공동통학구역이라 비움(학교마다의 수는 schools.csv)")
        elif len(z["학교"]) == 1:
            why.append(why_pupils(schools[z["학교"][0]]))
        if len(z["학교"]) > 1:
            why.append("학교에서 거리: 학교가 여럿(schools.csv)")
        if z["이름으로"]:
            warn.append("연계정보에 줄이 없어 학교를 구역 이름으로 이음")
        if z["없는 학교"]:
            warn.append("연계정보에 있으나 지금 학교 목록에 없음: " + SEP.join(z["없는 학교"]))
        r["주의"], r[D.WHY] = ("; ".join(x for x in t if x) for t in (warn, why))
        out["zones.csv"].append(r)

    def place(i):
        return {k: dongs[i][k] if i is not None else "" for k in ("시도", "시군구", "시군구코드", "읍면동", "행정기관코드")}

    away, open_public = 0, {i: s for i, s in schools.items() if s["설립"] != "사립"}
    for i, s in sorted(open_public.items()):
        if s["동"] is None:
            away += 1
        note, skip = blind(s["동"])
        own, both, why = [z for z in mine.get(i, []) if not z["공동"]], [z for z in mine.get(i, []) if z["공동"]], [why_pupils(s)]
        r = {"학교ID": i, "학교": s["이름"], "설립": s["설립"], "본교·분교": s["본분교"], **place(s["동"]), "학생 수": pupils(s), "통학구역 학구ID": SEP.join(z["id"] for z in own), "공동통학구역 수": str(len(both)) if mine.get(i) else "",
             "공동통학구역 학구ID": SEP.join(z["id"] for z in both), "구역 안 공공도서관": SEP.join(sorted({libs[j][2] for z in own + both for j in z["관"]})), "주의": note}
        r["구역 안 공공도서관 수"] = str(len({j for z in own + both for j in z["관"]})) if mine.get(i) else ""
        if not mine.get(i):
            why.append("통학구역: " + ("국립이라 통학구역을 두지 않음" if s["설립"] == "국립" else "연계정보에 이 학교의 줄이 없음"))
        elif not own:
            why.append("통학구역 학구ID: 이 학교만 가는 구역이 없고 모두 공동통학구역임")
        if s["동"] is None:
            why.append("읍면동·거리: 학교 좌표가 없거나 읍면동 경계 밖")
        elif skip:
            why.append("거리: " + note)
        else:
            three, _ = near(s["y"], s["x"], libs, 3, 0)
            for n, g in enumerate(three, 1):
                r[f"가까운 공공도서관 {n}"], r[f"거리 {n}"] = g[1], d2(g[0])
            around = [g[0] for g in near(s["y"], s["x"], libs, 0, far_km)[1]]
            r[f"{near_km}km 안 공공도서관 수"], r[f"{far_km}km 안 공공도서관 수"] = str(sum(g <= near_km for g in around)), str(len(around))
        r[D.WHY] = "; ".join(x for x in why if x)
        out["schools.csv"].append(r)

    spot = [(s["y"], s["x"], s["이름"], i) for i, s in sorted(open_public.items()) if s["동"] is not None]
    pts = [t[:3] for t in spot]
    for j, p in enumerate(pub):
        d, z, why = dongs[p["동"]], at.get(("관", j), []), []
        first, around = near(p["y"], p["x"], pts, 1, far_km)
        ids = sorted({i for q in z for i in q["학교"]})
        r = {"도서관": p["보일 이름"], "도서관코드": p.get("코드", ""), **place(p["동"]), "든 통학구역 학구ID": SEP.join(sorted(q["id"] for q in z)), "든 통학구역": SEP.join(q["이름"] for q in sorted(z, key=lambda q: q["id"])),
             "든 통학구역 구분": SEP.join("공동통학구역" if q["공동"] else "통학구역" for q in sorted(z, key=lambda q: q["id"])), "든 통학구역 학교": SEP.join(schools[i]["이름"] for i in ids),
             "가까운 초등학교": first[0][1] if first else "", "가까운 초등학교 거리": d2(first[0][0]) if first else ""}
        for lim in (near_km, far_km):
            got = [g for g in around if g[0] <= lim]
            r[f"{lim}km 안 초등학교 수"], r[f"{lim}km 안 초등학교"] = str(len(got)), SEP.join(f"{g[1]} {g[0]:.2f}" for g in got)
            v = [schools[spot[g[2]][3]]["학생"] for g in got]
            r[f"{lim}km 안 초등학교 학생 수"] = "" if None in v or 0 < sum(v) < hide else str(int(sum(v)))
            if None in v or 0 < sum(v) < hide:
                why.append(f"{lim}km 안 학생 수: 학생 수를 못 이은 학교가 있거나 {hide}명이 안 됨")
        if not z:
            why.append("든 통학구역: 어느 구역도 그려지지 않은 땅에 있음")
            if j in beside:
                far, _, q = beside[j]
                r.update({"바로 옆 통학구역 학구ID": q["id"], "바로 옆 통학구역": q["이름"], "바로 옆 통학구역 거리": d2(far / 1000), "바로 옆 통학구역 학교": SEP.join(schools[i]["이름"] for i in q["학교"])})
        if not r["도서관코드"]:
            why.append("도서관코드: 국가도서관통계 목록과 이름을 못 이음")
        r[D.WHY] = "; ".join(why)
        out["libraries.csv"].append(r)

    inside = [i for i in open_public if at.get(("학교", i))]
    st.update({
        "구역": {"통학구역": sum(not z["공동"] for z in zones), "공동통학구역": sum(z["공동"] for z in zones)}, "공동 종류": {k: sum(kind_of(z["이름"], z["공동"]) == k for z in zones) for k in ("공동", "일방", "광역", "제한적")},
        "운영 중인 초등학교": {k: sum(s["설립"] == k for s in schools.values()) for k in ("공립", "국립", "사립")}, "통학구역에 이은 공립": sum(1 for i, s in schools.items() if s["설립"] == "공립" and i in mine),
        "이 학교만 가는 구역이 없는 공립": sum(1 for i, s in schools.items() if s["설립"] == "공립" and i in mine and all(z["공동"] for z in mine[i])), "연계정보에 없는 공립": sorted(f"{s['열쇠'][1]} {s['이름']}" for i, s in schools.items() if s["설립"] == "공립" and i not in mine),
        "학교 자리가 제 구역 안": {"맞음": sum(any(z in mine.get(i, []) for z in at[("학교", i)]) for i in inside), "다른 구역 안": sorted(f"{schools[i]['열쇠'][1]} {schools[i]['이름']}" for i in inside if mine.get(i) and not any(z in mine[i] for z in at[("학교", i)])), "어느 구역에도 없음": len(open_public) - len(inside)},
        "두 구역에 함께 든 점": sum(len(v) > 1 for v in at.values()), "학생 공시 연도": year, "학생 수를 이은 국공립": sum(s["학생"] is not None for s in open_public.values()), "이은 학생 수의 합": int(sum(s["학생"] or 0 for s in open_public.values())),
        "공공도서관": len(pub), "어느 구역에도 들지 않은 공공도서관": sum(("관", j) not in at for j in range(len(pub))), "자리를 모르는 공공도서관": sum(lost.values())})
    least = conf["적어도"]
    if len(zones) < least["구역"] or len(st["학교를 못 이은 구역"]) > least["학교를 못 이은 구역의 비율(이하)"] * len(zones):
        raise ValueError(f"구역 {len(zones)}, 학교를 못 이은 구역 {len(st['학교를 못 이은 구역'])}: 정의의 문턱 밖")
    base = max(z["기준"] for z in zones)
    return out, {"통학구역": base, "연계": max(r["데이터기준일자"] for r in link_rows), "학생": f"{year}년 공시"}, st


# ── 받기 ──

def get(url, timeout=60):
    if not url.startswith("https://"):
        raise ValueError("https 가 아닌 주소")
    for i in range(3):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as f:
                return f.read()
        except OSError:
            if i == 2:
                raise


def link_meta(conf):
    """edu-data 의 학교학구도연계정보 meta(줄 수·지문·표 주소)."""
    return json.loads(get(conf["연계정보"]["meta 주소"]))


def read_link(b):
    return list(csv.DictReader(io.StringIO(gzip.decompress(b).decode("utf-8-sig"))))


def fetch_link(m, conf):
    url = m["표"][0]["파일"]
    if not url.startswith(conf["연계정보"]["표 주소 앞"]):
        raise ValueError("연계정보 표 주소가 정의와 다름")
    rows = read_link(get(url))
    if len(rows) != m["건수"]:
        raise ValueError("연계정보 줄 수가 meta 와 다름")
    return rows


def fetch_zip(m, dest):
    """비공개 Release(files-날짜 모두)에서 이름·크기·지문이 같은 원본을 받는다."""
    import file_bulk as F   # 받을 때만
    return F.Originals()(m["원본"].split("첨부 ")[-1], m["크기"], m["지문"], dest)


def prints(root, standard, geo, files_meta, link_print, pub, conf):
    """입력 지문: 하나라도 달라지면 원본을 받아 다시 만든다. 도서관 자리는 다 합친 한 값만 남는다."""
    h = lambda x: hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]  # noqa: E731
    base = os.path.join(root, "data", "schoollib")
    kids = sorted(os.path.join(base, y, "초등_자료보유.csv") for y in (os.listdir(base) if os.path.isdir(base) else []) if y.isdigit())
    seat = [[r[k] for k in ("SCHOOL_ID", "SCHOOL_NM", "FOND_TYPE", "BNHH_SE", "OPER_STTUS", "LATITUDE", "LONGITUDE", "RDNMADR", "EDC_SPORT")] for r in D.read_csv(os.path.join(standard, "data", "school-location", "latest.csv.gz")) if r["SCHOOL_SE"] == "초등학교"]
    return {"통학구역 원본": files_meta.get("지문", ""), "연계정보": link_print, "공공도서관": h(pub), "학교": h(sorted(seat)), "학생 수": D.sha(kids[-1])[:16] if kids else "", "경계": D.sha(geo)[:16], "정의": h(conf), "셈하는 법": VER}


def run(geo, standard, files, root=ROOT, conf=None, dong_conf=None, today=None, log=print, points=None, zip_path=None, link_path=None, force=False):
    conf = conf or D.read_json(os.path.join(root, CONF))
    dong_conf = dong_conf or D.read_json(os.path.join(root, "catalog", "dong_profile.json"))
    d = os.path.join(root, OUT)
    old = D.read_json(os.path.join(d, "meta.json"))

    def stop(why):
        log(f"::warning::통학구역 표를 쓰지 않음(앞선 표를 그대로 둠): {why}")
        return {}

    if not geo or not os.path.exists(geo) or D.sha(geo) != dong_conf["경계"]["sha256"]:
        return stop("행정동 경계 파일이 없거나 정의의 sha256 과 다름")
    if not points or not os.path.exists(os.path.join(points, "public.csv.gz")):   # 자리를 아는 관이 날마다 달라져 '가장 가까운 곳'이 뒤집히지 않게
        return stop("주소로 찾은 도서관 자리(비공개)를 되돌리지 못함")
    fm = D.read_json(os.path.join(files, "data", conf["통학구역"]["번호"], "meta.json"))
    if not str(fm.get("상태", "")).startswith("성공") and not zip_path:
        return stop("culture-files 에 통학구역 원본의 기록이 없음")
    try:
        lm = {"원본 sha256": D.sha(link_path)} if link_path else link_meta(conf)
    except (OSError, ValueError) as e:
        lm = {}
        log(f"::warning::연계정보 meta 를 못 읽음: {type(e).__name__}")
    was = old.get("입력 지문") or {}
    link_print = str(lm.get("원본 sha256") or "")[:16] or was.get("연계정보", "")
    try:
        dongs = D.load_dongs(geo, D.read_csv(os.path.join(root, "data", "codes", "sigungu.csv")), dong_conf)
        places = D.Places(dongs)
        pub, lost = libs = public_libraries(root, standard, files, points, places, dongs, dong_conf)
        seen = [[p["보일 이름"], p["y"], p["x"], p.get("코드", "")] for p in pub] + [[*k, n] for k, n in sorted(lost.items())]
        now = prints(root, standard, geo, fm, link_print, seen, conf)
        if now == was and not force and all(os.path.exists(os.path.join(d, t)) for t in (*TABLES, "columns.csv")):
            log("통학구역: 원본·학교·도서관이 그대로라 받지 않음")
            return old
        log("통학구역: 다시 만듦(바뀐 것: " + ", ".join(k for k in now if now[k] != was.get(k)) + ")")
        with tempfile.TemporaryDirectory() as t:
            if link_path:
                with open(link_path, "rb") as f:
                    rows = read_link(f.read())
            elif lm:
                rows = fetch_link(lm, conf)
            else:
                return stop("연계정보를 못 받음")
            out, base, st = build(root, standard, conf, dong_conf, dongs, places, libs, zip_path or fetch_zip(fm, os.path.join(t, "zone.zip")), rows)
    except Exception as e:  # noqa: BLE001  받기·풀기·셈 어디서 틀어져도 앞선 표를 지킨다(뒤 단계도 이어지게)
        return stop(f"{type(e).__name__} {str(e)[:200]}")
    base["도서관"] = f"수집 {D.read_json(os.path.join(standard, 'data', 'lbrry', 'meta.json')).get('수집일', '')}(관마다 기준일이 다름)"
    base["학교"] = f"수집 {D.read_json(os.path.join(standard, 'data', 'school-location', 'meta.json')).get('수집일', '')}"
    base["읍면동"] = dong_conf["경계"]["기준일"]
    os.makedirs(d, exist_ok=True)
    desc, size = [], {}
    for t in TABLES:
        cols = conf["표"][t]["칸"]
        head = [f"{c['이름']}({c['단위']})" if c.get("단위") else c["이름"] for c in cols]
        extra = {k for r in out[t] for k in r} - {c["이름"] for c in cols}
        if extra:
            return stop(f"정의에 없는 칸 {sorted(extra)}")
        rows = [{h: r.get(c["이름"], "") for h, c in zip(head, cols)} for r in out[t]]
        for h, c in zip(head, cols):
            v = [r[h] for r in rows]
            full = [x for x in v if x != ""]
            nums = [float(x) for x in full] if c.get("단위") and not c.get("글") else []
            src = conf["원천"][c["원천"]]
            desc.append({"표": t, "칸": h, "분류": conf["표"][t]["분류"], "단위": c.get("단위", ""), "뜻": c["뜻"], "셈": c.get("셈", "원천의 값 그대로"), "기준일": base[src["기준"]], "원천": src["원천"], "원천 주소": src["주소"], "이용조건": src["이용조건"],
                         "값 있는 곳 수": len(full), "빈칸 수": len(v) - len(full), "0인 곳 수": sum(x == 0 for x in nums) if nums else "", "가운데값": D.cell(statistics.median(nums), 2) if nums else "",
                         "부천 값 있는 곳 수": sum(1 for r, x in zip(rows, v) if x != "" and r["시군구"].startswith("부천시")), "주의": c.get("주의", "")})
        U.write_csv(os.path.join(d, t), rows, head)
        size[t] = len(rows)
    U.write_csv(os.path.join(d, "columns.csv"), desc, ["표"] + D.COLS)
    size["columns.csv"] = len(desc)
    new = {n: {"줄": k, "지문": D.sha(os.path.join(d, n))[:16]} for n, k in size.items()}
    made = today or dt.date.today().isoformat()
    if {k: v["지문"] for k, v in (old.get("파일") or {}).items()} == {k: v["지문"] for k, v in new.items()} and not today:
        made = old.get("수집일") or made   # 표가 그대로면 날짜도 그대로
    b = dong_conf["경계"]
    meta = {
        "자료": "초등학교 통학구역과 공공도서관(구역·학교·도서관마다)", "세분화 칸": "도서관·독서", "원천": conf["원천"]["통학구역"]["주소"],
        "원천 모두": ", ".join(dict.fromkeys(x["원천"] for x in conf["원천"].values())) + "(칸마다 columns.csv)", "정의": CONF.replace(os.sep, "/"),
        "만든 방법": "collectors/school_zones.py. 통학구역 경계에 도서관·학교 자리와 행정동 경계를 놓고, 학교는 학교학구도연계정보의 번호로 이음. 경계는 저장하지 않음",
        "수집일": made, "기준일": f"통학구역 {base['통학구역']}, 학교 연계 {base['연계']}, 학생 수 {base['학생']}, 행정동 {base['읍면동']}(칸마다 columns.csv)",
        "이용조건": "출처 표시. 원천은 모두 이용허락범위 제한 없음·공공누리 제1유형·출처표시 후 이용이고, 행정동 경계 가공물은 CC BY 4.0. 가공한 표임을 함께 적는다",
        "경계": {k: b[k] for k in ("판", "기준일", "주소", "원천", "이용조건", "출처 표기")}, "원본": {"기록": f"culture-files data/{conf['통학구역']['번호']}/meta.json", "칸": conf["통학구역"]["원본 칸"]},
        "상태": "일부" if st["학교를 못 이은 구역"] else "성공", "건수": size["zones.csv"], "시군구 수": len({r["시군구코드"] for r in out["zones.csv"]}), "파일": new, "입력 지문": now, "셈": st, "용어": conf["용어"], "기다리는 칸": conf["기다리는 칸"], "읽는 법": conf["읽는 법"]}
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log("통학구역: " + " · ".join(f"{k} {v}줄" for k, v in size.items()))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--geo", required=True, help="행정동 경계 geojson(catalog/dong_profile.json 의 주소에서 받은 것)")
    ap.add_argument("--standard", default=os.path.join(ROOT, "..", "culture-standard"))
    ap.add_argument("--files", default=os.path.join(ROOT, "..", "culture-files"))
    ap.add_argument("--points", default="", help="비공개에서 되돌린 도서관 자리 폴더(data/library_points)")
    ap.add_argument("--zip", default="", help="통학구역 원본 묶음(없으면 비공개 Release 에서 받음)")
    ap.add_argument("--link", default="", help="학교학구도연계정보 csv.gz(없으면 공개 저장소 edu-data 에서 받음)")
    ap.add_argument("--force", action="store_true", help="입력이 그대로여도 다시 만든다")
    a = ap.parse_args()
    run(a.geo, a.standard, a.files, points=a.points, zip_path=a.zip or None, link_path=a.link or None, force=a.force)
