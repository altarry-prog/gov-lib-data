import csv
import gzip
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import mcst_mdss_files as mf  # noqa: E402

FILES = {
    3: [{"creTme": "2023", "fileNm": "국민독서실태조사_성인_2023_항목정의서.xlsx", "fileType": "01", "fileSeqNo": "1"},
        {"creTme": "2023", "fileNm": "국민독서실태조사_성인_2023_데이터.txt_1725254843704.upload", "fileType": "02",
         "fileSeqNo": "2", "filePathNm": "/web/x.txt", "fileSize": "10"}],
    4: [{"creTme": "2018", "fileNm": "도서관통계조사_2018_데이터.txt", "fileType": "02", "fileSeqNo": "2"}],
}


def fake(log, boom=()):
    def req(method, u, body=None, headers=None):
        log.append((method, u, body))
        if any(b in u for b in boom):
            raise OSError("끊김")
        if "selectMdssFileList" in u:
            i = int(u.split("anlClsId=")[1])
            return 200, {}, json.dumps({"data": FILES.get(i, [])}).encode()
        if "savePostRequest" in u:
            return 200, {"Content-Type": "application/json"}, b'{"status":"SUCCESS"}'
        if "file/download" in u:
            if "anlClsId=4" in u and "reqFileType=07" in u:
                return 200, {"Content-Type": "application/json"}, b'{"status":500}'
            return 200, {"Content-Type": "application/octet-stream",
                         "Content-Disposition": "attachment; filename=data.csv"}, "ID,R3\n1,1\n".encode()
        if "insertExcelDownLog" in u:
            return 200, {}, b"{}"
        raise AssertionError(u)
    return req


class T(unittest.TestCase):
    def test_formal_request_then_download(self):
        log = []
        with tempfile.TemporaryDirectory() as d:
            meta = mf.run(d, req=fake(log), max_id=5, log=lambda *a: None, wait=0, pause=0)
            self.assertEqual(meta["받음"], 2)
            idx = list(csv.DictReader(open(os.path.join(d, "index.csv"), encoding="utf-8-sig")))
            self.assertEqual(sorted(r["번호"] for r in idx), ["3", "4"])
            self.assertEqual(idx[0]["요청형식"], "CSV")
            self.assertEqual(idx[1]["요청형식"], "텍스트")        # CSV 가 안 되면 텍스트로 다시
            self.assertNotIn(".upload", idx[0]["원본파일"])
            self.assertEqual(gzip.open(os.path.join(d, idx[0]["저장파일"])).read(), b"ID,R3\n1,1\n")
            # 내려받기 전에 반드시 요청서를 낸다(소속·사용목적 포함)
            seq = [m for m, u, _ in log if "savePostRequest" in u or "file/download" in u]
            first_post = next(i for i, (m, u, _) in enumerate(log) if "savePostRequest" in u)
            first_dl = next(i for i, (m, u, _) in enumerate(log) if "file/download" in u)
            self.assertLess(first_post, first_dl)
            body = next(b for m, u, b in log if "savePostRequest" in u).decode()
            self.assertIn(mf.ORG, body)
            self.assertIn("문화정책", body)
            self.assertTrue(seq)
            # 다시 돌리면 받은 파일은 건너뛴다
            log.clear()
            meta2 = mf.run(d, req=fake(log), max_id=5, log=lambda *a: None, wait=0, pause=0)
            self.assertEqual(meta2["받음"], 0)
            self.assertFalse(any("file/download" in u for _, u, _ in log))

    def test_list_cached_and_priority(self):
        log = []
        with tempfile.TemporaryDirectory() as d:
            mf.run(d, req=fake(log), max_id=5, log=lambda *a: None, wait=0, pause=0)
            log.clear()
            mf.run(d, req=fake(log), max_id=5, log=lambda *a: None, wait=0, pause=0)
            self.assertFalse(any("selectMdssFileList" in u for _, u, _ in log))   # 두 번째는 목록을 다시 안 돎
        log = []
        with tempfile.TemporaryDirectory() as d:
            mf.run(d, req=fake(log), max_id=5, log=lambda *a: None, wait=0, pause=0)
            dl = [u for _, u, _ in log if "file/download" in u]
            self.assertIn("anlClsId=3", dl[0])   # 독서실태조사가 먼저

    def test_network_error_does_not_stop(self):
        log = []
        with tempfile.TemporaryDirectory() as d:
            meta = mf.run(d, req=fake(log, boom=("anlClsId=3&",)), max_id=5, log=lambda *a: None, wait=0, pause=0)
            self.assertEqual(meta["받음"], 1)
            self.assertEqual(meta["실패"], 1)
            self.assertEqual(meta["상태"], "일부")


class TAllow(unittest.TestCase):
    """2026-12-16 문화셈터 운영사 회신: 서비스 목록(catalog/mdss_allow.json)에 없는 데이터는 지운다."""

    def test_classify_real_names(self):
        a = mf.load_allow()
        ok = [("2025년 도서관통계 원자료", "2025"), ("외래관광객실태조사", "2014"), ("문화예술인실태조사", "2006"),
              ("국민독서실태조사_1. 성인_(2025 기준)", "2025"), ("2024년 기준 콘텐츠산업조사(컴퓨터 게임방 운영업)", "2025"),
              ("국내여행조사_해외여행", "2018"), ("문화예술교육조사", "2021"), ("국민체력실태조사_노인", "2015"),
              ("문화체육관광일자리현황조사_3분기", "2023")]
        no = [("관광사업체기초통계조사", "2014"), ("문화향수실태조사", "2018"), ("호텔업운영현황", "2018"),
              ("관광산업조사_전체", "2019"), ("국제문화교류실태조사", "2023"), ("콘텐츠산업조사", "2019"),
              ("국민생활체육참여실태조사(2014~2016)", "2016"), ("2024년 콘텐츠산업조사(2023년 기준)_게임산업 추가", "2023"),
              ("국민독서실태조사_성인", "2024")]
        for n, y in ok:
            self.assertTrue(mf.allowed(n, y, a), n)
        for n, y in no:
            self.assertFalse(mf.allowed(n, y, a), n)

    def test_unlisted_not_downloaded_and_old_pruned(self):
        FILES[5] = [{"creTme": "2014", "fileNm": "관광사업체기초통계조사_2014_데이터.txt", "fileType": "02", "fileSeqNo": "2"}]
        try:
            log = []
            with tempfile.TemporaryDirectory() as d:
                # 앞서(목록 받기 전) 받아 둔 목록 밖 파일
                os.makedirs(os.path.join(d, "files"))
                old = os.path.join(d, "files", "5_2014_2.csv.gz")
                open(old, "wb").write(gzip.compress(b"x"))
                with open(os.path.join(d, "index.csv"), "w", encoding="utf-8-sig", newline="") as fh:
                    w = csv.DictWriter(fh, fieldnames=mf.COLS)
                    w.writeheader()
                    w.writerow({"번호": "5", "연도": "2014", "조사": "관광사업체기초통계조사", "원본파일": "관광사업체기초통계조사_2014_데이터.txt",
                                "저장파일": "files/5_2014_2.csv.gz", "요청형식": "CSV", "바이트": "1", "받은날": "2026-12-01", "상태": "받음"})
                meta = mf.run(d, req=fake(log), max_id=6, log=lambda *a: None, wait=0, pause=0)
                self.assertFalse(os.path.exists(old))
                self.assertEqual(len(meta["목록 밖이라 지움"]), 1)
                self.assertFalse(any("anlClsId=5" in u for _, u, _ in log if "savePostRequest" in u or "file/download" in u))
                idx = list(csv.DictReader(open(os.path.join(d, "index.csv"), encoding="utf-8-sig")))
                self.assertEqual(sorted(r["번호"] for r in idx), ["3", "4"])
        finally:
            FILES.pop(5, None)

    def test_catalog_has_200(self):
        a = mf.load_allow()
        self.assertEqual(len(a["목록"]), 200)
        self.assertIn(["도서관통계조사", "전체", 2025], a["목록"])


if __name__ == "__main__":
    unittest.main()
