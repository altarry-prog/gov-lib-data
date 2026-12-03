import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import localdata as L  # noqa: E402


class T(unittest.TestCase):
    def test_business_counts_only_and_facility_list_no_phone(self):
        def get(url, timeout=60):
            if "pageNo=2" in url:
                return json.dumps({"response": {"body": {"totalCount": 2, "items": {"item": []}}}})
            row = [{"BPLC_NM": "가게", "RDNMADR": "경기도 부천시 길주로 1", "SALS_STTS_NM": "영업/정상", "SITE_TEL": "032-123-4567", "X": "1", "Y": "2"},
                   {"BPLC_NM": "가게2", "RDNMADR": "경기도 부천시 길주로 2", "SALS_STTS_NM": "폐업", "SITE_TEL": "032-123-4568"}]
            return json.dumps({"response": {"body": {"totalCount": 2, "items": {"item": row}}}})
        os.environ["DATA_GO_KR_KEY"] = "TESTKEY12345"
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "catalog"))
            old = L.CAT
            try:
                s = L.run(only="publishers,performance_halls", get=get, log=lambda *a: None, root=d)
            finally:
                L.CAT = old
            self.assertIn(s["publishers"]["상태"], ("성공", "일부"))
            self.assertFalse(os.path.exists(os.path.join(d, "data", "localdata-publishers", "list.csv")))   # 민간 업소는 목록 안 둠
            lst = os.path.join(d, "data", "localdata-performance_halls", "list.csv")
            self.assertTrue(os.path.exists(lst))
            body = open(lst, encoding="utf-8-sig").read()
            self.assertNotIn("032-123", body)
            for root, _, fs in os.walk(d):
                for f in fs:
                    self.assertNotIn("TESTKEY12345", open(os.path.join(root, f), encoding="utf-8-sig", errors="ignore").read())


class TestLocaldataDeadline(unittest.TestCase):
    def test_zero_minutes_defers_all_and_writes_check(self):
        import tempfile, json as _j
        import localdata as L
        with tempfile.TemporaryDirectory() as d:
            s = L.run(shard=(0, 30), get=lambda u: "{}", log=lambda *a: None, root=d, minutes=0)
            self.assertTrue(s and all(v["상태"] == "다음 실행" for v in s.values()))
            self.assertTrue(_j.load(open(os.path.join(d, "data", "_check", "localdata", "0.json"), encoding="utf-8"))["결과"])


class TestLocaldataOnlyKeepsOthers(unittest.TestCase):
    def test_only_run_does_not_wipe_other_results(self):
        import tempfile, json as _j
        import localdata as L
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "data", "_check", "localdata")
            os.makedirs(p)
            _j.dump({"결과": {"lodgings": {"상태": "성공", "건수": 3}}}, open(os.path.join(p, "1.json"), "w"))
            L.run(shard=(1, 6), only="nothing_matches", get=lambda u: "{}", log=lambda *a: None, root=d, minutes=0)
            self.assertIn("lodgings", _j.load(open(os.path.join(p, "1.json"), encoding="utf-8"))["결과"])
