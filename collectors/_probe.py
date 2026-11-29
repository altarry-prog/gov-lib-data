"""(임시) 프리즘 API 요청 확인. PR 전에 지운다."""
import json, sys, os, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
H = {**ac.spec_fetch.UA, "Content-Type": "application/json", "Origin": "https://www.prism.go.kr", "Referer": "https://www.prism.go.kr/"}
def post(u, d):
    req = urllib.request.Request(u, data=json.dumps(d).encode(), headers=H)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")
B = {k: "https://api.prism.go.kr/prism-be-" + k for k in ("asmt", "prtl", "bscs", "stats")}
tests = [("/v1/entire/list-progress", {"asmtNm": "", "prgrsSttsCd": "", "instGrntNo": "", "pageSize": 3, "currentPage": 1}),
         ("/v1/mainHomepage/lately-research-list", {}),
         ("/v1/researchsrch/list-inst", {}),
         ("/v1/entire/list-inst", {}),
         ("/search/totalSearch.do", {"searchText": "도서관", "category": "ALL", "pageSize": 3, "currentPage": 1, "startCount": 0, "listCount": 3})]
for path, d in tests:
    for k, b in B.items():
        try:
            t = post(b + path, d)
            print("OK", k, path, len(t), t[:600].replace("\n", " "))
            break
        except Exception as e:
            print("..", k, path, str(e)[:60])
