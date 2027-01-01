import csv, datetime as dt, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import g2b_culture as G  # noqa: E402


def resp(items, total=None):
    return json.dumps({"response": {"header": {"resultCode": "00"}, "body": {"items": items, "totalCount": total if total is not None else len(items)}}})


class T(unittest.TestCase):
    def test_keeps_research_services_drops_contacts_and_key(self):
        os.environ["DATA_GO_KR_KEY"] = "SECRETK"
        def get(u):
            if "BidPublicInfoService02" in u and "bidNtceNm=%EB%8F%84%EC%84%9C%EA%B4%80" in u and "202601" in u:
                return resp([{"bidNtceNo": "R1", "bidNtceOrd": "000", "bidNtceNm": "OO시 공공도서관 건립 타당성 조사 용역", "ntceInsttNm": "OO시",
                              "ntceInsttOfclNm": "홍길동", "ntceInsttOfclTelNo": "02-1", "presmptPrce": "50000000"},
                             {"bidNtceNo": "R2", "bidNtceOrd": "000", "bidNtceNm": "도서관 청소 용품 구매", "ntceInsttNm": "OO시"}])
            if "CntrctInfoService" in u and "202512" in u:
                raise OSError("timed out SECRETK")
            return resp([])
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)
        with tempfile.TemporaryDirectory() as d:
            m = G.run(since=(2025, 12), calls=10000, get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "bid.csv"), encoding="utf-8-sig")))
            self.assertEqual([r["_id"] for r in rows], ["R1-000"])
            self.assertNotIn("ntceInsttOfclNm", rows[0])
            self.assertNotIn("ntceInsttOfclTelNo", rows[0])
            self.assertGreater(m["실패"], 0)
            for f in os.listdir(d):
                self.assertNotIn("SECRETK", open(os.path.join(d, f), encoding="utf-8-sig").read())

    def test_names_inside_corp_fields_and_executor_are_blanked(self):
        r = G.clean({"corpList": "[1^주계약업체^단독^(주)가^홍길동^대한민국^^(주)가^^123][2^공동수급^분담^나^김철수^대한민국^^나^^456]",
                     "opengCorpInfo": "가^123^홍길동^4550^0|나^456^김철수^1^2", "exctvNm": "권집행", "crdtrNm": "홍길동", "bidNtceNm": "도서관 연구 용역"})
        self.assertNotIn("exctvNm", r)
        self.assertNotIn("crdtrNm", r)
        self.assertNotIn("홍길동", r["corpList"] + r["opengCorpInfo"])
        self.assertNotIn("김철수", r["corpList"] + r["opengCorpInfo"])
        self.assertIn("(주)가", r["corpList"])
        self.assertTrue(r["opengCorpInfo"].startswith("가^123^^4550"))

    def test_old_rows_are_recleaned_on_save(self):
        os.environ["DATA_GO_KR_KEY"] = "K"
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "result.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["_id", "bidNtceNm", "opengCorpInfo"]); w.writeheader()
                w.writerow({"_id": "A", "bidNtceNm": "도서관 용역", "opengCorpInfo": "가^123^홍길동^1^2"})
            G.run(since=(2026, 1), calls=1, minutes=0, get=lambda u: resp([]), out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0)
            self.assertNotIn("홍길동", open(os.path.join(d, "result.csv"), encoding="utf-8-sig").read())

    def test_parallel_same_result_and_429_stops_kind(self):
        """12-06: 네 종류를 동시에 돌려도 결과가 같고, 429(한도)면 그 종류만 멈추며 남은 묶음을 실패로 적지 않는다."""
        import urllib.error
        os.environ["DATA_GO_KR_KEY"] = "K"
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)
        def get(u):
            if "CntrctInfoService" in u:
                raise urllib.error.HTTPError(u, 429, "Too Many Requests", {}, None)
            if "BidPublicInfoService02" in u and "bidNtceNm=%EB%8F%84%EC%84%9C%EA%B4%80" in u:
                return resp([{"bidNtceNo": "B" + u.split("inqryBgnDt=")[1][:6], "bidNtceOrd": "000", "bidNtceNm": "도서관 건립 타당성 조사 용역"}])
            return resp([])
        res = []
        for par in (False, True):
            with tempfile.TemporaryDirectory() as d:
                m = G.run(since=(2025, 10), calls=10000, get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0, parallel=par)
                rows = sorted(r["_id"] for r in csv.DictReader(open(os.path.join(d, "bid.csv"), encoding="utf-8-sig")))
                st = json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))
                self.assertFalse([k for k in st["실패"] if k.startswith("contract")])   # 429 는 실패로 적지 않음
                self.assertFalse([k for k in st["끝난"] if k.startswith("contract")])
                res.append((rows, m["건수"]["bid"]))
        self.assertEqual(res[0], res[1])
        self.assertGreater(len(res[0][0]), 0)

    def test_error_header_is_failure(self):
        self.assertEqual(G.items_of(json.dumps({"response": {"header": {"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED"}}}))[0], None)


class TEmail(unittest.TestCase):
    def test_email_removed(self):
        import g2b_culture as G
        self.assertEqual(G.clean({"opengPlce": "회의실 a.b1@example.com 제출", "bidNtceNm": "도서관 용역"}),
                         {"opengPlce": "회의실 [메일 지움] 제출", "bidNtceNm": "도서관 용역"})


if __name__ == "__main__":
    unittest.main()


class CheckTest(unittest.TestCase):
    def test_check_records_head(self):
        import tempfile, json as _j
        from collectors import g2b_culture as g
        def get(u):
            if "Bid" in u and "Scsbid" not in u:
                return _j.dumps({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 0, "items": ""}}})
            return _j.dumps({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 3, "items": [{"cntrctNm": "도서관 설계용역"}]}}})
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "c.json")
            res = g.check(get=get, today=__import__("datetime").date(2026, 12, 3), out=out)
            self.assertEqual(res["bid"]["전체 건수"], 0)
            self.assertIn("응답 앞부분", res["bid"])
            self.assertEqual(res["contract"]["받은 줄"], 1)


class ErrorEnvelopeTest(unittest.TestCase):
    def test_nkoneps_error_is_error(self):
        t = json.dumps({"nkoneps.com.response.ResponseError": {"header": {"resultCode": "07", "resultMsg": "입력범위값 초과 에러"}}})
        its, total, msg = G.items_of(t)
        self.assertIsNone(its)
        self.assertTrue(msg.startswith("07"))

    def test_contract_date_names(self):
        q = G.params(G.KINDS["contract"], "K", "202611010000", "202611302359", "도서관", 1)
        self.assertEqual(q["inqryBgnDate"], "20261101")
        self.assertNotIn("inqryBgnDt", q)

    def test_split_on_range_error(self):
        calls = []
        def get(u):
            calls.append(u)
            if "inqryBgnDt=202611010000" in u and "inqryEndDt=202611302359" in u:
                return json.dumps({"nkoneps.com.response.ResponseError": {"header": {"resultCode": "07", "resultMsg": "x"}}})
            return json.dumps({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 1, "items": [{"bidNtceNm": "도서관 건립 타당성 조사 용역", "bidNtceNo": u[-6:], "bidNtceOrd": "0"}]}}})
        os.environ["DATA_GO_KR_KEY"] = "K"
        with tempfile.TemporaryDirectory() as d:
            G.KINDS_SAVE = dict(G.KINDS)
            try:
                for k in list(G.KINDS):
                    if k != "bid":
                        G.KINDS.pop(k)
                G.TERMS_SAVE = list(G.TERMS); G.TERMS[:] = ["도서관"]
                G.run(since=(2026, 11), calls=50, get=get, out=d, today=dt.date(2026, 11, 30), log=lambda *a: None, wait=0)
            finally:
                G.KINDS.clear(); G.KINDS.update(G.KINDS_SAVE); G.TERMS[:] = G.TERMS_SAVE
            st = json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))
            self.assertIn("bid|도서관|2026-11", st["끝난"])
            self.assertEqual(st["실패"], {})
            self.assertGreaterEqual(len(calls), 3)


class TQuota(unittest.TestCase):
    def setUp(self):
        os.environ["DATA_GO_KR_KEY"] = "SECRETK"
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)

    def test_per_kind_limits_and_429_requeued(self):
        n = {"bid": 0, "prespec": 0}
        def get(u):
            if "BidPublicInfoService02" in u:
                n["bid"] += 1
            if "HrcspSsstndrdInfoService" in u:
                n["prespec"] += 1
                raise OSError("HTTP Error 429: Too Many Requests")   # 개발계정 한도
            if "CntrctInfoService" in u:
                raise RuntimeError("끊김 SECRETK")
            return resp([])
        with tempfile.TemporaryDirectory() as d:
            st = {"판": 2, "끝난": {}, "실패": {"bid|도서관|2025-01": {"날짜": "2026-12-06", "오류": "HTTP Error 429: Too Many Requests"},
                                            "result|도서관|2025-01": {"날짜": "2026-12-06", "오류": "07 입력범위값"}}}
            json.dump(st, open(os.path.join(d, "_state.json"), "w", encoding="utf-8"))
            m = G.run(since=(2026, 1), get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0,
                      limits={"bid": 5, "prespec": 3}, parallel=True)
            s = json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))
            self.assertNotIn("bid|도서관|2025-01", s["실패"])        # 429 실패는 지워 다시 받음
            self.assertIn("result|도서관|2025-01", s["실패"])         # 다른 실패는 그대로
            self.assertLessEqual(n["bid"], 5)
            self.assertLessEqual(n["prespec"], 3)
            self.assertEqual(m["종류별"]["bid"]["한도"], 5)
            self.assertTrue(any(k.startswith("contract|") for k in s["실패"]))   # 망 오류는 그 묶음만 실패로 적고 계속
            self.assertNotIn("SECRETK", json.dumps(m, ensure_ascii=False))
            self.assertGreater(m["운영계정 남은 묶음"], 0)

    def test_check_key_status(self):
        def get(u):
            if "HrcspSsstndrdInfoService" in u:
                return "<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>30</returnReasonCode><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
            if "CntrctInfoService" in u:
                raise OSError("HTTP Error 429: Too Many Requests")
            return resp([{"bidNtceNm": "도서관 연구 용역", "cntrctNm": "x"}], 1)
        with tempfile.TemporaryDirectory() as d:
            r = G.check(get=get, today=dt.date(2026, 12, 7), out=os.path.join(d, "c.json"))
            self.assertEqual(r["bid"]["키"], "됨")
            self.assertEqual(r["prespec"]["키"], "안 됨")
            self.assertEqual(r["contract"]["키"], "한도(429)")

    def test_check_timeout_is_not_bad_key(self):
        # 2026-12-17: 다섯 종류가 모두 시간 초과 → '안 됨'으로 적혀 run --skip-bad-key 가 다 건너뜀. 망 오류는 건너뛰지 않는다
        def get(u):
            if "BidPublicInfoService" in u:
                raise OSError("<urlopen error timed out>")
            if "HrcspSsstndrdInfoService" in u:
                return "<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>30</returnReasonCode><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
            raise OSError("Remote end closed connection without response")
        with tempfile.TemporaryDirectory() as d:
            r = G.check(get=get, today=dt.date(2026, 12, 17), out=os.path.join(d, "c.json"))
            self.assertEqual(r["bid"]["키"], "확인 못 함(망 오류)")
            self.assertEqual(r["result"]["키"], "확인 못 함(망 오류)")
            self.assertEqual(r["prespec"]["키"], "안 됨")
            skip = tuple(k for k, v in r.items() if v.get("키") == "안 됨")
            self.assertEqual(skip, ("prespec",))


class TYearFiles(unittest.TestCase):
    def test_old_years_go_to_own_files_and_come_back(self):
        # 2026-12-08: contract.csv 하나가 100MB 를 넘어 push 가 거절됨 → 최근 두 해만 <종류>.csv, 그 전은 해마다. 망 오류가 나도 앞선 줄은 남는다
        os.environ["DATA_GO_KR_KEY"] = "K"
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)
        def broken(u):
            raise OSError("timed out")
        with tempfile.TemporaryDirectory() as d:
            src = [("A", "2016-03-01"), ("B", "2025-03-01"), ("C", "2026-01-02"), ("D", ""), ("E", "2024-12-31")]
            with open(os.path.join(d, "contract.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["_id", "cntrctCnclsDate", "cntrctNm"])
                w.writerows([i, y, "도서관 용역"] for i, y in src)
            ids = lambda n: [r["_id"] for r in csv.DictReader(open(os.path.join(d, n), encoding="utf-8-sig"))]
            for _ in range(2):   # 두 번째는 나눈 파일에서 다시 읽음
                m = G.run(since=(2026, 1), get=broken, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0)
                self.assertEqual(m["건수"]["contract"], 5)
                self.assertEqual((ids("contract.csv"), ids("contract-2016.csv"), ids("contract-2024.csv"), ids("contract-2025.csv")), (["C", "D"], ["A"], ["E"], ["B"]))
            m = G.run(since=(2026, 12), get=broken, out=d, today=dt.date(2027, 1, 5), log=lambda *a: None, wait=0)
            self.assertEqual((ids("contract.csv"), ids("contract-2026.csv"), ids("contract-2025.csv"), m["건수"]["contract"]), (["D"], ["C"], ["B"], 5))

    def test_works_by_year_and_bid_keeps_two(self):
        """2026-12-29: 공사 계약도 해마다 나눈다. 입찰은 최근 두 해를 한 파일에(1월에도 최근 60일을 읽을 수 있게). 바뀐 줄이 없으면 지난해 파일은 글자 하나 안 바뀐다"""
        with tempfile.TemporaryDirectory() as d:
            ids = lambda n: [r["_id"] for r in csv.DictReader(open(os.path.join(d, n), encoding="utf-8-sig"))]
            for k, f in (("works", "cntrctCnclsDate"), ("bid", "bidNtceDt")):
                rows = {i: {"_id": i, f: y} for i, y in (("1", "2024-05-01"), ("2", "2025-05-01"), ("3", "2026-05-01"))}
                G.write_kind(d, k, rows, dt.date(2026, 12, 29))
                before = {p: open(p, "rb").read() for p in G.kind_files(d, k)}
                rows["4"] = {"_id": "4", f: "2026-12-28"}
                G.write_kind(d, k, rows, dt.date(2026, 12, 29))
                self.assertEqual([os.path.basename(p) for p in G.kind_files(d, k) if open(p, "rb").read() != before[p]], [f"{k}.csv"])
            self.assertEqual((ids("works.csv"), ids("works-2025.csv"), ids("works-2024.csv")), (["3", "4"], ["2"], ["1"]))
            self.assertEqual((ids("bid.csv"), ids("bid-2024.csv")), (["2", "3", "4"], ["1"]))


class TWorks(unittest.TestCase):
    def test_works_kind_keeps_library_construction_only(self):
        """12-12: 공사 계약(works) — 낱말은 '도서관' 하나, 이름에 공사·리모델링 등이 든 것만."""
        os.environ["DATA_GO_KR_KEY"] = "K"
        seen = []
        def get(u):
            if "CnstwkPPSSrch" in u:
                seen.append(u)
                # 12-15: 실제 응답은 이름 칸이 cnstwkNm(cntrctNm 없음)
                return resp([{"untyCntrctNo": "W1", "cnstwkNm": "OO도서관 리모델링 공사", "thtmCntrctAmt": "900000000"},
                             {"untyCntrctNo": "W2", "cnstwkNm": "OO도서관 도서 구입", "thtmCntrctAmt": "1000"}])
            return resp([])
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)
        with tempfile.TemporaryDirectory() as d:
            G.run(since=(2026, 1), get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "works.csv"), encoding="utf-8-sig")))
            self.assertEqual([r["_id"] for r in rows], ["W1"])
            self.assertTrue(seen)
            self.assertTrue(all("cnstwkNm=%EB%8F%84%EC%84%9C%EA%B4%80&" in u for u in seen))   # 공사명 칸, 낱말은 '도서관'만
            # 12-16: meta 설명에 공사 계약이 들어 있고, 같은 15129427 의 공사 오퍼레이션을 적는다
            meta = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
            self.assertIn("공사 계약", meta["자료"])
            self.assertEqual(meta["원천 오퍼레이션"]["works"], "CntrctInfoService/getCntrctInfoListCnstwkPPSSrch")
            self.assertEqual(meta["원천"]["works"], meta["원천"]["contract"])


class TWorksReset(unittest.TestCase):
    def test_old_works_state_is_redone(self):
        """12-14: 예전 검색 칸(cntrctNm)으로 '끝난' 공사 묶음은 다시 받는다."""
        os.environ["DATA_GO_KR_KEY"] = "K"
        seen = []
        def get(u):
            if "CnstwkPPSSrch" in u:
                seen.append(u)
            return resp([])
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)
        with tempfile.TemporaryDirectory() as d:
            json.dump({"끝난": {"works|도서관|2025-06": {}}, "실패": {}, "판": 2}, open(os.path.join(d, "_state.json"), "w", encoding="utf-8"))
            G.run(since=(2025, 6), get=get, out=d, today=dt.date(2025, 9, 20), log=lambda *a: None, wait=0)
            self.assertTrue(any("inqryBgnDate=20250601" in u for u in seen))
            st = json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))
            self.assertEqual(st["검색 칸"]["works"], "cnstwkNm")


class TWorksName(unittest.TestCase):
    """12-15: works 가 cnstwkNm 이름 칸 때문에 0건 — 판을 올려 다시 받고, 이름 칸을 못 읽으면 '끝남'으로 적지 않는다."""
    def setUp(self):
        os.environ["DATA_GO_KR_KEY"] = "K"
        old = G.time.sleep
        G.time.sleep = lambda *a: None
        self.addCleanup(setattr, G.time, "sleep", old)

    def test_done_works_redone_when_version_changes(self):
        seen = []
        def get(u):
            if "CnstwkPPSSrch" in u:
                seen.append(u)
                return resp([{"untyCntrctNo": "W9", "cnstwkNm": "OO도서관 증축 공사"}])
            return resp([])
        with tempfile.TemporaryDirectory() as d:
            st0 = {"끝난": {"works|도서관|2025-06": "2026-12-14", "contract|도서관|2025-06": "2026-12-14"}, "실패": {}, "판": 2,
                   "검색 칸": {k: v["q"] for k, v in G.KINDS.items()}}
            json.dump(st0, open(os.path.join(d, "_state.json"), "w", encoding="utf-8"))
            m = G.run(since=(2025, 6), get=get, out=d, today=dt.date(2025, 9, 20), log=lambda *a: None, wait=0)
            self.assertTrue(any("inqryBgnDate=20250601" in u for u in seen))
            self.assertEqual(m["건수"]["works"], 1)
            st = json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))
            self.assertEqual(st["종류판"]["works"], 2)
            # 다음 실행은 다시 지우지 않음
            seen.clear()
            G.run(since=(2025, 6), get=get, out=d, today=dt.date(2025, 9, 20), log=lambda *a: None, wait=0)
            self.assertFalse(any("inqryBgnDate=20250601" in u for u in seen))

    def test_rows_without_name_are_failure_not_done(self):
        def get(u):
            if "CnstwkPPSSrch" in u:
                return resp([{"untyCntrctNo": "W1", "알수없는칸": "OO도서관 공사"}])
            return resp([])
        with tempfile.TemporaryDirectory() as d:
            m = G.run(since=(2026, 1), get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0)
            st = json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))
            self.assertNotIn("works|도서관|2026-01", st["끝난"])
            self.assertIn("이름 칸 없음", st["실패"]["works|도서관|2026-01"]["오류"])
            self.assertIn("알수없는칸", st["실패"]["works|도서관|2026-01"]["오류"])
            self.assertEqual(m["상태"], "일부")

    def test_unreached_source_stops_and_warns(self):
        """2027-01-01: 원천에 한 번도 안 닿는데 두 시간 동안 묻고 조용히 '성공'으로 끝났다."""
        n, notes = {"bid": 0}, []

        def get(u):
            if "BidPublicInfoService02" in u:
                n["bid"] += 1
                raise OSError("timed out")
            return resp([])
        with tempfile.TemporaryDirectory() as d:
            m = G.run(since=(2025, 11), get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: notes.append(" ".join(map(str, a))), wait=0)
            self.assertEqual(n["bid"], G.DEAD * 3)
            self.assertIn("안 닿음", m["종류별"]["bid"]["멈춤"])
            self.assertGreater(m["종류별"]["bid"]["남은 묶음"], 0)
            self.assertEqual(m["종류별"]["result"]["남은 묶음"], 0)      # 다른 종류는 끝까지
            self.assertTrue(any(x.startswith("::warning::") and "bid" in x and "안 닿음" in x for x in notes))

    def test_scattered_errors_do_not_stop(self):
        n = [0]

        def get(u):
            if "BidPublicInfoService02" in u:
                n[0] += 1
                if n[0] > 3:   # 첫 묶음은 받고 뒤는 모두 끊김 → 닿은 적이 있으니 끝까지 묻는다
                    raise OSError("timed out")
            return resp([])
        with tempfile.TemporaryDirectory() as d:
            m = G.run(since=(2025, 11), get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0)
            self.assertNotIn("멈춤", m["종류별"]["bid"])
            self.assertGreater(n[0], G.DEAD * 3)

    def test_network_error_one_month_others_continue(self):
        def get(u):
            if "CnstwkPPSSrch" in u and "inqryBgnDate=20251201" in u:
                raise OSError("Remote end closed connection without response")
            if "CnstwkPPSSrch" in u:
                return resp([{"untyCntrctNo": "W" + u.split("inqryBgnDate=")[1][:6], "cnstwkNm": "OO도서관 리모델링 공사"}])
            return resp([])
        with tempfile.TemporaryDirectory() as d:
            m = G.run(since=(2025, 11), get=get, out=d, today=dt.date(2026, 1, 20), log=lambda *a: None, wait=0)
            st = json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))
            self.assertIn("works|도서관|2025-12", st["실패"])
            self.assertIn("works|도서관|2025-11", st["끝난"])
            self.assertGreaterEqual(m["건수"]["works"], 2)

    def test_check_reads_cnstwk_name_and_field_names(self):
        def get(u):
            return resp([{"untyCntrctNo": "W1", "cnstwkNm": "OO도서관 리모델링 공사"}])
        with tempfile.TemporaryDirectory() as d:
            r = G.check(get=get, today=dt.date(2026, 1, 20), out=os.path.join(d, "c.json"))
            self.assertEqual(r["works"]["첫 이름"], "OO도서관 리모델링 공사")
            self.assertIn("cnstwkNm", r["works"]["칸 이름"])
