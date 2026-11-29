"""(임시) KOPIS·libsta 실제 시험 + 지방재정 대체 자료 찾기. PR 전에 지운다."""
import os, sys, re, collections, json
sys.path.insert(0, os.path.dirname(__file__))
import kopis_stats as K, libsta_all as L, api_catalog as ac
m = K.run(out="/tmp/k", start=(2025, 1)); print("KOPIS", json.dumps(m["결과"], ensure_ascii=False)[:300])
print(open("/tmp/k/area_monthly.csv", encoding="utf-8-sig").read()[:500])
m = L.run([2024], out="/tmp/l", minutes=4); print("LIBSTA", m["상태"], m["받은 (연도,시군구)"], m["실패"][:3])
rows, _, _ = ac.fetch_rows(os.environ["DATA_GO_KR_KEY"], log=lambda *a: None)
pat = re.compile(r"세출|지방재정|예산|재정")
hit = [r for r in rows if pat.search(ac.g(r, "목록명")) and re.search(r"문화|관광|체육|도서관|기능별|분야별|세부사업|지방자치단체|지방재정", ac.g(r, "목록명"))]
print("FIN", len(hit), collections.Counter(ac.g(r, "목록유형") for r in hit))
for r in sorted(hit, key=lambda r: -float(ac.g(r, "다운로드_활용신청건수") or 0))[:40]:
    print("F|", ac.g(r, "목록유형"), "|", ac.g(r, "기관명")[:14], "|", ac.g(r, "목록명")[:60], "|", ac.g(r, "목록 URL"))
