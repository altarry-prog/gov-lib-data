import csv, json, os, sys, tempfile, unittest, urllib.parse, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import schoolinfo_lib as S


def get(u):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
    if "sidoCode" not in q:
        return json.dumps({"resultCode": "fail", "resultMsg": "시도 코드(sidoCode)는 필수 정보입니다."}).encode()
    if q["schulKndCode"] != "02" or q["sidoCode"] != "41":
        return json.dumps({"resultCode": "success", "list": []}).encode()
    return json.dumps({"resultCode": "success", "list": [
        {"SCHUL_NM": "부천상동초등학교", "ADRCD_NM": "경기도 부천시", "BOOK_CNT": "15000", "CHRG_NM": "홍길동", "USER_TELNO": "032"}]}).encode()


class T(unittest.TestCase):
    def test_run_drops_person_columns(self):
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="SIKEY7", get=get, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0)
            p = os.path.join(d, "2026", "초등_자료보유.csv")
            body = open(p, encoding="utf-8-sig").read()
            self.assertIn("부천상동초등학교", body)
            self.assertNotIn("홍길동", body)
            self.assertNotIn("USER_TELNO", body)
            self.assertEqual(m["상태"], "완료")
            self.assertEqual(m["줄 수"]["2026 초등 자료보유"], 1)      # 경기만 자료, 다른 시도는 빈 목록
            self.assertNotIn("SIKEY7", json.dumps(m, ensure_ascii=False))


def get_sgg(u):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
    if q.get("sidoCode") != "11" or q["schulKndCode"] != "02":
        return json.dumps({"resultCode": "success", "list": []}).encode()
    if "sggCode" not in q:
        return json.dumps({"resultCode": "fail", "resultMsg": "시군구 코드(sggCode)는 필수 정보입니다."}).encode()
    if q["sggCode"] == "11110":
        return json.dumps({"resultCode": "success", "list": [{"SCHUL_NM": "종로초", "BOOK_CNT": "9"}]}).encode()
    return json.dumps({"resultCode": "success", "list": []}).encode()


class TSgg(unittest.TestCase):
    def test_sgg_required_loops_codes(self):
        """2026-12-03: 시군구 코드가 필수인 시도는 시군구마다 불러 합친다."""
        self.assertIn("11110", S.sgg_codes("11"))
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="K", get=get_sgg, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0)
            body = open(os.path.join(d, "2026", "초등_자료보유.csv"), encoding="utf-8-sig").read()
            self.assertIn("종로초", body)
            self.assertIn("11110", body)
            self.assertFalse([s for s in m.get("건너뜀", []) if "서울" in s])


if __name__ == "__main__":
    unittest.main()
