import json, os, sys, tempfile, unittest, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import gg  # noqa: E402


class TGG(unittest.TestCase):
    def test_parse_and_run(self):
        page = {"TBGGIBLLBR": [{"head": [{"list_total_count": 2}, {"RESULT": {"CODE": "INFO-000", "MESSAGE": "정상"}}, {"api_version": "1.0"}]},
                               {"row": [{"SIGUN_NM": "부천시", "LIBRRY_NM": "상동도서관", "TELNO": "032-000-0000", "REFINE_WGS84_LAT": "37.5", "REFINE_WGS84_LOGT": "126.777"},
                                        {"SIGUN_NM": "수원시", "LIBRRY_NM": "가도서관"}]}]}
        with tempfile.TemporaryDirectory() as d:
            json.dump({"목록": [{"pk": "1", "inf": "X", "res": "TBGGIBLLBR", "이름": "경기도 공공도서관 현황"},
                                {"pk": "2", "inf": "Y", "res": "Nope", "이름": "없는 것"}]}, open(os.path.join(d, "c.json"), "w"))
            def get(url):
                self.assertIn("KEY=SECRETKEY99", url)
                if "TBGGIBLLBR" in url:
                    return json.dumps(page, ensure_ascii=False)
                return json.dumps({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}, ensure_ascii=False)
            os.environ["GG_KEY"] = "SECRETKEY99"
            try:
                s = gg.run(get=get, out=os.path.join(d, "out"), cat=os.path.join(d, "c.json"), log=lambda *a: None, today=dt.date(2026, 11, 30))
            finally:
                del os.environ["GG_KEY"]
            self.assertEqual(s["TBGGIBLLBR"]["상태"], "성공")
            self.assertEqual(s["TBGGIBLLBR"]["건수"], 2)
            self.assertEqual(s["Nope"]["상태"], "실패")
            for root, _, files in os.walk(os.path.join(d, "out")):
                for fn in files:
                    t = open(os.path.join(root, fn), encoding="utf-8-sig").read()
                    self.assertNotIn("SECRETKEY99", t)
                    self.assertNotIn("032-000-0000", t)
                    self.assertNotIn("37.5", t)
                    self.assertNotIn("126.777", t)   # 2026-12-04: 경도 칸(REFINE_WGS84_LOGT)이 걸러지지 않던 것
            meta = json.load(open(os.path.join(d, "out", "TBGGIBLLBR", "meta.json"), encoding="utf-8"))
            self.assertIn("경기데이터드림", meta["이용조건"])


if __name__ == "__main__":
    unittest.main()
