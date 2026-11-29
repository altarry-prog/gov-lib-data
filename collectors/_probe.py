"""(임시) 지방재정365 QWGJK 응답 칸, KOPIS·KOBIS 확인. PR 전에 지운다."""
import json, os, sys, urllib.parse, urllib.request, datetime as dt
K = os.environ.get("LOFIN_KEY", "")
def get(u, p):
    q = urllib.parse.urlencode(p)
    with urllib.request.urlopen(urllib.request.Request(u + "?" + q, headers={"User-Agent": "gov-lib-data"}), timeout=90) as r:
        return r.read().decode("utf-8", "replace")
day = dt.date.today() - dt.timedelta(days=1)
base = "https://www.lofin365.go.kr/lf/hub/QWGJK"
for extra in ({}, {"wa_laf_cd": "4100000"}):
    try:
        t = get(base, {"Key": K, "Type": "json", "pIndex": "1", "pSize": "3", "fyr": str(day.year), "exe_ymd": day.strftime("%Y%m%d"), **extra})
        print("QWGJK", extra, t.replace(K, "***")[:1800])
    except Exception as e:
        print("err", extra, str(e)[:100])
