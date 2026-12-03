"""한국지방행정연구원 지방투자사업관리센터(LIMAC) — 지방 투자사업 타당성조사 수행 목록, 조사지침·연구 목록(limac). 키 없음.

왜: 시·군이 문화시설(도서관·아트센터·박물관·체육시설)을 지을 때 거치는 타당성조사·투자심사 관문.
     어떤 시설이 언제 어떤 조사를 받았는지 = 부천 사업의 선행 사례(2026-12-03 용역 연구원 관점 자료 지도 ③⑨).
원천(2026-12-03 확인, 해외 서버에서도 열림)
- 수행 목록: https://limac.krila.re.kr/investment_list.php?&page=N  (사업명·지역·차수·구분, 약 31쪽)
- 조사지침:  https://limac.krila.re.kr/guideline_list.php?page=N   (제목·발간년도·PDF)
- 연구:      https://limac.krila.re.kr/report_list.php?page=N
저장: data/limac/projects.csv(분야 꼬리표 포함), guidelines.csv, reports.csv, meta.json. 연구자 이름은 저장하지 않는다.
사용: python3 collectors/limac.py
"""
import csv
import datetime as dt
import html
import json
import os
import re
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "limac")
BASE = "https://limac.krila.re.kr/"
LICENSE = "한국지방행정연구원 누리집 공개 목록(제목·지역·차수·구분·주소만). 보고서 원문은 원천 주소에서(공공누리 유형은 원문마다)"
AREA = [("도서관", r"도서관"), ("박물관·기념관·전시", r"박물관|기념관|역사관|전시관|유적공원|기록관"),
        ("공연·예술", r"아트센터|문화예술회관|공연장|극장|예술|아트"), ("체육", r"체육|스포츠|경기장|야구|축구|수영|골프|선수촌|빙상|파크골프|체육관"),
        ("관광·휴양", r"관광|휴양|캠핑|테마파크|리조트|케이블카|출렁다리|전망대"), ("문화 복합", r"문화|복합|커뮤니티|생활SOC|청소년|복지"),
        ("공원·추모", r"공원|추모|수목원")]


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data limac"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def area(name):
    for a, p in AREA:
        if re.search(p, name):
            return a
    return ""


def parse_projects(page):
    out = []
    for li in re.findall(r"<li><div class=\"pl\">(.*?)</div></li>", page, re.S):
        tit = re.search(r'class="tit[^"]*">(.*?)</p>', li, re.S)
        loc = re.search(r"<strong class=\"fs0\">지역</strong>(.*?)</span>", li, re.S)
        cal = re.search(r"<strong class=\"fs0\">날짜</strong>(.*?)</span>", li, re.S)
        cat = re.search(r"<strong class=\"fs0\">구분</strong>(.*?)</span>", li, re.S)
        idx = re.search(r"investment_form\.php\?idx=(\d+)", li)
        if not tit:
            continue
        name = text(tit.group(1))
        sido, _, sgg = text(loc.group(1) if loc else "").partition(">")
        out.append({"idx": idx.group(1) if idx else "", "사업명": name, "시도": sido.strip(), "시군구": sgg.strip(),
                    "차수": text(cal.group(1)) if cal else "", "구분": text(cat.group(1)) if cat else "", "분야": area(name)})
    return out


def parse_docs(page):
    """지침·연구 목록 표(<tr>): 제목, 분류, 발간년도, PDF 주소(연구자 칸은 버림)."""
    out = []
    for tr in re.findall(r"<tr>(.*?)</tr>", page, re.S):
        idx = re.search(r"go_to_form\('\?idx=(\d+)", tr)
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if not idx or len(tds) < 5:
            continue
        title = text(tds[1])
        out.append({"idx": idx.group(1), "제목": title, "분류": text(tds[2]), "발간년도": text(tds[4]),
                    "PDF": f"https://krila.re.kr/download_report.php?idx={idx.group(1)}&type=pdf", "분야": area(title)})
    return out


def crawl(path, parse, get, log, max_pages=80, wait=1.0):
    rows, seen, fails = [], set(), []
    for p in range(1, max_pages + 1):
        u = f"{BASE}{path}?list_type=list&page={p}"
        page = None
        for i in range(3):
            try:
                page = get(u)
                break
            except Exception as e:  # noqa: BLE001
                err = str(e)[:100]
                time.sleep(3 * (i + 1))
        if page is None:
            fails.append(f"{path} {p}쪽: {err}")
            continue
        got = [r for r in parse(page) if (r.get("idx") or r.get("사업명") or r.get("제목")) not in seen]
        if not got:
            break
        for r in got:
            seen.add(r.get("idx") or r.get("사업명") or r.get("제목"))
        rows += got
        time.sleep(wait)
    log(f"{path}: {len(rows)}건")
    return rows, fails


def save(rows, path, fields):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def run(get=http_get, log=print, out=OUT, today=None, wait=1.0):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    proj, f1 = crawl("investment_list.php", parse_projects, get, log, wait=wait)
    gl, f2 = crawl("guideline_list.php", parse_docs, get, log, wait=wait)
    rp, f3 = crawl("report_list.php", parse_docs, get, log, wait=wait)
    if proj:
        save(proj, os.path.join(out, "projects.csv"), ["idx", "사업명", "시도", "시군구", "차수", "구분", "분야"])
    if gl:
        save(gl, os.path.join(out, "guidelines.csv"), ["idx", "제목", "분류", "발간년도", "PDF", "분야"])
    if rp:
        save(rp, os.path.join(out, "reports.csv"), ["idx", "제목", "분류", "발간년도", "PDF", "분야"])
    culture = [r for r in proj if r["분야"]]
    meta = {"자료": "LIMAC 지방 투자사업 타당성조사 수행 목록·조사지침·연구 목록", "원천": BASE, "수집일": today,
            "건수": {"수행 사업": len(proj), "문화·체육·관광 등 꼬리표": len(culture), "조사지침": len(gl), "연구": len(rp)},
            "분야별": {a: sum(1 for r in proj if r["분야"] == a) for a, _ in AREA},
            "실패": (f1 + f2 + f3)[:20], "상태": "성공" if proj and not (f1 + f2 + f3) else ("일부" if proj else "실패"),
            "이용조건": LICENSE, "비고": "연구자 이름 칸은 저장하지 않음"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps(meta["건수"], ensure_ascii=False))
    return meta


if __name__ == "__main__":
    run()
