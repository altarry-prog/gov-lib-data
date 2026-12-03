"""해외 정책 검증·평가 자료 목록(intl-eval) — 세분화 표 '단계 9(평가)'와 용역 검증 틀의 해외판. 키 없음.

원천(2026-12-03 확인, 해외 서버에서 열림)
- 영국 감사원(NAO) 보고서: https://www.nao.org.uk/wp-json/wp/v2/report?per_page=100&page=N  (워드프레스 공개 API, robots 허용)
- 영국 정부 GOV.UK 검색 API: https://www.gov.uk/api/search.json
    · 문화부(DCMS) 연구·통계·평가 문서(filter_organisations=department-for-culture-media-and-sport, research_and_statistics)
    · 재무부(HM Treasury) 사업평가 지침(Green Book·Magenta Book 등)
저장: data/intl/eval/nao_reports.csv(제목·날짜·주소·문화 꼬리표), gov_uk_dcms.csv, gov_uk_treasury_guidance.csv, meta.json.
본문은 원천 주소에서 본다(목록만). 미국 감사원(GAO)은 robots.txt 접근이 막혀 넣지 않음.
사용: python3 collectors/intl_eval.py
"""
import csv
import datetime as dt
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "intl", "eval")
NAO = "https://www.nao.org.uk/wp-json/wp/v2/report?per_page=100&page={p}&_fields=id,date,link,title"
GOVUK = "https://www.gov.uk/api/search.json"
CULT = re.compile(r"(?i)museum|galler|librar|heritage|arts?\b|cultur|\bsports?\b|olympic|tourism|broadcast|bbc|film|creative|dcms|"
                  r"listed building|archive|stadium|leisure|digital, culture")
LICENSE = "Open Government Licence v3.0(영국 정부·NAO 공개 자료) — 목록(제목·날짜·주소)만 둔다"


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data intl-eval"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def tries(get, u, n=3):
    last = ""
    for i in range(n):
        try:
            return get(u)
        except Exception as e:  # noqa: BLE001
            last = str(e)[:120]
            time.sleep(3 * (i + 1))
    raise RuntimeError(last)


def nao(get, wait, log, max_pages=60):
    rows, fails = [], []
    for p in range(1, max_pages + 1):
        try:
            text = tries(get, NAO.format(p=p))
        except RuntimeError as e:
            if "400" in str(e):     # 마지막 쪽 다음은 400
                break
            fails.append(f"NAO {p}쪽: {e}")
            continue
        items = json.loads(text)
        if not items:
            break
        for it in items:
            t = html.unescape((it.get("title") or {}).get("rendered", ""))
            rows.append({"id": it.get("id"), "날짜": str(it.get("date", ""))[:10], "제목": t, "주소": it.get("link", ""),
                         "문화": "Y" if CULT.search(t) else ""})
        if len(items) < 100:
            break
        time.sleep(wait)
    log(f"NAO {len(rows)}건")
    return rows, fails


def govuk(get, params, wait, log, label, cap=3000):
    rows, fails, start = [], [], 0
    while start < cap:
        q = dict(params, count=500, start=start, fields="title,link,public_timestamp,format,description")
        u = GOVUK + "?" + urllib.parse.urlencode(q, doseq=True)
        try:
            d = json.loads(tries(get, u))
        except (RuntimeError, ValueError) as e:
            fails.append(f"{label} {start}: {str(e)[:100]}")
            break
        res = d.get("results") or []
        for r in res:
            rows.append({"날짜": str(r.get("public_timestamp", ""))[:10], "형식": r.get("format", ""), "제목": r.get("title", ""),
                         "주소": "https://www.gov.uk" + r.get("link", ""), "요약": (r.get("description") or "")[:200]})
        start += len(res)
        if len(res) < 500 or start >= int(d.get("total") or 0):
            break
        time.sleep(wait)
    log(f"{label} {len(rows)}건")
    return rows, fails


def save(rows, path):
    if not rows:
        return
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def run(get=http_get, log=print, out=OUT, today=None, wait=1.0):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    a, f1 = nao(get, wait, log)
    b, f2 = govuk(get, {"filter_organisations": "department-for-culture-media-and-sport",
                        "filter_content_purpose_supergroup": "research_and_statistics"}, wait, log, "DCMS")
    c, f3 = govuk(get, {"filter_organisations": "hm-treasury", "q": "green book appraisal evaluation guidance"}, wait, log, "Treasury", cap=500)
    c = [r for r in c if re.search(r"(?i)green book|magenta book|appraisal|evaluation", r["제목"])]
    save(a, os.path.join(out, "nao_reports.csv"))
    save(b, os.path.join(out, "gov_uk_dcms.csv"))
    save(c, os.path.join(out, "gov_uk_treasury_guidance.csv"))
    fails = f1 + f2 + f3
    meta = {"자료": "해외 정책 검증·평가 자료 목록(영국 감사원 NAO 보고서, 영국 문화부 연구·통계·평가, 재무부 사업평가 지침)",
            "원천": {"NAO": "https://www.nao.org.uk/reports/", "GOV.UK": "https://www.gov.uk/search/research-and-statistics"},
            "수집일": today, "건수": {"NAO 보고서": len(a), "그중 문화": sum(1 for r in a if r["문화"]), "DCMS 연구·통계": len(b), "재무부 평가 지침": len(c)},
            "실패": fails[:20], "상태": "성공" if (a or b) and not fails else ("일부" if (a or b) else "실패"), "이용조건": LICENSE,
            "비고": "미국 GAO 는 robots.txt 접근 거부로 제외. 호주 ANAO 는 해외 서버 접속 불가(2026-12-03)."}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps(meta["건수"], ensure_ascii=False))
    return meta


if __name__ == "__main__":
    run()
