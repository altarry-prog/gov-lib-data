import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import mcst_reports as M


def fake(fail=()):
    def get(u):
        if "home/list" in u:
            return json.dumps([{"reportId": "RPT-1", "attachmentId": "SRF-1", "title": "공공도서관 통계조사", "createDate": "2026-11-26"},
                               {"reportId": "RPT-2", "attachmentId": "SRF-2", "title": "문화향수실태조사", "createDate": "2026-01-01"}]).encode(), ""
        if any(f in u for f in fail):
            raise OSError("끊김")
        return b"%PDF-1.7 " + b"x" * 200, 'attachment; filename="report.pdf"'
    return get


class T(unittest.TestCase):
    def test_download_skip_and_resume_free(self):
        with tempfile.TemporaryDirectory() as d:
            dl, out = os.path.join(d, "w"), os.path.join(d, "o")
            m = M.run(dl=dl, out=out, get=fake(fail=("SRF-2",)), log=lambda *a: None, wait=0)
            self.assertEqual(m["이번에"], 1)
            self.assertEqual(m["상태"], "일부")
            self.assertTrue(os.path.exists(os.path.join(dl, "RPT-1.pdf")))
            self.assertFalse(os.path.exists(os.path.join(out, "_reports_resume.json")))   # 실패만으로는 이어 달리기 안 함
            m2 = M.run(dl=dl, out=out, get=fake(), log=lambda *a: None, wait=0)
            self.assertEqual(m2["이번에"], 1)                      # 받은 것은 다시 안 받음
            rows = list(csv.DictReader(open(os.path.join(out, "report_files.csv"), encoding="utf-8-sig")))
            self.assertEqual(len([r for r in rows if r["sha256"]]), 2)


if __name__ == "__main__":
    unittest.main()
