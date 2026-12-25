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

    def test_repeated_eval_lists_kept_once(self):
        """2026-12-17: 원천이 같은 기구 목록을 여러 번(순서만 바꿔) 주면 한 번씩만. 앞서 받은 되풀이도 다시 읽을 때 정리."""
        rep = EVAL.replace("<servList><evalInfo>", "<servList><evalInfo>장애인사용가능화장실, 승강기</evalInfo></servList><servList><evalInfo>", 1)
        def get(u, timeout=60):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            if "getDisConvFaclList" in u:
                return LIST if q["siDoNm"] == "경기도" else "<facInfoList></facInfoList>"
            return rep
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, key="K7", get=get, today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "library.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["기구표"], "장애인사용가능화장실, 승강기")
            self.assertIn("한 번씩만", m["비고"])
            with open(os.path.join(d, "library.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader()
                w.writerow({**rows[0], "기구표": "승강기, 안내설비, 승강기, 안내설비"})
            libs, _ = A.load_prev(d, dt.date(2026, 12, 8))
            self.assertEqual(libs["A1"]["기구표"], "승강기, 안내설비")

    def test_not_fetched_is_blank_not_zero(self):
        """2026-12-26: 기구표를 못 받은 시군구(인천 부평구·계양구 등)와 원천이 낸 적 없는 기구는 0 이 아니라 빈칸. 몇 곳에서 셌는지 함께."""
        rows = [dict(zip(("시설ID", "시설명", "시도", "시군구", "기구표", "기구표확인"), x)) for x in [
            ("1", "가도서관", "인천광역시", "부평구", "", ""),
            ("2", "나도서관", "경기도", "부천시", "주출입구(문), 유도 및 안내 설비", "2026-12-07"),
            ("3", "다도서관", "경기도", "부천시", "승강기, 주출입문, 주출입구높이차이제거(경사로), 새 기구", "2026-12-07"),
            ("4", "라도서관", "경기도", "부천시", "", ""),
            ("5", "마도서관", "경기도", "김포시", "주출입구(문)", "")]]     # 25일이 지나 다시 받는 중: 앞서 받은 값으로 셈
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "library.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
            with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
                json.dump({"수집일": "2026-12-23", "상태": "일부"}, f)
            m = A.recount(out=d, log=lambda *a: None)
            with open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig", newline="") as f:
                got = {(r["시군구"], r["항목"].replace(" 갖춘 도서관 수", "")): r["값"] for r in csv.DictReader(f)}
        self.assertEqual([got["부평구", k] for k in ("도서관 수", "기구표 받은 도서관 수", "승강기", "점자블록")], ["1", "0", "", ""])
        self.assertEqual([got["부천시", k] for k in ("도서관 수", "기구표 받은 도서관 수", "승강기", "주출입구(문)", "주출입구 높이차이 제거", "유도 및 안내설비", "점자블록")], ["3", "2", "1", "2", "1", "1", ""])
        self.assertEqual([got["김포시", k] for k in ("기구표 받은 도서관 수", "승강기", "주출입구(문)")], ["1", "0", "1"])     # 받은 곳의 0 은 진짜 0
        self.assertEqual((m["기구표를 하나도 못 받은 시군구"], m["기구표를 일부만 받은 시군구"], m["세지 않은 기구 이름"], m["상태"]), (1, 1, ["새 기구"], "일부"))

    def test_probe_when_list_fails(self):
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, key="K7", get=lambda u, timeout=60: "<OpenAPI_ServiceResponse><returnAuthMsg>NO_OPENAPI_SERVICE_ERROR</returnAuthMsg></OpenAPI_ServiceResponse>",
                      today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0)
            self.assertEqual(m["상태"], "목록 기능 확인 필요")
            self.assertIn("NO_OPENAPI", m["목록 응답 앞부분"])


if __name__ == "__main__":
    unittest.main()
