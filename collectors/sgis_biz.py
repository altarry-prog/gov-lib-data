"""읍면동마다 책·배움·문화·여가·돌봄 업종의 사업체 수와 종사자 수, 2017년부터 해마다 (2026-12-26).

  SGIS_KEY=… SGIS_SECRET=… python3 collectors/sgis_biz.py [--minutes 80] [--years 2024,2023]

왜: 유치원처럼 주소가 든 공개 목록이 없는 기관은 읍면동 협력 기관 표(collectors/dong_partners.py)에 넣지 못했고, 동네의 서점·학원·독서실이 해마다 어떻게 바뀌었는지 볼 자료가 없었다.
원천: 전국사업체조사(국가데이터처) → SGIS 통계지리정보서비스 OpenAPI stats/company.json(키 SGIS_KEY·SGIS_SECRET). 업종·해·차수의 정의는 catalog/sgis_biz.json.
- 읍면동: 시도(17)마다 low_search=2 로, 시군구는 low_search=1 로 묻는다. 원천은 지난 해 값도 지금 읍면동에 맞춰 준다.
- 맞대기: 응답에 함께 오는 시도 전체 수(all_corp_cnt)와 읍면동 합이 다르면 그 업종은 그 해에 싣지 않는다(빈칸).
- 0 과 빈칸: 물음에는 답했는데 줄이 없는 읍면동은 사업체가 없는 것이라 0. 답을 못 받은 업종은 그 해 칸이 모두 빈칸이고 다음 실행에 다시 묻는다.
- 원천이 알려 주지 않는 수(N/A)는 빈칸. 종사자 수는 사업체가 아주 적은 곳마다, 사업체 수는 사람이 거의 안 사는 몇 곳만 그렇다. 시군구 종사자 수는 원천의 시군구 값을 쓴다(읍면동을 더하면 알려 주지 않은 곳이 빠진다).
결과(data/sgis_biz/)
- emd_<연도>.csv        : 읍면동마다 한 줄(시도·시군구·읍면동·행정기관코드·SGIS코드 + 업종마다 사업체 수와 종사자 수)
- by_sigungu_year.csv   : 시군구 × 해(구가 있는 시는 구를 더한 시 한 줄)
- by_sigungu.csv        : 가장 새 해의 사업체 수(시도·시군구·항목·값·기준일. 정리층이 읽는 꼴)
- columns.csv, meta.json
한 번 다 받은 해는 다시 묻지 않는다. 시간이 다 되면 받은 데까지 쓰고 '남은 물음'을 meta 에 적는다(워크플로가 이어서 부른다).
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sgis_pop as S  # noqa: E402  인증·망 요청
import store_reading as SR  # noqa: E402  옛 이름 → 지금 이름, 구 → 시
import unify as U  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CONF = os.path.join("catalog", "sgis_biz.json")
OUT = os.path.join("data", "sgis_biz")
PATH = "stats/company.json"
KEYS = ["연도", "시도", "시군구", "읍면동", "행정기관코드", "SGIS코드"]
SGG_KEYS = ["연도", "시도", "시군구"]
EMPTY = ("-100", -100)          # 검색 결과 없음
HIDDEN = 4                      # 원천이 사업체 수를 'N/A' 로 적은 읍면동(사람이 거의 안 사는 민통선 안 면 등)에 있을 수 있는 가장 많은 수
NO_TOKEN = ("-401", -401)       # 토큰이 끝남


class NoAnswer(Exception):
    """원천이 답을 주지 않음(0 이 아니다)."""


def squash(s):
    return re.sub(r"[\W_]+", "", s or "")


def corp(n):
    return f"{n} 사업체 수(곳)"


def work(n):
    return f"{n} 종사자 수(명)"


def num(v):
    """원천 값 → 정수. 'N/A' 와 빈 값은 None."""
    s = str(v if v is not None else "").replace(",", "").strip()
    return int(s) if s.isdigit() else None


# ---------- 원천 ----------
class Source:
    def __init__(self, get, key, secret, wait=3):
        self.get, self.key, self.secret, self.wait = get, key, secret, wait
        self.lock, self.tok, self.asked = threading.Lock(), S.token(get, key, secret, wait=wait), 0

    def renew(self, old):
        with self.lock:
            if self.tok == old:
                self.tok = S.token(self.get, self.key, self.secret, wait=self.wait)

    def ask(self, path, **q):
        """결과 줄. 검색 결과가 없으면 빈 목록, 그 밖의 오류는 NoAnswer."""
        for _ in range(2):
            tok = self.tok
            self.asked += 1
            try:
                d = S.call(self.get, path, wait=self.wait, hide=(tok, self.key, self.secret), accessToken=tok, **q)
            except Exception as e:  # noqa: BLE001 — 망 오류는 이 물음만 건너뛴다
                raise NoAnswer(str(e)[:80]) from None
            c = d.get("errCd")
            if c in (0, "0"):
                r = d.get("result")
                if not isinstance(r, list):
                    raise NoAnswer("결과가 목록이 아님")
                return r
            if c in EMPTY:
                return []
            if c in NO_TOKEN:
                self.renew(tok)
                continue
            raise NoAnswer(f"{c} {str(d.get('errMsg'))[:60]}")
        raise NoAnswer("인증이 풀림")


def deg_of(conf, year):
    return next((d["차수"] for d in conf["차수"] if d["부터"] <= year <= d["까지"]), None)


def check_names(src, conf, deg):
    """원천의 업종 이름이 정의와 다른 업종 {이름: 까닭}. 물어보지 못한 업종도 이번에는 받지 않는다."""
    bad, seen = {}, {}
    for k in conf["업종"]:
        if not k["코드"]:
            continue
        up = k["코드"][:-1]
        if up not in seen:
            try:
                seen[up] = {str(r.get("class_code")): r.get("class_nm", "") for r in src.ask("stats/industrycode.json", class_deg=deg, class_code=up)}
            except NoAnswer as e:
                seen[up] = e
        if isinstance(seen[up], NoAnswer):
            bad[k["이름"]] = f"업종 이름을 못 물음({seen[up]})"
        elif squash(seen[up].get(k["코드"])) != squash(k["원천 이름"]):
            bad[k["이름"]] = f"원천 이름이 정의와 다름({seen[up].get(k['코드']) or '없음'})"
    return bad


def fits(vals, want):
    """읍면동 수를 더한 것이 원천의 합과 맞나. 원천이 수를 안 알려 준 곳(None)이 있으면 한 곳에 HIDDEN 을 넘지 않게 모자란 것까지 맞다고 본다."""
    gap = want - sum(v for v in vals if v is not None)
    return 0 <= gap <= HIDDEN * sum(v is None for v in vals)


def by_dong(rows):
    """원천 줄 → {SGIS코드: (이름, 사업체, 종사자)}. 시도 전체 수와 합이 다르면 NoAnswer."""
    out = {}
    for r in rows:
        cd = str(r.get("adm_cd") or "")
        if len(cd) != 8:
            raise NoAnswer(f"읍면동 줄이 아님({cd})")
        out[cd] = (str(r.get("adm_nm") or ""), num(r.get("corp_cnt")), num(r.get("tot_worker")))
    want = num(rows[0].get("all_corp_cnt")) if rows else None
    if want is not None and not fits([v[1] for v in out.values()], want):
        raise NoAnswer(f"읍면동 합 {sum(v[1] or 0 for v in out.values())} 이 시도 수 {want} 와 다름")
    return out


# ---------- 지역 ----------
class Names:
    """SGIS 코드·이름 → 지금 이름(시도·시군구)과 행정기관코드(data/dong_profile/profile.csv)."""
    def __init__(self, root):
        self.places = SR.Places(read_csv(os.path.join(root, "data", "codes", "sigungu.csv")))
        self.by_code, self.by_name, self.home = {}, {}, {}
        for r in read_csv(os.path.join(root, "data", "dong_profile", "profile.csv")):
            c, dong = r["행정기관코드"], self.flat(r["읍면동"])
            self.by_code[r["SGIS코드"]] = (dong, c)
            self.by_name.setdefault((r["시도"], U.norm_sgg(r["시도"], r["시군구"]), dong), set()).add(c)
            self.home[c] = (r["시도"], r["시군구"])

    @staticmethod
    def flat(s):
        return re.sub(r"[\s·ㆍ.,]", "", s or "")

    def code(self, sgis, sido, city, dong, split=False):
        """이름까지 같은 SGIS 코드가 먼저, 아니면 같은 시에 하나뿐인 이름(여러 구로 갈라진 옛 구는 그 시도에 하나뿐인 이름). 아니면 빈칸."""
        k = self.by_code.get(sgis)
        if k and k[0] == self.flat(dong):
            return k[1]
        c = self.by_name.get((sido, city, self.flat(dong))) or set()
        if not c and split:
            c = set().union(*(v for (s, _, d), v in self.by_name.items() if (s, d) == (sido, self.flat(dong))))
        return next(iter(c)) if len(c) == 1 else ""

    def settle(self, dongs, sggs, sido_names):
        """{읍면동 SGIS코드: (시도, 시군구, 행정기관코드)}. 행정기관코드를 알면 지금 시군구를 쓴다(옛 인천 중구의 읍면동이 제물포구와 영종구로 갈린다)."""
        out, near = {}, {}
        for cd, v in dongs.items():
            old = sggs.get(cd[:5], ("",))[0]
            sido, full, city, _ = self.places.norm(sido_names[cd[:2]], old)
            c = self.code(cd, sido, city, v[0], split=(sido, old) in U.LEGACY)
            out[cd] = (*self.home.get(c, (sido, full)), c)
            if c:
                near.setdefault(cd[:5], set()).add(out[cd][:2])
        for cd, v in out.items():        # 코드를 모르는 읍면동은 같은 원천 시군구의 이웃을 따른다(이웃이 갈리면 원천 이름 그대로)
            if not v[2] and len(near.get(cd[:5], ())) == 1:
                out[cd] = (*next(iter(near[cd[:5]])), "")
        return out


# ---------- 파일 ----------
def read_csv(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(p, cols, rows):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, p)


def got_items(rows, conf):
    """이미 받은 업종: 그 칸에 값이 하나라도 있는 것(다 못 받은 업종은 모두 빈칸이다)."""
    return {k["이름"] for k in conf["업종"] if any(r.get(corp(k["이름"])) not in (None, "") for r in rows)}


# ---------- 한 해 ----------
def one_item(src, year, code, sidos, pool):
    """업종 하나, 한 해. ({읍면동코드: (이름, 사업체, 종사자)}, {시군구코드: (이름, 사업체, 종사자)})"""
    q = {"year": year, **({"class_code": code} if code else {})}

    def sido(c):
        d = by_dong(src.ask(PATH, adm_cd=c, low_search=2, **q))
        g = {str(r.get("adm_cd") or ""): (str(r.get("adm_nm") or ""), num(r.get("corp_cnt")), num(r.get("tot_worker"))) for r in (src.ask(PATH, adm_cd=c, low_search=1, **q) if d else [])}
        if any(len(k) != 5 for k in g):
            raise NoAnswer("시군구 줄이 아님")
        return d, g
    dongs, sgg, err = {}, {}, None
    for j in [pool.submit(sido, c) for c in sidos]:     # 하나가 안 되면 업종 전체를 버리되, 돌고 있는 물음은 끝까지 거둔다
        try:
            d, g = j.result()
            dongs.update(d)
            sgg.update(g)
        except NoAnswer as e:
            err = err or e
    if err:
        raise err
    add = {}
    for cd, v in dongs.items():
        add.setdefault(cd[:5], []).append(v[1])
    for g in {**add, **sgg}:
        n = sgg.get(g, ("", 0, 0))[1]
        if n is not None and not fits(add.get(g, []), n):
            raise NoAnswer(f"읍면동을 더한 것이 원천의 시군구 수와 다름({g}: {sum(v or 0 for v in add.get(g, []))} / {n})")
    return dongs, sgg


def year_tables(year, conf, data, base, names, sido_names, old, old_sgg):
    """이번에 받은 업종(data)을 앞서 받은 표에 얹는다. (읍면동 줄, 시군구 줄)"""
    kept, out = {r["SGIS코드"]: r for r in old}, []
    dongs, sggs = base
    where = names.settle(dongs, sggs, sido_names)
    cities, spread = {}, {}
    for cd in sorted(dongs):
        sido, full, code = where[cd]
        city = (sido, U.norm_sgg(sido, full))
        cities.setdefault(city, []).append(cd)
        spread.setdefault(cd[:5], set()).add(city)
        r = dict(zip(KEYS, [year, sido, full, dongs[cd][0], code, cd]))
        for k in conf["업종"]:
            n = k["이름"]
            if n in data:
                v = data[n][0].get(cd, ("", 0, 0))
                r[corp(n)], r[work(n)] = ("" if x is None else x for x in v[1:])
            else:
                r[corp(n)], r[work(n)] = (kept.get(cd, {}).get(c(n), "") for c in (corp, work))
        out.append(r)
    was, sg = {(r["시도"], r["시군구"]): r for r in old_sgg}, []
    for city, cds in sorted(cities.items()):
        r, src = {"연도": year, "시도": city[0], "시군구": city[1]}, sorted({c[:5] for c in cds})
        clean = all(len(spread[g]) == 1 for g in src)      # 원천의 시군구가 통째로 이 시에 드나
        for k in conf["업종"]:
            n = k["이름"]
            if n in data:
                d, g = data[n]
                vs = [g.get(c, ("", 0, 0)) for c in src] if clean else [d.get(c, ("", 0, 0)) for c in cds]
                for i, c in ((1, corp), (2, work)):
                    r[c(n)] = "" if any(v[i] is None for v in vs) else sum(v[i] for v in vs)
            else:
                r[corp(n)], r[work(n)] = (was.get(city, {}).get(c(n), "") for c in (corp, work))
        sg.append(r)
    return out, sg


def run(root=ROOT, key=None, secret=None, get=S.http_get, years=None, minutes=80, today=None, log=print, wait=3, threads=3, clock=time.time):
    key, secret = key or os.environ.get("SGIS_KEY", ""), secret or os.environ.get("SGIS_SECRET", "")
    today = today or dt.date.today()
    out = os.path.join(root, OUT)
    os.makedirs(out, exist_ok=True)
    mp = os.path.join(out, "meta.json")
    try:
        with open(mp, encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        meta = {}

    def fail(state, note=""):       # 앞서 받은 표와 meta 는 그대로 두고 까닭만 적는다
        m = {**meta, "이번에 새로 받은 업종": 0, "마지막 실패": {"상태": state, "날짜": today.isoformat(), "비고": note[:200]}}
        m.setdefault("상태", state)
        with open(mp, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=1)
        log(f"{state} {note[:200]}")
        return m
    if not (key and secret):
        return fail("키 없음")
    with open(os.path.join(root, CONF), encoding="utf-8") as f:
        conf = json.load(f)
    cols = [c(k["이름"]) for k in conf["업종"] for c in (corp, work)]
    years = sorted(years or range(conf["첫 해"], today.year), reverse=True)
    t0 = clock()
    try:
        src = Source(get, key, secret, wait=wait)
    except Exception as e:  # noqa: BLE001
        return fail("인증 실패" if str(e).startswith("인증 실패") else "접속 실패(망 오류)", str(e))
    names = Names(root)
    whole = conf["업종"][0]["이름"]
    sgg_path = os.path.join(out, "by_sigungu_year.csv")
    all_sgg = read_csv(sgg_path)
    problems, new, late, bad_names = [], 0, [], {}
    with ThreadPoolExecutor(threads) as pool:
        for y in years:
            p = os.path.join(out, f"emd_{y}.csv")
            old = read_csv(p)
            have = got_items(old, conf)
            want = [k for k in conf["업종"] if k["이름"] not in have]
            if not want:
                continue
            if clock() - t0 > minutes * 60:
                late.append(y)
                continue
            deg = deg_of(conf, y)
            if deg not in bad_names:
                bad_names[deg] = check_names(src, conf, deg)
            try:
                top = src.ask(PATH, year=y, low_search=1)
            except NoAnswer as e:
                problems.append(f"{y}: {e}")
                late.append(y)
                continue
            sidos = {str(r.get("adm_cd")): str(r.get("adm_nm") or "") for r in top if len(str(r.get("adm_cd") or "")) == 2}
            if not sidos:
                log(f"{y}년 자료는 원천에 아직 없음")
                continue
            try:
                base = one_item(src, y, "", sorted(sidos), pool)
            except NoAnswer as e:
                problems.append(f"{y} {whole}: {e}")
                late.append(y)
                continue
            data = {whole: base} if whole not in have else {}
            for k in want:
                n = k["이름"]
                if n == whole:
                    continue
                if n in bad_names[deg]:
                    problems.append(f"{y} {n}: {bad_names[deg][n]}")
                    continue
                if clock() - t0 > minutes * 60:
                    late.append(y)
                    break
                try:
                    got = one_item(src, y, k["코드"], sorted(sidos), pool)
                except NoAnswer as e:
                    problems.append(f"{y} {n}: {e}")
                    continue
                if not got[0]:          # 전국에 하나도 없다는 답은 믿지 않는다(코드가 바뀐 것)
                    problems.append(f"{y} {n}: 전국에 하나도 없다고 답함")
                    continue
                if not set(got[0]) <= set(base[0]):
                    problems.append(f"{y} {n}: 모든 업종 표에 없는 읍면동이 있음")
                    continue
                data[n] = got
            if not data:
                continue
            rows, sg = year_tables(y, conf, data, base, names, sidos, old, [r for r in all_sgg if r["연도"] == str(y)])
            write_csv(p, KEYS + cols, rows)
            all_sgg = sorted([r for r in all_sgg if r["연도"] != str(y)] + sg, key=lambda r: (r["시도"], r["시군구"], str(r["연도"])))
            write_csv(sgg_path, SGG_KEYS + cols, all_sgg)
            new += len(data)
            log(f"{y}년: 업종 {len(data)}개 새로 받음, 읍면동 {len(rows)}, 시군구 {len(sg)}, {(clock() - t0) / 60:.0f}분")
    return finish(root, out, mp, meta, conf, cols, years, all_sgg, problems, new, sorted(set(late)), src.asked, today, log)


def finish(root, out, mp, meta, conf, cols, years, all_sgg, problems, new, late, asked, today, log):
    for x in problems[:10]:
        log(f"::warning::{x}")
    files, left = {}, 0
    for f in sorted(os.listdir(out)):
        m = re.fullmatch(r"emd_(\d{4})\.csv", f)
        if m:
            rows = read_csv(os.path.join(out, f))
            n = len(got_items(rows, conf))
            files[m[1]] = {"읍면동": len(rows), "업종": n, "행정기관코드 없는 곳": sum(not r["행정기관코드"] for r in rows)}
            left += len(conf["업종"]) - n
    left += sum(len(conf["업종"]) for y in late if str(y) not in files)
    if not files:
        with open(mp, "w", encoding="utf-8") as f:
            json.dump({**meta, "상태": meta.get("상태", "실패"), "이번에 새로 받은 업종": 0, "받지 못한 것": problems[:40], "수집일": today.isoformat()}, f, ensure_ascii=False, indent=1)
        log("받은 것이 없음")
        return meta
    last = max(files)
    day = f"{last}-12-31"
    latest = [r for r in all_sgg if str(r["연도"]) == last]
    by = [{"시도": r["시도"], "시군구": r["시군구"], "항목": c, "값": r[c], "기준일": day} for r in latest for c in cols[::2] if r.get(c) not in (None, "")]     # 종사자 수는 by_sigungu_year.csv 에
    write_csv(os.path.join(out, "by_sigungu.csv"), ["시도", "시군구", "항목", "값", "기준일"], by)
    rows = read_csv(os.path.join(out, f"emd_{last}.csv"))
    info = []
    for k in conf["업종"]:
        for c, what in ((corp(k["이름"]), "사업체 수"), (work(k["이름"]), "종사자 수")):
            vs = [r[c] for r in rows]
            info.append({"칸": c, "갈래": k["갈래"], "뜻": f"{k['원천 이름'] or '모든 산업'}의 {what}", "산업분류코드": k["코드"], "기준": f"{last}년", "전국 합": sum(int(v or 0) for v in vs) if what == "사업체 수" else "",
                         "빈칸 수": sum(v == "" for v in vs), "0인 곳 수": sum(v == "0" for v in vs), "주의": k.get("주의", "")})
    write_csv(os.path.join(out, "columns.csv"), list(info[0]), info)
    m = {"자료": "읍면동마다 책·배움·문화·여가·돌봄 업종의 사업체 수와 종사자 수(해마다)", "세분화 칸": "대상 인구·지역 기초",
         "원천": "국가데이터처 전국사업체조사 → SGIS 통계지리정보서비스 OpenAPI(사업체통계)", "원천주소": "https://sgis.mods.go.kr/developer/html/newOpenApi/api/dataApi/census.html",
         "호출": [S.API + PATH, S.API + "stats/industrycode.json"], "정의": "catalog/sgis_biz.json", "만든 방법": "collectors/sgis_biz.py. 시도·시군구 수와 읍면동 합이 같은 업종만 실음",
         "수집일": today.isoformat() if new else meta.get("수집일", today.isoformat()), "기준일": f"{last}년 기준(그해 12월 31일)", "이용조건": S.LICENSE, "단위": "읍면동",
         "상태": "일부" if left else "완료", "건수": sum(f["읍면동"] for f in files.values()), "해마다": files, "남은 물음": left, "이번에 새로 받은 업종": new, "이번에 물은 수": asked,
         "받지 못한 것": problems[:40],
         "주의": [f"{conf['끊김']['뜻']}", "사업체는 신고된 업종 하나로 나뉜다. 다른 업종으로 잡혔거나 학교·관청 안에 있는 곳은 빠져 기관 목록의 수와 다르다",
                "빈칸은 원천이 알려 주지 않는 곳(종사자 수는 사업체가 아주 적은 곳, 사업체 수는 사람이 거의 안 사는 몇 곳)이고 0 이 아니다", "지난 해 값도 원천이 지금 읍면동에 맞춰 준 것이다. 행정기관코드가 빈 곳은 그 뒤에 이름이 바뀌었거나 갈라진 읍면동이다",
                "시군구는 지금 이름이다. 구가 갈라지거나 합쳐진 곳(인천)은 읍면동을 지금 구로 옮겨 더했고, 그런 곳의 종사자 수는 읍면동에 빈칸이 하나라도 있으면 빈칸이다"]}
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    log(f"받은 해 {len(files)}, 새로 받은 업종 {new}, 남은 물음 {left}, 받지 못한 것 {len(problems)}")
    return m


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=80)
    ap.add_argument("--years", default="")
    a = ap.parse_args(argv)
    run(minutes=a.minutes, years=[int(y) for y in a.years.split(",") if y.strip()] or None)


if __name__ == "__main__":
    main()
