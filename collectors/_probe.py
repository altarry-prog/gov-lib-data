import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import standard as S
r = S.run("/tmp/std")
for k, v in r.items(): print("R", k, v.get("상태"), v.get("건수"), "시군구", v.get("시군구수"), v.get("비고") or "")
