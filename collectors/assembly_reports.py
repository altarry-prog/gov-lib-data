"""국회 보고서 목록(2026-12-03 세분화 표 '단계 9 평가'): 국정감사 결과보고서, 국회의원 소규모 연구용역 결과보고서.

원천: 열린국회정보 오픈API
- 국정감사 결과보고서 AUDITREPORTRESULT (보고서 년도·위원회·제목·PDF/HWP 주소)
- 국회의원 소규모 연구용역 결과보고서 nfvmtaqoaldzhobsw (대별 UNIT_CD 필수, 20~22대)
키 ASSEMBLY_KEY(환경변수, 기록에서 가림). 의원 이름 칸(ASBLM_NM)은 저장하지 않는다(개인 이름 저장 안 함 규칙).
결과: data/assembly/audit_reports.csv, small_research.csv, reports_meta.json. 문화 낱말·문화체육관광위원회는 '문화' 칸에 표시.
"""
import csv, datetime as dt, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from assembly_bills import CULTURE, COMMITTEE, api_rows, http_get  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "assembly")
AUDIT = "https://open.assembly.go.kr/portal/openapi/AUDITREPORTRESULT"
SMALL = "https://open.assembly.go.kr/portal/openapi/nfvmtaqoaldzhobsw"
UNITS = {"100020": "제20대", "100021": "제21대", "100022": "제22대"}
DROP = {"ASBLM_NM"}


def pull(get, key, url, name, size=1000, **q):
    rows, n, total = [], 1, None
    while True:
        r, t, msg = api_rows(get, key, url, name, pIndex=n, pSize=size, **q)
        if msg and not r:
            return rows, total, msg
        total = t
        rows += r
        if not r or len(rows) >= (total or 0):
            return rows, total, ""
        n += 1


def tag(text, cmit=""):
    return "문화" if CULTURE.search(text or "") or COMMITTEE.search(cmit or "") else ""


def write(path, rows):
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols and k not in DROP]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def run(get=http_get, out=OUT, today=None, log=print):
    key = os.environ.get("ASSEMBLY_KEY", "").strip()
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    meta = {"자료": "국회 국정감사 결과보고서·국회의원 소규모 연구용역 결과보고서 목록", "원천": "https://open.assembly.go.kr",
            "호출": [AUDIT, SMALL], "수집일": today, "이용조건": "열린국회정보 오픈API(출처: 국회사무처 열린국회정보 표시)",
            "뺀 칸": "의원 이름(ASBLM_NM)"}
    if not key:
        meta["상태"] = "키 없음"
        json.dump(meta, open(os.path.join(out, "reports_meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    errs = []
    try:
        a, t, msg = pull(get, key, AUDIT, "AUDITREPORTRESULT")
        for r in a:
            r["문화"] = tag(r.get("RPT_TTL"), r.get("CMIT_NM"))
        write(os.path.join(out, "audit_reports.csv"), a)
        meta["국정감사 결과보고서"] = {"건수": len(a), "원천 전체": t, "문화": sum(1 for r in a if r["문화"])}
        if msg:
            errs.append(f"국정감사: {msg}")
    except Exception as e:  # noqa: BLE001
        errs.append(f"국정감사: {str(e)[:150]}")
    small = []
    for cd, nm in UNITS.items():
        try:
            s, t, msg = pull(get, key, SMALL, "nfvmtaqoaldzhobsw", UNIT_CD=cd)
            small += s
            if msg and not s:
                errs.append(f"소규모 연구용역 {nm}: {msg}")
        except Exception as e:  # noqa: BLE001
            errs.append(f"소규모 연구용역 {nm}: {str(e)[:150]}")
    for r in small:
        r["문화"] = tag(r.get("RPT_TITLE"))
    if small:
        write(os.path.join(out, "small_research.csv"), small)
    meta["소규모 연구용역 결과보고서"] = {"건수": len(small), "문화": sum(1 for r in small if r["문화"]), "대": list(UNITS.values())}
    meta["오류"] = errs
    meta["상태"] = "성공" if not errs else ("일부" if (small or meta.get("국정감사 결과보고서")) else "실패")
    json.dump(meta, open(os.path.join(out, "reports_meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta.get(k) for k in ("국정감사 결과보고서", "소규모 연구용역 결과보고서", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    run()
