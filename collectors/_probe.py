"""(임시) 목록유형·표준데이터 값과 표준데이터 화면의 내려받기 경로 확인. PR 전에 지운다."""
import collections, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
rows, total, path = ac.fetch_rows(os.environ["DATA_GO_KR_KEY"])
print("칸:", list(rows[0].keys()))
for k in ("목록유형", "표준데이터여부", "API 유형", "데이터포맷"):
    print(k, collections.Counter(ac.g(r, k) for r in rows).most_common(12))
std = [r for r in rows if ac.g(r, "표준데이터여부") in ("Y", "예", "O", "표준")]
print("표준 후보", len(std))
sc = sorted(((ac.score(r)[0], r) for r in std), key=lambda x: -x[0])
for s, r in sc[:40]:
    print(s, ac.g(r, "목록유형"), ac.g(r, "목록 URL", "목록URL"), ac.g(r, "목록명"), "|", ac.g(r, "제공기관", "기관명"))
for s, r in sc[:2]:
    u = ac.g(r, "목록 URL", "목록URL")
    if not u:
        continue
    raw = ac.http_get(u).decode("utf-8", "replace")
    print("== page", u, len(raw))
    for m in sorted(set(re.findall(r"[^\"'\s<>]{0,80}(?:[Dd]ownload|atchFile|stdFile|fileDetailSn|\.csv)[^\"'\s<>]{0,120}", raw)))[:40]:
        print("  ", m)
    for m in re.findall(r"function\s+\w*[Dd]own\w*\s*\([^)]*\)\s*\{[^}]{0,400}", raw)[:6]:
        print("  FN", m.replace("\n", " ")[:400])
