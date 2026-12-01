import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import law_texts as L  # noqa: E402


def law(mst, ef, gubun="일부개정"):
    return {"법령명한글": "도서관법", "법령ID": "001", "법령일련번호": mst, "공포일자": "20260601", "공포번호": "21745",
            "시행일자": ef, "제개정구분명": gubun, "소관부처명": "문화체육관광부"}


def fake(boom=()):
    def get(u):
        if any(b in u for b in boom):
            raise OSError("끊김")
        if "lawSearch" in u:
            if "%EB%8F%84%EC%84%9C%EA%B4%80%EB%B2%95&" not in u and not u.split("query=")[1].startswith("%EB%8F%84%EC%84%9C%EA%B4%80%EB%B2%95&"):
                return json.dumps({"LawSearch": {"law": []}})
            nw = u.split("nw=")[1].split("&")[0]
            items = {"1": [law("111", "20251201")], "3": [law("222", "20261203")], "2": [law("100", "20240101", "타법개정")]}[nw]
            items.append({**law("999", "20250101"), "법령명한글": "도서관법 시행령"})   # 다른 이름은 걸러야 함
            return json.dumps({"LawSearch": {"law": items}})
        if "lawService" in u:
            return json.dumps({"법령": {"조문": {"조문단위": [{"조문번호": "7", "조문내용": "제7조(도서관의 책무) 내용",
                                                   "항": [{"항내용": "① 첫째 항"}]}]},
                                  "부칙": {"부칙단위": {"부칙내용": "이 법은 공포 후 시행한다."}}}})
        raise AssertionError(u)
    return get


class T(unittest.TestCase):
    def setUp(self):
        self._s = L.time.sleep
        L.time.sleep = lambda s: None

    def tearDown(self):
        L.time.sleep = self._s

    def test_current_future_history(self):
        with tempfile.TemporaryDirectory() as d:
            import datetime as dt
            m = L.run(out=d, key="SECRETOC", get=fake(), laws=["도서관법", "없는법"], log=lambda *a: None, today=dt.date(2026, 12, 1))
            idx = list(csv.DictReader(open(os.path.join(d, "index.csv"), encoding="utf-8-sig")))
            self.assertEqual(sorted(r["구분"] for r in idx), ["시행예정", "현행"])
            md = open(os.path.join(d, idx[0]["원문파일"]), encoding="utf-8").read()
            self.assertIn("제7조(도서관의 책무)", md)
            self.assertIn("① 첫째 항", md)
            self.assertIn("공포 후 시행", md)
            hist = list(csv.DictReader(open(os.path.join(d, "history.csv"), encoding="utf-8-sig")))
            self.assertEqual([r["MST"] for r in hist], ["100", "111", "222"])
            self.assertEqual([r["구분"] for r in hist], ["연혁", "현행", "시행예정"])   # API 구분이 아니라 시행일로
            self.assertTrue(all(r["법령명"] == "도서관법" for r in hist))
            self.assertIn("없는법: 같은 이름 법령 없음", m["건너뜀"])
            for f in os.listdir(d):
                if f.endswith((".csv", ".json")):
                    self.assertNotIn("SECRETOC", open(os.path.join(d, f), encoding="utf-8-sig").read())

    def test_network_error_does_not_stop(self):
        with tempfile.TemporaryDirectory() as d:
            m = L.run(out=d, key="K", get=fake(boom=("lawService",)), laws=["도서관법"], log=lambda *a: None)
            self.assertEqual(m["상태"], "일부")
            self.assertTrue(os.path.exists(os.path.join(d, "history.csv")))


if __name__ == "__main__":
    unittest.main()
