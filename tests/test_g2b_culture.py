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

    def test_error_header_is_failure(self):
        self.assertEqual(G.items_of(json.dumps({"response": {"header": {"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED"}}}))[0], None)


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
