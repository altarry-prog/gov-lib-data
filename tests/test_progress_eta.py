import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import progress as P  # noqa: E402


class EtaTest(unittest.TestCase):
    def test_rate(self):
        now = 1_000_000
        r = P.eta(50, [[now - 36000, 40], [now, 50]], now)   # 10시간에 10% → 남은 50% 는 50시간
        self.assertIn("약 2일", r["예상"])

    def test_stalled_and_reset(self):
        now = 1_000_000
        self.assertEqual(P.eta(30, [[now - 7200, 30], [now, 30]], now)["예상"], "최근 48시간 늘지 않음")
        r = P.eta(20, [[now - 9000, 60], [now - 7200, 10], [now, 20]], now)   # 줄어든 뒤(10→20)만 봄
        self.assertIn("끝", r["예상"])

    def test_done(self):
        self.assertEqual(P.eta(100, [], 1), {})
