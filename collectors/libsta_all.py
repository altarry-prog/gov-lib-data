"""국가도서관통계시스템(www.libsta.go.kr) 공공도서관 통계를 전국 시군구·여러 해로 받는다(키 없음).

원천 API: https://www.mcst.go.kr/libsta/nlstatapi/api/v1/stat (year, libGubun, region, city). 2022년 실적부터.
2026-12-17: www.libsta.go.kr 이 www.mcst.go.kr/libsta/ 로 옮겨 갔다. 옛 주소는 301 로 넘기는데 넘긴 주소가
/libsta/libsta/... 로 겹치고 물음표 뒤 한글을 두 번 인코딩(%25EC..)해 404·시간 초과가 났다(작은도서관 354/936 나흘 멈춤) → 새 주소로 바로 부른다.
시군구 목록은 data/population/by_sigungu.csv 에 고정 목록(EXTRA: 인구 파일에서 빠지는 광주·전남·인천 개편 구·세종)을 더한다.
2026-12-01(H24): 인구 파일에 기대다 31곳이 빠져 2025년 1,145관(공표 1,328관)만 받던 문제 → 시도 전체로도 한 번 받아,
시군구 파일에 안 들어간 도서관은 <시도>-(시군구 미확인).csv 로 남겨 합계가 빠지지 않게 하고, meta 에 연도별 시도 합계를 적는다. 도서관 1줄·원래 칸 그대로, 사람 이름·전화 칸만 뺀다.
결과: data/libsta/<연도>/<시도>-<시군구>.csv, data/libsta/by_sigungu.csv(연도·시군구별 도서관 수), meta.json
이미 받은 (연도, 시군구) 는 건너뛴다(최근 해는 다시 받음). 한 번에 --minutes 분까지.
"""
import argparse, csv, datetime as dt, glob, gzip, json, os, sys, time, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402

BASE = os.environ.get("LIBSTA_BASE", "https://www.mcst.go.kr/libsta/nlstatapi/api/v1/")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "libsta")
SHORT = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전",
         "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남",
         "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주"}


class OutOfTime(Exception):
    """시간 예산이 다 됨(실패로 치지 않고 멈춘다)."""


class ProvinceEmpty(Exception):
    """그 해 그 도를 짧은 이름·긴 이름 모두로 시도 전체를 물어도 0관(빈 곳으로 닫지 않고 남은 칸으로 둔다)."""


# 2026-12-19: 작은도서관 2024 는 원천의 '지역' 칸이 긴 이름(경기도·서울특별시·강원도)이다. 원천이 지역을 앞글자로 찾는 듯해
#   '경기'→'경기도'·'서울'→'서울특별시' 는 걸리지만 '경남' 은 '경상남도' 에 안 걸려, 경남·경북·전남·전북·충남·충북 2024 가
#   시군구·시도 전체 모두 0관 → 12-08 '빈 곳'으로 닫혀 meta '성공'이 됐다(검증 12-18 큰 오류). 2022 는 '지역' 이 짧은 이름이라 받음.
#   → 짧은 이름으로 빈 곳이 나오면 시도 전체를 짧은 이름 → 긴 이름 차례로 물어 그 해 그 도의 이름을 정한다.
LONG = {"경남": ["경상남도"], "경북": ["경상북도"], "전남": ["전라남도"], "전북": ["전북특별자치도", "전라북도"],
        "충남": ["충청남도"], "충북": ["충청북도"], "강원": ["강원특별자치도", "강원도"], "제주": ["제주특별자치도"]}


def get_json(name, params, timeout=60):
    u = BASE + name + "?" + urllib.parse.urlencode(params)
    for i in range(3):   # 2026-12-17: 새 주소는 한 번에 30초쯤 걸리고 가끔 끊긴다 → 세 번(5·15초 쉬고)
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data libsta", "Accept": "application/json"}), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(5 + 10 * i)


def rows_of(d):
    if isinstance(d, dict):
        for k in ("result", "data", "list", "items"):
            v = d.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                for vv in v.values():
                    if isinstance(vv, list):
                        return vv
    return d if isinstance(d, list) else []


# 2026-12-07 H25: 공공 말고 작은도서관(003)·장애인도서관(004)도 같은 API 로(코드는 부천·경기로 확인: 003 '구분: 작은', 004 '구분: 시각')
KINDS = {"public": ("LIBTYPE000002001", "공공도서관", "libsta"), "small": ("LIBTYPE000002003", "작은도서관", "libsta_small"),
         "disabled": ("LIBTYPE000002004", "장애인도서관", "libsta_disabled")}
# 작은도서관은 아파트·개인 공간에 있는 사립이 많아 주소·우편번호도 뺀다(개인을 가리키는 위치 금지). 시군구만 남김
EXTRA_DROP = {"small": ("주소", "ZIP", "우편번호")}


def stat(year, region, city, get=get_json, size=100, gubun="LIBTYPE000002001"):
    out = []
    for page in range(1, 30):
        rows = rows_of(get("stat", {"year": year, "libGubun": gubun, "region": region, "city": city, "page": page, "size": size}))
        if any(not isinstance(r, dict) for r in rows):
            raise ValueError("통계 행 형식 오류")
        out.extend(rows)
        if len(rows) < size:
            break
        time.sleep(0.4)
    else:
        raise ValueError("29쪽까지 가득 차 마지막 쪽 확인 불가")
    return out


EXTRA = {"광주": ["동구", "서구", "남구", "북구", "광산구"],
         "전남": ["목포시", "여수시", "순천시", "나주시", "광양시", "담양군", "곡성군", "구례군", "고흥군", "보성군", "화순군", "장흥군",
                "강진군", "해남군", "영암군", "무안군", "함평군", "영광군", "장성군", "완도군", "진도군", "신안군"],
         "인천": ["중구", "동구", "서구", "제물포구", "영종구", "검단구"], "세종": ["세종시"]}
OTHER = "(시군구 미확인)"
PUBLISHED = {"2025": 1328}   # 공표치(검증 대조용). 출처: H24 문서검증, 국가도서관통계 공표


def code(row):
    for key in ("libCode", "도서관일련번호"):
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def check_area(row, province, city):
    aliases = {province, *LONG.get(province, [])}
    aliases.update(k for k, v in SHORT.items() if v == province)
    for key in ("지역", "시도", "시도명", "sidoNm", "region"):
        value = str(row.get(key) or "").strip()
        if value and not value.isdigit() and value not in aliases:
            raise ValueError("시도 불일치")
    if not city or city == OTHER:
        return
    for key in ("시군구", "시군구명", "sigunguNm", "signguNm", "city"):
        parts = str(row.get(key) or "").split()
        if parts and parts[0] in aliases:
            parts.pop(0)
        if parts and not parts[0].isdigit() and parts[0] != city:
            if province == "세종" and parts[0] == "세종특별자치시":
                continue
            raise ValueError("시군구 불일치")


# 2026-12-24: 인천 개편(2026)으로 원천은 새 구 이름으로 묻고 답하지만, 그 해 공표 결과표는 옛 이름이다
RENAMED = {("인천", "서구"): ("서해구", "검단구"), ("인천", "중구"): ("제물포구", "영종구"), ("인천", "동구"): ("제물포구",)}
MOVED = {("경북", "군위군"): ("대구", "군위군")}   # 2023-07 편입(2022 결과표는 경북, 원천은 대구로 답함)
SEJONG = "세종시"


def load_ref(year, root=ROOT):
    """그 해 공표 결과표(data/libsta_ref/tables, 도서관마다 한 줄)에서 도서관코드 → (시도, 시군구, 구분). 없으면 {}.
    공공도서관 API 답에는 지역 칸이 없고 어린이도서관이 빠져 있어, 소속과 관 수는 이 표로 정한다."""
    out = {}
    for name in ("원자료_분석용", "입력데이터"):
        for p in glob.glob(os.path.join(root, "data", "libsta_ref", "tables", f"{year}_{name}.csv.gz")):
            try:
                with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
                    for r in csv.DictReader(f):
                        k, s = str(r.get("도서관코드") or "").strip(), str(r.get("지역") or "").strip()
                        g = (str(r.get("시군구") or "").split() or [""])[0]
                        if k and s:
                            out[k] = (SHORT.get(s, s), SEJONG if s.startswith("세종") else g, str(r.get("구분") or "").strip())
            except (OSError, EOFError, csv.Error, UnicodeDecodeError):
                return {}
            if out:
                return out
    return out


def row_id(row):
    """도서관을 가리키는 값. 번호 칸이 없는 표(작은도서관 2022, 장애인도서관)는 이름·시군구·개관년도·면적으로."""
    k = code(row)
    if k:
        return k
    if not str(row.get("도서관명") or "").strip():
        return ""
    return "|".join(str(row.get(c) or "").strip() for c in ("도서관명", "시군구", "개관년도", "건물면적"))


def misplaced(row, province, city, ref=None):
    """물은 곳의 도서관이 아니면 까닭('시도 불일치'·'시군구 불일치'), 맞거나 알 수 없으면 ''."""
    try:
        check_area(row, province, city)
    except ValueError as e:
        return str(e)
    known = (ref or {}).get(code(row))
    if not known:
        return ""
    s, g = MOVED.get(known[:2], known[:2]) if province != known[0] else known[:2]
    if s != province:
        return "시도 불일치"
    if not city or city in (OTHER, g) or city in RENAMED.get((s, g), ()):
        return ""
    return "시군구 불일치"


def narrow(rows, province, city, ref=None):
    """물은 곳의 줄만 남긴다 → (남긴 줄, 뺀 줄 수). 2026-12-24: 원천이 시군구를 '들어 있는 글자'로 찾아
    '서구'에 달서구, '동구'에 남동구, '양주시'에 남양주시가 섞여 온다. 이웃 줄이 섞였다고 그곳 전체를 버리지 않는다."""
    kept, why = [], []
    for r in rows:
        w = misplaced(r, province, city, ref)
        why.append(w) if w else kept.append(r)
    if not kept and "시도 불일치" in why:   # 모두 다른 시도 → 빈 곳이 아니라 잘못 온 답
        raise ValueError("시도 불일치")
    return kept, len(why)


def write_rows(path, rows, cols=None):
    cols = list(cols or [])
    for r in rows:
        cols += [k for k in r if k not in cols]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)


def clean_files(directory, ref=None):
    """앞서 받은 파일에 섞인 이웃 시군구 줄을 뺀다(다시 받지 않음) → 뺀 줄 수.
    파일은 지우지 않고 머리글만 남긴다: 비공개 묶음은 옛 묶음 위에 겹쳐 담아서, 지우면 옛 파일이 되살아난다."""
    n = 0
    for fn in sorted(os.listdir(directory)) if os.path.isdir(directory) else []:
        if not fn.endswith(".csv") or "-" not in fn:
            continue
        s, g = fn[:-4].split("-", 1)
        p = os.path.join(directory, fn)
        with open(p, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            rows, cols = list(rd), list(rd.fieldnames or [])
        if s == "세종" and not g:   # '세종-'(시군구 이름 없음)과 '세종-세종시'에 같은 관이 두 번
            if not rows:
                continue
            q = os.path.join(directory, f"세종-{SEJONG}.csv")
            have = []
            if os.path.exists(q):
                with open(q, encoding="utf-8-sig", newline="") as f:
                    have = list(csv.DictReader(f))
            ids = {row_id(r) for r in have}
            more = [r for r in rows if row_id(r) not in ids]
            if more:
                write_rows(q, have + more)
            write_rows(p, [], cols)
            n += len(rows) - len(more)
            continue
        kept = [r for r in rows if not misplaced(r, s, g, ref)]
        if len(kept) != len(rows):
            write_rows(p, kept, cols)
            n += len(rows) - len(kept)
    return n


def published(ref):
    """결과표로 센 {(시도, 시군구): {'합계', '일반', '어린이'}}"""
    out = {}
    for s, g, kind in ref.values():
        c = out.setdefault((s, g), {"합계": 0, "일반": 0, "어린이": 0})
        c["합계"] += 1
        c["어린이" if "어린이" in kind else "일반"] += 1
    return out


def checked(rows, province, city, ref=None):
    seen, result = {}, []
    for row in narrow(rows, province, city, ref)[0]:
        key = row_id(row)
        if not key:
            raise ValueError("도서관 번호 없음")
        if key in seen:
            if seen[key] != row:
                raise ValueError("같은 도서관 번호에 서로 다른 응답")
            continue
        seen[key] = row
        result.append(row)
    return result


def counts(directory, year, warnings):
    # 이전에 저장한 파일을 센다(clean_files 로 이웃 줄을 뺀 뒤). 같은 도서관은 한 번만.
    #   2026-12-24: 지역이 안 맞는 줄 하나에 집계 전체가 멈춰 meta 도 못 썼다 → 그 줄만 빼고 센다.
    totals, locations = {}, {}
    for fn in sorted(os.listdir(directory)):
        if not fn.endswith(".csv") or "-" not in fn:
            continue
        s, g = fn[:-4].split("-", 1)
        if g:
            totals[s, g] = 0
        with open(os.path.join(directory, fn), encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if misplaced(row, s, g):
                    warnings["지역 안 맞아 뺌"] = warnings.get("지역 안 맞아 뺌", 0) + 1
                    continue
                key = row_id(row)
                if not key:
                    totals[s, g] = totals.get((s, g), 0) + 1
                    warnings["번호 없음"] += 1
                    continue
                places = locations.setdefault(key, set())
                if places:
                    warnings["중복 행"] += 1
                places.add((s, g))
    for places in locations.values():
        sure = {(s, g) for s, g in places if g != OTHER} or places
        # '서구'와 '달서구' 두 파일에 있으면 더 긴 이름 쪽(짧은 이름으로 물을 때만 딸려 온다)
        sure = {(s, g) for s, g in sure if not any(s == s2 and g != g2 and g in g2 for s2, g2 in sure)}
        if len(sure) == 1:
            at = next(iter(sure))
        else:
            warnings["시군구 충돌"] += 1
            at = (min(s for s, _ in sure), OTHER)
        totals[at] = totals.get(at, 0) + 1
    return sorted(totals.items())


def places(root=ROOT):
    p = os.path.join(root, "data", "population", "by_sigungu.csv")
    seen = []
    for s, gs in EXTRA.items():
        for g in gs:
            seen.append((s, g))
    for r in (csv.DictReader(open(p, encoding="utf-8-sig")) if os.path.exists(p) else []):
        s, g = SHORT.get(r["시도"]), r["시군구"].split(" ")[0]
        if s and g and (s, g) not in seen and g != r["시도"]:
            seen.append((s, g))
    return seen


def last_totals(out):
    """앞 실행 meta 의 연도·도마다 받은 관 수('합계' 는 뺀다). 없으면 빈 것."""
    try:
        with open(os.path.join(out, "meta.json"), encoding="utf-8") as f:
            got = json.load(f).get("연도별 받은 관 수(시도 전체 기준)") or {}
        return {str(y): {s: int(n) for s, n in v.items() if s != "합계"} for y, v in got.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def run(years, out=None, root=ROOT, get=get_json, minutes=80, today=None, log=print, kind="public"):
    today = today or dt.date.today()
    gubun, label, folder = KINDS[kind]
    out = out or os.path.join(root, "data", folder)
    drop = EXTRA_DROP.get(kind, ())

    def clean(r):
        return {k: v for k, v in ca.clean_row(r).items() if k not in drop}
    t0, done, done_new, fails = time.time(), 0, 0, []
    # 2026-12-16: 예산은 곳마다 한 번만 봤다. 응답이 안 오면 한 곳(쪽마다 2번 x 120초)이 몇 분씩 걸려
    #   작은도서관 40분 예산이 82분이 되고 작업 시간 한도(175분)에 걸려 취소됐다(받은 것·_tried.json 모두 잃음).
    #   → 요청마다 예산을 보고, 다 되면 그 곳은 실패로 치지 않고 멈춘 뒤 받은 것까지 저장한다.
    deadline = t0 + minutes * 60
    raw_get = get

    def get(name, params):
        if time.time() > deadline:
            raise OutOfTime()
        return raw_get(name, params)
    pl = places(root)
    totals = {}
    # 2026-12-08: 빈 곳·실패한 곳을 기억하지 않아 매번 맨 앞(장애인 2022, 작은도서관 2023 광주)부터 다시 하다 시간이 끝났다
    #   → _tried.json 에 남긴다. 빈 곳은 30일 뒤에만 다시, 실패한 곳은 안 해 본 곳 다음에. 한 해가 12번 이어서 실패하면 다음 해로.
    tp = os.path.join(out, "_tried.json")
    try:
        with open(tp, encoding="utf-8") as f:
            tried = json.load(f)
    except (OSError, ValueError):
        tried = {}

    # 2026-12-24: 공공도서관은 그 해 공표 결과표로 소속을 가린다(답에 지역 칸이 없음). 앞서 받은 파일의 이웃 줄부터 뺀다
    refs = {y: load_ref(y, root) for y in years} if kind == "public" else {}
    mixed = {}
    for y in years:
        n = clean_files(os.path.join(out, str(y)), refs.get(y))
        if n:
            mixed[str(y)] = n
            log(f"{y} {label}: 이웃 시군구·겹친 줄 {n} 뺌")

    def fresh_empty(t):
        return t and t[0] == "빈 곳" and (today - dt.date.fromisoformat(t[1])).days < 30
    cities = {}
    for s, g in pl:
        cities.setdefault(s, []).append(g)

    def has_file(y, s):
        return any(os.path.exists(os.path.join(out, str(y), f"{s}-{g}.csv")) for g in cities[s])

    # 2026-12-19: 한 도의 시군구가 모두 '빈 곳'이면 빈 곳을 믿지 않는다(원천이 그 도를 다른 이름으로 주는 것일 수 있음).
    #   시도 전체로 이름을 확인했으면(tried '<해> <도> *' = ['이름', 이름, 날짜], 30일) 그때는 믿는다.
    def prov_open(y, s):
        t = tried.get(f"{y} {s} *") or [""]
        if t[0] == "도 전체 빈":
            return True
        if s not in LONG or len(cities.get(s, ())) < 2 or has_file(y, s):
            return False
        if t[0] == "이름" and (today - dt.date.fromisoformat(t[2])).days < 30:
            return False
        return all((tried.get(f"{y} {s} {g}") or [""])[0] == "빈 곳" for g in cities[s])

    names = {}   # (해, 도) → 원천이 쓰는 지역 이름(None 이면 도 전체 빈)

    def probe(y, s):
        for cand in [s] + LONG.get(s, []):
            if rows_of(get("stat", {"year": y, "libGubun": gubun, "region": cand, "city": "", "page": 1, "size": 1})):
                return cand
        return None

    def fetch(y, s, g):
        if (y, s) in names and names[(y, s)] is None:
            raise ProvinceEmpty()
        nm = names.get((y, s), s)
        if s == "세종":   # 공공은 '세종시'로 물으면 0관, 시군구 없이 물어야 나온다
            g = ""
        rows = stat(y, nm, g, get=get, gubun=gubun)
        if rows or (y, s) in names or s not in LONG:
            if rows:
                names[(y, s)] = nm
            return rows
        nm = probe(y, s)   # 짧은 이름으로 빈 곳 → 시도 전체로 이름 정하기
        names[(y, s)] = nm
        if nm is None:
            tried[f"{y} {s} *"] = ["도 전체 빈", today.isoformat()]
            raise ProvinceEmpty()
        tried[f"{y} {s} *"] = ["이름", nm, today.isoformat()]
        return rows if nm == s else stat(y, nm, g, get=get, gubun=gubun)

    def prov_rows(y, s):
        """시도 전체 목록(이름이 정해졌으면 그 이름, 아니면 짧은 이름 → 긴 이름)"""
        if (y, s) in names:
            return stat(y, names[(y, s)], "", get=get, gubun=gubun) if names[(y, s)] else []
        rows = []
        for cand in [s] + LONG.get(s, []):
            rows = stat(y, cand, "", get=get, gubun=gubun)
            if rows:
                break
        return rows
    # 2026-12-18: 작은도서관 2023·2025 는 시군구·시도 전체 모두 HTTP 400(이레 동안 354/936 멈춤, 같은 API 의 공공·장애인 2023·2025 는 받음).
    #   원천이 그 해 그 구분을 API 로 주지 않는 것으로 보고(미확인), 해마다 시도 둘(서울·경기) 전체를 한 번 물어 둘 다 400 이면
    #   그 해를 '원천 400' 으로 적고 30일 동안 묻지 않는다. 남은 칸에 넣지 않고 meta '원천이 안 주는 해' 에 따로 적는다.
    def no_year(y):
        t = tried.get(f"{y} *")
        return bool(t) and t[0] in ("원천 400", "전국 0관") and (today - dt.date.fromisoformat(t[1])).days < 30
    for y in years:
        if no_year(y) or all(os.path.exists(os.path.join(out, str(y), f"{s}-{g}.csv")) or fresh_empty(tried.get(f"{y} {s} {g}")) for s, g in pl):
            continue
        if any(os.path.exists(os.path.join(out, str(y), f"{s}-{g}.csv")) for s, g in pl):
            continue   # 그 해에 받은 곳이 하나라도 있으면 원천은 주는 해
        bad = 0
        for r in ("서울", "경기"):
            try:
                get("stat", {"year": y, "libGubun": gubun, "region": r, "city": "", "page": 1, "size": 1})
            except OutOfTime:
                break
            except Exception as e:  # noqa: BLE001
                bad += "400" in str(e)
        if bad == 2:
            tried[f"{y} *"] = ["원천 400", today.isoformat()]
            log(f"{y} {label}: 시도 전체도 HTTP 400 — 원천이 이 해를 주지 않는 것으로 보고 30일 뒤 다시 확인")
    todo, order = [], {}
    for y in years:
        if no_year(y):
            continue
        for s, g in pl:
            k = f"{y} {s} {g}"
            p = os.path.join(out, str(y), f"{s}-{g}.csv")
            if os.path.exists(p) and y < today.year - 1:
                continue
            if fresh_empty(tried.get(k)) and not prov_open(y, s):
                continue
            # 2026-12-17: 이미 받은 최근 해(다시 받기)는 맨 뒤로 — 앞에 두면 다시 받기에 시간을 다 써 안 받은 곳이 밀렸다
            order[k] = (os.path.exists(p), tried[k][1] if (tried.get(k) or [""])[0] == "실패" else "")
            todo.append((y, s, g, k, p))
    todo.sort(key=lambda t: order[t[3]])   # 안 받은 곳(안 해 본 곳 → 오래전에 실패한 곳) → 다시 받을 곳
    streak, blocked, missing = {}, {}, {}
    for y, s, g, k, p in todo:
        if time.time() - t0 > minutes * 60:
            break
        if streak.get(y, 0) >= 12:
            blocked[y] = blocked.get(y, 0) + 1
            continue
        try:
            rows = checked(fetch(y, s, g), s, g, refs.get(y))
        except OutOfTime:
            break
        except ProvinceEmpty:
            missing.setdefault(y, set()).add(s)   # 빈 곳으로 적지 않음(남은 칸)
            continue
        except Exception as e:  # noqa: BLE001
            fails.append(f"{k}: {str(e)[:60]}")
            tried[k] = ["실패", today.isoformat()]
            streak[y] = streak.get(y, 0) + 1
            continue
        streak[y] = 0
        if not rows:
            tried[k] = ["빈 곳", today.isoformat()]
            continue
        tried.pop(k, None)
        done_new += 0 if os.path.exists(p) else 1
        write_rows(p, [clean(r) for r in rows])
        done += 1
        time.sleep(0.4)
    for y, n in blocked.items():
        fails.append(f"{y}: 이어서 실패해 이번에 {n}곳 건너뜀")
    os.makedirs(out, exist_ok=True)
    with open(tp, "w", encoding="utf-8") as f:
        json.dump(tried, f, ensure_ascii=False, indent=0, sort_keys=True)
    # 시도 전체로 받아 시군구 파일에 없는 도서관을 따로 남긴다(합계가 빠지지 않게)
    for y in years:
        if time.time() - t0 > minutes * 60:
            break
        if no_year(y):
            continue
        for s in sorted({a for a, _ in pl}):
            try:
                allrows = checked(prov_rows(y, s), s, "", refs.get(y))
            except OutOfTime:
                break
            except Exception as e:  # noqa: BLE001
                fails.append(f"{y} {s} (시도 전체): {str(e)[:60]}")
                continue
            d = os.path.join(out, str(y))
            have_codes = set()
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    if fn.startswith(s + "-") and not fn.endswith(OTHER + ".csv"):
                        with open(os.path.join(d, fn), encoding="utf-8-sig") as f:
                            have_codes.update(row_id(r) for r in csv.DictReader(f) if row_id(r))
            rest = [clean(r) for r in allrows if row_id(r) not in have_codes]
            op = os.path.join(d, f"{s}-{OTHER}.csv")
            if rest:
                write_rows(op, rest)
            elif not allrows and (have_codes or os.path.exists(op)):
                fails.append(f"{y} {s} (시도 전체): 빈 응답, 기존 자료 유지")
                continue
            elif os.path.exists(op):
                write_rows(op, [], ["libCode"])   # 지우면 비공개 묶음에서 옛 파일이 되살아난다
            totals.setdefault(str(y), {})[s] = len(allrows)
            time.sleep(0.4)
        # 2026-12-23: 장애인도서관 2022·2025 는 시도 17곳 전체를 물어도 모두 0관(2023·2024 는 31관)인데, 긴 이름이 있는 여덟 도만
        #   '빠진 도'로 남아 244칸을 날마다 헛물었다 → 시도가 하나도 빠짐없이 답했고 모두 0관이며 받은 파일도 없으면
        #   원천이 그 해를 아직 안 준 것으로 보고 30일 뒤에 다시 묻는다(한 시도라도 실패했으면 닫지 않는다)
        got = totals.get(str(y), {})
        if {a for a, _ in pl} <= set(got) and not sum(got.values()) and not any(has_file(y, s) for s in cities):
            tried[f"{y} *"] = ["전국 0관", today.isoformat()]
            log(f"{y} {label}: 시도 전체가 모두 0관 — 원천이 이 해를 주지 않는 것으로 보고 30일 뒤 다시 확인")
    with open(tp, "w", encoding="utf-8") as f:
        json.dump(tried, f, ensure_ascii=False, indent=0, sort_keys=True)
    # 집계: 연도·시군구별 도서관 수
    warnings = {"번호 없음": 0, "중복 행": 0, "시군구 충돌": 0}
    agg, tab = [], {}
    for y in sorted(os.listdir(out)) if os.path.isdir(out) else []:
        d = os.path.join(out, y)
        if not (os.path.isdir(d) and y.isdigit()):
            continue
        ref = refs.get(int(y)) if int(y) in refs else (load_ref(y, root) if kind == "public" else {})
        if ref:   # 공표 결과표로 센다(어린이도서관 포함)
            codes = set()
            for fn in os.listdir(d):
                if fn.endswith(".csv"):
                    with open(os.path.join(d, fn), encoding="utf-8-sig") as f:
                        codes.update(code(r) for r in csv.DictReader(f) if code(r))
            by = published(ref)
            for (s, g), c in sorted(by.items()):
                for item, k in ((f"{label} 수(국가도서관통계)", "합계"), ("공공도서관 가운데 일반", "일반"), ("공공도서관 가운데 어린이도서관", "어린이")):
                    agg.append({"연도": y, "시도": s, "시군구": g, "항목": item, "값": c[k], "기준일": f"{y}년 실적"})
            tab[y] = {k: sum(c[k] for c in by.values()) for k in ("합계", "일반", "어린이")}
            tab[y]["도서관별 파일(API)에 없는 일반도서관"] = sum(1 for k, v in ref.items() if "어린이" not in v[2] and k not in codes)
            tab[y]["도서관별 파일(API)에만 있는 관"] = len(codes - set(ref))
            continue
        for ((s, g), n) in counts(d, y, warnings):
            agg.append({"연도": y, "시도": s, "시군구": g, "항목": f"{label} 수({'어린이도서관 뺌, ' if kind == 'public' else ''}국가도서관통계)", "값": n, "기준일": f"{y}년 실적"})
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["연도", "시도", "시군구", "항목", "값", "기준일"]); w.writeheader(); w.writerows(agg)
    # 2026-12-17: 받은 수를 파일 수로 셌더니 '(시군구 미확인)' 파일·목록 밖 파일까지 들어가 받음+없음이 전체를 넘었다(공공 928+12=940>936)
    #   → (연도, 시군구) 칸마다 하나로: 파일이 있으면 받음, 없고 30일 안에 빈 곳이면 자료 없음, 나머지는 남음
    gone = [y for y in years if no_year(y)]
    total = len(years) * len(pl)
    have = empty = 0
    for y in years:
        if y in gone:
            continue
        for s, g in pl:
            if os.path.exists(os.path.join(out, str(y), f"{s}-{g}.csv")):
                have += 1
            elif fresh_empty(tried.get(f"{y} {s} {g}")) and not prov_open(y, s):
                empty += 1
    gone_n = len(gone) * len(pl)
    why = {y: tried[f"{y} *"][0] for y in gone}
    say = {"원천 400": "HTTP 400", "전국 0관": "시도 전체 0관"}
    left = total - have - empty - gone_n
    # 2026-12-19: 받은 시군구가 하나도 없는 도(시군구 둘 이상)는 '빠진 도'로 meta 상태·기준일에 드러낸다
    lack = {}
    for y in years:
        if y in gone:
            continue
        for s in sorted(cities):
            if len(cities[s]) >= 2 and not has_file(y, s) and (prov_open(y, s) or s in missing.get(y, ())):
                lack.setdefault(y, []).append(s)
    # 2026-12-27: 시도 전체를 묻다 한 도만 끊겨도 그 도가 합계에서 빠져 줄어든 것처럼 보였다(장애인도서관 2024년 31 → 21관, 서울 10관. 받은 파일은 그대로)
    #   → 못 물은 도는 앞 실행의 수를 그대로 두고, 어느 도인지 meta 에 적는다. 위의 '전국 0관' 판단은 이번에 물은 것(totals)으로만 한다
    shown, held = {y: dict(v) for y, v in totals.items()}, {}
    for y, v in last_totals(out).items():
        if not y.isdigit() or int(y) not in years or int(y) in gone:
            continue
        for s in sorted({a for a, _ in pl}):
            if s in v and s not in shown.get(y, {}):
                shown.setdefault(y, {})[s] = v[s]
                held.setdefault(y, []).append(s)
    # 2027-01-01: 새해가 되자 아직 한 곳도 못 받은 2026년이 '2023·2024·2026년 실적'으로 적혔다 → 파일이 하나라도 있는 해만 적는다
    got_years = {y for y in years for s, g in pl if os.path.exists(os.path.join(out, str(y), f"{s}-{g}.csv"))}
    have_years = [y for y in years if y not in gone and y in got_years]
    basis = (f"{'·'.join(map(str, have_years))}년 실적" if have_years else "받은 해 없음") + "".join(
        [f"(빈 해 {'·'.join(map(str, gone))} — 원천 미제공)"] if gone else []) + "".join(
        f"({y} 빠진 도 {'·'.join(v)})" for y, v in sorted(lack.items()))
    meta = {"집계 점검": warnings, "자료": f"국가도서관통계 {label} 통계(도서관별, 전국 시군구, 여러 해)", "도서관 구분 코드": gubun, "원천": "https://www.libsta.go.kr", "호출": BASE + "stat",
            "수집일": today.isoformat(), "기준일": basis, "이용조건": "국가도서관통계시스템 공개 통계(출처 표시: 국립중앙도서관 국가도서관통계시스템)",
            "받은 (연도,시군구)": have, "전체 (연도,시군구)": total, "이번에 받음": done, "이번에 새로 받음": done_new, "자료 없음": empty, "남은 (연도,시군구)": left, "실패": fails[:50],
            # 2026-12-17: 시도 전체 확인 한 번 실패로 '일부'가 되면 공공 다시 받기(80분)가 풀려 작은도서관이 밀렸다 → 남은 칸으로 정한다
            "상태": ("일부(이어서 받음)" + "".join(f" — {y} 빠진 도 {'·'.join(v)}" for y, v in sorted(lack.items()))) if left > 0 else (("성공" if not fails else "성공(시도 전체 확인 일부 실패)")
                                                         + (f" — 원천이 안 준 해 {'·'.join(map(str, gone))}({'·'.join(sorted({say[w] for w in why.values()}))})" if gone else "")),
            "빠진 도": {str(y): v for y, v in sorted(lack.items())},
            "원천이 안 주는 해": {"해": gone, "(연도,시군구)": gone_n,
                            "까닭": " / ".join(f"{y}년: 시군구·시도 전체 모두 {say[w].split()[-1] if w == '전국 0관' else say[w]}" for y, w in why.items()) + ". 원천 미제공으로 보임(미확인), 30일마다 다시 확인"} if gone else {}, "뺀 칸": "사람 이름·전화 등(culture_api.DROP)",
            "연도별 받은 관 수(시도 전체 기준)": {y: {"합계": sum(v.values()), **v} for y, v in sorted(shown.items())},
            "공표 관 수(대조용)": PUBLISHED if kind == "public" else {},
            "뺀 칸(더)": list(drop),
            "참고": f"시군구를 알 수 없는 도서관은 <시도>-{OTHER}.csv 에 있음"}
    if held:
        meta["앞 실행의 관 수를 그대로 둔 도"] = held
    if mixed:
        meta["이번에 뺀 이웃 시군구·겹친 줄"] = mixed
    if kind == "public":
        lost = [y for y in have_years if str(y) not in tab]
        meta["결과표로 센 관 수"] = tab
        meta["세는 법"] = ("by_sigungu.csv 의 관 수는 그 해 공표 결과표(data/libsta_ref)를 도서관코드로 센 것(일반+어린이, 시군구는 그 해 이름: 인천은 중구·동구·서구). "
                        "도서관별 파일(<연도>/)은 API 답이라 어린이도서관이 없다. 어린이도서관의 도서관별 값은 결과표에서 본다")
        if lost:
            meta["상태"] = "일부(어린이도서관 빠짐: " + "·".join(map(str, lost)) + "년 결과표 없음) / " + meta["상태"]
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("받은 (연도,시군구)", "전체 (연도,시군구)", "이번에 받음", "이번에 새로 받음", "자료 없음", "남은 (연도,시군구)", "상태")}, ensure_ascii=False), "실패", len(fails))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--years", default=""); ap.add_argument("--minutes", type=int, default=80)
    ap.add_argument("--kind", default="public", choices=list(KINDS)); a = ap.parse_args()
    ys = [int(x) for x in a.years.split(",")] if a.years else list(range(2022, dt.date.today().year))
    run(ys, minutes=a.minutes, kind=a.kind)

