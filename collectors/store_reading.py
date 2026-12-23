"""상가(상권)정보에서 읽고 배우는 곳만 세기: 서점·독서실/스터디 카페·만화방·학원 6종 × 읍면동(행정동), 전국 (2026-12-23).

원천: 소상공인시장진흥공단_상가(상권)정보(공공데이터포털 파일데이터 15083033, 분기, 이용허락범위 제한 없음, 키 없이 받음).
      묶음(zip) 하나에 시도마다 csv 하나(16개, 모두 약 260만 줄). 받은 파일은 임시 폴더에서만 읽고 지운다.
남기는 것은 센 수뿐: 상호·주소·좌표·상가업소번호는 읽어도 저장하지 않는다(번호는 같은 줄을 두 번 세지 않는 데만 씀).

업종은 소분류 '이름'으로 맞추고 코드를 같이 적는다. 이름이 조금 바뀌어도 코드가 그대로고 핵심 낱말이 있으면 센다.
맞은 (코드, 이름)과 수, 비슷한데 안 센 이름과 수는 meta.json 에 모두 적는다.
코드 근거: 상가(상권)정보 업종코드(15067631, 247개 소분류)와 같은 기관 업종 조회 API 응답(데이터기준일자 2023-02-28).

결과(data/store_reading/):
- list.csv                 : 시도·시군구·시군구코드·행정동·행정동코드·업종·수·기준일. 상가가 하나라도 있는 동은 0 도 적는다(없는 동을 보려고)
- by_sigungu.csv           : 시도·시군구·항목·값·기준일(정리층이 읽는 꼴. 부천시 원미구 → 부천시로 더함)
- history.csv              : by_sigungu 와 같은 값을 분기마다 아래에 보탬(지난 분기 줄은 고치지 않음)
- history_<YYYYMM>.csv.gz  : 그 분기의 list.csv(읍면동)
- meta.json
매월 보되 화면의 수정일이 그대로면 내려받지 않는다. 받기 실패·시도 빠짐·앞 판의 절반 미만이면 앞 자료를 그대로 두고 상태에만 적는다.
사용: python3 collectors/store_reading.py [--force] [--accept] [--minutes 40]
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import file_bulk as FB  # noqa: E402
import research as R  # noqa: E402
import spec_fetch as sf  # noqa: E402
import unify as U  # noqa: E402
import unpack as UP  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PK = "15083033"
PAGE = f"https://www.data.go.kr/data/{PK}/fileData.do"
OUT = os.path.join("data", "store_reading")
MAX_ZIP = 2 * 1024 ** 3
MERGED = "전남광주통합특별시"

# (업종, 소분류 이름들, 2023 개편 분류의 코드, 이름이 바뀌어도 있어야 할 낱말)
KINDS = [
    ("서점", ["서점"], "G21301", "서점"),
    ("독서실·스터디카페", ["독서실/스터디 카페"], "R10202", "독서실|스터디"),
    ("만화방", ["만화방"], "N11003", "만화"),
    ("입시·교과학원", ["입시·교과학원"], "P10501", "입시|교과"),
    ("외국어학원", ["외국어학원"], "P10615", "외국어"),
    ("음악학원", ["음악학원"], "P10609", "음악"),
    ("미술학원", ["미술학원"], "P10611", "미술"),
    ("컴퓨터 학원", ["컴퓨터 학원"], "P10627", "컴퓨터"),
    ("전문자격·고시학원", ["전문자격/고시학원"], "P10617", "자격|고시"),
]
NAMES = [k[0] for k in KINDS]
SCHOOLS = [n for n in NAMES if n.endswith("학원")]
SUM = f"학원 {len(SCHOOLS)}종 합계"
CORE = ("서점", "독서실·스터디카페", "입시·교과학원")   # 전국에 하나도 없으면 분류 이름이 바뀐 것
NEAR = re.compile(r"서점|서적|도서|독서|스터디|책|만화|문구|학원|교습|교육학")
PERSON = re.compile(r"인적\s*용역")   # '…(인적용역)'은 가게가 아니라 사람(프리랜서)이라 세지 않는다
NEED = ["상권업종소분류코드", "상권업종소분류명", "시도명", "시군구명", "행정동코드", "행정동명"]
LIST_COLS = ["시도", "시군구", "시군구코드", "행정동", "행정동코드", "업종", "수", "기준일"]
SGG_COLS = ["시도", "시군구", "항목", "값", "기준일"]

HOW = [
    "영업 중으로 원천에 올라 있는 상가업소 수임. 서점 인증제의 지역서점 수, 학원 등록 수, 출판사·서점 조합 통계와 정의가 달라 그대로 견주지 않음",
    "이 저장소의 독립서점·중고서점·아동서점 표와 겹치는 가게가 있어 더하면 안 됨",
    "독서실과 스터디 카페는 원천 분류가 하나라 나눌 수 없음. 무인·신설 가게는 늦게 잡히거나 빠질 수 있음",
    "문구점·대형마트 안 책 매장, 인터넷 서점은 서점에 들지 않음(원천이 주된 업종 하나로 나눔)",
    f"'{SUM}'은 입시·교과, 외국어, 음악, 미술, 컴퓨터, 전문자격·고시만 더한 것. 요가·태권도·운전·기술 학원과 '(인적용역)' 줄은 뺌",
    "읍면동은 행정동. 수 0 은 '그 동에 다른 상가는 있으나 이 업종은 없음'. 상가가 하나도 없는 동은 줄이 없음",
    "행정구역 개편으로 이름이 바뀐 곳은 지금 이름으로 적음(전남광주통합특별시, 인천 제물포구·서해구). 원천이 옛 이름이면 인천 영종구·검단구 몫은 나누지 못함. history 의 지난 분기는 그때 이름 그대로라 해를 이어 볼 때 이름을 맞춰야 함",
    "원천이 가게 목록을 만드는 방법을 바꾸면 수가 크게 달라질 수 있어 분기 사이 차이를 개업·폐업 수로 읽지 않음",
]


class Kept(Exception):
    """이번 판을 쓰지 않는 까닭."""


# ---------- 업종 ----------
def key(s):
    return re.sub(r"[\s·ㆍ・/.,]+", "", s or "")


BY_NAME = {key(n): k[0] for k in KINDS for n in k[1]}
BY_CODE = {k[2]: (k[0], re.compile(k[3])) for k in KINDS}


def kind_of(code, name):
    if PERSON.search(name or ""):
        return ""
    hit = BY_NAME.get(key(name))
    if hit:
        return hit
    k = BY_CODE.get((code or "").strip())
    return k[0] if k and k[1].search(name or "") else ""


# ---------- 지역 ----------
class Places:
    def __init__(self, code_rows):
        self.codes = U.Codes(code_rows)
        self.known = set(self.codes.by)
        self.sidos = {s for s, _ in self.known}
        self.cities = {}
        for s, g in self.known:
            self.cities.setdefault(s, set()).add(U.norm_sgg(s, g))
        self.memo = {}

    def norm(self, sido, sgg):
        """원천 이름 → (시도, 시군구(구까지), 시군구(시로 묶음), 시군구코드). 옛 이름은 지금 이름으로."""
        k = (sido, sgg)
        if k not in self.memo:
            s, g = U.norm_sido(sido), re.sub(r"\s+", " ", (sgg or "").strip())
            if s == "세종특별자치시":
                g = s
            if s in ("광주광역시", "전라남도") and (MERGED, g) in self.known:
                s = MERGED
            g = U.LEGACY.get((s, g), g)
            self.memo[k] = (s, g, U.norm_sgg(s, g), self.codes.by.get((s, g), ""))
        return self.memo[k]


def missing(places, seen):
    """(빠진 시도, 빠진 시군구). 시도는 통째로 없거나 시군구가 셋 이상·10% 넘게 비면 빠진 것으로 본다."""
    sido, sgg = [], []
    for s in sorted(places.cities):
        want = places.cities[s]
        gone = sorted(want - seen.get(s, set()))
        sgg += [f"{s} {g}" for g in gone]
        if len(gone) == len(want) or (len(gone) >= 3 and len(gone) > len(want) * 0.1):
            sido.append(s)
    return sido, sgg


# ---------- 내려받기(큰 파일이라 메모리에 두지 않는다) ----------
class OnDisk:
    """research.fetch_file 이 앞부분만 들여다보고(b[:300]) 그대로 돌려주게 하는 껍데기."""
    def __init__(self, path, size, sha):
        self.path, self.size, self.sha = path, size, sha

    def __getitem__(self, s):
        with open(self.path, "rb") as f:
            return f.read(s.stop)


def save_stream(src, path, limit=MAX_ZIP):
    h, n = hashlib.sha256(), 0
    with open(path, "wb") as f:
        while True:
            b = src.read(1 << 20)
            if not b:
                break
            n += len(b)
            if n > limit:
                raise ValueError("내려받는 크기 한도 넘음")
            h.update(b)
            f.write(b)
    return OnDisk(path, n, h.hexdigest()[:16])


def http_open(url, timeout=120):
    return urllib.request.urlopen(urllib.request.Request(url, headers=sf.UA), timeout=timeout)


def disk_get(folder, opener=http_open):
    def get(url, timeout=120):
        with opener(url, timeout=timeout) as r:
            want = r.headers.get("Content-Length") if getattr(r, "headers", None) else None
            b = save_stream(r, os.path.join(folder, "store.zip"))
        if want and want.isdigit() and int(want) != b.size:
            raise OSError(f"중간에 끊김({b.size}/{want})")
        return b
    return get


def again(fn, tries=4, wait=(10, 30, 60), sleep=time.sleep):
    for i in range(tries):
        try:
            return fn()
        except Exception:  # noqa: BLE001 — 망 요청은 쉬었다가 다시
            if i == tries - 1:
                raise
            sleep(wait[min(i, len(wait) - 1)])


# ---------- 세기 ----------
MONTH = re.compile(r"(20\d{2})(0[1-9]|1[0-2])(?:[0-3]\d)?(?!\d)")


def month_of(name):
    m = MONTH.findall(name)
    return "".join(m[-1]) if m else ""


def month_end(ym):
    y, m = int(ym[:4]), int(ym[4:6])
    return (dt.date(y + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()


def count(src, places, log=print):
    """묶음 → 센 것. 상호·주소·좌표 칸은 아예 꺼내지 않는다."""
    errors, per = [], {}
    for name, cols, rows in UP.tables(src, errors=errors):
        if not set(NEED) <= set(cols):
            if set(NEED) & set(cols):   # 안내문 같은 딸린 파일은 오류로 보지 않는다
                errors.append(f"{name}: 칸 없음 {[c for c in NEED if c not in cols]}")
            continue
        c = per.setdefault(month_of(name), {"수": {}, "동": set(), "시군구": {}, "센 업종": {}, "비슷": {}, "줄": 0, "짧은 줄": 0, "겹친 줄": 0, "표": [], "모르는 곳": {}, "번호": set()})
        at = [cols.index(x) for x in NEED]
        idc = cols.index("상가업소번호") if "상가업소번호" in cols else None
        n, last, before = 0, max(at), c["줄"]
        try:
            for r in rows:
                n += 1
                if len(r) <= last:
                    c["짧은 줄"] += 1
                    continue
                code, kind, sido, sgg, dcode, dong = (r[j].strip() for j in at)
                p = places.norm(sido, sgg)
                if not p[3]:
                    c["모르는 곳"][p[:2]] = c["모르는 곳"].get(p[:2], 0) + 1
                spot = (p[0], p[1], p[3], dong or "(동 미상)", dcode)
                c["동"].add(spot)
                c["시군구"].setdefault(p[0], set()).add(p[2])
                k = kind_of(code, kind)
                if not k:
                    if NEAR.search(kind):
                        c["비슷"][(code, kind)] = c["비슷"].get((code, kind), 0) + 1
                    continue
                if idc is not None and r[idc]:
                    if r[idc] in c["번호"]:
                        c["겹친 줄"] += 1
                        continue
                    c["번호"].add(r[idc])
                c["수"][(spot, k)] = c["수"].get((spot, k), 0) + 1
                t = (code, kind, k)
                c["센 업종"][t] = c["센 업종"].get(t, 0) + 1
        except (OSError, ValueError, csv.Error, EOFError) as e:
            errors.append(f"{name}: {n}줄 뒤 {type(e).__name__} {str(e)[:80]}")
        except Exception as e:  # noqa: BLE001 — zlib.error·BadZipFile 등 한 표가 깨져도 나머지는 센다
            errors.append(f"{name}: {n}줄 뒤 {type(e).__name__}")
        c["줄"] = before + n
        c["표"].append(name)
        log(f"{name}: {n}줄")
    if not per:
        raise Kept("상가 표를 찾지 못함" + (f" ({errors[0]})" if errors else ""))
    ym = max(per)   # 묶음에 지난 분기가 섞여 있으면 가장 새 분기만
    c = per[ym]
    c.pop("번호")
    side = [e for e in errors if re.search(r"\.(xlsx|txt|dbf): ", e)]   # 딸린 문서가 안 열린 것은 자료 문제가 아님
    c["딸린 파일"] = side
    return ym, c, [e for e in errors if e not in side]


def rows_of(c, places, day):
    lst, sgg = [], {}
    for s, gs in c["시군구"].items():
        for g in gs:
            if g:
                sgg[(s, g)] = dict.fromkeys(NAMES, 0)
    for spot in sorted(c["동"]):
        s, g, code, dong, dcode = spot
        for k in NAMES:
            n = c["수"].get((spot, k), 0)
            lst.append(dict(zip(LIST_COLS, [s, g, code, dong, dcode, k, n, day])))
            city = U.norm_sgg(s, g)
            if city:
                sgg[(s, city)][k] += n
    by = []
    for (s, g), v in sorted(sgg.items()):
        v = {**v, SUM: sum(v[k] for k in SCHOOLS)}
        by += [{"시도": s, "시군구": g, "항목": f"{k} 수" if k != SUM else k, "값": n, "기준일": day} for k, n in v.items()]
    return lst, by


# ---------- 저장 ----------
def write_csv(path, rows, cols):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def write_gz(path, rows, cols):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)
    with open(path, "wb") as f:
        f.write(gzip.compress(buf.getvalue().encode("utf-8-sig"), mtime=0))


def add_history(out, ym, lst, by, day):
    """가장 새 분기(처음이거나 같은 분기를 고쳐 낸 것)만 쓰고, 그보다 앞선 분기는 건드리지 않는다."""
    p = os.path.join(out, "history.csv")
    old = []
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig", newline="") as f:
            old = list(csv.DictReader(f))
    if any(r["기준일"] > day for r in old):
        return False
    write_csv(p, [r for r in old if r["기준일"] != day] + by, SGG_COLS)
    write_gz(os.path.join(out, f"history_{ym}.csv.gz"), lst, LIST_COLS)
    return True


def load_meta(out):
    try:
        with open(os.path.join(out, "meta.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_meta(out, meta):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)


def good(m):
    """앞 판이 온전한 자료인지(그 뒤 받기가 실패해 상태가 바뀌었어도)."""
    return m.get("온전한 판") is True


def keep(out, prev, why, today, log):
    """앞 자료를 그대로 두고 상태에만 적는다."""
    base = dict(prev) if prev.get("기준일") else {"자료": TITLE, "원천": PAGE, "원천 번호": PK, "수집일": today, "기준일": "", "건수": 0}
    base.update({"상태": f"앞 판 그대로({today} 새로 못 받음)" if good(prev) else ("일부" if prev.get("건수") else "실패"), "마지막 확인": today, "이번에 못 쓴 까닭": why[:300]})
    save_meta(out, base)
    log(f"::warning::상가 정보: {why[:200]}")
    return base


TITLE = "상가(상권)정보 중 서점·독서실·스터디카페·만화방·학원 수(읍면동, 센 수만)"


# ---------- 실행 ----------
def run(root=ROOT, get=R.http_get, post=R.http_post, opener=http_open, today=None, force=False, accept=False, minutes=40, log=print, sleep=time.sleep):
    today = today or dt.date.today().isoformat()
    out = os.path.join(root, OUT)
    prev = load_meta(out)
    try:
        with FB.item_limit(int(minutes * 60)), tempfile.TemporaryDirectory() as tmp:
            page = again(lambda: get(PAGE), sleep=sleep).decode("utf-8", "replace")
            fields = sf.parse_page(page)["항목"]
            edited = (re.search(r"20\d{2}-\d{2}-\d{2}", fields.get("수정일", "")) or [""])[0]
            lic = re.sub(r"\s+", " ", fields.get("이용허락범위", "")).strip()[:60]
            if lic and FB.no_derivative(lic):
                raise Kept(f"이용조건이 바뀜: {lic}")
            if not force and edited and good(prev) and prev.get("원천 수정일") == edited:
                prev.update({"상태": "성공", "마지막 확인": today})
                prev.pop("이번에 못 쓴 까닭", None)
                save_meta(out, prev)
                log(f"원천 수정일 {edited} 그대로 — 받지 않음")
                return prev

            def fetch():
                b, how = R.fetch_file(PAGE, get=disk_get(tmp, opener), post=post, raw=page)
                if b is None:
                    raise Kept(f"받기 실패: {how}")
                return b
            b = again(fetch, tries=3, sleep=sleep)
            if not UP.is_bundle(b.path):
                raise Kept("받은 것이 압축 묶음이 아님")
            places = Places(U.build_codes(root))
            ym, c, errors = count(b.path, places, log)
    except (Exception, FB.ItemTimeout) as e:  # noqa: BLE001 — 어떤 실패에도 앞 자료를 지키고 다른 단계를 막지 않는다
        return keep(out, prev, str(e) if isinstance(e, (Kept, FB.ItemTimeout)) else f"{type(e).__name__}: {str(e)[:150]}", today, log)

    day = month_end(ym) if ym else edited or today
    lst, by = rows_of(c, places, day)
    totals = {k: sum(n for (_, x), n in c["수"].items() if x == k) for k in NAMES}
    total = sum(totals.values())
    gone, gone_sgg = missing(places, c["시군구"])
    bad = [f"시도 빠짐 {', '.join(gone)}"] if gone else []
    bad += [f"한 곳도 없는 업종 {', '.join(z)}"] if (z := [k for k in CORE if not totals[k]]) else []
    bad += [f"깨진 표 {len(errors)}개({errors[0]})"] if errors else []
    if good(prev) and not accept:
        if total < prev.get("건수", 0) * 0.5:
            bad.append(f"건수가 앞 판의 절반 미만({prev['건수']} → {total})")
        if day < prev.get("기준일", ""):
            bad.append(f"앞 판보다 옛 분기({day})")
        if bad:
            return keep(out, prev, " / ".join(bad), today, log)
    if not total:
        return keep(out, prev, " / ".join(bad) or "센 것이 없음", today, log)

    code_of = {k[0]: k[2] for k in KINDS}
    meta = {
        "자료": TITLE, "원천": PAGE, "원천 이름": "소상공인시장진흥공단_상가(상권)정보", "원천 번호": PK, "수집일": today, "기준일": day, "원천 수정일": edited,
        "마지막 확인": today, "이용조건": f"공공데이터포털 이용허락범위 {(lic or '제한 없음').replace('이용허락범위', '').strip()}(출처: 소상공인시장진흥공단)",
        "상태": "일부" if bad else "성공", "온전한 판": not bad, "건수": total, "업종별 수": totals, "지문": b.sha, "크기": b.size,
        "읽은 줄": c["줄"], "읽은 표": sorted(c["표"]), "시군구 수": len({(r["시도"], r["시군구"]) for r in by}), "행정동 수": len(c["동"]),
        "분류 목록": [{"소분류코드": a, "소분류명": n, "센 업종": k, "수": v, **({} if code_of[k] == a else {"주의": f"알던 코드({code_of[k]})와 다름"})}
                  for (a, n, k), v in sorted(c["센 업종"].items())],
        "비슷하지만 안 센 분류": [{"소분류코드": a, "소분류명": n, "수": v} for (a, n), v in sorted(c["비슷"].items())],
        "빠진 시도": gone, "빠진 시군구": gone_sgg, "코드 못 붙인 곳": {" ".join(k): v for k, v in sorted(c["모르는 곳"].items())},
        "칸 모자란 줄": c["짧은 줄"], "번호가 겹쳐 한 번만 센 줄": c["겹친 줄"], "오류": (bad + errors + c["딸린 파일"])[:30],
        "저장방식": "읍면동·시군구마다 센 수만. 상호·주소·좌표·상가업소번호는 저장하지 않음", "읽는 법": HOW,
    }
    if good(prev) and prev.get("업종별 수"):
        meta["앞 판과 견줌"] = {"앞 기준일": prev.get("기준일"), **{k: totals[k] - prev["업종별 수"].get(k, 0) for k in NAMES}}
    os.makedirs(out, exist_ok=True)
    write_csv(os.path.join(out, "list.csv"), lst, LIST_COLS)
    write_csv(os.path.join(out, "by_sigungu.csv"), by, SGG_COLS)
    if not bad:
        add_history(out, ym or day[:7].replace("-", ""), lst, by, day)
    save_meta(out, meta)
    log(json.dumps({k: meta[k] for k in ("상태", "기준일", "건수", "업종별 수", "행정동 수", "오류")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="수정일이 그대로여도 다시 받음")
    ap.add_argument("--accept", action="store_true", help="앞 판과 크게 달라도 새 판을 씀(분류 개편을 사람이 확인했을 때)")
    ap.add_argument("--minutes", type=float, default=40)
    a = ap.parse_args()
    run(force=a.force, accept=a.accept, minutes=a.minutes)
