import csv, json, os, sys, tempfile, unittest, urllib.parse, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import access_facility as A

LIST = """<?xml version="1.0"?><facInfoList><servList><wfcltId>A1</wfcltId><faclNm>부천시립상동도서관</faclNm><faclTyCd>UC0B01</faclTyCd>
<lcMnad>경기도 부천시 길주로 1</lcMnad><faclLat>37.5</faclLat></servList><servList><wfcltId>B2</wfcltId><faclNm>어느 교회</faclNm><lcMnad>경기도 부천시</lcMnad></servList></facInfoList>"""
EVAL = """<?xml version="1.0"?><facInfoList><servList><evalInfo>승강기, 장애인사용가능화장실</evalInfo><faclNm>부천시립상동도서관</faclNm><wfcltId>A1</wfcltId></servList></facInfoList>"""


class T(unittest.TestCase):
    def test_libraries_only_and_no_coords(self):
        def get(u, timeout=60):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            if "getDisConvFaclList" in u:
                if q["siDoNm"] == "서울특별시":
                    raise OSError("끊김")
                return LIST if q["siDoNm"] == "경기도" else "<facInfoList></facInfoList>"
            return EVAL
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, key="K7", get=get, today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "library.csv"), encoding="utf-8-sig")))
            self.assertEqual([r["시설명"] for r in rows], ["부천시립상동도서관"])
            self.assertEqual(rows[0]["시군구"], "부천시")
            self.assertIn("승강기", rows[0]["기구표"])
            body = open(os.path.join(d, "library.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("37.5", body); self.assertNotIn("길주로", body)
            self.assertEqual(m["상태"], "일부")          # 서울 끊김은 기록하고 계속
            self.assertNotIn("K7", json.dumps(m, ensure_ascii=False))

    def test_probe_when_list_fails(self):
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, key="K7", get=lambda u, timeout=60: "<OpenAPI_ServiceResponse><returnAuthMsg>NO_OPENAPI_SERVICE_ERROR</returnAuthMsg></OpenAPI_ServiceResponse>",
                      today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0)
            self.assertEqual(m["상태"], "목록 기능 확인 필요")
            self.assertIn("NO_OPENAPI", m["목록 응답 앞부분"])


if __name__ == "__main__":
    unittest.main()


class TResume(unittest.TestCase):
    def test_stop_on_429_then_resume(self):
        import urllib.error
        state = {"limit": True}
        def get(u, timeout=60):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            if "getDisConvFaclList" in u:
                if q["siDoNm"] == "경기도":
                    if state["limit"]:
                        raise OSError("HTTP Error 429: Too Many Requests")
                    return LIST
                return "<facInfoList></facInfoList>"
            return EVAL
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, key="K7", get=get, today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0)
            self.assertTrue(m["호출 한도에 걸림"]); self.assertNotIn("경기도", m["다 받은 시도"]); self.assertNotIn("강원특별자치도", m["다 받은 시도"])
            state["limit"] = False
            calls = []
            m = A.run(out=d, key="K7", get=lambda u, timeout=60: (calls.append(u), get(u))[1], today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertFalse(any("%EC%84%9C%EC%9A%B8" in u for u in calls))   # 서울은 다시 안 부름
            self.assertEqual(m["상태"], "성공"); self.assertEqual(m["도서관"], 1)
