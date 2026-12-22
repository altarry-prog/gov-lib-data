import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import re
import kcisa  # noqa: E402
K = kcisa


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


class TBig(unittest.TestCase):
    def test_targets_big_run_survives_429_and_merge(self):
        import tempfile, gzip, csv as _csv
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "_check"))
            chk = os.path.join(d, "data", "_check", "kcisa.json")
            json.dump({"결과": {"82": {"상태": "일부", "비고": "페이지 한도 60쪽 도달 / 30000/334187건"},
                              "92": {"상태": "성공"}, "548": {"상태": "일부", "비고": "5쪽에서 끊김: HTTP Error 429"}}}, open(chk, "w"))
            self.assertEqual(K.big_targets(chk), ["82", "548"])
            cat = os.path.join(d, "cat.json")
            json.dump({"apis": [{"id": "82", "name": "큰 자료", "url": "https://x.test/api", "src": "https://x.test"}]}, open(cat, "w"))
            calls = {"n": 0}

            def get(url, timeout=60):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("HTTP Error 429: Too Many Requests")
                page = int(re.search(r"pageNo=(\d+)", url).group(1))
                items = [{"title": f"t{page}-{i}", "addr": "경기도 부천시"} for i in range(500)] if page <= 300 else []
                return json.dumps({"response": {"body": {"totalCount": 150000, "items": {"item": items}}}})
            old = (K.CAT, K.match, K.quick_get, os.environ.get("KCISA_KEYS"))
            K.CAT, K.match, K.quick_get = cat, (lambda apis, keys, log=print: {"82": 0}), get
            os.environ["KCISA_KEYS"] = "abcd1234abcd1234abcd1234"
            try:
                import time as _t
                sl, _t.sleep = _t.sleep, lambda s: None
                r = K.run_big("82", log=lambda *a: None, root=d)
            finally:
                _t.sleep = sl
                K.CAT, K.match, K.quick_get = old[:3]
                os.environ.pop("KCISA_KEYS", None) if old[3] is None else os.environ.__setitem__("KCISA_KEYS", old[3])
            self.assertEqual(r["건수"], 150000)
            self.assertTrue(K.is_big("82", root=d))
            n = sum(1 for _ in _csv.reader(gzip.open(os.path.join(d, "data", "kcisa-82", "list.csv.gz"), "rt", encoding="utf-8-sig")))
            self.assertEqual(n, 150001)
            self.assertEqual(K.merge_big(root=d), 1)
            self.assertEqual(json.load(open(chk))["결과"]["82"]["건수"], 150000)


class TBigMergeKeep(unittest.TestCase):
    def test_merge_keeps_partial_when_key_probe_failed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "_check", "kcisa_big"))
            chk = os.path.join(d, "data", "_check", "kcisa.json")
            json.dump({"결과": {"54": {"자료": "박물관", "상태": "일부", "건수": 30000, "비고": "페이지 한도 60쪽 도달 / 30000/560021건"},
                              "57": {"자료": "전주", "상태": "일부", "건수": 30000, "비고": "페이지 한도 60쪽 도달"},
                              "9": {"자료": "새것", "상태": "일부"}}}, open(chk, "w"))
            big = os.path.join(d, "data", "_check", "kcisa_big")
            json.dump({"자료": "박물관", "상태": "맞는 키 없음"}, open(os.path.join(big, "54.json"), "w"))
            json.dump({"자료": "전주", "상태": "성공", "건수": 303127, "비고": "303127/303127건"}, open(os.path.join(big, "57.json"), "w"))
            json.dump({"자료": "새것", "상태": "오류", "비고": "x"}, open(os.path.join(big, "9.json"), "w"))
            self.assertEqual(K.merge_big(root=d), 3)
            res = json.load(open(chk))["결과"]
            self.assertEqual(res["54"]["상태"], "일부")
            self.assertEqual(res["54"]["건수"], 30000)
            self.assertIn("맞는 키 없음(앞선 결과 유지)", res["54"]["비고"])
            self.assertEqual(res["57"]["건수"], 303127)
            self.assertEqual(res["9"]["상태"], "오류")      # 앞선 건수가 없으면 새 결과 그대로
            self.assertIn("54", K.big_targets(chk))         # 다음 달 대상에서 빠지지 않음

    def test_targets_include_kept_partial(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            chk = os.path.join(d, "kcisa.json")
            json.dump({"결과": {"540": {"상태": "일부(앞선 정리본 유지)", "비고": "584쪽에서 끊김: HTTP Error 504: Gateway Timeout"},
                              "380": {"상태": "일부(앞선 정리본 유지)", "비고": "페이지 한도 60쪽 도달"},
                              "56": {"상태": "일부", "비고": "666쪽에서 시간 한도로 멈춤"},
                              "92": {"상태": "성공", "비고": "끊김"}}}, open(chk, "w"))
            self.assertEqual(K.big_targets(chk), ["56", "380", "540"])   # 2026-12-22: 이어받기가 생겨 '시간 한도'도 대상


class TKcisaSlow(unittest.TestCase):
    def test_probe_waits_once_more_on_timeout(self):
        calls = {"n": 0}
        def get(url):   # 12-12: 느린 원천은 맞는 키라도 첫 시도가 시간 초과 → 한 번 더
            calls["n"] += 1
            if calls["n"] == 1:
                raise Exception("The read operation timed out")
            return json.dumps({"response": {"body": {"items": {"item": [{"t": "1", "u": "2"}]}, "totalCount": 1}}})
        a = {"id": "1", "name": "가", "url": "https://x/a", "src": "s"}
        self.assertTrue(kcisa.probe(a, "K1", get))
        self.assertEqual(calls["n"], 2)

    def test_probe_wrong_key_fails_fast(self):
        calls = {"n": 0}
        def get(url):
            calls["n"] += 1
            raise Exception("HTTP Error 403: Forbidden")
        self.assertFalse(kcisa.probe({"id": "1", "name": "가", "url": "https://x/a", "src": "s"}, "K1", get))
        self.assertEqual(calls["n"], 1)


class TBigSkipPage(unittest.TestCase):
    def test_big_job_skips_one_bad_page(self):
        # 2026-12-14: 540 이 같은 쪽 504 로 두 번 멈춤 — 큰 자료는 끊긴 쪽만 건너뛰고 끝까지 간다
        import culture_api as ca
        job = K.job_of({"id": "540", "name": "큰 자료", "url": "https://x.test/api", "src": "https://x.test"}, big=True)
        self.assertTrue(job.get("skip_pages"))
        self.assertFalse(K.job_of({"id": "1", "name": "작은", "url": "https://x.test/a", "src": "s"}).get("skip_pages"))
        job["key"] = "T_KCISA_SKIP_KEY"
        os.environ["T_KCISA_SKIP_KEY"] = "abcd1234abcd1234abcd1234"

        def get(url, timeout=60):
            page = int(re.search(r"pageNo=(\d+)", url).group(1))
            if page == 3:
                raise OSError("HTTP Error 504: Gateway Timeout")
            items = [{"title": f"t{page}-{i}", "addr": "경기도 부천시"} for i in range(500)] if page <= 5 else []
            return json.dumps({"response": {"body": {"totalCount": 2500, "items": {"item": items}}}})
        try:
            res = ca.run_job(job, get=get, log=lambda *a: None)
        finally:
            os.environ.pop("T_KCISA_SKIP_KEY", None)
        text = json.dumps(res, ensure_ascii=False, default=str)
        self.assertIn("건너뛴 쪽 3", text)


class TPageCheck(unittest.TestCase):
    """2026-12-18: 540 이 끝까지 받았는데 서로 다른 줄이 23,346 — 쪽 넘김이 안 먹는지 원천 되풀이인지 가리기"""

    def _run(self, get, d, plan=None):
        cat = os.path.join(d, "cat.json")
        json.dump({"apis": [{"id": "540", "name": "박물관", "url": "https://x.test/api", "src": "https://x.test"}]}, open(cat, "w"))
        old = (K.CAT, K.match)
        K.CAT, K.match = cat, (lambda apis, keys, log=print: {"540": 0})
        import time as _t
        sl, _t.sleep = _t.sleep, lambda s: None
        try:
            return K.page_check("540", log=lambda *a: None, get=get, root=d, keys=["abcd1234abcd1234abcd1234"], plan=plan)
        finally:
            _t.sleep = sl
            K.CAT, K.match = old

    @staticmethod
    def _page(url):
        return int(re.search(r"pageNo=(\d+)", url).group(1)), int(re.search(r"numOfRows=(\d+)", url).group(1))

    def test_paging_ignored(self):
        import tempfile

        def get(url, timeout=60):
            p, n = self._page(url)
            return json.dumps({"response": {"body": {"items": {"item": [{"title": f"t{i}"} for i in range(n)]}}}})   # 쪽 번호 무시
        with tempfile.TemporaryDirectory() as d:
            r = self._run(get, d)
            self.assertIn("안 먹음", r["판정"])
            self.assertTrue(os.path.exists(os.path.join(d, "data", "_check", "kcisa_pagecheck", "540.json")))
            self.assertNotIn("abcd1234", open(os.path.join(d, "data", "_check", "kcisa_pagecheck", "540.json"), encoding="utf-8").read())

    def test_paging_ok_and_network_error_goes_on(self):
        import tempfile
        calls = {"n": 0}

        def get(url, timeout=60):
            calls["n"] += 1
            p, n = self._page(url)
            if p == 300 and calls["n"] == 8:
                raise OSError("<urlopen error timed out>")   # 망 오류 한 번 — 그 칸만 실패로 적고 끝까지
            return json.dumps({"response": {"body": {"items": {"item": [{"title": f"t{(p - 1) * n + i}"} for i in range(n)]}}}})
        with tempfile.TemporaryDirectory() as d:
            r = self._run(get, d)
            self.assertEqual(r["비교"]["500줄 1쪽∩2쪽"], 0)
            self.assertEqual(r["비교"]["100줄 1~5쪽 합∩500줄 1쪽"], 500)
            self.assertIn("정상", r["판정"])
            self.assertEqual(len(r["실패"]), 1)
            self.assertIn("500줄 301쪽", r["쪽"])

    def test_source_repeats_inside_page(self):
        import tempfile

        def get(url, timeout=60):
            p, n = self._page(url)
            return json.dumps({"response": {"body": {"items": {"item": [{"title": f"t{p}-{i % 20}"} for i in range(n)]}}}})
        with tempfile.TemporaryDirectory() as d:
            r = self._run(get, d)
            self.assertIn("원천 되풀이", r["판정"])
