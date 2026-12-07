import os, sys, tempfile, unittest, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import population as P


class T(unittest.TestCase):
    def test_skip_existing_and_continue_on_error(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "by_sigungu_202312.csv"), "w").write("x")
            called = []
            def fake(ym, name, meta_name):
                called.append(ym)
                if ym == "202412":
                    raise RuntimeError("끊김")
                return {"상태": "성공", "시군구수": 1}
            old = P.run
            P.run = fake
            try:
                out = P.year_ends(2023, today=dt.date(2026, 12, 7), root=d)
            finally:
                P.run = old
            self.assertEqual(called, ["202412", "202512"])      # 2023 은 있어서 건너뜀, 2024 실패해도 2025 감
            self.assertTrue(any("실패" in x for x in out))


if __name__ == "__main__":
    unittest.main()
