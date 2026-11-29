import csv, json, os, sys, tempfile, unittest, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import kopis_stats as K
import libsta_all as L

XML = b"<prfsts><prfst><area>\xec\x84\x9c\xec\x9a\xb8</area><prfprocnt>10</prfprocnt><amount>100</amount></prfst></prfsts>"


class TKopis(unittest.TestCase):
    def test_months_and_resume(self):
        calls = []
        def get(u):
            calls.append(u); return XML
        with tempfile.TemporaryDirectory() as d:
            m = K.run(d, key="SECRET", start=(2026, 7), today=dt.date(2026, 11, 30), get=get, log=lambda *a: None)
            self.assertEqual(m["결과"]["area_monthly.csv"]["달"], 4)          # 7~10월
            rows = list(csv.DictReader(open(os.path.join(d, "area_monthly.csv"), encoding="utf-8-sig")))
            self.assertEqual((rows[0]["연월"], rows[0]["지역"], rows[0]["공연건수"]), ("2026-07", "서울", "10"))
            n = len(calls); K.run(d, key="SECRET", start=(2026, 7), today=dt.date(2026, 11, 30), get=get, log=lambda *a: None)
            self.assertEqual(len(calls) - n, 4)                               # 최근 2달 × 2종만 다시
            self.assertNotIn("SECRET", open(os.path.join(d, "meta.json"), encoding="utf-8").read())


class TLibsta(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "data", "population"))
            with open(os.path.join(root, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,시군구,총인구\n경기도,부천시,1\n경기도,부천시 원미구,1\n경기도,경기도,1\n")
            def get(name, p):
                return {"result": [{"libCode": "1", "도서관명": "상동도서관", "담당자명": "홍길동", "장서": "5"}]} if p["page"] == 1 else {"result": []}
            out = os.path.join(root, "data", "libsta")
            m = L.run([2024, 2025], out=out, root=root, get=get, today=dt.date(2026, 11, 30), log=lambda *a: None)
            self.assertEqual(m["받은 (연도,시군구)"], 2)
            t = open(os.path.join(out, "2025", "경기-부천시.csv"), encoding="utf-8-sig").read()
            self.assertIn("상동도서관", t); self.assertNotIn("홍길동", t)


if __name__ == "__main__":
    unittest.main()
