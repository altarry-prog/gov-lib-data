import csv, datetime as dt, json, os, sys, tempfile, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import d4l_yearend as Y


def make_get(calls, broken=()):
    def get(u, timeout=60):
        name = urllib.parse.urlparse(u).path.rsplit("/", 1)[-1]
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
        calls.append((name, q))
        if (name, q.get("age", ""), q.get("dtl_region", ""), q.get("libCode", "")) in broken:
            raise OSError("timed out KEYX")
        if name == "libSrch":
            return json.dumps({"response": {"libs": [{"lib": {"libCode": "141001", "libName": "상동도서관", "address": "주소", "tel": "032", "latitude": "37"}},
                                                      {"lib": {"libCode": "141002", "libName": "원미도서관", "tel": "032"}}]}})
        return json.dumps({"response": {"docs": [{"doc": {"ranking": "1", "bookname": "책", "authors": "사람이름", "publisher": "출판", "isbn13": "978",
                                                          "class_no": "813.6", "loan_count": "50", "publication_year": "2025"}}]}})
    return get


class T(unittest.TestCase):
    def setUp(self):
        self.slept, Y.time.sleep = Y.time.sleep, (lambda *a: None)

    def tearDown(self):
        Y.time.sleep = self.slept

    def test_jobs(self):
        jobs, s, e = Y.jobs_for(2026, 11)
        self.assertEqual((s, e, len(jobs)), ("2026-01-01", "2026-11-30", 28))   # (전체+9 연령대 + 계절 4) × 부천·전국
        self.assertIn(("loan|부천|겨울(1~2월)|", "loan", "부천", "겨울(1~2월)", "", "2026-01-01", "2026-02-28"), jobs)

    def test_all_and_no_private_columns(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            m = Y.run(out=d, key="KEYX", year=2026, last_month=11, get=make_get(calls), log=lambda *a: None, wait=0)
            self.assertEqual((m["조합"], m["받은 조합"], m["상태"]), (31, 31, "성공"))
            self.assertNotIn("KEYX", json.dumps(m, ensure_ascii=False))
            bu = [q for n, q in calls if n == "loanItemSrch" and q.get("dtl_region") == "31050"]
            nat = [q for n, q in calls if n == "loanItemSrch" and "dtl_region" not in q and "region" not in q]
            self.assertEqual((len(bu), len(nat)), (14, 14))
            body = open(os.path.join(d, "loan_top.csv"), encoding="utf-8-sig").read() + open(os.path.join(d, "lib_top.csv"), encoding="utf-8-sig").read()
            for bad in ("사람이름", "032", "주소"):
                self.assertNotIn(bad, body + json.dumps(json.load(open(os.path.join(d, "_state.json"), encoding="utf-8")), ensure_ascii=False))
            lib = list(csv.DictReader(open(os.path.join(d, "lib_top.csv"), encoding="utf-8-sig")))
            self.assertEqual({r["도서관명"] for r in lib}, {"상동도서관", "원미도서관"})
            calls.clear()
            Y.run(out=d, key="KEYX", year=2026, last_month=11, get=make_get(calls), log=lambda *a: None, wait=0)
            self.assertEqual(calls, [])   # 다 받았으면 다시 부르지 않음

    def test_network_error_goes_to_end_and_resumes(self):
        """한 조합이 망 오류여도 멈추지 않고 끝까지 가고, 다음 실행은 그 조합만 다시"""
        calls = []
        with tempfile.TemporaryDirectory() as d:
            m = Y.run(out=d, key="KEYX", year=2026, last_month=11, get=make_get(calls, {("loanItemSrch", "20", "31050", ""), ("loanItemSrchByLib", "", "", "141001")}),
                      log=lambda *a: None, wait=0)
            self.assertEqual((m["받은 조합"], m["실패"], m["상태"]), (29, 2, "일부"))
            self.assertNotIn("KEYX", json.dumps(m, ensure_ascii=False))
            calls.clear()
            m = Y.run(out=d, key="KEYX", year=2026, last_month=11, get=make_get(calls), log=lambda *a: None, wait=0)
            self.assertEqual((m["받은 조합"], m["상태"], len(calls)), (31, "성공", 2))
            rows = list(csv.DictReader(open(os.path.join(d, "loan_top.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(rows), 28)   # 앞서 받은 줄을 잃지 않고 겹치지도 않음

    def test_ip_limit_stops(self):
        n = [0]
        base = make_get([])

        def g(u, timeout=60):
            n[0] += 1
            if n[0] > 3:
                return json.dumps({"response": {"error": "1일 500건 이상 요청 시 IP 등록이 필요합니다."}})
            return base(u)
        with tempfile.TemporaryDirectory() as d:
            m = Y.run(out=d, key="KEYX", year=2026, last_month=11, get=g, log=lambda *a: None, wait=0)
            self.assertEqual((m["이번 호출"], m["받은 조합"], m["실패"]), (4, 3, 0))

    def test_call_cap_and_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            m = Y.run(out=d, key="KEYX", year=2026, last_month=11, get=make_get([]), log=lambda *a: None, wait=0, calls=5)
            self.assertEqual((m["이번 호출"], m["받은 조합"], m["상태"]), (5, 5, "일부"))
            self.assertEqual(Y.run(out=d, key="", log=lambda *a: None)["상태"], "키 없음")

    def test_libsrch_dtl_fails_falls_back_to_region(self):
        """dtl_region 으로 libSrch 가 JSON 아닌 응답이면 경기 전체에서 부천만 고른다(주소는 남기지 않음)"""
        calls = []

        def get(u, timeout=60):
            name = urllib.parse.urlparse(u).path.rsplit("/", 1)[-1]
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            calls.append((name, q))
            if name == "libSrch" and "dtl_region" in q:
                return "<html>오류</html>"
            if name == "libSrch":
                return json.dumps({"response": {"libs": [{"lib": {"libCode": "141321", "libName": "상동도서관", "address": "경기도 부천시 원미구"}},
                                                          {"lib": {"libCode": "141999", "libName": "광명도서관", "address": "경기도 광명시"}}]}})
            return make_get([])(u)
        with tempfile.TemporaryDirectory() as d:
            m = Y.run(out=d, key="KEYX", year=2026, last_month=11, get=get, log=lambda *a: None, wait=0)
            self.assertEqual((m["부천 도서관 수(정보나루 참여)"], m["상태"]), (1, "성공"))
            body = open(os.path.join(d, "lib_top.csv"), encoding="utf-8-sig").read() + open(os.path.join(d, "_state.json"), encoding="utf-8").read()
            self.assertIn("상동도서관", body)
            self.assertNotIn("원미구", body)
            self.assertNotIn("광명", body)

    def test_monthly_finds_empty_months(self):
        """2026-12-24: '성공'인데 부천 1~5월 대출이 거의 없었다 → 달마다 물어 빈 달을 상태에 적는다. 망 오류가 나도 끝까지, 다음에 이어받는다"""
        bad = [True]

        def get(u, timeout=60):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            if "libSrch" in u and "ByLib" not in u:
                return json.dumps({"response": {"libs": []}})
            if bad[0] and q["startDt"] == "2026-07-01" and q["endDt"] == "2026-07-31" and "region" not in q:
                raise OSError("timed out")
            mon = int(q["startDt"][5:7])
            n = 1000 if "region" not in q else (0 if q["startDt"] == q["startDt"][:8] + "01" and mon <= 5 and q["startDt"].startswith("2026") else 10)
            return json.dumps({"response": {"docs": [{"doc": {"loan_count": str(n), "isbn13": "1"}}] if n else []}})
        with tempfile.TemporaryDirectory() as d:
            kw = dict(out=d, key="KEYX", year=2026, last_month=11, get=get, log=lambda *a: None, wait=0, monthly=True)
            m = Y.run(**kw)
            self.assertEqual((m["실패"], m["남은 조합"]), (1, 1))
            self.assertEqual(m["달별 점검"]["부천이 지나치게 적은 달"], [f"2026-0{i}" for i in range(1, 6)])
            self.assertTrue(m["상태"].startswith("일부(부천 대출이 비어 보이는 달 5"))
            bad[0] = False
            m = Y.run(**kw)
            self.assertEqual((m["이번 호출"], m["남은 조합"], m["달별 점검"]["견준 달"]), (1, 0, 11))
            self.assertNotIn("1000", json.dumps(m, ensure_ascii=False))   # 공개 쪽 meta 에 집계 값이 없다
        self.assertEqual(Y.thin_months([{"범위": s, "달": f"2026-{i:02d}", "상위 대출 합": v} for s, v in (("부천", 5), ("전국", 100)) for i in range(1, 12)]), [])


if __name__ == "__main__":
    unittest.main()
