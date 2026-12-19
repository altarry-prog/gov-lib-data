import datetime as dt, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import progress_changed as P

KST = dt.timezone(dt.timedelta(hours=9))


class T(unittest.TestCase):
    def base(self, t="2026-12-19 08:51", v=99.0, end="2026-12-20 10:00"):
        return {"갱신": t, "전체 진행률": v, "워크플로": [{"워크플로": "a", "진행률": v, "예상": "12월 20일쯤 끝", "예상 끝": end}]}

    def test_only_time_changed_is_skipped(self):
        now = dt.datetime(2026, 12, 19, 9, 0, tzinfo=KST)
        self.assertFalse(P.changed(self.base(), self.base("2026-12-19 08:59", end="2026-12-20 11:00"), now=now))

    def test_number_changed_is_committed(self):
        now = dt.datetime(2026, 12, 19, 9, 0, tzinfo=KST)
        self.assertTrue(P.changed(self.base(), self.base("2026-12-19 08:59", v=99.1), now=now))

    def test_stale_after_six_hours_is_committed(self):
        now = dt.datetime(2026, 12, 19, 15, 0, tzinfo=KST)
        self.assertTrue(P.changed(self.base(), self.base("2026-12-19 15:00"), now=now))

    def test_first_or_broken_is_committed(self):
        self.assertTrue(P.changed(None, self.base()))
        self.assertTrue(P.changed({"갱신": "모름"}, {"갱신": "모름"}))


if __name__ == "__main__":
    unittest.main()
