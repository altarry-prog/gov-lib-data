import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import bundle as b  # noqa: E402
import population as pop  # noqa: E402


class TestBundle(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(b.norm("경기도", "수원시 장안구"), ("경기도", "수원시"))
        self.assertEqual(b.norm("경기도", "용인시처인구"), ("경기도", "용인시"))
        self.assertEqual(b.norm("서울특별시", "중구"), ("서울특별시", "중구"))
        self.assertEqual(b.norm("세종특별자치시", "한누리대로"), ("세종특별자치시", "세종시"))
        self.assertEqual(b.norm("인천광역시", "남구"), ("인천광역시", "미추홀구"))
        self.assertEqual(b.norm("강원도", "춘천시"), ("강원특별자치도", "춘천시"))
        self.assertEqual(b.norm("전남광주통합특별시", "광산구"), ("광주광역시", "광산구"))
        self.assertEqual(b.norm("전남광주통합특별시", "순천시"), ("전라남도", "순천시"))

    def test_rank_ties_and_median(self):
        t = {("A", "a"): {"x": 5}, ("A", "b"): {"x": 5}, ("B", "c"): {"x": 9}, ("A", "d"): {}}
        r = b.rank(t, ("A", "a"), "x")
        self.assertEqual((r["전국순위"], r["전국수"], r["시도순위"], r["시도수"]), (2, 3, 1, 2))
        self.assertIsNone(b.rank(t, ("A", "d"), "x"))

    def test_render_has_sources_and_no_invention(self):
        t = {("경기도", "부천시"): {"lib_cnt": 2, "clctnBkDataCnt": 100.0}}
        md = b.render(("경기도", "부천시"), t, {("경기도", "부천시"): ["가", "나"]}, {})
        self.assertIn("## 5. 출처", md)
        self.assertIn("인구 자료가 아직 없습니다", md)
        self.assertIn("정의 미확인", md)


class TestPopulation(unittest.TestCase):
    def test_rows_and_tidy(self):
        d = {"Response": {"items": {"item": [{"sggNm": "부천시 원미구", "admmCd": "4119500000", "totNmprCnt": "1,234"}]}}}
        rows = pop.rows_of(d)
        self.assertEqual(len(rows), 1)
        r = pop.tidy(rows[0], "경기도")
        self.assertEqual((r["시도"], r["시군구"], r["총인구"]), ("경기도", "부천시 원미구", 1234))

    def test_redact(self):
        os.environ["DATA_GO_KR_KEY"] = "abc+/="
        self.assertNotIn("abc", pop.redact("serviceKey=abc%2B%2F%3D&x=abc+/="))


if __name__ == "__main__":
    unittest.main()
