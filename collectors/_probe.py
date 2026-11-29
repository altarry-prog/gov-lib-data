import re, sys, os
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
js = re.sub(r"\s+", " ", ac.http_get("https://www.data.go.kr/js/biz/mvc/std/std-download-manager.js").decode("utf-8", "replace"))
for name in ("getHeader", "getData", "preProcessDataParam", "preProcessDataInfo"):
    for m in re.finditer(r"(?:async\s+)?" + name + r"\s*\([^)]*\)\s*\{", js):
        print("==", name, js[m.start():m.start()+1100]); break
