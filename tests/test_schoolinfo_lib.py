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


def get_need_sgg(u):
    """2026-12-02 실제 응답: 시군구 '전체'(00000)도 안 받고 시군구 코드를 요구하는 경우."""
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
    if q.get("sggCode", "00000") == "00000":
        return json.dumps({"resultCode": "fail", "resultMsg": "시군구 코드(sggCode)는 필수 정보입니다."}).encode()
    if q["sggCode"] == "41190":
        raise OSError("timed out")        # 한 시군구 망 오류 → 그것만 건너뛰고 계속
    if q["schulKndCode"] == "02" and q["sggCode"] == "41192":
        return json.dumps({"resultCode": "success", "list": [{"SCHUL_NM": "부천상동초등학교", "BOOK_CNT": "15000"}]}).encode()
    return json.dumps({"resultCode": "success", "list": []}).encode()


class SggFallback(unittest.TestCase):
    def test_sgg_loop_and_network_error(self):
        sgg = {"41": {"41190": "부천시", "41192": "부천시 원미구"}}
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="SIKEY7", get=get_need_sgg, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0, sgg=sgg)
            body = open(os.path.join(d, "2026", "초등_자료보유.csv"), encoding="utf-8-sig").read()
            self.assertIn("부천상동초등학교", body)
            self.assertIn("41192", body)                      # 어느 시군구로 받았는지 남김
            self.assertEqual(m["상태"], "일부")                # 망 오류 한 건은 기록
            self.assertTrue(any("41190" in x for x in m["건너뜀"]))
            self.assertNotIn("SIKEY7", json.dumps(m, ensure_ascii=False))

    def test_budget_stops_and_records(self):
        ticks = iter(range(0, 10 ** 6, 100))
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="K", get=get, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0,
                      sgg={}, budget=150, clock=lambda: next(ticks))
            self.assertTrue(m["시간 다 됨"])
            self.assertEqual(m["상태"], "일부")
            self.assertTrue(any("시간 다 됨" in x for x in m["건너뜀"]))

    def test_sgg_list_file(self):
        sg = S.load_sgg()
        self.assertIn("41", sg)
        self.assertIn("부천", "".join(sg["41"].values()))
