import csv, json, os, sys, tempfile, unittest, urllib.parse, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import lofin as L


def fake(boom_year=None):
    def get(u):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
        svc = urllib.parse.urlparse(u).path.rsplit("/", 1)[-1]
        if boom_year and q.get("fyr") == str(boom_year):
            raise OSError("끊김")
        if svc == "QWGJK":
            if q["fyr"] != "2025":
                return json.dumps({"RESULT": [{"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}]}).encode()
            rows = [{"fyr": "2025", "laf_cd": "4119000", "acnt_dv_cd": "100", "dbiz_cd": "A1", "dbiz_nm": "중앙도서관 청사관리", "bdg_cash_amt": 100},
                    {"fyr": "2025", "laf_cd": "4119000", "acnt_dv_cd": "100", "dbiz_cd": "A2", "dbiz_nm": "독서문화 진흥 도서관 행사", "bdg_cash_amt": 5}]
            if q["dbiz_nm"] == "독서":
                rows = rows[1:]
            return json.dumps({"QWGJK": [{"head": [{"list_total_count": len(rows)}, {"RESULT": {"CODE": "INFO-000"}}]}, {"row": rows}]}).encode()
        if svc in ("HHRNV", "RHDTJF"):
            rows = [{"fyr": q["fyr"], "laf_hg_nm": "경기안산시", "fcl_dv_nm": "공립도서관", "fcl_epl_cn": "중앙도서관", "ann_utzt_nop": 100}]
            return json.dumps({svc: [{"head": [{"list_total_count": 1}]}, {"row": rows}]}).encode()
        rows = [{"fyr": q["fyr"], "wa_laf_cd": "4100000", "fld_cd": "060", "fld_nm": "문화및관광", "bfae_totl_amt": 1}]
        return json.dumps({"BEDDH": [{"head": [{"list_total_count": 1}]}, {"row": rows}]}).encode()
    return get


class T(unittest.TestCase):
    def test_run_dedupe_and_keep_going(self):
        with tempfile.TemporaryDirectory() as d:
            m = L.run(out=d, key="LOFINKEY9", get=fake(boom_year=2024), today=dt.date(2026, 1, 5), log=lambda *a: None, first_year=2024, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "library_projects", "2025.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(rows), 2)                     # 두 낱말에 겹친 사업은 한 번만
            self.assertEqual(m["상태"], "일부")                 # 2024 끊김은 건너뛰고 계속
            self.assertTrue(os.path.exists(os.path.join(d, "function_by_sido.csv")))
            fac = list(csv.DictReader(open(os.path.join(d, "public_facilities.csv"), encoding="utf-8-sig")))
            self.assertEqual({r["원천"] for r in fac}, {"RHDTJF", "HHRNV"})
            for root, _, fs in os.walk(d):
                for f in fs:
                    self.assertNotIn("LOFINKEY9", open(os.path.join(root, f), encoding="utf-8-sig").read())

    def test_unreachable_stops_fast(self):
        calls = []
        def get(u):
            calls.append(u)
            raise OSError("timed out")
        with tempfile.TemporaryDirectory() as d:
            m = L.run(out=d, key="K", get=get, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0)
            self.assertEqual(m["상태"], "접속 안 됨")
            self.assertEqual(len(calls), 1)

    def test_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(L.run(out=d, key="", log=lambda *a: None)["상태"], "키 없음")


if __name__ == "__main__":
    unittest.main()
