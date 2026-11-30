import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import probe  # noqa: E402


class TProbe(unittest.TestCase):
    def test_bad_url_does_not_raise(self):
        r = probe.probe("http://127.0.0.1:9/", timeout=2)
        self.assertEqual(r["상태"], "열리지 않음")


if __name__ == "__main__":
    unittest.main()
