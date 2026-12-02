import csv, gzip, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import lib_facility as L  # noqa: E402


def write(p, header, rows):
    with gzip.open(p, "wt", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)


class T(unittest.TestCase):
    def test_columns_vary_by_year_no_address(self):
        with tempfile.TemporaryDirectory() as d:
            t = os.path.join(d, "data", "libsta_ref", "tables"); os.makedirs(t)
            write(os.path.join(t, "2012_결과표_1.csv.gz"),
                  ["번호", "구분", "지역", "지역(시군구)", "설립주체", "개관년도", "도서관명", "주소", "도서관 건물 연면적", "총 좌석수"],
                  [["1", "공공(일반)", "경기도", "부천시", "지자체", "2011.0", "상동도서관", "부천시 어딘가 1", "5,426", "669"],
                   ["", "", "", "", "", "", "합계", "", "5426", "669"]])
            write(os.path.join(t, "2025_편집본.csv.gz"), ["도서관 기본정보_도서관명_단위", "연면적_㎡_1"], [["x", "1"]])
            write(os.path.join(t, "2025_원자료_분석용.csv.gz"),
                  ["번호", "도서관명", "구분", "지역", "시군구", "설립주체", "운영방식", "개관년도", "주소", "면적_도서관 부지 면적", "면적_도서관 건물 연면적", "면적_도서관 서비스 제공 면적", "좌석수_총 좌석수"],
                  [["1", "상동도서관", "공공(일반)", "경기", "부천시", "지자체", "직영", "2011", "부천시 어딘가 1", "5486", "5426", "2793", "690"]])
            m = L.run(root=d, today="2026-12-02", log=lambda *a: None)
            self.assertEqual(m["상태"], "완료")
            self.assertEqual(m["연도"]["2025"]["표"], "2025_원자료_분석용.csv.gz")
            rows = list(csv.DictReader(open(os.path.join(d, "data", "library_facility", "facilities.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(rows), 2)   # 합계 줄은 뺌
            self.assertEqual(rows[0]["개관년도"], "2011")
            self.assertEqual(rows[1]["시도"], "경기도")
            self.assertEqual(rows[1]["서비스면적(㎡)"], "2793")
            for root, _, fs in os.walk(os.path.join(d, "data", "library_facility")):
                for f in fs:
                    self.assertNotIn("어딘가", open(os.path.join(root, f), encoding="utf-8-sig").read())
            sg = list(csv.DictReader(open(os.path.join(d, "data", "library_facility", "by_sigungu.csv"), encoding="utf-8-sig")))
            self.assertIn({"시도": "경기도", "시군구": "부천시", "시군구코드": "", "항목": "건물 연면적 합(㎡)", "값": "5426", "기준일": "2025년 실적"}, sg)
