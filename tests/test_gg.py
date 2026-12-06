import json, os, sys, tempfile, unittest, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import gg  # noqa: E402


class TGG(unittest.TestCase):
    def test_parse_and_run(self):
        page = {"TBGGIBLLBR": [{"head": [{"list_total_count": 2}, {"RESULT": {"CODE": "INFO-000", "MESSAGE": "정상"}}, {"api_version": "1.0"}]},
                               {"row": [{"SIGUN_NM": "부천시", "LIBRRY_NM": "상동도서관", "TELNO": "032-000-0000", "REFINE_WGS84_LAT": "37.5", "REFINE_WGS84_LOGT": "126.777"},
                                        {"SIGUN_NM": "수원시", "LIBRRY_NM": "가도서관"}]}]}
        with tempfile.TemporaryDirectory() as d:
            json.dump({"목록": [{"pk": "1", "inf": "X", "res": "TBGGIBLLBR", "이름": "경기도 공공도서관 현황"},
                                {"pk": "2", "inf": "Y", "res": "Nope", "이름": "없는 것"}]}, open(os.path.join(d, "c.json"), "w"))
            def get(url):
                self.assertIn("KEY=SECRETKEY99", url)
                if "TBGGIBLLBR" in url:
                    return json.dumps(page, ensure_ascii=False)
                return json.dumps({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}, ensure_ascii=False)
            os.environ["GG_KEY"] = "SECRETKEY99"
            try:
                s = gg.run(get=get, out=os.path.join(d, "out"), cat=os.path.join(d, "c.json"), log=lambda *a: None, today=dt.date(2026, 11, 30))
            finally:
                del os.environ["GG_KEY"]
            self.assertEqual(s["TBGGIBLLBR"]["상태"], "성공")
            self.assertEqual(s["TBGGIBLLBR"]["건수"], 2)
            self.assertEqual(s["Nope"]["상태"], "실패")
            for root, _, files in os.walk(os.path.join(d, "out")):
                for fn in files:
                    t = open(os.path.join(root, fn), encoding="utf-8-sig").read()
                    self.assertNotIn("SECRETKEY99", t)
                    self.assertNotIn("032-000-0000", t)
                    self.assertNotIn("37.5", t)
                    self.assertNotIn("126.777", t)   # 2026-12-04: 경도 칸(REFINE_WGS84_LOGT)이 걸러지지 않던 것
            meta = json.load(open(os.path.join(d, "out", "TBGGIBLLBR", "meta.json"), encoding="utf-8"))
            self.assertIn("경기데이터드림", meta["이용조건"])

    def test_time_budget_keeps_what_was_fetched_and_old_summary(self):
        def page(n, total):
            return json.dumps({"A": [{"head": [{"list_total_count": total}, {"RESULT": {"CODE": "INFO-000"}}]},
                                     {"row": [{"SIGUN_NM": "부천시", "NM": f"x{i}"} for i in range(n)]}]})
        now = [0.0]
        def clock():
            return now[0]
        def get(url):
            now[0] += 60 * 30   # 한 쪽에 30분 걸리는 느린 원천
            return page(300, 900)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out"); os.makedirs(out)
            json.dump({"결과": {"B": {"이름": "비", "상태": "성공", "건수": 5, "전체": 5, "비고": ""},
                               "Z": {"이름": "다른 것", "상태": "성공", "건수": 7, "전체": 7, "비고": ""}}},
                      open(os.path.join(out, "_summary.json"), "w"))
            json.dump({"목록": [{"pk": "", "inf": "X", "res": "A", "이름": "에이"}, {"pk": "", "inf": "Y", "res": "B", "이름": "비"}]},
                      open(os.path.join(d, "c.json"), "w"))
            os.environ["GG_KEY"] = "K"
            try:
                s = gg.run(get=get, out=out, cat=os.path.join(d, "c.json"), log=lambda *a: None,
                           today=dt.date(2026, 12, 4), budget_min=40, clock=clock)
            finally:
                del os.environ["GG_KEY"]
            self.assertEqual((s["A"]["상태"], s["A"]["건수"]), ("일부", 600))   # 2쪽까지 받고 3쪽 앞에서 멈춤
            self.assertIn("시간 한도", s["A"]["비고"])
            self.assertEqual((s["B"]["상태"], s["B"]["건수"]), ("성공", 5))     # 시작 못 한 것은 지난 결과 유지
            self.assertNotIn("Z", s)                                           # 목록에서 뺀 서비스는 지움
            self.assertTrue(os.path.exists(os.path.join(out, "A", "list.csv")))

    def test_partial_does_not_overwrite_fuller_result(self):
        # 2026-12-07: 망 오류로 조금만 받은 결과가 앞서 다 받은 것을 덮지 않고, 다음 서비스도 계속 받는다
        fail = [False]
        def get(url):
            res = "A" if "/A?" in url else "B"
            if fail[0] and res == "A" and "pIndex=2" in url:
                raise TimeoutError("The read operation timed out")
            n = 300 if "pIndex=1&" in url else 100
            return json.dumps({res: [{"head": [{"list_total_count": 400}, {"RESULT": {"CODE": "INFO-000"}}]},
                                     {"row": [{"SIGUN_NM": "부천시", "NM": f"x{i}"} for i in range(n)]}]})
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out")
            with open(os.path.join(d, "c.json"), "w") as f:
                json.dump({"목록": [{"pk": "", "inf": "X", "res": r, "이름": r} for r in "AB"]}, f)
            os.environ["GG_KEY"] = "K"
            try:
                for day in (5, 6):
                    fail[0] = day == 6
                    s = gg.run(get=get, out=out, cat=os.path.join(d, "c.json"), log=lambda *a: None, today=dt.date(2026, 12, day))
            finally:
                del os.environ["GG_KEY"]
            self.assertEqual((s["A"]["상태"], s["A"]["건수"], s["B"]["건수"]), ("성공", 400, 400))
            self.assertIn("앞선 정리본 유지", s["A"]["비고"])
            with open(os.path.join(out, "A", "list.csv"), encoding="utf-8-sig") as f:
                self.assertEqual(len(f.read().splitlines()), 401)


if __name__ == "__main__":
    unittest.main()
