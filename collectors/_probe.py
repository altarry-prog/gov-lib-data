import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import standard as S
r = S.run("/tmp/std", only="lbrry,festival")
print(json.dumps(r, ensure_ascii=False))
for slug in ("lbrry", "festival"):
    p = f"/tmp/std/{slug}/meta.json"
    if os.path.exists(p):
        m = json.load(open(p, encoding="utf-8")); print(slug, {k: m[k] for k in ("상태", "건수", "원천전체건수", "시군구수", "받은 방법", "버린칸")})
        print(open(f"/tmp/std/{slug}/by_sigungu.csv", encoding="utf-8-sig").read()[:300])
