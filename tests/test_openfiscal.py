import csv
import json
import os
import sys
import tempfile
import unittest
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import openfiscal as F  # noqa: E402


def fake(boom=()):
    def get(u):
        if any(b in u for b in boom):
            raise OSError("끊김")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
        svc = urllib.parse.urlparse(u).path.strip("/")
        if svc == "ExpenditureBudgetAdd7":
            if "SBUDG_DGR" not in q:
                return json.dumps({"RESULT": {"CODE": "ERROR-300", "MESSAGE": "필수 값이 누락되어 있습니다."}})
            if q["SBUDG_DGR"] != "1":
                return json.dumps({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
        if q["FSCL_YY"] != "2026":
            return json.dumps({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}})
        rows = [{"OFFC_NM": "문화체육관광부", "SACTV_NM": "작은도서관 순회사서 지원", "Y_YY_DFN_KCUR_AMT": "1000"},
                {"OFFC_NM": "문화체육관광부", "SACTV_NM": "관광 홍보", "Y_YY_DFN_KCUR_AMT": "5"}]
        if q.get("OFFC_NM") and q["OFFC_NM"] != "문화체육관광부":
            rows = []
        return json.dumps({svc: [{"head": [{"list_total_count": len(rows)}, {"RESULT": {"CODE": "INFO-000"}}]}, {"row": rows}]})
    return get


class T(unittest.TestCase):
    def setUp(self):
        self._s = F.time.sleep
        F.time.sleep = lambda s: None

    def tearDown(self):
        F.time.sleep = self._s

    def test_focus_and_no_key_leak(self):
        with tempfile.TemporaryDirectory() as d:
            m = F.run(out=d, key="FISCALKEY123", get=fake(), years=[2025, 2026], log=lambda *a: None)
            self.assertEqual(m["상태"], "완료")
            focus = list(csv.DictReader(open(os.path.join(d, "focus.csv"), encoding="utf-8-sig")))
            self.assertTrue(all("도서관" in r["SACTV_NM"] for r in focus))
            for root, _, fs in os.walk(d):
                for f in fs:
                    self.assertNotIn("FISCALKEY123", open(os.path.join(root, f), encoding="utf-8-sig").read())

    def test_supplementary_needs_degree(self):
        with tempfile.TemporaryDirectory() as d:
            m = F.run(out=d, key="K", get=fake(), years=[2026], log=lambda *a: None)
            self.assertEqual(m["상태"], "완료")
            self.assertTrue(os.path.exists(os.path.join(d, "ExpenditureBudgetAdd7", "2026_문화체육관광부.csv")))

    def test_double_encoded_json(self):
        g = fake()
        wrapped = lambda u: json.dumps(g(u))   # 실제 응답처럼 JSON 이 문자열로 한 번 더 싸임
        with tempfile.TemporaryDirectory() as d:
            m = F.run(out=d, key="K", get=wrapped, years=[2026], log=lambda *a: None)
            self.assertEqual(m["상태"], "완료")
            self.assertGreater(m["받음"], 0)

    def test_network_error_does_not_stop(self):
        with tempfile.TemporaryDirectory() as d:
            m = F.run(out=d, key="K", get=fake(boom=("ExpenditureBudgetAdd7",)), years=[2026], log=lambda *a: None)
            self.assertEqual(m["상태"], "일부")
            self.assertTrue(os.path.exists(os.path.join(d, "ExpenditureBudgetInit5", "2026_문화체육관광부.csv")))


if __name__ == "__main__":
    unittest.main()


class TArea(unittest.TestCase):
    def test_area_tags(self):
        self.assertEqual(F.area_of("작은도서관 조성 지원"), "B1·B2 도서관")
        self.assertEqual(F.area_of("국립중앙박물관 운영"), "B3·B4 박물관·미술관")
        self.assertEqual(F.area_of("국가유산 보수정비"), "D 국가유산·기록")
        self.assertEqual(F.area_of("생활체육 활성화"), "F 체육")
        self.assertEqual(F.area_of("기본경비"), "기타(행정·공통)")
        self.assertEqual(F.area_of("종교문화활동지원 종교문화활동 및 보존지원"), "G 국어·종교")
        self.assertEqual(F.area_of("출판산업 육성 지원"), "C1 출판·서점")

    def test_office_name_not_tagged(self):
        with tempfile.TemporaryDirectory() as d:
            F.run(out=d, key="K", get=fake(), years=[2026], log=lambda *a: None)
            rows = list(csv.DictReader(open(os.path.join(d, "by_area.csv"), encoding="utf-8-sig")))
            self.assertTrue(rows)
            self.assertTrue(all(r["세분화 영역"] != "E 관광" or "관광" in r["SACTV_NM"] for r in rows))
