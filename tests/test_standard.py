import contextlib, gzip, io, json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import standard as st  # noqa: E402


QUIET = lambda *a, **k: None  # noqa: E731


class TestStandard(unittest.TestCase):
    def test_fetch_and_write_drops_phone_coords(self):
        rows = [{"lbrryNm": "가도서관", "ctprvnNm": "경기도", "signguNm": "부천시", "phoneNumber": "032-000", "latitude": "37.5",
                 "longitude": "126.7", "rdnmadr": "경기도 부천시 길주로 1"}] * 3
        def get(url):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": rows, "totalCount": "3"}}}
        res = st.fetch("tn_x", "KEY", get=get)
        self.assertEqual((res["status"], len(res["rows"])), ("성공", 3))
        with tempfile.TemporaryDirectory() as d:
            m = st.write({"slug": "lbrry", "name": "도서관", "pk": "1", "src": "s", "tn": "tn_x"}, res, d, "2026-11-29")
            txt = gzip.open(os.path.join(d, "lbrry", "latest.csv.gz"), "rt", encoding="utf-8-sig").read()
            self.assertNotIn("032-000", txt); self.assertNotIn("37.5", txt)
            self.assertIn("phoneNumber", m["버린칸"])
            self.assertEqual(m["시군구수"], 1)

    def test_same_rows_same_file(self):
        """원천이 그대로면 표 파일도 바이트까지 같다(다르면 날마다 저장소가 9.5MB씩 큰다)"""
        res = {"rows": [{"lbrryNm": "가도서관", "ctprvnNm": "경기도", "signguNm": "부천시"}], "status": "성공", "total": 1, "note": ""}
        s = {"slug": "lbrry", "name": "도서관", "pk": "1", "src": "s", "tn": "tn_x"}
        with tempfile.TemporaryDirectory() as d:
            got = []
            for now, day in ((1_798_000_000, "2026-12-29"), (1_798_090_000, "2026-12-30")):
                with mock.patch("time.time", return_value=now):
                    st.write(s, res, d, day)
                with open(os.path.join(d, "lbrry", "latest.csv.gz"), "rb") as f:
                    got.append(f.read())
            self.assertEqual(got[0], got[1])

    def test_error_header(self):
        res = st.fetch("tn_x", "K", get=lambda u: {"response": {"header": {"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED"}}})
        self.assertEqual(res["status"], "실패")
        self.assertIn("30", res["note"])

    def test_catalog(self):
        sets = json.load(open(st.CAT, encoding="utf-8"))["sets"]
        self.assertTrue(all((not s["tn"] or s["tn"].startswith("tn_pubr_")) and s["repo"] and s["pk"].isdigit() for s in sets))   # tn 은 키 없는 다운로드가 실패할 때만 씀(새로 넣은 것은 비워 둠)
        self.assertEqual(len({s["slug"] for s in sets}), len(sets))


class TApiFill(unittest.TestCase):
    """포털 파일 받기가 5만 건에서 잘리는 자료(경로당)는 표준 API 로 채운다."""
    S = {"pk": "15114136", "tn": "tn_x"}

    def go(self, api, cut=None):
        cut = cut or {"rows": [{"FLCT_NM": "가"}] * 5, "total": 5, "note": "잘림", "status": "일부"}
        old = st.fetch_file, st.fetch
        self.addCleanup(lambda: (setattr(st, "fetch_file", old[0]), setattr(st, "fetch", old[1])))
        st.fetch_file, st.fetch = (lambda pk, log: cut), (lambda tn, key, log, seconds: api)
        return st.receive(self.S, "K", QUIET)

    def test_longer_api_wins(self):
        self.assertEqual(len(self.go({"rows": [{}] * 9, "total": 9, "note": "", "status": "성공"})["rows"]), 9)

    def test_api_down_keeps_file_rows_and_says_why(self):
        r = self.go({"rows": [], "total": None, "note": "1쪽에서 끊김: HTTP Error 403", "status": "실패"})
        self.assertEqual((len(r["rows"]), r["status"]), (5, "일부"))
        self.assertIn("403", r["note"])

    def test_both_down_says_both_reasons(self):
        r = self.go({"rows": [], "total": None, "note": "원천 응답 30: 등록 안 됨", "status": "실패"}, {"rows": [], "total": None, "note": "timed out", "status": "실패"})
        self.assertEqual((r["rows"], r["status"]), ([], "실패"))
        self.assertTrue("timed out" in r["note"] and "30" in r["note"])

    def test_same_names_and_time_limit(self):
        page = {"response": {"header": {"resultCode": "00"}, "body": {"totalCount": "9", "items": [{"FLCT_NM": "가", "instt_nm": "부천시", "fstvlNm": "나"}]}}}
        r = st.fetch("t", "K", get=lambda u: page, size=1, max_pages=2, log=QUIET)
        self.assertEqual(sorted(r["rows"][0]), ["FLCT_NM", "INSTT_NM", "fstvlNm"])
        r = st.fetch("t", "K", get=lambda u: page, size=1, log=QUIET, seconds=-1)
        self.assertEqual((r["rows"], r["note"]), ([], "1쪽에서 시간이 다 됨"))

    def test_catalog(self):
        s = next(x for x in json.load(open(st.CAT, encoding="utf-8"))["sets"] if x["slug"] == "senior-center")
        self.assertTrue(s["tn"])


if __name__ == "__main__":
    unittest.main()


class TPersonal(unittest.TestCase):
    def test_person_name_columns_dropped(self):
        import culture_api as c
        r = c.clean_row({"INSTRCTR_NM": "홍길동", "LCTRE_NM": "강좌", "INSTT_NM": "기관", "WRITER": "김", "CHRGR_NM": "이"})
        self.assertEqual(set(r), {"LCTRE_NM", "INSTT_NM"})

    def test_region_from_edu_addr_and_inst(self):
        import culture_api as c
        self.assertEqual(c.region_of({"EDC_RDNMADR": "경상남도 창원시 마산합포구 용마산길 12"}), ("경상남도", "창원시"))
        self.assertEqual(c.region_of({"INSTT_NM": "전남광주통합특별시 화순군"}), ("전남광주통합특별시", "화순군"))


class TKeepFull(unittest.TestCase):
    """받다가 끊긴 짧은 표가 앞서 받은 온전한 표를 덮지 않는다."""
    def go(self, d, n, status):
        s = json.load(open(st.CAT, encoding="utf-8"))["sets"][0]
        rows = [{"FCLTY_NM": f"곳{i}", "CTPRVN_NM": "경기도", "SIGNGU_NM": "부천시"} for i in range(n)]
        old, key = st.fetch_file, os.environ.pop("DATA_GO_KR_KEY", None)
        st.fetch_file = lambda pk, log=print: {"rows": rows, "total": 5, "note": "" if status == "성공" else "2쪽에서 끊김", "status": status,
                                               "how": st.FILE_BASE}
        try:
            got = st.run(d, s["slug"], log=lambda *a: None)[s["slug"]]
        finally:
            st.fetch_file = old
            if key is not None:
                os.environ["DATA_GO_KR_KEY"] = key
        return got, json.load(open(os.path.join(d, s["slug"], "meta.json"), encoding="utf-8"))["건수"]

    def test_partial_keeps_longer_table(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(d, 5, "성공")
            got, n = self.go(d, 2, "일부")
            self.assertEqual((got["상태"], got["건수"], n), (st.KEPT, 5, 5))   # 표는 앞의 것이 그대로 있다. 못 받은 까닭은 비고에
            self.assertIn("5줄을 그대로 둠", got["비고"])

    def test_partial_written_when_nothing_better(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.go(d, 2, "일부")[1], 2)      # 처음 받는 자료는 일부라도 남긴다
            self.assertEqual(self.go(d, 3, "일부")[1], 3)      # 앞보다 길면 바꾼다

    def test_full_but_shorter_replaces(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(d, 5, "성공")
            self.assertEqual(self.go(d, 4, "성공")[1], 4)      # 원천이 정말 줄었으면 따른다


class TFull(unittest.TestCase):
    def test_exactly_full_is_partial(self):
        """포털이 꼭 5만 줄에서 자르는 자료는 '성공'이라 하지 않는다(2026-12-26 경로당)."""
        def go(n):
            def get(url, timeout=0):
                if "columList" in url:
                    return {"tableVO": {"colNmList": "A", "svcTableNm": "T"}, "totalCount": n}
                return [{"A": 1}] * min(10000, n)
            old, st.time.sleep = st.time.sleep, lambda s: None
            try:
                return st.fetch_file("1", get=get)
            finally:
                st.time.sleep = old
        r = go(st.FULL)
        self.assertEqual((len(r["rows"]), r["status"]), (st.FULL, "일부"))
        self.assertIn("잘림", r["note"])
        self.assertEqual(go(40000)["status"], "성공")


class TUnreached(unittest.TestCase):
    """포털에 안 닿는 실행기에 걸려도 앞서 받은 표가 요약에서 0종이 되지 않고, 두 시간을 헛기다리지 않는다(2026-12-27)."""
    def go(self, d, slugs, dead, minutes=1):
        pks = {s["pk"]: s["slug"] for s in json.load(open(st.CAT, encoding="utf-8"))["sets"]}
        asked = []

        def get(pk, log=print):
            asked.append(pks[pk])
            if pks[pk] in dead:
                return {"rows": [], "total": None, "note": "파일 받기 칸 목록 실패: <urlopen error timed out>", "status": "실패", "how": "file"}
            return {"rows": [{"FCLTY_NM": "가", "CTPRVN_NM": "경기도", "SIGNGU_NM": "부천시"}] * 3, "total": 3, "note": "", "status": "성공", "how": st.FILE_BASE}
        old, key = st.fetch_file, os.environ.pop("DATA_GO_KR_KEY", None)
        st.fetch_file = get
        try:
            return st.run(d, ",".join(slugs), log=lambda *a: None, minutes=minutes), asked
        finally:
            st.fetch_file = old
            if key is not None:
                os.environ["DATA_GO_KR_KEY"] = key

    def setUp(self):
        self.slugs = [s["slug"] for s in json.load(open(st.CAT, encoding="utf-8"))["sets"]][:6]

    def test_nothing_received_fails_and_keeps_counts(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(d, self.slugs, ())
            with self.assertRaises(st.Unreached):
                self.go(d, self.slugs, self.slugs)
            res = json.load(open(os.path.join(d, "_summary.json"), encoding="utf-8"))
            self.assertEqual((res["이번에 받은 자료"], [v["건수"] for v in res["결과"].values()]), (0, [3] * 6))
            self.assertTrue(all(v["상태"] == st.KEPT and "앞 표(" in v["비고"] for v in res["결과"].values()))
            self.assertTrue(all(os.path.exists(os.path.join(d, s, "latest.csv.gz")) for s in self.slugs))

    def test_other_runner_gets_one_more_try(self):
        """2026-12-30: 안 닿은 실행기는 끝남 값 75 로 알리고, 워크플로는 새 실행기에서 한 번만 더 받는다(그 밖의 실패는 다시 하지 않음)"""
        def run(*a, **k):
            raise st.Unreached("안 닿음")
        with mock.patch.object(st, "run", run), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(st.main(["--out", "x"]), st.UNREACHED)
        self.assertIn("::error::안 닿음", out.getvalue())
        with mock.patch.object(st, "run", lambda *a, **k: {}):
            self.assertEqual(st.main(["--out", "x"]), 0)
        root, wf = os.path.join(os.path.dirname(st.__file__), ".."), {}
        for n in ("standard.yml", "standard-run.yml"):
            with open(os.path.join(root, ".github", "workflows", n), encoding="utf-8") as f:
                wf[n] = f.read()
        self.assertIn(f'[ "$rc" = {st.UNREACHED} ] && [ "$LAST" != true ]', wf["standard-run.yml"])
        self.assertEqual(wf["standard-run.yml"].count("if: ${{ steps.get.outputs.again != 'true' }}"), 3)   # 못 받은 실행기는 아무것도 올리지 않는다
        self.assertEqual((wf["standard.yml"].count("last: false"), wf["standard.yml"].count("last: true")), (1, 1))
        self.assertIn("if: ${{ needs.collect.outputs.again == 'true' }}", wf["standard.yml"])

    def test_stops_asking_after_three_in_a_row(self):
        with tempfile.TemporaryDirectory() as d:
            got, asked = self.go(d, self.slugs, self.slugs[1:])
            self.assertEqual(asked, self.slugs[:1 + st.STALL_STOP])           # 하나는 받았으니 실패로 끝내지 않는다
            self.assertEqual([got[s]["상태"] for s in self.slugs], ["성공"] + ["실패"] * 5)   # 받은 적 없는 자료는 그대로 '실패'

    def test_scattered_timeouts_do_not_stop(self):
        with tempfile.TemporaryDirectory() as d:
            got, asked = self.go(d, self.slugs, self.slugs[::2])
            self.assertEqual(len(asked), 6)


class TTime(unittest.TestCase):
    """포털이 느려도 받은 것까지 저장하고 끝낸다(2026-12-25: 3시간 한도에 취소되어 받은 것을 모두 잃음)."""
    def test_slow_set_is_skipped_and_rest_saved(self):
        import time
        sets = [s["slug"] for s in json.load(open(st.CAT, encoding="utf-8"))["sets"]][:3]
        pks = {s["pk"]: s["slug"] for s in json.load(open(st.CAT, encoding="utf-8"))["sets"]}
        asked = []

        def slow(pk, log=print):
            asked.append(pks[pk])
            if pks[pk] == sets[1]:
                time.sleep(5)
            return {"rows": [{"FCLTY_NM": "가", "CTPRVN_NM": "경기도", "SIGNGU_NM": "부천시"}], "total": 1, "note": "", "status": "성공", "how": st.FILE_BASE}
        old = st.fetch_file, st.SET_SECONDS
        st.fetch_file, st.SET_SECONDS = slow, 0.3
        try:
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(os.path.join(d, sets[0]))
                json.dump({"수집일": "2026-12-01"}, open(os.path.join(d, sets[0], "meta.json"), "w"))
                got = st.run(d, ",".join(sets), log=lambda *a: None, minutes=1)
                self.assertEqual(asked[-1], sets[0])                       # 오래된 것(여기서는 받은 적 없는 것) 먼저
                self.assertEqual([got[s]["상태"] for s in sets], ["성공", "실패", "성공"])
                self.assertIn("건너뜀", got[sets[1]]["비고"])
                self.assertEqual(list(json.load(open(os.path.join(d, "_summary.json"), encoding="utf-8"))["결과"]), sets)
                st.run(d, sets[0], log=lambda *a: None)                    # 하나만 받아도 나머지가 요약에서 지워지지 않는다
                self.assertEqual(list(json.load(open(os.path.join(d, "_summary.json"), encoding="utf-8"))["결과"]), sets)
                left = st.run(d, sets[0], log=lambda *a: None, minutes=1e-9)
                self.assertIn("다음 실행", left[sets[0]]["비고"])
                self.assertTrue(os.path.exists(os.path.join(d, sets[0], "latest.csv.gz")))
        finally:
            st.fetch_file, st.SET_SECONDS = old
