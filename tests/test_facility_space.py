import csv, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import facility_space as S  # noqa: E402


class T(unittest.TestCase):
    def test_merge_kinds_no_address(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "codes"))
            with open(os.path.join(d, "data", "codes", "sigungu.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,시군구,시군구코드,행정기관코드\n경기도,부천시,41190,4119000000\n")
            for folder, head, row in [
                ("chongram-museum", "msmNm,fcar,siar,empCnt,fyerVwngNope,sggCd,crtrYr,instAddr", "부천박물관,2000,5000,4,33950,41190,2023,경기도 부천시 어딘가로 1"),
                ("chongram-lvcl", "lvclCntrNm,fcar,sggCd,crtrYr,instAddr", "생활문화센터A,170.86,99999,2023,대구광역시 서구 어딘가로 2")]:
                os.makedirs(os.path.join(d, "data", folder))
                with open(os.path.join(d, "data", folder, "list.csv"), "w", encoding="utf-8-sig") as f:
                    f.write(head + "\n" + row + "\n")
            m = S.run(root=d, today="2026-12-02", log=lambda *a: None)
            self.assertEqual(m["시설종류별 수"], {"박물관": 1, "생활문화센터": 1})
            rows = list(csv.DictReader(open(os.path.join(d, "data", "facility_space", "facilities.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["시군구"], "부천시")
            self.assertEqual(rows[0]["연간 이용(관람)자"], "33950")
            self.assertEqual(rows[1]["시도"], "대구광역시")   # 코드표에 없으면 주소 앞 두 낱말
            self.assertEqual(rows[1]["시군구"], "서구")
            for root, _, fs in os.walk(os.path.join(d, "data", "facility_space")):
                for f in fs:
                    self.assertNotIn("어딘가", open(os.path.join(root, f), encoding="utf-8-sig").read())
