import datetime as dt, json, os, shutil, sys, tempfile, unittest, urllib.error, urllib.parse
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import assembly_bills as A, kobis_area as K, kosis_culture as S


def q(u):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))


class TAssembly(unittest.TestCase):
    def get(self, u):
        rows = [{"AGE": "22", "BILL_NAME": "도서관법 일부개정법률안", "COMMITTEE": "문화체육관광위원회", "PROPOSER": "홍길동의원 등 10인", "PROPOSE_DT": "2026-11-24"},
                {"AGE": "22", "BILL_NAME": "도로교통법 일부개정법률안", "COMMITTEE": "행정안전위원회", "PROPOSER": "김철수의원 등 10인"},
                {"AGE": "22", "BILL_NAME": "지역문화진흥법 일부개정법률안", "COMMITTEE": None, "PROPOSER": "이영희의원 등 12인"}]
        return json.dumps({"nzmimeepazxkubdpn": [{"head": [{"list_total_count": 3}]}, {"row": rows}]}).encode()

    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            m = A.run(out=d, key="K", get=self.get, ages=(22,), log=lambda *a: None)
            self.assertEqual(m["건수"], 2)
            body = open(os.path.join(d, "culture_bills.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("홍길동", body)          # 발의자 이름 저장 안 함
            self.assertIn("지역문화진흥법", body)


class TAssemblyDetail(unittest.TestCase):
    def get(self, u):
        if "TVBPMBILL11" in u:
            return json.dumps({"TVBPMBILL11": [{"head": [{"list_total_count": 2}]}, {"row": [
                {"AGE": "22", "BILL_NO": "2218534", "BILL_NAME": "도서관법 일부개정법률안(대안)", "PROPOSER": "문화체육관광위원장",
                 "PROPOSER_KIND": "위원장", "PROPOSE_DT": "2026-04-22", "CURR_COMMITTEE": "문화체육관광위원회"},
                {"AGE": "22", "BILL_NO": "2223419", "BILL_NAME": "조세특례제한법 일부개정법률안(대안)", "PROPOSER": "재정경제기획위원장",
                 "PROPOSER_KIND": "위원장", "PROPOSE_DT": "2026-12-01", "CURR_COMMITTEE": "재정경제기획위원회"}]}]}).encode()
        if "ALLBILL" in u:
            if "BILL_NO=2218534" not in u:
                return json.dumps({"RESULT": {"CODE": "ERROR-300", "MESSAGE": "필수 값이 누락되어 있습니다."}}).encode()
            return json.dumps({"ALLBILL": [{"head": [{"list_total_count": 1}]}, {"row": [
                {"ERACO": "제22대", "BILL_NO": "2218534", "BILL_NM": "도서관법 일부개정법률안(대안)", "PPSR_KND": "위원장",
                 "PPSR_NM": "문화체육관광위원장", "PPSL_DT": "2026-04-22", "RGS_CONF_RSLT": "원안가결", "PROM_NO": "21745"}]}]}).encode()
        if "BPMBILLSUMMARY" in u:
            if "2218534" in u:
                return json.dumps({"BPMBILLSUMMARY": [{"head": [{"list_total_count": 1}]}, {"row": [
                    {"BILL_NO": "2218534", "BILL_NAME": "도서관법 일부개정법률안(대안)", "AGE": "22",
                     "SUMMARY": "생성형 인공지능(AI)을\n활용한 자료의 납본을 제한"}]}]}).encode()
            raise OSError("끊김")
        rows = [{"AGE": "22", "BILL_NO": "2218436", "BILL_NAME": "도서관법 일부개정법률안", "COMMITTEE": "문화체육관광위원회",
                 "PROPOSER": "홍길동의원 등 10인", "PROPOSE_DT": "2026-04-20"}]
        return json.dumps({"nzmimeepazxkubdpn": [{"head": [{"list_total_count": 1}]}, {"row": rows}]}).encode()

    def test_committee_and_summary(self):
        A.time.sleep, s = (lambda x: None), A.time.sleep
        try:
            with tempfile.TemporaryDirectory() as d:
                m = A.run(out=d, key="K", get=self.get, ages=(22,), log=lambda *a: None)
                self.assertEqual(m["위원장 대안"]["건수"], 1)
                cmt = open(os.path.join(d, "committee_bills.csv"), encoding="utf-8-sig").read()
                self.assertIn("2218534", cmt)
                self.assertIn("21745", cmt)               # ALLBILL 로 공포번호 채움
                self.assertNotIn("조세특례", cmt)          # 다른 위원회 대안은 뺌
                sm = open(os.path.join(d, "summaries.csv"), encoding="utf-8-sig").read()
                self.assertIn("납본을 제한", sm)
                self.assertIn("(AI)을 활용", sm)                    # 줄바꿈 정리
                self.assertEqual(m["제안이유·주요내용"]["누적"], 1)     # 끊긴 건 건너뛰고 계속
                self.assertNotIn("홍길동", open(os.path.join(d, "culture_bills.csv"), encoding="utf-8-sig").read())
        finally:
            A.time.sleep = s


class TKobis(unittest.TestCase):
    def get(self, u):
        if "searchCodeList" in u:
            return json.dumps({"codes": [{"fullCd": "0105001", "korNm": "서울시"}]}).encode()
        x = q(u)
        return json.dumps({"boxOfficeResult": {"showRange": x["targetDt"], "weeklyBoxOfficeList": [{"rank": "1", "movieNm": "가", "audiCnt": "10"}]}}).encode()

    def test_limit_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            kw = dict(out=d, key="K", get=self.get, start=dt.date(2026, 10, 1), today=dt.date(2026, 11, 30), log=lambda *a: None)
            m = K.run(limit=5, **kw)                      # 하루 한도에서 멈춤
            self.assertEqual((m["상태"], m["멈춘 까닭"]), ("일부", "하루 호출 한도"))
            m = K.run(limit=5, **kw)                      # 같은 날은 더 부르지 않음
            self.assertEqual(m["받은 (주,지역)"], 4)
            m = K.run(limit=999, today=dt.date(2026, 11, 30), **{k: v for k, v in kw.items() if k != "today"})
            self.assertEqual(m["상태"], "성공")


class TKosisLong(unittest.TestCase):
    """2026-12-25: 월 단위 생활인구 표는 45개월까지 묻는다. 그 물음이 안 되면 10개로 내려와 끝까지 간다"""
    TBL = "DT_1YL12001E"

    def go(self, bad=(), no_span=""):
        asked = []

        def get(u, timeout=0):
            x = q(u)
            if x.get("startPrdDe"):
                asked.append((x["startPrdDe"], x["endPrdDe"]))
                if x["startPrdDe"] == no_span:
                    return json.dumps({"err": "31", "errMsg": "셀 초과"}).encode()
                return json.dumps([{"PRD_DE": x["startPrdDe"], "C1": "1", "DT": "5"}]).encode()
            if x.get("type") == "PRD":
                return json.dumps([{"PRD_SE": "월", "STRT_PRD_DE": "2024.01", "END_PRD_DE": "2026.06"}]).encode()
            if x.get("type") == "ITM":
                return json.dumps([{"OBJ_ID_SN": "1"}]).encode()
            asked.append(int(x["newEstPrdCnt"]))
            if asked[-1] in bad:
                return json.dumps({"err": "21", "errMsg": "잘못된 요청"}).encode()
            return json.dumps([{"PRD_DE": "202401", "C1": "1", "C1_NM": "연천군", "DT": "5"}] * asked[-1]).encode()
        return get, asked

    def test_asks_long_then_falls_back(self):
        spans = [("202401", "202410"), ("202411", "202508"), ("202509", "202606")]
        with mock.patch.object(S.time, "sleep"):
            for bad, no_span, want, n, whole in (((), "", [45], 45, True), ((45, 24), "", [45, 24, *spans], 3, True),
                                                 ((45, 24), "202411", [45, 24, *spans[:2], 10], 10, False)):
                get, asked = self.go(bad, no_span)
                rows, note = S.fetch_table(get, "K", "101", self.TBL)
                self.assertEqual((asked, len(rows), S.whole(note)), (want, n, whole))
        self.assertIn("202411~202508 31:셀 초과", note)      # 거절된 까닭이 비고에 남는다
        self.assertFalse(S.whole("주기 월(M), 최근 10개, 분류 2단, 2024.01~2026.06, 긴 기간 표"))   # 12-25 에 잘못 적힌 줄
        self.assertEqual(S.month_spans("2024", "2026"), [])
        get, asked = self.go()
        self.assertNotIn(S.LONG_MARK, S.fetch_table(get, "K", "101", "DT_OTHER")[1])
        self.assertEqual(asked, [10])

    @mock.patch.multiple(S, FIXED=[], REGION=[])
    def test_table_got_two_days_ago_is_asked_again_once(self):
        with tempfile.TemporaryDirectory() as d:
            word = "/".join(S.WORDS)
            S.save(os.path.join(d, "tables.csv"), [{"기관코드": "101", "표ID": t, "표이름": t, "찾은 낱말": word} for t in (self.TBL, "DT_OTHER")],
                   ["기관코드", "표ID", "표이름", "찾은 낱말"])
            S.save(os.path.join(d, "_state.csv"), [{"기관코드": "101", "표ID": t, "받은날": "2026-12-23", "줄": 10, "상태": "성공", "비고": "최근 10개"}
                                                   for t in (self.TBL, "DT_OTHER")], ["기관코드", "표ID", "받은날", "줄", "상태", "비고"])
            with open(os.path.join(d, "_found.json"), "w") as f:
                json.dump({"찾은날": "2026-12-20"}, f)
            get, asked = self.go()
            for day, n in ((25, [45]), (26, [45])):       # 이튿날에는 다시 묻지 않는다
                S.run(out=d, key="K", get=get, today=dt.date(2026, 12, day), log=lambda *a: None)
                self.assertEqual(asked, n)

    @mock.patch.multiple(S, FIXED=[], REGION=[])
    @mock.patch.object(S.time, "sleep")
    def test_short_answer_is_asked_again_once_a_day(self, _):
        with tempfile.TemporaryDirectory() as d:
            S.save(os.path.join(d, "tables.csv"), [{"기관코드": "101", "표ID": self.TBL, "표이름": "x", "찾은 낱말": "/".join(S.WORDS)}], ["기관코드", "표ID", "표이름", "찾은 낱말"])
            with open(os.path.join(d, "_found.json"), "w") as f:
                json.dump({"찾은날": "2026-12-20"}, f)
            get, asked = self.go((45, 24), "202401")
            for day, n in ((25, 1), (25, 1), (26, 2)):
                S.run(out=d, key="K", get=get, today=dt.date(2026, 12, day), log=lambda *a: None)
                self.assertEqual(asked.count(45), n)


class TKosisPicked(unittest.TestCase):
    """2026-12-25: 문화 낱말이 없는 시군구 인구 표를 골라 넣는다. 같은 이름의 지역 표는 안 섞고, 한 낱말이 망에서 막혀도 끝까지 간다"""
    def go(self, bad=()):
        asked = []

        def get(u, timeout=0):
            x = q(u)
            if "statisticsSearch" in u:
                w = x["searchNm"]
                asked.append((w, x.get("orgId")))
                if w in bad:
                    raise OSError("timed out")
                r = {"ORG_ID": "101", "TBL_ID": "R_" + w, "TBL_NM": w + "(시도/시/군/구)", "STAT_NM": "e-지방지표"}
                return json.dumps([r, {**r, "TBL_ID": "비슷한 이름", "TBL_NM": w + " 증감률(시도)"}, {**r, "TBL_ID": "다른 통계", "STAT_NM": "인구동향조사"},
                                   {**r, "ORG_ID": "619", "TBL_ID": "지역 표"}] if x.get("orgId") else []).encode()
            if x.get("type") == "PRD":
                return json.dumps([{"PRD_SE": "년", "STRT_PRD_DE": "2015", "END_PRD_DE": "2025"}]).encode()
            if x.get("type") == "ITM":
                return json.dumps([{"OBJ_ID_SN": "1"}]).encode()
            return json.dumps([{"PRD_DE": "2025", "C1_NM": "부천시", "ITM_NM": "수", "DT": "1"}]).encode()
        return get, asked

    def test_picks_only_the_indicator_and_resumes(self):
        s, S.time.sleep = S.time.sleep, lambda *_: None
        try:
            with tempfile.TemporaryDirectory() as d:
                run = lambda get, day: S.run(out=d, key="K", get=get, today=dt.date(2026, 12, day), log=lambda *a: None)  # noqa: E731
                with open(os.path.join(d, "_found.json"), "w") as f:
                    json.dump({"찾은날": "2026-12-20"}, f)
                S.save(os.path.join(d, "tables.csv"), [{"기관코드": "101", "표ID": "T1", "표이름": "문화기반시설수", "찾은 낱말": "/".join(S.WORDS)}],
                       ["기관코드", "표ID", "표이름", "통계명", "찾은 낱말"])
                get, asked = self.go(bad=("재정자주도",))
                m = run(get, 25)
                self.assertEqual((m["상태"], m["못 찾은 e-지방지표"]), ("일부", ["재정자주도"]))
                self.assertEqual(list(m["원천이 대신 준 표"]), ["재정자주도"])
                self.assertIn("timed out", m["원천이 대신 준 표"]["재정자주도"][0])
                self.assertEqual((m["통계표"], m["받은 표"]), (1 + 1 + len(S.REGION) - 1, 1 + 1 + len(S.REGION) - 1))
                self.assertTrue(os.path.exists(os.path.join(d, "tables", "117_DT_11761_N009.csv")))
                self.assertEqual({o for _, o in asked}, {"101"})
                get, asked = self.go()
                m = run(get, 26)                                      # 이튿날은 못 찾은 것만 다시
                self.assertEqual((asked, m["상태"], m["이번에 받은 표"]), ([("재정자주도", "101")], "성공", 1))
                self.assertEqual(len(m["골라 넣은 표"]), 1 + len(S.REGION))
        finally:
            S.time.sleep = s

    @mock.patch.object(S.time, "sleep")
    def test_near_names_are_kept_when_not_found(self, _):
        """이름이 달라 못 찾으면 원천이 준 이름을 남긴다. 표는 더하지 않는다"""
        a = {"ORG_ID": "101", "TBL_ID": "A", "TBL_NM": "시군구 출생", "STAT_NM": "인구동향조사"}
        got = [a, {**a, "TBL_ID": "B", "TBL_NM": "출생아 수 및 증감(시도)", "STAT_NM": "e-지방지표"}, {**a, "ORG_ID": "619"}]
        for d, want in ((got, ["B 출생아 수 및 증감(시도) [e-지방지표]", "A 시군구 출생 [인구동향조사]"]), ([got[2]], ["기관 101 표 없음(답 1줄)"])):
            near = {}
            self.assertEqual(S.find_region(lambda u, d=d, **k: json.dumps(d).encode(), "K", ["출생아수"], log=lambda *_: None, near=near), [])
            self.assertEqual(near, {"출생아수": want})

    @mock.patch.object(S.time, "sleep")
    def test_survey_named_table_is_used_only_when_no_other(self, _):
        a = {"ORG_ID": "101", "TBL_ID": "INH_1B81A01", "TBL_NM": "출생아수(시도/시/군/구)", "STAT_NM": "인구동향조사"}
        for d, want in (([a], ["INH_1B81A01"]), ([a, {**a, "TBL_ID": "E", "STAT_NM": "e-지방지표"}], ["E"])):
            got = S.find_region(lambda u, d=d, **k: json.dumps(d).encode(), "K", ["출생아수"], log=lambda *_: None)
            self.assertEqual([t["표ID"] for t in got], want)

    def test_table_name(self):
        self.assertTrue(S.is_region("유아 천명당 보육시설수", "유아 천명당 보육시설수(시도/시/군/구)", "e-지방지표"))
        self.assertTrue(S.is_region("출생아수", "출생아 수 (시도/시/군/구)", "e-지방지표"))
        self.assertFalse(S.is_region("출생아수", "출생아수", "인구동향조사"))
        # 통계명에 원래 조사 이름이 적힌 표(2026-12-31 원천이 준 이름 그대로)
        for name, title, stat in (("출생아수", "출생아수(시도/시/군/구)", "인구동향조사"), ("타지역 통근 취업자", "타지역 통근 취업자(시/군/구)", "지역별고용조사"), ("등록장애인수", "등록장애인수(시도/시/군/구)", "장애인현황"),
                                  ("국민 기초생활보장 수급자수", "국민기초생활보장 수급자수(시도)", "국민기초생활보장수급자현황"), ("지방자치단체 공무원 현원", "지방자치단체공무원 현원(시도)", "지방자치단체공무원인사통계"),
                                  ("사회적 관계망", "사회적 관계망(시도)", "사회조사"), ("다문화 혼인건수", "다문화 혼인건수(시도/시/군/구)", "인구동향조사")):
            self.assertIn(name, S.REGION)
            self.assertTrue(S.is_region(name, title, stat), title)
        for title in ("사회적 관계망 (13세 이상 인구)", "출생아수, 합계출산율, 자연증가 등", "시군구 타지역 통근 취업자", "출생아수(월)"):
            self.assertFalse(any(S.is_region(n, title, "인구동향조사") for n in S.REGION), title)


class TKosis(unittest.TestCase):
    def get(self, u):
        x = q(u)
        if "statisticsSearch" in u:
            return json.dumps([{"ORG_ID": "101", "TBL_ID": "T1", "TBL_NM": "문화기반시설수", "STAT_NM": "e-지방지표"}, {"ORG_ID": "152", "TBL_ID": "T2", "TBL_NM": "범죄 발생", "STAT_NM": "x"}]).encode()
        if x.get("tblId") == "DT_11761_N009":
            return json.dumps({"err": "30", "errMsg": "없음"}).encode()      # 골라 넣은 표가 안 받아져도 나머지는 받는다
        if x.get("type") == "PRD":
            return json.dumps([{"PRD_SE": "년", "STRT_PRD_DE": "2015", "END_PRD_DE": "2024"}]).encode()
        if x.get("type") == "ITM":
            return json.dumps([{"OBJ_ID": "ITEM"}, {"OBJ_ID": "A", "OBJ_ID_SN": "1"}, {"OBJ_ID": "B", "OBJ_ID_SN": "2"}]).encode()
        if x.get("prdSe") == "Y" and x.get("objL2") and not x.get("objL3") and x.get("newEstPrdCnt") == "3":
            return json.dumps([{"PRD_DE": "2024", "C1_NM": "부천시", "ITM_NM": "도서관수", "DT": "30"}]).encode()
        if x.get("newEstPrdCnt") == "10":
            return json.dumps({"err": "31", "errMsg": "4만건 초과"}).encode()
        return json.dumps({"err": "21", "errMsg": "잘못된 요청 변수"}).encode()

    @mock.patch.object(S, "REGION", [])
    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="K", get=self.get, today=dt.date(2026, 11, 30), log=lambda *a: None)
            self.assertEqual((m["통계표"], m["받은 표"], m["실패 표"], m["남은 표"]), (2, 1, 1, 0))
            self.assertTrue(os.path.exists(os.path.join(d, "tables", "101_T1.csv")))
            m = S.run(out=d, key="K", get=self.get, today=dt.date(2026, 12, 1), log=lambda *a: None)
            self.assertEqual(m["이번에 받은 표"], 0)      # 30일 안에는 다시 안 받음


class TKosisUnreached(unittest.TestCase):
    """2026-12-31: 안 닿는 실행기에 걸린 실행이 표마다 5분씩 기다리다 시간 한도로 취소됨"""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        for m in (mock.patch.object(S.time, "sleep"), mock.patch.multiple(S, FIXED=[], REGION=[])):
            m.start()
            self.addCleanup(m.stop)
        word = "/".join(S.WORDS)
        self.ids = ["A", "B", "C", "D"]
        S.save(self.p("tables.csv"), [{"기관코드": "1", "표ID": t, "표이름": t, "찾은 낱말": word} for t in self.ids], ["기관코드", "표ID", "표이름", "찾은 낱말"])
        S.save(self.p("_state.csv"), [{"기관코드": "1", "표ID": t, "표이름": t, "받은날": "2026-11-30", "줄": 7, "상태": "성공", "비고": "앞"} for t in self.ids], S.STATE_COLS)
        self.found("2026-12-20")
        self.asked = []

    def p(self, n):
        return os.path.join(self.d, n)

    def found(self, day):
        with open(self.p("_found.json"), "w") as f:
            json.dump({"찾은날": day}, f)

    def state(self):
        return {r["표ID"]: r for r in S.load(self.p("_state.csv"))}

    def go(self, down=(), slow=(), day=31, gone=()):
        def get(u):
            x = q(u)
            t = x.get("tblId", "찾기")
            self.asked.append(t)
            if t in down or (t in slow and "statisticsParameterData" in u):
                raise urllib.error.URLError("timed out")
            if t in gone:
                return json.dumps({"err": "30", "errMsg": "데이터가 존재하지 않습니다."}).encode()
            if x.get("type") == "PRD":
                return json.dumps([{"PRD_SE": "년"}]).encode()
            if x.get("type") == "ITM":
                return b'[{"OBJ_ID_SN": "1", "ITM_NM": "a\\b \\ c\\\\d"}]'     # 역슬래시를 그대로 보내는 표
            return json.dumps([{"PRD_DE": "2025", "DT": "1"}]).encode()
        return S.run(out=self.d, key="K", get=get, today=dt.date(2026, 12, day), log=lambda *a: None)

    def test_stops_and_keeps(self):
        m = self.go(down=("B", "C", "D"))
        self.assertEqual(self.asked.count("B"), 6)                # 두 물음(세 번씩)에서 그만둠
        self.assertNotIn("C", self.asked)
        self.assertEqual((m["이번에 받은 표"], m["받은 표"], m["실패 표"]), (1, 4, 0))
        self.assertIn("안 닿음", m["멈춘 까닭"])
        self.assertEqual((self.state()["A"]["받은날"], self.state()["B"]["받은날"]), ("2026-12-31", "2026-11-30"))

    def test_slow_table_does_not_stop_the_rest(self):
        m = self.go(slow=("A", "B", "C"), day=28)
        self.assertEqual(m["이번에 받은 표"], 0)                    # 아직 30일 안
        self.found("2026-12-31")
        m = self.go(slow=("A", "B", "C"))
        self.assertEqual((m["이번에 받은 표"], m["받은 표"], m["멈춘 까닭"]), (1, 4, ""))
        self.assertEqual((self.state()["A"]["상태"], self.state()["A"]["줄"], self.state()["A"]["다시볼날"]), ("성공", "7", "2027-01-03"))
        self.asked.clear()
        self.go()                                                 # 미룬 날 전에는 다시 묻지 않는다
        self.assertEqual(self.asked, [])

    def test_new_table_goes_before_old_ones(self):
        """2026-12-31: 목록 끝에 더한 표가 다시 받을 표들 뒤에 밀려 시간 안에 못 받음"""
        rows = S.load(self.p("_state.csv"))
        S.save(self.p("_state.csv"), [r for r in rows if r["표ID"] != "D"], S.STATE_COLS)
        m = self.go()
        self.assertEqual([t for i, t in enumerate(self.asked) if t not in self.asked[:i]], ["D", "A", "B", "C"])
        self.assertEqual((m["남은 표"], m["다시 받을 때가 지난 표"]), (0, 0))
        m = self.go(down=("A", "B", "C", "D"), day=31)
        self.assertEqual(m["다시 받을 때가 지난 표"], 0)

    def test_table_gone_from_source_is_kept(self):
        """2027-01-01: 원천이 내린 표를 '실패'·0줄로 적어, 받아 둔 표가 '받은 표'에서 빠졌다"""
        os.makedirs(self.p("tables"))
        for t in ("B", "C"):
            S.save(self.p(f"tables/1_{t}.csv"), [{"PRD_DE": "2023", "DT": "1"}] * 3, ["PRD_DE", "DT"])
        rows = S.load(self.p("_state.csv"))
        lost = {"상태": "실패", "줄": 0, "비고": "표 정보: 30:데이터가 존재하지 않습니다.", "받은날": "2026-12-20"}
        S.save(self.p("_state.csv"), [dict(r, **lost) if r["표ID"] in "CD" else r for r in rows], S.STATE_COLS)
        m = self.go(gone=("B",))
        st = self.state()
        self.assertEqual((m["받은 표"], m["실패 표"], m["원천에서 사라진 표"]), (3, 1, 2))
        self.assertEqual((st["B"]["상태"], st["B"]["줄"], st["B"]["비고"]), ("성공", "7", "원천에서 사라짐(2026-12-31 확인), 앞서 받은 표를 둠 / 앞"))
        self.assertEqual((st["C"]["상태"], st["C"]["줄"], st["C"]["받은날"]), ("성공", "3", "2026-12-20"))   # 이미 '실패'로 적힌 것도 되돌림
        self.assertEqual((st["D"]["상태"], st["D"]["줄"]), ("실패", "0"))                                  # 받은 적 없는 표는 그대로 실패
        self.asked.clear()
        self.assertEqual((self.go(gone=("B",))["원천에서 사라진 표"], self.asked), (2, []))              # 30일 안에는 다시 묻지 않는다

    def test_search_down_changes_nothing(self):
        self.found("2026-11-20")
        before = {n: open(self.p(n), "rb").read() for n in ("tables.csv", "_state.csv", "_found.json")}
        self.assertIsNone(self.go(down=("찾기",)))
        self.assertEqual(before, {n: open(self.p(n), "rb").read() for n in before})
        self.assertEqual(len(self.asked), 6)

    def test_parse(self):
        self.assertEqual(S.parse(b'{"a": "x\\y \\"z\\" \\u00e9 c\\\\d"}')["a"], 'x\\y "z" \u00e9 c\\d')


if __name__ == "__main__":
    unittest.main()
