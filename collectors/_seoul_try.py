"""잠깐 쓰는 시험(병합하지 않음): 서울 열린데이터광장의 수도권 생활이동 파일이 실행기에서 열리나, 경기 행정동끼리의 이동이 들었나."""
import collections, csv, io, re, tempfile, urllib.parse, urllib.request, zipfile
UA = {"User-Agent": "Mozilla/5.0 (gov-lib-data)"}
PAGE = "https://data.seoul.go.kr/dataList/OA-22298/F/1/datasetView.do"
try:
    b = urllib.request.urlopen(urllib.request.Request(PAGE, headers=UA), timeout=60).read().decode("utf-8", "replace")
except Exception as e:
    raise SystemExit(f"화면 못 엶: {type(e).__name__} {e}")
print("화면", len(b), re.findall(r"downloadFile\([^)]*\)|fn_[A-Za-z]*[dD]own[^(]*\([^)]*\)", b)[:6])
for m in re.finditer(r"seoul_purpose_admdong1_in_202611", b):
    print(re.sub(r"\s+", " ", b[max(0, m.start() - 500):m.end() + 400])); break
i = b.find("이용조건"); print(re.sub(r"<[^>]+>|\s+", " ", b[i:i + 3000])[:1500])
print(re.findall(r'name="(infId|infSeq|seq|srvType|serviceKind)"[^>]*value="([^"]*)"', b), re.findall(r"https?://datafile[^\"' ]+", b)[:5])
