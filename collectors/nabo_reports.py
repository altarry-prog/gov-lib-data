"""국회예산정책처(NABO) 보고서 목록(2026-12-23, 수집-요청 12-19).

원천: https://www.nabo.go.kr/api/v1/report.do (요청 변수 key·page·size·scSort·scOrder·scSw, 활용방법 https://www.nabo.go.kr/ko/content.do?key=2512170001, 2026-12-23 봄)
키 NABO_KEY(환경변수, 기록에서 가림).
- 제목·게시일·담당 부서·주소만 남긴다. 본문(text)·첨부 주소는 저장하지 않고 본문은 문화 낱말 표시에만 쓴다.
  cdNm 은 '게시물 작성자 또는 작성과'라 사람 이름일 수 있다 → 부서 이름 꼴(과·국·실·팀·처·관실)일 때만 남긴다.
- 활용방법에 응답 형식(JSON·XML)과 틀이 안 적혀 있어 둘 다 읽는다. 처음 응답의 칸 이름은 meta '응답 칸'에 적는다(값은 안 적음).
- 받은 것이 앞 목록보다 적거나 중간에 끊기면 앞 목록과 합친다(보고서 주소가 열쇠) → 한 번 실패로 목록을 잃지 않는다.
결과: data/nabo/reports.csv, meta.json
"""
import csv
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from assembly_bills import CULTURE, http_get  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "nabo")
API = "https://www.nabo.go.kr/api/v1/report.do"
COLS = ["제목", "게시일", "담당 부서", "문화", "주소"]
DEPT = re.compile(r"^\S.{2,}(과|국|실|팀|처|센터)$")   # 2026-12-23: 세 글자 이하는 부서가 아니라 사람 이름일 수 있어 비움(원천 옛 글에 실제로 있음)
CODES = {"INVALID_KEY": "키가 맞지 않음", "NOT_APPROVED": "승인 대기", "NOT_YET_VALID": "사용 시작 전", "EXPIRED": "키 기간 끝남"}
FIELDS = ("subj", "cdNm", "pubDt", "text", "detailUrl")


class KeyProblem(Exception):
    """키·승인 문제(다시 물어도 같음)."""


def _walk(o):
    """JSON 어디에 있든 제목(subj) 칸이 든 줄을 찾는다."""
    if isinstance(o, dict):
        if "subj" in o:
            yield o
        else:
            for v in o.values():
                yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _find(o, name):
    if isinstance(o, dict):
        if name in o and not isinstance(o[name], (dict, list)):
            return o[name]
        o = list(o.values())
    if isinstance(o, list):
        for v in o:
            r = _find(v, name)
            if r is not None:
                return r
    return None


def parse(raw):
    """응답 → (줄들, 전체 수). 키 문제면 KeyProblem, 못 읽으면 ValueError."""
    text = raw.decode("utf-8", "replace").lstrip("\ufeff").strip()
    for c in CODES:
        if re.search(r"(?<![A-Z_])%s(?![A-Z_])" % c, text[:2000]) and "subj" not in text[:2000]:
            raise KeyProblem(c)
    if text[:1] in "{[" and text:
        d = json.loads(text)
        rows, total = list(_walk(d)), _find(d, "total")
    elif text.startswith("<") and not re.match(r"<(!doctype\s+html|html)", text, re.I):
        try:
            root = ET.fromstring(text)
        except ET.ParseError as e:
            raise ValueError(f"XML 못 읽음: {e}") from None
        rows = [{c.tag: (c.text or "") for c in p} for p in root.iter() if p.find("subj") is not None]
        total = next((e.text for e in root.iter("total")), None)
    else:
        raise ValueError("JSON·XML 이 아님")
    try:
        total = int(str(total).replace(",", ""))
    except ValueError:
        total = None
    return rows, total


def day(v):
    m = re.search(r"((?:19|20)\d\d)\D?(\d{1,2})\D?(\d{1,2})", str(v or ""))
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def line(r):
    plain = lambda k: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(r.get(k) or ""))).strip()
    dept, url = plain("cdNm"), plain("detailUrl")
    return {"제목": plain("subj"), "게시일": day(r.get("pubDt")), "담당 부서": dept if DEPT.search(dept) else "",
            "문화": "제목" if CULTURE.search(plain("subj")) else ("본문" if CULTURE.search(plain("text")) else ""),
            "주소": urllib.parse.urljoin("https://www.nabo.go.kr/", url) if url else ""}


def hide_names(r):
    """앞서 받은 줄에 남은 '부서가 아닌 값'(사람 이름)을 비운다. 이어받을 때마다 지금 규칙으로 다시 본다."""
    return {**r, "담당 부서": r["담당 부서"] if DEPT.search(r.get("담당 부서") or "") else ""}


def ident(r):
    return r["주소"] or r["제목"] + r["게시일"]


def run(get=http_get, out=OUT, key=None, today=None, log=print, size=100, max_pages=200, wait=(5, 15), minutes=15):
    key = (key if key is not None else os.environ.get("NABO_KEY", "")).strip()
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    path, mpath = os.path.join(out, "reports.csv"), os.path.join(out, "meta.json")
    try:
        old = list(csv.DictReader(open(path, encoding="utf-8-sig", newline="")))
    except OSError:
        old = []
    hide = lambda s: str(s).replace(urllib.parse.quote(key, safe=""), "***").replace(key, "***") if key else str(s)
    got, total, err, cols, state = [], None, "", [], ""
    t0 = time.time()
    if not key:
        state = "키 없음(NABO_KEY)"
    for page in range(1, max_pages + 1) if key else ():
        u = API + "?" + urllib.parse.urlencode({"key": key, "page": page, "size": size, "scSort": "pubDt", "scOrder": "desc"})
        rows = None
        for i in range(len(wait) + 1):   # 망 오류는 다시 묻고, 그래도 안 되면 받은 데까지만
            try:
                rows, t = parse(get(u))
                total = t if t is not None else total
                err = ""
                break
            except KeyProblem as e:
                state = f"{CODES[str(e)]}({e})"
                break
            except Exception as e:  # noqa: BLE001
                err = f"{page}쪽: {hide(e)[:150]}"
                if i < len(wait):
                    time.sleep(wait[i])
        if rows is None or state:
            break
        if rows and not cols:
            cols = sorted({k for r in rows for k in r})
        seen = {ident(r) for r in got}
        new = [r for r in map(line, rows) if r["제목"] and ident(r) not in seen]
        got += new
        if not new or (total is not None and page * size >= total):   # 새 줄이 없으면 끝(쪽 번호를 안 듣는 경우도 여기서 멈춤)
            break
        if time.time() - t0 > minutes * 60:
            err = f"{page}쪽까지 받고 시간 예산 다 씀"
            break
        time.sleep(0.5)
    have = {ident(r) for r in got}
    kept = [hide_names(r) for r in old if ident(r) not in have]
    rows = sorted(got + kept, key=lambda r: (r["게시일"], r["제목"]), reverse=True)
    if got:
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    if not state:
        state = "성공" if got and not err and (total is None or len(got) >= total) else ("일부" if rows else "실패")
    meta = {"자료": "국회예산정책처 보고서 목록(제목·게시일·담당 부서·주소)", "원천": "https://www.nabo.go.kr", "호출": API,
            "수집일": today, "기준일": f"게시일 {min(d)}~{max(d)}" if (d := [r["게시일"] for r in rows if r["게시일"]]) else "",
            "이용조건": "목록만 둠(제목·날짜·주소). 보고서 본문은 저작물마다 붙은 공공누리 유형을 따름(국회예산정책처 저작권정책 https://www.nabo.go.kr/ko/content.do?key=2509260003)",
            "상태": state, "건수": len(rows), "이번에 받음": len(got), "앞서 받은 것 지킴": len(kept), "원천 전체": total,
            "문화(제목)": sum(r["문화"] == "제목" for r in rows), "문화(본문만)": sum(r["문화"] == "본문" for r in rows),
            "응답 칸": cols, "뺀 칸": "본문·첨부 주소·조회수, 부서 이름 꼴이 아닌 작성자(사람 이름일 수 있음)", "오류": err}
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("상태", "건수", "이번에 받음", "원천 전체", "문화(제목)", "응답 칸", "오류")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    run()
