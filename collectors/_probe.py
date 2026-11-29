"""(임시) 원천 접속 확인. PR 전에 지운다."""
import os, sys, urllib.parse, urllib.request, time
def tryget(name, u, timeout=40):
    t0 = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 gov-lib-data"}), timeout=timeout) as r:
            b = r.read(3000)
        for k in ("LOFIN_KEY", "KOPIS_KEY", "KOBIS_KEY"):
            v = os.environ.get(k)
            if v: b = b.replace(v.encode(), b"***")
        print("OK ", name, r.status, round(time.time()-t0, 1), b[:300].decode("utf-8", "replace").replace("\n", " "))
    except Exception as e:
        print("ERR", name, round(time.time()-t0, 1), str(e)[:90])
L, P, B = os.environ.get("LOFIN_KEY", ""), os.environ.get("KOPIS_KEY", ""), os.environ.get("KOBIS_KEY", "")
tryget("lofin www", f"https://www.lofin365.go.kr/lf/hub/QWGJK?Key={L}&Type=json&pIndex=1&pSize=1&fyr=2026&exe_ymd=20261128")
tryget("lofin root", f"https://lofin365.go.kr/lf/hub/QWGJK?Key={L}&Type=json&pIndex=1&pSize=1&fyr=2026&exe_ymd=20261128")
tryget("lofin http", f"http://www.lofin365.go.kr/lf/hub/QWGJK?Key={L}&Type=json&pIndex=1&pSize=1&fyr=2026&exe_ymd=20261128")
tryget("kopis", f"http://www.kopis.or.kr/openApi/restful/boxoffice?service={P}&ststype=day&date=20261128")
tryget("kopis prfsts", f"http://www.kopis.or.kr/openApi/restful/prfstsArea?service={P}&stdate=20261101&eddate=20261128")
tryget("kobis", f"https://www.kobis.or.kr/kobisopenapi/webservice/rest/boxoffice/searchDailyBoxOfficeList.json?key={B}&targetDt=20261128")
tryget("libsta", "https://www.libsta.go.kr/")
tryget("libsta stat", "https://www.libsta.go.kr/statistics/public/libraryService")
tryget("nl", "https://www.nl.go.kr/")
tryget("kosis", "https://kosis.kr/")
tryget("mcst", "https://www.mcst.go.kr/")
