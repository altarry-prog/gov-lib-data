import json, os, sys, tempfile, unittest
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


if __name__ == "__main__":
    unittest.main()
