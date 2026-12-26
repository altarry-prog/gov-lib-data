"""잠깐 쓰는 시험(병합하지 않음): SGIS 전국사업체조사를 읍면동·산업분류로 받을 수 있나."""
import collections, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sgis_pop as S
get = S.http_get
K, X = os.environ["SGIS_KEY"], os.environ["SGIS_SECRET"]
tok = S.token(get, K, X)
def q(path, **a):
    d = S.call(get, path, hide=(tok,), accessToken=tok, **a)
    return d.get("errCd"), d.get("errMsg"), d.get("result") or []
WANT = re.compile(r"도서관|독서|서적|출판|유아|보육|교육|학원|박물관|미술관|공연|예술|창작|스포츠|체육|오락|게임|노래|영화|복지|커피|여행|인쇄|사진|방송|유원지|문화|문구|기타 서비스|수련|요양|노인")
def walk(deg, code="", lv=0):
    a = {"class_deg": deg}
    if code:
        a["class_code"] = code
    e, m, r = q("stats/industrycode.json", **a)
    if lv == 0:
        print("차수", deg, e, m, len(r), [(x.get("class_code"), x.get("class_nm")) for x in r])
    for x in r:
        c, n = str(x.get("class_code")), x.get("class_nm", "")
        if c == code or not c.startswith(code):
            continue
        if WANT.search(n):
            print("  " * lv, c, n)
        top = c[:1]
        if lv == 0 and top not in "CGIJMNOPQRS":
            continue
        if lv < 4 and len(c) < 6:
            walk(deg, c, lv + 1)
            time.sleep(0.03)
for deg in (11, 10):
    walk(deg)
print("---- 값")
for y in (2024, 2023, 2017, 2010):
    for code in ("P", "P85", "P851", "P8511", "R9021", "R902", "G4761", "Q872"):
        e, m, r = q("stats/company.json", year=y, adm_cd="31", low_search=2, class_code=code)
        b = [x for x in r if str(x.get("adm_cd")).startswith("3105")]
        print(y, code, e, m, len(r), "합", sum(int(x["corp_cnt"]) for x in r if str(x.get("corp_cnt")).isdigit()), "부천", len(b), sum(int(x["corp_cnt"]) for x in b if str(x.get("corp_cnt")).isdigit()), collections.Counter(type(x.get("corp_cnt")).__name__ + ("N" if str(x.get("corp_cnt")) == "N/A" else "") for x in r), collections.Counter(str(x.get("tot_worker")) == "N/A" for x in r), r[:2])
        time.sleep(0.2)
