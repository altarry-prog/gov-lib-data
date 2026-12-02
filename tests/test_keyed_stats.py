import datetime as dt, json, os, sys, tempfile, unittest, urllib.parse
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


class TKosis(unittest.TestCase):
    def get(self, u):
        x = q(u)
        if "statisticsSearch" in u:
            return json.dumps([{"ORG_ID": "101", "TBL_ID": "T1", "TBL_NM": "문화기반시설수", "STAT_NM": "e-지방지표"}, {"ORG_ID": "152", "TBL_ID": "T2", "TBL_NM": "범죄 발생", "STAT_NM": "x"}]).encode()
        if x.get("type") == "PRD":
            return json.dumps([{"PRD_SE": "년", "STRT_PRD_DE": "2015", "END_PRD_DE": "2024"}]).encode()
        if x.get("type") == "ITM":
            return json.dumps([{"OBJ_ID": "ITEM"}, {"OBJ_ID": "A", "OBJ_ID_SN": "1"}, {"OBJ_ID": "B", "OBJ_ID_SN": "2"}]).encode()
        if x.get("prdSe") == "Y" and x.get("objL2") and not x.get("objL3") and x.get("newEstPrdCnt") == "3":
            return json.dumps([{"PRD_DE": "2024", "C1_NM": "부천시", "ITM_NM": "도서관수", "DT": "30"}]).encode()
        if x.get("newEstPrdCnt") == "10":
            return json.dumps({"err": "31", "errMsg": "4만건 초과"}).encode()
        return json.dumps({"err": "21", "errMsg": "잘못된 요청 변수"}).encode()

    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="K", get=self.get, today=dt.date(2026, 11, 30), log=lambda *a: None)
            self.assertEqual((m["통계표"], m["받은 표"], m["남은 표"]), (1, 1, 0))
            self.assertTrue(os.path.exists(os.path.join(d, "tables", "101_T1.csv")))
            m = S.run(out=d, key="K", get=self.get, today=dt.date(2026, 12, 1), log=lambda *a: None)
            self.assertEqual(m["이번에 받은 표"], 0)      # 30일 안에는 다시 안 받음


if __name__ == "__main__":
    unittest.main()
