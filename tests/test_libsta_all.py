import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))


class TKinds(unittest.TestCase):
    def test_small_library_drops_address(self):
        import tempfile, csv as _c, os as _o, datetime as _d
        import libsta_all as L
        def get(name, params):
            assert params["libGubun"] == "LIBTYPE000002003"
            if params.get("city") == "부천시" and params["page"] == 1:
                return {"result": {"list": [{"도서관일련번호": "9", "도서관명": "어느 작은도서관", "주소": "부천시 어느 아파트 101동", "ZIP": "14500", "전화번호": "032", "연간대출도서수": "10"}]}}
            return {"result": {"list": []}}
        with tempfile.TemporaryDirectory() as d:
            _o.makedirs(_o.path.join(d, "data", "population"))
            with open(_o.path.join(d, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = _c.DictWriter(f, fieldnames=["시도", "시군구"]); w.writeheader(); w.writerow({"시도": "경기도", "시군구": "부천시"})
            m = L.run([2024], root=d, get=get, today=_d.date(2026, 12, 7), log=lambda *a: None, kind="small")
            p = _o.path.join(d, "data", "libsta_small", "2024", "경기-부천시.csv")
            row = next(_c.DictReader(open(p, encoding="utf-8-sig")))
            self.assertNotIn("주소", row); self.assertNotIn("ZIP", row); self.assertNotIn("전화번호", row)
            self.assertEqual(row["연간대출도서수"], "10")
            self.assertIn("작은도서관", m["자료"])


if __name__ == "__main__":
    unittest.main()
