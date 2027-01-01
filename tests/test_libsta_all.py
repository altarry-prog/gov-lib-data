import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))


class TKinds(unittest.TestCase):
    def test_small_library_drops_address(self):
        import tempfile, csv as _c, os as _o, datetime as _d
        import libsta_all as L
        def get(name, params):
            assert params["libGubun"] == "LIBTYPE000002003"
            if params.get("city") == "부천시" and params["page"] == 1:
                return {"result": {"list": [{"도서관일련번호": "9", "도서관명": "어느 작은도서관", "주소": "부천시 어느 아파트 101동", "ZIP": "14500", "전화번호": "032", "연간대출도서수": "10"}]}}
            return {"result": {"list": []}}
        with tempfile.TemporaryDirectory() as d:
            _o.makedirs(_o.path.join(d, "data", "population"))
            with open(_o.path.join(d, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = _c.DictWriter(f, fieldnames=["시도", "시군구"]); w.writeheader(); w.writerow({"시도": "경기도", "시군구": "부천시"})
            m = L.run([2024], root=d, get=get, today=_d.date(2026, 12, 7), log=lambda *a: None, kind="small")
            p = _o.path.join(d, "data", "libsta_small", "2024", "경기-부천시.csv")
            row = next(_c.DictReader(open(p, encoding="utf-8-sig")))
            self.assertNotIn("주소", row); self.assertNotIn("ZIP", row); self.assertNotIn("전화번호", row)
            self.assertEqual(row["연간대출도서수"], "10")
            self.assertIn("작은도서관", m["자료"])

    def test_remembers_empty_and_failed(self):
        """빈 곳은 다시 묻지 않고, 망 오류가 이어져도 다음 해로 넘어가 끝까지 간다"""
        import tempfile, datetime as _d
        import libsta_all as L
        calls = []

        def get(name, params):
            if params["city"]:
                calls.append((params["year"], params["city"]))
            if params["year"] == 2022 and params["city"]:
                return {"result": {"list": []}}
            if params["year"] == 2023:
                raise OSError("HTTP Error 502: Proxy Error")   # 망 오류(400 은 '원천이 안 주는 해'로 따로 봄 — 아래 TNoYear)
            return {"result": {"list": [{"도서관일련번호": params["region"] + (params["city"] or "x")}]}} if params["page"] == 1 else {"result": {"list": []}}
        slept, L.time.sleep = L.time.sleep, lambda *a: None
        try:
            with tempfile.TemporaryDirectory() as d:
                kw = dict(root=d, get=get, log=lambda *a: None, kind="small")
                m = L.run([2022, 2023, 2024], today=_d.date(2026, 12, 8), **kw)
                n = len(L.places(d)) - 1   # 세종은 시군구 없이 묻는다(2026-12-24)
                self.assertEqual(sum(1 for y, _ in calls if y == 2022), n)
                self.assertEqual(sum(1 for y, _ in calls if y == 2023), 12)
                self.assertEqual(sum(1 for y, _ in calls if y == 2024), n)
                self.assertIn("일부", m["상태"])
                first = {c for y, c in calls if y == 2023}
                calls.clear()
                m = L.run([2022, 2023, 2024], today=_d.date(2026, 12, 9), **kw)
                self.assertEqual({y for y, _ in calls}, {2023})
                self.assertEqual(m["자료 없음"], n)
                self.assertNotEqual({c for _, c in calls}, first)   # 안 해 본 곳부터
                calls.clear()
                L.run([2022], today=_d.date(2027, 1, 20), **kw)
                self.assertEqual(len(calls), n)   # 30일 지나면 다시
        finally:
            L.time.sleep = slept


class TCount(unittest.TestCase):
    """2026-12-17: 받음+없음이 전체를 넘던 셈(공공 940/936), 시도 전체 한 번 실패로 '일부', 다시 받기에 밀린 안 받은 곳"""

    def setUp(self):
        import libsta_all as L
        self.L = L
        self.slept, L.time.sleep = L.time.sleep, (lambda *a: None)

    def tearDown(self):
        self.L.time.sleep = self.slept

    def test_new_host(self):
        self.assertTrue(self.L.BASE.startswith("https://www.mcst.go.kr/libsta/nlstatapi/"))

    def test_counts_cells_not_files_and_province_fail_is_success(self):
        import tempfile, datetime as _d, os as _o
        L = self.L

        def get(name, params):
            if not params["city"]:
                if params["region"] == "광주":
                    raise OSError("HTTP Error 404")   # 시도 전체 확인 한 번 실패(망 오류)
                # 시군구 파일에 안 든 도서관 하나 → (시군구 미확인) 파일이 생김
                return {"result": {"list": [{"도서관일련번호": "zz-" + params["region"]}]}} if params["page"] == 1 else {"result": {"list": []}}
            if params["city"] == "동구":
                return {"result": {"list": []}}   # 자료 없음
            return {"result": {"list": [{"도서관일련번호": params["region"] + params["city"]}]}} if params["page"] == 1 else {"result": {"list": []}}
        with tempfile.TemporaryDirectory() as d:
            m = L.run([2022], root=d, get=get, today=_d.date(2026, 12, 17), log=lambda *a: None, kind="small")
            n = len(L.places(d))
            self.assertTrue(any(f.endswith(L.OTHER + ".csv") for f in _o.listdir(_o.path.join(d, "data", "libsta_small", "2022"))))
            self.assertEqual(m["받은 (연도,시군구)"] + m["자료 없음"], n)
            self.assertEqual(m["남은 (연도,시군구)"], 0)
            self.assertTrue(m["상태"].startswith("성공"))
            self.assertTrue(any("시도 전체" in f for f in m["실패"]))

    def test_missing_places_before_refresh(self):
        import tempfile, datetime as _d
        L = self.L
        calls = []

        def get(name, params):
            if params["city"]:
                calls.append((params["year"], params["city"]))
            return {"result": {"list": [{"도서관일련번호": f"{params['year']}{params['region']}{params['city']}"}]}} if params["page"] == 1 else {"result": {"list": []}}
        with tempfile.TemporaryDirectory() as d:
            kw = dict(root=d, log=lambda *a: None, kind="small", today=_d.date(2026, 12, 17))
            L.run([2025], get=get, **kw)          # 2025(최근 해) 모두 받음
            calls.clear()
            m = L.run([2024, 2025], get=get, **kw)
            n = len(L.places(d))
            self.assertEqual({y for y, _ in calls[:n - 1]}, {2024})   # 안 받은 2024 먼저, 다시 받는 2025 는 뒤
            self.assertEqual(m["이번에 새로 받음"], n)


class TLeft(unittest.TestCase):
    def test_sums_all_kinds(self):
        import tempfile, json as _j, os as _o
        import libsta_left as LL
        with tempfile.TemporaryDirectory() as d:
            for f, m in {"libsta": {"남은 (연도,시군구)": 0, "이번에 새로 받음": 0},
                         "libsta_small": {"남은 (연도,시군구)": 468, "이번에 새로 받음": 3},
                         "libsta_disabled": {"전체 (연도,시군구)": 936, "받은 (연도,시군구)": 56, "자료 없음": 881}}.items():
                _o.makedirs(_o.path.join(d, "data", f))
                _j.dump(m, open(_o.path.join(d, "data", f, "meta.json"), "w", encoding="utf-8"))
            self.assertEqual(LL.left_and_new(d), (468, 3))   # 옛 meta 셈 겹침(-1)은 0 으로


if __name__ == "__main__":
    unittest.main()


class TBudget(unittest.TestCase):
    def test_slow_server_stops_at_budget_and_saves(self):
        """응답이 느려도 요청마다 시간 예산을 봐서 넘지 않고, 멈춘 곳은 실패로 치지 않고 받은 것과 _tried.json 을 남긴다"""
        import tempfile, json as _j, os as _o, datetime as _d
        import libsta_all as L
        clock = [1000.0]
        calls = []

        def get(name, params):
            calls.append(params["city"])
            clock[0] += 50   # 한 번에 50초 걸리는 느린 원천, 쪽이 길게 이어짐(한 곳이 수십 번 요청)
            return {"result": {"list": [{"도서관일련번호": f"{params['city']}-{params['page']}-{i}"} for i in range(100)]}}
        slept, tm = L.time.sleep, L.time.time
        L.time.sleep, L.time.time = (lambda *a: None), (lambda: clock[0])
        try:
            with tempfile.TemporaryDirectory() as d:
                m = L.run([2024], root=d, get=get, minutes=3, today=_d.date(2026, 12, 16), log=lambda *a: None, kind="small")
                self.assertLessEqual(clock[0] - 1000.0, 3 * 60 + 50)   # 예산 + 요청 한 번까지만
                self.assertLess(len(calls), len(L.places(d)))
                self.assertFalse([f for f in m.get("실패", []) if "OutOfTime" in f or f.endswith(": ")])
                self.assertTrue(_o.path.exists(_o.path.join(d, "data", "libsta_small", "_tried.json")))
                self.assertIn("일부", m["상태"])
        finally:
            L.time.sleep, L.time.time = slept, tm


class TNoYear(unittest.TestCase):
    """2026-12-18: 작은도서관 2023·2025 가 시군구·시도 전체 모두 HTTP 400 이라 354/936 에서 이레 멈춤"""

    def setUp(self):
        import libsta_all as L
        self.L = L
        self.slept, L.time.sleep = L.time.sleep, (lambda *a: None)

    def tearDown(self):
        self.L.time.sleep = self.slept

    def _get(self, calls, err):
        def get(name, params):
            calls.append((params["year"], params["region"], params["city"]))
            if params["year"] == 2023:
                raise OSError(err)
            return {"result": {"list": [{"도서관일련번호": params["region"] + params["city"]}]}} if params["page"] == 1 else {"result": {"list": []}}
        return get

    def test_year_400_is_skipped_and_not_left(self):
        import tempfile, datetime as _d
        L, calls = self.L, []
        with tempfile.TemporaryDirectory() as d:
            kw = dict(root=d, get=self._get(calls, "HTTP Error 400: 400"), log=lambda *a: None, kind="small")
            m = L.run([2022, 2023], today=_d.date(2026, 12, 18), **kw)
            n = len(L.places(d))
            self.assertEqual(sum(1 for y, _, _ in calls if y == 2023), 2)   # 시도 둘만 물어봄
            self.assertEqual(m["남은 (연도,시군구)"], 0)
            self.assertEqual(m["받은 (연도,시군구)"], n)
            self.assertEqual(m["원천이 안 주는 해"]["해"], [2023])
            self.assertIn("원천이 안 준 해 2023", m["상태"])
            self.assertTrue(m["상태"].startswith("성공"))
            calls.clear()
            L.run([2022, 2023], today=_d.date(2026, 12, 19), **kw)
            self.assertFalse(any(y == 2023 for y, _, _ in calls))   # 30일 안에는 묻지 않음
            calls.clear()
            L.run([2022, 2023], today=_d.date(2027, 1, 20), **kw)
            self.assertEqual(sum(1 for y, _, _ in calls if y == 2023), 2)   # 30일 지나면 다시 확인

    def test_network_error_is_not_no_year(self):
        """망 오류(시간 초과)는 '원천이 안 주는 해'로 치지 않고 끝까지 간다"""
        import tempfile, datetime as _d
        L, calls = self.L, []
        with tempfile.TemporaryDirectory() as d:
            m = L.run([2022, 2023], root=d, get=self._get(calls, "<urlopen error timed out>"), today=_d.date(2026, 12, 18), log=lambda *a: None, kind="small")
            self.assertEqual(m["원천이 안 주는 해"], {})
            self.assertGreater(m["남은 (연도,시군구)"], 0)
            self.assertIn("일부", m["상태"])

    def test_year_with_some_files_is_not_probed(self):
        import tempfile, datetime as _d, os as _o
        L, calls = self.L, []
        with tempfile.TemporaryDirectory() as d:
            _o.makedirs(_o.path.join(d, "data", "libsta_small", "2023"))
            s, g = L.places(d)[0]
            open(_o.path.join(d, "data", "libsta_small", "2023", f"{s}-{g}.csv"), "w", encoding="utf-8-sig").write("도서관일련번호\n1\n")
            m = L.run([2023], root=d, get=self._get(calls, "HTTP Error 400: 400"), today=_d.date(2026, 12, 18), log=lambda *a: None, kind="small")
            self.assertEqual(m["원천이 안 주는 해"], {})


class TLongRegion(unittest.TestCase):
    """2026-12-19: 작은도서관 2024 '지역' 칸이 긴 이름(경상남도 등)이라 '경남' 으로는 0관 → 여섯 도가 '빈 곳'으로 닫힘"""

    def setUp(self):
        import libsta_all as L
        self.L = L
        self.slept, L.time.sleep = L.time.sleep, (lambda *a: None)

    def tearDown(self):
        self.L.time.sleep = self.slept

    def _get(self, calls, long_ok=True, fail_probe=False):
        def get(name, params):
            calls.append((params["year"], params["region"], params["city"]))
            if fail_probe and not params["city"]:
                raise OSError("<urlopen error timed out>")
            if params["page"] != 1:
                return {"result": {"list": []}}
            r = params["region"]
            if params["year"] == 2024 and (r == "전남" or (r == "전라남도" and not long_ok)):
                return {"result": {"list": []}}   # 짧은 이름으로는 0관
            return {"result": {"list": [{"도서관일련번호": r + params["city"]}]}}
        return get

    def _stale(self, d, L):
        import json as _j, os as _o
        _o.makedirs(_o.path.join(d, "data", "libsta_small"), exist_ok=True)
        t = {f"2024 전남 {g}": ["빈 곳", "2026-12-08"] for s, g in L.places(d) if s == "전남"}
        _j.dump(t, open(_o.path.join(d, "data", "libsta_small", "_tried.json"), "w", encoding="utf-8"))

    def test_stale_empty_province_retried_with_long_name(self):
        import tempfile, datetime as _d, os as _o, json as _j
        L, calls = self.L, []
        with tempfile.TemporaryDirectory() as d:
            self._stale(d, L)
            m = L.run([2024], root=d, get=self._get(calls), today=_d.date(2026, 12, 19), log=lambda *a: None, kind="small")
            jn = [g for s, g in L.places(d) if s == "전남"]
            for g in jn:
                self.assertTrue(_o.path.exists(_o.path.join(d, "data", "libsta_small", "2024", f"전남-{g}.csv")), g)
            self.assertEqual(m["남은 (연도,시군구)"], 0)
            self.assertEqual(m["빠진 도"], {})
            self.assertEqual(m["기준일"], "2024년 실적")
            self.assertEqual(m["연도별 받은 관 수(시도 전체 기준)"]["2024"]["전남"], 1)
            t = _j.load(open(_o.path.join(d, "data", "libsta_small", "_tried.json"), encoding="utf-8"))
            self.assertEqual(t["2024 전남 *"][:2], ["이름", "전라남도"])
            # 이름이 정해진 뒤에는 짧은 이름으로 시군구를 다시 묻지 않음
            self.assertEqual(sum(1 for y, r, c in calls if r == "전남" and c), 1)

    def test_year_without_any_file_is_not_in_basis(self):
        """2027-01-01: 새해에 아직 한 곳도 못 받은 해가 '받은 해'로 적혔다."""
        import tempfile, datetime as _d
        ok = self._get([])

        def get(name, params):
            if params["year"] == 2026:
                raise OSError("timed out")
            return ok(name, params)
        with tempfile.TemporaryDirectory() as d:
            self._stale(d, self.L)
            m = self.L.run([2024, 2026], root=d, get=get, today=_d.date(2027, 1, 1), log=lambda *a: None, kind="small")
            self.assertEqual(m["기준일"], "2024년 실적")
            self.assertGreater(m["남은 (연도,시군구)"], 0)

    def test_province_empty_is_left_not_closed(self):
        import tempfile, datetime as _d, os as _o, json as _j
        L, calls = self.L, []
        with tempfile.TemporaryDirectory() as d:
            self._stale(d, L)
            kw = dict(root=d, get=self._get(calls, long_ok=False), log=lambda *a: None, kind="small")
            m = L.run([2022, 2024], today=_d.date(2026, 12, 19), **kw)
            nj = sum(1 for s, _ in L.places(d) if s == "전남")
            self.assertEqual(m["남은 (연도,시군구)"], nj)
            self.assertIn("일부", m["상태"])
            self.assertIn("2024 빠진 도 전남", m["상태"])
            self.assertEqual(m["빠진 도"], {"2024": ["전남"]})
            self.assertIn("2024 빠진 도 전남", m["기준일"])
            self.assertTrue(m["기준일"].startswith("2022·2024년 실적"))
            t = _j.load(open(_o.path.join(d, "data", "libsta_small", "_tried.json"), encoding="utf-8"))
            self.assertEqual(t["2024 전남 *"][0], "도 전체 빈")
            # 시군구마다 다시 묻지 않음(첫 곳 한 번 + 시도 전체 물음)
            self.assertEqual(sum(1 for y, r, c in calls if y == 2024 and r in ("전남", "전라남도") and c), 1)
            calls.clear()
            m = L.run([2022, 2024], today=_d.date(2026, 12, 20), **kw)   # 다음 날도 닫지 않고 다시 확인
            self.assertTrue(any(y == 2024 and r == "전라남도" for y, r, c in calls))
            self.assertEqual(m["남은 (연도,시군구)"], nj)

    def test_probe_network_error_goes_to_end(self):
        """시도 전체 물음이 망 오류여도 멈추지 않고 끝까지 간다(빈 곳으로 닫지도 않음)"""
        import tempfile, datetime as _d
        L, calls = self.L, []
        with tempfile.TemporaryDirectory() as d:
            self._stale(d, L)
            m = L.run([2024], root=d, get=self._get(calls, fail_probe=True), today=_d.date(2026, 12, 19), log=lambda *a: None, kind="small")
            self.assertIn("일부", m["상태"])
            self.assertGreater(m["남은 (연도,시군구)"], 0)
            self.assertTrue(any("전남" in f for f in m["실패"]))
            self.assertTrue(any(c for y, r, c in calls if r == "광주"))   # 다른 도는 그대로 받음


class TEmptyYear(unittest.TestCase):
    """2026-12-23: 장애인도서관 2022·2025 는 시도 전체를 물어도 모두 0관인데 여덟 도 244칸이 날마다 '남은 것'으로 남음"""

    def _run(self, fail=None, days=(23,)):
        import tempfile, datetime as _d
        import libsta_all as L
        calls, out = [], []

        def get(name, params):
            calls.append((params["year"], params["region"], params["city"]))
            if fail and params["year"] == 2022 and params["region"] == fail and not params["city"]:
                raise OSError("timed out")
            if params["page"] != 1 or params["year"] == 2022:
                return {"result": {"list": []}}
            return {"result": {"list": [{"도서관일련번호": params["region"] + params["city"]}]}}
        slept, L.time.sleep = L.time.sleep, lambda *a: None
        try:
            with tempfile.TemporaryDirectory() as d:
                for day in days:
                    calls.clear()
                    m = L.run([2022, 2023], root=d, get=get, today=_d.date(2026, 12, 1) + _d.timedelta(days=day - 1), log=lambda *a: None, kind="disabled")
                    out.append((m, sum(1 for y, _, _ in calls if y == 2022), len(L.places(d))))
        finally:
            L.time.sleep = slept
        return out

    def test_all_zero_year_closed_for_30_days(self):
        (m, n1, n), (_, n2, _), (_, n3, _) = self._run(days=(23, 24, 60))
        self.assertEqual((m["남은 (연도,시군구)"], m["빠진 도"], m["원천이 안 주는 해"]["해"]), (0, {}, [2022]))
        self.assertEqual(m["받은 (연도,시군구)"] + m["자료 없음"] + m["원천이 안 주는 해"]["(연도,시군구)"], 2 * n)
        self.assertIn("시도 전체 0관", m["상태"])
        self.assertTrue(n1 > 0 and n2 == 0 and n3 > 0)      # 다음 날은 안 묻고, 30일 지나면 다시 묻는다

    def test_province_cut_keeps_last_count(self):
        """2026-12-27: 서울 하나가 끊기자 2024년 합계가 31 → 21관으로 줄어든 것처럼 보였다."""
        import tempfile, datetime as _d
        import libsta_all as L
        cut = []

        def get(name, params):
            if params["region"] in cut and not params["city"]:
                raise OSError("Remote end closed connection without response")
            return {"result": {"list": [{"도서관일련번호": params["region"] + params["city"]}] if params["page"] == 1 else []}}
        slept, L.time.sleep = L.time.sleep, lambda *a: None
        key = "연도별 받은 관 수(시도 전체 기준)"
        try:
            with tempfile.TemporaryDirectory() as d:
                go = lambda day: L.run([2023], root=d, get=get, today=_d.date(2026, 12, day), log=lambda *a: None, kind="disabled")
                a = go(1)
                cut.append("인천")
                b = go(2)
                c = go(3)      # 이틀 이어서 끊겨도 남는다
        finally:
            L.time.sleep = slept
        self.assertGreater(a[key]["2023"]["인천"], 0)
        self.assertEqual((a[key], a[key]), (b[key], c[key]))
        self.assertEqual((b["앞 실행의 관 수를 그대로 둔 도"], "앞 실행의 관 수를 그대로 둔 도" in a), ({"2023": ["인천"]}, False))
        self.assertTrue(any("인천 (시도 전체)" in f for f in b["실패"]))

    def test_one_province_error_keeps_year_open(self):
        (m, _, _), = self._run(fail="인천")                   # 망 오류가 하나라도 있으면 0관으로 닫지 않는다(끝까지는 간다)
        self.assertEqual(m["원천이 안 주는 해"], {})
        self.assertGreater(m["남은 (연도,시군구)"], 0)
        self.assertGreater(m["받은 (연도,시군구)"], 0)



class TArea(unittest.TestCase):
    def test_alias_and_wrong_city(self):
        import libsta_all as L
        L.check_area({"지역": "경기도", "시군구": "부천시 원미구"}, "경기", "부천시")
        L.check_area({"지역": "전라북도"}, "전북", "")
        with self.assertRaises(ValueError):
            L.check_area({"지역": "광주광역시"}, "경기", "광주시")
        with self.assertRaises(ValueError):
            L.check_area({"시군구": "부천시"}, "경기", "수원시")

    def test_duplicates(self):
        import libsta_all as L
        row = {"libCode": 3}
        self.assertEqual(L.checked([row, row], "경기", ""), [row])
        self.assertEqual(L.code(row), L.code({"도서관일련번호": " 3 "}))
        with self.assertRaises(ValueError):
            L.checked([row, dict(row, 값=1)], "경기", "")

    def test_cached(self):
        import tempfile, libsta_all as L
        from pathlib import Path
        from collections import Counter
        with tempfile.TemporaryDirectory() as d:
            for city in ("부천시", "수원시", L.OTHER):
                Path(d, f"경기-{city}.csv").write_text("libCode\n1\n", encoding="utf8")
            stats = Counter()
            numbers = dict(L.counts(d, 2025, stats))
            self.assertEqual(sum(numbers.values()), 1)
            self.assertEqual(numbers["경기", L.OTHER], 1)
            self.assertEqual(stats["시군구 충돌"], 1)
            Path(d, "서울-중구.csv").write_text("libCode\n1\n", encoding="utf8")
            self.assertEqual(sum(dict(L.counts(d, 2025, stats)).values()), 1)   # 시도가 갈려도 멈추지 않고 한 번만 센다

    def test_page_limit(self):
        import libsta_all as L
        from unittest.mock import patch
        with patch.object(L.time, "sleep"), self.assertRaises(ValueError):
            L.stat(2025, "경기", "", get=lambda *_: [{"libCode": 1}], size=1)

    def test_missing_code(self):
        import libsta_all as L
        with self.assertRaises(ValueError):
            L.checked([{"libCode": " "}], "경기", "")


class TNeighbor(unittest.TestCase):
    """2026-12-24: '서구'에 달서구, '양주시'에 남양주시가 섞여 옴 · 공공도서관에 어린이도서관 107관 빠짐 · 검사 하나에 집계 전체 멈춤"""

    def setUp(self):
        import libsta_all as L
        self.L = L
        self.slept, L.time.sleep = L.time.sleep, (lambda *a: None)

    def tearDown(self):
        self.L.time.sleep = self.slept

    def _ref(self, d, year=2024):
        import csv, gzip, os
        p = os.path.join(d, "data", "libsta_ref", "tables")
        os.makedirs(p)
        with gzip.open(os.path.join(p, f"{year}_원자료_분석용.csv.gz"), "wt", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["도서관명", "구분", "지역", "시군구", "도서관코드"])
            w.writerows([["가", "공공(일반)", "대구", "서구", "1"], ["나", "공공(일반)", "대구", "달서구", "2"], ["다", "공공(어린이)", "대구", "서구", "3"],
                         ["라", "공공(일반)", "인천", "서구", "4"], ["마", "공공(일반)", "강원", "영월군", "5"]])

    def test_neighbor_rows_dropped_not_whole_place(self):
        L = self.L
        rows = [{"지역": "대구", "시군구": "달서구", "도서관명": "나"}, {"지역": "대구", "시군구": "서구", "도서관명": "가"}]
        self.assertEqual([r["도서관명"] for r in L.checked(rows, "대구", "서구")], ["가"])
        self.assertEqual(L.checked(rows[:1], "대구", "서구"), [])          # 이웃 것만 오면 빈 곳
        with self.assertRaises(ValueError):
            L.checked([{"지역": "서울", "시군구": "서구", "도서관명": "x"}], "대구", "서구")   # 모두 다른 시도면 잘못 온 답

    def test_old_files_cleaned_without_refetch(self):
        """번호 칸이 없는 표: 섞인 줄만 빠지고, 세종 두 파일은 하나로, 비워진 파일은 머리글만 남는다"""
        import csv, os, tempfile
        L = self.L
        with tempfile.TemporaryDirectory() as d:
            def put(fn, rows):
                L.write_rows(os.path.join(d, fn), [dict(zip(("지역", "시군구", "도서관명"), r)) for r in rows])
            put("경기-양주시.csv", [("경기", "양주시", "a"), ("경기", "남양주시", "b")])
            put("경기-남양주시.csv", [("경기", "남양주시", "b")])
            put("대구-서구.csv", [("대구", "달서구", "c")])
            put("세종-.csv", [("세종", "세종시", "s"), ("세종", "세종시", "t")])
            put("세종-세종시.csv", [("세종", "세종시", "s")])
            self.assertEqual(L.clean_files(d), 3)
            self.assertEqual(L.clean_files(d), 0)      # 다시 해도 그대로
            self.assertTrue(os.path.exists(os.path.join(d, "대구-서구.csv")))
            got = dict(L.counts(d, "2022", {"번호 없음": 0, "중복 행": 0, "시군구 충돌": 0}))
            self.assertEqual(got, {("경기", "양주시"): 1, ("경기", "남양주시"): 1, ("대구", "서구"): 0, ("세종", "세종시"): 2})

    def test_public_uses_published_table(self):
        """지역 칸이 없는 공공도서관: 결과표로 소속을 가리고 어린이도서관까지 센다. 시도 하나가 망 오류여도 끝까지"""
        import csv, datetime as _d, os, tempfile
        L = self.L

        def get(name, params):
            r, c = params["region"], params["city"]
            if r == "부산":
                raise OSError("timed out")
            rows = {("대구", "서구"): ["1", "2"], ("대구", "달서구"): ["2"], ("인천", "서해구"): ["4"], ("강원", "태백시"): ["5"], ("강원", "영월군"): ["5"]}.get((r, c), [])
            return {"result": {"list": [{"libCode": k, "값": 1} for k in rows] if params["page"] == 1 else []}}
        with tempfile.TemporaryDirectory() as d:
            self._ref(d)
            os.makedirs(os.path.join(d, "data", "population"))
            with open(os.path.join(d, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,시군구\n대구광역시,서구\n대구광역시,달서구\n인천광역시,서해구\n강원특별자치도,태백시\n강원특별자치도,영월군\n부산광역시,중구\n")
            m = L.run([2024], root=d, get=get, today=_d.date(2026, 12, 24), log=lambda *a: None)
            y = os.path.join(d, "data", "libsta", "2024")
            with open(os.path.join(y, "대구-서구.csv"), encoding="utf-8-sig") as f:
                self.assertEqual([r["libCode"] for r in csv.DictReader(f)], ["1"])
            self.assertTrue(os.path.exists(os.path.join(y, "인천-서해구.csv")))     # 결과표의 '서구' = 지금의 서해구
            self.assertFalse(os.path.exists(os.path.join(y, "강원-태백시.csv")))
            with open(os.path.join(d, "data", "libsta", "by_sigungu.csv"), encoding="utf-8-sig") as f:
                got = {(r["시도"], r["시군구"]): r["값"] for r in csv.DictReader(f) if r["항목"] == "공공도서관 수(국가도서관통계)"}
            self.assertEqual(got, {("대구", "서구"): "2", ("대구", "달서구"): "1", ("인천", "서구"): "1", ("강원", "영월군"): "1"})
            self.assertEqual(m["결과표로 센 관 수"]["2024"]["어린이"], 1)
            self.assertTrue(any("부산" in f for f in m["실패"]))

    def test_no_published_table_is_partial(self):
        import datetime as _d, tempfile
        L = self.L
        with tempfile.TemporaryDirectory() as d:
            m = L.run([2024], root=d, get=lambda n, p: {"result": {"list": [{"libCode": p["region"] + p["city"]}] if p["page"] == 1 else []}},
                      today=_d.date(2026, 12, 24), log=lambda *a: None)
            self.assertTrue(m["상태"].startswith("일부(어린이도서관 빠짐: 2024년"))
