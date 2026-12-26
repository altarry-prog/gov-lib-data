"""잠깐 쓰는 시험(병합하지 않음): 전국어린이보호구역표준데이터에 유치원이 얼마나 들어 있나. 수만 적는다."""
import collections, csv, gzip, io, os, re, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import standard as S
r = S.fetch_file("15012891")
rows = r["rows"]
print({k: v for k, v in r.items() if k != "rows"}, len(rows))
if not rows:
    sys.exit()
print(list(rows[0]))
nm = next(k for k in rows[0] if "TRGET" in k.upper() or "NM" in k.upper() and "INSTT" not in k.upper())
print("이름 칸", nm)
kind = next((k for k in rows[0] if any("유치원" == str(x.get(k)) for x in rows)), None)
print("종류 칸", kind, collections.Counter(str(x.get(kind)) for x in rows).most_common(12))
def z(b):
    return list(csv.DictReader(io.TextIOWrapper(gzip.GzipFile(fileobj=io.BytesIO(b)), "utf-8-sig")))
A = z(urllib.request.urlopen("https://raw.githubusercontent.com/altarry-prog/edu-data/main/data/portal/15037486/1.csv.gz", timeout=60).read())
norm = lambda s: re.sub(r"\(.*?\)|[^0-9A-Za-z가-힣]", "", str(s))
def sido(x):
    a = " ".join(str(v) for k, v in x.items() if "ADR" in k.upper() or "ADDR" in k.upper())
    return a
zs = [x for x in rows if "유치원" in str(x.get(nm)) or str(x.get(kind)) == "유치원"]
print("유치원 줄", len(zs), "빈 주소", sum(not sido(x).strip() for x in zs))
bu = [x for x in zs if "부천" in sido(x)]
print("부천 줄", len([x for x in rows if "부천" in sido(x)]), "유치원", len(bu))
have = {norm(x[nm]) for x in bu}
E = [x for x in A if "부천" in x["교육지원청명"]]
hit = [x for x in E if norm(x["유치원명"]) in have]
print("부천 공시", len(E), "맞음", collections.Counter(x["설립유형"] for x in hit), "안 맞음", collections.Counter(x["설립유형"] for x in E if x not in hit))
print("목록에 없는 보호구역 유치원", sorted(have - {norm(x["유치원명"]) for x in E})[:30])
by = collections.defaultdict(set)
for x in zs:
    by[norm(x[nm])].add(" ".join(sido(x).split()[:2]))
pr = [x for x in A if x["설립유형"].startswith("사립")]
print("전국 사립", len(pr), "이름이 있는 것", sum(norm(x["유치원명"]) in by for x in pr))
