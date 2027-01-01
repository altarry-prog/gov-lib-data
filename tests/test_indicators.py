import csv, gzip, io, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import indicators as I


class T(unittest.TestCase):
    def test_build(self):
        with tempfile.TemporaryDirectory() as d:
            t = os.path.join(d, "data", "libsta_ref", "tables"); os.makedirs(t)
            cols = ["도서관명", "지역", "시군구", "국내서_합계", "국외서_합계", "정규직_사서직_남", "정규직_사서직_여", "2025년도 결산액_합계"]
            buf = io.StringIO(); w = csv.writer(buf); w.writerow(cols)
            w.writerow(["가", "경기", "부천시", "1000", "0", "1", "1", "100"]); w.writerow(["나", "경기", "부천시", "1000", "0", "0", "0", "100"])
            w.writerow(["다", "인천", "중구", "10", "0", "0", "0", ""]); w.writerow(["라", "인천", "동구", "10", "0", "0", "0", ""])
            with gzip.open(os.path.join(t, "2025_원자료_분석용.csv.gz"), "wt", encoding="utf-8-sig") as f:
                f.write(buf.getvalue())
            os.makedirs(os.path.join(d, "data", "population"))
            with open(os.path.join(d, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["시도", "시군구", "총인구", "male0AgeNmprCnt", "feml70AgeNmprCnt", "statsYm"]); w.writeheader()
                w.writerow({"시도": "경기도", "시군구": "부천시", "총인구": "1000", "male0AgeNmprCnt": "100", "feml70AgeNmprCnt": "50", "statsYm": "202610"})
                w.writerow({"시도": "경기도", "시군구": "부천시 원미구", "총인구": "400"})
                w.writerow({"시도": "인천광역시", "시군구": "제물포구", "총인구": "60"}); w.writerow({"시도": "인천광역시", "시군구": "영종구", "총인구": "40"})
            os.makedirs(os.path.join(d, "catalog")); shutil.copy(I.DEF, os.path.join(d, "catalog", "indicators.json"))
            m = I.run(root=d, defs=os.path.join(d, "catalog", "indicators.json"), today="2026-12-07", log=lambda *a: None)
            self.assertEqual(m["인구와 못 맞춘 시군구"], [])
            rows = {(r["시군구"], r["지표id"]): r for r in csv.DictReader(open(os.path.join(d, "data", "indicators", "by_sigungu.csv"), encoding="utf-8-sig"))}
            self.assertEqual(rows[("부천시", "books_pc")]["값"], "2.0")
            self.assertEqual(rows[("부천시", "pop_per_librarian")]["값"], "500.0")
            self.assertEqual(rows[("부천시", "pop_65_share")]["값"], "5.0")
            self.assertEqual(rows[("중구·동구(제물포구·영종구)", "books_pc")]["값"], "0.2")
            self.assertEqual(rows[("중구·동구(제물포구·영종구)", "budget_pc")]["값 빠진 관"], "2")   # 빈 결산은 빠진 관 수로 알림
            self.assertTrue(os.path.exists(os.path.join(d, "data", "indicators", "rank_경기.csv")))


if __name__ == "__main__":
    unittest.main()


class TYear(unittest.TestCase):
    def test_alias_and_missing_column(self):
        """해마다 칸 이름이 달라도 별칭으로 읽고, 별칭도 없는 칸은 0 이 아니라 '계산 안 됨'(H28 요청)."""
        with tempfile.TemporaryDirectory() as d:
            t = os.path.join(d, "data", "libsta_ref", "tables"); os.makedirs(t)
            cols = ["도서관명", "지역", "시군구", "국내서_합계", "국외서_합계", "결산액_합계"]
            buf = io.StringIO(); w = csv.writer(buf); w.writerow(cols); w.writerow(["가", "경기", "부천시", "1000", "0", "50"])
            with gzip.open(os.path.join(t, "2024_원자료_분석용.csv.gz"), "wt", encoding="utf-8-sig") as f:
                f.write(buf.getvalue())
            os.makedirs(os.path.join(d, "data", "population"))
            with open(os.path.join(d, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["시도", "시군구", "총인구"]); w.writeheader(); w.writerow({"시도": "경기도", "시군구": "부천시", "총인구": "1000"})
            os.makedirs(os.path.join(d, "catalog")); shutil.copy(I.DEF, os.path.join(d, "catalog", "indicators.json"))
            I.run(root=d, defs=os.path.join(d, "catalog", "indicators.json"), today="2026-12-07", log=lambda *a: None, year="2024", latest=False)
            rows = {r["지표id"]: r for r in csv.DictReader(open(os.path.join(d, "data", "indicators", "by_sigungu_2024.csv"), encoding="utf-8-sig"))}
            self.assertEqual(rows["budget_pc"]["값"], "50.0")          # '2025년도 결산액_합계' → 2024 '결산액_합계'
            self.assertEqual(rows["loans_pc"]["상태"], "계산 안 됨")    # 대출 칸 없음 → 0 이 아님
            self.assertFalse(os.path.exists(os.path.join(d, "data", "indicators", "by_sigungu.csv")))


class TTwice(unittest.TestCase):
    def build(self, last):
        with tempfile.TemporaryDirectory() as d:
            t = os.path.join(d, "data", "libsta_ref", "tables"); os.makedirs(t)
            buf = io.StringIO(); w = csv.writer(buf); w.writerow(["도서관명", "지역", "시군구", "전자자료_어린이_합계", "전자자료_청소년_합계", "전자자료_성인_합계"])
            w.writerow(["큰 관", "서울", "관악구", "0", "0", "115227"]); w.writerow(["남의 관", "서울", "구로구", "0", "0", "23042"])
            for i, v in enumerate([23042, 23042, 23042, last]):
                w.writerow([f"관{i}", "서울", "관악구", "0", "0", v])
            with gzip.open(os.path.join(t, "2024_원자료_분석용.csv.gz"), "wt", encoding="utf-8-sig") as f:
                f.write(buf.getvalue())
            os.makedirs(os.path.join(d, "data", "population"))
            with open(os.path.join(d, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["시도", "시군구", "총인구"]); w.writeheader()
                w.writerow({"시도": "서울특별시", "시군구": "관악구", "총인구": "477812"}); w.writerow({"시도": "서울특별시", "시군구": "구로구", "총인구": "1000"})
            said = []
            m = I.run(root=d, defs=I.DEF, today="2027-01-01", log=said.append, year="2024", latest=False)
            with open(os.path.join(d, "data", "indicators", "by_sigungu_2024.csv"), encoding="utf-8-sig") as f:
                return {r["시군구"]: r for r in csv.DictReader(f) if r["지표id"] == "e_use_pc"}, m, said

    def test_share_written_again_is_dropped(self):
        """한 관이 구 전체를, 나머지가 나눈 값을 또 적은 곳: 나눈 값을 뺀다. 값이 같아도 다른 구의 관은 그대로."""
        r, m, _ = self.build(23042)
        self.assertEqual((r["관악구"]["분자"], r["관악구"]["값"], r["구로구"]["분자"]), ("115227.0", "0.24", "23042.0"))
        self.assertIn("92,168", r["관악구"]["비고"])
        self.assertEqual(m["두 번 더해져 뺀 값"][0]["뺀 관"], 4)

    def test_corrected_source_is_left_alone(self):
        """원표가 바로잡혀 모양이 달라지면 빼지 않고 알린다."""
        r, m, said = self.build(5)
        self.assertEqual(r["관악구"]["분자"], str(115227.0 + 23042 * 3 + 5))
        self.assertNotIn("두 번 더해져 뺀 값", m)
        self.assertTrue(any("관악구" in x and x.startswith("::warning::") for x in said))


class TPopYear(unittest.TestCase):
    def test_year_end_population_used(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "population"))
            for nm, tot, ym in (("by_sigungu.csv", "1000", "202610"), ("by_sigungu_202412.csv", "500", "202412")):
                with open(os.path.join(d, "data", "population", nm), "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=["시도", "시군구", "총인구", "statsYm"]); w.writeheader(); w.writerow({"시도": "경기도", "시군구": "부천시", "총인구": tot, "statsYm": ym})
            p, ym = I.population(d, "2024")
            self.assertEqual((p[("경기", "부천시")]["인구"], ym), (500.0, "202412"))
            p, ym = I.population(d, "2025")
            self.assertEqual(ym, "202610")

    def test_year_end_file_with_old_incheon_names(self):
        """연말 인구 파일은 개편 앞 이름(중구·동구·서구)이라, 옛 이름도 결과표와 같은 묶음에 들어가야 한다(2026-12-25, 인천 두 묶음의 인구당 지표가 비어 있었음)."""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "population"))
            with open(os.path.join(d, "data", "population", "by_sigungu_202512.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["시도", "시군구", "총인구", "statsYm"]); w.writeheader()
                for sg, n in (("중구", 60), ("동구", 40), ("서구", 70), ("부평구", 9)):
                    w.writerow({"시도": "인천광역시", "시군구": sg, "총인구": n, "statsYm": "202512"})
            p, _ = I.population(d, "2025")
            self.assertEqual({k[1]: v["인구"] for k, v in p.items()}, {"중구·동구(제물포구·영종구)": 100, "서구(서해구·검단구)": 70, "부평구": 9})
