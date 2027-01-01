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
            with open(os.path.join(d, "_tried.json"), encoding="utf-8") as f:
                self.assertFalse(any(v.get("날짜") for v in json.load(f).values()))      # 키 오류로 90일 미루지 않는다(차례만 뒤로)
            self.assertFalse(m["이어서 할까"])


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


class TAuth(unittest.TestCase):
    """2027-01-01: SGIS 인증이 시간 초과면 쉬었다 다시 묻고, 그래도 안 닿으면 세 번까지만 다음 실행을 부른다."""
    def go(self, d, down):
        n, notes = [0], []

        def g(u, timeout=60):
            if "authentication" in u:
                n[0] += 1
                if n[0] <= down:
                    raise OSError("timed out")
            return get(u)
        m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g, today=dt.date(2027, 1, 1), log=lambda *a: notes.append(" ".join(map(str, a))), wait=0, targets=T[:1])
        return m, n[0], " ".join(notes)

    def test_waits_and_asks_again(self):
        with tempfile.TemporaryDirectory() as d:
            m, n, notes = self.go(d, 4)
            self.assertEqual((m["붙임"], n, m["이어서 안 닿은 번"]), (1, 5, 0))
            self.assertNotIn("안 닿음", notes)

    def test_unreached_calls_next_run_only_three_times(self):
        with tempfile.TemporaryDirectory() as d:
            seen = []
            for _ in range(5):
                m, n, notes = self.go(d, 99)
                seen.append((m["이어서 안 닿은 번"], m["이어서 할까"]))
                self.assertIn("::warning::SGIS 에 이 실행기에서는 안 닿음", notes)
                self.assertEqual(n, 9)
            self.assertEqual(seen, [(1, True), (2, True), (3, True), (4, False), (5, False)])
            m, _, _ = self.go(d, 0)
            self.assertEqual((m["붙임"], m["이어서 안 닿은 번"], m["이어서 할까"]), (1, 0, False))

    def test_bad_key_is_not_unreached(self):
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=lambda u, timeout=60: json.dumps({"errCd": -401, "errMsg": "키 S2"}), today=dt.date(2027, 1, 1), log=lambda *a: None, wait=0, targets=T[:1])
            self.assertFalse(m["이어서 할까"])
            self.assertIn("-401", m["실패"][0]); self.assertNotIn("S2", m["실패"][0])


class TEmptyAnswer(unittest.TestCase):
    """2027-01-01: 건축물대장이 빈 글을 주면 다시 묻고, 끝내 못 들은 관은 못 찾은 것으로 적지 않고 차례만 뒤로 보낸다."""
    def go(self, d, empty, targets):
        n, asked = [0], []

        def g(u, timeout=60):
            if "authentication" in u:
                return json.dumps({"result": {"accessToken": "TOK9"}})
            if "geocode" in u:
                asked.append("둘" if "%EB%91%98" in u else "하나")
                return json.dumps(GEO)
            n[0] += 1
            return "" if n[0] <= empty else json.dumps(BLD)
        m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g, today=dt.date(2027, 1, 1), log=lambda *a: None, wait=0, targets=targets)
        with open(os.path.join(d, "_tried.json"), encoding="utf-8") as f:
            return m, json.load(f), asked

    def test_empty_answer_is_asked_again(self):
        with tempfile.TemporaryDirectory() as d:
            m, tried, _ = self.go(d, 2, T[:1])
            self.assertEqual((m["붙임"], tried), (1, {}))

    def test_error_goes_last_not_resting(self):
        two = [{**T[0], "연결id": "A", "주소": "경기도 부천시 하나로 1"}, {**T[0], "연결id": "B", "주소": "경기도 부천시 둘로 2"}]
        with tempfile.TemporaryDirectory() as d:
            m, tried, _ = self.go(d, 99, two[:1])
            self.assertEqual(tried, {"A": {"오류 날": "2027-01-01"}})
            self.assertEqual((m["붙임"], m["아직 안 물은 관"], m["못 찾아 쉬는 관"]), (0, 1, 0))
            m, tried, asked = self.go(d, 0, two)
            self.assertEqual((asked, m["붙임"], tried), (["둘", "하나"], 2, {}))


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


class TRoad(unittest.TestCase):
    """2027-01-01: 지번이 빈 답을 주면 법정동의 표제부를 넘기며 도로명으로 찾고, 못 찾은 관은 미룬다."""
    GEO = {"result": {"resultdata": [{"leg_cd": "1120011400", "jibun_main_no": "7", "jibun_sub_no": ""}]}}

    def go(self, d, targets, day=1, total=101, broken=False, **more):
        asked = []

        def g(u, timeout=60):
            if "authentication" in u:
                return json.dumps({"result": {"accessToken": "TOK9"}})
            if "geocode" in u:
                return json.dumps(self.GEO)
            asked.append(u)
            if "bun=" in u:
                return json.dumps({"response": {"header": {"resultCode": "00"}, "body": {"items": "", "totalCount": 0}}})
            page = int(re.search(r"pageNo=(\d+)", u).group(1))
            if broken and page == 2:
                raise OSError("끊김")
            far = [{"newPlatPlc": f"서울특별시 성동구 고산자로 {i}", "totArea": "50", "useAprDay": "19900101"} for i in range(1, 101)]
            near = [{"newPlatPlc": "서울특별시 성동구 고산자로10길 9 (행당동)", "bldNm": "가람도서관", "totArea": "3000", "useAprDay": "19990503", "mainPurpsCdNm": "교육연구시설"}]
            return json.dumps({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": total, "items": {"item": {1: far, 2: near}.get(page, [])}}}})
        m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g, today=dt.date(2027, 1, day), log=lambda *a: None, wait=0, targets=targets, **more)
        with open(os.path.join(d, "library_building.csv"), encoding="utf-8-sig") as f:
            return m, {r["연결id"]: r for r in csv.DictReader(f)}, asked

    def lib(self, i, addr):
        return {"연결id": i, "시도": "서울", "시군구": "성동구", "이름": "가람도서관", "주소": addr}

    def test_road_of(self):
        self.assertEqual(B.road_of("서울특별시 성동구 고산자로10길 9 (행당동)"), ("고산자로10길", "9", "0"))
        self.assertEqual(B.road_of("강원특별자치도 삼척시 진주로 48-41 (당저동)"), ("진주로", "48", "41"))
        self.assertEqual(B.road_of("강원도 속초시 번영로 82 (금호동), 속초교육문화관"), ("번영로", "82", "0"))
        self.assertIsNone(B.road_of("경기도 부천시 상동 534"))
        self.assertIsNone(B.road_of(None))

    def test_found_on_second_page_and_remembered(self):
        with tempfile.TemporaryDirectory() as d:
            m, rows, asked = self.go(d, [self.lib("L1", "서울 성동구 고산자로10길 9"), self.lib("L2", "서울 성동구 고산자로 7")])
            self.assertEqual((rows["L1"]["사용승인연도"], rows["L1"]["건물 고른 방법"]), ("1999", "건물 이름(도로명으로 찾음)"))
            self.assertEqual(rows["L2"]["사용승인연도"], "1990")
            self.assertEqual(sum("bun=" not in u for u in asked), 2)          # 같은 법정동은 다시 넘기지 않는다
            self.assertEqual((m["상태"], m["아직 안 물은 관"], m["이어서 할까"]), ("성공", 0, False))
            for f in os.listdir(d):
                with open(os.path.join(d, f), encoding="utf-8-sig") as h:
                    self.assertNotIn("고산자로", h.read(), f)                     # 주소는 남기지 않는다

    def test_missing_rests_and_untried_goes_first(self):
        with tempfile.TemporaryDirectory() as d:
            lost = self.lib("L1", "서울 성동구 없는길 3")
            m, rows, _ = self.go(d, [lost])
            self.assertEqual((rows, m["건물 못 찾음"]), ({}, 1))
            m, rows, asked = self.go(d, [lost, self.lib("L2", "서울 성동구 고산자로 7")], day=2)
            self.assertEqual((list(rows), m["못 찾아 쉬는 관"], m["이번에 물은 관"]), (["L2"], 1, 1))
            self.assertEqual(json.load(open(os.path.join(d, "_tried.json"), encoding="utf-8")), {"L1": {"날짜": "2027-01-01", "까닭": "건축물대장에서 못 찾음"}})

    def test_budget_and_network_error(self):
        """물음 한도가 차거나 망 오류가 나도 끝까지 가고, 그 관을 못 찾은 것으로 적지 않는다."""
        two = [self.lib("L1", "서울 성동구 고산자로10길 9"), self.lib("L2", "서울 성동구 고산자로 7")]
        with tempfile.TemporaryDirectory() as d:
            m, rows, _ = self.go(d, two, scan=1)
            self.assertEqual((list(rows), m["상태"], m["아직 안 물은 관"], m["이어서 할까"]), (["L2"], "일부", 1, True))
        with tempfile.TemporaryDirectory() as d:
            m, rows, _ = self.go(d, two, broken=True)
            self.assertEqual((list(rows), m["아직 안 물은 관"]), (["L2"], 1))
            m, _, _ = self.go(d, two[:1], broken=True)                              # 나아간 것이 없으면 이어 부르지 않는다
            self.assertFalse(m["이어서 할까"])

    def test_daily_limit_stops(self):
        def g(u, timeout=60):
            if "authentication" in u:
                return json.dumps({"result": {"accessToken": "TOK9"}})
            if "geocode" in u:
                return json.dumps(self.GEO)
            return "<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>22</returnReasonCode><returnAuthMsg>LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
        with tempfile.TemporaryDirectory() as d:
            m = B.run(out=d, key="K1", skey="S1", ssecret="S2", get=g, today=dt.date(2027, 1, 1), log=lambda *a: None, wait=0, targets=[self.lib("L1", "서울 성동구 고산자로 7"), self.lib("L2", "서울 성동구 고산자로 8")])
            self.assertEqual((m["이번에 물은 관"], m["이어서 할까"], m["아직 안 물은 관"]), (1, False, 2))

    def test_address_from_statistics(self):
        import gzip
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "facility_link")); t = os.path.join(d, "표"); os.makedirs(t)
            with open(os.path.join(d, "data", "facility_link", "library_link.csv"), "w", encoding="utf-8-sig") as f:
                f.write("연결id,시도,시군구,이름,표준데이터 이름\nL1,서울,성동구,가람도서관,\n")
            with gzip.open(os.path.join(t, "2025_원자료_분석용.csv.gz"), "wt", encoding="utf-8-sig") as f:
                f.write("시군구,도서관명,주소\n성동구,가람도서관,서울 성동구 고산자로 7\n")
            self.assertEqual(B.load_targets(d, None, t)[0]["주소"], "서울 성동구 고산자로 7")
            self.assertEqual(B.load_targets(d, None, "")[0]["주소"], "")

    def test_workflow(self):
        with open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "area-stats.yml"), encoding="utf-8") as f:
            steps = re.split(r"\n      - ", f.read())
        heavy = [s for s in steps if "if: ${{ github.event.inputs" in s or "id: lib" in s]
        mine = [s for s in heavy if "id: building" in s]
        self.assertEqual(len(mine), 1)
        self.assertNotIn("!= 'building'", mine[0])
        self.assertTrue(all("!= 'building'" in s for s in heavy if s not in mine))      # only=building 이면 그 단계만
        self.assertIn("rm -rf /tmp/stat_b", mine[0])
