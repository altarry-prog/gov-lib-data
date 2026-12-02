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
