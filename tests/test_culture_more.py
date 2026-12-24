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

    def test_area_kind_and_old_rows(self):
        """2026-12-24: 묶음·합계 줄을 시도와 가르고, 앞서 받은 줄의 prfplccnt 칸도 이름을 바꾼다. 망 오류가 나도 앞선 줄은 남는다"""
        def dead(u):
            raise OSError("timed out")
        slept, K.time.sleep = K.time.sleep, lambda *a: None
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "area_monthly.csv")
                with open(p, "w", encoding="utf-8-sig") as f:
                    f.write("연월,지역,prfplccnt\n2026-07,경기/인천,9\n2026-07,경기,5\n2026-07,강원도,1\n2026-07,합계,10\n")
                m = K.run(d, key="S", start=(2026, 7), today=dt.date(2026, 11, 30), get=dead, log=lambda *a: None)
                with open(p, encoding="utf-8-sig") as f:
                    got = {r["지역"]: (r["지역 구분"], r["공연장수"]) for r in csv.DictReader(f)}
                self.assertEqual(got, {"경기/인천": ("묶음", "9"), "경기": ("시도", "5"), "강원도": ("시도", "1"), "합계": ("합계", "10")})
                self.assertEqual(m["상태"], "일부")
        finally:
            K.time.sleep = slept


class TLibsta(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "data", "population"))
            with open(os.path.join(root, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,시군구,총인구\n경기도,부천시,1\n경기도,부천시 원미구,1\n경기도,경기도,1\n")
            def get(name, p):
                if p["page"] != 1:
                    return {"result": []}
                if p["region"] == "경기" and p["city"] == "부천시":
                    return {"result": [{"libCode": "1", "도서관명": "상동도서관", "담당자명": "홍길동", "장서": "5"}]}
                if p["region"] == "경기" and p["city"] == "":
                    return {"result": {"list": [{"libCode": "1", "도서관명": "상동도서관"}, {"libCode": "2", "도서관명": "어딘가도서관"}]}}
                if p["region"] == "광주" and p["city"] == "":
                    return {"result": {"list": [{"libCode": "9", "도서관명": "광주어느도서관"}]}}
                return {"result": []}
            out = os.path.join(root, "data", "libsta")
            m = L.run([2024, 2025], out=out, root=root, get=get, today=dt.date(2026, 11, 30), log=lambda *a: None)
            t = open(os.path.join(out, "2025", "경기-부천시.csv"), encoding="utf-8-sig").read()
            self.assertIn("상동도서관", t); self.assertNotIn("홍길동", t)
            other = open(os.path.join(out, "2025", "경기-" + L.OTHER + ".csv"), encoding="utf-8-sig").read()
            self.assertIn("어딘가도서관", other); self.assertNotIn("상동도서관", other)   # 시군구에 없는 것만
            self.assertTrue(os.path.exists(os.path.join(out, "2025", "광주-" + L.OTHER + ".csv")))   # 인구 파일에 없는 시도도
            self.assertEqual(m["연도별 받은 관 수(시도 전체 기준)"]["2025"]["합계"], 3)


if __name__ == "__main__":
    unittest.main()
