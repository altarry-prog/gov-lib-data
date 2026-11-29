import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import file_bulk as FB
s = FB.run("/tmp/fb/data", "/tmp/fb/raw", os.environ["DATA_GO_KR_KEY"], max_n=15, minutes=10)
print("SUM", json.dumps({k: s[k] for k in ("후보", "받은 자료", "실패", "남은 것", "분야별")}, ensure_ascii=False))
import csv
for r in csv.DictReader(open("/tmp/fb/data/_state.csv", encoding="utf-8-sig")):
    if r["수집일"]: print("ST", r["상태"], r["건수"], r["이용허락범위"][:20], "|", r["기관"][:12], "|", r["목록명"][:40], "|", r["비고"][:60])
