import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import assembly_reports as A  # noqa: E402


def fake(u):
    if "AUDITREPORTRESULT" in u:
        rows = [{"RPT_YR": "2024", "CMIT_NM": "문화체육관광위원회", "RPT_TTL": "2024 국정감사 결과보고서", "PDF_DWLD_URL": "x"},
                {"RPT_YR": "2024", "CMIT_NM": "국방위원회", "RPT_TTL": "국방 결과보고서", "PDF_DWLD_URL": "y"}]
        return json.dumps({"AUDITREPORTRESULT": [{"head": [{"list_total_count": 2}]}, {"row": rows}]}).encode()
    rows = [{"YEAR": "2023", "RPT_TITLE": "공공도서관 지원 방안", "ASBLM_NM": "홍길동의원", "UNIT_NM": "제21대"}]
    return json.dumps({"nfvmtaqoaldzhobsw": [{"head": [{"list_total_count": 1}]}, {"row": rows}]}).encode()


class AssemblyReportsTest(unittest.TestCase):
    def test_run(self):
        os.environ["ASSEMBLY_KEY"] = "K"
        with tempfile.TemporaryDirectory() as d:
            m = A.run(get=fake, out=d, log=lambda *a: None)
            self.assertEqual(m["국정감사 결과보고서"]["문화"], 1)
            self.assertEqual(m["소규모 연구용역 결과보고서"]["건수"], 3)   # 대 3개 × 1줄
            txt = open(os.path.join(d, "small_research.csv"), encoding="utf-8").read()
            self.assertNotIn("홍길동", txt)   # 의원 이름 칸은 버림
