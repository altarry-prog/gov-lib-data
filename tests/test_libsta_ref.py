import io, json, os, sys, tempfile, unittest, csv, gzip
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import libsta_ref as L
try:
    import openpyxl
except ImportError:  # 다른 워크플로의 시험 단계에는 openpyxl 이 없다
    openpyxl = None


def book():
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "결과표_1"
    ws.append(["번호", "지역", "도서관명", "전화번호", "도서관코드", "좌석 수"])
    ws.append([None, None, None, None, None, "석"])
    ws.append([1, "경기", "가도서관", "032-000", "A1", 100])
    ws.append([2, "경기", "나도서관", "032-001", "A2", 50])
    b = io.BytesIO(); wb.save(b); return b.getvalue()


@unittest.skipUnless(openpyxl, "openpyxl 없음")
class T(unittest.TestCase):
    def test_run(self):
        x = book()
        def get(u):
            if "evalref/list.do" in u and "pageNo=1" in u:
                return json.dumps({"total_cnt": 1, "board_list": [{"BRD_SEQ": 3, "TITLE": "운영평가 결과보고서", "FST_REG_DE": "2026-01-12"}]}).encode()
            if u.endswith("evalref/detail/3"):
                return b'<a href="/libsta/filemanager/FILE_ID_000000000009/1">r.pdf</a>'
            if "list.do" in u:
                if "statref" in u and "pageNo=1" in u:
                    return json.dumps({"total_cnt": 2, "board_list": [
                        {"BRD_SEQ": 1, "TITLE": "2010년 - 2011년 공공도서관 통계조사 결과표", "FST_REG_DE": "2022-07-04"},
                        {"BRD_SEQ": 2, "TITLE": "결과보고서", "FST_REG_DE": "2023-01-01"}]}).encode()
                return b'{"board_list":[]}'
            if u.endswith("/detail/1"):
                return b'<a href="/libsta/filemanager/FILE_ID_000000000001/1">2010 \xea\xb3\xb5\xea\xb3\xb5.xlsx</a><a href="/libsta/filemanager/FILE_ID_000000000001/2">2011 bad.xlsx</a>'
            if u.endswith("/detail/2"):
                raise OSError("끊김")
            if u.endswith("/1"):
                return x
            raise OSError("망 오류")
        with tempfile.TemporaryDirectory() as d:
            m = L.run(out=d, get=get, log=lambda *a: None, wait=0)
            self.assertEqual(m["결과표 연도"], ["2010"])
            self.assertEqual(m["상태"], "일부")
            self.assertTrue(any("bad" in s for s in m["건너뜀"]))
            rows = list(csv.reader(gzip.open(os.path.join(d, "tables", "2010_결과표_1.csv.gz"), "rt", encoding="utf-8-sig")))
            self.assertNotIn("전화번호", rows[0])
            self.assertIn("좌석 수_석", rows[0])
            self.assertEqual(len(rows), 3)
            nat = list(csv.DictReader(open(os.path.join(d, "national.csv"), encoding="utf-8-sig")))
            self.assertEqual(nat[0]["도서관 수"], "2")
            self.assertIn("연도(실적)", nat[0])
            idx = list(csv.DictReader(open(os.path.join(d, "index.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(idx), 3)
            self.assertEqual(m["게시판별 글"]["평가 자료실"], 1)


class Year(unittest.TestCase):
    def test_year_is_performance_year(self):
        self.assertEqual(L.year_of("2021('20년실적)도서관별통계.xlsx", ""), "2020")
        self.assertEqual(L.year_of("2025년(_24년 실적) 결과.xlsx", ""), "2024")
        self.assertEqual(L.year_of("2019년 기준 공공.xlsx", ""), "2019")


if __name__ == "__main__":
    unittest.main()
