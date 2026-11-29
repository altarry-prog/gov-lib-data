"""(임시) 프리즘: 검색 쪽수 인자·결과 칸·상세·보고서 내려받기. PR 전에 지운다."""
import json, re, sys, os, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
H = {**ac.spec_fetch.UA, "Content-Type": "application/json", "Origin": "https://www.prism.go.kr", "Referer": "https://www.prism.go.kr/"}
def post(u, d, raw=False):
    req = urllib.request.Request(u, data=json.dumps(d).encode(), headers=H)
    with urllib.request.urlopen(req, timeout=60) as r:
        b = r.read(); return (b, r.headers) if raw else b.decode("utf-8", "replace")
t = ac.http_get("https://www.prism.go.kr/static/js/main.515bd84b.js").decode("utf-8", "replace")
def snip(key, n=2, b=1600, a=300):
    for m in list(re.finditer(re.escape(key), t))[:n]:
        print("  ..", re.sub(r"\s+", " ", t[max(0, m.start()-b):m.end()+a]))
print("== totalSearch 앞"); snip("/search/totalSearch.do", 1, 2200, 50)
for k in ("/v1/researchsrch/info", "/v1/progress/download-file", "/v1/progress/download-document", "list-research"):
    print("== key", k); snip(k, 2, 500, 700)
P = "https://api.prism.go.kr/prism-be-prtl"; A = "https://api.prism.go.kr/prism-be-asmt"
r = json.loads(post(P + "/search/totalSearch.do", {"query": "도서관", "category": "report"}))
print("REPORT", json.dumps(r.get("report"), ensure_ascii=False)[:2500])
r = json.loads(post(P + "/search/totalSearch.do", {"query": "도서관"}))
it = r["task_inform"]["searchResultList"][0]
print("TASK KEYS", list(it.keys()))
aid = it["DOCID"].lstrip("#")
for path, d in (("/v1/researchsrch/info", {"asmtId": aid}), ("/v1/researchsrch/list-research", {"asmtId": aid}), ("/v1/researchsrch/list-research", {"query": "도서관", "currentPage": 1, "pageSize": 3})):
    try: print("INFO", path, post(A + path, d)[:2500])
    except Exception as e: print("INFO err", path, e)
