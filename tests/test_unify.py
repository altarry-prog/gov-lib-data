import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import unify as U


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8-sig").write(text)


class T(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as other:
            w(os.path.join(root, "data/population/by_sigungu.csv"),
              "시도,시군구,행정기관코드,총인구,male0AgeNmprCnt,feml0AgeNmprCnt,male70AgeNmprCnt\n경기도,부천시,4119000000,750000,10,20,5\n경기도,경기도,4100000000,1,0,0,0\n서울특별시,종로구,1111000000,100,0,0,0\n세종특별자치시,세종특별자치시,3611000000,1,0,0,0\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"기준연월": "202609", "수집일": "2026-11-29"}))
            w(os.path.join(root, "data/lib/by_sigungu.csv"), "시도,시군구,값\n경기,부천시 원미구,3\n서울,종로구,2\n강원도,없는군,1\n")
            w(os.path.join(root, "data/lib/meta.json"), json.dumps({"자료": "도서관 목록", "상태": "성공", "원천": "u", "이용조건": "제한 없음"}))
            w(os.path.join(other, "data/1001/by_sigungu.csv"), "시도,시군구,항목,값,기준일\n세종특별자치시,조치원읍,축제,1,2026-10-01\n")
            w(os.path.join(other, "data/1001/meta.json"), json.dumps({"자료": "세종 축제", "상태": "성공"}))
            m = U.run(root, others=[("culture-files", other)], today="2026-11-30", log=lambda *a: None)
            rows = list(csv.DictReader(open(os.path.join(root, "data/unified/by_sigungu.csv"), encoding="utf-8-sig")))
            bc = [r for r in rows if r["자료id"] == "lib" and r["시군구"] == "부천시"][0]
            self.assertEqual((bc["시도"], bc["시군구코드"], bc["값"]), ("경기도", "41190", "3"))
            self.assertTrue(any(r["시군구"] == "세종특별자치시" for r in rows))
            pop = {(r["시군구"], r["항목"]): r["값"] for r in rows if r["자료id"] == "population"}
            self.assertEqual(pop[("부천시", "0~9세")], "30")
            un = list(csv.DictReader(open(os.path.join(root, "data/unified/unmatched.csv"), encoding="utf-8-sig")))
            self.assertEqual([(u["시도"], u["시군구"]) for u in un], [("강원특별자치도", "없는군")])
            idx = json.load(open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8"))
            self.assertEqual({r["저장소"] for r in idx["자료"]}, {"gov-lib-data", "culture-files"})
            self.assertIn("도서관·독서", open(os.path.join(root, "catalog/coverage.md"), encoding="utf-8").read())


class TSidoDash(unittest.TestCase):
    def test_dash_and_short_names(self):
        import unify as U
        self.assertEqual(U.norm_sido("-경기"), "경기도")
        self.assertEqual(U.norm_sido("-경기도"), "경기도")
        self.assertEqual(U.norm_sido(" -부산광역시 "), "부산광역시")
        self.assertEqual(U.norm_sido("-세종"), "세종특별자치시")


if __name__ == "__main__":
    unittest.main()
