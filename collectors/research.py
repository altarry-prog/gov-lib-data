"""공개된 정책연구용역 목록 모으기(research).

원천: 공공데이터포털 목록개방현황(15062804)에서 목록명에 연구용역·정책연구·연구과제·연구보고서가 든 자료.
- 파일(CSV·XLSX) 목록은 내려받아 줄마다 과제명·기관·연도·금액·수행기관만 남긴다(책임연구원·저자 이름, 전화 칸은 버림).
- PDF·HWP 등 보고서 파일은 내용을 받지 않고 목록과 원천 주소만 둔다.
- 오픈API 자료는 활용신청이 필요해 목록만 둔다.
결과(data/research/):
- sources.csv   : 찾은 자료 전부(기관·목록명·유형·확장자·원천 주소·받은 줄 수·상태)
- projects.csv  : 받은 과제 전부(공통 칸)
- culture.csv   : 그중 문화 분야(과제명·자료명 낱말로 고름, 분야 칸)
- meta.json
2026-12-23: 이번에 못 받은 원천(접속 실패 등)은 앞 판의 줄을 그대로 두고 sources.csv 에 '앞서 받음(날짜)'으로 적는다
            (표를 처음부터 다시 써서 과제가 55,336 → 24,551 로 줄던 고장). 실패한 것은 맨 끝에 한 번 더 묻는다.
2026-12-25: 제목 줄(칸 이름) 없는 파일은 첫 줄도 자료로 읽고, 연구용역이 아닌 자료 모음은 뺀다(NOT_RESEARCH). 과제명 자리에 온 긴 본문은 첫 구절만.
"""
import argparse
import csv
import datetime
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac  # noqa: E402  목록개방현황 읽기를 같이 쓴다
import culture_api as ca  # noqa: E402  글 속 전화·메일 지우기(scrub)

OUT = "data/research"
NAME = re.compile(r"연구용역|정책연구|연구과제|학술용역|연구보고서|용역\s*(현황|목록|결과)")
TITLE = re.compile(r"과제명|연구과제|용역명|사업명|보고서명|연구명|제목|과제|title", re.I)
REAL_TITLE = re.compile(r"(과제|보고서|용역|연구|과업)명|제목|title|^(연구)?과제$", re.I)
NOT_TITLE = re.compile(r"번호|코드|구분|분류|유형|여부|일자|기간|연도|년도|상태")
YEAR = re.compile(r"연도|년도|발행|시작|계약일|착수|종료|완료|등록일|일자|기간|year|date", re.I)
AMOUNT = re.compile(r"금액|용역비|계약금|연구비|예산|사업비", re.I)
PERFORMER = re.compile(r"수행기관|연구기관|계약상대|용역사|업체|수행처|연구수행", re.I)
DEPT = re.compile(r"부서|담당과|발주", re.I)
PERSON = re.compile(r"책임|연구원|저자|성명|담당자|연구자|전화|연락|이메일|메일", re.I)
YEAR_NOT = re.compile(PERSON.pattern + r"|기관", re.I)   # 2026-12-25: '발행기관명' 을 연도 칸으로 골라 연도가 비던 것(15153678)
# 연구용역 목록이 아닌 자료: 표에서 빼고 sources.csv 에 까닭만 남긴다
NOT_RESEARCH = {
    "15134775": "뉴스·법령·통계·해외 글이 섞인 자료 모음(2만 2천여 줄)이라 과제 목록이 아님",
    "15176396": "공모 공고의 첨부 파일 목록이라 과제 목록이 아님",
    "15176392": "공모마다 신청·협약 건수를 센 통계라 과제 목록이 아님(과제명은 원천이 뺌)",
    "15177198": "15177202 와 같은 보고서 목록(자료번호 60개 가운데 58개가 같음)이고 발행일이 없어, 발행일이 있는 15177202 만 씀",
}
# 과제명 칸의 이름이 '자료명'·'연구보고서'처럼 넓은 말이라 규칙으로는 못 고르는 자료: 원천 파일의 머리글을 보고 그 칸을 정해 둔다.
# 2026-12-30: 15177202 는 '제목 줄 없음'으로 보였지만 첫 줄이 제목 줄이었다(자료 줄의 글이 먼저 걸림)
TITLE_COLS = {"15177202": "자료명", "15042312": "연구보고서", "15044293": "연구보고서", "15074866": "보고서"}
# 제목 줄이 없는 파일의 칸 이름(원천 화면의 칸 설명). 칸 수가 맞을 때만 쓴다
KNOWN_COLS = {   # https://www.data.go.kr/data/15151160/fileData.do (2026-12-25 봄)
    "15151160": ["구분", "제목(서명)", "참여자", "펴낸 곳", "발행일(펴낸 때)", "주요 내용", "자료조회", "저작권 유형", "저작권 유형 설명", "등록일시"],
}
TITLE_LONG, TITLE_MAX = 150, 300   # 이보다 길면 본문이 섞였는지 본다 / 여기서 자른다(긴 영문 과제명은 그대로)
DATE_CELL = re.compile(r"\s*(19|20)\d\d\s*($|[-./년]|\d{4}\s*$)")
CULTURE = [
    ("도서관·독서·출판", "도서관 독서 출판 서점 책읽기"),
    ("문화예술", "문화예술 예술 공연 전시 박물관 미술관 음악 미술 연극 무용 국악 공예 문예 뮤지컬 오페라"),
    ("관광·축제", "관광 축제"),
    ("국가유산", "문화재 국가유산 유적 향토문화 무형유산 세계유산"),
    ("콘텐츠", "콘텐츠 영화 웹툰 게임산업 저작권 한류 출판산업 만화 애니메이션 방송영상"),
    ("국어·종교·기록", "국어 한글 한국어 종교 기록물 기록관리"),
    ("체육", "체육 스포츠"),
    ("평생학습·인문", "평생학습 평생교육 인문"),
    ("문화 일반", "문화 문화정책 문화도시 문화공간 문화시설 생활문화 문화향유 문화복지 문화다양성 지역문화 지방문화원 문화원 문화의집"),
]
NOT_CULTURE = re.compile(r"다문화|조직문화|안전문화|기업문화|보안문화|청렴문화|노사문화|문화재단 인사|소통문화|회의문화|근무문화|평가문화|연구문화|교통문화")


def http_get(url, timeout=90):
    return ac.http_get(url, timeout=timeout)


def culture_axes(text):
    text = NOT_CULTURE.sub(" ", text or "")
    return [n for n, words in CULTURE if any(w in text for w in words.split())]


# ---------- 파일 읽기 ----------
def decode(b):
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    # 2026-12-25: 글자 한두 개만 깨진 cp949 파일을 utf-8 로 읽어 표 전체가 깨졌다(강서구립도서관 소장도서 71만 줄 등) → 덜 깨지는 쪽으로
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    return min((b.decode(enc, "replace") for enc in ("utf-8-sig", "cp949")), key=lambda s: s.count("\ufffd"))


def read_csv(b):
    s = decode(b)
    head = s.split("\n", 1)[0]
    return list(csv.reader(io.StringIO(s, newline=""), delimiter="\t" if "\t" in head and "," not in head else ","))   # 엑셀이 '유니코드 텍스트'로 저장한 것은 탭으로 나뉨


def read_xlsx(b):
    """첫 시트를 표로. 외부 꾸러미 없이 zip+xml 로 읽는다."""
    z = zipfile.ZipFile(io.BytesIO(b))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
    if not sheets:
        return []
    rows = []
    for row in ET.fromstring(z.read(sheets[0])).iter("{%s}row" % ns["m"]):
        cells = {}
        for c in row.findall("m:c", ns):
            ref = re.match(r"([A-Z]+)", c.get("r", "A")).group(1)
            col = 0
            for ch in ref:
                col = col * 26 + ord(ch) - 64
            v = c.find("m:v", ns)
            t = c.get("t")
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
            else:
                val = v.text if v is not None else ""
            cells[col - 1] = (val or "").strip()
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows


LINK = re.compile(r"https?://|\.(hwpx?|pdf|docx?|xlsx?|zip)\b", re.I)


def looks_data(c):
    """칸 이름 자리에 자료 글이 온 것: 주소·파일 이름, 연도가 든 글, 괄호를 빼고도 20자가 넘는 글."""
    s = re.sub(r"[(（\[][^)）\]]*[)）\]]", "", c or "").strip()
    return bool(LINK.search(c or "") or re.search(r"(19|20)\d\d", s) or len(s) > 20)


def header_index(rows):
    """제목 줄 찾기: 과제명 비슷한 칸이 있는 첫 줄(앞 10줄 안). 그 칸이 자료 글이면(위에 붙은 자료 제목이거나 제목 줄이 없는 파일)
    그 아래에서 짧고 뚜렷한 과제명 칸이 있는 줄을 찾고, 없으면 None(제목 줄 없음)."""
    for i, r in enumerate(rows[:10]):
        cells = [c for c in r if TITLE.search(c or "")]
        if not cells:
            continue
        if any(not looks_data(c) for c in cells):
            return i
        for j, q in enumerate(rows[i + 1:10], i + 1):
            full = [c for c in q if (c or "").strip()]
            if len(full) > 1 and not any(looks_data(c) for c in full) and any(REAL_TITLE.search(c) and len(c.strip()) <= 12 for c in full):
                return j
        return None
    return 0


def year_col(cols, body):
    """연도 칸: 이름이 맞는 칸 가운데 실제로 연도가 들어 있는 첫 칸('발행번호' 같은 번호 칸은 맨 뒤). 기관 칸은 보지 않는다."""
    cand = [i for i, c in enumerate(cols) if YEAR.search(c or "") and not YEAR_NOT.search(c or "")]
    cand.sort(key=lambda i: "번호" in cols[i])
    for i in cand:
        if any(i < len(r) and year_of(r[i]) for r in body[:200]):
            return i
    return cand[0] if cand else None


def first_phrase(t):
    """과제명 자리에 본문이 통째로 온 긴 글은 첫 구절만(차례 번호·글머리·줄바꿈 앞까지), 그래도 길면 자른다."""
    t = (t or "").strip()
    if len(t) <= TITLE_LONG:
        return t
    head = re.split(r"\n|(?<=[가-힣)])\s{2,}|\s*[Ⅰ□❍○•]|\s+0?1\.\s|\s*제\s?1\s?[장과부절]", t, maxsplit=1)[0].strip()
    t = head if len(head) >= 8 else t
    return t if len(t) <= TITLE_MAX else t[:TITLE_MAX - 1].rstrip() + "…"


def pick(cols, pat, exclude=None):
    for i, c in enumerate(cols):
        if pat.search(c or "") and not (exclude and exclude.search(c or "")):
            return i
    return None


def title_col(cols):
    """과제명 칸: 이름이 뚜렷한 칸(과제명·보고서명·제목…) → 사업명 따위 → 번호·구분 칸 차례. 2026-12-24: '과제번호'·'사업명' 칸이
    먼저 나오는 자료(15121462·15086073)에서 번호·기관 이름이 과제명으로 들어갔다."""
    best = None
    for i, c in enumerate(cols):
        c = (c or "").strip()
        if not TITLE.search(c) or PERSON.search(c):
            continue
        rank = 2 if NOT_TITLE.search(c) else 0 if REAL_TITLE.search(c) else 1
        if best is None or rank < best[0]:
            best = (rank, i)
    return best[1] if best else None


def merge_same(rows):
    """모든 칸이 같은 줄은 하나로 하고 '같은 줄'에 몇 줄이었는지 적는다(빼 버린 이름·참여자 칸만 다른 줄들). 앞 판에서 지킨 줄의 수도 더한다."""
    out, at = [], {}
    for r in rows:
        k = tuple(str(r.get(c) or "") for c in PROJ_COLS)
        try:
            n = max(1, int(r.get(SAME) or 1))
        except (TypeError, ValueError):
            n = 1
        if k in at:
            at[k][SAME] += n
        else:
            at[k] = dict(r, **{SAME: n})
            out.append(at[k])
    return out


def year_of(v):
    m = re.search(r"(19[89]\d|20[0-4]\d)", v or "")
    return m.group(1) if m else ""


def amount_of(v):
    s = re.sub(r"[^\d]", "", v or "")
    return s if s and len(s) < 15 else ""


def normalize(table, org, pk):
    """표 → 공통 칸. 사람 이름·전화 칸은 아예 읽지 않는다."""
    if not table:
        return [], {}
    named = TITLE_COLS.get(pk)
    at = next((i for i, q in enumerate(table[:10]) if named and named in [(c or "").strip() for c in q]), None)
    h = header_index(table) if at is None else at
    note = {}
    if h is None:   # 제목 줄 없음: 첫 줄도 자료다. 원천 화면에서 본 칸 이름이 있으면 그것으로, 없으면 과제명처럼 보이는 칸만 읽는다
        width, known = max(len(r) for r in table[:50]), KNOWN_COLS.get(pk)
        note = {"제목 줄": "없음", "칸 수": width}
        if known and len(known) == width:
            cols = known
        else:
            it = next((i for i, c in enumerate(table[0]) if TITLE.search(c or "") and not LINK.search(c)), None)
            cols = ["과제명" if i == it else "" for i in range(width)]
            day = next((i for i in range(width) if i != it and len(table) > 1
                        and sum(bool(DATE_CELL.match(r[i] if i < len(r) else "")) for r in table[:200]) >= 0.8 * len(table[:200])), None)
            if day is not None:
                cols[day] = "등록일"
        h = -1
    else:
        cols = [c.strip() for c in table[h]]
    it = title_col(cols) if at is None else cols.index(named)
    if it is None:
        return [], {"제목칸": None, "칸": cols[:12], **note}
    iy = year_col(cols, table[h + 1:])
    ia = pick(cols, AMOUNT, PERSON)
    ip = pick(cols, PERFORMER, re.compile(r"책임|연구원\b|저자|성명|담당자|전화|연락|메일"))
    idp = pick(cols, DEPT, PERSON)
    out = []
    for r in table[h + 1:]:
        g = lambda i: (r[i].strip() if i is not None and i < len(r) and r[i] else "")
        title = g(it)
        if not title or len(title) < 4:
            continue
        out.append({"원천pk": pk, "발주기관": org, "발주부서": g(idp), "과제명": title, "연도": year_of(g(iy)),
                    "금액(원)": amount_of(g(ia)), "수행기관": g(ip)})
    used = {"제목칸": cols[it], "연도칸": cols[iy] if iy is not None else None, "금액칸": cols[ia] if ia is not None else None,
            "수행기관칸": cols[ip] if ip is not None else None, **note}
    return out, used


# ---------- 내려받기 ----------
def download_links(raw):
    """파일데이터 화면의 다운로드 단추 인자: fn_fileDataDown(publicDataPk, publicDataDetailPk, atchFileId, fileDetailSn, histSn)."""
    return re.findall(r"fn_fileDataDown\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'(?:\s*,\s*'([^']*)')?", raw)


def http_post(url, data, timeout=90):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers={**ac.spec_fetch.UA, "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                                                           "X-Requested-With": "XMLHttpRequest"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


EXTERNAL = "외부 링크(바로가기) — 기관 누리집에서 직접 제공, 포털에 파일 없음"
GET_FILE = ["https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={a}&fileDetailSn={s}&dataNm={n}",
            "https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={a}&fileDetailSn={s}"]


def fetch_file(page_url, get=http_get, post=http_post, log=print, raw=None):
    raw = raw if raw is not None else get(page_url).decode("utf-8", "replace")
    args = download_links(raw)
    if not args:
        if "fn_fileDataGoLink" in raw:   # 2026-12-02: 1,043건이 이 경우 — 파일 대신 기관 누리집 '바로가기'만 있는 자료
            return None, EXTERNAL
        return None, "내려받기 단추 못 찾음"
    last = ""
    for pk, dpk, atch, sn, _hist in args[:2]:
        try:
            js = json.loads(post("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do",
                                 {"publicDataDetailPk": dpk, "publicDataPk": pk, "atchFileId": atch, "fileDetailSn": sn, "publicDataTyCode": "PR0051"}).decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            last = "내려받기 정보 요청 실패: " + str(e)[:80]
            continue
        if not js.get("status"):
            last = "내려받기 거절: " + str(js.get("error") or js.get("errorDc") or "")[:80]
            continue
        info = js.get("dataSetFileDetailInfo") or {}
        name = urllib.parse.quote(info.get("dataNm") or info.get("publicDataSj") or "data")
        for c in GET_FILE:
            u = c.format(a=js.get("atchFileId"), s=js.get("fileDetailSn"), n=name)
            try:
                b = get(u)
            except Exception as e:  # noqa: BLE001
                last = str(e)[:80]
                continue
            if b[:300].lstrip().lower().startswith((b"<!doctype", b"<html", b"<script")):
                last = "HTML 이 옴"
                continue
            return b, u
    return None, last


def kind_of(b):
    if b[:2] == b"PK":
        return "xlsx"
    if b[:4] == b"%PDF":
        return "pdf"
    if b[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"   # xls·hwp(옛)
    return "csv"


# ---------- 앞서 받은 줄 지키기(2026-12-23, council_minutes 도 같이 씀) ----------
SAME = "같은 줄"
PROJ_COLS = ["원천pk", "발주기관", "발주부서", "과제명", "연도", "금액(원)", "수행기관", "분야", "원천"]
SRC_COLS = ["원천pk", "발주기관", "목록명", "유형", "확장자", "수정일", "원천", "분야(자료명)", "받은 줄", "상태", "비고", "받은 날"]
AGAIN_SEC = 600
BUDGET_SEC = 45 * 60   # 2026-12-24: 포털이 원천마다 90초씩 응답이 없어 119곳에서 3시간 한도에 걸려 취소(그날 목록·회의록·프리즘을 모두 못 받음)
KEPT = "앞서 받음"
KEPT_RE = re.compile(KEPT + r"\((\d{4}-\d{2}-\d{2})\)")


def load_prev(folder, rows_file):
    """앞 판: {pk: 원천 줄}, {pk: [자료 줄]}. 없거나 깨졌으면 빈 것."""
    def rd(name):
        try:
            with open(os.path.join(folder, name), encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f))
        except (OSError, csv.Error, UnicodeDecodeError):
            return []
    try:
        with open(os.path.join(folder, "meta.json"), encoding="utf-8") as f:
            day = json.load(f).get("수집일", "")
    except (OSError, ValueError, AttributeError):
        day = ""
    srcs, rows = {}, {}
    for r in rd("sources.csv"):
        m = KEPT_RE.match(r.get("상태") or "")
        if r.get("원천pk") and (m or r.get("상태") == "성공"):
            srcs[r["원천pk"]] = dict(r, **{"받은 날": m.group(1) if m else r.get("받은 날") or day})
    for r in rd(rows_file):
        rows.setdefault(r.get("원천pk"), []).append(r)
    return srcs, rows


def keep_prev(srcs, rows, prev, count_col, log=print):
    """이번에 '성공'이 아닌 원천은 앞 판의 줄을 rows 에 되돌리고 상태를 '앞서 받음(날짜)'으로. 목록에서 빠진 원천도 같다. 지킨 원천 수를 돌려준다."""
    psrcs, prows = prev
    n, here = 0, {s["원천pk"] for s in srcs}
    for pk, p in psrcs.items():
        if pk not in here:
            srcs.append({**{k: v for k, v in p.items()}, count_col: 0, "상태": "이번 목록에 없음", "비고": ""})
    for s in srcs:
        p = psrcs.get(s["원천pk"])
        if s["상태"] == "성공" or not p:
            continue
        old = prows.get(s["원천pk"], [])
        rows += old
        s.update({count_col: len(old), "비고": f"이번: {s['상태']} {s['비고']}".strip()[:200], "상태": f"{KEPT}({p['받은 날']})", "받은 날": p["받은 날"]})
        n += 1
        log(f"{s['상태']} {len(old):>5}줄 지킴  {s['원천pk']}")
    return n


def is_kept(s):
    return s["상태"].startswith(KEPT)


# ---------- 실행 ----------
def run(root=".", key=None, get=http_get, post=http_post, today=None, limit=None, delay=0.5, log=print, rows=None, budget=BUDGET_SEC):
    today = today or datetime.date.today().isoformat()
    if rows is None:
        rows, total, _ = ac.fetch_rows(key, get=get, log=lambda *a: None)
    else:
        total = len(rows)
    found = [r for r in rows if NAME.search(ac.g(r, "목록명"))]
    log(f"후보 {len(found)} / 전체 {total}")
    prev = load_prev(os.path.join(root, OUT), "projects.csv")
    for pk in list(prev[1]):   # 앞 판에 남은 잘못 읽은 줄(연구 아닌 자료, 주소·첨부 파일 이름이 과제명인 줄)은 지키지 않는다
        left = [] if pk in NOT_RESEARCH else [r for r in prev[1][pk] if not LINK.search(r.get("과제명") or "")]
        if left:
            prev[1][pk] = left
        else:
            prev[1].pop(pk)
            prev[0].pop(pk, None)
    srcs, projects, again = [], [], []

    def one(st, org, url, pk):
        """원천 하나 받기. 상태는 st 에 적고 줄을 돌려준다. 어떤 오류에도 멈추지 않는다."""
        try:
            b, how = fetch_file(url, get=get, post=post, log=log)
            if b is None:
                st.update({"상태": "실패", "비고": how})
                return []
            k = kind_of(b)
            table = read_xlsx(b) if k == "xlsx" else read_csv(b) if k == "csv" else []
            got, used = normalize(table, org, pk)
            st.update({"받은 줄": len(got), "상태": "성공" if got else "칸 못 찾음", "비고": json.dumps(used, ensure_ascii=False)[:200]})
            if got:
                st["받은 날"] = today
            return got
        except Exception as e:  # noqa: BLE001
            st.update({"상태": "실패", "비고": str(e)[:120]})
            return []

    todo = []
    for r in found[:limit]:
        name, org, url, typ = ac.g(r, "목록명"), ac.g(r, "기관명", "제공기관"), ac.g(r, "목록 URL", "목록URL"), ac.g(r, "목록유형")
        pk = (re.search(r"/data/(\d+)/", url) or [None, ""])[1]
        ext = ac.g(r, "데이터 확장자").lower()
        st = {"원천pk": pk, "발주기관": org, "목록명": name, "유형": typ, "확장자": ext, "수정일": ac.g(r, "목록 수정일"),
              "원천": url, "분야(자료명)": " / ".join(culture_axes(name)), "받은 줄": 0, "상태": "", "비고": "", "받은 날": ""}
        if pk in NOT_RESEARCH:
            st.update({"상태": "뺌(연구용역 목록 아님)", "비고": NOT_RESEARCH[pk]})
        elif typ != "FILE":
            st["상태"] = "목록만(오픈API, 활용신청 필요)"
        elif ext not in ("csv", "xlsx", "xls"):
            st["상태"] = "목록만(보고서 파일)"
        else:
            todo.append((st, org, url, pk))
        srcs.append(st)
    # 받아 본 원천 가운데 오래된 것부터(예산이 모자란 날이 이어져도 뒤쪽만 늘 밀리지 않게), 받은 적 없는 것은 그 뒤
    todo.sort(key=lambda t: (t[3] not in prev[0], prev[0].get(t[3], {}).get("받은 날") or ""))
    t0 = time.time()
    for st, org, url, pk in todo:
        if time.time() - t0 > budget:
            st.update({"상태": "미룸", "비고": "시간 예산을 다 써 이번에는 안 물음"})
            continue
        projects += one(st, org, url, pk)
        if st["상태"] == "실패" and st["비고"] != EXTERNAL:
            again.append((st, org, url, pk))
        log(f"{st['상태']:<6} {st['받은 줄']:>5}  {org} | {st['목록명'][:40]}")
        time.sleep(delay)
    late = sum(s["상태"] == "미룸" for s in srcs)
    if late:
        log(f"::warning::시간 예산 {budget // 60}분을 다 써 원천 {late}곳을 다음으로 미룸")
    t0 = time.time()
    for st, org, url, pk in again:   # 포털이 연결을 끊는 일이 잦아 맨 끝에 한 번 더(시간 예산 안에서)
        if time.time() - t0 > AGAIN_SEC:
            log("다시 묻기 시간 예산 다 씀")
            break
        projects += one(st, org, url, pk)
        log(f"다시 {st['상태']:<6} {st['받은 줄']:>5}  {org}")
        time.sleep(delay)
    kept = keep_prev(srcs, projects, prev, "받은 줄", log)
    CORG = re.compile(r"문화체육관광부|문화|예술|관광|체육|스포츠|박물관|미술관|도서관|콘텐츠|국가유산|문화재|출판|영화|국악|공예")
    for p in projects:
        src = next((s for s in srcs if s["원천pk"] == p["원천pk"]), {})
        axes = culture_axes(first_phrase(p["과제명"]))
        if not axes and CORG.search(p["발주기관"]):
            axes = culture_axes(p["발주기관"]) or ["문화 기관 발주"]
        p["분야"] = " / ".join(axes)
        for c in ("발주부서", "과제명", "수행기관"):   # 2026-12-24: 과제명 칸에 게시글 본문이 온 원천(15151160)에서 연락 메일 2개가 공개됨. 앞 판에서 지킨 줄도 거른다
            p[c] = ca.scrub(p.get(c) or "")
        p["과제명"] = first_phrase(p["과제명"])
        p["원천"] = src.get("원천", "")
    raw_n = sum(max(1, int(p.get(SAME) or 1)) for p in projects)
    projects = merge_same(projects)
    culture = [p for p in projects if p["분야"]]
    os.makedirs(os.path.join(root, OUT), exist_ok=True)
    write(os.path.join(root, OUT, "sources.csv"), srcs, SRC_COLS)
    write(os.path.join(root, OUT, "projects.csv"), projects, PROJ_COLS + [SAME])
    write(os.path.join(root, OUT, "culture.csv"), culture, PROJ_COLS + [SAME])
    meta = {"자료": "공개된 정책연구용역 목록(공공데이터포털에 기관이 올린 연구용역 현황·연구보고서 자료)",
            "원천": ac.SRC, "찾는 법": "목록개방현황 목록명에 " + NAME.pattern, "수집일": today, "기준일": "자료마다 원천 수정일(sources.csv)",
            "이용조건": "각 원천 자료 화면의 이용허락범위(공공데이터포털 목록 칸은 비어 있어 미확인)", "상태": "일부" if any(s["상태"] in ("실패", "미룸") or is_kept(s) for s in srcs) else "성공",
            "찾은 자료": len(srcs), "받은 자료": sum(s["상태"] == "성공" for s in srcs), "앞서 받은 자료": kept, "뺀 자료": sum(s["상태"].startswith("뺌") for s in srcs), "과제": len(projects), "원천 줄(겹침 포함)": raw_n, "문화 분야 과제": len(culture),
            "뺀 칸": "책임연구원·저자·담당자 이름, 전화·이메일", "겹친 줄": f"모든 칸이 같은 줄은 하나로 합치고 '{SAME}' 칸에 몇 줄이었는지 적음(2026-12-24). 기관에 따라 과제가 아니라 논문·특허마다 한 줄인 자료도 있어 '과제'는 대략값",
            "한계": "프리즘(중앙부처 정책연구)은 이 표가 아니라 prism.csv 에, 시도 연구원 보고서는 하위 폴더에 따로 있음"}
    with open(os.path.join(root, OUT, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("찾은 자료", "받은 자료", "앞서 받은 자료", "과제", "문화 분야 과제", "상태")}, ensure_ascii=False))
    return meta


def write(path, rows, fields=None):
    fields = fields or (list(rows[0].keys()) if rows else ["없음"])
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    key = os.environ.get("DATA_GO_KR_KEY", "")
    if not key:
        sys.exit("DATA_GO_KR_KEY 환경변수가 없습니다")
    run(key=key, limit=a.limit)


if __name__ == "__main__":
    main()
