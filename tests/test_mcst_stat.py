import csv
import gzip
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
        if "selectMdssFileList" in u:
            i = u.split("anlClsId=")[1]
            if i == "3":
                return json.dumps({"data": [
                    {"creTme": "2023", "cdNm": "항목정의서", "fileNm": "국민독서실태조사_성인_2023_항목정의서.xlsx_1508909338386.upload",
                     "fileSize": "34258", "fileType": "01", "regId": "담당자"},
                    {"creTme": "2023", "cdNm": "데이터파일(txt)", "fileNm": "국민독서실태조사_성인_2023_데이터.txt", "fileSize": "998618",
                     "fileType": "02"}]}).encode()
            if i == "4":   # 운영사 서비스 목록 밖(2026-12-16)
                return json.dumps({"data": [
                    {"creTme": "2018", "cdNm": "데이터파일(txt)", "fileNm": "호텔업운영현황_2018_데이터.txt", "fileSize": "10", "fileType": "02"}]}).encode()
            return json.dumps({"data": []}).encode()
        if "getArtclList" in u:
            return json.dumps({"rspnsResult": {"rspnsCd": "0", "rspnsData": [
                {"artcId": "3", "artcNm": "지역", "vrblNm": "R3", "cdVl": "1", "cdNm": "서울"}]}}).encode()
        if "getStatsInfo" in u:
            tid = u.split("statsMngNo=")[1].split("&")[0]
            if tid in fail:
                return json.dumps({"rspnsResult": {"rspnsCd": "3", "rspnsMsg": "NODATA_ERROR"}}).encode()
            return json.dumps({"rspnsResult": {"rspnsCd": "0", "rspnsMsg": "NORMAL_SERVICE", "rspnsData": [
                {"statsMngNo": tid, "artcVlList": [
                    {"ROW1": "경기", "COL1": "도서관 수(관)", "년도": "2024", "artcDataVl": "300", "ROW1_SORT": "10", "SORT_ORD": "1",
                     "userMgmNo": "stc_x"},
                    {"ROW1": "서울", "COL1": "도서관 수(관)", "년도": "2024", "artcDataVl": "200", "ROW1_SORT": "2"}]}]}}).encode()
        raise AssertionError(u)
    return get


class T(unittest.TestCase):
    def test_list_without_key(self):
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(), key="", log=lambda *a: None, wait=0, post=None, mdss=False)
            self.assertEqual(meta["통계표"], 2)
            self.assertEqual(meta["상태"], "일부")
            rows = list(csv.DictReader(open(os.path.join(d, "tables.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["분류경로"], "문화>전국도서관통계")
            text = open(os.path.join(d, "tables.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("담당자", text)
            self.assertFalse(os.path.exists(os.path.join(d, "tables")))

    def test_data_with_key_masks_and_drops_person(self):
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(fail=("T2",)), key="SECRETKEY123", log=lambda *a: None, wait=0, mdss_max=5)
            self.assertEqual(meta["통계표자료"]["받음"], 1)
            self.assertEqual(meta["통계표자료"]["실패"], 1)
            t1 = gzip.open(os.path.join(d, "tables", "T1.csv.gz"), "rt", encoding="utf-8-sig").read()
            self.assertIn("경기", t1)
            self.assertTrue(t1.splitlines()[0].startswith("년도,"))
            self.assertTrue(t1.splitlines()[0].endswith(",값"))
            self.assertNotIn("stc_x", t1)
            self.assertNotIn("SORT", t1)
            for f in os.listdir(d):
                p = os.path.join(d, f)
                if os.path.isfile(p):
                    self.assertNotIn("SECRETKEY123", open(p, encoding="utf-8-sig").read())

    def test_issue_key_at_runtime_never_saved(self):
        calls = []

        def post(u, body):
            calls.append(json.loads(body))
            return b"AUTOKEY0123456789XYZ"
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(), key="", log=lambda *a: None, wait=0, post=post, mdss_max=5)
            self.assertEqual(meta["인증값"], "실행 때 발급")
            self.assertEqual(meta["MDSS"]["조사연도"], 1)
            self.assertEqual(meta["MDSS"]["코드북누적"], 1)
            cat = list(csv.DictReader(open(os.path.join(d, "mdss", "catalog.csv"), encoding="utf-8-sig")))
            self.assertEqual(cat[0]["조사"], "국민독서실태조사_성인")
            self.assertEqual(cat[0]["원자료크기"], "998618")
            files = open(os.path.join(d, "mdss", "files.csv"), encoding="utf-8-sig").read()
            self.assertNotIn(".upload", files)
            self.assertNotIn("담당자", files)
            cb = gzip.open(os.path.join(d, "mdss", "codebook", "3_2023.csv.gz"), "rt", encoding="utf-8-sig").read()
            self.assertIn("R3", cb)
            self.assertEqual(calls[0]["organization"], m.ORG)
            self.assertEqual(meta["통계표자료"]["받음"], 2)
            for root, _, fs in os.walk(d):
                for f in fs:
                    p = os.path.join(root, f)
                    raw = gzip.open(p, "rb").read() if p.endswith(".gz") else open(p, "rb").read()
                    self.assertNotIn(b"AUTOKEY0123456789XYZ", raw)

    def test_mdss_outside_service_list_dropped(self):
        # 2026-12-16 문화셈터 운영사: 서비스 목록 밖 자료는 두지 않음 — 파일 목록·코드북에서 빼고 앞서 받은 코드북도 지움
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "mdss", "codebook"))
            old = os.path.join(d, "mdss", "codebook", "4_2018.csv.gz")
            open(old, "wb").write(gzip.compress(b"x"))
            meta = m.run(out=d, get=fake_get(), key="", log=lambda *a: None, wait=0, post=lambda u, b: b"K12345678901234", mdss_max=5)
            self.assertEqual(meta["MDSS"]["목록 밖이라 뺌(번호_연도)"], ["4_2018"])
            self.assertFalse(os.path.exists(old))
            files = open(os.path.join(d, "mdss", "files.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("호텔업", files)
            self.assertIn("국민독서실태조사", files)

    def test_issue_failure_lists_only(self):
        def post(u, body):
            raise OSError("막힘")
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(), key="", log=lambda *a: None, wait=0, post=post, mdss_max=5)
            self.assertEqual(meta["통계표"], 2)
            self.assertEqual(meta["MDSS"]["코드북누적"], 0)
            self.assertIn("목록만", meta["통계표자료"])

    def test_list_reused_within_30_days(self):
        with tempfile.TemporaryDirectory() as d:
            m.run(out=d, get=fake_get(), key="", log=lambda *a: None, wait=0, post=None, mdss=False)
            meta = m.run(out=d, get=fake_get(boom=("menu/sub/items",)), key="", log=lambda *a: None, wait=0, post=None,
                         mdss=False)
            self.assertEqual(meta["통계표"], 2)

    def test_size_guard(self):
        with tempfile.TemporaryDirectory() as d:
            tables = [{"관리번호": f"T{i}", "표이름": "x", "조사": ""} for i in (1, 2)]
            r = m.fetch_data(fake_get(), "K", tables, d, 5, log=lambda *a: None, wait=0, max_mb=0, workers=1)
            self.assertTrue(r["용량초과"])
            self.assertEqual(r["받음"], 1)

    def test_network_error_does_not_stop(self):
        # 한 가지(S2)와 보고서 목록이 끊겨도 끝까지 가고, 나머지는 남는다
        with tempfile.TemporaryDirectory() as d:
            meta = m.run(out=d, get=fake_get(boom=("upMgmNo=S2", "statReport")), key="", log=lambda *a: None, wait=0,
                         post=None)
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
