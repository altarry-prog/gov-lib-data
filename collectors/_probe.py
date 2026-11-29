"""(임시) 내려받기 함수 모양과 프리즘 요청 모양 확인. PR 전에 지운다."""
import re, sys, os
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
def snip(t, key, n=3, w=500):
    for m in list(re.finditer(re.escape(key), t))[:n]:
        print("  ..", re.sub(r"\s+", " ", t[max(0, m.start()-w):m.end()+w]))
raw = ac.http_get("https://www.data.go.kr/data/15077461/fileData.do").decode("utf-8", "replace")
print("== data.go.kr page")
snip(raw, "fn_fileDataDown", 3, 400)
snip(raw, "atchFileId", 3, 200)
for js in sorted(set(re.findall(r'src="([^"]*(?:file|detail|data)[^"]*\.js[^"]*)"', raw)))[:8]:
    print("js:", js)
    try:
        t = ac.http_get("https://www.data.go.kr" + js if js.startswith("/") else js).decode("utf-8", "replace")
        snip(t, "fn_fileDataDown", 2, 700)
    except Exception as e:
        print(" err", e)
base = "https://www.prism.go.kr"
print("== env.js"); print(ac.http_get(base + "/env.js").decode("utf-8", "replace")[:800])
t = ac.http_get(base + "/static/js/main.515bd84b.js").decode("utf-8", "replace")
for k in ("baseURL", "/v1/entire/list-progress", "/v1/mainHomepage/lately-research-list", "/search/totalSearch.do", "/v1/researchsrch/list", "pdfDownload", "fileDown", "/v1/file"):
    print("== key", k); snip(t, k, 2, 350)
