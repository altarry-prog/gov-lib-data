import gzip, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import standard as st  # noqa: E402


class TestStandard(unittest.TestCase):
    def test_fetch_and_write_drops_phone_coords(self):
        rows = [{"lbrryNm": "가도서관", "ctprvnNm": "경기도", "signguNm": "부천시", "phoneNumber": "032-000", "latitude": "37.5",
                 "longitude": "126.7", "rdnmadr": "경기도 부천시 길주로 1"}] * 3
        def get(url):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": rows, "totalCount": "3"}}}
        res = st.fetch("tn_x", "KEY", get=get)
        self.assertEqual((res["status"], len(res["rows"])), ("성공", 3))
        with tempfile.TemporaryDirectory() as d:
            m = st.write({"slug": "lbrry", "name": "도서관", "pk": "1", "src": "s", "tn": "tn_x"}, res, d, "2026-11-29")
            txt = gzip.open(os.path.join(d, "lbrry", "latest.csv.gz"), "rt", encoding="utf-8-sig").read()
            self.assertNotIn("032-000", txt); self.assertNotIn("37.5", txt)
            self.assertIn("phoneNumber", m["버린칸"])
            self.assertEqual(m["시군구수"], 1)

    def test_error_header(self):
        res = st.fetch("tn_x", "K", get=lambda u: {"response": {"header": {"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED"}}})
        self.assertEqual(res["status"], "실패")
        self.assertIn("30", res["note"])

    def test_catalog(self):
        sets = json.load(open(st.CAT, encoding="utf-8"))["sets"]
        self.assertTrue(all(s["tn"].startswith("tn_pubr_") and s["repo"] for s in sets))
        self.assertEqual(len({s["slug"] for s in sets}), len(sets))


if __name__ == "__main__":
    unittest.main()
