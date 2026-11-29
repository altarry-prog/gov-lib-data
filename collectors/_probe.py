"""(임시) 프리즘 내부 자료 주소 찾기. PR 전에 지운다."""
import re, sys, os
sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac
base = "https://www.prism.go.kr"
raw = ac.http_get(base + "/homepage/main/retrieveMain.do").decode("utf-8", "replace")
print(raw[:1400])
for js in re.findall(r'src="([^"]+\.js)"', raw):
    try:
        t = ac.http_get(base + js if js.startswith("/") else js).decode("utf-8", "replace")
    except Exception as e:
        print("js err", js, e); continue
    print("== js", js, len(t))
    for m in sorted(set(re.findall(r"[\"'`](/[A-Za-z0-9_/\-]*(?:api|retrieve|search|research|select|list)[A-Za-z0-9_/\-\.]*)[\"'`]", t)))[:150]:
        print("  ", m)
