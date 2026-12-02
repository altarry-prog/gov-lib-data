import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import progress as P


class T(unittest.TestCase):
    def test_build_shape_and_bounds(self):
        csv_text = "pk,상태,비고\n1,성공,\n2,실패,내려받기 단추 못 찾음\n3,실패,HTTP Error 500\n"
        p = P.build(get_text=lambda u: csv_text)
        self.assertIn("전체 진행률", p)
        fb = next(r for r in p["워크플로"] if r["워크플로"] == "file-bulk")
        self.assertEqual(fb["받음"], 3)
        self.assertIn("외부 링크 1", fb["비고"])
        for r in p["워크플로"]:
            if isinstance(r.get("진행률"), (int, float)):
                self.assertTrue(0 <= r["진행률"] <= 100)

    def test_network_failure_does_not_break(self):
        def boom(u):
            raise OSError("끊김")
        p = P.build(get_text=boom)
        fb = next(r for r in p["워크플로"] if r["워크플로"] == "file-bulk")
        self.assertIsNone(fb["진행률"])

    def test_status_pct(self):
        self.assertEqual((P.status_pct("성공"), P.status_pct("일부"), P.status_pct("실패")), (100, 50, 0))
