import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import population as P  # noqa: E402


class TestNewSido(unittest.TestCase):
    """2026-12-03: 시도 코드가 바뀐 통합 시도는 전국 조회로 채운다."""
    def test_fills_missing_sido_from_nationwide(self):
        def fake(params, timeout=90):
            lv, cd = params.get("lv"), params.get("admmCd")
            if lv == "1":
                return {"items": {"item": []}}
            if cd:   # 시도별: 광주(옛 코드)만 0줄, 서울은 1줄
                if cd == "1100000000":
                    return {"items": {"item": [{"admmCd": "1111000000", "ctpvNm": "서울특별시", "sggNm": "종로구", "totNmprCnt": "10"}]}}
                return {"items": {"item": []}}
            return {"items": {"item": [{"admmCd": "1211000000", "ctpvNm": "전남광주통합특별시", "sggNm": "동구", "totNmprCnt": "5"},
                                       {"admmCd": "1111000000", "ctpvNm": "서울특별시", "sggNm": "종로구", "totNmprCnt": "10"}]}}
        old_get, old_root, old_sido = P.get, P.ROOT, P.SIDO
        os.environ["DATA_GO_KR_KEY"] = "K"
        with tempfile.TemporaryDirectory() as d:
            P.get, P.ROOT, P.SIDO = fake, d, {"1100000000": "서울특별시", "2900000000": "광주광역시"}
            old_sleep, P.time.sleep = P.time.sleep, (lambda *a: None)
            try:
                m = P.run(ym="202609")
            finally:
                P.get, P.ROOT, P.SIDO = old_get, old_root, old_sido
                P.time.sleep = old_sleep
            body = open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig").read()
            self.assertIn("전남광주통합특별시", body)
            import csv
            rows = list(csv.DictReader(open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig")))
            self.assertEqual(sum(r["행정기관코드"] == "1111000000" for r in rows), 1)
            self.assertTrue(any("전국 조회로 채움" in e for e in m["오류"]))


if __name__ == "__main__":
    unittest.main()


class TestMergedCode(unittest.TestCase):
    def test_merged_sido_code_1200000000(self):
        def fake(params, timeout=90):
            cd = params.get("admmCd")
            if params.get("lv") == "1" or not cd:
                return {"items": {"item": []}}
            if cd == "1100000000":
                return {"items": {"item": [{"admmCd": "1111000000", "ctpvNm": "서울특별시", "sggNm": "종로구", "totNmprCnt": "10"}]}}
            if cd == "1200000000":
                return {"items": {"item": [{"admmCd": "1233000000", "ctpvNm": "전남광주통합특별시", "sggNm": "광산구", "totNmprCnt": "7"}]}}
            return {"items": {"item": []}}
        old_get, old_root, old_sido = P.get, P.ROOT, P.SIDO
        os.environ["DATA_GO_KR_KEY"] = "K"
        with tempfile.TemporaryDirectory() as d:
            P.get, P.ROOT, P.SIDO = fake, d, {"1100000000": "서울특별시", "2900000000": "광주광역시", "4600000000": "전라남도"}
            old_sleep, P.time.sleep = P.time.sleep, (lambda *a: None)
            try:
                m = P.run(ym="202610")
            finally:
                P.get, P.ROOT, P.SIDO = old_get, old_root, old_sido
                P.time.sleep = old_sleep
            self.assertEqual(m["상태"], "성공")
            self.assertIn("광산구", open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig").read())
