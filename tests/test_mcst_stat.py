import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import mcst_stat as m  # noqa: E402


def node(mg, title, low):
    return {"mgmNo": mg, "title": title, "lowerLevelYn": low, "kosisYn": None, "fstRegNm": "담당자", "userName": "x"}


TREE = {
    "STBL-1014250": [node("S1", "전국도서관통계", "Y"), node("S2", "국민여가활동조사", "Y")],
    "S1": [node("T1", "지역별도서관현황", "N")],
    "S2": [node("T2", "여가활동 참여율", "N")],
}


def fake_get(fail=(), boom=()):
    def get(u):
        if any(b in u for b in boom):
            raise OSError("연결 끊김")
        if "menu/sub/items" in u:
            up = u.split("upMgmNo=")[1]
            return json.dumps({"status": "SUCCESS", "data": TREE.get(up, [])}).encode()
        if "statReport/home/list" in u:
            return json.dumps([{"reportId": "RPT-1", "title": "2026년 공공도서관 통계조사", "createDate": "2026-11-26",
                                "attachmentId": "SRF-1"}]).encode()
        if "getStatsInfo" in u:
            tid = u.split("statsMngNo=")[1].split("&")[0]
            if tid in fail:
                return json.dumps({"err": "NODATA_ERROR", "errMsg": "데이터없음"}).encode()
            return json.dumps({"result": {"rows": [
                {"지역": "경기", "연도": "2024", "값": "300", "userMgmNo": "stc_x"},
                {"지역": "서울", "연도": "2024", "값": "200", "userMgmNo": "stc_x"}]}}).encode()
        raise AssertionError(u)
    return get


class T(unittest.TestCase):
    def test_list_without_key(self):
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(), key="", log=lambda *a: None, wait=0)
            self.assertEqual(meta["통계표"], 2)
            self.assertEqual(meta["상태"], "일부")
            rows = list(csv.DictReader(open(os.path.join(d, "tables.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["분류경로"], "문화>전국도서관통계")
            text = open(os.path.join(d, "tables.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("담당자", text)
            self.assertFalse(os.path.exists(os.path.join(d, "tables")))

    def test_data_with_key_masks_and_drops_person(self):
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(fail=("T2",)), key="SECRETKEY123", log=lambda *a: None, wait=0)
            self.assertEqual(meta["통계표자료"]["받음"], 1)
            self.assertEqual(meta["통계표자료"]["실패"], 1)
            t1 = open(os.path.join(d, "tables", "T1.csv"), encoding="utf-8-sig").read()
            self.assertIn("경기", t1)
            self.assertNotIn("stc_x", t1)
            for f in os.listdir(d):
                p = os.path.join(d, f)
                if os.path.isfile(p):
                    self.assertNotIn("SECRETKEY123", open(p, encoding="utf-8-sig").read())

    def test_network_error_does_not_stop(self):
        # 한 가지(S2)와 보고서 목록이 끊겨도 끝까지 가고, 나머지는 남는다
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(boom=("upMgmNo=S2", "statReport")), key="", log=lambda *a: None, wait=0)
            self.assertEqual(meta["통계표"], 1)
            self.assertEqual(len(meta["건너뛴가지"]), 1)
            self.assertTrue(str(meta["통계보고서"]).startswith("실패"))

    def test_failed_goes_last_and_waits(self):
        import datetime as dt
        tables = [{"관리번호": "A", "표이름": "x", "조사": ""}, {"관리번호": "B", "표이름": "도서관", "조사": ""}]
        today = dt.date(2026, 12, 1)
        o = m.order(tables, {"B": {"날짜": "2026-11-30"}}, today)
        self.assertEqual([t["관리번호"] for t in o], ["A"])
        o = m.order(tables, {"B": {"날짜": "2026-11-20"}}, today)
        self.assertEqual([t["관리번호"] for t in o], ["A", "B"])


if __name__ == "__main__":
    unittest.main()
