"""(임시) 프리즘: 완료 과제 목록·보고서 내려받기 요청 모양. PR 전에 지운다."""
import json, re, sys, os, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
H = {**ac.spec_fetch.UA, "Content-Type": "application/json", "Origin": "https://www.prism.go.kr", "Referer": "https://www.prism.go.kr/"}
def post(u, d, raw=False):
    req = urllib.request.Request(u, data=json.dumps(d).encode(), headers=H)
    with urllib.request.urlopen(req, timeout=60) as r:
        b = r.read(); return b if raw else b.decode("utf-8", "replace")
t = ac.http_get("https://www.prism.go.kr/static/js/main.515bd84b.js").decode("utf-8", "replace")
def snip(key, n=2, w=450):
    for m in list(re.finditer(re.escape(key), t))[:n]:
        print("  ..", re.sub(r"\s+", " ", t[max(0, m.start()-w):m.end()+w]))
for k in sorted(set(re.findall(r"/v1/researchsrch/[a-z0-9\-]+", t))):
    print("EP", k)
for k in sorted(set(re.findall(r"/v1/[a-z]+/[a-z0-9\-]*(?:dwnld|down|file|atch)[a-z0-9\-]*", t))):
    print("FILE-EP", k)
for k in ("/v1/researchsrch/list\"", "researchsrch/list-srch", "dwnld", "/asmt/retrieve/listResultInfo", "totalSearch.do"):
    print("== key", k); snip(k)
A = "https://api.prism.go.kr/prism-be-asmt"; P = "https://api.prism.go.kr/prism-be-prtl"
for body in ({"query": "도서관", "category": "ALL", "currentPage": 1, "pageSize": 3}, {"query": "도서관"}):
    try: print("TS", post(P + "/search/totalSearch.do", body)[:1500])
    except Exception as e: print("TS err", e)
