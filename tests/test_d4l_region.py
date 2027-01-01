import csv, datetime as dt, json, os, sys, tempfile, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import d4l_region as R

AREAS = {("31", "경기"): [("31050", "부천시"), ("31060", "광명시")]}


def get(u, timeout=60):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
    if "loanItemSrch" in u:
        if q["dtl_region"] == "31060" and q["age"] == "20":
            raise OSError("끊김 KEYX")
        return json.dumps({"response": {"docs": [{"doc": {"ranking": "1", "bookname": "책", "authors": "사람이름", "publisher": "출판", "isbn13": "978", "class_no": "813.6", "loan_count": "50"}}]}})
    return json.dumps({"response": {"results": [{"result": {"readRate": 0.4, "quantity": 7}}]}})


class T(unittest.TestCase):
    def test_budget_fail_resume(self):
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=5, get=get, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((m["기준월"], m["이번 호출"]), ("2026-11", 5))
            m = R.run(out=d, key="KEYX", calls=100, get=get, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((m["조합"], m["받은 조합"], m["실패"]), (20, 19, 1))   # 한 조합 끊겨도 끝까지
            self.assertNotIn("KEYX", json.dumps(m, ensure_ascii=False))
            body = open(os.path.join(d, "loan_top.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("사람이름", body)                                        # 저자 안 남김
            rq = list(csv.DictReader(open(os.path.join(d, "read_qt.csv"), encoding="utf-8-sig")))
            self.assertTrue(any(r["칸"] == "readRate" for r in rq))

    def test_time_budget(self):
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=100, get=get, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0, minutes=0)
            self.assertEqual((m["이번 호출"], m["상태"]), (0, "일부"))   # 시간이 다 되면 받은 데까지 저장하고 끝

    def test_ip_limit_stops(self):
        n = [0]
        def g(u, timeout=60):
            n[0] += 1
            if n[0] > 3:
                return json.dumps({"response": {"error": "1일 500건 이상 요청 시 IP 등록이 필요합니다."}})
            return get(u)
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=100, get=g, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((m["이번 호출"], m["받은 조합"], m["실패"]), (4, 3, 0))   # 한도에 걸리면 그날은 멈추고 실패로 안 침

    def test_areas_retry(self):
        n = [0]
        def site(path, data=None):
            n[0] += 1
            if n[0] == 1:
                raise OSError("timed out")
            if path == "/openDataL":
                return '<input name="_csrf" value="x"><option value="31">경기</option>'
            return json.dumps([{"code": 31050, "areaName": "부천시"}])
        self.assertEqual(R.areas(site, pause=0), {("31", "경기"): [("31050", "부천시")]})   # 한 번 끊겨도 다시

    def test_area_list_falls_back(self):
        def down():
            raise OSError("timed out")
        quiet = lambda *a: None
        with self.assertRaises(OSError):
            R.area_list({}, down, quiet)                                    # 적어 둔 것도 없으면 실패로 드러낸다
        st = {}
        self.assertEqual(R.area_list(st, lambda: AREAS, quiet), (AREAS, []))
        st = json.loads(json.dumps(st))
        self.assertEqual(R.area_list(st, down, quiet), (AREAS, []))         # 통째로 못 받으면 앞 목록
        got, empty = R.area_list(st, lambda: {("31", "경기"): [], ("11", "서울"): []}, quiet)
        self.assertEqual((got[("31", "경기")], empty), (AREAS[("31", "경기")], ["서울"]))   # 한 시도만 비면 그곳만 채우고, 못 채운 곳은 알린다
        gone, _ = R.area_list(st, lambda: {("12", "통합시"): [("12010", "가구")]}, quiet)
        self.assertEqual(list(gone), [("12", "통합시")])                      # 원천에서 사라진 시도는 되살리지 않는다

    def test_missing_area_is_partial_and_list_survives_month(self):
        keep = R.areas
        try:
            with tempfile.TemporaryDirectory() as d:
                ok = lambda u, timeout=60: get(u.replace("dtl_region=31060", "dtl_region=31050"))
                R.areas = lambda: {**AREAS, ("11", "서울"): []}
                m = R.run(out=d, key="KEYX", calls=100, get=ok, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
                self.assertEqual((m["남은 조합"], m["상태"], m["지역 목록을 못 받은 시도"]), (0, "일부", ["서울"]))
                def down():
                    raise OSError("timed out")
                R.areas = down
                m = R.run(out=d, key="KEYX", calls=100, get=ok, today=dt.date(2027, 1, 3), log=lambda *a: None, wait=0)
                self.assertEqual((m["기준월"], m["받은 조합"], m["상태"]), ("2026-12", 20, "성공"))   # 달이 바뀌어도 목록은 남는다
        finally:
            R.areas = keep

    def test_source_down_stops_early(self):
        n = [0]
        def dead(u, timeout=60):
            n[0] += 1
            raise OSError("timed out")
        many = {("31", "경기"): [(str(31000 + i), f"시{i}") for i in range(5)]}
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=400, get=dead, area_map=many, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((n[0], m["상태"]), (R.CUT_STOP, "일부"))

    def go(self, d, day, calls=100, g=None, **kw):
        logs = []
        m = R.run(out=d, key="KEYX", calls=calls, get=g or get, area_map=AREAS, today=day, log=logs.append, wait=0, **kw)
        return m, "\n".join(logs)

    def test_last_month_is_kept(self):
        # 2027-01-02: 새 달을 받기 시작하며 앞 달 표(18만 줄)를 지우고, 비공개 묶음도 새 달 것으로 덮었다
        with tempfile.TemporaryDirectory() as d:
            self.go(d, dt.date(2026, 12, 8))
            before = {n: R.read_rows(os.path.join(d, n)) for n in ("loan_top.csv", "read_qt.csv")}
            m, _ = self.go(d, dt.date(2027, 1, 2), calls=3)
            self.assertEqual(R.read_rows(os.path.join(d, "loan_top-2026-11.csv")), before["loan_top.csv"])
            self.assertEqual(R.read_rows(os.path.join(d, "read_qt-2026-11.csv")), before["read_qt.csv"])
            self.assertEqual({r["기준월"] for r in R.read_rows(os.path.join(d, "loan_top.csv"))}, {"2026-12"})
            self.assertEqual(m["남아 있는 지난달"], ["2026-11"])
            self.go(d, dt.date(2027, 2, 2), calls=3)                     # 그다음 달에도 앞선 것은 그대로, 12월이 더해진다
            self.assertEqual(R.read_rows(os.path.join(d, "loan_top-2026-11.csv")), before["loan_top.csv"])
            self.assertTrue(os.path.exists(os.path.join(d, "loan_top-2026-12.csv")))

    def test_not_restored_stops(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(d, dt.date(2026, 12, 8))
            os.remove(os.path.join(d, "loan_top.csv"))
            was = open(os.path.join(d, "_state.json"), encoding="utf-8").read()
            with self.assertRaises(SystemExit):
                self.go(d, dt.date(2026, 12, 9))
            self.assertFalse(os.path.exists(os.path.join(d, "loan_top.csv")))   # 몇 줄짜리 표로 앞선 묶음을 덮지 않게 아무것도 안 쓴다
            self.assertEqual(open(os.path.join(d, "_state.json"), encoding="utf-8").read(), was)

    def test_refill_lost_month_with_leftover_calls(self):
        asked = []

        def g(u, timeout=60):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            asked.append((q.get("startDt"), q.get("endDt")))
            return get(u.replace("dtl_region=31060", "dtl_region=31050"))
        day = dt.date(2027, 1, 2)
        with tempfile.TemporaryDirectory() as d:
            self.go(d, day, calls=15, g=g)
            self.assertNotIn(("2026-11-01", "2026-11-30"), asked)         # 그달 것이 먼저
            m, _ = self.go(d, day, calls=10, g=g)                         # 남은 5 로 12월을 마치고 5 는 11월
            self.assertEqual((m["상태"], m["이번 호출"], asked.count(("2026-11-01", "2026-11-30"))), ("성공", 10, 5))
            m, _ = self.go(d, day, g=g)
            self.assertEqual(m["다시 받는 지난달(인기대출만)"], {"2026-11": "18/18"})
            rows = R.read_rows(os.path.join(d, "loan_top-2026-11.csv"))
            self.assertEqual((len(rows), {r["기준월"] for r in rows}), (18, {"2026-11"}))
            n = len(asked)
            self.go(d, day, g=g)
            self.assertEqual(len(asked), n)                                # 다 받은 뒤에는 부르지 않는다

    def test_refill_goes_on_after_errors_and_gives_up(self):
        with tempfile.TemporaryDirectory() as d:
            for _ in range(R.REFILL_TRIES + 2):
                m, _ = self.go(d, dt.date(2027, 1, 2))                    # 31060·20대가 늘 끊김
            self.assertEqual(m["다시 받는 지난달(인기대출만)"], {"2026-11": "17/18"})
            self.assertEqual(m["이번 호출"], 1)                            # 지난달 것은 세 번 뒤 그만, 이번 달 것만 한 번

    def test_blank_read_answers_stop_asking(self):
        # 2027-01-02: 독서량 40번이 모두 빈 답 — 하루 한도만 썼다
        n, many = [0], {("31", "경기"): [(str(31000 + i), f"시{i}") for i in range(R.READ_STOP + 5)]}

        def g(u, timeout=60):
            if "readQt" in u:
                n[0] += 1
                return ""
            return get(u)
        with tempfile.TemporaryDirectory() as d:
            logs = []
            m = R.run(out=d, key="KEYX", calls=1000, get=g, area_map=many, today=dt.date(2026, 12, 8), log=logs.append, wait=0)
            self.assertEqual((n[0], m["받은 조합"], m["상태"]), (R.READ_STOP, len(R.AGES) * (R.READ_STOP + 5), "일부"))
            self.assertIn("::warning::", "\n".join(logs))

    def test_failed_go_last(self):
        seen = []

        def g(u, timeout=60):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            seen.append((q["dtl_region"], q.get("age")))
            return get(u)
        with tempfile.TemporaryDirectory() as d:
            first = []

            def bad(u, timeout=60):
                if not first:
                    first.append(1)
                    return ""
                return get(u)
            self.go(d, dt.date(2026, 12, 8), calls=2, g=bad)               # 부천 독서량이 첫 번째로 실패
            self.go(d, dt.date(2026, 12, 8), g=g)
            self.assertEqual(seen[-1], ("31050", None))

    def test_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(R.run(out=d, key="", area_map=AREAS, log=lambda *a: None)["상태"], "키 없음")


if __name__ == "__main__":
    unittest.main()
