"""2026-12-16: kcisa-big 540 이어받기가 두 번 연달아 앞으로 못 감(앞선 표를 못 읽어 1쪽부터, 새 141,000줄 → 합친 7,268)."""
import csv, gzip, json, os, re, sys, tempfile, unittest, urllib.error
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import culture_api as C  # noqa: E402
import kcisa as K  # noqa: E402


def job(**kw):
    j = {"id": "p", "name": "박물관", "kind": "facility", "key": "ZZ_KEY", "src": "s", "url": "https://e/x",
         "page": ("pageNo", "numOfRows", 2), "max_pages": 50, "resume": True, "skip_pages": True}
    j.update(kw)
    return j


def source(total=10, fail=(), repeat=False):
    calls = []

    def get(u):
        n = int(re.search(r"pageNo=(\d+)", u).group(1))
        calls.append(n)
        if n in fail:
            raise OSError("timed out ZZSECRET")
        m = 1 if repeat else n   # repeat: 원천이 쪽을 넘겨도 늘 같은 줄을 준다
        items = [{"localId": str(i), "title": f"t{i}"} for i in range((m - 1) * 2 + 1, min(m * 2, total) + 1)]
        return json.dumps({"totalCount": total, "items": items})
    return get, calls


def write_old(d, n, long=False):
    out = os.path.join(d, "p")
    os.makedirs(out, exist_ok=True)
    with gzip.open(os.path.join(out, "list.csv.gz"), "wt", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["localId", "title", "description"])
        w.writeheader()
        for i in range(1, n + 1):
            w.writerow({"localId": str(i), "title": f"t{i}", "description": ("가" * 200000) if long and i == 1 else ""})
    json.dump({"상태": "일부", "건수": n, "받은건수": n}, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"))
    json.dump({"다음쪽": n // 2 + 1}, open(os.path.join(out, C.RESUME_FILE), "w", encoding="utf-8"))


class TStuck(unittest.TestCase):
    """2026-12-24: kcisa-131 이 이어받는 첫 쪽(849쪽)이 늘 끊겨 두 번 연달아 한 줄도 못 받음. 망 오류가 나도 끝까지 간다."""
    def go(self, fail, total=100):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}), mock.patch.object(C.time, "sleep"):
            write_old(d, 20)                       # 다음 쪽 11 → 한 쪽 겹쳐 10쪽부터
            get, calls = source(total=total, fail=fail)
            r = C.run_resumable(job(), root=d, get=get)
            return r, calls, json.load(open(os.path.join(d, "p", C.RESUME_FILE), encoding="utf-8"))

    def test_first_page_broken_is_skipped(self):
        r, calls, st = self.go((10,))
        self.assertEqual(calls[:2], [10, 11])
        self.assertEqual(st["못 받은 쪽"], [10])
        self.assertEqual(r["상태"], "성공")         # 10쪽 줄은 앞선 표에 있어 모두 채워짐

    def test_leaps_over_broken_run_and_records_gap(self):
        r, calls, st = self.go((10, 11, 12, 13))
        self.assertEqual(calls[:5], [10, 11, 12, 22, 23])   # 세 쪽 연달아 끊기면 열 쪽 뛴다
        self.assertEqual(st["못 받은 쪽"], list(range(10, 22)))
        self.assertEqual(r["상태"], "일부")         # 빈자리가 있으면 '성공'이라 하지 않는다

    def test_source_down_keeps_place(self):
        r, calls, st = self.go(range(1, 999))
        self.assertEqual(calls, [10, 11, 12, 22, 52])       # 뛰어도 안 되면 멈춘다
        self.assertEqual((r["rows"], st), ([], {"다음쪽": 11}))   # 이어받을 자리는 그대로

    def test_break_after_rows_restarts_at_first_broken(self):
        r, calls, st = self.go(range(15, 999))
        self.assertEqual(st["다음쪽"], 15)
        self.assertNotIn("못 받은 쪽", st)           # 멈춘 자리부터 다시 받으므로 빈자리가 아니다


class T(unittest.TestCase):
    def test_long_field_is_read(self):
        # 설명 칸이 csv 기본 한도(131,072자)를 넘어도 앞선 표를 읽는다
        with tempfile.TemporaryDirectory() as d:
            write_old(d, 6, long=True)
            rows, why = C.load_rows_why(os.path.join(d, "p"))
            self.assertEqual((len(rows), why), (6, ""))
            self.assertEqual(C.resume_plan(job(), d)[0], 3)

    def test_missing_table_reason(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "p"))
            open(os.path.join(d, "p", "by_sigungu.csv"), "w").close()
            rows, why = C.load_rows_why(os.path.join(d, "p"))
            self.assertIsNone(rows)
            self.assertIn("by_sigungu.csv", why)

    def test_need_old_skips_instead_of_restarting(self):
        # 앞선 표가 꼭 있어야 하는 큰 자료: 못 읽으면 1쪽부터 받지 않고 까닭만 남기며 앞선 정리본을 지킨다
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            write_old(d, 6)
            os.remove(os.path.join(d, "p", "list.csv.gz"))
            get, calls = source()
            r = C.run_resumable(job(need_old=True), root=d, get=get)
            self.assertEqual(calls, [])
            self.assertIn("받지 않음", r["비고"])
            self.assertIn("목록 파일 없음", r["비고"])
            m = C.save(job(need_old=True), r, root=d, today="2026-12-16")
            self.assertEqual(m["받은건수"], 6)
            self.assertEqual(json.load(open(os.path.join(d, "p", C.RESUME_FILE)))["다음쪽"], 4)

    def test_merged_superset_replaces_inflated_old(self):
        # 앞선 표 6줄 중 서로 다른 줄이 3줄뿐(원천이 되풀이)이면, 앞선 표를 모두 품은 합본이 줄어도 저장한다
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            write_old(d, 6)
            p = os.path.join(d, "p", "list.csv.gz")
            with gzip.open(p, "wt", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["localId", "title"])
                w.writeheader()
                for i in (1, 2, 3, 1, 2, 3):
                    w.writerow({"localId": str(i), "title": f"t{i}"})
            get, _ = source(total=10)
            r = C.run_resumable(job(), root=d, get=get, today="2026-12-16")
            st = json.load(open(os.path.join(d, "p", C.RESUME_FILE), encoding="utf-8"))
            self.assertEqual((st["앞선줄"], st["앞선줄중서로다른줄"], st["앞선표"]), (6, 3, "읽음"))
            m = C.save(job(), r, root=d, today="2026-12-16")
            ids = sorted(int(x["localId"]) for x in C.load_rows(os.path.join(d, "p")))
            self.assertEqual(ids, [1, 2, 3, 5, 6, 7, 8, 9, 10])   # 3쪽(5·6)부터 받음, 4는 원래 없음
            self.assertEqual(m["받은건수"], 9)

    def test_repeating_source_is_counted(self):
        # 원천이 쪽마다 같은 줄을 주면 '새 줄 중 서로 다른 줄'이 적게 찍힌다(되풀이 진단)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "K"}):
            get, _ = source(total=10, repeat=True)
            r = C.run_resumable(job(max_pages=5), root=d, get=get, today="2026-12-16")
            st = json.load(open(os.path.join(d, "p", C.RESUME_FILE), encoding="utf-8"))
            self.assertLessEqual(st["새줄중서로다른줄"], 2)
            self.assertIn("서로 다른 줄", r["비고"])

    def test_network_errors_still_finish(self):
        # 망 오류가 나도 끝까지 간다: 끊긴 쪽은 건너뛰고 받은 것을 남긴다, 키는 비고에 안 남는다
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ZZ_KEY": "ZZSECRET"}):
            get, calls = source(total=10, fail=(2, 4))
            r = C.run_resumable(job(), root=d, get=get, today="2026-12-16")
            m = C.save(job(), r, root=d, today="2026-12-16")
            self.assertEqual(m["받은건수"], 6)
            self.assertIn(5, calls)
            self.assertNotIn("ZZSECRET", json.dumps(m, ensure_ascii=False) + json.dumps(r, ensure_ascii=False, default=str))

    def slow(self, answers, **kw):
        asked, slept = [], []

        def get(url, timeout):
            asked.append(timeout)
            a = answers[min(len(asked), len(answers)) - 1]
            if isinstance(a, Exception):
                raise a
            if a > timeout:   # 답하는 데 a 초 걸리는 원천
                raise OSError("The read operation timed out")
            return "ok"
        try:
            r = C.slow_get("u", get=get, sleep=slept.append, **kw)
        except Exception as e:  # noqa: BLE001
            r = e
        return r, asked, slept

    def test_slow_source_gets_longer_wait(self):
        # 60초로는 늘 끊기는 쪽(kcisa-131 850쪽 뒤)도 기다림을 늘리면 받는다
        r, asked, _ = self.slow([150])
        self.assertEqual((r, asked), ("ok", [60, 120, 180]))

    def test_dead_page_stays_within_budget(self):
        # 끝내 답이 없는 쪽: 130분에 멈추는 작업이 워크플로 150분 한도를 넘지 않게 한 쪽 11분 안, mcst-press 는 7분 안
        for kw, cap in (({}, 660), ({"timeouts": (60, 120, 180)}, 420)):
            r, asked, slept = self.slow([9999], **kw)
            self.assertIsInstance(r, OSError)
            self.assertLessEqual(sum(asked) + sum(slept), cap)

    def test_too_many_requests_and_wrong_address(self):
        err = lambda c: urllib.error.HTTPError("u", c, "x", None, None)   # noqa: E731
        r, asked, slept = self.slow([err(429), err(429), 1])
        self.assertEqual((r, asked, slept), ("ok", [60, 60, 60], [30, 60]))   # 요청 과다는 쉬었다가
        r, asked, slept = self.slow([err(404)])
        self.assertEqual((r.code, len(asked), sum(slept)), (404, 3, 10))      # 틀린 주소는 짧게

    def test_big_job_needs_old(self):
        j = K.job_of({"id": "540", "name": "x", "url": "https://e/x", "src": "s"}, big=True)
        self.assertTrue(j["need_old"] and j["resume"])
        self.assertFalse(K.job_of({"id": "540", "name": "x", "url": "u", "src": "s"}).get("need_old"))


if __name__ == "__main__":
    unittest.main()
