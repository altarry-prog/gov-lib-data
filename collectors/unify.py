"""정리층: 여러 저장소의 시군구 자료를 한 규격으로 합치고(같은 이름표·같은 코드), 무엇이 어디에 있는지 한 곳에 적는다.

설계: gov-ax-lab docs/문화정책-근거도구-설계.md 5절(공통 틀)·6절(분야 지도).
읽는 곳(로컬 폴더): gov-lib-data data/, culture-standard data/, culture-files data/ (워크플로가 공개 저장소를 받아 둠)
쓰는 것:
- data/codes/sigungu.csv          : 시도·시군구·시군구코드(5자리)·행정기관코드 (주민등록 인구 자료에서 만듦)
- data/unified/by_sigungu.csv     : 저장소·자료·시도·시군구·시군구코드·항목·값·기준일·수집일·이용조건·원천 (긴 표, 한 줄 = 한 값)
                                    비공개로 옮긴 자료(catalog/private_move.json, meta '비공개로 옮김')의 값은 넣지 않는다(2026-12-23 H42)
- data/unified/unmatched.csv      : 코드를 못 붙인 지역 이름(고칠 목록)
- catalog/all_index.json          : 모든 자료 한 줄씩(저장소·폴더·자료·원천·수집일·기준일·이용조건·상태·건수·분야·갱신 주기·다음 갱신)
                                    갱신 주기·다음 갱신은 catalog/refresh_rules.json + 워크플로 cron 으로 셈(2026-12-16)
                                    묶음 폴더(meta.json 없이 하위 폴더마다 meta.json, 예: data/gg·intl·web_boards)는 하위 폴더마다 한 줄(2026-12-17)
                                    meta 에 자료 이름·원천·이용조건이 없거나 글자가 아니면 catalog/meta_fill.json 으로 채움(2026-12-17)
                                    2026-12-23(H45): 공간 단위·연도 범위·코드 붙은 줄·비공개로 옮김 칸과 기준일 규칙은 collectors/index_cols.py
                                    자기 meta.json 이 있는 폴더라도 하위 폴더에 meta.json 이 있으면(data/research/<기관>) 하위도 한 줄씩
                                    2026-12-25: 칸 수·꼬리표·자료 연도·시군구 수·부천·같은 자료·살펴볼 것 칸은 collectors/index_more.py
- catalog/index_columns.csv       : 자료마다 칸 이름 목록과 꼬리표(규칙 catalog/tag_rules.json)
- catalog/candidates_status.csv   : 후보(catalog/candidates.json) ↔ 색인 대조표(받음·0줄·못 받음·후보만)
- catalog/coverage.md             : 분야 × 자료 수·성공·시군구 자료 여부(분야 지도 채움 정도)
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import private_move as P  # noqa: E402  비공개로 옮길 자료 판정(H27)
import index_cols as X  # noqa: E402  색인 칸 넓히기·후보 대조표(H45)
import index_more as M  # noqa: E402  꼬리표·살펴볼 것·든 지역(2026-12-25)
import research as R  # noqa: E402  분야 낱말

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SIDO_ALIAS = {
    "서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시", "광주": "광주광역시", "대전": "대전광역시",
    "울산": "울산광역시", "세종": "세종특별자치시", "세종시": "세종특별자치시", "세종특별시": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도", "강원도": "강원특별자치도",
    "충북": "충청북도", "충남": "충청남도", "전북": "전북특별자치도", "전라북도": "전북특별자치도", "전남": "전라남도", "경북": "경상북도",
    "경남": "경상남도", "제주": "제주특별자치도", "제주도": "제주특별자치도", "전남광주": "전남광주통합특별시",
}
FIELDS = [  # 설계 문서 6절 분야 지도(이름 낱말로 대략 나눔)
    ("도서관·독서", r"도서관|독서|책|문고|작은도서관|nl-lib|libsta|reading"),
    ("출판·서점", r"출판|서점|bookstore"),
    ("공연예술", r"공연|kopis|performance|연극|무용|국악"),
    ("시각예술·전시", r"미술|전시|gallery|공공미술|public-art"),
    ("박물관", r"박물관|museum"),
    ("영화·영상", r"영화|film|movie|상영"),
    ("국가유산·기록", r"국가유산|문화재|유산|heritage|향토"),
    ("생활문화·축제·관광", r"축제|festival|관광|tour|시티투어|휴양림|노래연습장|karaoke|생활문화"),
    ("문화시설·공간", r"문화시설|문화원|문예회관|문화의집|facility|공원|park|arts-hall|culture-house|culture-center|chongram"),
    ("체육", r"체육|스포츠|sports|대회|competition"),
    ("평생학습·인문", r"평생학습|강좌|lecture|인문"),
    ("재정·정책", r"재정|예산|조례|ordinance|보도자료|press|research|정책연구"),
    ("대상 인구·지역 기초", r"인구|population"),
    ("콘텐츠·산업", r"콘텐츠|kcisa|게임|웹툰"),
]


SIDO_FULL = set(SIDO_ALIAS.values()) | {"강원도", "전라북도", "제주도"}


def norm_sido(s):
    # 원천이 '-경기'·'-경기도'처럼 앞에 '-'를 붙이거나 줄임말을 쓰는 경우(kcisa-664 아동서점, 2026-12-02)
    s = re.sub(r"^[\s\-·]+|[\s\-·]+$", "", s or "")
    return SIDO_ALIAS.get(s, s)


# 행정구역 개편으로 이름이 바뀐 곳(옛 이름 → 새 이름). 나뉜 곳은 큰 쪽으로 붙이므로 대략값이다(meta 에 적음).
LEGACY = {("인천광역시", "중구"): "제물포구", ("인천광역시", "동구"): "제물포구", ("인천광역시", "서구"): "서해구"}


def bare(sido, sgg):
    """시군구 칸에 시도까지 적은 이름('대구광역시 중구')에서 시도를 뗀다(2026-12-26, '대구광역시' 하나로 묶이던 것)."""
    a, _, rest = re.sub(r"\s+", " ", (sgg or "").strip()).partition(" ")
    return rest if re.match(r"\S+[시군구]( |$)", rest) and a in SIDO_FULL and norm_sido(a) == sido else (a + " " + rest).strip()


def norm_sgg(sido, sgg):
    sgg = re.sub(r"\s+", " ", (sgg or "").strip())
    if sido == "세종특별자치시":
        return "세종특별자치시"         # 세종은 시군구가 없음(읍·면·동이 와도 시 하나로)
    sgg = bare(sido, sgg)
    t = sgg.split(" ")
    if len(t) >= 2 and t[0].endswith("시") and t[1].endswith("구"):
        sgg = t[0]                      # 부천시 원미구 → 부천시 (시 단위로 묶음)
    return LEGACY.get((sido, sgg), sgg)


def build_codes(root=ROOT):
    rows = list(csv.DictReader(open(os.path.join(root, "data", "population", "by_sigungu.csv"), encoding="utf-8-sig")))
    out, seen = [], set()
    for r in rows:
        sido, sgg = norm_sido(r["시도"]), r["시군구"].strip() or norm_sido(r["시도"])
        code = (r.get("행정기관코드") or r.get("admmCd") or "")[:5]
        if sgg == sido and sido != "세종특별자치시":
            continue
        key = (sido, sgg)
        if key in seen:
            continue
        seen.add(key)
        out.append({"시도": sido, "시군구": sgg, "시군구코드": code, "행정기관코드": r.get("행정기관코드") or r.get("admmCd") or ""})
    return out


# 하나로 합친 시도(옛 이름 → 코드표의 이름). 시도 칸은 원천이 적은 그대로 두고 코드만 붙인다.
# 2026-12-25: 광주광역시 동구·서구·남구·북구 505줄이 이름이 같은 다른 시의 구 때문에 코드 없이 남아 있었다
MERGED = {"광주광역시": "전남광주통합특별시", "전라남도": "전남광주통합특별시"}


class Codes:
    def __init__(self, rows):
        self.by = {(r["시도"], r["시군구"]): r["시군구코드"] for r in rows}
        names = {}
        for r in rows:
            names.setdefault(r["시군구"], set()).add(r["시군구코드"])
        self.unique = {n: next(iter(c)) for n, c in names.items() if len(c) == 1}
        self.sido = {r["시군구코드"]: r["시도"] for r in rows}

    def code(self, sido, sgg):
        return self.by.get((sido, sgg)) or self.by.get((MERGED.get(sido), sgg)) or self.unique.get(sgg, "")


def right_sido(codes, code, sgg, rows):
    """시군구 이름이 나라에 하나뿐이라 코드는 붙었는데 시도 칸이 시도 이름이 아닌 줄('경개도 포천시', '금정구 금정구')의 바른 시도(2026-12-29).
    광주·전남은 옛 이름과 새 이름이 섞여 있어, 그 자료가 같은 시군구에 더 많이 쓴 쪽으로 맞춘다."""
    real = codes.sido[code]
    seen = [s for s, g in ((norm_sido(r.get("시도")), r.get("시군구")) for r in rows) if s in SIDO_FULL and MERGED.get(s, s) == real and norm_sgg(s, g) == sgg]
    return max(sorted(set(seen)), key=seen.count) if seen else real


# 이름만 바뀐 곳과, 다른 시에 합쳐진 곳(2026-12-27). 코드를 못 붙였을 때만 본다
RENAMED = {("경기도", "여주군"): "여주시", ("충청남도", "당진군"): "당진시", ("인천광역시", "남구"): "미추홀구", ("부산광역시", "진구"): "부산진구"}
# 시도까지 바뀐 연기군(세종)은 넣지 않는다: 국가유산 목록처럼 옛 시도와 새 시도에 같은 것이 두 번 실린 원천이 있어 더하면 두 번 센다(군위군 27건 모두 그랬음)
ABSORBED = {("충청북도", "청원군"): ("충청북도", "청주시"), ("경상남도", "마산시"): ("경상남도", "창원시"), ("경상남도", "진해시"): ("경상남도", "창원시")}
GWANGJU_GU = ("동구", "서구", "남구", "북구", "광산구")


# 제주의 읍·면. 이름이 나라에 하나뿐이고 어느 시인지 정해져 있다(2027-01-01)
JEJU = {**dict.fromkeys(("한림읍", "애월읍", "구좌읍", "조천읍", "한경면", "추자면", "우도면"), "제주시"),
        **dict.fromkeys(("대정읍", "남원읍", "성산읍", "안덕면", "표선면"), "서귀포시")}


# 주소 뒤쪽 꼴: 읍면동리·길 이름이나 번지로 끝나거나 번지로 시작(2026-12-28)
ADDRESS = re.compile(r"(읍|면|동|가|리|로|길)[\d\-~,.]*$|^\d|(로|길|동|리)\d")
HOME = re.compile(r"^(\S+?(?:특별시|광역시|특별자치도|도))\s+(\S+?[시군구])(?:\s+\S+구)?_")


class Places:
    """코드를 못 붙인 이름을 다시 읽는다(2026-12-27). 원천 주소에 시도가 없어 한 칸씩 밀린 것(시도 '전주시', 시군구 '완산구'), 옛 이름, 시 없이 적은 일반구.
    나라에 하나뿐인 이름만 쓰고, 여럿이면(고성군·서구) 그대로 둔다."""

    def __init__(self, code_rows):
        owners, gus = {}, {}
        for r in code_rows:
            city, _, gu = r["시군구"].partition(" ")
            if gu:
                gus.setdefault((r["시도"], gu), set()).add(city)
            else:
                owners.setdefault(city, set()).add(r["시도"])
        self.owner = {n: next(iter(s)) for n, s in owners.items() if len(s) == 1}
        self.gu = {k: next(iter(s)) for k, s in gus.items() if len(s) == 1}
        self.names = {}   # 시도 → 시군구 이름들(긴 것부터)
        for n, ss in owners.items():
            for x in ss:
                self.names.setdefault(x, []).append(n)
        for v in self.names.values():
            v.sort(key=lambda n: (-len(n), n))
        self.every = set(owners) | {gu for _s, gu in gus} | {old for _s, old in LEGACY} | {old for _s, old in RENAMED} | {old for _s, old in ABSORBED}
        self.forms = sorted((f for f in set(SIDO_ALIAS) | SIDO_FULL if not norm_sido(f).startswith("세종")), key=lambda f: (-len(f), f))

    def __call__(self, sido, sgg):
        """(시도, 시군구, fold 에 넘길 원천 이름, 그곳의 일부분인가) 또는 None."""
        if (sido, sgg) in RENAMED:
            return sido, RENAMED[(sido, sgg)], sgg, False
        if (sido, sgg) in ABSORBED:
            return ABSORBED[(sido, sgg)] + (sgg, True)
        if (sido, sgg) in self.gu:
            city = self.gu[(sido, sgg)]
            return sido, city, f"{city} {sgg}", True
        if sido in self.owner and re.search(r"[시군구]$", sido) and not (sido == "광주시" and sgg in GWANGJU_GU):   # '광주시 북구' 는 경기도 광주시가 아니다
            part = sgg not in ("", "(미상)", sido)
            return self.owner[sido], sido, f"{sido} {sgg}" if part else sido, part
        return self.short(sido, sgg) or self.glued(sido, sgg)

    def short(self, sido, sgg):
        """줄여 적은 이름(2027-01-01): '경상북도 포항'·'강원특별자치도 강원고성군'(그 시도에 맞는 이름이 하나뿐일 때), 제주의 읍·면, 시도 없이 '군산 옥서면'."""
        names = self.names.get(MERGED.get(sido, sido), ())
        if not names:   # 시도 칸에 시군구 이름이 '시·군' 없이 온 것. 뒤가 주소이거나 그 시의 구일 때만('경주 봉황대' 는 그대로)
            real = [n for n in self.owner if n[:-1] == sido and n[-1] in "시군"] if len(sido) > 1 and sido not in SIDO_ALIAS else []
            if len(real) == 1 and (ADDRESS.search(sgg) or self.gu.get((self.owner[real[0]], sgg)) == real[0]):
                return self.owner[real[0]], real[0], f"{sido} {sgg}", True
            return None
        if sido == "제주특별자치도" and sgg in JEJU:
            return sido, JEJU[sgg], sgg, True
        real = [n for n in names if len(sgg) > 1 and n[:-1] == sgg]
        if len(real) == 1:
            return sido, real[0], sgg, False
        for form in self.forms:
            if sgg.startswith(form) and MERGED.get(norm_sido(form), norm_sido(form)) == MERGED.get(sido, sido) and sgg[len(form):] in names:
                return sido, sgg[len(form):], sgg, False
        return None

    def glued(self, sido, sgg):
        """띄어쓰기 없이 붙은 주소('전북완주군구이면덕천전원길232', 시군구 칸의 '강화군강화읍')에서 시도와 시군구를 읽는다(2026-12-28).
        시도가 앞에 있고 그 시도의 시군구 이름이 바로 이어질 때만. 뒤에 남은 글이 주소 꼴이 아니면 읽지 않는다."""
        tail = "" if sgg in ("", "(미상)", "(특정 불가)") else sgg
        for form in self.forms:
            if not sido.startswith(form):
                continue
            real = norm_sido(form)
            rest = (sido[len(form):] + tail).replace(" ", "")
            for n in self.names.get(MERGED.get(real, real), ()):
                left = rest[len(n):]
                if rest.startswith(n) and (not left or ADDRESS.search(left) or re.match(r"[가-힣]{1,3}구", left)):
                    return real, n, f"{real} {rest}", bool(left)
        return None

    def home(self, title):
        """자료 이름이 '전라남도 목포시_종교시설현황' 꼴이면 (시도, 시군구). 시군구 하나가 자기 것을 올린 자료다."""
        m = HOME.match(title or "")
        if not m:
            return None
        sido = norm_sido(m[1])
        sgg = norm_sgg(sido, m[2])
        return (sido, sgg) if sgg in self.names.get(MERGED.get(sido, sido), ()) else None

    def at_home(self, home, sido, sgg):
        """시군구 하나가 올린 자료의 줄에 시도·시군구 없이 주소 뒤쪽만 온 것('문산읍', '문산역로')인가. 다른 곳 이름이 하나라도 보이면 아니다."""
        if not re.match("[가-힣]", sido) or sido in SIDO_FULL and MERGED.get(sido, sido) != MERGED.get(home[0], home[0]):   # 숫자·영어로 시작하면 주소가 아닌 칸을 읽은 것일 수 있다
            return False
        for t in ([] if sido in SIDO_FULL else [sido]) + [sgg]:
            t = t.replace(" ", "")
            for f in (home[0], MERGED.get(home[0], home[0])):
                t = t[len(f):] if t.startswith(f) else t
            if t.startswith(home[1]) or self.gu.get((MERGED.get(home[0], home[0]), t)) == home[1]:   # '동안구' 는 안양시의 구
                continue
            if any(t.startswith(f) for f in SIDO_FULL) or any(t == n or (t.startswith(n) and ADDRESS.search(t[len(n):])) for n in self.every):
                return False
        return bool(ADDRESS.search(sgg) or (sido not in SIDO_FULL and ADDRESS.search(sido)))


RULES_PATH = os.path.join(ROOT, "catalog", "field_rules.json")


def load_rules(path=RULES_PATH):
    """분야 나누기 규칙(catalog/field_rules.json). 없거나 깨졌으면 기본 낱말만 쓴다."""
    try:
        r = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {"새 분야": [], "낱말 보강": {}, "문화 밖": "", "기관": {}}
    return {"새 분야": r.get("새 분야", []), "낱말 보강": r.get("낱말 보강", {}),
            "문화 밖": r.get("문화 밖", ""), "기관": r.get("기관", {})}


# ── 갱신 주기·다음 갱신(2026-12-16 목록 세션, 2-목록-지침 '갱신 주기 등급과 다음 갱신 예정일 칸') ──
REFRESH_PATH = os.path.join(ROOT, "catalog", "refresh_rules.json")
WF_DIR = os.path.join(ROOT, ".github", "workflows")
KST = dt.timezone(dt.timedelta(hours=9))


def load_refresh(path=REFRESH_PATH, wf_dir=WF_DIR):
    """규칙(catalog/refresh_rules.json)과 워크플로마다 cron(첫 줄)을 읽는다. 없으면 빈 규칙."""
    try:
        rules = json.load(open(path, encoding="utf-8")).get("규칙", [])
    except (OSError, ValueError):
        rules = []
    crons = {}
    for r in rules:
        wf = r.get("워크플로")
        if wf and wf not in crons:
            try:
                m = re.search(r"cron:\s*['\"]([^'\"]+)['\"]", open(os.path.join(wf_dir, wf + ".yml"), encoding="utf-8").read())
            except OSError:
                m = None
            crons[wf] = m.group(1).strip() if m else ""
    return {"규칙": rules, "cron": crons}


def _cron_field(f, v):
    if f == "*":
        return True
    for part in f.split(","):
        if part.startswith("*/"):
            if v % int(part[2:]) == 0:
                return True
        elif "-" in part:
            a, b = part.split("-")
            if int(a) <= v <= int(b):
                return True
        elif int(part) == v:
            return True
    return False


def cron_grade(cron):
    f = cron.split()
    if len(f) != 5:
        return ""
    if f[2] != "*":
        return "매월"
    if f[4] != "*":
        return "매주"
    return "매일"


def cron_next(cron, now):
    """cron(UTC 5칸)이 now(UTC, aware) 뒤 처음 도는 때의 한국 날짜(YYYY-MM-DD). 못 읽으면 ''."""
    f = cron.split()
    if len(f) != 5:
        return ""
    t = now.astimezone(dt.timezone.utc).replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
    for _ in range(400):
        d = t.date()
        dow = (d.weekday() + 1) % 7   # cron: 일=0
        if _cron_field(f[3], d.month) and _cron_field(f[2], d.day) and _cron_field(f[4], dow):
            for h in range(t.hour if d == t.date() else 0, 24):
                if not _cron_field(f[1], h):
                    continue
                for mi in range(t.minute if (d == t.date() and h == t.hour) else 0, 60):
                    if _cron_field(f[0], mi):
                        when = dt.datetime(d.year, d.month, d.day, h, mi, tzinfo=dt.timezone.utc)
                        return when.astimezone(KST).date().isoformat()
        t = dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc) + dt.timedelta(days=1)
    return ""


def refresh_of(repo, folder, refresh, now):
    """(갱신 주기, 다음 갱신 한국 날짜, 워크플로). 맞는 규칙이 없으면 ('미정', '', '').
    묶음 하위(data/gg/CSST 등)는 끝 이름이 안 맞으면 윗 폴더 이름(gg)으로 다시 댄다(2026-12-18 목록 세션:
    색인은 gather 에서 윗 폴더로 셈하는데 시험은 하위 폴더 그대로 넘겨 '미정' 52 가 나왔음)."""
    parts = [p for p in folder.rstrip("/").split("/") if p]
    if parts and parts[0] == "data":
        parts = parts[1:]
    for name in reversed(parts or [""]):
        for r in refresh["규칙"]:
            if r.get("저장소") and r["저장소"] != repo:
                continue
            if not r.get("저장소") and repo != "gov-lib-data":
                continue
            if not re.search(r.get("폴더", "$^"), name):
                continue
            wf = r.get("워크플로", "")
            cron = refresh["cron"].get(wf, "")
            grade = r.get("주기") or cron_grade(cron) or "미정"
            nxt = "" if r.get("다음") is False else cron_next(cron, now)
            return grade, nxt, wf
    return "미정", "", ""


RULES = load_rules()
OUTSIDE = "문화 밖·기타"


def field_names(rules=None):
    rules = RULES if rules is None else rules
    return [n for n, _ in FIELDS] + [n for n in rules["새 분야"] if n not in dict(FIELDS)]


def field_of(text, rules=None):
    """1차 낱말(기본+보강) → 2차 '문화 밖' 낱말 → 3차 기관명 → (미분류). 규칙 설명은 catalog/field_rules.json."""
    rules = RULES if rules is None else rules
    text = text or ""
    extra = rules["낱말 보강"]
    hit = []
    for n in field_names(rules):
        if n == OUTSIDE:
            continue
        pats = [p for p in (dict(FIELDS).get(n), extra.get(n)) if p]
        if any(re.search(p, text, re.I) for p in pats):
            hit.append(n)
    if hit:
        return hit
    if rules["문화 밖"] and re.search(rules["문화 밖"], text, re.I):
        return [OUTSIDE]
    org = re.split(r"[_ ·]", text.strip(), maxsplit=1)[0] if "_" not in text else text.split("_", 1)[0].strip()
    for n, p in rules["기관"].items():
        if org and re.search(p, org):
            return [n]
    return ["(미분류)"]


def read_meta(d):
    p = os.path.join(d, "meta.json")
    if not os.path.exists(p):
        return {}
    try:
        return json.load(open(p, encoding="utf-8-sig"))   # 2026-12-17: 앞에 BOM 이 붙은 meta 도 읽음
    except ValueError:
        return {}


def pick(m, *keys):
    for k in keys:
        if m.get(k) not in (None, ""):
            return m[k]
    return ""


# ── 색인 채우기(2026-12-17 목록 세션) ──
FILL_PATH = os.path.join(ROOT, "catalog", "meta_fill.json")


def load_fill(path=FILL_PATH):
    """폴더(data/ 뒤, 묶음 하위는 'intl/estat') → {자료, 원천, 이용조건, 건수 칸} (catalog/meta_fill.json). meta 값이 비었거나 글자가 아닐 때만 쓴다."""
    try:
        return json.load(open(path, encoding="utf-8-sig")).get("폴더", {})
    except (OSError, ValueError):
        return {}


def text_or(v, *fills):
    """meta 값이 글자(또는 수)면 그대로. 비었거나 표·목록이면 채움 값 중 처음 글자인 것, 그것도 없으면 meta 값 그대로."""
    if isinstance(v, (str, int, float)) and v != "":
        return v
    for f in fills:
        if isinstance(f, str) and f:
            return f
    if isinstance(v, list) and v and all(isinstance(x, str) and x for x in v):   # 2026-12-18: 주소 목록은 한 줄로
        return " · ".join(v)
    if isinstance(v, dict) and v and all(isinstance(x, str) and x for x in v.values()):   # {이름: 주소} 도 한 줄로
        return " · ".join(f"{k}: {x}" for k, x in v.items())
    return v


def bundle_subs(d):
    """하위 폴더에 meta.json 이 있으면 그 하위 폴더 이름 목록. 아니면 []. (2026-12-23: 윗 폴더에 meta.json 이 있어도 — data/research/<기관> 17곳이 색인에서 빠져 있었음)"""
    return sorted(s for s in os.listdir(d)
                  if not s.startswith(("_", ".")) and os.path.isfile(os.path.join(d, s, "meta.json")))


def private_folders(root, conf):
    """시군구 한 표(공개)에 값을 넣지 않을 우리 폴더: 이용조건 때문에 비공개로 옮겼거나 옮길 것(2026-12-23 H42).
    unify 는 계산하려고 비공개 자료를 잠깐 되돌려 놓고 도므로, 폴더에 파일이 있다고 공개 자료가 아니다.
    용량 때문에만 옮기는 자료(kosis 등)는 이용조건 문제가 아니라서 여기에 넣지 않는다."""
    big = set(conf.get("용량으로 옮길 자료") or [])
    return (set(conf.get("더 옮길 자료") or []) | set(P.targets(root))) - big


def drop_gu(rows):
    """시 전체 줄이 있으면 그 시의 일반구 줄을 뺀다(같은 항목·기준일일 때만). 방문자 수처럼 시 줄이 구 줄을 이미 품은 자료에만 쓴다
    (catalog/meta_fill.json '구 줄 빼기'). norm_sgg 가 '부천시 원미구'를 부천시로 묶어 부천시가 네 줄이 되던 것(2026-12-25)."""
    key = lambda r, sgg: (norm_sido(r.get("시도")), sgg, r.get("항목"), r.get("기준일") or r.get("연도"))
    name = lambda r: re.sub(r"\s+", " ", (r.get("시군구") or "").strip())
    city = {key(r, name(r)) for r in rows if r.get("값")}
    out = []
    for r in rows:
        t = name(r).split(" ")
        if len(t) == 2 and t[0].endswith("시") and t[1].endswith("구") and key(r, t[0]) in city:
            continue
        out.append(r)
    return out


# 더하면 뜻이 없는 항목(비율·지수·평균·몇 명당). '(A)'·'(B)' 로 끝나는 분자·분모는 더해도 된다. '법률'은 비율이 아니다
NOT_SUM = re.compile(r"비율|(?<!법)[율률](?![가-힣])|지수(?![가-힣])|평균|자립도|자주도|순위|÷|%|[명천만인관곳권㎡]당(?![가-힣])")
NOT_SUM_UNIT = {"%", "점", "‰", "배"}


def additive(item, unit=""):
    last = re.split(r":\s", item or "")[-1]
    if re.search(r"\([A-Z]\)\s*$", last):
        return unit not in NOT_SUM_UNIT
    return unit not in NOT_SUM_UNIT and not NOT_SUM.search(last)


def fold(block, whole=None, tally=None):
    """이름을 맞추고 나서 한 시군구가 여러 줄이 된 것을 한 줄로(2026-12-26). 등록장애인처럼 원천이 구 값만 내는 자료에서 부천시가 세 줄이 됐다.
    block: [(줄, 원천이 적은 (시도, 시군구), 단위, 항목 칸이 있었나)], tally: 셈을 더할 사전.
    whole: 통계표({(시도, 시군구): 그곳을 다 채우는 원천 이름 묶음들}). 구가 다 있을 때만 더하고, 모자라면 시 값이 아니므로 뺀다. None 이면 센 표라 없는 구를 0 으로 본다.
    - 더할 수 있는 수: 더해서 한 줄. 시 줄이 구 줄의 합과 같으면(스물 이상, 구 둘 이상) 시 줄이 이미 품은 것이라 시 줄만.
    - 비율·지수·평균: 구 값은 시 값이 아니므로 뺀다. 시 줄이 있으면 시 줄만.
    - 원천이 같은 곳을 두 번 적었거나 숫자가 아니면 까닭을 모르므로 그대로 둔다."""
    tally = {} if tally is None else tally
    count = lambda k, n=1: tally.__setitem__(k, tally.get(k, 0) + n)
    groups = {}
    for x in block:
        r = x[0]
        groups.setdefault((r["시도"], r["시군구"], r["시군구코드"], r["항목"], r["기준일"]), []).append(x)
    out = []
    for (sido, sgg, _code, item, _d), xs in groups.items():
        own = [x for x in xs if x[1][1] == sgg and x[1][0] == sido]
        parts = [x for x in xs if x not in own]
        gu = [x for x in parts if re.fullmatch(r"\S+시 \S+구", x[1][1])]
        ok = not xs[0][3] or additive(item, xs[0][2])
        need = (whole or {}).get((sido, sgg)) or []
        short = whole is not None and all(x[1][1] != sgg for x in xs) and need and not any(n <= {x[1][1] for x in xs} for n in need)
        if short or (not ok and not own and (gu or len(xs) > 1)):
            count("뺀 줄", len(xs))
            continue
        if len(xs) == 1:
            out.append(xs[0][0])
            continue
        try:
            vals = [float(str(x[0]["값"]).replace(",", "")) for x in xs]
        except ValueError:
            vals = []
        if not vals or len({x[1] for x in xs}) < len(xs):
            out += [x[0] for x in xs]
            count("그대로 둔 줄", len(xs))
            continue
        if own:
            mine = float(str(own[0][0]["값"]).replace(",", ""))
            rest = sum(vals) - mine
            if not ok or (len(parts) >= 2 and mine >= 20 and abs(mine - rest) < 0.5):
                out.append(own[0][0])
                count("뺀 줄", len(parts))
                continue
        total = round(sum(vals), 6)
        out.append({**xs[0][0], "값": str(int(total)) if total == int(total) and not any("." in str(x[0]["값"]) for x in xs) else str(total)})
        count("더해서 한 줄이 된 줄", len(xs))
    return out


def gu_sets(code_rows):
    """통계표에서 시·합친 구 하나를 다 채우는 원천 이름들: {(시도, 시군구): [{'부천시 원미구', …}]}."""
    out = {}
    for r in code_rows:
        city, _, gu = r["시군구"].partition(" ")
        if gu:
            out.setdefault((r["시도"], city), [set()])[0].add(r["시군구"])
    for (sido, old), new in LEGACY.items():
        out.setdefault((sido, new), [set()])[0].add(old)
    return out


def keep_out(repo, folder, meta, private, conf):
    if repo == "gov-lib-data" and folder in private:
        return True
    return folder not in set(conf.get("용량으로 옮길 자료") or []) and bool(X.is_private(meta, folder if repo == "gov-lib-data" else "", conf))


# 받은 목록(list.csv)의 주소·시군구 칸(2027-01-02, 아래 recount 가 씀). 누리집 주소·담당 부서 주소·출발 지점·상세 주소는 그 줄이 있는 곳이 아니다
LIST_ADDR = re.compile(r"addr|adres|locplc|주소|소재지", re.I)
LIST_SGG = re.compile(r"^(?:sigungu|signgu|sgg)(?:_?nm)?$|^시군구명?$", re.I)
NOT_PLACE = re.compile(r"h(?:o?me?)?pg|home|popup|url|web|mail|mnagn|region|dtl|detail|start|end_|con_|addr(?:ess)?2$|누리집|홈페이지|메일|상세", re.I)
TITLE_SIDO = re.compile(r"^(\S+?(?:특별자치시|특별시|광역시|특별자치도|도))(?:교육청)?(?:\s+\S+?[시군구])?(?:\s*_|\s)")
RECOUNT_MIN = 0.5      # 곳을 읽은 줄이 이보다 적으면 칸을 잘못 고른 것으로 보고 쓰지 않는다


def place_of(v, sido, codes, places):
    """주소 한 칸에서 (시도, 시군구). 시도가 안 적혀 있으면 자료 이름의 시도(sido)로 읽고, 그 시도에 정말 있는 시군구일 때만 돌려준다."""
    v = re.sub(r"^\s*[\(\[]?\d{5}[\)\]]?\s*", "", re.sub(r"\s+", " ", str(v or "")).strip())
    if v.startswith("세종"):
        return ("세종특별자치시",) * 2
    t = v.split(" ")
    if not re.match("[가-힣]", t[0]):
        return None
    tries = [(norm_sido(t[0]), t[1:])] if norm_sido(t[0]) in SIDO_FULL else []
    if not tries:
        near = places.glued(t[0], " ".join(t[1:]))   # '부산동구 증산동로 41'
        if near:
            return near[:2]
        tries = [(sido, t)] if sido else []
    for s, rest in tries:
        if s == "세종특별자치시":
            return s, s
        sgg = norm_sgg(s, " ".join(rest[:2]) if len(rest) > 1 and rest[0].endswith("시") and rest[1].endswith("구") else (rest or [""])[0])
        again = None if codes.code(s, sgg) else places(s, sgg)
        s, sgg = again[:2] if again else (s, sgg)
        code = codes.code(s, sgg)
        if code and codes.sido[code] == MERGED.get(s, s):
            return s, sgg
    return None


def no_place(rows, codes, places):
    """시군구 집계에 코드를 붙일 수 있는 줄이 하나도 없는가."""
    for r in rows:
        sido = norm_sido(r.get("시도"))
        if sido and (codes.code(sido, norm_sgg(sido, r.get("시군구"))) or places(sido, norm_sgg(sido, r.get("시군구")))):
            return False
    return True


def recount(d, title, codes, places):
    """수집기가 주소 칸 이름을 몰라 시군구가 통째로 빈 집계를 받은 목록에서 다시 센다(2027-01-02: 부산 도서관 정보 library_addr, 경남 박물관 roadaddress 등 서른다섯).
    줄 수를 세는 뜻은 수집기의 집계와 같다. 못 읽은 줄은 세지 않는다. 돌려주는 것은 by_sigungu.csv 와 같은 꼴의 줄들과 (읽은 줄, 모든 줄)."""
    p = X.table(d)
    m = TITLE_SIDO.match(title or "")
    sido = norm_sido(m[1]) if m else ""
    sido = sido if sido in SIDO_FULL else ""
    got, n = {}, 0
    if not p or os.path.basename(p).startswith("latest"):
        return [], (0, 0)
    with X.opener(p) as f:
        rd = csv.DictReader(f)
        cols = [c for c in rd.fieldnames or [] if LIST_ADDR.search(c) and not NOT_PLACE.search(c)] + [c for c in rd.fieldnames or [] if LIST_SGG.search(c)]
        if not cols:
            return [], (0, 0)
        for r in rd:
            n += 1
            at = next((x for x in (place_of(r.get(c), sido, codes, places) for c in cols) if x), None)
            if at:
                got[at] = got.get(at, 0) + 1
    read = sum(got.values())
    if not n or read < n * RECOUNT_MIN:
        return [], (read, n)
    return [{"시도": a, "시군구": b, "값": str(k)} for (a, b), k in sorted(got.items())], (read, n)


NOT_REGION = ("(지역 이름 아님)", "(뺀 줄)")


def gather(sources, codes, today, refresh=None, now=None, fill=None, root=ROOT, spots=None, whole=None, tally=None, places=None, recounted=None):
    """recounted(사전)를 주면 목록에서 다시 센 자료의 {폴더: 시군구 코드 모음}을 담는다. spots(목록)를 주면 색인 줄마다 (줄, meta, 폴더 길, 열지 않을 비공개 자료인가)를 담는다(index_more 가 씀)."""
    long, index, unmatched, work, coded, hidden, twice = [], [], {}, [], {}, {}, set()
    fill = load_fill() if fill is None else fill
    refresh = refresh if refresh is not None else {"규칙": [], "cron": {}}
    now = now or dt.datetime.now(dt.timezone.utc)
    conf = X.load_conf(root)
    private = private_folders(root, conf)
    for repo, base in sources:
        if not os.path.isdir(base):
            continue
        items = []
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            if not os.path.isdir(d) or name.startswith(("_", ".")) or name in ("codes", "unified", "dg"):
                continue
            subs = bundle_subs(d)
            if subs:   # 2026-12-17: 묶음 폴더는 하위 폴더마다(갱신 주기는 하위 이름 규칙 → 없으면 묶음 폴더 규칙). 시군구 긴 표에는 아직 넣지 않음
                items += [(os.path.join(d, s), s, f"data/{name}/{s}", f"data/{name}/{s}", True) for s in subs]
            if not subs or os.path.exists(os.path.join(d, "meta.json")):
                folder = os.path.relpath(d, os.path.dirname(base)) if base.endswith(os.sep + "dg") else f"data/{name}"
                items.append((d, name, folder, folder, False))
        for d, name, folder, rfolder, in_bundle in items:
            m = read_meta(d)
            fl = fill.get(folder[5:] if folder.startswith("data/") else folder, {})
            title = text_or(pick(m, "자료", "name", "title"), fl.get("자료")) or name
            src = text_or(pick(m, "원천", "source", "src", "url"), fl.get("원천"), pick(m, "원천주소"))
            lic = text_or(pick(m, "이용조건", "license"), fl.get("이용조건"))
            status = pick(m, "상태", "status") or ("성공" if m else "meta 없음")
            got = pick(m, "수집일", "date", "collected", "만든 날")   # 2026-12-18: 만든 자료(facility_link·indicators)는 '만든 날'
            basis = pick(m, "기준일", "기준연월", "기준월", "기준")   # 2026-12-15: d4l_region 은 기준월
            n = pick(m, "건수", "rows", "count", "시군구수")
            if (n == "" or isinstance(n, dict)) and fl.get("건수 칸"):   # 2026-12-19 목록 세션: 건수 칸이 없는 meta 는 meta_fill 의 '건수 칸'(정수만). 2026-12-24: 건수가 표({이름: 수})인 meta 도
                n = X.count_at(m, fl["건수 칸"])
            n = X.count_of(n)
            bs = os.path.join(d, "by_sigungu.csv")
            has_bs = os.path.exists(bs)
            grade, nxt, _wf = refresh_of(repo, rfolder, refresh, now)
            cols = X.columns(m, d)
            basis_ix = X.basis_of(m, basis, got, cols, n, fl.get("기준일", ""), d)   # 색인에만. 긴 표의 기준일 칸은 그대로 둔다
            addr = pick(m, "원천주소", "원천 주소")
            src_ix = f"{src} ({addr})" if isinstance(addr, str) and addr.startswith("http") and "http" not in str(src) else src
            index.append({"저장소": repo, "폴더": folder, "자료": fl.get("색인 이름") or title, "분야": " / ".join(field_of(f"{title} {name}")), "원천": src_ix,
                          "수집일": got, "기준일": basis_ix, "이용조건": lic or "미확인", "상태": status, "건수": n, "시군구 자료": "있음" if has_bs else "없음",
                          "갱신 주기": grade, "다음 갱신": nxt, "공간 단위": "", "연도 범위": fl.get("연도 범위") or X.year_range(m, title, basis_ix, cols, d),
                          "코드 붙은 줄": 0, "비공개로 옮김": X.is_private(m, folder, conf)})
            work.append((index[-1], m, cols, fl.get("공간 단위", ""), name))
            if spots is not None:
                spots.append((index[-1], m, d, repo == "gov-lib-data" and keep_out(repo, folder, m, private, conf)))
            if not has_bs or name == "population" or in_bundle:
                continue
            if M.SYNTHETIC.search(str(title)):   # 2027-01-01: 진짜 값을 닮게 지어낸 자료. 국립민속박물관 어린이박물관 교육정보_합성데이터(15168418)가 부천 85명처럼 실려 있었다
                continue
            if fl.get("한 표에서 빼기"):   # 2026-12-29: 통계표의 줄 수처럼 뜻이 없는 값
                continue
            if re.search(r"제\s*[34]\s*유형|변경\s*금지", str(lic or "")):   # 2026-12-07 H27: 변경금지 자료는 합친 표(2차 저작물)에 넣지 않는다
                continue
            secret = keep_out(repo, folder, m, private, conf)
            with open(bs, encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            if places and not secret and folder.startswith("dg/") and no_place(rows, codes, places):   # 공공데이터포털 오픈API 목록만. 같은 API 를 두 이름으로 받은 것은 하나만 싣는다
                again_rows, (read, total) = recount(d, title, codes, places)
                key = (name.split("-")[0], tuple((r["시도"], r["시군구"], r["값"]) for r in again_rows))
                if again_rows and key not in twice:
                    twice.add(key)
                    rows = again_rows
                    if recounted is not None:
                        recounted[folder] = {codes.code(r["시도"], r["시군구"]) for r in rows}
                    if tally is not None:
                        tally["주소 칸을 다시 읽어 센 자료"] = tally.get("주소 칸을 다시 읽어 센 자료", 0) + 1
                        tally["그 자료에서 곳을 못 읽어 안 센 줄"] = tally.get("그 자료에서 곳을 못 읽어 안 센 줄", 0) + total - read
            if fl.get("구 줄 빼기"):
                rows = drop_gu(rows)
            item_col = fl.get("항목 칸", "")   # 2026-12-25: 항목 이름이 다른 칸(지표·종목)에 있는 자료
            block = []
            home = places.home(title) if places else None
            if home:   # 광주·전남은 옛 시도 이름과 새 이름이 섞여 있다. 그 자료가 더 많이 쓴 이름에 붙여 한 줄이 되게
                seen = [norm_sido(r.get("시도")) for r in rows]
                seen = [x for x, r in zip(seen, rows) if x in SIDO_FULL and MERGED.get(x, x) == MERGED.get(home[0], home[0]) and norm_sgg(x, r.get("시군구")) == home[1]]
                home = (max(sorted(set(seen)), key=seen.count) if seen else home[0], home[1])
            for i, r in enumerate(rows):
                sido = norm_sido(r.get("시도"))
                sgg = norm_sgg(sido, r.get("시군구"))
                if not sido or sido in ("(미상)",) or not r.get("값"):
                    continue
                code = codes.code(sido, sgg)
                named = r.get("항목") or r.get(item_col)
                again = places(sido, sgg) if places and not code else None
                by_title = bool(home and not code and not again and places.at_home(home, sido, sgg))
                if by_title:
                    again = home + (f"{sido} {sgg} ({i})", True)
                if again and again[3] and named and not additive(named, (r.get("단위") or "").strip()):   # 일부분의 비율·지수는 시 값이 아니다
                    again = None
                if again:
                    sido, sgg = again[:2]
                    code = codes.code(sido, sgg)
                    if tally is not None:
                        k = "자료 이름의 시군구로 코드를 붙인 줄" if by_title else "이름을 다시 읽어 코드를 붙인 줄"
                        tally[k] = tally.get(k, 0) + 1
                elif places and code and sido not in SIDO_FULL and sido != "기타" and (not named or additive(named, (r.get("단위") or "").strip())):   # '기타' 는 오타가 아니라 원천이 따로 나눈 것
                    sido = right_sido(codes, code, sgg, rows)
                    if tally is not None:
                        tally["시도 이름을 바로잡은 줄"] = tally.get("시도 이름을 바로잡은 줄", 0) + 1
                if not code and not re.match("[가-힣]", sido):   # 2026-12-25: 영어·중국어 주소, 번지, 누리집 주소가 시도 칸에 온 것. 지역이 아니라 싣지 않고 수만 적는다
                    unmatched[NOT_REGION] = unmatched.get(NOT_REGION, 0) + 1
                    continue
                if secret:   # 값은 안 싣고, 색인의 공간 단위를 정하는 데만 줄 수를 센다
                    hidden[(repo, name)] = hidden.get((repo, name), 0) + (1 if code else 0)
                    continue
                raw = (sido if r.get("시도") in (None, "", sido) else r["시도"].strip(), bare(sido, r.get("시군구")))
                if sido == "세종특별자치시" and raw[1] in ("", "세종시"):
                    raw = (raw[0], sgg)
                if again:
                    raw = (raw[0], again[2])
                block.append(({"저장소": repo, "자료id": name, "자료": title, "시도": sido, "시군구": sgg, "시군구코드": code,
                             "항목": named or title, "값": r.get("값"), "기준일": r.get("기준일") or r.get("연도") or basis,
                             "수집일": got, "이용조건": lic or "미확인", "원천": src}, raw, (r.get("단위") or "").strip(), bool(named)))
            for r in fold(block, (whole or {}) if fl.get("구 줄 빼기") else None, tally):   # '구 줄 빼기' 는 통계표(구가 다 있어야 시 값)
                if r["시군구코드"]:
                    coded[(repo, name)] = coded.get((repo, name), 0) + 1
                else:
                    unmatched[(r["시도"], r["시군구"])] = unmatched.get((r["시도"], r["시군구"]), 0) + 1
                long.append(r)
    for row, m, cols, unit, name in work:   # 코드 붙은 줄을 다 센 뒤 공간 단위를 정한다(묶음 하위는 한 표에 안 들어가 0)
        in_table = row["폴더"].count("/") == 1
        row["코드 붙은 줄"] = coded.get((row["저장소"], name), 0) if in_table else 0
        row["공간 단위"] = X.space_unit(m, cols, row["코드 붙은 줄"] or (hidden.get((row["저장소"], name), 0) if in_table else 0), unit, row["자료"])
    return long, index, unmatched


def population_long(root, codes):
    """인구는 넓은 표라 따로: 총인구, 0~9세, 10~19세, 60세 이상, 70세 이상."""
    p = os.path.join(root, "data", "population", "by_sigungu.csv")
    m = read_meta(os.path.join(root, "data", "population"))
    out = []
    num = lambda r, k: int(float(r.get(k) or 0))
    for r in csv.DictReader(open(p, encoding="utf-8-sig")):
        sido, sgg = norm_sido(r["시도"]), r["시군구"].strip() or norm_sido(r["시도"])
        if sgg == sido and sido != "세종특별자치시":
            continue
        code = codes.code(sido, sgg)
        vals = {"총인구": num(r, "총인구"),
                "0~9세": num(r, "male0AgeNmprCnt") + num(r, "feml0AgeNmprCnt"),
                "10~19세": num(r, "male10AgeNmprCnt") + num(r, "feml10AgeNmprCnt"),
                "60세 이상": sum(num(r, f"{s}{a}AgeNmprCnt") for s in ("male", "feml") for a in (60, 70, 80, 90, 100)),
                "70세 이상": sum(num(r, f"{s}{a}AgeNmprCnt") for s in ("male", "feml") for a in (70, 80, 90, 100))}
        for k, v in vals.items():
            out.append({"저장소": "gov-lib-data", "자료id": "population", "자료": "주민등록 인구(성·연령별)", "시도": sido, "시군구": sgg, "시군구코드": code,
                        "항목": k, "값": v, "기준일": m.get("기준연월", ""), "수집일": m.get("수집일", ""), "이용조건": m.get("이용조건", ""), "원천": m.get("원천", "")})
    return out


def write_csv(path, rows, fields):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def coverage_md(index, today):
    L = [f"# 분야 지도 채움 정도 (자동, {today})", "", "설계 문서 6절 분야 지도 기준. 분야는 자료 이름 낱말로 대략 나눔(한 자료가 여러 분야일 수 있음). 규칙: catalog/field_rules.json.", "",
         "| 분야 | 자료 | 성공 | 시군구 자료 | 저장소 |", "|---|---|---|---|---|"]
    for f in field_names() + ["(미분류)"]:
        rs = [r for r in index if f in r["분야"].split(" / ")]
        if not rs:
            L.append(f"| {f} | 0 | 0 | 0 | — |")
            continue
        ok = sum(1 for r in rs if str(r["상태"]).startswith("성공"))
        L.append(f"| {f} | {len(rs)} | {ok} | {sum(1 for r in rs if r['시군구 자료'] == '있음')} | {', '.join(sorted({r['저장소'] for r in rs}))} |")
    L += ["", "※ culture-research(비공개, 보고서 원문)는 공개 색인에 넣지 않습니다. 정책연구 목록은 gov-lib-data data/research."]
    return "\n".join(L) + "\n"


def run(root=ROOT, others=(), today=None, log=print, now=None):
    today = today or dt.date.today().isoformat()
    code_rows = build_codes(root)
    write_csv(os.path.join(root, "data", "codes", "sigungu.csv"), code_rows, ["시도", "시군구", "시군구코드", "행정기관코드"])
    codes = Codes(code_rows)
    sources = [("gov-lib-data", os.path.join(root, "data")), ("gov-lib-data", os.path.join(root, "data", "dg"))] + [(n, os.path.join(p, "data")) for n, p in others]
    refresh = load_refresh(os.path.join(root, "catalog", "refresh_rules.json"), os.path.join(root, ".github", "workflows"))
    spots, folded, recounted = [], {}, {}
    long, index, unmatched = gather(sources, codes, today, refresh, now, load_fill(os.path.join(root, "catalog", "meta_fill.json")), root, spots, gu_sets(code_rows), folded, Places(code_rows), recounted)
    pop = population_long(root, codes)
    for r in index:   # 인구는 넓은 표라 따로 넣으므로 줄 수도 따로 센다
        if (r["저장소"], r["폴더"]) == ("gov-lib-data", "data/population"):
            r["코드 붙은 줄"] = sum(1 for x in pop if x["시군구코드"])
    long += pop
    fields = ["저장소", "자료id", "자료", "시도", "시군구", "시군구코드", "항목", "값", "기준일", "수집일", "이용조건", "원천"]
    write_csv(os.path.join(root, "data", "unified", "by_sigungu.csv"), long, fields)
    write_csv(os.path.join(root, "data", "unified", "unmatched.csv"),
              [{"시도": a, "시군구": b, "줄 수": n} for (a, b), n in sorted(unmatched.items(), key=lambda x: -x[1])], ["시도", "시군구", "줄 수"])
    os.makedirs(os.path.join(root, "catalog"), exist_ok=True)
    try:
        M.enrich(root, spots, codes, norm_sido, norm_sgg, now, log=log)
    except Exception as e:  # noqa: BLE001  넓히기가 안 돼도 색인은 앞서처럼 나온다
        log(f"::warning::색인 넓히기 실패: {type(e).__name__} {e}")
        for r in index:
            r.update({c: r[c] if isinstance(r.get(c), (str, int)) else "" for c in M.CELLS})
    for r in index:   # 목록에서 다시 센 자료는 by_sigungu.csv 가 비어 있어 시군구 수를 여기서 채운다
        if r["저장소"] == "gov-lib-data" and r["폴더"] in recounted:
            r["시군구 수"] = len(recounted[r["폴더"]])
    with open(os.path.join(root, "catalog", "all_index.json"), "w", encoding="utf-8") as f:
        json.dump({"갱신": today, "자료 수": len(index), "자료": index}, f, ensure_ascii=False, indent=1)
    cand = X.write_candidates(root, index)
    if cand:
        log("후보 대조표: " + json.dumps(cand, ensure_ascii=False))
    with open(os.path.join(root, "catalog", "coverage.md"), "w", encoding="utf-8") as f:
        f.write(coverage_md(index, today))
    matched = sum(1 for r in long if r["시군구코드"])
    meta = {"자료": "정리층: 시군구 자료 통합(긴 표)", "수집일": today, "줄": len(long), "코드 붙은 줄": matched,
            "코드 못 붙인 지역": len(unmatched), "한 시군구로 묶기": folded, "자료 수": len(index), "읽은 저장소": [s for s, _ in sources],
            "이용조건": "각 줄의 이용조건 칸(원천마다 다름)", "상태": "성공",
            "주의": "인천 옛 중구·동구→제물포구, 서구→서해구로 붙임(2026 개편, 나뉜 영종구·검단구 몫은 구별 못 함). 광주·전남은 인구 자료가 비어 코드가 없을 수 있음"}
    with open(os.path.join(root, "data", "unified", "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps(meta, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--other", action="append", default=[], help="이름=폴더 (예: culture-standard=../cs)")
    a = ap.parse_args()
    run(others=[tuple(x.split("=", 1)) for x in a.other])
