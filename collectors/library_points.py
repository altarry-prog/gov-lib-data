"""좌표를 모르는 도서관의 자리(2026-12-26): 주소를 통계청 SGIS 주소 좌표 변환에 물어 좌표를 얻고 행정동에 놓는다.

  SGIS_KEY=… SGIS_SECRET=… python3 collectors/library_points.py --geo <행정동 경계 geojson> --standard ../culture-standard --files ../culture-files --stat <국가도서관통계 결과표 폴더>

왜: 표준데이터에 좌표가 없는 공공도서관이 있으면 읍면동 프로필(collectors/dong_profile.py)이 옆 동네 도서관을 '가장 가까운 곳'이라고 적는다. 작은도서관은 주소에 법정동만 있어 동마다 셀 수 없다.
대상과 주소(정의 catalog/library_points.json)
- 공공: 국가도서관통계 결과표(data/libsta_ref, 비공개 Release)의 주소. 번지가 빠졌으면 앞선 해 결과표, 그다음 표준데이터의 주소. 표준데이터에만 있고 좌표가 없는 관은 그 주소
- 작은: 문화체육관광부 작은도서관 운영 현황(culture-files data/15152519)의 주소
- 협력: 읍면동 협력 기관(catalog/dong_partners.json)에서 '주소로 찾기'인 자료의 주소. 도서관을 다 물은 뒤에 묻는다(2026-12-26)
- 정보나루 자료의 주소는 쓰지 않는다(이용조건: 제3자에게 넘기지 못함)
좌표: SGIS addr/geocode.json 은 UTM-K(EPSG:5179) → 여기서 위도·경도로 바꾼다. 번지까지 맞은 것만 쓰고, 놓은 자리의 시군구가 주소와 다르면 버린다.
  좌표를 이미 아는 도서관 30곳(기준점)의 주소도 함께 물어 얼마나 어긋나는지 잰다. 가운데값이 문턱을 넘으면 아무것도 쓰지 않는다.
결과(data/library_points/, 좌표·주소가 있어 비공개. 공개 쪽에는 meta.json 의 셈만)
- addresses.csv.gz : 물어본 주소마다 한 줄(다음 실행은 새 주소만 묻는다)
- public.csv.gz    : 공공도서관마다 한 줄(자리를 아는지, 주소로 찾은 좌표)
망이 끊기면 받은 데까지 쓰고 다음에 잇는다. 못 찾은 것은 0 이 아니라 '못 찾음'이다. 로그·meta 에 도서관 이름과 주소를 적지 않는다(이 저장소의 실행 기록은 공개다).
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import building_register as B  # noqa: E402  SGIS 주소·망 요청·열쇠 가리기
import dong_partners as P  # noqa: E402  협력 기관 주소
import dong_profile as D  # noqa: E402  이름·주소·경계

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "library_points")
ADDR = ["주소열쇠", "보낸 주소", "갈래", "결과", "위도", "경도", "x", "y", "SGIS 행정동코드", "SGIS 행정동", "물은 날"]
PUB = ["도서관코드", "시도", "시군구", "이름", "보일 이름", "상태", "위도", "경도", "행정기관코드", "주소열쇠", "주소 원천", "통계"]
FOUND, NONE, ROUGH, OTHER = "찾음", "결과 없음", "번지까지 못 맞춤", "다른 시군구"


# ── 좌표: 횡축 메르카토르(크뤼거 급수, 4차까지. 우리나라 안에서 1mm 아래) ──

UTMK = (6378137.0, 1 / 298.257222101, 38.0, 127.5, 0.9996, 1000000.0, 2000000.0)   # GRS80, EPSG:5179


def _series(a, f):
    n = f / (2 - f)
    return (n, a / (1 + n) * (1 + n * n / 4 + n ** 4 / 64),
            (n / 2 - 2 * n ** 2 / 3 + 5 * n ** 3 / 16 + 41 * n ** 4 / 180, 13 * n ** 2 / 48 - 3 * n ** 3 / 5 + 557 * n ** 4 / 1440, 61 * n ** 3 / 240 - 103 * n ** 4 / 140, 49561 * n ** 4 / 161280),
            (n / 2 - 2 * n ** 2 / 3 + 37 * n ** 3 / 96 - n ** 4 / 360, n ** 2 / 48 + n ** 3 / 15 - 437 * n ** 4 / 1440, 17 * n ** 3 / 480 - 37 * n ** 4 / 840, 4397 * n ** 4 / 161280))


def _strip(lat, lon, p):
    """(ξ, η): 가운데 자오선에서 잰 등각 좌표."""
    a, f, _, lon0, *_ = p
    n, _, al, _ = _series(a, f)
    e = 2 * math.sqrt(n) / (1 + n)
    s, d = math.sin(math.radians(lat)), math.radians(lon - lon0)
    t = math.sinh(math.atanh(s) - e * math.atanh(e * s))
    xi, eta = math.atan2(t, math.cos(d)), math.asinh(math.sin(d) / math.hypot(t, math.cos(d)))
    return (xi + sum(c * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, c in enumerate(al, 1)),
            eta + sum(c * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, c in enumerate(al, 1)))


def to_plane(lat, lon, p=UTMK):
    """위도·경도(도) → (x, y) 미터."""
    a, f, lat0, lon0, k, fe, fn = p
    r = _series(a, f)[1]
    xi, eta = _strip(lat, lon, p)
    return fe + k * r * eta, fn + k * r * (xi - _strip(lat0, lon0, p)[0])


def to_degrees(x, y, p=UTMK):
    """(x, y) 미터 → (위도, 경도)."""
    a, f, lat0, lon0, k, fe, fn = p
    n, r, _, be = _series(a, f)
    e = 2 * math.sqrt(n) / (1 + n)
    xi, eta = (y - fn) / (k * r) + _strip(lat0, lon0, p)[0], (x - fe) / (k * r)
    u = xi - sum(c * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, c in enumerate(be, 1))
    v = eta - sum(c * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, c in enumerate(be, 1))
    t0 = math.sin(u) / math.hypot(math.sinh(v), math.cos(u))
    t = t0
    for _ in range(8):   # 등각 위도 → 위도
        s = t / math.hypot(1, t)
        g = math.sinh(e * math.atanh(e * s))
        ti = t * math.hypot(1, g) - g * math.hypot(1, t)
        step = (t0 - ti) / math.hypot(1, ti) * (1 + (1 - e * e) * t * t) / ((1 - e * e) * math.hypot(1, t))
        t += step
        if abs(step) < 1e-14:
            break
    return math.degrees(math.atan(t)), lon0 + math.degrees(math.atan2(math.sinh(v), math.cos(u)))


def degrees_of(x, y):
    """SGIS 가 준 x, y → (위도, 경도). 값이 도 단위면(좌표계가 바뀌었으면) 그대로 읽는다. 우리나라 밖이면 None."""
    if x is None or y is None:
        return None
    la, lo = (y, x) if abs(x) <= 180 and abs(y) <= 90 else to_degrees(x, y) if 5e5 < x < 1.7e6 and 9e5 < y < 2.8e6 else (0, 0)
    return (la, lo) if 32 < la < 39.5 and 124 < lo < 132.5 else None


# ── 주소 ──

def wordings(addr, conf):
    """같은 주소를 달리 적은 것들: 시도·구 이름이 바뀐 곳은 다른 때의 이름, 지하 번호는 땅 위 번호로."""
    out = [addr] + [re.sub(a, b, addr) for a, b in conf["다른 이름"]["목록"] if re.search(a, addr)]
    out += [a.replace(" 지하", " ") for a in out if " 지하" in a]
    return list(dict.fromkeys(out))[:conf["한 주소에 묻는 말 수"]]


def digits(v):
    s = re.sub(r"\D", "", str(v if v is not None else ""))
    return int(s) if s else None


def exact(items, addr):
    """geocode 결과 줄들 가운데 건물까지 맞은 줄. 번호가 같은 줄이 먼저고, 번호를 안 준 건물 줄은 그다음이다. 번호가 다르면 뺀다."""
    n = re.search(r"(\d+)(?:-(\d+))?$", addr)
    names = ("road_nm_main_no", "road_nm_sub_no") if re.search(r"(?:로|길) (?:지하)?\d+(?:-\d+)?$", addr) else ("jibun_main_no", "jibun_sub_no")
    sure, loose = [], []
    for r in items:
        if str(r.get("addr_type") or "") != "6":   # 1 시도 2 시군구 3 법정동 4 행정동 5 리 6 지번·건물
            continue
        a, b = (digits(B.first(r, (k,))) for k in names)
        if a is None:
            loose.append(r)
        elif n and a == int(n[1]) and (b or 0) == int(n[2] or 0):
            sure.append(r)
    return sure + loose


# ── 대상 ──

def stat_tables(d):
    """결과표 폴더 → 해마다 [줄](늦은 해부터). 편집본 말고 원자료만."""
    out = {}
    for f in sorted(os.listdir(d)) if d and os.path.isdir(d) else []:
        m = re.match(r"(20\d\d)_", f)
        if not m or not f.endswith(".csv.gz") or "편집본" in f or int(m[1]) < 2019:
            continue
        rows = D.read_csv(os.path.join(d, f))
        if rows and {"도서관명", "주소", "지역", "시군구", "도서관코드"} <= set(rows[0]):
            out[int(m[1])] = rows
    return sorted(out.items(), reverse=True)


def public_targets(tables, std, pub, dongs, small_rows, dong_conf):
    """공공도서관마다 {…, '주소': 물을 주소 또는 '', '아는 곳': pub 줄 또는 None}."""
    by = {}
    for p in pub:
        by.setdefault(dongs[p["동"]]["시"], []).append(p)
    blank, seen = {}, set()
    for r in std:
        if r["LBRRY_SE"] in dong_conf["도서관"]["공공 유형"] and (D.num(r["LATITUDE"]) is None or D.num(r["LONGITUDE"]) is None):
            blank.setdefault(D.address(r["RDNMADR"])[:2] + (D.lib_name(r["LBRRY_NM"]),), r)
    old = {}
    for y, rows in tables[1:]:
        for r in rows:
            old.setdefault(r["도서관코드"], []).append((y, r["주소"]))
    out = []
    for r in tables[0][1]:
        c, n = D.city(r["지역"], r["시군구"] or r["지역"]), D.lib_name(r["도서관명"])
        if r["주소"].split(" ")[0] == r["시군구"]:   # 시도를 빼고 적은 주소
            r = {**r, "주소": f"{r['지역']} {r['주소']}"}
        key = D.addr_key(r["주소"])
        near = by.get(c, [])
        know = next((p for p in near if p["이름"] == n), None) or next((p for p in near if key and p["주소열쇠"] == key), None)
        b = blank.get(c + (n,))
        ways = [(f"국가도서관통계 {tables[0][0]}", r["주소"])] + [(f"국가도서관통계 {y}", a) for y, a in old.get(r["도서관코드"], [])] + ([("전국도서관표준데이터", b["RDNMADR"])] if b else [])
        src, addr = next(((s, D.road_address(a)) for s, a in ways if D.road_address(a)), ("", ""))
        seen.add(c + (n,))
        out.append({"도서관코드": r["도서관코드"], "시": c, "시군구": r["시군구"], "이름": n, "보일 이름": re.sub(r"\s+", " ", r["도서관명"]).strip(), "주소": addr, "주소 원천": src, "아는 곳": know, "통계": True})
    as_small, drop = re.compile(dong_conf["도서관"]["작은도서관으로 볼 이름"]), re.compile(dong_conf["도서관"]["뺄 이름"])
    registered = {D.address(r["주소"])[:2] + (D.lib_name(r["도서관명"]),) for r in small_rows}
    keys = {D.addr_key(x["주소"]) for x in out if x["주소"]}
    for k, r in sorted(blank.items()):
        a = D.road_address(r["RDNMADR"])
        if k in seen or k in registered or as_small.search(re.sub(r"\(.*?\)", "", r["LBRRY_NM"])) or drop.search(r["LBRRY_NM"]) or (a and D.addr_key(a) in keys) or any(p["이름"] == k[2] for p in by.get(k[:2], [])):
            continue
        out.append({"도서관코드": "", "시": k[:2], "시군구": k[1], "이름": k[2], "보일 이름": re.sub(r"\s+", " ", r["LBRRY_NM"]).strip(), "주소": a, "주소 원천": "전국도서관표준데이터" if a else "", "아는 곳": None, "통계": False})
    return out


def marks_of(std, conf, dong_conf):
    """좌표를 아는 공공도서관 가운데 고르게 뽑은 기준점 [(주소, 위도, 경도)]."""
    rows = {}
    for r in std:
        a, y, x = D.road_address(r["RDNMADR"]), D.num(r["LATITUDE"]), D.num(r["LONGITUDE"])
        if r["LBRRY_SE"] in dong_conf["도서관"]["공공 유형"] and a and y and x:
            rows.setdefault(a, (a, y, x))
    v, n = [rows[k] for k in sorted(rows)], conf["기준점"]["수"]
    return [v[int(i * len(v) / n)] for i in range(n)] if len(v) > n else v


# ── SGIS ──

class Sgis:
    """토큰·간격·다시 묻기. ask() 는 (줄들, 오류) — 오류가 있으면 캐시에 적지 않는다."""

    def __init__(self, get, key, secret, wait, pause):
        self.get, self.key, self.secret, self.wait, self.pause, self.tok, self.calls = get, key, secret, wait, pause, "", 0

    def hidden(self):
        return [s for s in (self.key, self.secret, self.tok) if s]

    def login(self):
        self.calls += 1
        d = json.loads(B.fetch(self.get, B.SGIS + "auth/authentication.json?" + urllib.parse.urlencode({"consumer_key": self.key, "consumer_secret": self.secret}), self.hidden(), wait=self.wait))
        self.tok = (d.get("result") or {}).get("accessToken") or ""
        if not self.tok:
            raise RuntimeError(f"인증 실패 {d.get('errCd')}")

    def ask(self, addr):
        for turn in range(2):
            self.calls += 1
            time.sleep(self.pause)
            try:
                d = json.loads(B.fetch(self.get, B.SGIS + "addr/geocode.json?" + urllib.parse.urlencode({"accessToken": self.tok, "address": addr, "resultcount": 10}), self.hidden(), wait=self.wait))
            except (RuntimeError, ValueError, OSError) as e:
                m = re.search(r"HTTP Error \d+|timed out", str(e))   # 오류 글에 보낸 주소가 섞일 수 있어 종류만 남긴다
                return None, m[0] if m else "망·응답 오류"
            d = d if isinstance(d, dict) else {}
            code = d.get("errCd")
            if code in (0, "0"):
                rows = d["result"].get("resultdata") if isinstance(d.get("result"), dict) else None
                return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else [], ""
            if code in (-100, "-100"):   # 검색결과가 존재하지 않습니다
                return [], ""
            if code in (-401, "-401") and turn == 0:   # 토큰이 다 됨
                try:
                    self.login()
                    continue
                except (RuntimeError, ValueError, OSError):
                    pass
            return None, f"errCd {code}"
        return None, "errCd -401"


def locate(api, addr, conf, places, dongs, today, kind):
    """주소 하나 → 캐시 줄 또는 (None, 오류)."""
    row = {"주소열쇠": D.addr_key(addr), "보낸 주소": addr, "갈래": kind, "결과": NONE, "물은 날": today}
    for a in wordings(addr, conf):
        items, bad = api.ask(a)
        if bad:
            return None, bad
        hit = exact(items, a)
        for r in hit:
            p = degrees_of(D.num(r.get("x")), D.num(r.get("y")))
            i = places.find(p[1], p[0]) if p else None
            if i is not None and dongs[i]["시"] == D.address(addr)[:2]:
                row.update({"결과": FOUND, "위도": f"{p[0]:.6f}", "경도": f"{p[1]:.6f}", "x": r.get("x"), "y": r.get("y"), "SGIS 행정동코드": B.first(r, ("adm_cd",)), "SGIS 행정동": B.first(r, ("adm_nm",))})
                return row, ""
        row["결과"] = OTHER if hit else ROUGH if items and row["결과"] == NONE else row["결과"]
    return row, ""


# ── 쓰기 ──

def write_gz(path, rows, fields):
    """같은 표면 같은 파일이 되게(시각을 적지 않음)."""
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=fields, extrasaction="ignore", lineterminator="\r\n")
    w.writeheader()
    w.writerows(rows)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", filename="", mtime=0) as g:
        g.write(("\ufeff" + s.getvalue()).encode("utf-8"))
    os.replace(tmp, path)


def write_json(path, d):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def public_rows(targets, cache, places, dongs, pub, near_km):
    """공공도서관마다 자리를 아는지. 주소로 찾은 자리에 아직 짝이 없는 표준데이터 관이 있거나(30m), 바로 옆에 이름이 닮은 것이 있으면 같은 관이다."""
    taken = {id(t["아는 곳"]) for t in targets if t["아는 곳"]}
    out = []
    for t in targets:
        r = {"도서관코드": t["도서관코드"], "시도": t["시"][0], "시군구": t["시군구"] or t["시"][1], "이름": t["이름"], "보일 이름": t["보일 이름"], "주소열쇠": D.addr_key(t["주소"]) if t["주소"] else "", "주소 원천": t["주소 원천"]}
        c = cache.get(r["주소열쇠"]) or {}
        if t["아는 곳"]:
            r["상태"] = "표준데이터 좌표"
        elif not t["주소"]:
            r["상태"] = "주소에 번지 없음"
        elif c.get("결과") != FOUND:
            r["상태"] = c.get("결과") or "아직 안 물음"
        else:
            y, x, core = float(c["위도"]), float(c["경도"]), t["이름"].removesuffix("도서관")
            same = next((p for p in pub if id(p) not in taken and D.km(y, x, p["y"], p["x"]) <= near_km and (D.km(y, x, p["y"], p["x"]) <= 0.03 or core in p["이름"] or p["이름"].removesuffix("도서관") in t["이름"])), None)
            if same:
                taken.add(id(same))
                r["상태"] = "표준데이터 좌표"
            else:
                i = places.find(x, y)
                r.update({"상태": "주소로 찾음", "위도": c["위도"], "경도": c["경도"], "행정기관코드": dongs[i]["행정기관코드"] if i is not None else ""})
        r["통계"] = "예" if t["통계"] else ""
        out.append(r)
    return out


def tally(rows, key):
    n = {}
    for r in rows:
        n[r[key]] = n.get(r[key], 0) + 1
    return dict(sorted(n.items(), key=lambda x: (-x[1], x[0])))


def run(geo, standard, files, stat, root=ROOT, conf=None, dong_conf=None, key=None, secret=None, get=B.http_get, minutes=60, today=None, log=print, wait=3, pause=None, clock=time.time):
    conf = conf or D.read_json(os.path.join(root, "catalog", "library_points.json"))
    dong_conf = dong_conf or D.read_json(os.path.join(root, "catalog", "dong_profile.json"))
    key, secret = key or os.environ.get("SGIS_KEY", ""), secret or os.environ.get("SGIS_SECRET", "")
    today = today or dt.date.today().isoformat()
    d = os.path.join(root, OUT)
    old = D.read_json(os.path.join(d, "meta.json"))
    pa, pb = os.path.join(d, "addresses.csv.gz"), os.path.join(d, "public.csv.gz")

    def stop(why):
        log(f"::warning::도서관 자리를 새로 쓰지 않음(앞선 것을 그대로 둠): {why}")
        return {}

    if not (key and secret):
        return stop("SGIS 키 없음")
    if old.get("물은 주소 수") and not os.path.exists(pa):   # 되돌리기에 실패한 날 처음부터 다시 모아 앞선 묶음을 덮지 않게
        return stop("앞서 모은 주소 목록을 비공개에서 되돌리지 못함")
    if not geo or not os.path.exists(geo) or D.sha(geo) != dong_conf["경계"]["sha256"]:
        return stop("행정동 경계 파일이 없거나 정의의 sha256 과 다름")
    try:
        dongs = D.load_dongs(geo, D.read_csv(os.path.join(root, "data", "codes", "sigungu.csv")), dong_conf)
        places = D.Places(dongs)
        std, small_rows = D.read_csv(os.path.join(standard, "data", "lbrry", "latest.csv.gz")), D.read_csv(os.path.join(files, "data", "15152519", "latest.csv.gz"))
        tables = stat_tables(stat)
        if not std or not small_rows or not tables:
            raise ValueError("도서관 표준데이터·작은도서관 목록·국가도서관통계 결과표 가운데 못 읽은 것이 있음")
        pub, small, _ = D.libraries(std, D.read_csv(os.path.join(root, "data", "reading-rooms", "list.csv")), small_rows, D.read_csv(os.path.join(files, "data", "15072611", "latest.csv.gz")), places, dongs, dong_conf)
        D.same_building(pub, dong_conf, standard, places, dongs)
        targets = public_targets(tables, std, pub, dongs, small_rows, dong_conf)
        cache = {r["주소열쇠"]: r for r in D.read_csv(pa)}
    except (OSError, EOFError, ValueError, KeyError) as e:
        return stop(type(e).__name__ + (f" {e}" if type(e) is ValueError else ""))
    marks = marks_of(std, conf, dong_conf)
    known = {}   # 표준데이터가 좌표를 아는 공립 작은도서관은 묻지 않는다
    for p in small:
        known.setdefault(dongs[p["동"]]["시"] + (p["이름"],), []).append(p)
    todo, no_number = [(a, "기준점") for a, _, _ in marks] + [(t["주소"], "공공") for t in targets if not t["아는 곳"] and t["주소"]], 0
    late = []
    for r in small_rows:
        a = D.road_address(r["주소"])
        if not a:
            no_number += 1
            continue
        c = D.address(r["주소"])[:2]
        if len(known.get(c + (D.lib_name(r["도서관명"]),), [])) != 1:
            late.append((c != tuple(conf["먼저 물을 곳"]), r["운영주체"] != "공립", a))   # 부천, 공립, 사립 차례
    todo += [(a, "작은") for _, _, a in sorted(late)]
    first = " ".join(conf["먼저 물을 곳"]) + " "
    todo += [(a, "협력") for a in sorted(set(P.ask_addresses(D.read_json(os.path.join(root, P.CONF)) or {"갈래": []}, standard, files)), key=lambda a: (not a.startswith(first), a))]
    again = (dt.date.fromisoformat(today) - dt.timedelta(days=conf["못 찾은 주소를 다시 묻는 날"])).isoformat()
    want, queue = {}, []
    for a, kind in todo:
        k = D.addr_key(a)
        if k in want:
            continue
        want[k] = kind
        c = cache.get(k)
        if c is None or (c["결과"] != FOUND and c["물은 날"] < again):
            queue.append((k, a, kind))
    api = Sgis(get, key, secret, wait, conf["쉬는 시간(초)"] if pause is None else pause)
    t0, fails, row_bad, asked, why = clock(), {}, 0, 0, ""
    try:
        if queue:
            api.login()
    except (RuntimeError, ValueError, OSError) as e:
        return stop("SGIS 인증 못 함 " + B.hide(str(e), api.hidden())[:60])

    def drift():
        return sorted(D.km(y, x, float(c["위도"]), float(c["경도"])) * 1000 for a, y, x in marks for c in [cache.get(D.addr_key(a))] if c and c["결과"] == FOUND)

    for i, (k, a, kind) in enumerate(queue):
        if clock() - t0 > minutes * 60:
            why = "시간 다 됨"
            break
        if row_bad >= conf["연달아 실패하면 멈춤"]:
            why = f"{row_bad}번 연달아 실패해 멈춤"
            break
        if kind != "기준점":
            v = drift()
            if not v or statistics.median(v) > conf["기준점"]["가운데값 문턱(m)"]:   # 좌표를 못 믿으면 나머지를 묻지 않는다
                return stop(f"기준점 {len(marks)}곳 가운데 {len(v)}곳을 찾음, 어긋남 가운데값 {statistics.median(v):.0f}m — 좌표 확인 필요" if v else "기준점을 하나도 못 찾음 — 응답 확인 필요")
        row, bad = locate(api, a, conf, places, dongs, today, kind)
        if bad:
            fails[bad] = fails.get(bad, 0) + 1
            row_bad += 1
            continue
        row_bad, asked = 0, asked + 1
        cache[k] = row
        if (i + 1) % 200 == 0:
            os.makedirs(d, exist_ok=True)
            write_gz(pa, [cache[x] for x in sorted(cache)], ADDR)   # 중간에 끊겨도 받은 데까지
            log(f"물은 주소 {i + 1}/{len(queue)}")
    v = drift()
    if not cache or not v or statistics.median(v) > conf["기준점"]["가운데값 문턱(m)"]:
        return stop("기준점으로 좌표를 확인하지 못함")
    rows = public_rows(targets, cache, places, dongs, pub, conf["같은 관으로 볼 거리(km)"])
    os.makedirs(d, exist_ok=True)
    write_gz(pa, [cache[x] for x in sorted(cache)], ADDR)
    write_gz(pb, sorted(rows, key=lambda r: (r["시도"], r["시군구"], r["이름"], r["도서관코드"])), PUB)
    now = [cache[k] for k in want if k in cache]
    left = sum(1 for k in want if k not in cache)
    agree = [c for c in now if c["결과"] == FOUND and c["SGIS 행정동"]]
    same = sum(1 for c in agree for i in [places.find(float(c["경도"]), float(c["위도"]))] if i is not None and D.dong_name(c["SGIS 행정동"]) == dongs[i]["이름"])
    found_small = [c for c in now if c["갈래"] == "작은"]
    meta = {
        "자료": "도서관 자리(좌표 없는 공공·작은도서관을 주소로 찾음)", "세분화 칸": "지역 기초",
        "원천": "https://sgis.mods.go.kr/developer/html/newOpenApi/api/dataApi/addressBoundary.html",
        "원천 모두": "통계청 SGIS 주소 좌표 변환(geocode), 주소: 국가도서관통계 공공도서관 결과표·전국도서관표준데이터·문화체육관광부 작은도서관 운영 현황(15152519)",
        "정의": "catalog/library_points.json", "만든 방법": "collectors/library_points.py. 번지까지 맞은 것만, UTM-K(EPSG:5179) → 위도·경도, 행정동 경계에 놓아 시군구가 주소와 같은 것만",
        "수집일": today, "기준일": f"국가도서관통계 {tables[0][0]}년 실적, 작은도서관 {D.read_json(os.path.join(files, 'data', '15152519', 'meta.json')).get('기준일', '')}",
        "이용조건": "출처 표시(통계청 SGIS·국립중앙도서관 국가도서관통계시스템·문화체육관광부·공공데이터포털). 사립 작은도서관의 자리가 들어 있어 표는 비공개, 공개 쪽은 셈만",
        "상태": "일부" if left else "성공", "건수": len(rows), "물은 주소 수": len(cache), "이번에 물은 주소": asked, "이번 호출 수": api.calls, "남은 주소": left, **({"멈춘 까닭": why} if why else {}), "실패": fails,
        "공공도서관": {"통계의 관": sum(1 for r in rows if r["통계"]), "표준데이터에만 있고 좌표 없는 관": sum(1 for r in rows if not r["통계"]), "상태": tally(rows, "상태"), "찾은 관의 주소 원천": tally([r for r in rows if r["상태"] == "주소로 찾음"], "주소 원천")},
        "작은도서관": {"목록": len(small_rows), "표준데이터 좌표가 있어 안 물음": len(small_rows) - no_number - len(late), "주소에 번지 없음": no_number, "물을 주소(겹침 뺌)": sum(1 for k in want.values() if k == "작은"), "결과": tally(found_small, "결과")},
        "협력 기관": {"물을 주소(겹침 뺌)": sum(1 for k in want.values() if k == "협력"), "결과": tally([c for c in now if c["갈래"] == "협력"], "결과")},
        "기준점": {"무엇": "표준데이터가 좌표를 준 공공도서관의 주소를 똑같이 물어 두 자리의 거리를 잰 것", "수": len(marks), "찾음": len(v), "가운데값(m)": round(statistics.median(v)), "90%가 드는 거리(m)": round(v[min(len(v) - 1, int(len(v) * .9))]), "200m 안": sum(x <= 200 for x in v)},
        "행정동 맞대 보기": {"무엇": "SGIS 가 준 행정동 이름 ↔ 좌표를 경계에 놓은 행정동", "견준 주소": len(agree), "같음": same},
        **({"비공개로 옮김": old["비공개로 옮김"]} if old.get("비공개로 옮김") else {}),   # 올리기에 실패한 날 move_private.sh 의 hold 가 앞선 모습으로 되돌릴 수 있게
        "쓰는 곳": "collectors/dong_profile.py (읍면동마다 도서관 수·거리), collectors/dong_partners.py (읍면동마다 협력 기관 수)"}
    write_json(os.path.join(d, "meta.json"), meta)
    log(f"도서관 자리: 물은 주소 {asked}, 남은 주소 {left}, 호출 {api.calls}, 기준점 어긋남 가운데값 {meta['기준점']['가운데값(m)']}m, 상태 {meta['상태']}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--geo", required=True)
    ap.add_argument("--stat", required=True, help="국가도서관통계 결과표 폴더(data/libsta_ref/tables, 저장소 밖에 푼 것)")
    ap.add_argument("--standard", default=os.path.join(ROOT, "..", "culture-standard"))
    ap.add_argument("--files", default=os.path.join(ROOT, "..", "culture-files"))
    ap.add_argument("--minutes", type=int, default=60)
    a = ap.parse_args()
    run(a.geo, a.standard, a.files, a.stat, minutes=a.minutes)
