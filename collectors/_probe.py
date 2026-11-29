"""(임시) 프리즘: 보고서 파일 종류 코드·내려받기 시험. PR 전에 지운다."""
import json, re, sys, os, urllib.request, collections
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
H = {**ac.spec_fetch.UA, "Content-Type": "application/json", "Origin": "https://www.prism.go.kr", "Referer": "https://www.prism.go.kr/"}
def post(u, d, raw=False):
    req = urllib.request.Request(u, data=json.dumps(d).encode(), headers=H)
    with urllib.request.urlopen(req, timeout=90) as r:
        b = r.read(); return (b, dict(r.headers)) if raw else b.decode("utf-8", "replace")
t = ac.http_get("https://www.prism.go.kr/static/js/main.515bd84b.js").decode("utf-8", "replace")
for m in sorted(set(re.findall(r'"(D015000\d)"\s*===\s*\w+\s*\?\s*"([^"]{1,40})"', t)))[:30]:
    print("CODE", m)
for m in list(re.finditer("D0150001", t))[:3]:
    print("  ..", re.sub(r"\s+", " ", t[max(0, m.start()-300):m.end()+500]))
P = "https://api.prism.go.kr/prism-be-prtl"; A = "https://api.prism.go.kr/prism-be-asmt"
r = json.loads(post(P + "/search/totalSearch.do", {"query": "도서관", "collection": "report", "startCount": 0, "listCount": 50}))
rep = r["report"]; print("report total", rep["totalCount"], "got", len(rep["searchResultList"]))
print(collections.Counter((x["FILE_TYPE_CD"], x["FILE_NM"][:25]) for x in rep["searchResultList"]).most_common(15))
r2 = json.loads(post(P + "/search/totalSearch.do", {"query": "도서관", "collection": "task_inform", "startCount": 10, "listCount": 50}))
print("task total", r2["task_inform"]["totalCount"], "got", len(r2["task_inform"]["searchResultList"]))
x = next((x for x in rep["searchResultList"] if x["FILE_TYPE_CD"] != "D0150005"), rep["searchResultList"][0])
print("TRY", x["ASMT_ID"], x["FILE_TYPE_CD"], x["FILE_NM"], x["FILE_SZ"])
for how, fn in (("download-file", lambda: post(A + "/v1/progress/download-file", {"asmtId": x["ASMT_ID"], "fileTypeCd": x["FILE_TYPE_CD"], "fileSn": x["FILE_SN"], "fileWkky": x["FILE_WKKY"], "pdfTrsfYn": x.get("PDF_TRSF_TRGT_YN", "N")}, raw=True)),
                ("static", lambda: (ac.http_get("https://www.prism.go.kr" + x["FILE_PATH_NM"] + x["STRG_FILE_NM"]), {}))):
    try:
        b, h = fn(); print("DL", how, len(b), b[:8], h.get("Content-Type"), h.get("Content-Disposition"))
    except Exception as e:
        print("DL err", how, str(e)[:100])
