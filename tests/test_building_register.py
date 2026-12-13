import re
import csv, json, os, sys, tempfile, unittest, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import building_register as B

T = [{"연결id": "L1", "시도": "경기", "시군구": "부천시", "이름": "상동도서관", "주소": "경기도 부천시 길주로 1"},
     {"연결id": "L2", "시도": "경기", "시군구": "부천시", "이름": "끊김도서관", "주소": "경기도 부천시 어딘가 2"},
     {"연결id": "L3", "시도": "경기", "시군구": "부천시", "이름": "주소없는도서관", "주소": ""}]
GEO = {"result": {"resultdata": [{"leg_cd": "4119210500", "jibun_main_no": "534", "jibun_sub_no": "0", "x": "123.4", "y": "567.8"}]}}
BLD = {"response": {"body": {"items": {"item": [
    {"bldNm": "주차동", "totArea": "9000", "useAprDay": "20000101", "mainPurpsCdNm": "자동차관련시설"},
    {"bldNm": "상동도서관", "totArea": "4500.5", "useAprDay": "20070315", "mainPurpsCdNm": "교육연구시설"}]}}}}


def get(u, timeout=60):
    if "authentication" in u:
        return json.dumps({"result": {"accessToken": "TOK9"}})
    if "geocode" in u:
        if "%EC%96%B4%EB%94%98%EA%B0%80" in u:   # '어딘가'
            raise OSError("끊김")
        return json.dumps(GEO)
    assert "sigunguCd=41192" in u and "bjdongCd=10500" in u and "bun=0534" in u and "ji=0000" in u
    return json.dumps(BLD)


class T_(unittest.TestCase):
    def test_pick_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=get, today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0, targets=T)
            rows = list(csv.DictReader(open(os.path.join(d, "library_building.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(rows), 1)
            r = rows[0]
            self.assertEqual((r["사용승인연도"], r["경과연수"], r["연면적㎡"], r["건물 고른 방법"]), ("2007", "19", "4500.5", "건물 이름"))
            body = open(os.path.join(d, "library_building.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("길주로", body); self.assertNotIn("567.8", body)
            self.assertEqual(m["상태"], "일부"); self.assertEqual(m["주소 없음"], 1)
            s = json.dumps(m, ensure_ascii=False)
            for k in ("K1", "S1", "S2", "TOK9"):
                self.assertNotIn(k, s)
            calls = []
            B.run(out=d, key="K1", skey="S1", ssecret="S2", get=lambda u, timeout=60: (calls.append(u), get(u))[1],
                  today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0, targets=T)
            self.assertFalse(any("sigunguCd" in u for u in calls))   # L1 은 다시 안 부름

    def test_probe_when_no_legal_code(self):
        def g2(u, timeout=60):
            if "authentication" in u:
                return json.dumps({"result": {"accessToken": "TOK9"}})
            return json.dumps({"result": {"resultdata": [{"adm_cd": "31050", "x": "1", "y": "2"}]}})
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g2, today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0, targets=T[:1])
            self.assertEqual(m["상태"], "주소 변환 확인 필요")
            self.assertIn("adm_cd", m["주소 변환 응답 칸"])

    def test_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(B.run(out=d, key="", skey="", ssecret="", targets=T, log=lambda *a: None)["상태"], "키 없음")


if __name__ == "__main__":
    unittest.main()


class TEmpty(unittest.TestCase):
    def test_old_sido_retry_and_reason(self):
        geo = {"result": {"resultdata": [{"leg_cd": "5115012100", "jibun_main_no": "10", "jibun_sub_no": ""}]}}
        def g(u, timeout=60):
            if "authentication" in u:
                return json.dumps({"result": {"accessToken": "TOK9"}})
            if "geocode" in u:
                return json.dumps(geo)
            if "sigunguCd=42150" in u:
                return json.dumps(BLD)
            return json.dumps({"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}, "body": {"items": ""}}})
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g, today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0, targets=T[:1])
            self.assertEqual(m["붙임"], 1); self.assertEqual(m["못 바꾼 모양"]["예전 시도 코드로 찾음"], 1)
        def g2(u, timeout=60):
            return g(u) if ("authentication" in u or "geocode" in u) else "<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>30</returnReasonCode><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g2, today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0, targets=T[:1])
            self.assertTrue(any("NOT_REGISTERED" in k for k in m["못 바꾼 모양"]))


class TAltSgg(unittest.TestCase):
    def test_bucheon_retries_other_gu_codes(self):
        """12-12: 부천은 41190↔41192·41194·41196 이 어긋날 수 있어 다른 코드로 다시 찾는다."""
        geo = {"result": {"resultdata": [{"leg_cd": "4119010100", "jibun_main_no": "10", "jibun_sub_no": ""}]}}
        asked = []
        def g(u, timeout=60):
            if "authentication" in u:
                return json.dumps({"result": {"accessToken": "TOK9"}})
            if "geocode" in u:
                return json.dumps(geo)
            asked.append(re.search(r"sigunguCd=(\d+)", u).group(1))
            if "sigunguCd=41194" in u:
                return json.dumps(BLD)
            return json.dumps({"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}, "body": {"items": ""}}})
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g, today=dt.date(2026, 12, 12), log=lambda *a: None, wait=0, targets=T[:1])
            self.assertEqual(m["붙임"], 1)
            self.assertEqual(m["못 바꾼 모양"]["바뀐 시군구 코드로 찾음"], 1)
            self.assertEqual(asked[:3], ["41190", "41192", "41194"])


class TRgeo(unittest.TestCase):
    def test_null_jibun_uses_rgeocode(self):
        self.assertEqual(B.jibun_from_text("강원특별자치도 원주시 무실동 123-4"), ("123", "4", False))
        self.assertEqual(B.first({"a": None, "b": "None", "c": "7"}, ("a", "b", "c")), "7")
        geo = {"result": {"resultdata": [{"leg_cd": "4119210500", "jibun_main_no": None, "x": "950000.1", "y": "1950000.2"}]}}
        def g(u, timeout=60):
            if "authentication" in u:
                return json.dumps({"result": {"accessToken": "TOK9"}})
            if "rgeocode" in u:
                return json.dumps({"result": [{"full_addr": "경기도 부천시 상동 534"}]})
            if "geocode" in u:
                return json.dumps(geo)
            assert "bun=0534" in u and "ji=0000" in u
            return json.dumps(BLD)
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0, targets=T[:1])
            self.assertEqual(m["붙임"], 1)
            self.assertNotIn("950000", json.dumps(m)); self.assertNotIn("950000", open(os.path.join(d, "library_building.csv"), encoding="utf-8-sig").read())


class TAreaPick(unittest.TestCase):
    def test_pick_uses_stat_area(self):
        """12-12: 고른 동이 통계 연면적의 30% 미만이면 연면적이 가까운 동으로 바꾼다."""
        items = [{"bldNm": "OO도서관 창고", "totArea": "101", "mainPurpsCdNm": "창고시설"},
                 {"bldNm": "본관", "totArea": "3200", "mainPurpsCdNm": "교육연구시설"}]
        b, how = B.pick(items, "OO도서관", 3000)
        self.assertEqual(b["totArea"], "3200"); self.assertEqual(how, "국가통계 연면적에 가까운 동")
        b, how = B.pick(items[:1], "OO도서관", 3000)
        self.assertIn("확인", how)
        b, how = B.pick(items, "OO도서관")   # 통계 없으면 예전 그대로
        self.assertEqual(how, "건물 이름")
