import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import prism as P

TASK = [{"ASMT_ID": "1-1", "ASMT_NM": "양주시 <!HS>도서관<!HE> 중장기 발전계획", "INST_NM": "경기도 양주시", "KYWD_CN": "도서관", "RSCH_BGNG_YMD": "20260723", "RSCH_END_YMD": "20261020", "PRGRS_STTS_NM": "연구결과활용", "CLSF_SYS_NM": "문화"},
        {"ASMT_ID": "2-2", "ASMT_NM": "하수처리 효율화", "INST_NM": "환경부", "KYWD_CN": "하수"}]
REP = [{"ASMT_ID": "1-1", "FILE_TYPE_CD": "D0150004", "FILE_SN": "1", "FILE_WKKY": "000", "FILE_NM": "최종보고서.pdf", "FILE_SZ": "1000", "ASMT_NM": "양주시 도서관 중장기 발전계획", "FILE_CONTENT": "담당공무원 홍길동"},
       {"ASMT_ID": "1-1", "FILE_TYPE_CD": "D0150005", "FILE_SN": "2", "FILE_NM": "평가 결과서.pdf", "FILE_SZ": "10"}]


def fake(url, body, raw=False, timeout=0):
    if raw:
        return b"%PDF-1.4 " + b"x" * 300
    c = body["collection"]
    lst = TASK if c == "task_inform" else [r for r in REP if body["query"][:6] in r.get("ASMT_NM", "")]
    return {c: {"totalCount": len(lst), "searchResultList": lst if body["startCount"] == 0 else []}}


class T(unittest.TestCase):
    def test_list_and_reports(self):
        with tempfile.TemporaryDirectory() as d:
            m = P.run_list(d, post=fake, today="2026-11-29", queries=["도서관"], log=lambda *a: None, delay=0)
            self.assertEqual(m["과제"], 1)
            self.assertEqual(m["최종보고서 파일"], 1)          # 평가 결과서는 뺌
            rows = list(csv.DictReader(open(os.path.join(d, P.OUT, "prism.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["과제명"], "양주시 도서관 중장기 발전계획")
            self.assertEqual(rows[0]["원천"], "https://www.prism.go.kr/homepage/asmt/1-1")
            allt = open(os.path.join(d, P.OUT, "prism.csv"), encoding="utf-8-sig").read() + open(os.path.join(d, P.OUT, "prism_files.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("홍길동", allt)
            out = os.path.join(d, "out")
            idx = P.run_reports(d, out=out, post=fake, today="2026-11-29", log=lambda *a: None, delay=0)
            self.assertEqual(len(idx), 1)
            self.assertTrue(os.path.exists(os.path.join(out, "files", idx[0]["원문 파일"])))
            # 이미 받은 것은 건너뜀
            have = os.path.join(out, "new_index.csv")
            self.assertEqual(P.run_reports(d, out=os.path.join(d, "o2"), have=have, post=fake, log=lambda *a: None, delay=0), [])

    def test_mask(self):
        self.assertEqual(P.mask("전화 02-123-4567, a.b@korea.kr"), "전화 [전화], [메일]")


class TRetry(unittest.TestCase):
    def test_search_survives_cut_response(self):
        import prism as P
        calls = []
        def post(url, data, timeout=0):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("IncompleteRead(0 bytes read)")
            return {"task_inform": {"totalCount": 1, "searchResultList": [{"DOCID": "a"}]}}
        old = P.time.sleep
        P.time.sleep = lambda *a: None
        try:
            got = P.search("독서", "task_inform", post=post, log=lambda *a: None)
        finally:
            P.time.sleep = old
        self.assertEqual(len(got), 1)

    def test_search_gives_up_without_crash(self):
        import prism as P
        def post(url, data, timeout=0):
            raise OSError("down")
        old = P.time.sleep
        P.time.sleep = lambda *a: None
        try:
            self.assertEqual(P.search("독서", "task_inform", post=post, log=lambda *a: None), [])
        finally:
            P.time.sleep = old

    def test_list_skips_when_prism_down_and_keeps_old_files(self):
        import prism as P
        def post(url, data, raw=False, timeout=0):
            raise OSError("timed out")
        old = P.time.sleep
        P.time.sleep = lambda *a: None
        try:
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(os.path.join(d, P.OUT))
                keep = os.path.join(d, P.OUT, "prism.csv")
                open(keep, "w", encoding="utf-8").write("과제번호\n1-1\n")
                logs = []
                self.assertIsNone(P.run_list(d, post=post, queries=["도서관", "독서", "문화", "예술"], log=logs.append, delay=0))
                self.assertEqual(open(keep, encoding="utf-8").read(), "과제번호\n1-1\n")   # 덮어쓰지 않음
                self.assertEqual(sum("다시 시도" in x for x in logs), 8)   # 낱말 2개에서 멈춤(4개 다 돌지 않음)
        finally:
            P.time.sleep = old

    def test_reports_stop_when_prism_down(self):
        import prism as P
        calls = []
        def post(url, data, raw=False, timeout=0):
            if raw:
                calls.append(1)
                raise OSError("timed out")
            return fake(url, data, raw, timeout)
        with tempfile.TemporaryDirectory() as d:
            P.run_list(d, post=fake, today="2026-12-06", queries=["도서관"], log=lambda *a: None, delay=0)
            fp = os.path.join(d, P.OUT, "prism_files.csv")
            rows = list(csv.DictReader(open(fp, encoding="utf-8-sig")))
            P.R.write(fp, [dict(rows[0], fileSn=str(i)) for i in range(20)])
            idx = P.run_reports(d, out=os.path.join(d, "o"), post=post, log=lambda *a: None, delay=0)
            self.assertEqual(idx, [])
            self.assertEqual(len(calls), 6)   # 20개 다 기다리지 않고 6번째에서 멈춤


if __name__ == "__main__":
    unittest.main()
