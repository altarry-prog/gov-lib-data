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

    def test_resume_and_stop_on_429(self):
        import urllib.error
        calls = []
        def mk(limit_from):
            def get(u, timeout=60):
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
                calls.append(q.get("siDoNm") or "기구표")
                if limit_from and q.get("siDoNm") == limit_from:
                    raise urllib.error.HTTPError(u, 429, "Too Many Requests", {}, None)
                if "getDisConvFaclList" not in u:
                    return EVAL
                return LIST.replace("A1", "A-" + q["siDoNm"]).replace("B2", "B-" + q["siDoNm"])
            return get
        kw = dict(key="K7", today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0)
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, get=mk("대구광역시"), **kw)
            self.assertEqual((list(m["끝난 시도"]), m["도서관"], m["상태"]), (["서울특별시", "부산광역시"], 2, "일부"))
            self.assertEqual(calls.count("대구광역시"), 3)          # 다시 시도 뒤 그 자리에서 멈춤
            self.assertNotIn("기구표", calls)
            self.assertEqual(m["기구표 남은 도서관"], 2)
            calls.clear()
            m = A.run(out=d, get=mk(None), **kw)
            self.assertNotIn("서울특별시", calls)                    # 이어받기
            self.assertEqual((m["도서관"], m["상태"], m["기구표 남은 도서관"]), (17, "성공", 0))
            calls.clear()
            A.run(out=d, get=mk(None), **kw)
            self.assertEqual(calls, [])                              # 다 받았으면 부르지 않음
            m = A.run(out=d, get=mk("서울특별시"), **{**kw, "today": dt.date(2027, 1, 5)})
            self.assertEqual(m["도서관"], 17)                        # 다시 받다 막혀도 앞선 줄을 지킴

    def test_probe_when_list_fails(self):
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, key="K7", get=lambda u, timeout=60: "<OpenAPI_ServiceResponse><returnAuthMsg>NO_OPENAPI_SERVICE_ERROR</returnAuthMsg></OpenAPI_ServiceResponse>",
                      today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0)
            self.assertEqual(m["상태"], "목록 기능 확인 필요")
            self.assertIn("NO_OPENAPI", m["목록 응답 앞부분"])


if __name__ == "__main__":
    unittest.main()
