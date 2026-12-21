"""subway_timetable 수집기 시험: 열차별로 묶기, 자정 넘는 시각, 망 오류가 나도 끝까지 가기, 키 가리기."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import subway_timetable as st  # noqa: E402


def fake(fail_station=None):
    def get(url, key):
        if "SearchInfoBySubwayNameService" in url:
            import urllib.parse
            nm = urllib.parse.unquote(urllib.parse.unquote(url.rstrip("/").split("/")[-1]))
            if nm == fail_station:
                raise RuntimeError("connection reset " + url.replace(key, "***"))
            num = "07호선" if nm in st.LINES["7"]["stations"] and nm not in st.LINES["1"]["stations"] else "01호선"
            return {"SearchInfoBySubwayNameService": {"row": [{"LINE_NUM": num, "STATION_NM": nm, "STATION_CD": "C" + nm},
                                                               {"LINE_NUM": "07호선", "STATION_NM": nm, "STATION_CD": "S" + nm}]}}
        cd, w, io = url.rstrip("/").split("/")[-3:]
        if w != "1" or io != "1":
            return {"RESULT": {"CODE": "INFO-200"}}
        import urllib.parse
        nm = urllib.parse.unquote(cd[1:])
        rows = []
        for L in st.LINES.values():
            if nm in L["stations"]:
                i = L["stations"].index(nm)
                rows.append({"TRAIN_NO": "K1", "ARRIVETIME": f"23:{50 + i:02d}:00" if i < 10 else "00:01:00",
                             "LEFTTIME": f"23:{50 + i:02d}:30" if i < 10 else "00:01:30", "EXPRESS_YN": "D", "SUBWAYENAME": "끝"})
        return {"SearchSTNTimeTableByIDService": {"RESULT": {"CODE": "INFO-000"}, "row": rows}}
    return get


class T(unittest.TestCase):
    def test_secs(self):
        self.assertEqual(st.secs("00:00:00"), -1)
        self.assertEqual(st.secs("05:10:30"), 5 * 3600 + 630)
        self.assertEqual(st.secs("00:30:00"), 24 * 3600 + 1800)

    def test_group(self):
        res, fails = st.collect("KEY", get=fake(), log=lambda *a: None)
        tr = res["lines"]["1"]["days"]["1"]["1"]
        self.assertEqual(len(tr), 1)
        self.assertEqual(len(tr[0][3]), len(st.LINES["1"]["stations"]))
        self.assertEqual(fails, [])

    def test_network_error_continues(self):
        res, fails = st.collect("SECRETKEY", get=fake("부천"), log=lambda *a: None)
        self.assertTrue(any("부천" in f for f in fails))
        self.assertFalse(any("SECRETKEY" in f for f in fails))
        self.assertEqual(len(res["lines"]["1"]["days"]["1"]["1"][0][3]), len(st.LINES["1"]["stations"]) - 1)
        self.assertIn("7", res["lines"])


if __name__ == "__main__":
    unittest.main()
