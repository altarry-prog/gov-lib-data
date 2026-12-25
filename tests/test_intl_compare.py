"""나라 비교표(intl_compare)와 폴란드 수집기(intl_bdl)·라트비아 표의 시험.

폴란드·라트비아 가짜 응답의 꼴과 숫자는 2026-12-25 원천 API 응답을 열어 본 것을 줄인 것."""
import copy
import csv
import gzip
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "collectors"))
import intl_bdl as B  # noqa: E402
import intl_common as C  # noqa: E402
import intl_compare as M  # noqa: E402
import intl_population as W  # noqa: E402
import intl_pxweb as P  # noqa: E402

QUIET = {"log": lambda *a: None, "today": "2026-12-25"}


def put(root, rel, rows):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if isinstance(rows, dict):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        return
    with (gzip.open if rel.endswith(".gz") else open)(p, "wt", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def table(root, name):
    with open(os.path.join(root, M.OUT, name), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


CONF = {
    "시작 연도": 2000, "보고 기관 기준": 0.9, "배수를 셈하는 해 차이": 3, "비율 보고 기준": 0.95,
    "나라": {"KOR": "한국", "USA": "미국", "AUS": "호주", "CA-QC": "퀘벡"},
    "항목": {"lib": {"이름": "도서관 수", "단위": "관", "1인당": {"이름": "인구 10만 명당 도서관 수", "배수": 100000, "단위": "관"}},
           "visits": {"이름": "방문", "단위": "회", "1인당": {"이름": "1인당 방문", "배수": 1, "단위": "회"}},
           "members": {"이름": "회원", "단위": "명", "1인당": {"이름": "등록률", "배수": 100, "단위": "%"}},
           "opex": {"이름": "운영비", "단위": "통화", "1인당": {"이름": "1인당 운영비", "배수": 1, "단위": "통화"}}},
    "비율": [{"id": "visits_per_lib", "이름": "1관당 방문", "분자": "visits", "분모": "lib", "배수": 1, "단위": "회"}],
    "뺀 원천": [],
    "원천": [
        {"id": "kr", "나라코드": "KOR", "원천": "통계", "meta": "data/indicators/meta.json", "이용조건": "출처 표시", "이용조건 확인": "출처", "통화": "KRW", "기본": {"읽기": "한국"},
         "인구": {"읽기": "한국 인구", "뜻": "주민등록"}, "줄": [{"항목": "lib", "원래": "관수", "견줌": "기준", "지표": "lib_count"}, {"항목": "visits", "원래": "방문", "견줌": "기준", "지표": "visits_pc"},
                                                   {"항목": "members", "원래": "회원", "견줌": "기준", "지표": "members_rate"}, {"항목": "opex", "원래": "결산", "견줌": "기준", "지표": "budget_pc", "배수": 1000}]},
        {"id": "us", "나라코드": "USA", "원천": "IMLS", "meta": "data/intl/imls/meta.json", "이용조건": "공공", "이용조건 확인": "공개 이용", "통화": "USD",
         "기본": {"읽기": "긴 표", "파일": "data/intl/imls/national.csv", "연도 칸": "연도", "값 칸": "값", "보고 칸": "보고 기관 수"}, "인구": {"고르기": {"항목": ["POP"]}, "뜻": "서비스 인구"},
         "줄": [{"항목": "lib", "원래": "CEN+BR", "견줌": "견줄 수 있음", "고르기": {"항목": ["CEN", "BR"]}}, {"항목": "visits", "원래": "VISITS", "견줌": "주의", "고르기": {"항목": ["VISITS"]}},
               {"항목": "members", "원래": "REG", "견줌": "견줄 수 없음", "주의": "뜻이 다름", "고르기": {"항목": ["REG"]}}, {"항목": "opex", "원래": "OPEX", "견줌": "주의", "고르기": {"항목": ["OPEX"]}}]},
        {"id": "au", "나라코드": "AUS", "원천": "ALIA", "meta": "data/intl/au/meta.json", "이용조건": "CC BY 4.0", "이용조건 확인": "CC BY 4.0", "통화": "AUD", "기간": {"기본": "{p}-07~{y}-06"},
         "기본": {"읽기": "넓은 표", "파일": "data/intl/au/n.csv.gz", "줄 칸": "항목"}, "줄": [{"항목": "visits", "원래": "Visits", "견줌": "주의", "줄 이름": "Visits"}, {"항목": "opex", "원래": "Exp", "견줌": "주의", "줄 이름": "Exp"}],
         "원천이 낸 1인당": [{"항목": "visits", "원래": "Visits per capita", "견줌": "주의", "줄 이름": "Visits per capita"}]},
        {"id": "qc", "나라코드": "CA-QC", "원천": "BAnQ", "meta": "data/intl/qc/meta.json", "이용조건": "CC BY 4.0", "이용조건 확인": "CC BY 4.0", "통화": "CAD", "분모 뜻": "답한 기관의 인구",
         "기본": {"읽기": "기관 표", "파일": "data/intl/qc/k.csv", "항목 칸": "항목", "기관 칸": "기관", "값 칸": "값", "연도 칸": "연도", "분모 항목": "인구", "뺄 기관": "국립"},
         "줄": [{"항목": "visits", "원래": "Entrées", "견줌": "주의", "항목 이름": "방문"}, {"항목": "lib", "원래": "Points", "견줌": "주의", "항목 이름": "지점"}]},
    ]}


def fill(root):
    ind = [["시도", "시군구", "지표id", "분자"]]
    for sg, l, v, m, b in (("가시", 2, 100, 50, 7), ("나군", 1, 50, 30, 3)):
        ind += [["경기", sg, "lib_count", l], ["경기", sg, "visits_pc", v], ["경기", sg, "members_rate", m], ["경기", sg, "budget_pc", b]]
    put(root, "data/indicators/by_sigungu_2024.csv", ind)
    put(root, "data/indicators/meta.json", {"만든 날": "2026-12-01", "이용조건": "출처 표시"})
    put(root, "data/population/by_sigungu_202412.csv", [["시도", "시군구", "총인구"], ["경기", "가시", "70"], ["경기", "가시 원구", "40"], ["경기", "가시 투구", "30"], ["경기", "나군", "30"]])
    nat = [["연도", "항목", "값", "보고 기관 수"]]
    for y, p, c, b, v, r, n in ((2023, 1000, 5, 5, 2000, 400, 100), (2024, 1000, 6, 6, 900, 500, 70)):
        nat += [[y, "POP", p, 100], [y, "CEN", c, 100], [y, "BR", b, 100], [y, "VISITS", v, n], [y, "REG", r, 100], [y, "OPEX", 5000, 100]]
    nat += [[2022, "CEN", 9, 100]]   # BR 이 없는 해는 더하지 않는다
    put(root, "data/intl/imls/national.csv", nat)
    put(root, "data/intl/imls/meta.json", {"수집일": "2026-12-02", "이용조건": "공개 이용 자료"})
    put(root, "data/intl/au/n.csv.gz", [["항목", "2022-23", "2023-24", "비고"], ["Visits", "n/a", "1,200", ""], ["Visits per capita", "3.0", "3.2", ""], ["Exp", "-", "$1,383.42m", ""]])
    put(root, "data/intl/au/meta.json", {"수집일": "2026-12-03", "이용조건": "CC BY 4.0"})
    put(root, "data/intl/qc/k.csv", [["연도", "기관", "항목", "값"], [2024, "a", "인구", 100], [2024, "b", "인구", 900], [2024, "a", "방문", 500], [2024, "a", "지점", 2], [2024, "b", "지점", 3],
                                     [2024, "국립관", "방문", 99999]])
    put(root, "data/intl/qc/meta.json", {"수집일": "2026-12-03", "이용조건": "CC BY 4.0"})


class TCompare(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        fill(self.root)

    def go(self, conf=None):
        m = M.run(self.root, conf or copy.deepcopy(CONF), **QUIET)
        return m, {(r["나라코드"], r["항목id"], r["연도"]): r for r in table(self.root, "by_country.csv")}, {(r["나라코드"], r["지표id"], r["연도"]): r for r in table(self.root, "per_capita.csv")}

    def test_values(self):
        m, long, pc = self.go()
        self.assertEqual((m["상태"], m["건너뜀"]), ("완료", []))
        self.assertEqual((long["KOR", "lib", "2024"]["값"], long["KOR", "opex", "2024"]["값"], long["KOR", "opex", "2024"]["단위"]), ("3", "10000", "KRW"))
        self.assertEqual((pc["KOR", "visits_pc", "2024"]["값"], pc["KOR", "visits_pc", "2024"]["분모"]), ("1.5", "100"))   # 일반구 줄은 인구에 두 번 더하지 않음
        self.assertEqual(long["USA", "lib", "2023"]["값"], "10")
        self.assertNotIn(("USA", "lib", "2022"), long)
        self.assertEqual(long["AUS", "opex", "2024"]["값"], "1383420000")
        self.assertEqual(long["AUS", "visits", "2024"]["기간"], "2023-07~2024-06")
        self.assertNotIn(("AUS", "visits", "2023"), long)

    def test_population_missing_and_source_value(self):
        _, _, pc = self.go()
        a = pc["AUS", "opex_pc", "2024"]
        self.assertEqual((a["값"], a["분모"], a["셈"]), ("", "", "인구 자료 없음"))
        b = pc["AUS", "visits_pc", "2024"]
        self.assertEqual((b["값"], b["셈"], b["분자"]), ("3.2", "원천이 낸 값(Visits per capita)", "1200"))
        self.assertEqual(pc["AUS", "visits_pc", "2023"]["값"], "3")

    def test_common_population(self):
        """원천에 인구가 없을 때만 공통 인구로 나눈다. 원천이 낸 1인당 값과 '공통 인구 안 씀' 이 먼저다."""
        c = copy.deepcopy(CONF)
        c["공통 인구"] = {"파일": "data/intl/population/population.csv", "meta": "data/intl/population/meta.json", "이용조건 확인": "CC BY 4.0", "뜻": "총인구"}
        m, _, pc = self.go(c)
        self.assertTrue(any(x.startswith("공통 인구: 아직") for x in m["건너뜀"]))
        self.assertEqual(pc["AUS", "opex_pc", "2024"]["값"], "")
        put(self.root, "data/intl/population/meta.json", {"이용조건": "CC BY 4.0(표시)"})
        put(self.root, "data/intl/population/population.csv", [["나라코드", "연도", "인구"], ["AUS", "2024", "1000000"], ["USA", "2023", "1"], ["KOR", "2024", "1"]])
        m, _, pc = self.go(c)
        a = pc["AUS", "opex_pc", "2024"]
        self.assertEqual((m["건너뜀"], a["값"], a["분모"], a["셈"], a["분모 뜻"]), ([], "1383.42", "1000000", "분자÷공통 인구", "총인구"))
        self.assertEqual(pc["AUS", "visits_pc", "2024"]["값"], "3.2")
        self.assertEqual((pc["USA", "visits_pc", "2023"]["값"], pc["KOR", "visits_pc", "2024"]["값"]), ("2", "1.5"))   # 제 인구가 있는 원천은 그대로
        c["원천"][2]["공통 인구 안 씀"] = "까닭"
        self.assertEqual(self.go(c)[2]["AUS", "opex_pc", "2024"]["값"], "")
        put(self.root, "data/intl/population/meta.json", {"이용조건": "CC BY-NC 4.0"})
        self.assertTrue(any("막음" in x for x in self.go(c)[0]["건너뜀"]))

    def test_institutions(self):
        _, long, pc = self.go()
        v = pc["CA-QC", "visits_pc", "2024"]
        self.assertEqual((v["값"], v["분모"], long["CA-QC", "visits", "2024"]["보고 기관 수"]), ("5", "100", "1"))   # 답한 기관의 인구로만 나눔, 국립은 뺌
        self.assertNotIn(("CA-QC", "visits_per_lib", "2024"), pc)   # 답한 기관이 다르면 나누지 않음

    def test_latest(self):
        self.go()
        last = {(r["나라코드"], r["지표id"]): r for r in table(self.root, "latest.csv")}
        u = last["USA", "visits_pc"]   # 2024 는 70곳만 답해 2023 을 씀
        self.assertEqual((u["연도"], u["값"], u["한국 값"], u["한국의 몇 배"]), ("2023", "2", "1.5", "1.33"))
        self.assertEqual((last["USA", "members_pc"]["한국의 몇 배"], last["USA", "members_pc"]["견줌"]), ("", "견줄 수 없음"))
        self.assertEqual(last["USA", "opex_pc"]["한국의 몇 배"], "")   # 통화가 다름
        low = [r for r in table(self.root, "by_country.csv") if (r["나라코드"], r["항목id"], r["연도"]) == ("USA", "visits", "2024")][0]
        self.assertEqual(low["견줌"], "견줄 수 없음")
        self.assertIn("70곳만", low["주의"])

    def test_one_source_fails_rest_go_on(self):
        os.remove(os.path.join(self.root, "data/intl/imls/national.csv"))
        put(self.root, "data/intl/au/n.csv.gz", [["항목", "2023-24"], ["Visits", "모름"], ["Exp", "$1m"]])
        m, long, _ = self.go()
        self.assertEqual(m["상태"], "일부")
        self.assertIn(("AUS", "opex", "2024"), long)
        self.assertIn(("KOR", "lib", "2024"), long)
        self.assertFalse([k for k in long if k[0] == "USA"])
        self.assertTrue(any(x.startswith("au visits") and "수가 아님" in x for x in m["건너뜀"]))

    def test_terms(self):
        put(self.root, "data/intl/au/meta.json", {"이용조건": "CC BY-NC 4.0"})
        put(self.root, "data/intl/qc/meta.json", {"이용조건": "문의 필요"})
        m, long, _ = self.go()
        self.assertFalse([k for k in long if k[0] in ("AUS", "CA-QC")])
        self.assertTrue(any("막음" in x for x in m["건너뜀"]) and any("다름" in x for x in m["건너뜀"]))

    def test_nothing_keeps_old(self):
        self.go()
        was = open(os.path.join(self.root, M.OUT, "by_country.csv"), "rb").read()
        c = copy.deepcopy(CONF)
        for s in c["원천"]:
            s["meta"] = "없음.json"
        self.assertEqual(M.run(self.root, c, **QUIET)["상태"], "실패")
        self.assertEqual(open(os.path.join(self.root, M.OUT, "by_country.csv"), "rb").read(), was)

    def test_same_content_same_files(self):
        self.go()
        read = lambda: [open(os.path.join(self.root, M.OUT, f), "rb").read() for f in sorted(os.listdir(os.path.join(self.root, M.OUT)))]  # noqa: E731
        a = read()
        M.run(self.root, copy.deepcopy(CONF), log=lambda *x: None, today="2027-01-11")
        self.assertEqual(read(), a)

    def test_duplicate_rows_are_not_summed(self):
        p = os.path.join(self.root, "data/intl/imls/national.csv")
        with open(p, "a", encoding="utf-8", newline="") as f:
            f.write("2023,VISITS,2001,100\r\n")
        m, long, _ = self.go()
        self.assertTrue(any("두 번" in x for x in m["건너뜀"]))
        self.assertNotIn(("USA", "visits", "2023"), long)

    def test_cells_check_labels(self):
        put(self.root, "data/x.csv", [["区　分", "計"], ["貸出冊数", "1,234"], ["", "…"]])
        good = {"연도": 2024, "파일": "data/x.csv", "칸": [[1, 1]], "확인": [[1, 0, "貸出冊数"], [0, 0, "区 分"]]}
        got = M.read_cells(M.Files(self.root), {"자리": [good, dict(good, 연도=2021, 확인=[[1, 0, "登録者数"]]), dict(good, 연도=2018, 칸=[[2, 1]])]}, "JPN")
        self.assertEqual(got["JPN", 2024]["값"], 1234)
        self.assertNotIn(("JPN", 2018), got)
        self.assertEqual(len(got["_탈"]), 1)

    def test_num_year(self):
        self.assertEqual([M.num(x) for x in ("1,409", "$137.76m", "36.3%", "n/a", "", "-", "..", "－", "1.2E3")], [1409, 137760000, 36.3, None, None, None, None, None, 1200])
        for bad in ("모름", "12명", "1 2"):
            self.assertRaises(ValueError, M.num, bad)
        self.assertEqual([M.year_of(x) for x in ("2024", "2024-25", "1999-00", "2011年")], [2024, 2025, 2000, 2011])
        self.assertRaises(ValueError, M.year_of, "2024-26")


class TRealConf(unittest.TestCase):
    """저장소의 정의 파일이 저장소의 자료와 맞는지."""

    def setUp(self):
        with open(os.path.join(ROOT, M.CONF), encoding="utf-8") as f:
            self.conf = json.load(f)

    def test_shape(self):
        for s in self.conf["원천"]:
            self.assertTrue(s["이용조건"] and s["이용조건 확인"], s["id"])
            for ln in s["줄"] + s.get("원천이 낸 1인당", []):
                self.assertIn(ln["항목"], self.conf["항목"])
                self.assertIn(ln["견줌"], M.GRADE)
                self.assertTrue(ln["원래"])
                if ln["견줌"] == "견줄 수 없음":
                    self.assertTrue(ln.get("주의"), f"{s['id']} {ln['항목']}: 까닭이 없음")
        self.assertTrue(all(x["까닭"] for x in self.conf["뺀 원천"]))

    def test_builds_from_repo(self):
        """달마다 자료가 새로 들어와도 시험이 모든 수집을 막지 않게, 원천 하나둘이 빠지는 것은 여기서 잡지 않는다(meta 의 건너뜀에 남는다)."""
        longs, rates, state, _, _, _ = M.build(self.conf, ROOT)
        self.assertGreater(sum(s["줄"] > 0 for s in state), len(state) / 2)
        got = {(r["나라코드"], r["항목id"], r["연도"]): r["값"] for r in longs}
        self.assertEqual(len(got), len(longs))   # 나라·항목·연도마다 한 줄
        if ("JPN", "loans_print", 2024) in got:   # 통계표 화면에서 눈으로 읽은 값
            self.assertEqual((got["JPN", "lib", 2024], got["JPN", "loans_print", 2024], got["JPN", "staff_head", 2015]), ("3400", "593895145", "39828"))
        for r in rates:
            if r["셈"] == "분자÷인구" and r["나라코드"] == "KOR":
                self.assertGreater(float(r["분모"]), 4e7)

    def test_no_person_info(self):
        d = os.path.join(ROOT, M.OUT)
        for f in os.listdir(d) if os.path.isdir(d) else []:
            with open(os.path.join(d, f), encoding="utf-8-sig") as fh:
                t = fh.read()
            self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.\w+|\b0\d{1,2}-\d{3,4}-\d{4}\b", t), f)
            self.assertLess(len(t.encode()), 5_000_000)


def bdl(url, wait=0):
    v = int(re.search(r"/(\d+)\?", url).group(1))
    sub, name, _ = B.VARS[v]
    if "/variables/" in url:
        return json.dumps({"id": v, "subjectId": sub, "n1": name, "level": 7, "measureUnitName": "facilities", "years": [2024, 2025]}).encode()
    lev = int(re.search(r"unit-level=(\d)", url).group(1))
    units = [("000000000000", "POLAND")] if lev == 0 else [("011200000000", "MAŁOPOLSKIE"), ("012400000000", "ŚLĄSKIE")]
    return json.dumps({"totalRecords": len(units), "variableId": v, "measureUnitId": 35, "aggregateId": 1, "lastUpdate": None, "results": [
        {"id": i, "name": n, "values": [{"year": "2024", "val": 7541, "attrId": 1}, {"year": "2025", "val": 0 if i[:4] == "0124" else 7438, "attrId": 50 if i[:4] == "0124" else 9}]} for i, n in units]}).encode()


class TPoland(unittest.TestCase):
    def rows(self, d):
        with gzip.open(os.path.join(d, "data/intl/pl/libraries.csv.gz"), "rt", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_rows(self):
        with tempfile.TemporaryDirectory() as d:
            m = B.run(get=bdl, wait=0, root=d, **QUIET)
            r = [x for x in self.rows(d) if x["변수"] == "1230"]
        self.assertEqual((m["상태"], m["표"], len(r)), ("완료", 6, 5))
        self.assertEqual((r[0]["지역"], r[0]["연도"], r[0]["값"], r[0]["지역 단위"], r[0]["지역코드"]), ("POLAND", "2024", "7541", "전국", "000000000000"))
        self.assertIn("잠정", r[1]["표시"])
        self.assertFalse([x for x in r if x["값"] == "0"])   # '아직 없음' 표시가 붙은 0 은 값이 아니다

    def test_fail_keeps_old_and_goes_on(self):
        def bad(url, wait=0):
            if "/1235" in url:
                raise RuntimeError("HTTP Error 503")
            js = json.loads(bdl(url))
            if "/variables/1234" in url:
                js["n1"] = "cinemas"   # 번호의 뜻이 바뀜
            if "by-variable/1233" in url:
                js["totalRecords"] = 99
            return json.dumps(js).encode()
        with tempfile.TemporaryDirectory() as d:
            m = B.run(get=bad, wait=0, root=d, **QUIET)
            self.assertEqual((m["상태"], m["이번에"]), ("일부", [1230, 1232, 72305]))
            self.assertEqual(len(m["건너뜀"]), 3)
            B.run(get=bdl, wait=0, root=d, **QUIET)
            n = len(self.rows(d))
            m = B.run(get=bad, wait=0, root=d, **QUIET)
            self.assertEqual((m["표"], len(self.rows(d))), (6, n))

    def test_limit_is_tried_once_more_at_the_end(self):
        """한도(429)에 걸린 변수는 끝에 한 번 더 받고, 이름 속 빈칸 수는 따지지 않는다."""
        hit = []

        def busy(url, wait=0):
            if "/variables/1232" in url and not hit:
                hit.append(url)
                raise RuntimeError("HTTP Error 429: Too Many Requests")
            if "/variables/72305" in url:
                raise RuntimeError("HTTP Error 429: Too Many Requests")
            js = json.loads(bdl(url))
            if "/variables/1234" in url:
                js["n1"] = js["n1"].replace(" ", "  ", 2)
            return json.dumps(js).encode()
        with tempfile.TemporaryDirectory() as d:
            m = B.run(get=busy, wait=0, root=d, **QUIET)
            seen = list(dict.fromkeys(x["변수"] for x in self.rows(d)))
        self.assertEqual((sorted(m["이번에"]), len(m["건너뜀"])), ([1230, 1232, 1233, 1234, 1235], 1))
        self.assertEqual(seen, ["1230", "1232", "1233", "1234", "1235"])   # 차례는 늘 같다

    def test_budget_saves_what_it_has(self):
        with tempfile.TemporaryDirectory() as d:
            B.run(get=bdl, wait=0, root=d, **QUIET)
            n = len(self.rows(d))
            m = B.run(get=bdl, wait=0, root=d, budget=-1, **QUIET)
            self.assertEqual((len(m["건너뜀"]), len(self.rows(d))), (6, n))   # 앞서 받은 값은 그대로

    def test_all_fail(self):
        def dead(url, wait=0):
            raise RuntimeError("끊김")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(B.run(get=dead, wait=0, root=d, **QUIET)["상태"], "접속 안 됨")


def lv(url, wait=0, body=None):
    tid = "BIB010" if "BIB010" in url else "BIB020"
    js = {"class": "dataset", "label": "Libraries 1999-2025", "updated": "2026-07-29T09:36:00Z", "role": {"time": ["TIME"], "metric": ["ContentsCode"]},
          "id": ["LIBRARIES", "INDICATOR", "ContentsCode", "TIME"], "size": [2, 2, 1, 2],
          "dimension": {"LIBRARIES": {"label": "Libraries", "category": {"index": {"TOTAL": 0, "LIB_PUB": 1}, "label": {"TOTAL": "Total", "LIB_PUB": "Public libraries"}}},
                        "INDICATOR": {"label": "Indicator", "category": {"index": {"LIB": 0, "PHYS_LOAN": 1}, "label": {"LIB": "Number of libraries", "PHYS_LOAN": "Loans of physical materials"}}},
                        "ContentsCode": {"label": "Indicator", "category": {"index": {tid: 0}, "label": {tid: "Number"}, "unit": {tid: {"base": "number", "decimals": 0}}}},
                        "TIME": {"label": "Time period", "category": {"index": {"2024": 0, "2025": 1}, "label": {"2024": "2024", "2025": "2025"}}}},
          "extension": {"contact": [{"name": "Anna", "mail": "anna@csp.gov.lv"}]}, "value": [1400, 1390, 9, 9, 712, 711, 8073186, 8001453]}
    return json.dumps(js).encode()


class TLatvia(unittest.TestCase):
    def test_into_compare(self):
        """라트비아·폴란드 표가 들어오면 실제 정의 파일로 비교표에 이어지는지."""
        with open(os.path.join(ROOT, M.CONF), encoding="utf-8") as f:
            conf = json.load(f)
        conf["원천"] = [s for s in conf["원천"] if s["id"] in ("lv", "pl")]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(P.time, "sleep"):
            meta = P.run("lv", get=lv, wait=0, root=d, **QUIET)["lv"]
            B.run(get=bdl, wait=0, root=d, **QUIET)
            with gzip.open(os.path.join(d, "data/intl/lv/BIB010.csv.gz"), "rt", encoding="utf-8-sig", newline="") as f:
                head = next(csv.reader(f))
            longs, rates, _, skipped, _, _ = M.build(conf, d)
        self.assertEqual((meta["상태"], len(head), len(set(head))), ("완료", len(head), len(head)))   # 이름이 겹친 차원도 칸 이름은 하나씩
        got = {(r["나라코드"], r["항목id"], r["연도"]): r["값"] for r in longs}
        self.assertEqual((got["LVA", "lib", 2025], got["LVA", "loans_phys", 2024], got["POL", "lib", 2025]), ("711", "8073186", "7438"))
        self.assertFalse([x for x in skipped if x.startswith("pl")])
        self.assertEqual([r["값"] for r in rates if (r["나라코드"], r["지표id"], r["연도"]) == ("POL", "lib_pc", 2025)], ["100000"])   # 가짜 응답은 인구도 7438

    def test_limit(self):
        self.assertEqual(P.SOURCES["lv"]["max"], 10000)


class TPopulation(unittest.TestCase):
    """세계은행 응답의 꼴과 값은 2026-12-26 에 열어 본 것을 줄인 것."""
    ROWS = [("AUS", "Australia", "2025", 27611026), ("AUS", "Australia", "2024", 27194286), ("USA", "United States", "2025", 341784857), ("KOR", "Korea, Rep.", "2025", None)]

    def js(self, rows=None, **head):
        rows = self.ROWS if rows is None else rows
        body = [{"indicator": {"id": "SP.POP.TOTL", "value": "Population, total"}, "country": {"id": c[:2], "value": n}, "countryiso3code": c, "date": y, "value": v,
                 "unit": "", "obs_status": "", "decimal": 0} for c, n, y, v in rows]
        return json.dumps([dict({"page": 1, "pages": 1, "per_page": 20000, "total": len(body), "sourceid": "2", "lastupdated": "2026-12-16"}, **head), body]).encode()

    def go(self, d, get):
        m = W.run(get=get, root=d, **QUIET)
        p = os.path.join(d, "data/intl/population/population.csv")
        if not os.path.exists(p):
            return m, None
        with open(p, encoding="utf-8-sig", newline="") as f:
            return m, {(r["나라코드"], r["연도"]): r["인구"] for r in csv.DictReader(f)}

    def test_run(self):
        urls = []
        with tempfile.TemporaryDirectory() as d:
            put(d, W.CONF, {"나라": {"KOR": "한국", "USA": "미국", "AUS": "호주", "CA-QC": "퀘벡"}})
            m, v = self.go(d, lambda u: urls.append(u) or self.js())
            self.assertIn("/country/KOR;USA;AUS/", urls[0])   # 지역 코드는 묻지 않는다
            self.assertEqual(v, {("USA", "2025"): "341784857", ("AUS", "2024"): "27194286", ("AUS", "2025"): "27611026"})
            self.assertEqual((m["상태"], m["건너뜀"], m["원천 갱신일"]), ("일부", ["KOR: 응답에 값 없음"], "2026-12-16"))

            def dead(u):
                raise RuntimeError("HTTP Error 503")
            for bad in (dead, lambda u: self.js(total=99), lambda u: self.js(pages=2), lambda u: b'[{"message": [{"id": "120"}]}]', lambda u: b"<html>"):
                m, w = self.go(d, bad)
                self.assertEqual((m["상태"], w), ("일부", v))   # 못 받거나 덜 받으면 앞 값을 그대로 둔다
            m, w = self.go(d, lambda u: self.js([("AUS", "Australia", "2025", 5)]))   # 받은 나라만 새 판으로
            self.assertEqual(w, {("USA", "2025"): "341784857", ("AUS", "2025"): "5"})

    def test_first_fail(self):
        with tempfile.TemporaryDirectory() as d:
            put(d, W.CONF, {"나라": {"KOR": "한국"}})
            m, v = self.go(d, lambda u: b"")
            self.assertEqual((m["상태"], v), ("접속 안 됨", None))

    def test_codes(self):
        c = W.codes(ROOT)
        self.assertTrue({"JPN", "NLD", "POL", "KOR"} <= set(c))
        self.assertLessEqual(len(c), 60)


class TWorkflow(unittest.TestCase):
    def test_order_and_time(self):
        with open(os.path.join(ROOT, ".github/workflows/intl-stats.yml"), encoding="utf-8") as f:
            t = f.read()
        self.assertLess(t.index("intl_oecd.py"), t.index("intl_compare.py"))
        self.assertLess(t.index("intl_bdl.py"), t.index("intl_compare.py"))
        self.assertLess(t.index("intl_population.py"), t.index("intl_compare.py"))
        self.assertLess(t.index("intl_compare.py"), t.index("git add -A data/intl"))
        steps = [int(x) for x in re.findall(r"^        timeout-minutes: (\d+)", t, re.M)]
        self.assertGreater(int(re.search(r"^    timeout-minutes: (\d+)", t, re.M).group(1)), sum(steps))


if __name__ == "__main__":
    unittest.main()
