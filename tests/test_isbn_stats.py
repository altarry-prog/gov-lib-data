import datetime as dt, json, os, sys, tempfile, unittest, csv
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import isbn_stats as I  # noqa: E402


def doc(s, f, add, price="15000"):
    return {"SUBJECT": s, "FORM": f, "EA_ADD_CODE": add, "PRE_PRICE": price, "TITLE": "제목", "PUBLISHER": "출판사"}


class TestIsbn(unittest.TestCase):
    def setUp(self):
        os.environ["NL_KEY"] = "SECRETKEY999"

    def test_classify(self):
        self.assertEqual(I.classify(doc("8", "종이책", "03810")), ("문학", "종이책", "교양", "유료"))
        self.assertEqual(I.classify(doc("", "", "", "비매품/무료")), ("미상", "미상", "미상", "비매품"))

    def test_bounds(self):
        self.assertEqual(I.bounds("2024-02"), ("20240201", "20240229"))

    def test_run_aggregates_no_titles_and_skips_bad_month(self):
        def get(url):
            self.assertIn("SECRETKEY999", url)
            if "20260101" in url:
                raise OSError("timed out SECRETKEY999")
            if "page_no=1&" in url:
                return json.dumps({"TOTAL_COUNT": "3", "docs": [doc("8", "종이책", "03810"), doc("8", "종이책", "03810"), doc("6", "전자책", "77650")]})
            return json.dumps({"TOTAL_COUNT": "3", "docs": []})
        I.get_json.__defaults__ = (1,)
        with tempfile.TemporaryDirectory() as d:
            m = I.run(since=(2025, 12), out=d, get=get, today=dt.date(2026, 2, 3), log=lambda *a: None, sleep=0)
            self.assertEqual(m["상태"], "일부")
            self.assertEqual(m["실패한 달"], ["2026-01"])
            text = open(os.path.join(d, "by_month.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("제목", text)
            self.assertNotIn("출판사", text)
            rows = list(csv.DictReader(open(os.path.join(d, "by_month.csv"), encoding="utf-8-sig")))
            lit = [r for r in rows if r["연월"] == "2025-12" and r["주제"] == "문학"]
            self.assertEqual(lit[0]["권수"], "2")
            st = open(os.path.join(d, "_state.json"), encoding="utf-8").read()
            self.assertNotIn("SECRETKEY999", st)
        I.get_json.__defaults__ = (4,)


if __name__ == "__main__":
    unittest.main()
