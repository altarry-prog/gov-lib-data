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
                raise OSError("HTTP Error 400")
            return {"result": {"list": [{"도서관일련번호": params["city"] or "x"}]}} if params["page"] == 1 else {"result": {"list": []}}
        slept, L.time.sleep = L.time.sleep, lambda *a: None
        try:
            with tempfile.TemporaryDirectory() as d:
                kw = dict(root=d, get=get, log=lambda *a: None, kind="small")
                m = L.run([2022, 2023, 2024], today=_d.date(2026, 12, 8), **kw)
                n = len(L.places(d))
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
