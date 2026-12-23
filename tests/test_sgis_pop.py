import csv, json, os, sys, tempfile, unittest, urllib.parse, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import sgis_pop as S


def fake(boom=None):
    def get(u):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
        path = urllib.parse.urlparse(u).path
        if path.endswith("authentication.json"):
            return json.dumps({"result": {"accessToken": "TOK123"}, "errCd": 0}).encode()
        if q.get("year") == "2024":
            return json.dumps({"errCd": -100, "errMsg": "검색결과가 존재하지 않습니다"}).encode()
        if boom and q.get("adm_cd") == boom:
            raise OSError("끊김")
        if "adm_cd" not in q:
            return json.dumps({"errCd": 0, "result": [{"adm_cd": "31", "adm_nm": "경기도"}, {"adm_cd": "11", "adm_nm": "서울특별시"}]}).encode()
        if q.get("low_search") == "1":
            return json.dumps({"errCd": 0, "result": [{"adm_cd": "31050", "adm_nm": "부천시"}]}).encode()
        if path.endswith("household.json"):
            return json.dumps({"errCd": 0, "result": [{"adm_cd": "31050510", "household_cnt": "9000", "avg_family_member_cnt": "2.3"}]}).encode()
        return json.dumps({"errCd": 0, "result": [{"adm_cd": "31050510", "adm_nm": "상동", "population": "20000"}]}).encode()
    return get


class T(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="SK", secret="SECRET9", get=fake(boom="11"), years=[2023, 2024], log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "emd_2023.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["행정구역명"], "상동")
            self.assertEqual(rows[0]["가구"], "9000")
            self.assertEqual(rows[0]["시군구"], "부천시")
            self.assertEqual(m["상태"], "일부")             # 서울 끊김은 건너뛰고 계속
            for root, _, fs in os.walk(d):
                for f in fs:
                    body = open(os.path.join(root, f), encoding="utf-8-sig").read()
                    self.assertNotIn("SECRET9", body)
                    self.assertNotIn("TOK123", body)

    def test_backfill_names_when_latest_year_missing(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "emd_2023.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["연도", "시도코드", "시도", "행정구역코드", "행정구역명", "인구", "가구", "평균가구원수"]); w.writeheader()
                w.writerow({"연도": 2023, "시도코드": "31", "시도": "경기도", "행정구역코드": "31050510", "행정구역명": "상동", "인구": "1"})
            S.run(out=d, key="SK", secret="SECRET9", get=fake(), years=[2023, 2024], log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "emd_2023.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["시군구"], "부천시")

    def test_network_failure_keeps_meta(self):
        def dead(u):
            raise OSError("timed out")
        with tempfile.TemporaryDirectory() as d:
            S.run(out=d, key="SK", secret="SECRET9", get=fake(), years=[2023], log=lambda *a: None, wait=0)
            m = S.run(out=d, key="SK", secret="SECRET9", get=dead, years=[2023], log=lambda *a: None, wait=0)
            with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
                disk = json.load(f)
            self.assertEqual(disk["연도별 줄"], {"2023": 2})
            self.assertEqual(disk["상태"], "완료")
            self.assertEqual(disk["마지막 실패"]["상태"], "접속 실패(망 오류)")
            self.assertEqual(m["이번 상태"], "접속 실패(망 오류)")

    def test_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(S.run(out=d, key="", secret="", log=lambda *a: None)["상태"], "키 없음")


if __name__ == "__main__":
    unittest.main()
