import csv, datetime as dt, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import d4l_kdc as D

CSV = (D.HEAD + ",\n"
       "1,책1,저자,출판,2025,9780000000001,,7,,813.8,1,5,2026-03-01,\n"
       "2,책2,저자,출판,2010,9780000000002,,0,,320,2,0,2015-01-01,\n"
       "3,책3,저자,출판,2012,9780000000003,,4,,500,1,0,2016-01-01,\n").encode("utf-8-sig")


class T(unittest.TestCase):
    def test_aggregate(self):
        a = D.aggregate(CSV, "2026-11")
        self.assertEqual(a[("문학", "아동")], [1, 1, 5, 0, 0, 1])
        self.assertEqual(a[("사회과학", "일반")], [1, 2, 0, 2, 2, 0])   # 2010 발행 → 노후, 무대출 2권
        self.assertEqual(a[("기술과학", "청소년")][3], 1)

    def test_run_from_folder(self):
        import gzip
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as d:
            with open(os.path.join(src, "2026-11_31_list.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,내부번호,도서관,달,상태,크기,sha256,원천,수집일\n경기,1,가도서관,2026-11,받음,1,,u,2026-12-01\n경기,2,나도서관,2026-11,받음,1,,u,2026-12-01\n경기,3,다도서관,2026-11,오류,0,,u,2026-12-01\n")
            open(os.path.join(src, "1.csv.gz"), "wb").write(gzip.compress(CSV))
            open(os.path.join(src, "2.csv.gz"), "wb").write(gzip.compress(b"broken"))   # 한 관 깨져도 끝까지
            m = D.run(src, out=d, today=dt.date(2026, 12, 8), log=lambda *a: None)
            self.assertEqual((m["집계한 도서관"], m["실패"]), (1, 1))
            rows = list(csv.DictReader(open(os.path.join(d, "by_lib.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["권수"], "4")
            self.assertNotIn("책1", open(os.path.join(d, "by_lib_kdc.csv"), encoding="utf-8-sig").read())   # 원본(서명) 안 남김
            open(os.path.join(src, "2.csv.gz"), "wb").write(gzip.compress(CSV))
            m = D.run(src, out=d, today=dt.date(2026, 12, 8), log=lambda *a: None)
            self.assertEqual((m["집계한 도서관"], m["실패"]), (2, 0))


if __name__ == "__main__":
    unittest.main()
