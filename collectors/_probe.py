"""(임시) 표준데이터 화면의 파일 받기 순서 확인. PR 전에 지운다."""
import re, sys, os
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
import research as R
def snip(t, key, n=3, w=500):
    for m in list(re.finditer(re.escape(key), t))[:n]:
        print("  ..", re.sub(r"\s+", " ", t[max(0, m.start()-w):m.end()+w]))
raw = ac.http_get("https://www.data.go.kr/data/15013109/standard.do").decode("utf-8", "replace")
print("== page", len(raw))
for k in ("stdCsvDownloadBtn", "atchFileId", "fileDetailSn", "std-download-manager", "fn_fileDataDown"):
    print("== key", k); snip(raw, k, 2, 400)
js = ac.http_get("https://www.data.go.kr/js/biz/mvc/std/std-download-manager.js").decode("utf-8", "replace")
print("== js", len(js)); print(re.sub(r"\s+", " ", js)[:6000])
try:
    b, how = R.fetch_file("https://www.data.go.kr/data/15013109/fileData.do")
    print("fileData 경로:", how, None if b is None else (len(b), b[:60]))
except Exception as e:
    print("fileData err", e)
