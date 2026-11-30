import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import kcisa  # noqa: E402


class TestKcisa(unittest.TestCase):
    def test_parse_keys(self):
        t = "\n  abcd1234-ef56-7890-abcd-ef1234567890 \n663=11111111-2222-3333-4444-555555555555\n# 메모\n\n짧음\nabcd1234-ef56-7890-abcd-ef1234567890\n"
        self.assertEqual(kcisa.parse_keys(t), ["abcd1234-ef56-7890-abcd-ef1234567890", "11111111-2222-3333-4444-555555555555"])

    def test_parse_keys_from_mail(self):
        mail = ("[문화공공데이터광장] 서비스키 발급 안내\n안녕하세요. 신청하신 국립현대미술관 전시정보 API의 서비스키는 아래와 같습니다.\n"
                "서비스키 : 0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b\n자세한 내용은 https://www.culture.go.kr/data/openapi/openapiView.do?id=44abcdef1234567890 을 보세요.\n"
                "--- 다음 메일 ---\n서비스키: ZmFrZWtleTEyMzQ1Njc4OTBhYmNk\n")
        self.assertEqual(kcisa.parse_keys(mail), ["0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b", "ZmFrZWtleTEyMzQ1Njc4OTBhYmNk"])

    def test_match_finds_right_key(self):
        apis = [{"id": "1", "name": "가", "url": "https://x/a", "src": "s"}, {"id": "2", "name": "나", "url": "https://x/b", "src": "s"}]
        good = {"a": "K2", "b": "K1"}
        def get(url):
            ok = any(f"serviceKey={k}" in url and f"/{p}?" in url for p, k in good.items())
            return json.dumps({"response": {"body": {"items": {"item": [{"t": "1", "u": "2"}]} if ok else {}, "totalCount": 1 if ok else 0}}})
        found = kcisa.match(apis, ["K1", "K2"], get=get, log=lambda *x: None)
        self.assertEqual(found, {"1": 1, "2": 0})
        self.assertNotIn(kcisa.ENV, os.environ)

    def test_error_rows_not_ok(self):
        self.assertFalse(kcisa.looks_ok([{}]))
        self.assertFalse(kcisa.looks_ok([{"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED ERROR."}]))
        self.assertTrue(kcisa.looks_ok([{"title": "가", "creator": "나"}]))

    def test_catalog(self):
        apis = json.load(open(kcisa.CAT, encoding="utf-8"))["apis"]
        self.assertGreaterEqual(len(apis), 30)
        self.assertTrue(all(a["url"].startswith("https://api.kcisa.kr/") for a in apis))
        self.assertEqual({a["id"] for a in apis if a["kind"] == "business"}, {"624", "664"})


if __name__ == "__main__":
    unittest.main()


class TKcisa429(unittest.TestCase):
    def test_probe_retries_on_429(self):
        calls = {"n": 0}
        def get(url):
            calls["n"] += 1
            if calls["n"] == 1:
                raise Exception("HTTP Error 429: Too Many Requests")
            return json.dumps({"response": {"body": {"items": {"item": [{"t": "1", "u": "2"}]}, "totalCount": 1}}})
        a = {"id": "1", "name": "가", "url": "https://x/a", "src": "s"}
        orig = kcisa.time.sleep
        kcisa.time.sleep = lambda s: None
        try:
            self.assertTrue(kcisa.probe(a, "K1", get))
        finally:
            kcisa.time.sleep = orig
        self.assertEqual(calls["n"], 2)
