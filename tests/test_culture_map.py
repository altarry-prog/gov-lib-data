import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import culture_map as M  # noqa: E402


class T(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(M.classify("공공도서관 건물 연면적"), (["B1"], ["4"]))
        c, s = M.classify("박물관 관람객 수")
        self.assertIn("B3", c); self.assertIn("2", s)
        c, _ = M.classify("다문화가족 지원 현황")
        self.assertEqual(c, [])
        _, s = M.classify("문화공간 목록")
        self.assertNotIn("4", s)

    def test_run_writes_matrix(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "catalog"))
            json.dump({"자료": [{"저장소": "gov-lib-data", "폴더": "data/library_facility", "자료": "공공도서관 건립·공간 지표", "분야": "문화시설·공간"}]},
                      open(os.path.join(d, "catalog", "all_index.json"), "w"))
            os.makedirs(os.path.join(d, "data", "kosis"))
            with open(os.path.join(d, "data", "kosis", "tables.csv"), "w", encoding="utf-8-sig") as f:
                f.write("표ID,표이름,통계명,주제\nDT1,공연장 관객 수,공연예술실태조사,문화\n")
            m = M.run(root=d, today="2026-12-02", log=lambda *a: None)
            self.assertEqual(m["자료"], 2)
            mx = {r["칸"]: r for r in csv.DictReader(open(os.path.join(d, "catalog", "culture_map_matrix.csv"), encoding="utf-8-sig"))}
            self.assertEqual(mx["B1"]["4 건립·공간"], "1")
            self.assertEqual(mx["B5"]["2 이용·수요"], "1")
            self.assertIn("빈 칸", open(os.path.join(d, "catalog", "culture_map.md"), encoding="utf-8").read())
