import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import street_photos as S  # noqa: E402


class T(unittest.TestCase):
    def root(self, d):
        os.makedirs(os.path.join(d, "catalog"))
        json.dump({"도서관": [{"이름": "가", "위도": 37.49, "경도": 126.74}, {"이름": "나", "위도": 37.5, "경도": 126.8}]},
                  open(os.path.join(d, "catalog", "street_photo_libs.json"), "w", encoding="utf-8"))

    def test_counts_by_radius_and_network_error_keeps_going(self):
        slept, S.time.sleep = S.time.sleep, (lambda *a: None)
        self.addCleanup(setattr, S.time, 'sleep', slept)
        def get(url):
            if "126.8" in url.split("bbox=")[1][:20] or "126.79" in url:
                raise OSError("timed out SECRETTOKEN")   # '나' 관은 망 오류
            return {"data": [
                {"id": "1", "captured_at": 1700000000000, "is_pano": True, "geometry": {"coordinates": [126.7400, 37.4905]}},   # 약 56m
                {"id": "2", "captured_at": 1750000000000, "is_pano": False, "geometry": {"coordinates": [126.7425, 37.4900]}},  # 약 220m
                {"id": "3", "captured_at": 1600000000000, "is_pano": False, "geometry": {"coordinates": [126.7500, 37.4900]}}]}  # 약 880m
        with tempfile.TemporaryDirectory() as d:
            self.root(d)
            m = S.run(token="SECRETTOKEN", root=d, get=get, log=lambda *a: None)
            self.assertEqual((m["상태"], m["받은 관"]), ("일부", 1))
            self.assertNotIn("SECRETTOKEN", json.dumps(m, ensure_ascii=False))
            import csv
            r = next(csv.DictReader(open(os.path.join(d, "data", "street_photos", "by_library.csv"), encoding="utf-8-sig")))
            self.assertEqual((r["100m 사진 수"], r["100m 360도 수"], r["300m 사진 수"]), ("1", "1", "2"))
            self.assertEqual(r["300m 최근 촬영일"], "2025-06-15")
            self.assertNotIn("id", r)

    def test_no_token(self):
        with tempfile.TemporaryDirectory() as d:
            self.root(d)
            m = S.run(token="", root=d, get=lambda u: {}, log=lambda *a: None)
            self.assertIn("키 없음", m["상태"])


if __name__ == "__main__":
    unittest.main()
