import csv, datetime as dt, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import d4l_kdc as D

CSV = (D.HEAD + ",\n"
       "1,책1,저자,출판,2025,9780000000001,,7,,813.8,1,5,2026-03-01,\n"
       "2,책2,저자,출판,2010,9780000000002,,0,,320,2,0,2015-01-01,\n"
       "3,책3,저자,출판,2012,9780000000003,,4,,500,1,0,2016-01-01,\n").encode("utf-8-sig")


class FakeSite:
    regions = {"31": "경기"}
    def __init__(self, fail=()):
        self.fail, self.calls = set(fail), []
    def libs(self, region):
        return {"가도서관": "1", "나도서관": "2", "다도서관": "3"}
    def latest(self, lc):
        if lc in self.fail:
            raise OSError("끊김")
        return ("2026-11", f"/f{lc}")
    def get(self, path, data=None):
        self.calls.append(path)
        return CSV


class T(unittest.TestCase):
    def test_aggregate(self):
        a = D.aggregate(CSV, "2026-11")
        self.assertEqual(a[("문학", "아동")], [1, 1, 5, 0, 0, 1])
        self.assertEqual(a[("사회과학", "일반")], [1, 2, 0, 2, 2, 0])   # 2010 발행 → 노후, 무대출 2권
        self.assertEqual(a[("기술과학", "청소년")][3], 1)

    def test_run_resume_and_fail(self):
        with tempfile.TemporaryDirectory() as d:
            m = D.run(out=d, site=FakeSite(fail={"2"}), today=dt.date(2026, 12, 8), log=lambda *a: None, workers=1)
            self.assertEqual((m["받은 도서관"], m["실패"]), (2, 1))   # 한 관 실패해도 끝까지
            site = FakeSite()
            m = D.run(out=d, site=site, today=dt.date(2026, 12, 8), log=lambda *a: None, workers=1)
            self.assertEqual(m["받은 도서관"], 3)
            self.assertEqual(site.calls, ["/f2"])                      # 이미 받은 관은 다시 안 받음
            rows = list(csv.DictReader(open(os.path.join(d, "by_lib.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]["권수"], "4")
            self.assertNotIn("책1", open(os.path.join(d, "by_lib_kdc.csv"), encoding="utf-8-sig").read())   # 원본(서명) 안 남김


if __name__ == "__main__":
    unittest.main()
