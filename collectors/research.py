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

OUT = "data/research"
NAME = re.compile(r"연구용역|정책연구|연구과제|학술용역|연구보고서|용역\s*(현황|목록|결과)")
TITLE = re.compile(r"과제명|연구과제|용역명|사업명|보고서명|연구명|제목|과제|title", re.I)
YEAR = re.compile(r"연도|년도|발행|시작|계약일|착수|종료|완료|등록일|일자|기간|year|date", re.I)
AMOUNT = re.compile(r"금액|용역비|계약금|연구비|예산|사업비", re.I)
PERFORMER = re.compile(r"수행기관|연구기관|계약상대|용역사|업체|수행처|연구수행", re.I)
DEPT = re.compile(r"부서|담당과|발주", re.I)
PERSON = re.compile(r"책임|연구원|저자|성명|담당자|연구자|전화|연락|이메일|메일", re.I)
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
    return b.decode("utf-8", "replace")


def read_csv(b):
    return list(csv.reader(io.StringIO(decode(b), newline="")))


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


def header_index(rows):
    """제목 줄 찾기: 과제명 비슷한 칸이 있는 첫 줄(앞 10줄 안)."""
    for i, r in enumerate(rows[:10]):
        if any(TITLE.search(c or "") for c in r):
            return i
    return 0


def pick(cols, pat, exclude=None):
    for i, c in enumerate(cols):
        if pat.search(c or "") and not (exclude and exclude.search(c or "")):
            return i
    return None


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
    h = header_index(table)
    cols = [c.strip() for c in table[h]]
    it = pick(cols, TITLE, PERSON)
    if it is None:
        return [], {"제목칸": None, "칸": cols[:12]}
    iy = pick(cols, YEAR, PERSON)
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
            "수행기관칸": cols[ip] if ip is not None else None}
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


# ---------- 실행 ----------
def run(root=".", key=None, get=http_get, post=http_post, today=None, limit=None, delay=0.5, log=print, rows=None):
    today = today or datetime.date.today().isoformat()
    if rows is None:
        rows, total, _ = ac.fetch_rows(key, get=get, log=lambda *a: None)
    else:
        total = len(rows)
    found = [r for r in rows if NAME.search(ac.g(r, "목록명"))]
    log(f"후보 {len(found)} / 전체 {total}")
    srcs, projects = [], []
    for r in found[:limit]:
        name, org, url, typ = ac.g(r, "목록명"), ac.g(r, "기관명", "제공기관"), ac.g(r, "목록 URL", "목록URL"), ac.g(r, "목록유형")
        pk = (re.search(r"/data/(\d+)/", url) or [None, ""])[1]
        ext = ac.g(r, "데이터 확장자").lower()
        st = {"원천pk": pk, "발주기관": org, "목록명": name, "유형": typ, "확장자": ext, "수정일": ac.g(r, "목록 수정일"),
              "원천": url, "분야(자료명)": " / ".join(culture_axes(name)), "받은 줄": 0, "상태": "", "비고": ""}
        if typ != "FILE":
            st["상태"] = "목록만(오픈API, 활용신청 필요)"
        elif ext not in ("csv", "xlsx", "xls"):
            st["상태"] = "목록만(보고서 파일)"
        else:
            try:
                b, how = fetch_file(url, get=get, post=post, log=log)
                if b is None:
                    st.update({"상태": "실패", "비고": how})
                else:
                    k = kind_of(b)
                    table = read_xlsx(b) if k == "xlsx" else read_csv(b) if k == "csv" else []
                    got, used = normalize(table, org, pk)
                    projects += got
                    st.update({"받은 줄": len(got), "상태": "성공" if got else "칸 못 찾음", "비고": json.dumps(used, ensure_ascii=False)[:200]})
            except Exception as e:  # noqa: BLE001
                st.update({"상태": "실패", "비고": str(e)[:120]})
            time.sleep(delay)
        srcs.append(st)
        log(f"{st['상태']:<6} {st['받은 줄']:>5}  {org} | {name[:40]}")
    CORG = re.compile(r"문화체육관광부|문화|예술|관광|체육|스포츠|박물관|미술관|도서관|콘텐츠|국가유산|문화재|출판|영화|국악|공예")
    for p in projects:
        src = next((s for s in srcs if s["원천pk"] == p["원천pk"]), {})
        axes = culture_axes(p["과제명"])
        if not axes and CORG.search(p["발주기관"]):
            axes = culture_axes(p["발주기관"]) or ["문화 기관 발주"]
        p["분야"] = " / ".join(axes)
        p["원천"] = src.get("원천", "")
    culture = [p for p in projects if p["분야"]]
    os.makedirs(os.path.join(root, OUT), exist_ok=True)
    write(os.path.join(root, OUT, "sources.csv"), srcs)
    write(os.path.join(root, OUT, "projects.csv"), projects,
          ["원천pk", "발주기관", "발주부서", "과제명", "연도", "금액(원)", "수행기관", "분야", "원천"])
    write(os.path.join(root, OUT, "culture.csv"), culture,
          ["원천pk", "발주기관", "발주부서", "과제명", "연도", "금액(원)", "수행기관", "분야", "원천"])
    meta = {"자료": "공개된 정책연구용역 목록(공공데이터포털에 기관이 올린 연구용역 현황·연구보고서 자료)",
            "원천": ac.SRC, "찾는 법": "목록개방현황 목록명에 " + NAME.pattern, "수집일": today, "기준일": "자료마다 원천 수정일(sources.csv)",
            "이용조건": "각 원천 자료 화면의 이용허락범위(공공데이터포털 목록 칸은 비어 있어 미확인)", "상태": "일부" if any(s["상태"] == "실패" for s in srcs) else "성공",
            "찾은 자료": len(srcs), "받은 자료": sum(s["상태"] == "성공" for s in srcs), "과제": len(projects), "문화 분야 과제": len(culture),
            "뺀 칸": "책임연구원·저자·담당자 이름, 전화·이메일", "한계": "프리즘(중앙부처 정책연구)·지자체 누리집 공개분은 아직 포함 안 됨"}
    with open(os.path.join(root, OUT, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("찾은 자료", "받은 자료", "과제", "문화 분야 과제", "상태")}, ensure_ascii=False))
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
