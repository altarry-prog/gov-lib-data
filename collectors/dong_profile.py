"""읍면동 프로필(2026-12-26): 행정동마다 한 줄. 도서관에서 먼 동네, 거기 사는 사람, 견줄 만한 다른 동네.

  python3 collectors/dong_profile.py --geo <행정동 경계 geojson> --standard ../culture-standard --files ../culture-files [--points <비공개 도서관 자리 폴더>]

정의는 catalog/dong_profile.json 하나에서 정한다(칸 이름·뜻·문턱·이름이 바뀐 동·닮은 동 칸). 망 요청은 하지 않는다.
경계 파일은 워크플로가 /tmp 에 받아 길로 넘긴다. 정의에 적은 sha256 과 다르면 쓰지 않고 앞선 표를 지킨다. 경계는 저장하지 않고 대표점·넓이만 남긴다.
결과(data/dong_profile/):
- profile.csv : 읍면동 한 줄. 줄은 경계 파일의 지금 읍면동(행정안전부 10자리 행정기관코드), 통계청(SGIS) 8자리 코드를 함께 적는다
- peers.csv   : 읍면동마다 가장 닮은 열 곳(읍은 읍, 면은 면, 동은 동끼리)
- columns.csv : profile.csv 칸마다 뜻·셈·단위·기준일·원천·값 있는 곳 수·주의
- meta.json   : 원천·기준일·이용조건·맞대 본 결과
읍면동 나이대 주민등록 인구(data/population_dong, collectors/population.py --dong)가 있으면 나이 칸을 더하고 닮은 동도 나이로 잰다. 없으면 그 칸 없이 앞서처럼.
좌표를 모르는 도서관은 collectors/library_points.py 가 주소로 찾아 비공개에 둔 자리를 --points 로 읽어 놓는다. 자리·주소는 결과에 적지 않고 셈과 거리만 쓴다.
빈칸은 0 이 아니라 모르는 값이고, 까닭은 '빈칸 까닭' 칸에 적는다. 공공도서관 말고는 시설 이름을 적지 않는다.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import heapq
import html
import json
import math
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unify as U  # noqa: E402  시도 이름 맞추기, 쓰기

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "dong_profile")
KEYS = ["시도", "시군구", "읍면동", "구분", "행정기관코드", "SGIS코드", "시군구코드"]
WHY = "빈칸 까닭"
PEER = ["행정기관코드", "시군구", "읍면동", "차례", "닮은 코드", "닮은 시도", "닮은 시군구", "닮은 읍면동", "거리", "견준 칸 수"]
COLS = ["칸", "분류", "단위", "뜻", "셈", "기준일", "원천", "원천 주소", "이용조건", "값 있는 곳 수", "빈칸 수", "0인 곳 수", "가운데값", "부천 값 있는 곳 수", "주의"]
CELL = 20   # 1도를 20칸으로 나눈 바둑판(0.05도)으로 경계를 찾는다


def num(x):
    try:
        v = float(str(x).replace(",", "").strip())
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def read_csv(p):
    if not os.path.exists(p):
        return []
    with (gzip.open if p.endswith(".gz") else open)(p, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_json(p):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ── 이름 ──

def dong_name(x):
    """'상일제1동'='상일1동', '종로1.2.3.4가동'='종로1·2·3·4가동'."""
    return re.sub(r"(?<=[가-힣])제(?=\d)", "", re.sub(r"[.,ㆍ·\s]+", "·", (x or "").strip()))


OLD_INCHEON = {"중구", "동구", "서구", "제물포구", "영종구", "서해구", "검단구"}


def city(sido, sgg):
    """이름을 이을 때 쓰는 (시도, 시 단위). 일반구는 시로, 2026년에 다시 나눈 인천의 구들은 한 묶음으로, 합친 시도는 지금 이름으로."""
    sd = U.norm_sido(sido)
    sd = U.MERGED.get(sd, sd)
    sg = re.sub(r"\s+", " ", (sgg or "").strip())
    m = re.match(r"(\S+?시)\s?\S+구$", sg)
    sg = m.group(1) if m else sg
    if sd == "세종특별자치시":
        sg = sd
    if sd == "인천광역시" and sg in OLD_INCHEON:
        sg = "인천 원도심·서구"
    if (sd, sg) == ("경상북도", "군위군"):
        sd = "대구광역시"
    return sd, sg


PREFIX = re.compile(r"^(서울특별시|인천광역시|부산광역시|대구광역시|대전광역시|울산광역시|광주광역시|경기도|강원특별자치도|강원도|충청북도|충청남도|전북특별자치도|전라북도|경상북도|경상남도"
                    r"|제주특별자치도|전남광주통합특별시|전라남도|세종특별자치시|교육청|시립|구립|군립|공립|립)+")


def lib_name(n):
    return PREFIX.sub("", re.sub(r"\(.*?\)|\s|[·\-]", "", n or ""))


def address(a):
    """주소 → (시도, 시 단위, 읍·면 또는 '')."""
    w = re.sub(r"\s+", " ", (a or "").strip()).split(" ")
    if len(w) < 2:
        return "", "", ""
    town = next((x for x in w[1:4] if re.fullmatch(r"[가-힣0-9]+[읍면]", x)), "")
    return city(w[0], w[1]) + (town,)


def road_address(a):
    """주소 → '시도 시군구 … 길이름 번호'(괄호·층·건물 이름을 뺌). 번호까지 없으면 ''."""
    a = re.sub(r"\(.*?\)|\[.*?\]", " ", html.unescape(a or ""))
    a = re.sub(r"\s+", " ", a).strip()
    m = re.match(r"(.+?\s\S*?(?:로|길))\s?(지하)?\s?(\d+(?:-\d+)?)(?![\d-]*(?!번지)[가-힣])", a)
    if not m:   # 길이름이 없는 땅 번호 주소
        m = re.match(r"(.+?\s\S*[동리가])\s(산)?\s?(\d+(?:-\d+)?)(?![\d-]*(?!번지)[가-힣])", a)
    return f"{m[1]} {m[2] or ''}{m[3]}" if m and len(m[1].split()) >= 3 or m and m[1].startswith("세종") else ""


def addr_key(a):
    """같은 주소면 같은 열쇠: 시도 옛 이름·일반구·읍면을 가리지 않는다. 번호가 없으면 ''."""
    r = road_address(a)
    if not r:
        return ""
    w, c = r.split(" "), city(*r.split(" ")[:2])
    rest = [x for x in w[1 if c[0] == "세종특별자치시" else 2:] if not re.fullmatch(r"[가-힣0-9]+[읍면]|[가-힣]+구", x)]
    if c[1] == "인천 원도심·서구":   # 한 묶음으로 다루는 옛 구들은 같은 길이름이 따로 있을 수 있다
        rest.insert(0, w[1])
    return " ".join(c) + "|" + "".join(x for x in rest if x != "세종특별자치시")


# ── 땅 ──

def km(la, lo, lb, mo):
    p = math.pi / 180
    h = math.sin((lb - la) * p / 2) ** 2 + math.cos(la * p) * math.cos(lb * p) * math.sin((mo - lo) * p / 2) ** 2
    return 12742.0176 * math.asin(min(1.0, math.sqrt(h)))


def in_ring(x, y, ring):
    c = False
    x1, y1 = ring[-1][0], ring[-1][1]
    for q in ring:
        x2, y2 = q[0], q[1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
        x1, y1 = x2, y2
    return c


def in_poly(x, y, poly):
    return in_ring(x, y, poly[0]) and not any(in_ring(x, y, h) for h in poly[1:])


def ring_area(r):
    """(도² 넓이, 무게중심 x, y). 첫 점을 뺀 값으로 셈해 자릿수를 잃지 않는다."""
    x0, y0, a, cx, cy = r[0][0], r[0][1], 0.0, 0.0, 0.0
    for i, q in enumerate(r):
        w = r[(i + 1) % len(r)]
        ax, ay, bx, by = q[0] - x0, q[1] - y0, w[0] - x0, w[1] - y0
        c = ax * by - bx * ay
        a, cx, cy = a + c, cx + (ax + bx) * c, cy + (ay + by) * c
    return (abs(a / 2), x0 + cx / (3 * a), y0 + cy / (3 * a)) if a else (0.0, x0, y0)


def poly_area(poly):
    a, x, y = ring_area(poly[0])
    sx, sy, s = a * x, a * y, a
    for h in poly[1:]:
        b, u, v = ring_area(h)
        s, sx, sy = s - b, sx - b * u, sy - b * v
    return (s, sx / s, sy / s) if s > 0 else (a, x, y)


def point_of(polys):
    """대표점(경도, 위도): 가장 큰 땅덩이의 무게중심. 경계 밖이면 같은 위도에서 경계 안이 가장 넓은 곳의 가운데."""
    poly = max(polys, key=lambda p: poly_area(p)[0])
    _, x, y = poly_area(poly)
    if in_poly(x, y, poly):
        return x, y, False
    cut = []
    for r in poly:
        for i, q in enumerate(r):
            w = r[(i + 1) % len(r)]
            if (q[1] > y) != (w[1] > y):
                cut.append((w[0] - q[0]) * (y - q[1]) / (w[1] - q[1]) + q[0])
    cut.sort()
    wide = max(zip(cut[::2], cut[1::2]), key=lambda c: c[1] - c[0])
    return sum(wide) / 2, y, True


def km2(polys):
    """경계 넓이(㎢). 그 위도에서 1도의 길이로 바꾼다."""
    s = 0.0
    for p in polys:
        a, _, y = poly_area(p)
        r = math.radians(y)
        s += a * (111.13295 - 0.55982 * math.cos(2 * r)) * (111.41284 * math.cos(r) - 0.0935 * math.cos(3 * r))
    return s


class Places:
    """좌표 → 읍면동 번호."""

    def __init__(self, dongs):
        self.grid = {}
        for i, d in enumerate(dongs):
            for poly in d["경계"]:
                xs, ys = [q[0] for q in poly[0]], [q[1] for q in poly[0]]
                box = (min(xs), min(ys), max(xs), max(ys))
                for a in range(math.floor(box[0] * CELL), math.floor(box[2] * CELL) + 1):
                    for b in range(math.floor(box[1] * CELL), math.floor(box[3] * CELL) + 1):
                        self.grid.setdefault((a, b), []).append((i, box, poly))

    def find(self, x, y):
        for i, b, poly in self.grid.get((math.floor(x * CELL), math.floor(y * CELL)), ()):
            if b[0] <= x <= b[2] and b[1] <= y <= b[3] and in_poly(x, y, poly):
                return i
        return None


def load_dongs(path, codes, conf):
    """경계 파일 → 읍면동 목록(행정기관코드 차례). 시군구 이름은 우리 코드표의 것."""
    names = {r["시군구코드"]: r for r in codes}
    ca, cb = conf["경계"]["코드 칸"]["행정기관코드"], conf["경계"]["코드 칸"]["SGIS코드"]
    with open(path, encoding="utf-8") as f:
        feats = json.load(f)["features"]
    out = []
    for f in feats:
        p, g = f["properties"], f["geometry"]
        c = names.get(p[ca][:5])
        if c is None:
            raise ValueError(f"시군구 코드표에 없는 코드 {p[ca]} {p['adm_nm']}")
        name = p["adm_nm"].split()[-1]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        x, y, moved = point_of(polys)
        out.append({"시도": c["시도"], "시군구": c["시군구"], "읍면동": name, "구분": name[-1] if name[-1] in "읍면" else "동", "행정기관코드": p[ca], "SGIS코드": p[cb],
                    "시군구코드": c["시군구코드"], "경계": polys, "x": x, "y": y, "옮김": moved, "면적": km2(polys),
                    "시": city(c["시도"], c["시군구"]), "이름": dong_name(name)})
    out.sort(key=lambda d: d["행정기관코드"])
    if len({d["행정기관코드"] for d in out}) != len(out):
        raise ValueError("행정기관코드가 겹침")
    return out


# ── 사람 ──

def population(root, conf):
    """해마다 {(시도, 시, 읍면동): 줄}. 이름만 바뀐 동은 지금 이름으로."""
    d = os.path.join(root, "data", "sgis")
    new = {(a, b, dong_name(x)): dong_name(y) for a, b, x, y in conf["이름만 바뀐 동"]["목록"]}
    out = {}
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        m = re.fullmatch(r"emd_(\d{4})\.csv", f)
        if not m:
            continue
        got = {}
        for r in read_csv(os.path.join(d, f)):
            a, b = city(r["시도"], r["시군구"] or r["시도"])
            n = dong_name(r["행정구역명"])
            k = (a, b, new.get((a, b, n), n))
            if k in got:
                raise ValueError(f"SGIS {m.group(1)} 이름이 겹침: {k}")
            got[k] = r
        out[int(m.group(1))] = got
    return out


def growth(pop, last, conf):
    """다섯 해 사이 증감률. (값 {열쇠: %}, 비운 까닭 {열쇠: 글}). 시 안 동 이름이 달라진 해에 많이 뛴 동은 비운다."""
    gap, cut = conf["인구"]["과거 간격(년)"], conf["인구"]["경계 바뀐 해 문턱(%)"] / 100
    years = list(range(last - gap, last + 1))
    if any(y not in pop for y in years):
        return {}, {}
    names = {y: {} for y in years}
    for y in years:
        for k in pop[y]:
            names[y].setdefault(k[:2], set()).add(k[2])
    out, why = {}, {}
    for k in pop[last]:
        v = [num(pop[y][k]["인구"]) if k in pop[y] else None for y in years]
        if any(not x for x in v):
            why[k] = f"{years[0]}년부터 이어지는 같은 이름이 없음"
        elif any(names[y].get(k[:2]) != names[y + 1].get(k[:2]) and abs(b / a - 1) > cut for y, a, b in zip(years, v, v[1:])):
            why[k] = "시군구 안 동이 나뉘거나 합쳐진 해에 크게 바뀜(경계 탓일 수 있음)"
        else:
            out[k] = (v[-1] / v[0] - 1) * 100
    return out, why


def ages(root):
    """행정안전부 읍면동 나이대 인구: ({행정기관코드: 줄}, 기준연월). 다 맞춘 표(상태 성공)만 쓴다. 없으면 ({}, '')."""
    d = os.path.join(root, "data", "population_dong")
    m = read_json(os.path.join(d, "meta.json"))
    rows = read_csv(os.path.join(d, "by_dong.csv")) if m.get("상태") == "성공" else []
    return {r["행정기관코드"]: r for r in rows}, str(m.get("기준연월") or "") if rows else ""


def with_ages(conf, on):
    """나이대 인구가 있을 때·없을 때의 정의. 없으면 나이 칸을 빼고 닮은 동도 앞서의 칸으로."""
    need = "나이대 인구가 있을 때만"
    c = {**conf, "칸": [x for x in conf["칸"] if on or not x.get(need)]}
    if on:
        c["닮은 동"] = {**conf["닮은 동"], **conf["닮은 동"].get("나이대 인구가 있을 때", {})}
    gone = "나이대 인구가 오면 뺌"
    c["기다리는 칸"] = [{k: v for k, v in x.items() if k != gone} for x in conf["기다리는 칸"] if not (on and x.get(gone))]
    return c


def name_forms(x):
    """같은 코드끼리만 맞대 보는 이름 꼴. 가운뎃점이 있고 없고, '홍제1동' ↔ '홍제제1동' 처럼 '제' 가 하나 더 있고 없고를 같게 본다."""
    b = re.sub(r"[.,ㆍ·\s]+", "", x or "")
    return {b, re.sub(r"(?<=[가-힣])제(?=\d)", "", b)}


def add_parts(dongs, table, conf):
    """경계에는 없고 주민등록 인구에만 줄이 있는 곳을 딸린 읍면동에 잇는다: {읍면동 코드: [코드]}.
    출장소가 맡은 마을의 사람은 읍면 줄에서 빠져 있어(순천 해룡면 3,955명, 신대출장소 32,741명) 더하지 않으면 읍면이 크게 적게 나온다.
    ① 이름 앞이 그 읍면이면 그 읍면 ② 아니면 앞 7자리가 같은 읍면이 하나일 때 그 읍면 ③ 둘 다 아니면 정의의 목록(근거와 함께)."""
    known = {d["행정기관코드"]: d for d in dongs}
    hand = {c: x["읍면동 코드"] for x in conf["주민등록 인구에서 합칠 곳"]["목록"] for c in x["코드"]}
    towns = [d for d in dongs if d["구분"] != "동"]
    out = {}
    for c, r in sorted(table.items()):
        if c in known:
            continue
        up = hand.get(c)
        if not up and r["읍면동"].endswith("출장소"):
            near = [d for d in towns if d["행정기관코드"][:5] == c[:5]]
            hit = [d for d in near if r["읍면동"].startswith(d["읍면동"])] or [d for d in near if d["행정기관코드"][:7] == c[:7]]
            up = hit[0]["행정기관코드"] if len(hit) == 1 else None
        if up in known:
            out.setdefault(up, []).append(c)
    return out


def add_ages(dongs, val, why, table, conf):
    """10자리 코드로 잇고 이름을 맞대 본다. 셈을 돌려준다."""
    parts, used = add_parts(dongs, table, conf), set()
    split = {x["읍면동 코드"] for x in conf["주민등록 인구에서 합칠 곳"]["목록"] if x.get("나뉜 동")}   # 스스로의 줄이 없어진 동
    new = {(a, b, dong_name(x)): dong_name(y) for a, b, x, y in conf["이름만 바뀐 동"]["목록"]}
    young, old = ["0~9세", "10~19세"], ["60~69세", "70~79세", "80~89세", "90~99세", "100세 이상"]
    none, other = [], []
    for i, d in enumerate(dongs):
        code = d["행정기관코드"]
        r = table.get(code)
        if r is None and code in split and parts.get(code):
            r = {**table[parts[code][0]], "읍면동": d["읍면동"]}
        elif r is not None:
            parts.setdefault(code, []).insert(0, code)
        if r is None:
            why[i].append("주민등록 인구: 자료에 코드가 없음(사람이 살지 않는 면이거나 그사이 코드가 바뀜)")
            none.append(f"{d['시군구']} {d['읍면동']}")
            continue
        n = dong_name(r["읍면동"])
        if new.get(d["시"] + (n,), n) != d["이름"] and not name_forms(r["읍면동"]) & name_forms(d["읍면동"]):
            why[i].append(f"주민등록 인구: 같은 코드의 이름이 다름({r['읍면동']})")
            other.append(f"{d['시군구']} {d['읍면동']}≠{r['읍면동']}")
            continue
        used.update(parts[code])
        r = {k: sum(num(table[c][k]) for c in parts[code]) for k in ["총인구", *young, *old]}
        t = r["총인구"]
        got = {"0~9세": num(r[young[0]]), "10~19세": num(r[young[1]]), "60세 이상": sum(num(r[k]) for k in old), "70세 이상": sum(num(r[k]) for k in old[1:])}
        val[i].update({"주민등록 인구": t, **got, **{f"{k} 비율": v / t * 100 if t else None for k, v in got.items()}})
    left = sorted(set(table) - used)
    return {"표": len(table), "이은 인구": int(sum(num(table[c]["총인구"]) for c in used)), "표의 인구": int(sum(num(x["총인구"]) for x in table.values())),
            "읍면동에 더한 줄": len(used) - sum(d["행정기관코드"] in used for d in dongs), "이은 곳": len(dongs) - len(none) - len(other), "코드가 없는 곳": none, "이름이 다른 곳": other, "잇지 못한 줄": [f"{table[c]['시군구']} {table[c]['읍면동']} {c}" for c in left]}


# ── 도서관 ──

def libraries(rows, extra, small_rows, stat_rows, places, dongs, conf):
    """표준데이터·열람실 줄 → (공공도서관 목록, 공립 작은도서관 목록, 셈). 좌표 있는 줄만, 같은 관은 하나로."""
    c = conf["도서관"]
    as_small, drop = re.compile(c["작은도서관으로 볼 이름"]), re.compile(c["뺄 이름"])
    registered = {address(r["주소"])[:2] + (lib_name(r["도서관명"]),) for r in small_rows}
    in_stat = {}
    for r in stat_rows:   # 국가도서관통계에 공공도서관으로 든 이름은 작은도서관 목록에 같은 이름이 있어도 공공도서관으로 둔다
        in_stat.setdefault(city(r["행정구역"], r["시군구"] or r["행정구역"]), []).append(lib_name(r["도서관명"]))
    pub, small, st = [], [], {"좌표 없는 공공도서관 줄": 0, "겹쳐 뺀 줄": 0, "작은도서관으로 옮긴 줄": 0, "스마트·이동도서관이라 뺀 줄": 0, "경계 밖 좌표": 0, "열람실 자료에서 더한 관": 0}

    def twin(have, n, y, x, addr, who):
        for h in have:
            if addr and addr == h["주소"] and who != h["기관"]:   # 시와 교육청·시도가 같은 관을 저마다 올린 줄
                return True
            if abs(h["y"] - y) > 0.02:
                continue
            d = km(y, x, h["y"], h["x"])
            a, b = sorted((n, h["이름"]), key=len)
            if (a == b and d <= c["같은 이름 거리(km)"]) or (d <= c["같은 자리 거리(km)"] and len(a) > 3 and a.removesuffix("도서관") in b):
                return True
        return False

    order = sorted(rows, key=lambda r: (r["LBRRY_NM"], r["RDNMADR"], r["LATITUDE"]))
    for r in sorted(order, key=lambda r: r["REFERENCE_DATE"], reverse=True):
        kind = r["LBRRY_SE"]
        if kind not in c["공공 유형"] + c["작은 유형"]:
            continue
        if drop.search(r["LBRRY_NM"]):
            st["스마트·이동도서관이라 뺀 줄"] += 1
            continue
        y, x = num(r["LATITUDE"]), num(r["LONGITUDE"])
        if y is None or x is None:
            st["좌표 없는 공공도서관 줄"] += kind in c["공공 유형"]
            continue
        i = places.find(x, y)
        if i is None:
            st["경계 밖 좌표"] += 1
            continue
        n = lib_name(r["LBRRY_NM"])
        tiny = kind in c["작은 유형"]
        if not tiny and (as_small.search(re.sub(r"\(.*?\)", "", r["LBRRY_NM"])) or (dongs[i]["시"] + (n,) in registered and not any(n in s for s in in_stat.get(dongs[i]["시"], ())))):
            tiny = True
            st["작은도서관으로 옮긴 줄"] += 1
        have = small if tiny else pub
        addr = re.sub(r"\(.*?\)|\s", "", r["RDNMADR"])
        if twin(have, n, y, x, addr, r["INSTT_NM"]):
            st["겹쳐 뺀 줄"] += 1
            continue
        have.append({"이름": n, "보일 이름": re.sub(r"\s+", " ", r["LBRRY_NM"]).strip(), "y": y, "x": x, "동": i, "주소": addr, "주소열쇠": addr_key(r["RDNMADR"]), "기관": r["INSTT_NM"]})
    for r in sorted(extra, key=lambda r: r["pblibId"]):
        y, x, n = num(r["lat"]), num(r["lot"]), lib_name(r["pblibNm"])
        if r["pblibTypeNm"] not in c["공공 유형"] or as_small.search(r["pblibNm"]) or drop.search(r["pblibNm"]) or y is None or x is None:
            continue
        i = places.find(x, y)
        a = address(r["pblibRoadNmAddr"])
        if i is None or a[:2] != dongs[i]["시"] or (a[2] and dong_name(a[2]) != dongs[i]["이름"]) or dongs[i]["시"] + (n,) in registered:
            continue
        core = n.removesuffix("도서관")
        if any((dongs[p["동"]]["시"] == dongs[i]["시"] and (core in p["이름"] or p["이름"].removesuffix("도서관") in n)) or km(y, x, p["y"], p["x"]) <= c["열람실 더하기 거리(km)"] for p in pub):
            continue
        pub.append({"이름": n, "보일 이름": re.sub(r"\s+", " ", r["pblibNm"]).strip(), "y": y, "x": x, "동": i, "주소": "", "주소열쇠": addr_key(r["pblibRoadNmAddr"]), "기관": ""})
        st["열람실 자료에서 더한 관"] += 1
    return pub, small, st


def same_building(pub, conf, standard, places, dongs):
    """도서관 자료에는 좌표가 없지만 같은 건물·같은 이름의 시설이 다른 표준데이터에 좌표로 있는 관(정의의 목록)을 더한다. 더한 수를 돌려준다."""
    n, books = 0, {}
    for b in conf["도서관"].get("같은 건물 자료에서 좌표", {}).get("목록", []):
        if b["자료"] not in books:
            books[b["자료"]] = read_csv(os.path.join(standard, "data", b["자료"], "latest.csv.gz"))
        c, name, spots = city(b["시도"], b["시군구"]), lib_name(b["도서관"]), set()
        for r in books[b["자료"]]:
            y, x = num(r.get("LATITUDE")), num(r.get("LONGITUDE"))
            if (r.get(b["이름 칸"]) or "").strip() == b["시설 이름"] and y and x:
                i = places.find(x, y)
                if i is not None and dongs[i]["시"] == c:
                    spots.add((y, x, i))
        if not spots or any(p["이름"] == name and dongs[p["동"]]["시"] == c for p in pub):
            continue
        y, x, i = min(spots)
        if all(km(y, x, v, w) <= 0.3 for v, w, _ in spots):   # 같은 이름이 떨어진 두 곳이면 어느 쪽인지 모른다
            pub.append({"이름": name, "보일 이름": b["도서관"], "y": y, "x": x, "동": i, "주소": "", "주소열쇠": "", "기관": ""})
            n += 1
    return n


def load_points(d, places):
    """비공개에서 되돌린 도서관 자리(collectors/library_points.py): (주소열쇠 → (위도, 경도, 동), 공공도서관 줄). 없으면 ({}, [])."""
    spot = {}
    for r in read_csv(os.path.join(d, "addresses.csv.gz")) if d else []:
        y, x = num(r["위도"]), num(r["경도"])
        i = places.find(x, y) if r["결과"] == "찾음" and y and x else None
        if i is not None:
            spot[r["주소열쇠"]] = (y, x, i)
    return spot, read_csv(os.path.join(d, "public.csv.gz")) if d else []


def add_public(pub, rows, places, dongs):
    """주소로 찾은 공공도서관을 더한다. (더한 수, {(시도, 시군구): 자리를 모르는 통계의 관 수})."""
    n, lost = 0, {}
    names = {(dongs[p["동"]]["시"], p["이름"]) for p in pub}
    for r in rows:
        c = city(r["시도"], r["시군구"])
        if (c, r["이름"]) in names:   # 그사이 표준데이터에 좌표가 들어옴
            continue
        y, x = num(r["위도"]), num(r["경도"])
        i = places.find(x, y) if r["상태"] == "주소로 찾음" and y and x else None
        if i is not None:
            pub.append({"이름": r["이름"], "보일 이름": r["보일 이름"], "y": y, "x": x, "동": i, "주소": "", "주소열쇠": r["주소열쇠"], "기관": ""})
            n += 1
        elif r["상태"] != "표준데이터 좌표" and r["통계"]:
            k = (r["시도"], r["시군구"])
            lost[k] = lost.get(k, 0) + 1
    return n, lost


def nearest(d, libs, within):
    best, count = None, 0
    for p in libs:
        if abs(p["y"] - d["y"]) * 110.5 > max(within, best[0] if best else 1e9):
            continue
        k = km(d["y"], d["x"], p["y"], p["x"])
        count += k <= within
        if best is None or (k, p["보일 이름"]) < best:
            best = (k, p["보일 이름"])
    return best, count


def city_rows(root):
    """시군구 프로필의 시군구 줄: ({시군구코드: 줄 열쇠}, {줄 열쇠: 공공도서관 통계 수}, {인천 구의 앞뒤 이름: 줄 열쇠}). 인천은 두 구가 한 줄, 일반구는 시 줄."""
    unit, stat, by_name, old = {}, {}, {}, {}
    rows = read_csv(os.path.join(root, "data", "region_profile", "profile.csv"))
    col = next((c for c in (rows[0] if rows else {}) if c.startswith("공공도서관 수")), None)
    for r in rows:
        if r["구분"] == "일반구":
            continue
        for c in r["든 코드"].split("·"):
            unit[c] = r["시군구코드"]
        by_name[(r["시도"], r["시군구"])] = r["시군구코드"]
        if r["시도"] == "인천광역시":
            old.update({x: r["시군구코드"] for x in re.split(r"[·()]", r["시군구"]) if x})
        if col and num(r[col]) is not None:
            stat[r["시군구코드"]] = int(num(r[col]))
    for r in rows:
        if r["구분"] == "일반구":
            unit[r["시군구코드"]] = by_name.get((r["시도"], r["시군구"].split(" ")[0]), r["시군구코드"])
    return unit, stat, old


# ── 학교 ──

def schools(root, std, places, dongs):
    """({동: 초등 수}, {동: 중·고 수}, {동: [학생, 장서]}, {학생 수를 못 이은 동}, 셈). 좌표가 있는 국공립만."""
    base = os.path.join(root, "data", "schoollib")
    year = max((y for y in os.listdir(base) if y.isdigit()), default="") if os.path.isdir(base) else ""
    books = {}
    for r in read_csv(os.path.join(base, year, "초등_자료보유.csv")):
        a = (r["ADRCD_NM"].strip() + " ").split(" ", 1)
        books.setdefault(city(a[0], a[1]) + (r["SCHUL_NM"].strip(),), []).append(r)
    low, high, kids, lost = {}, {}, {}, set()
    st = {"학생 공시 연도": year, "좌표 없는 학교(사립)": 0, "경계 밖 좌표": 0, "초등 이음": 0, "초등 못 이음": 0}
    seen = {}
    for r in rows_open(std):
        y, x = num(r["LATITUDE"]), num(r["LONGITUDE"])
        if y is None or x is None:
            st["좌표 없는 학교(사립)"] += 1
            continue
        i = places.find(x, y)
        if i is None:
            st["경계 밖 좌표"] += 1
            continue
        if r["SCHOOL_SE"] != "초등학교":
            high[i] = high.get(i, 0) + 1
            continue
        low[i] = low.get(i, 0) + 1
        seen.setdefault(address(r["RDNMADR"] or r["LNMADR"])[:2] + (r["SCHOOL_NM"].strip(),), []).append(i)
    for k, where in seen.items():
        got = books.get(k, [])
        v = [(num(r["PBAN_YR_ALL_STDNT_FGR"]), num(r["SUMCNT"])) for r in got]
        if len(got) != len(where) or len(set(where)) > 1 or any(a is None for a, _ in v):   # 같은 이름이 여럿이면 어느 학교인지 모른다
            lost.update(where)
            st["초등 못 이음"] += len(where)
            continue
        st["초등 이음"] += len(where)
        t = kids.setdefault(where[0], [0, 0])
        for a, b in v:
            t[0] += a
            t[1] = None if b is None or t[1] is None else t[1] + b
    return low, high, kids, lost, st


def rows_open(rows):
    return [r for r in rows if r.get("OPER_STTUS") in ("운영", "", None)]


# ── 표 만들기 ──

def cell(v, digits):
    if v is None:
        return ""
    r = round(v, digits)
    return str(int(r)) if digits == 0 or r == int(r) else str(r)


def build(root, geo, standard, files, conf, log=print, points=None):
    dongs = load_dongs(geo, read_csv(os.path.join(root, "data", "codes", "sigungu.csv")), conf)
    places = Places(dongs)
    split = {}
    for s in conf["뒤에 갈라진 동"]:
        for n in s["뒤"]:
            split[city(s["시도"], s["시군구"]) + (dong_name(n),)] = s
    note, val, why = {}, [{} for _ in dongs], [[] for _ in dongs]

    # 사람
    pop = population(root, conf)
    last = max(pop, default=None)
    if last is None:
        raise ValueError("읍면동 인구(data/sgis)가 없음")
    grow, grow_why = growth(pop, last, conf)
    used = set()
    for i, d in enumerate(dongs):
        v, k = val[i], d["시"] + (d["이름"],)
        v.update({"면적": d["면적"], "대표점 위도": d["y"], "대표점 경도": d["x"]})
        s = split.get(k)
        r = pop[last].get(k)
        if r is not None:
            used.add(k)
        if s and "인구" in s["걸리는 자료"]:
            why[i].append(f"인구: {s['날']} 에 {s['앞']}이 갈라짐")
        elif r is None:
            why[i].append(f"인구: {last}년 자료에 이름이 없음")
        else:
            n, h = num(r["인구"]), num(r["가구"])
            v.update({"인구": n, "가구": h, "평균 가구원수": num(r["평균가구원수"]), "인구밀도": n / d["면적"] if n is not None and d["면적"] else None})
            if k in grow:
                v["인구 5년 증감률"] = grow[k]
            elif grow or grow_why:
                why[i].append("증감률: " + grow_why.get(k, "앞선 해 자료 없음"))
    note["인구 자료에만 있는 이름"] = sorted(" ".join(k) for k in set(pop[last]) - used)
    table, ym = ages(root)
    if table:
        note["주민등록 인구 셈"] = {"기준연월": ym, **add_ages(dongs, val, why, table, conf)}

    # 도서관
    std = read_csv(os.path.join(standard, "data", "lbrry", "latest.csv.gz"))
    small_rows = read_csv(os.path.join(files, "data", "15152519", "latest.csv.gz"))
    if len(std) < 1 or len(small_rows) < 1:
        raise ValueError("도서관 표준데이터나 작은도서관 목록을 못 읽음")
    pub, small, st = libraries(std, read_csv(os.path.join(root, "data", "reading-rooms", "list.csv")), small_rows,
                               read_csv(os.path.join(files, "data", "15072611", "latest.csv.gz")), places, dongs, conf)
    st["같은 건물 자료에서 좌표를 얻은 관"] = same_building(pub, conf, standard, places, dongs)
    spot, listed = load_points(points, places)
    st["주소로 찾아 더한 관"], lost_city = add_public(pub, listed, places, dongs)
    unit, stat, incheon = city_rows(root)
    u = [unit.get(d["시군구코드"], d["시군구코드"]) for d in dongs]
    town, city_unit = {}, {}
    for i, d in enumerate(dongs):
        city_unit.setdefault(d["시"], u[i])
        if d["구분"] != "동":
            town[d["시"] + (d["이름"],)] = i

    def unit_of(sido, sgg):   # 인천 옛 구 묶음은 두 줄(중구·동구, 서구)로 나뉘어 어느 쪽인지 모르므로 적힌 구 이름으로 가른다
        c = city(sido, sgg)
        return incheon.get(sgg) if c[1].startswith("인천") else city_unit.get(c)

    have, n_pub, unseen = {}, {}, {}
    for p in pub:
        have[u[p["동"]]] = have.get(u[p["동"]], 0) + 1
        n_pub[p["동"]] = n_pub.get(p["동"], 0) + 1
    if listed:   # 통계의 관마다 자리를 아는지 적힌 표가 있으면 그것으로, 없으면 수의 차이로 빠짐을 센다
        for (a, b), n in lost_city.items():
            unseen[unit_of(a, b)] = unseen.get(unit_of(a, b), 0) + n
    else:
        unseen = {c: max(0, n - have.get(c, 0)) for c, n in stat.items()}

    # 작은도서관: 읍·면은 주소에 적힌 이름으로, 동은 주소로 찾은 자리(없으면 표준데이터 좌표)로 놓는다
    new = {(a, b, dong_name(x)): dong_name(y) for a, b, x, y in conf["이름만 바뀐 동"]["목록"]}
    kinds = ("공립", "사립")
    per, total, got, lost_town = {k: {} for k in kinds}, {k: {} for k in kinds}, {k: {} for k in kinds}, 0
    where = {}
    for p in small:
        where.setdefault(dongs[p["동"]]["시"] + (p["이름"],), []).append((p["y"], p["x"], p["동"]))
    near_small, by_std, all_public, got_public = list(small), {}, {}, {}
    for p in small:
        by_std[u[p["동"]]] = by_std.get(u[p["동"]], 0) + 1
    for r in small_rows:
        a, k = address(r["주소"]), r["운영주체"] if r["운영주체"] in kinds else "사립"
        g = unit_of(*r["주소"].split()[:2]) if len(r["주소"].split()) > 1 else None
        n = lib_name(r["도서관명"])
        s = where.get(a[:2] + (n,), [])
        s = s[0] if len(s) == 1 else None
        q = s or spot.get(addr_key(r["주소"]))
        if q and dongs[q[2]]["시"] != a[:2]:
            q = None
        if k == "공립" and g:
            all_public[g] = all_public.get(g, 0) + 1
            got_public[g] = got_public.get(g, 0) + (q is not None)
            if q and not s:
                near_small.append({"y": q[0], "x": q[1], "보일 이름": ""})
        if a[2]:
            t = dong_name(a[2])
            i = town.get(a[:2] + (new.get(a[:2] + (t,), t),))
            if i is None:
                lost_town += 1
                continue
        else:
            if g:
                total[k][g] = total[k].get(g, 0) + 1
                got[k][g] = got[k].get(g, 0) + (q is not None)
            i = q[2] if q else None
        if i is not None:
            per[k][i] = per[k].get(i, 0) + 1
    if not spot:   # 주소로 찾은 자리가 없으면 표준데이터에 좌표가 있는 공립만 안다
        got_public = by_std
    least, near_km = conf["도서관"]["적어도 덮는 비율"], conf["도서관"]["가까움(km)"]
    st["동 바깥 이름이라 못 이은 읍·면 작은도서관"] = lost_town
    n_std = {}
    for p in small:
        n_std[p["동"]] = n_std.get(p["동"], 0) + 1
    for i, d in enumerate(dongs):
        v, w, warn = val[i], why[i], []
        g = u[i]
        t, miss = stat.get(g), min(unseen.get(g, 0), stat.get(g) or 0)
        full = not t or (t - miss) / t >= least
        v["시군구 공공도서관 목록 빠짐"] = None if t is None else miss
        v["공공도서관 수"] = n_pub.get(i, 0) or (0 if full else None)
        if full:
            best, count = nearest(d, pub, near_km)
            if best:
                v.update({"가까운 공공도서관": best[1], "가까운 공공도서관 거리": best[0], "대표점 2km 안 공공도서관 수": count})
        else:
            w.append(f"공공도서관 거리: 시군구 {t}관 가운데 {t - miss}관만 좌표를 앎")
        if t and miss:
            warn.append(f"시군구 공공도서관 {t}관 가운데 {miss}관의 자리를 몰라 실제로는 더 가까운 곳이 있을 수 있음")
        t, h = all_public.get(g, 0), got_public.get(g, 0)
        if t and h / t >= least:
            best, _ = nearest(d, near_small, near_km)
            v["가까운 공립 작은도서관 거리"] = best[0] if best else None
        else:
            w.append("공립 작은도서관 거리: " + (f"시군구 {t}곳 가운데 {h}곳만 좌표를 앎" if t else "시군구에 등록된 공립이 없거나 못 셈"))
        n = {k: per[k].get(i, 0) for k in kinds}
        if d["구분"] == "동":
            blank = []
            for k in kinds:
                t, h = total[k].get(g, 0), got[k].get(g, 0)
                if k == "공립" and not spot:
                    n[k], h = n_std.get(i, 0), min(t, h)
                    ok = not t or by_std.get(g, 0) / all_public.get(g, 1) >= least
                else:
                    ok = not t or h / t >= least
                if not ok:
                    n[k] = None
                    blank.append(f"{k} {t}곳 가운데 {h}곳")
                elif h < t:
                    warn.append(f"시군구 동 지역 {k} 작은도서관 {t}곳 가운데 {t - h}곳의 자리를 몰라 실제로는 더 있을 수 있음")
            if blank:
                w.append(f"작은도서관 수: 시군구 동 지역 {', '.join(blank)}만 좌표를 앎")
        v.update({"공립 작은도서관 수": n["공립"], "사립 작은도서관 수": n["사립"], "작은도서관 수": None if None in n.values() else sum(n.values())})
        v["도서관 자리 주의"] = "; ".join(warn)

    # 상가
    shop, by_name = {}, {}
    rows = read_csv(os.path.join(root, "data", "store_reading", "list.csv"))
    for r in rows:
        t = shop.setdefault(r["행정동코드"], {})
        t[r["업종"]] = t.get(r["업종"], 0) + int(num(r["수"]) or 0)
        k = city(r["시도"], r["시군구"]) + (dong_name(r["행정동"]),)
        by_name[k[:2] + (new.get(k, k[2]),)] = r["행정동코드"]
    used = set()
    trade = [c for c in conf["칸"] if c.get("업종")]
    for i, d in enumerate(dongs):
        k = d["시"] + (d["이름"],)
        s = split.get(k)
        code = d["행정기관코드"][:8]
        code = code if code in shop else by_name.get(k)
        if code:
            used.add(code)
        if s and "상가" in s["걸리는 자료"]:
            why[i].append(f"상가: {s['날']} 에 {s['앞']}이 갈라짐")
        elif not code:
            why[i].append("상가: 상가정보에 코드가 없음")
        else:
            for c in trade:
                val[i][c["이름"]] = sum(shop[code].get(x, 0) for x in c["업종"])
    note["상가 자료에만 있는 코드"] = sorted(set(shop) - used)

    # 학교
    low, high, kids, lost, sc = schools(root, read_csv(os.path.join(standard, "data", "school-location", "latest.csv.gz")), places, dongs)
    hide = conf["학생 가림(명 미만)"]
    if low:
        for i in range(len(dongs)):
            v = val[i]
            v["국공립 초등학교 수"], v["국공립 중·고등학교 수"] = low.get(i, 0), high.get(i, 0)
            if i in lost:
                why[i].append("초등학생: 학교 공시와 이름을 못 이은 학교가 있음")
            elif i not in kids:
                v["국공립 초등학생 수"] = 0
            elif kids[i][0] < hide:
                why[i].append(f"초등학생: {hide}명이 안 되어 가림")
            else:
                v["국공립 초등학생 수"] = kids[i][0]
                v["초등 학교도서관 학생 1인당 장서"] = None if kids[i][1] is None else kids[i][1] / kids[i][0]
    base = {"경계": conf["경계"]["기준일"], "인구": f"{last}-11-01", "주민등록": f"{ym[:4]}-{ym[4:]} 말일" if ym else "", "증감": f"{last - conf['인구']['과거 간격(년)']}-11-01 → {last}-11-01",
            "도서관": f"수집 {read_json(os.path.join(standard, 'data', 'lbrry', 'meta.json')).get('수집일', '')}(관마다 기준일이 다름)",
            "작은도서관": read_json(os.path.join(files, "data", "15152519", "meta.json")).get("기준일", ""), "상가": max((r["기준일"] for r in rows), default=""),
            "학교": f"수집 {read_json(os.path.join(standard, 'data', 'school-location', 'meta.json')).get('수집일', '')}", "학생": f"{sc['학생 공시 연도']}년 공시"}
    note.update({"도서관 셈": {"공공도서관": len(pub), "공립 작은도서관(좌표 있는 곳)": len(small), "국가도서관통계 공공도서관": sum(stat.values()), **st},
                 "공공도서관 자리가 빠진 시군구": sum(1 for c in stat if unseen.get(c)), "작은도서관 셈": {"목록": len(small_rows), "공립 자리를 앎": sum(got_public.values()), "공립": sum(all_public.values()), "동에 놓은 곳": sum(sum(x.values()) for x in got.values()), "동 지역 목록": sum(sum(x.values()) for x in total.values())},
                 "통계보다 목록이 적은 시군구": sum(1 for c, n in stat.items() if have.get(c, 0) < n), "통계보다 목록이 많은 시군구": sum(1 for c, n in stat.items() if have.get(c, 0) > n),
                 "거리를 비운 시군구": sum(1 for c, n in stat.items() if n and (n - min(unseen.get(c, 0), n)) / n < least), "학교 셈": sc, "대표점을 경계 안으로 옮긴 곳": sum(d["옮김"] for d in dongs)})
    note["맞대 보기"] = household_check(root, pop[last], last)
    log(f"읍면동 {len(dongs)} · 공공도서관 {len(pub)} · 공립 작은도서관 {len(small)}")
    return dongs, val, why, base, note


def household_check(root, pop, year):
    """읍면동 가구를 더한 값이 KOSIS 가 시군구로 낸 일반가구와 같은가."""
    mine, theirs = {}, {}
    for k, r in pop.items():
        mine[k[:2]] = mine.get(k[:2], 0) + int(num(r["가구"]) or 0)
    p = os.path.join(root, "data", "region_profile", "by_sigungu.csv")
    for r in read_csv(p):
        if r["항목"] == "1인가구비율: 일반가구 (B)" and r["기준일"] == str(year) and r["구분"] != "일반구":
            k = city(r["시도"], r["시군구"])
            theirs[k] = theirs.get(k, 0) + int(num(r["값"]))
    diff = sorted(f"{' '.join(k)} {mine.get(k, 0)}≠{n}" for k, n in theirs.items() if mine.get(k) != n)
    return {"무엇": f"{year}년 읍면동 가구의 합 ↔ KOSIS 일반가구(시군구)", "견준 시군구": len(theirs), "다른 곳": diff, "읍면동 인구 합": sum(int(num(r["인구"]) or 0) for r in pop.values()),
            "읍면동 가구 합": sum(mine.values()), "KOSIS 일반가구 합": sum(theirs.values())}


# ── 닮은 동 ──

def peers(dongs, val, conf):
    p = conf["닮은 동"]
    raw = {}
    for i, v in enumerate(val):
        n = v.get("인구")
        if not n or n < p["가장 적은 인구"]:
            continue
        a = [v.get(c) for c in p["학원 칸"]]
        raw[i] = {k: v.get(k) for k in p["칸"]}
        raw[i]["인구 1천 명당 학원"] = None if None in a else sum(a) / n * 1000
    out = []
    for kind in ("읍", "면", "동"):
        us = [i for i in raw if dongs[i]["구분"] == kind]
        z = {i: [None] * len(p["칸"]) for i in us}
        for j, k in enumerate(p["칸"]):
            v = {i: raw[i][k] for i in us if raw[i][k] is not None}
            if len(v) < 3:
                continue
            if k in p.get("로그", []):
                v = {i: math.log10(x) for i, x in v.items() if x > 0}
            if k in p.get("로그1", []):
                v = {i: math.log10(1 + x) for i, x in v.items()}
            cut = p.get("누르기(위아래 %)", {}).get(k)
            if cut:
                s = sorted(v.values())
                lo, hi = s[int(len(s) * cut / 100)], s[-1 - int(len(s) * cut / 100)]
                v = {i: min(max(x, lo), hi) for i, x in v.items()}
            m, sd = statistics.fmean(v.values()), statistics.pstdev(v.values())
            for i, x in v.items():
                z[i][j] = (x - m) / sd if sd else 0.0
        for a in us:
            za, near = z[a], []
            for b in us:
                if a == b:
                    continue
                s, n = 0.0, 0
                for x, y in zip(za, z[b]):
                    if x is not None and y is not None:
                        s += (x - y) * (x - y)
                        n += 1
                if n >= p["적어도 있는 칸"]:
                    near.append((round(math.sqrt(s / n), 6), b, n))
            for t, (d, b, n) in enumerate(heapq.nsmallest(p["곳"], near), 1):
                out.append((a, {"행정기관코드": dongs[a]["행정기관코드"], "시군구": dongs[a]["시군구"], "읍면동": dongs[a]["읍면동"], "차례": t, "닮은 코드": dongs[b]["행정기관코드"],
                                "닮은 시도": dongs[b]["시도"], "닮은 시군구": dongs[b]["시군구"], "닮은 읍면동": dongs[b]["읍면동"], "거리": f"{d:.3f}", "견준 칸 수": n}))
    out.sort(key=lambda r: r[0])   # 읍면동 차례. 같은 곳 안에서는 가까운 차례 그대로
    return [r for _, r in out]


def run(geo, standard, files, root=ROOT, conf=None, today=None, log=print, points=None):
    conf = conf or read_json(os.path.join(root, "catalog", "dong_profile.json"))
    d = os.path.join(root, OUT)
    if not geo or not os.path.exists(geo) or sha(geo) != conf["경계"]["sha256"]:   # 못 받았거나 다른 판이면 앞선 표를 지킨다
        log("::warning::행정동 경계 파일이 없거나 정의의 sha256 과 달라 쓰지 않음(앞선 표를 그대로 둠)")
        return {}
    if read_json(os.path.join(root, "data", "library_points", "meta.json")).get("물은 주소 수") and not (points and os.path.exists(os.path.join(points, "addresses.csv.gz")) and os.path.exists(os.path.join(points, "public.csv.gz"))):
        log("::warning::도서관 자리(비공개)를 되돌리지 못해 쓰지 않음(앞선 표를 그대로 둠)")   # 하루는 찾았다가 하루는 못 찾은 표로 뒤집히지 않게
        return {}
    aged = bool(ages(root)[0])
    conf = with_ages(conf, aged)
    try:
        dongs, val, why, base, note = build(root, geo, standard, files, conf, log, points)
    except (OSError, EOFError, ValueError, KeyError) as e:
        log(f"::warning::읍면동 프로필을 만들지 못함(앞선 표를 그대로 둠): {type(e).__name__} {e}")
        return {}
    head = {c["이름"]: c["이름"] if c.get("글") else f"{c['이름']}({c['단위']})" for c in conf["칸"]}
    rows, desc = [], []
    for i, x in enumerate(dongs):
        r = {k: x[k] for k in KEYS}
        for c in conf["칸"]:
            v = val[i].get(c["이름"])
            r[head[c["이름"]]] = (v or "") if c.get("글") else cell(v, c["자리"])
        r[WHY] = "; ".join(why[i])
        rows.append(r)
    for c in conf["칸"]:
        v = [r[head[c["이름"]]] for r in rows]
        have = [x for x in v if x != ""]
        nums = [] if c.get("글") else [float(x) for x in have]
        desc.append({"칸": head[c["이름"]], **{k: c[k] for k in ("분류", "단위", "뜻", "셈", "원천", "원천 주소", "이용조건", "주의")}, "기준일": base[c["기준"]], "값 있는 곳 수": len(have), "빈칸 수": len(v) - len(have),
                     "0인 곳 수": sum(1 for x in nums if x == 0) if nums else "", "가운데값": cell(statistics.median(nums), c["자리"]) if nums else "",
                     "부천 값 있는 곳 수": sum(1 for r, x in zip(rows, v) if x != "" and r["시군구"].startswith("부천시"))})
    near = peers(dongs, val, conf)
    os.makedirs(d, exist_ok=True)
    U.write_csv(os.path.join(d, "profile.csv"), rows, KEYS + list(head.values()) + [WHY])
    U.write_csv(os.path.join(d, "columns.csv"), desc, COLS)
    U.write_csv(os.path.join(d, "peers.csv"), near, PEER)
    out = {n: {"줄": k, "지문": sha(os.path.join(d, n))[:16]} for n, k in (("profile.csv", len(rows)), ("columns.csv", len(desc)), ("peers.csv", len(near)))}
    b = conf["경계"]
    old = read_json(os.path.join(d, "meta.json"))
    made = today or dt.date.today().isoformat()
    if {k: v["지문"] for k, v in (old.get("파일") or {}).items()} == {k: v["지문"] for k, v in out.items()} and not today:
        made = old.get("수집일") or made   # 표가 그대로면 날짜도 그대로 두어 날마다 빈 커밋이 쌓이지 않게
    meta = {
        "자료": "읍면동 프로필(도서관까지 거리·사는 사람·닮은 동)", "세분화 칸": "대상 인구·지역 기초",
        "원천": "https://sgis.mods.go.kr/developer/html/newOpenApi/api/dataApi/census.html", "원천 모두": "통계청 SGIS 읍면동 인구·가구와 행정동 경계, 전국도서관표준데이터, 공공도서관 열람실 자료, 작은도서관 운영 현황, 상가(상권)정보, 전국초중등학교위치표준데이터, 학교알리미" + (", 행정안전부 읍면동 주민등록 인구" if aged else "") + "(칸마다 columns.csv)",
        "정의": "catalog/dong_profile.json", "만든 방법": "collectors/dong_profile.py. 경계 파일의 지금 읍면동에 이름으로 인구를 잇고, 좌표로 도서관·학교를, 코드로 상가를 놓음",
        "수집일": made, "기준일": f"경계 {base['경계']}, 인구 {base['인구']}, 상가 {base['상가']}{', 주민등록 인구 ' + base['주민등록'] if aged else ''}(칸마다 columns.csv)",
        "이용조건": "출처 표시. 원천은 모두 공공누리 제1유형·이용허락범위 제한 없음·출처표시 후 이용이고, 경계 가공물은 CC BY 4.0. 가공한 표임을 함께 적는다",
        "경계": {k: b[k] for k in ("판", "기준일", "주소", "sha256", "원천", "이용조건", "출처 표기")},
        "코드": "행정기관코드 = 행정안전부 10자리(앞 8자리가 상가정보 행정동코드, 앞 5자리가 시군구코드). SGIS코드 = 통계청 8자리(2026-10 판). data/sgis 표의 코드는 2026년 개편 앞 번호라 같은 번호가 다른 곳을 가리킬 수 있으니 이름으로 잇는다",
        "상태": "성공", "건수": len(rows), "시군구 수": len({r["시군구코드"] for r in rows}), "읍면동 수": {k: sum(1 for r in rows if r["구분"] == k) for k in ("읍", "면", "동")}, "프로필 칸 수": len(desc), "파일": out, **note,
        "기다리는 칸": conf["기다리는 칸"],
        "닮은 동": {"거리": conf["닮은 동"]["설명"], "칸": conf["닮은 동"]["칸"], "줄이 없는 곳": len(rows) - len({r["행정기관코드"] for r in near})},
        "읽는 법": [
            "빈칸은 0이 아니라 모르는 값이다. 까닭은 profile.csv 의 '빈칸 까닭' 칸에 있다",
            "거리는 읍면동 땅의 가운데(대표점)에서 잰 곧은 줄이다. 걷는 길도 아니고 사람이 모여 사는 곳에서 잰 것도 아니다. 넓은 읍·면은 특히 그렇다",
            "'시군구 공공도서관 목록 빠짐'이 0이 아니면 좌표를 모르는 관이 있어 실제로는 더 가까울 수 있다. 이웃 시군구의 빠짐도 함께 본다",
            ("나이대는 주민등록 인구의 열 살 단위라 65세 이상은 없다. 비율의 분모도 주민등록 인구이고 '인구' 칸(인구주택총조사, 외국인 포함)과 다르다. " if aged else "나이대별 인구가 없다. ") + "국공립 초등학생 수는 그 동 학교에 다니는 아이 수이지 그 동에 사는 아이 수가 아니다",
            "닮은 동은 견주기 좋은 배경(사람 수·빽빽함·가구 크기·늘고 줆·" + ("나이" if aged else "학원") + ")이 닮았다는 뜻이고 도서관 형편이 닮았다는 뜻이 아니다"]}
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"읍면동 프로필: {len(rows)}줄 · 칸 {len(desc)} · 닮은 곳 {len(near)}줄")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--geo", required=True, help="행정동 경계 geojson(정의의 주소에서 받은 것)")
    ap.add_argument("--standard", default=os.path.join(ROOT, "..", "culture-standard"))
    ap.add_argument("--files", default=os.path.join(ROOT, "..", "culture-files"))
    ap.add_argument("--points", default="", help="비공개에서 되돌린 도서관 자리 폴더(data/library_points). 없으면 표준데이터 좌표만으로")
    a = ap.parse_args()
    run(a.geo, a.standard, a.files, points=a.points)
