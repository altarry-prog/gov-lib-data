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


class AssemblyReportsKeepTest(unittest.TestCase):
    def test_timeout_keeps_previous_counts(self):
        os.environ["ASSEMBLY_KEY"] = "K"
        with tempfile.TemporaryDirectory() as d:
            A.run(get=fake, out=d, log=lambda *a: None)

            def down(u):
                raise TimeoutError("timed out")
            orig = A.api_rows

            def quick(get, key, url, name, tries=1, **q):
                return orig(get, key, url, name, tries=1, **q)
            A.api_rows = quick
            import assembly_bills
            from unittest import mock
            try:
                with mock.patch.object(assembly_bills.time, "sleep", lambda s: None):
                    m = A.run(get=down, out=d, log=lambda *a: None)
            finally:
                A.api_rows = orig
            self.assertEqual(m["국정감사 결과보고서"]["건수"], 2)
            self.assertEqual(m["소규모 연구용역 결과보고서"]["건수"], 3)
            self.assertEqual(m["상태"], "일부(앞선 목록 유지)")
            self.assertEqual(len(m["오류"]), 4)
            self.assertTrue(os.path.exists(os.path.join(d, "small_research.csv")))
