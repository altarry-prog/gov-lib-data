import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import culture_api as C  # noqa: E402


class T(unittest.TestCase):
    def test_partial_does_not_replace_fuller_success(self):
        # 2026-12-08: 원천이 중간에 끊겨 일부만 받아도 앞서 다 받은 집계는 남는다
        job = {"id": "x", "name": "인허가 공연장", "kind": "business", "src": "s", "key": "K"}
        row = {"SALS_STTS_CD": "01", "ROAD_NM_ADDR": "경기도 부천시 길주로 1"}
        with tempfile.TemporaryDirectory() as d:
            C.save(job, {"상태": "성공", "rows": [row] * 10, "전체건수": 10}, root=d, today="2026-12-05")
            before = open(os.path.join(d, "x", "by_sigungu.csv"), encoding="utf-8-sig").read()
            m = C.save(job, {"상태": "일부", "rows": [row] * 2, "전체건수": 10, "비고": "끊김"}, root=d, today="2026-12-08")
            self.assertEqual(m["상태"], "일부(앞선 정리본 유지)")
            self.assertEqual(open(os.path.join(d, "x", "by_sigungu.csv"), encoding="utf-8-sig").read(), before)
            saved = json.load(open(os.path.join(d, "x", "meta.json"), encoding="utf-8"))
            self.assertEqual((saved["상태"], saved["받은건수"], saved["마지막 실패"]["비고"]), ("성공", 10, "끊김"))
            C.save(job, {"상태": "성공", "rows": [row] * 9, "전체건수": 9}, root=d, today="2026-12-09")   # 다 받은 것이면 줄어도 바꿈
            self.assertEqual(json.load(open(os.path.join(d, "x", "meta.json"), encoding="utf-8"))["받은건수"], 9)

    def test_partial_does_not_replace_fuller_partial(self):
        # 2026-12-11: mcst-press 앞선 일부 500건을 다음 실행의 일부 100건이 덮던 문제
        job = {"id": "p", "name": "보도자료", "kind": "facility", "src": "s", "key": "K"}
        row = {"title": "t", "spatialCoverage": "경기도 부천시"}
        with tempfile.TemporaryDirectory() as d:
            C.save(job, {"상태": "일부", "rows": [row] * 5, "전체건수": 100, "비고": "6쪽에서 끊김"}, root=d, today="2026-12-10")
            m = C.save(job, {"상태": "일부", "rows": [row] * 1, "전체건수": 100, "비고": "건너뛴 쪽 2,3"}, root=d, today="2026-12-11")
            self.assertEqual(m["상태"], "일부(앞선 정리본 유지)")
            saved = json.load(open(os.path.join(d, "p", "meta.json"), encoding="utf-8"))
            self.assertEqual((saved["받은건수"], saved["마지막 실패"]["비고"]), (5, "건너뛴 쪽 2,3"))
            C.save(job, {"상태": "일부", "rows": [row] * 8, "전체건수": 100, "비고": "더 받음"}, root=d, today="2026-12-12")   # 더 많으면 바꿈
            self.assertEqual(json.load(open(os.path.join(d, "p", "meta.json"), encoding="utf-8"))["받은건수"], 8)


class TVisitors(unittest.TestCase):
    """2026-12-24: 방문자 수 — 이름이 같은 시군구가 합쳐지고, '최근 30일'이 실제로는 나흘 치였다"""
    JOB = {"id": "tour-visitors", "name": "방문자 수", "kind": "series", "src": "s", "key": "K"}

    @staticmethod
    def rows(days):
        import datetime as dt
        out = []
        for i in range(days):
            d = (dt.date(2026, 10, 1) + dt.timedelta(days=i)).strftime("%Y%m%d")
            for code, name in (("26110", "중구"), ("27110", "중구"), ("48820", "고성군"), ("51820", "고성군"), ("41190", "부천시")):
                for cd, nm, n in ((1, "현지인(a)", "10"), (2, "외지인(b)", "2.5"), (3, "외국인(c)", "1")):
                    out.append({"baseYmd": d, "signguCode": code, "signguNm": name, "touDivCd": str(cd), "touDivNm": nm, "touNum": n})
        return out

    def _save(self, rows, d, state="성공"):
        import csv
        m = C.save(self.JOB, {"상태": state, "rows": rows, "전체건수": len(rows)}, root=d, today="2026-12-24")
        with open(os.path.join(d, "tour-visitors", "by_sigungu.csv"), encoding="utf-8-sig") as f:
            return m, list(csv.DictReader(f))

    def test_same_names_not_merged_and_last_30_days(self):
        with tempfile.TemporaryDirectory() as d:
            rows = self.rows(45)
            m, t = self._save(rows + rows[-3:], d)          # 쪽이 밀려 두 번 온 줄
            self.assertEqual(sorted((r["시도"], r["시군구"]) for r in t), sorted([
                ("부산광역시", "중구"), ("대구광역시", "중구"), ("경상남도", "고성군"), ("강원특별자치도", "고성군"), ("경기도", "부천시")]))
            b = next(r for r in t if r["시군구"] == "부천시")
            self.assertEqual((b["시군구코드"], b["현지인"], b["외지인"], b["외국인"], b["값"]), ("41190", "300", "75", "30", "405"))
            self.assertEqual((m["상태"], m["기간"]["처음"], m["기간"]["끝"], m["기간"]["날 수"]), ("성공", "2026-10-16", "2026-11-14", 30))

    def test_short_period_is_partial(self):
        with tempfile.TemporaryDirectory() as d:
            m, _ = self._save(self.rows(4), d)
            self.assertEqual(m["상태"], "일부(30일 가운데 4일만 받음)")

    def test_old_merged_table_not_kept_and_network_error_keeps(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "tour-visitors"))
            with open(os.path.join(d, "tour-visitors", "meta.json"), "w", encoding="utf-8") as f:
                json.dump({"상태": "성공", "건수": 3228, "받은건수": 3228}, f)
            m, t = self._save(self.rows(30), d, "일부")
            self.assertEqual((len(t), m["기간"]["날 수"]), (5, 30))
            m = C.save(self.JOB, {"상태": "실패", "rows": [], "비고": "timed out"}, root=d, today="2026-12-25")   # 망 오류면 앞선 표를 둔다
            self.assertIn("앞선 정리본 유지", m["상태"])
            self.assertEqual(self._save(self.rows(31), d)[0]["상태"], "성공")

    def test_window_asks_long_enough(self):
        import datetime as dt
        p = next(j for j in C.JOBS if j["id"] == "tour-visitors")["params"]
        a, b = (dt.datetime.strptime(p[k], "%Y%m%d") for k in ("startYmd", "endYmd"))
        self.assertGreaterEqual((b - a).days, 60)


class TResume(unittest.TestCase):
    """2026-12-15: mcst-press 가 35분에 27쪽씩만 받혀 늘 같은 2,700건에 머물던 문제 — 멈춘 쪽부터 이어받는다."""

    def job(self, **kw):
        j = {"id": "p", "name": "보도자료", "kind": "facility", "key": "ZZ_KEY", "src": "s", "url": "https://e/x",
             "page": ("pageNo", "numOfRows", 2), "max_pages": 50, "resume": True, "uid": ("localId",)}
        j.update(kw)
        return j

    @staticmethod
    def source(total=10, fail=()):
        calls = []
        def get(u):
            import re
            n = int(re.search(r"pageNo=(\d+)", u).group(1))
            calls.append(n)
            if n in fail:
                raise OSError("timed out ZZSECRET")
            items = [{"localId": str(i), "title": f"t{i}", "spatialCoverage": "경기도 부천시"}
                     for i in range((n - 1) * 2 + 1, min(n * 2, total) + 1)]
            return json.dumps({"totalCount": total, "items": items})
        return get, calls

    def test_resume_continues_and_merges(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "ZZSECRET"}):
            get, calls = self.source(fail=(4,))
            # 첫 실행: 4쪽에서 끊김(건너뛰기 없음) → 1~3쪽 6건, 다음은 4쪽부터
            r1 = C.run_resumable(self.job(), root=d, get=get, today="2026-12-15")
            m1 = C.save(self.job(), r1, root=d, today="2026-12-15")
            self.assertEqual((m1["상태"], m1["받은건수"]), ("일부", 6))
            st = json.load(open(os.path.join(d, "p", C.RESUME_FILE), encoding="utf-8"))
            self.assertEqual(st["다음쪽"], 4)
            # 둘째 실행: 한 쪽 겹쳐 3쪽부터, 끝까지 → 합쳐 10건, 겹친 줄은 한 번만
            get, calls = self.source()
            r2 = C.run_resumable(self.job(), root=d, get=get, today="2026-12-16")
            self.assertEqual(calls[0], 3)
            m2 = C.save(self.job(), r2, root=d, today="2026-12-16")
            self.assertEqual((m2["상태"], m2["받은건수"]), ("성공", 10))
            ids = sorted(int(r["localId"]) for r in C.load_rows(os.path.join(d, "p")))
            self.assertEqual(ids, list(range(1, 11)))
            st = json.load(open(os.path.join(d, "p", C.RESUME_FILE), encoding="utf-8"))
            self.assertEqual((st["다음쪽"], st["끝까지 받은 날"]), (1, "2026-12-16"))
            self.assertNotIn("ZZSECRET", json.dumps(m1, ensure_ascii=False) + json.dumps(m2, ensure_ascii=False))

    def test_first_resume_guesses_page_from_partial_meta(self):
        # 이어받기 기록이 없던 앞선 '일부'(1쪽부터 6건) → 4쪽 어림, 한 쪽 겹쳐 3쪽부터
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            get, _ = self.source(fail=(4,))
            C.save(self.job(), C.run_job(self.job(), get=get), root=d, today="2026-12-14")
            self.assertEqual(C.resume_plan(self.job(), d)[0], 3)

    def test_missing_old_table_starts_over_and_keeps_old(self):
        # 비공개에서 앞선 표를 못 되돌리면 1쪽부터 받고, 줄 수가 적으면 앞선 정리본을 지킨다
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            get, _ = self.source(fail=(4,))
            C.save(self.job(), C.run_resumable(self.job(), root=d, get=get), root=d, today="2026-12-15")
            os.remove(os.path.join(d, "p", "list.csv"))
            get, calls = self.source(fail=(2,))
            r = C.run_resumable(self.job(), root=d, get=get)
            self.assertEqual(calls[0], 1)
            self.assertIn("이어받기 못 함", r["비고"])
            m = C.save(self.job(), r, root=d, today="2026-12-16")
            self.assertEqual(m["상태"], "일부(앞선 정리본 유지)")

    def test_without_flag_is_plain_run_job(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            get, _ = self.source()
            r = C.run_resumable(self.job(resume=False), root=d, get=get)
            self.assertEqual(len(r["rows"]), 10)
            self.assertFalse(os.path.exists(os.path.join(d, "p", C.RESUME_FILE)))

    def test_resume_past_page_cap(self):
        # 2026-12-17: 이어받는 쪽(6쪽)이 쪽 한도(3)보다 뒤여도 받아야 한다(kcisa-540 241쪽 > 한도 60 → 한 쪽도 안 받던 문제)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            get, calls = self.source(total=20)
            r = C.run_job(dict(self.job(max_pages=3), start_page=6), get=get)
            self.assertEqual(calls[0], 6)
            self.assertEqual(len(r["rows"]), 6)          # 6·7·8쪽(이번 실행 한도 3쪽)
            self.assertEqual(r.get("다음쪽"), 9)

    def test_resume_past_2000_pages_grows(self):
        # 2026-12-25: 2,000쪽 뒤를 이어받아도 한도(3쪽)에 묶이지 않고 전체 건수만큼 늘어난다(kcisa-182, 3,268쪽)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}), mock.patch.object(C.time, "sleep"):
            get, calls = self.source(total=4020)         # 한 쪽 2건 → 2,010쪽
            r = C.run_job(dict(self.job(max_pages=3, grow=True), start_page=2001), get=get)
            self.assertEqual((calls[0], calls[-1]), (2001, 2010))
            self.assertEqual(len(r["rows"]), 20)
            self.assertIsNone(r.get("다음쪽"))

    def test_resume_past_page_cap_network_error_keeps_going(self):
        # 망 오류(7쪽 끊김)가 나도 건너뛰고 끝까지 간다
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            get, calls = self.source(total=20, fail=(7,))
            r = C.run_job(dict(self.job(max_pages=3, skip_pages=True), start_page=6), get=get)
            self.assertIn(8, calls)
            self.assertIn("건너뛴 쪽 7", r["비고"])

    def test_mcst_press_resumes(self):
        j = [x for x in C.JOBS if x["id"] == "mcst-press"][0]
        self.assertTrue(j.get("resume"))
        self.assertEqual(j.get("budget_min"), 150)


if __name__ == "__main__":
    unittest.main()
