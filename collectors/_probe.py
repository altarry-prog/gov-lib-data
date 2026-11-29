import re, sys, os, json, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
js = re.sub(r"\s+", " ", ac.http_get("https://www.data.go.kr/js/biz/mvc/std/std-download-manager.js").decode("utf-8", "replace"))
for k in ("getHeader(", "getData(", "preProcessDataParam(", "preProcessDataInfo("):
    for m in list(re.finditer(re.escape("async " + k) + "|" + re.escape(k + "header") + "|" + re.escape(k + "dataParam") + "|" + re.escape(k + "type"), js))[:2]:
        print("==", k, js[m.start():m.start()+900])
raw = ac.http_get("https://www.data.go.kr/data/15013109/standard.do").decode("utf-8", "replace")
print("pk", re.findall(r'id="publicDataPk"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*id="publicDataPk"', raw)[:2])
pk = (re.findall(r'id="publicDataPk"[^>]*value="([^"]+)"', raw) or ["15013109"])[0]
for u in (f"https://www.data.go.kr/download/columList.json?pk={pk}", f"https://www.data.go.kr/download/standard.json?publicDataPk={pk}&page=1&perPage=3"):
    try:
        print("GET", u, ac.http_get(u).decode("utf-8", "replace")[:1200])
    except Exception as e:
        print("GET err", u, e)
