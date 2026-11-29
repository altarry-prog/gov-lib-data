"""(임시) 정책연구용역 목록 데이터 찾기·내려받기 경로 확인. PR 전에 지운다."""
import collections, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
rows, total, path = ac.fetch_rows(os.environ["DATA_GO_KR_KEY"], log=lambda *a: None)
pat = re.compile(r"연구용역|정책연구|연구과제|학술용역|연구보고서|용역\s*(현황|목록|결과)")
hit = [r for r in rows if pat.search(ac.g(r, "목록명"))]
print("후보", len(hit), collections.Counter(ac.g(r, "목록유형") for r in hit))
print("확장자", collections.Counter(ac.g(r, "데이터 확장자") for r in hit).most_common(6))
for r in hit[:400]:
    print("R|", ac.g(r, "목록유형"), "|", ac.g(r, "목록명")[:60], "|", ac.g(r, "기관명"), "|", ac.g(r, "목록 URL"), "|", ac.g(r, "목록 수정일"))
files = [r for r in hit if ac.g(r, "목록유형") == "FILE"][:2]
for r in files:
    u = ac.g(r, "목록 URL")
    raw = ac.http_get(u).decode("utf-8", "replace")
    print("== page", u, len(raw))
    for m in sorted(set(re.findall(r"[^\"'\s<>]{0,60}(?:[Dd]own|atchFile|fileDetailSn|publicDataPk|\.csv)[^\"'\s<>]{0,140}", raw)))[:40]:
        print("  ", m)
    for m in re.findall(r"function\s+\w*[Dd]own\w*\s*\([^)]*\)\s*\{.{0,700}", raw, re.S)[:4]:
        print("  FN", re.sub(r"\s+", " ", m)[:700])
for u in ("https://www.prism.go.kr/homepage/main/retrieveMain.do", "https://www.prism.go.kr/homepage/entire/researchList.do"):
    try:
        raw = ac.http_get(u).decode("utf-8", "replace")
        print("== prism", u, len(raw))
        for m in sorted(set(re.findall(r"(?:href|action|url)\s*[=:]\s*[\"']([^\"']{5,160})", raw)))[:60]:
            print("  ", m)
    except Exception as e:
        print("prism err", u, str(e)[:120])
