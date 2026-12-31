import csv
import datetime as dt
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "collectors"))
import index_more as M  # noqa: E402
import index_site  # noqa: E402
import unify as U  # noqa: E402

ROOT = os.path.join(HERE, "..")
TAGS = M.load_tags(ROOT)
NOW = dt.datetime(2026, 12, 25, tzinfo=dt.timezone.utc)
CODES = [("경기도", "부천시", "41190"), ("경기도", "용인시", "41460"), ("경기도", "용인시 처인구", "41461"), ("서울특별시", "중구", "11140"),
         ("대구광역시", "중구", "27110"), ("대구광역시", "군위군", "27720"), ("전남광주통합특별시", "서구", "12140"), ("인천광역시", "미추홀구", "28177"), ("경상북도", "안동시", "47170"), ("세종특별자치시", "세종특별자치시", "36110")]


def codes():
    return U.Codes([{"시도": a, "시군구": b, "시군구코드": c} for a, b, c in CODES])


def put(path, text, gz=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    b = text if isinstance(text, bytes) else text.encode("utf-8")
    with (gzip.open(path, "wb") if gz else open(path, "wb")) as f:
        f.write(b)


class TagTest(unittest.TestCase):
    def tags(self, *cols):
        return set(M.tags_of(cols, TAGS))

    def test_rules_file_is_sound(self):
        with open(os.path.join(ROOT, "catalog", "tag_rules.json"), encoding="utf-8") as f:
            rows = json.load(f)["꼬리표"]
        self.assertEqual(len(rows), len({r["이름"] for r in rows}))
        for r in rows:
            self.assertTrue(r["뜻"] and r["칸"])
            self.assertNotIn(" / ", r["이름"])   # 색인에서 나누는 표시
            re.compile(r["칸"]), re.compile(r["빼기"])

    def test_same_meaning_one_tag(self):
        for c in ("ISBN", "국제표준도서번호", "국제 표준 도서번호(ISBN)", "eaIsbn"):
            self.assertIn("ISBN", self.tags(c), c)
        for c in ("대출권수", "대출횟수", "대출 권수(권)", "누적대출"):
            self.assertIn("대출 권수", self.tags(c), c)
        for c in ("도서관명", "소장도서관", "LBRRY_NM", "작은도서관명"):
            self.assertIn("도서관 이름", self.tags(c), c)
        for c in ("월", "기준년월", "10월", "12월_이용객", "statsYm"):
            self.assertIn("달마다", self.tags(c), c)

    def test_look_alikes_are_left_out(self):
        for c, t in (("대출가능권수", "대출 권수"), ("LBRRY_LEND_STDNT_FGR", "대출 권수"), ("홈페이지주소", "주소"), ("담당부서명", "책 제목"), ("휴관일", "날짜"),
                     ("할인구분여부", "인구"), ("totlRcptNmprCnt", "인구"), ("년월일", "달마다"), ("데이터기준일자", "날짜"), ("설치연도", "연도"),
                     ("ISSN", "ISBN"), ("관람연령", "나이·성별"), ("특성별(1)", "나이·성별")):
            self.assertNotIn(t, self.tags(c), c)

    def test_weekday_columns_are_not_months(self):
        self.assertNotIn("달마다", self.tags("일", "월", "화", "수", "목", "금", "토"))
        self.assertIn("달마다", self.tags("연도", "월", "이용객"))


class RegionTest(unittest.TestCase):
    def test_many_ways_to_write_one_place(self):
        g = M.Region(codes(), U.norm_sido, U.norm_sgg)
        for a, b in (("경기도", "부천시"), ("경기", "부천시 소사구"), ("부천시", "길주로"), ("경기도", "경기도 부천시"), ("(미상)", "부천시"), ("경기도", "부천시원미구"), ("경기도부천시길주로131", "(미상)")):
            self.assertEqual(g(a, b), "41190", (a, b))
        self.assertEqual(g("경기도", "경기도 용인시 처인구"), "41460")      # 일반구는 시 하나로
        self.assertEqual(g("광주광역시", "서구"), "12140")
        self.assertEqual(g("경상북도", "군위군"), "27720")
        self.assertEqual(g("인천광역시", "남구"), "28177")
        self.assertEqual((g("세종특별자치시나성동770", ""), g("세종", "조치원읍")), ("36110", "36110"))

    def test_unsure_place_stays_empty(self):
        g = M.Region(codes(), U.norm_sido, U.norm_sgg)
        for a, b in (("(미상)", "중구"), ("(미상)", "(미상)"), ("경기도", "(미상)"), ("곤명면", "금성리"), ("", "")):
            self.assertEqual(g(a, b), "", (a, b))


class ScanTest(unittest.TestCase):
    def scan(self, text, name="latest.csv.gz"):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, name)
            put(p, text, name.endswith(".gz"))
            return M.scan(p)

    def test_latest_year_ignores_typo_in_future(self):
        s = self.scan("\ufeff시설,데이터기준일자,연도\n가,2023-05-01,2019\n나,2203-01-01,2021\n")
        self.assertEqual((s["기준일"], s["연도"], s["빈 표"]), (2023, 2021, False))

    def test_empty_and_bucheon(self):
        self.assertTrue(self.scan("가,나\n")["빈 표"])
        self.assertTrue(self.scan("주소\n경기도부천시 길주로\n")["부천"])
        self.assertFalse(self.scan("글\n일부천연기념물\n")["부천"])

    def test_broken_file_is_none(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "latest.csv.gz")
            put(p, b"not gzip")
            self.assertIsNone(M.scan(p))


class SheetLimitTest(unittest.TestCase):
    def test_exact_sheet_limit_is_flagged(self):
        # 2026-12-28: 1,048,575줄·65,535줄은 엑셀 한 장의 한도에서 머리글을 뺀 수
        f = lambda n: M.notes({"상태": "성공", "건수": n}, {}, ["가", "나"], [], None, "", 2026)
        self.assertEqual(f(1048575), ["엑셀 한도에서 잘림(어림, 1,048,575줄)"])
        self.assertEqual(f(65535), ["엑셀 한도에서 잘림(어림, 65,535줄)"])
        self.assertEqual(f(65534) + f(50000) + f(""), [])

    def test_rest_of_sheet_in_other_table(self):
        # 2026-12-29: 나머지가 둘째 표로 받아져 있으면 잘린 것이 아니라 건수가 가장 큰 표의 것
        f = lambda ts: M.notes({"상태": "성공", "건수": 1048575}, {"표 목록": ts}, ["가", "나"], [], None, "", 2026)
        big, rest = {"파일": "latest.csv.gz", "줄": 1048575}, {"파일": "표/01_나머지.csv.gz", "줄": 253423}
        self.assertEqual(f([big, rest]), ["건수는 가장 큰 표만(1,048,575줄. 표 2개, 모두 1,301,998줄)"])
        cut = ["엑셀 한도에서 잘림(어림, 1,048,575줄)"]
        self.assertEqual(f([big]), cut)
        self.assertEqual(f([big, {"줄": 3, "까닭": "표지"}]), cut)      # 싣지 않은 것은 세지 않음
        self.assertEqual(f(None), cut)


class SyntheticTest(unittest.TestCase):
    def test_named_synthetic_is_flagged(self):
        # 2027-01-01: 진짜 값을 닮게 지어낸 자료가 표시 없이 색인에 있었다(이름에 적힌 것 마흔셋)
        f = lambda t: M.notes({"상태": "성공", "건수": 9, "자료": t}, {}, ["가", "나"], [], None, "", 2027)
        for t in ("한국전력공사_도서관 이용자 대출 내역(합성데이터)", "국가유산진흥원_유적분류 부분합성데이터", "공단_스포츠강좌이용권 이용실적(합성)"):
            self.assertEqual(f(t), ["합성데이터(실제 값 아님)"])
        self.assertEqual(f("원격수업의 현장 적합성 연구") + f("종합성과 현황") + f(None), [])


class EnrichTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.root = self.t.name
        os.makedirs(os.path.join(self.root, "catalog"))
        shutil.copy(os.path.join(ROOT, "catalog", "tag_rules.json"), os.path.join(self.root, "catalog"))
        self.work = []

    def tearDown(self):
        self.t.cleanup()

    def add(self, name, table=None, repo="culture-files", closed=False, regions=None, row=None, **meta):
        d = os.path.join(self.root, repo, name)
        os.makedirs(d)
        if table is not None:
            put(os.path.join(d, "latest.csv.gz"), table, True)
        if regions:
            put(os.path.join(d, "by_sigungu.csv"), "시도,시군구,항목,값\n" + regions)
        r = {"저장소": repo, "폴더": "data/" + name, "자료": "표 " + name, "기준일": "2025-03-01", "이용조건": "제한 없음", "상태": "성공", "건수": 2, "연도 범위": ""}
        r.update(row or {})
        self.work.append((r, meta, d, closed))
        return r

    def run_all(self):
        self.log = []
        M.enrich(self.root, self.work, codes(), U.norm_sido, U.norm_sgg, NOW, workers=1, log=self.log.append)
        with open(os.path.join(self.root, "catalog", "index_columns.csv"), encoding="utf-8-sig", newline="") as f:
            return {r["폴더"][5:]: r for r in csv.DictReader(f)}

    def test_notes_from_facts(self):
        a = self.add("same1", "도서명,ISBN\n가,1\n")
        b = self.add("same2", "\ufeff도서명,ISBN\n가,1\n", row={"기준일": "2026-01-01"})
        c = self.add("empty", "도서명,ISBN\n", row={"건수": 0})
        d = self.add("raw", row={"상태": "성공(원본만)", "건수": ""}, 원본="Release 첨부 9.xlsx", 크기=5000, 지문="aa")
        e = self.add("tiny", row={"상태": "성공(원본만)", "건수": ""}, 원본="Release 첨부 9.mp4", 크기=67, 지문="bb")
        f = self.add("tiny2", row={"상태": "성공(원본만)", "건수": ""}, 원본="Release 첨부 8.obj", 크기=67, 지문="bb")
        g = self.add("part", "가,나\n1,2\n", row={"상태": "일부", "건수": 5}, 원천전체건수=20)
        h = self.add("filtered", "가,나\n1,3\n", row={"건수": 5}, 원천전체건수=20)
        i = self.add("old", "가,연도\n1,2018\n")
        j = self.add("shut", row={"건수": 9}, 정리본="공개 안 함", **{"정리본 안 둔 이유": "이용조건이 변경금지(공공누리 3·4유형)"})
        self.run_all()
        self.assertIn("겹침(2곳이 같은 내용)", a["살펴볼 것"])
        self.assertEqual((a["같은 자료"], b["같은 자료"]), ("culture-files/data/same2",) * 2)   # 늦게 고친 것이 대표
        self.assertEqual(c["살펴볼 것"], "0줄")
        self.assertEqual(d["살펴볼 것"], "표로 못 풂(xlsx)")
        self.assertEqual((e["살펴볼 것"], f["같은 자료"]), ("빈 파일(67바이트)", ""))             # 빈 파일끼리는 '같은 자료'가 아니다
        self.assertEqual(g["살펴볼 것"], "일부만(5/20줄)")
        self.assertEqual(h["살펴볼 것"], "")                                                     # 일부러 뺀 줄은 흠이 아니다
        self.assertEqual((i["자료 연도"], i["살펴볼 것"]), (2018, "오래됨(2018년, 연도 칸)"))
        self.assertEqual(j["살펴볼 것"], "정리본 비공개(변경금지)")

    def test_names_follow_license_and_value_headers(self):
        self.add("open", "도서관명,대출권수\n가,1\n")
        self.add("nd", "도서관명,대출권수\n가,2\n", row={"이용조건": "공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제 4유형)"})
        self.add("value", "010-1234-5678,도서관명\n가,3\n")
        rows = self.run_all()
        self.assertEqual(rows["open"]["칸 이름"], "도서관명 | 대출권수")
        self.assertEqual((rows["nd"]["칸 이름"], rows["nd"]["꼬리표"]), ("", "도서관 이름 / 대출 권수"))
        self.assertEqual(rows["value"]["칸 이름"], "")
        with open(os.path.join(self.root, "catalog", "index_columns.csv"), encoding="utf-8") as f:
            self.assertNotIn("1234", f.read())

    def test_closed_folder_is_never_opened(self):
        r = self.add("lib", "비밀칸,ISBN\n경기도 부천시,1\n", repo="gov-lib-data", closed=True, regions="경기도,부천시,x,3\n", **{"남긴 칸": ["도서관명"]})
        rows = self.run_all()
        self.assertEqual(rows["lib"]["칸 이름"], "도서관명")
        self.assertEqual((r["꼬리표"], r["시군구 수"], r["부천"]), ("도서관 이름", "", ""))

    def test_regions_and_bucheon(self):
        a = self.add("t", "가,나\n1,2\n", regions="경기도,부천시 소사구,x,1\n경기도,부천시,x,2\n서울,중구,x,3\n대구,중구,x,0\n")
        b = self.add("n", "가,나\n1,4\n", row={"자료": "경기도 부천시_도서관"})
        c = self.add("w", "가,주소\n1,경기도 부천시\n")
        self.run_all()
        self.assertEqual((a["시군구 수"], a["부천"], b["부천"], c["부천"]), (2, "시군구 표", "이름", "본문 글자"))

    def test_one_bad_dataset_does_not_stop_the_rest(self):
        a = self.add("bad", "가,나\n1,2\n")
        a["자료"], a["이용조건"] = None, None
        self.work[0][1]["남긴 칸"] = 3
        with open(os.path.join(self.work[0][2], "latest.csv.gz"), "wb") as f:
            f.write(b"broken")
        b = self.add("good", "ISBN,나\n1,2\n")
        self.run_all()
        self.assertEqual(b["꼬리표"], "ISBN")
        self.assertTrue(all(isinstance(r["살펴볼 것"], str) for r in (a, b)))

    @unittest.skipUnless(shutil.which("node"), "node 없음")
    def test_page_filters(self):
        self.add("a", "ISBN,대출권수\n1,2\n", regions="경기도,부천시,x,3\n", row={"분야": "도서관·독서"})
        self.add("b", "ISBN,<b>제목\n1,2\n", row={"기준일": "2019-01-01"})
        self.add("c", row={"상태": "성공(원본만)", "건수": ""}, 원본="Release 첨부 9.xlsx", 크기=5000, 지문="aa")
        self.add("d", "ISBN,<b>제목\n1,2\n", row={"기준일": "2018-01-01"})
        self.run_all()
        os.makedirs(os.path.join(self.root, "docs"))
        with open(os.path.join(self.root, "catalog", "all_index.json"), "w", encoding="utf-8") as f:
            json.dump({"자료": [r for r, *_ in self.work]}, f, ensure_ascii=False)
        index_site.run(self.root, log=lambda *_: None)
        shutil.copy(os.path.join(ROOT, "docs", "catalog.html"), os.path.join(self.root, "docs"))
        steps = [{"html": True}, {"tag": "ISBN"}, {"set": {"fOne": True}}, {"set": {"fYear": "2025"}}, {"tag": "ISBN", "set": {"fYear": "", "fOne": False, "fUse": True}},
                 {"set": {"fUse": False, "fArea": "bc"}}, {"set": {"fArea": "", "qc": "대출 권수"}}, {"set": {"qc": "대출권수"}}, {"set": {"qc": ""}, "cols": "culture-files/data/b"}]
        sp = os.path.join(self.root, "steps.json")
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(steps, f)
        r = subprocess.run(["node", os.path.join(HERE, "catalog_page.js"), self.root, sp], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = [json.loads(x) for x in r.stdout.splitlines()]
        got = [sorted(x[-1] for x in o["줄"]) for o in out]
        self.assertEqual(got[0], ["a", "b", "c", "d"])
        self.assertEqual(got[1], ["a", "b", "d"])
        self.assertEqual(got[2], ["a", "b"])          # b·d 는 같은 내용, 늦게 고친 b 만
        self.assertEqual(got[3], ["a"])
        self.assertEqual(got[4], ["a", "b", "d"])     # 표로 못 푼 c 가 빠짐
        self.assertEqual(got[5], ["a"])
        self.assertEqual(got[7], ["a"])
        self.assertEqual(out[8]["칸"], "ISBN | <b>제목")
        self.assertNotIn("../catalog/index_columns.csv", out[5]["읽은"])   # 칸 이름으로 찾기 전에는 큰 파일을 안 읽는다
        self.assertIn("../catalog/index_columns.csv", out[7]["읽은"])


if __name__ == "__main__":
    unittest.main()
