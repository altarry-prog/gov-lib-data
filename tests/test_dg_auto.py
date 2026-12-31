import json, os, sys, tempfile, unittest, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import dg_auto  # noqa: E402
D = dg_auto

SPEC = {"pk": "1", "상태": "성공",
        "기능": [{"주소": "http://apis.data.go.kr/B1/svc/getList", "기능": "목록",
                  "요청": [{"이름": "serviceKey", "구분": "필수"}, {"이름": "pageNo", "구분": "필수"}, {"이름": "numOfRows", "구분": "필수"},
                           {"이름": "resultType", "구분": "옵션"}]},
                 {"주소": "https://apis.data.go.kr/B1/svc/getDetail", "기능": "상세",
                  "요청": [{"이름": "serviceKey", "구분": "필수"}, {"이름": "itemId", "구분": "필수"}]}],
        "명세": [{"주소": "apis.data.go.kr/B1/svc", "경로": [{"경로": "/getList", "방식": "GET"}, {"경로": "/getStat", "방식": "GET", "요청": []}]}]}


class TestDgAuto(unittest.TestCase):
    def test_operations_dedupe(self):
        ops = dg_auto.operations(SPEC)
        self.assertEqual([o["url"] for o in ops], ["https://apis.data.go.kr/B1/svc/getList", "https://apis.data.go.kr/B1/svc/getDetail",
                                                  "https://apis.data.go.kr/B1/svc/getStat"])

    def test_plan_paging_and_need(self):
        ops = dg_auto.operations(SPEC)
        setup, need = dg_auto.plan(ops[0])
        self.assertEqual(setup["page"][:2], ("pageNo", "numOfRows"))
        self.assertEqual(setup["params"], {"resultType": "json"})
        self.assertEqual(need, [])
        _, need = dg_auto.plan(ops[1])
        self.assertEqual(need, ["itemId"])

    def test_run_saves_and_skips_need(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "specs"))
            json.dump(SPEC, open(os.path.join(d, "specs", "1.json"), "w"))
            json.dump({"목록": [{"pk": "1", "이름": "시험 API"}, {"pk": "2", "이름": "명세 없음"}]}, open(os.path.join(d, "cat.json"), "w"))
            def get(url):
                if "pageNo=1&" in url or url.endswith("pageNo=1"):
                    return json.dumps({"response": {"body": {"items": {"item": [{"signguNm": "부천시", "ctprvnNm": "경기도", "nm": "가", "telno": "000"}]}, "totalCount": 1}}})
                return json.dumps({"response": {"body": {"items": {"item": []}, "totalCount": 1}}})
            os.environ["DATA_GO_KR_KEY"] = "TESTKEY123"
            try:
                s = dg_auto.run(out=os.path.join(d, "out"), specs=os.path.join(d, "specs"), cat=os.path.join(d, "cat.json"),
                                get=get, log=lambda *a: None, today=dt.date(2026, 11, 30))
            finally:
                del os.environ["DATA_GO_KR_KEY"]
            st = json.load(open(os.path.join(d, "out", "_state.json")))
            self.assertEqual(st["2"]["상태"], "명세 없음")
            self.assertEqual(st["1-2-getDetail"]["상태"], "조건 필요")
            self.assertEqual(st["1-1-getList"]["상태"], "성공")
            self.assertFalse(s["남음"])
            saved = open(os.path.join(d, "out", "1-1-getList", "list.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("000", saved)            # 전화 칸 빠짐
            self.assertNotIn("TESTKEY123", json.dumps(st, ensure_ascii=False))
            for root, _, files in os.walk(os.path.join(d, "out")):
                for fn in files:
                    self.assertNotIn("TESTKEY123", open(os.path.join(root, fn), encoding="utf-8-sig").read())


class PageCap(unittest.TestCase):
    """2026-12-30: 50쪽 한도에서 잘린 큰 API 는 catalog 의 '쪽 한도'만큼, 다 받은 뒤에는 '다시 받는 날'까지 쉰다"""
    SP = {"pk": "1", "기능": [{"주소": "https://apis.data.go.kr/B1/svc/getList", "요청": [{"이름": n, "구분": "필수"} for n in ("serviceKey", "pageNo", "numOfRows")]}]}

    def go(self, d, item, day, total=60, broken=0, **kw):
        os.makedirs(os.path.join(d, "specs"), exist_ok=True)
        with open(os.path.join(d, "specs", "1.json"), "w") as f:
            json.dump(self.SP, f)
        with open(os.path.join(d, "cat.json"), "w") as f:
            json.dump({"목록": [{"pk": "1", "이름": "책", **item}]}, f)
        asked = []

        def get(url):
            n = int(url.split("pageNo=")[1].split("&")[0])
            asked.append(n)
            if n == broken:
                raise OSError("timed out")
            # 쪽마다 1,000줄을 다 채우는 XML 원천(전체 건수가 기본 한도 50,000을 넘으면 스스로 늘리지 않는다)
            body = "".join(f"<item><t>{n}-{i}</t><y>2024</y></item>" for i in range(1000)) if n <= total else ""
            return f"<response><body><items>{body}</items><totalCount>{total * 1000}</totalCount></body></response>"
        slept, D.ca.time.sleep = D.ca.time.sleep, lambda *_: None
        os.environ["DATA_GO_KR_KEY"] = "K"
        try:
            D.run(out=os.path.join(d, "out"), specs=os.path.join(d, "specs"), cat=os.path.join(d, "cat.json"), get=get, log=lambda *a: None,
                  today=day, licenses=os.path.join(d, "none"), retry={}, **kw)
        finally:
            D.ca.time.sleep = slept
            del os.environ["DATA_GO_KR_KEY"]
        with open(os.path.join(d, "out", "_state.json")) as f:
            return asked, json.load(f)["1-1-getList"]

    def test_cap_and_rest(self):
        day = dt.date(2026, 12, 30)
        with tempfile.TemporaryDirectory() as d:
            asked, st = self.go(d, {}, day)
            self.assertEqual((len(asked), st["상태"], st["건수"]), (50, "일부", 50000))
            big = {"쪽 한도": 100, "다시 받는 날": 180}
            asked, st = self.go(d, big, day, max_pages=2)         # 시험용으로 줄인 한도는 그대로 듣는다
            self.assertEqual(len(asked), 2)
            asked, st = self.go(d, big, day, broken=55)           # 중간에 끊겨도 받은 것까지 남기고 끝난다
            self.assertEqual((st["상태"], st["건수"]), ("일부", 54000))
            asked, st = self.go(d, big, day)
            self.assertEqual((st["상태"], st["건수"]), ("성공", 60000))
            self.assertEqual(self.go(d, big, day + dt.timedelta(days=179))[0], [])
            self.assertTrue(self.go(d, big, day + dt.timedelta(days=180))[0])

    def test_capped_rests(self):
        """2027-01-01: 한도까지 받은 '일부'를 6시간마다 다시 받지 않는다. 끊긴 것, 한도를 늘린 것은 바로 다시"""
        day = dt.date(2027, 1, 1)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.go(d, {}, day)[1]["상태"], "일부")
            self.assertEqual(self.go(d, {}, day + dt.timedelta(days=29))[0], [])
            self.assertEqual(len(self.go(d, {}, day + dt.timedelta(days=30), broken=26)[0]), 26)
            self.assertEqual(len(self.go(d, {}, day + dt.timedelta(days=30))[0]), 50)        # 끊긴 것은 바로 다시
            self.assertEqual(self.go(d, {"쪽 한도": 100}, day + dt.timedelta(days=30))[1]["상태"], "성공")   # 한도를 늘리면 바로 다시
        self.assertFalse(D.capped("페이지 한도 50쪽 도달 / 건너뛴 쪽 3", 50))
        self.assertFalse(D.capped("3쪽에서 시간 한도로 멈춤", 50))

    def test_catalog_values(self):
        got = {x["pk"]: (x.get("쪽 한도"), x.get("다시 받는 날")) for x in D.load_catalog() if x.get("쪽 한도")}
        self.assertEqual(got, {"15133276": (200, 180), "15127680": (100, None)})


class Causes(unittest.TestCase):
    def test_cause(self):
        self.assertEqual(D.cause('빈 응답: {"errMsg": "HTTP_ERROR"}'), "원천 서버 오류")
        self.assertEqual(D.cause("1쪽에서 끊김: <urlopen error timed out>"), "원천 서버 오류")
        self.assertEqual(D.cause('빈 응답: {"resultMsg":"SIGNUP_REQUIRED"}'), "권한·신청")
        self.assertEqual(D.cause('빈 응답: {"resultMsg" : "INVALID_REQUEST_PARAMETER_ERROR"}'), "요청 변수")

    def test_failed_waits_then_retries(self):
        today = D.dt.date(2026, 12, 10)
        self.assertTrue(D.fresh({"상태": "실패", "수집일": "2026-12-09"}, today))
        self.assertFalse(D.fresh({"상태": "실패", "수집일": "2026-12-01"}, today))
        self.assertFalse(D.fresh({"상태": "일부", "수집일": "2026-12-09"}, today))

    def test_summary_splits_covered_and_excluded(self):
        import tempfile, json, os
        state = {"1-1-a": {"상태": "실패", "비고": "timed out"}, "1-2-b": {"상태": "성공"},
                 "2-1-a": {"상태": "실패", "비고": "HTTP_ERROR"}}
        with tempfile.TemporaryDirectory() as d:
            s = D.summarize(state, [], d, D.dt.date(2026, 12, 1), False)
        self.assertEqual(s["실패 원인"], {"다른 기능으로 받음": 1, "원천 서버 오류": 1})
        self.assertEqual(s["못 받은 기능"], ["2-1-a 원천 서버 오류"])

    def test_excluded_item_not_called(self):
        import tempfile, json, os
        with tempfile.TemporaryDirectory() as d:
            cat = os.path.join(d, "c.json")
            json.dump({"목록": [{"pk": "9", "이름": "x", "제외": "무관"}]}, open(cat, "w"))
            calls = []
            s = D.run(out=d, specs=d, cat=cat, get=lambda *a, **k: calls.append(a), log=lambda *a: None)
            self.assertEqual(calls, [])
            self.assertEqual(s["기능별 상태"], {"제외": 1})


class UnreachedRunner(unittest.TestCase):
    """2026-12-30: 포털에 안 닿는 실행기에 걸린 조각이 받아 둔 기능 28개를 '실패'로 적고 100분을 썼다"""
    PKS = ["1", "2", "3", "4", "5"]

    def go(self, d, get, prev=None, day=30):
        import urllib.error  # noqa: F401
        from unittest import mock
        os.makedirs(os.path.join(d, "specs"), exist_ok=True)
        os.makedirs(os.path.join(d, "out"), exist_ok=True)
        for pk in self.PKS:
            sp = {"pk": pk, "기능": [{"주소": f"https://apis.data.go.kr/B{pk}/svc/getList", "요청": [{"이름": n, "구분": "필수"} for n in ("serviceKey", "pageNo", "numOfRows")]}]}
            json.dump(sp, open(os.path.join(d, "specs", f"{pk}.json"), "w"))
        json.dump({"목록": [{"pk": pk} for pk in self.PKS]}, open(os.path.join(d, "cat.json"), "w"))
        if prev is not None:
            json.dump(prev, open(os.path.join(d, "out", "_state.json"), "w"))
        logs = []
        with mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": "K"}), mock.patch("time.sleep"):
            s = D.run(out=os.path.join(d, "out"), specs=os.path.join(d, "specs"), cat=os.path.join(d, "cat.json"), get=get,
                      log=lambda *a: logs.append(" ".join(map(str, a))), today=dt.date(2026, 12, day), licenses="", retry={})
        return s, json.load(open(os.path.join(d, "out", "_state.json"))), "\n".join(logs)

    @staticmethod
    def dead(url):
        import urllib.error
        raise urllib.error.URLError("timed out")

    @staticmethod
    def good(url):
        return json.dumps({"response": {"body": {"items": {"item": [{"nm": "가"}]}, "totalCount": 1}}})

    def old(self, state="성공"):
        return {f"{pk}-1-getList": {"상태": state, "건수": 7, "수집일": "2026-11-20", "이름": pk, "비고": ""} for pk in self.PKS}

    def test_stops_and_keeps_earlier_state(self):
        with tempfile.TemporaryDirectory() as d:
            asked = set()

            def get(url):
                asked.add(url.split("/")[3])
                self.dead(url)
            s, st, log = self.go(d, get, self.old())
            self.assertEqual(asked, {"B1", "B2", "B3"})   # 나머지는 묻지 않는다
            self.assertEqual({v["상태"] for v in st.values()}, {"성공"})
            self.assertEqual((st["1-1-getList"]["수집일"], st["1-1-getList"]["건수"]), ("2026-11-20", 7))
            self.assertIn("포털에 안 닿음", log)
            self.assertFalse(s["남음"])                    # 끝없이 이어 달리지 않는다
            _, st, _ = self.go(d, self.good, day=31)       # 다음 실행이 닿으면 모두 받고 표시도 지워진다
            self.assertEqual({(v["상태"], v.get("안 닿음")) for v in st.values()}, {("성공", None)})

    def test_dead_apis_do_not_block_forever(self):
        with tempfile.TemporaryDirectory() as d:
            def get(url):
                return self.good(url) if url.split("/")[3] in ("B4", "B5") else self.dead(url)
            prev = self.old()
            for day in range(26, 31):
                _, st, _ = self.go(d, get, prev, day)
                prev = None
            self.assertEqual([st[f"{pk}-1-getList"]["상태"] for pk in self.PKS], ["실패"] * 3 + ["성공"] * 2)

    def test_reached_once_records_failures(self):
        with tempfile.TemporaryDirectory() as d:
            def get(url):
                return self.good(url) if "/B1/" in url else self.dead(url)
            _, st, log = self.go(d, get, self.old())
            self.assertEqual([st[f"{pk}-1-getList"]["상태"] for pk in self.PKS], ["성공"] + ["실패"] * 4)
            self.assertNotIn("포털에 안 닿음", log)


class Shards(unittest.TestCase):
    def test_two_shards_then_merge(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "specs"))
            for pk in ("1", "2", "3"):
                json.dump(dict(SPEC, pk=pk), open(os.path.join(d, "specs", f"{pk}.json"), "w"))
            json.dump({"목록": [{"pk": "1"}, {"pk": "2"}, {"pk": "3"}]}, open(os.path.join(d, "cat.json"), "w"))
            def get(url):
                return json.dumps({"response": {"body": {"items": {"item": [{"signguNm": "부천시", "ctprvnNm": "경기도", "nm": "가"}]}, "totalCount": 1}}})
            out = os.path.join(d, "out")
            os.environ["DATA_GO_KR_KEY"] = "K"
            try:
                kw = dict(out=out, specs=os.path.join(d, "specs"), cat=os.path.join(d, "cat.json"), get=get, log=lambda *a: None, today=dt.date(2026, 12, 2))
                a = D.run(shard=(0, 2), **kw)
                b = D.run(shard=(1, 2), **kw)
            finally:
                del os.environ["DATA_GO_KR_KEY"]
            self.assertEqual((a["맡은 API"], b["맡은 API"]), (2, 1))
            s0 = json.load(open(os.path.join(out, "_state.shard0.json")))
            s1 = json.load(open(os.path.join(out, "_state.shard1.json")))
            self.assertEqual({k.split("-")[0] for k in s0}, {"1", "3"})   # 자기 몫만
            self.assertEqual({k.split("-")[0] for k in s1}, {"2"})
            self.assertFalse(os.path.exists(os.path.join(out, "_state.json")))
            summ = D.merge(out=out, cat=os.path.join(d, "cat.json"), today=dt.date(2026, 12, 2))
            st = json.load(open(os.path.join(out, "_state.json")))
            self.assertEqual({k.split("-")[0] for k in st}, {"1", "2", "3"})
            self.assertFalse([f for f in os.listdir(out) if f.startswith("_state.shard")])
            self.assertEqual(summ["대상 API"], 3)


if __name__ == "__main__":
    unittest.main()


class TCandidates(unittest.TestCase):
    def test_uses_leaf_candidates_when_spec_empty(self):
        spec = {"주소 후보": ["https://apis.data.go.kr/6300000/eventDataService", "https://apis.data.go.kr/6300000/eventDataService/eventDataListJson"],
                "기능": [], "명세": []}
        self.assertEqual([o["url"] for o in dg_auto.operations(spec)], ["https://apis.data.go.kr/6300000/eventDataService/eventDataListJson"])


class TestDgAutoYearsAndEnvelope(unittest.TestCase):
    """2026-12-03: 필수 연도 변수 빌려오기·연도별 받기, 머리·몸통만 온 응답을 자료로 세지 않기."""
    SPEC2 = {"pk": "9", "상태": "성공",
             "기능": [{"주소": "http://openapi.tour.go.kr/openapi/service/Svc/getStat", "기능": "통계",
                       "요청": [{"이름": "serviceKey", "구분": "필수"}, {"이름": "pageNo", "구분": "옵션"}, {"이름": "numOfRows", "구분": "옵션"},
                                {"이름": "YY", "구분": "필수"}]}],
             "명세": [{"주소": "apis.data.go.kr/B9/Svc", "경로": [{"경로": "/getStat", "방식": "GET", "요청": []}]}]}

    def test_borrow_required_from_same_tail(self):
        ops = D.operations(self.SPEC2)
        api = [o for o in ops if o["url"].startswith("https://apis.data.go.kr")][0]
        _, need = D.plan(api)
        self.assertEqual(need, ["YY"])

    def test_years_loop_and_envelope(self):
        env = json.dumps({"response": {"header": {"resultCode": "0000", "resultMsg": "OK"},
                                       "body": {"items": "", "numOfRows": 1000, "pageNo": 1, "totalCount": 0}}})
        def get(url):
            if "YY=2025" in url and "pageNo=1" in url:
                return json.dumps({"response": {"body": {"items": {"item": [{"ctprvnNm": "경기도", "cnt": 3}]}, "totalCount": 1}}})
            return env
        os.environ["DATA_GO_KR_KEY"] = "TESTKEY123"
        job = {"id": "9-1-getStat", "name": "t", "kind": "facility", "key": "DATA_GO_KR_KEY",
               "url": "https://apis.data.go.kr/B9/Svc/getStat", "params": {}, "page": ("pageNo", "numOfRows", 1000),
               "keyparam": "serviceKey", "max_pages": 5, "grow": True, "src": "x"}
        r = D.run_years(job, "YY", dt.date(2026, 12, 3), get=get, log=lambda *a: None, back=2)
        self.assertEqual(r["상태"], "성공")
        self.assertEqual(len(r["rows"]), 1)
        self.assertEqual(r["rows"][0]["기준연도"], "2025")
        # 연도 없이 부르면 머리·몸통만 오므로 자료 0건(실패)이어야 한다
        import culture_api as ca
        r2 = ca.run_job(dict(job, params={"YY": "2020"}), get=get, log=lambda *a: None)
        self.assertEqual(r2["rows"], [])


class TLicense(unittest.TestCase):
    def test_type4_folder_purged_and_license_written(self):
        import tempfile, json as _j, os as _o
        import dg_auto as D
        with tempfile.TemporaryDirectory() as d:
            for name, lic in (("15094303-1-x", "공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제 4유형)"), ("15000001-1-y", "이용허락범위 제한 없음")):
                _o.makedirs(_o.path.join(d, name))
                _j.dump({"자료": name}, open(_o.path.join(d, name, "meta.json"), "w", encoding="utf-8"))
                open(_o.path.join(d, name, "list.csv"), "w").write("a\n")
            self.assertTrue(D.apply_license(_o.path.join(d, "15094303-1-x"), "공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제 4유형)"))
            self.assertFalse(D.apply_license(_o.path.join(d, "15000001-1-y"), "이용허락범위 제한 없음"))
            self.assertFalse(_o.path.exists(_o.path.join(d, "15094303-1-x", "list.csv")))
            self.assertTrue(_o.path.exists(_o.path.join(d, "15000001-1-y", "list.csv")))
            m = _j.load(open(_o.path.join(d, "15000001-1-y", "meta.json"), encoding="utf-8"))
            self.assertIn("제한 없음", m["이용조건"])


class TFixed(unittest.TestCase):
    def test_fixed_param_and_bsnsyear(self):
        import dg_auto as D
        self.assertTrue(D.YEARP.fullmatch("bsnsyear"))
        op = {"url": "https://x/y/T_OPD", "name": "T", "req": [{"이름": "bsnsyear", "구분": "필수"}, {"이름": "jrsd_nm", "구분": "필수"}]}
        setup, need = D.plan(op)
        self.assertEqual(sorted(need), ["bsnsyear", "jrsd_nm"])


class TMobileAndErrorEnvelope(unittest.TestCase):
    """2026-12-18: 관광공사 기능이 MobileOS 없이 불려 오류 봉투 50줄을 '일부'로 저장하던 것."""
    KTO = {"pk": "9", "상태": "성공", "명세": [{"주소": "apis.data.go.kr/B551011/TarRlteTarService1", "경로": [{"경로": "/areaBasedList1", "방식": "GET", "요청": []}]}]}

    def test_plan_fills_mobile_for_kto(self):
        op = dg_auto.operations(self.KTO)[0]
        setup, need = dg_auto.plan(op)
        self.assertEqual(setup["params"].get("MobileOS"), "ETC")
        self.assertEqual(setup["params"].get("MobileApp"), "govlibdata")
        self.assertEqual(need, [])
        other, _ = dg_auto.plan(dg_auto.operations(SPEC)[0])
        self.assertNotIn("MobileOS", other["params"])       # 다른 기관 주소엔 넣지 않음

    def test_plan_named_mobile_not_required_anymore(self):
        op = {"url": "https://gwapi.visitkorea.or.kr/x/y", "req": [{"이름": "MobileOS", "구분": "필수"}, {"이름": "MobileApp", "구분": "필수"},
                                                                    {"이름": "baseYm", "구분": "필수"}]}
        setup, need = dg_auto.plan(op)
        self.assertEqual(need, ["baseYm"])

    def test_error_only(self):
        env = [{"responseTime": "t", "resultCode": "11", "resultMsg": "NO_MANDATORY_REQUEST_PARAMETERS_ERROR1(MobileOS)"}] * 3
        self.assertIn("MobileOS", dg_auto.error_only(env))
        self.assertIsNone(dg_auto.error_only([{"resultCode": "00", "title": "가"}]))
        self.assertIsNone(dg_auto.error_only([]))
        self.assertEqual(dg_auto.cause(dg_auto.error_only(env)), "요청 변수")

    def test_run_marks_envelope_failed_and_drops_old_junk(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "specs"))
            json.dump(self.KTO, open(os.path.join(d, "specs", "9.json"), "w"))
            json.dump({"목록": [{"pk": "9", "이름": "관광"}]}, open(os.path.join(d, "cat.json"), "w"))
            junk = os.path.join(d, "out", "9-1-areaBasedList1")
            os.makedirs(junk)
            open(os.path.join(junk, "list.csv"), "w", encoding="utf-8-sig").write("responseTime,resultCode,resultMsg\nt,11,ERR\n")
            real = os.path.join(d, "out", "8-1-real")
            os.makedirs(real)
            open(os.path.join(real, "list.csv"), "w", encoding="utf-8-sig").write("이름,시도\n가,경기\n")
            seen = []
            def get(url):
                seen.append(url)
                return json.dumps({"response": {"header": {"resultCode": "11"}, "body": {"items": {"item": [
                    {"responseTime": "t", "resultCode": "11", "resultMsg": "NO_MANDATORY_REQUEST_PARAMETERS_ERROR1(baseYm)"}]}}}})
            os.environ["DATA_GO_KR_KEY"] = "TESTKEY123"
            try:
                dg_auto.run(out=os.path.join(d, "out"), specs=os.path.join(d, "specs"), cat=os.path.join(d, "cat.json"),
                            get=get, log=lambda *a: None, today=dt.date(2026, 12, 18), max_pages=3)
            finally:
                del os.environ["DATA_GO_KR_KEY"]
            st = json.load(open(os.path.join(d, "out", "_state.json")))
            self.assertEqual(st["9-1-areaBasedList1"]["상태"], "실패")
            self.assertEqual(st["9-1-areaBasedList1"]["원인"], "요청 변수")
            self.assertFalse(os.path.exists(junk))
            self.assertTrue(os.path.exists(real))
            self.assertTrue(seen and all("MobileOS=ETC" in u for u in seen))

    def test_need_branch_drops_old_junk(self):
        """2026-12-19: '조건 필요'로 남는 기능의 옛 오류 봉투 폴더도 지운다(부르지 않아도)."""
        spec = {"pk": "7", "상태": "성공", "명세": [{"주소": "apis.data.go.kr/B551011/AreaTarService1", "경로": [
            {"경로": "/areaTarExpDsList", "방식": "GET", "요청": [{"이름": "baseYm", "구분": "필수"}, {"이름": "areaCd", "구분": "필수"}]}]}]}
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "specs"))
            json.dump(spec, open(os.path.join(d, "specs", "7.json"), "w"))
            json.dump({"목록": [{"pk": "7", "이름": "관광"}]}, open(os.path.join(d, "cat.json"), "w"))
            junk = os.path.join(d, "out", "7-1-areaTarExpDsList")
            os.makedirs(junk)
            open(os.path.join(junk, "list.csv"), "w", encoding="utf-8-sig").write("responseTime,resultCode,resultMsg\nt,11,ERR\n")
            seen = []
            os.environ["DATA_GO_KR_KEY"] = "TESTKEY123"
            try:
                dg_auto.run(out=os.path.join(d, "out"), specs=os.path.join(d, "specs"), cat=os.path.join(d, "cat.json"),
                            get=lambda u: seen.append(u) or "{}", log=lambda *a: None, today=dt.date(2026, 12, 19), max_pages=3)
            finally:
                del os.environ["DATA_GO_KR_KEY"]
            st = json.load(open(os.path.join(d, "out", "_state.json")))
            self.assertEqual(st["7-1-areaTarExpDsList"]["상태"], "조건 필요")
            self.assertFalse(os.path.exists(junk))
            self.assertEqual(seen, [])
