import csv, gzip, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import file_bulk as FB

LIST = [
    {"목록명": "경기도 부천시_작은도서관 현황", "목록유형": "FILE", "기관명": "경기도 부천시", "분류체계": "문화관광 - 문화예술", "데이터 확장자": "CSV",
     "목록 수정일": "2026-10-01", "다운로드_활용신청건수": "50", "목록 URL": "https://www.data.go.kr/data/1001/fileData.do"},
    {"목록명": "어느시_주차장 현황", "목록유형": "FILE", "분류체계": "교통물류", "목록 URL": "https://www.data.go.kr/data/1002/fileData.do"},
    {"목록명": "어느시_정책연구용역 현황", "목록유형": "FILE", "분류체계": "문화관광", "목록 URL": "https://www.data.go.kr/data/1003/fileData.do"},
    {"목록명": "어느시_축제 안내", "목록유형": "FILE", "기관명": "어느시", "분류체계": "문화관광 - 관광", "데이터 확장자": "PDF",
     "목록 수정일": "2026-09-01", "다운로드_활용신청건수": "5", "목록 URL": "https://www.data.go.kr/data/1004/fileData.do"},
]
CSV = "도서관명,소재지도로명주소,전화번호,위도,장서수\n가작은도서관,경기도 부천시 길주로 1,032-000-0000,37.5,3000\n나작은도서관,경기도 부천시 소사로 2,032-111-1111,37.4,2000\n"


def get(url, timeout=0):
    if url.endswith("fileData.do"):
        pk = url.split("/data/")[1].split("/")[0]
        return (f"<table><tr><th>이용허락범위</th><td>이용허락범위 제한 없음</td></tr></table>"
                f"<button onclick=\"fileDetailObj.fn_fileDataDown('{pk}', 'uddi:x', '','1', '1')\">").encode()
    if "FILE_1001" in url:
        return CSV.encode("cp949")
    if "FILE_1004" in url:
        return b"%PDF-1.4 " + b"x" * 300
    raise OSError(url)


def post(url, data, timeout=0):
    return json.dumps({"status": True, "atchFileId": "FILE_" + data["publicDataPk"], "fileDetailSn": "1"}).encode()


class T(unittest.TestCase):
    def test_stuck_item_is_skipped(self):
        # 2026-12-07: 한 자료가 멈춰도 그 건만 실패로 적고 다음 자료를 받는다
        import time
        def slow(url, timeout=0):
            if "FILE_1001" in url:
                time.sleep(30)
            return get(url)
        old, FB.ITEM_SECONDS = FB.ITEM_SECONDS, 1
        try:
            with tempfile.TemporaryDirectory() as d:
                t0 = time.time()
                s = FB.run(os.path.join(d, "data"), os.path.join(d, "raw"), "K", get=slow, post=post, rows=LIST, today="2026-12-07", log=lambda *a: None, delay=0)
                self.assertLess(time.time() - t0, 20)
                self.assertEqual((s["받은 자료"], s["실패"], s["남은 것"]), (1, 1, 0))
                st = FB.load_state(os.path.join(d, "data", "_state.csv"))
                self.assertIn("넘게 걸려 건너뜀", st["1001"]["비고"])
        finally:
            FB.ITEM_SECONDS = old

    def test_run_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            out, raw = os.path.join(d, "data"), os.path.join(d, "raw")
            s = FB.run(out, raw, "K", get=get, post=post, rows=LIST, today="2026-11-29", log=lambda *a: None, delay=0)
            self.assertEqual(s["후보"], 2)                       # 주차장·정책연구는 뺌
            self.assertEqual(s["받은 자료"], 2)
            m = json.load(open(os.path.join(out, "1001", "meta.json"), encoding="utf-8"))
            self.assertEqual(m["건수"], 2)
            self.assertIn("제한 없음", m["이용조건"])
            self.assertIn("전화번호", m["뺀 칸"])
            self.assertIn("위도", m["뺀 칸"])
            txt = gzip.open(os.path.join(out, "1001", "latest.csv.gz"), "rt", encoding="utf-8-sig").read()
            self.assertNotIn("032-", txt)
            self.assertIn("장서수", txt)
            bs = list(csv.DictReader(open(os.path.join(out, "1001", "by_sigungu.csv"), encoding="utf-8-sig")))
            self.assertEqual((bs[0]["시도"], bs[0]["시군구"], bs[0]["값"]), ("경기도", "부천시", "2"))
            self.assertTrue(os.path.exists(os.path.join(raw, "1004.pdf")))
            # 원천 수정일이 같으면 다시 받지 않음
            s2 = FB.run(out, os.path.join(d, "raw2"), "K", get=get, post=post, rows=LIST, today="2026-11-30", log=lambda *a: None, delay=0)
            self.assertEqual(s2["이번에 본 것"], 0)


class TSameFile(unittest.TestCase):
    def test_same_file_only_updates_dates(self):
        """2026-12-24: 수정일만 달라지고 속이 같은 파일은 원본을 또 쌓지 않는다. 칸이 빈 목록으로 받았던 것은 다시 만든다."""
        with tempfile.TemporaryDirectory() as d:
            out, go = os.path.join(d, "data"), dict(get=get, post=post, log=lambda *a: None, delay=0)
            FB.run(out, os.path.join(d, "r1"), "K", rows=[{**LIST[0], "기관명": ""}, LIST[3]], today="2026-12-23", **go)
            later = [{**r, "목록 수정일": "2026-11-20"} for r in LIST]
            s = FB.run(out, os.path.join(d, "r2"), "K", rows=later, today="2026-12-24", **go)
            self.assertEqual((s["받은 자료"], os.listdir(os.path.join(d, "r2"))), (2, ["1001.csv"]))
            for pk, org in (("1001", "경기도 부천시"), ("1004", "어느시")):
                m = json.load(open(os.path.join(out, pk, "meta.json"), encoding="utf-8"))
                self.assertEqual((m["기준일"], m["제공기관"]), ("2026-11-20", org))
            st = FB.load_state(os.path.join(out, "_state.csv"))
            self.assertEqual((st["1001"]["건수"], st["1004"]["상태"]), ("2", "성공(원본만)"))
            self.assertEqual(FB.run(out, os.path.join(d, "r3"), "K", rows=later, today="2026-12-25", **go)["이번에 본 것"], 0)


class TBigToRelease(unittest.TestCase):
    def test_big_clean_file_goes_to_release(self):
        old = FB.BIG
        FB.BIG = 10                                            # 시험용: 10바이트 넘으면 큰 것
        try:
            with tempfile.TemporaryDirectory() as d:
                out, raw = os.path.join(d, "data"), os.path.join(d, "raw")
                FB.run(out, raw, "K", get=get, post=post, rows=LIST, today="2026-11-30", log=lambda *a: None, delay=0)
                self.assertFalse(os.path.exists(os.path.join(out, "1001", "latest.csv.gz")))   # 본문에서 빠짐
                self.assertTrue(os.path.exists(os.path.join(raw, "1001-latest.csv.gz")))       # Release 로 올라갈 곳
                self.assertTrue(os.path.exists(os.path.join(out, "1001", "by_sigungu.csv")))   # 집계는 본문에 남음
                m = json.load(open(os.path.join(out, "1001", "meta.json"), encoding="utf-8"))
                self.assertIn("files-2026-11-30", m["정리본"])
                self.assertEqual(len(m["정리본 sha256"]), 64)
                # 이미 본문에 있던 큰 정리본도 다음 실행 때 옮김
                os.makedirs(os.path.join(out, "9999"))
                with gzip.open(os.path.join(out, "9999", "latest.csv.gz"), "wt") as f:
                    f.write("a,b\n" * 50)
                FB.run(out, os.path.join(d, "raw2"), "K", get=get, post=post, rows=LIST, today="2026-12-01", log=lambda *a: None, delay=0)
                self.assertFalse(os.path.exists(os.path.join(out, "9999", "latest.csv.gz")))
                self.assertTrue(os.path.exists(os.path.join(d, "raw2", "9999-latest.csv.gz")))
        finally:
            FB.BIG = old


class TFailedLast(unittest.TestCase):
    def test_failed_not_retried_within_week_and_go_last(self):
        rows = LIST + [{"목록명": "어느시_박물관 유물", "목록유형": "FILE", "기관명": "어느시", "분류체계": "문화관광", "데이터 확장자": "CSV",
                        "목록 수정일": "2026-10-01", "다운로드_활용신청건수": "999", "목록 URL": "https://www.data.go.kr/data/1008/fileData.do"}]
        with tempfile.TemporaryDirectory() as d:
            out, raw = os.path.join(d, "data"), os.path.join(d, "raw")
            s = FB.run(out, raw, "K", get=get, post=post, rows=rows, today="2026-11-30", log=lambda *a: None, delay=0)
            self.assertEqual(s["실패"], 1)                         # 1008 은 받을 수 없음
            s = FB.run(out, raw, "K", get=get, post=post, rows=rows, today="2026-12-01", log=lambda *a: None, delay=0)
            self.assertEqual(s["이번에 본 것"], 0)                  # 7일 안에는 다시 안 함
            seen = []
            FB.run(out, raw, "K", get=get, post=post, rows=rows, today="2026-12-08", log=lambda *a: seen.append(a[0]), delay=0)
            self.assertTrue(any("1008" in x or "박물관" in x for x in seen))   # 7일 지나면 다시 함

    def test_cut_connection_is_retried_next_day(self):
        """2026-12-23: 원천이 잠깐 끊은 자료는 한 주가 아니라 하루 뒤에 다시. 같은 날에는 다시 안 한다."""
        rows = [{"목록명": "어느시_박물관 유물", "목록유형": "FILE", "기관명": "어느시", "분류체계": "문화관광", "데이터 확장자": "CSV",
                 "목록 수정일": "2026-10-01", "목록 URL": "https://www.data.go.kr/data/1008/fileData.do"}]

        def cut(u, *a, **k):
            raise OSError("Remote end closed connection without response")
        with tempfile.TemporaryDirectory() as d:
            go = lambda day: FB.run(os.path.join(d, "data"), os.path.join(d, "raw"), "K", get=cut, post=post, rows=rows, today=day, log=lambda *a: None, delay=0)["이번에 본 것"]
            self.assertEqual([go("2026-12-01"), go("2026-12-01"), go("2026-12-02")], [1, 0, 1])

    def test_external_link_is_not_failure(self):
        rows = LIST + [{"목록명": "어느시_관광업 현황", "목록유형": "FILE", "기관명": "어느시", "분류체계": "문화관광", "데이터 확장자": "CSV",
                        "목록 수정일": "2026-10-01", "다운로드_활용신청건수": "999", "목록 URL": "https://www.data.go.kr/data/1009/fileData.do"}]

        def get2(url, timeout=0):
            if "/data/1009/" in url:
                return b"<a onclick=\"fn_fileDataGoLink('1009')\">\xeb\xb0\x94\xeb\xa1\x9c\xea\xb0\x80\xea\xb8\xb0</a>"
            return get(url, timeout)
        with tempfile.TemporaryDirectory() as d:
            out, raw = os.path.join(d, "data"), os.path.join(d, "raw")
            s = FB.run(out, raw, "K", get=get2, post=post, rows=rows, today="2026-11-30", log=lambda *a: None, delay=0)
            self.assertEqual(s["외부 링크"], 1)
            self.assertEqual(s["실패"], 0)
            s = FB.run(out, raw, "K", get=get2, post=post, rows=rows, today="2026-12-20", log=lambda *a: None, delay=0)
            self.assertEqual(s["이번에 본 것"], 0)                  # 외부 링크는 다시 하지 않음


if __name__ == "__main__":
    unittest.main()


class TTier2(unittest.TestCase):
    def test_class_only_comes_after_name(self):
        rows = LIST + [{"목록명": "어느군_마을 이야기 자료", "목록유형": "FILE", "분류체계": "문화관광 - 문화예술", "다운로드_활용신청건수": "999",
                        "목록 URL": "https://www.data.go.kr/data/1005/fileData.do"},
                       {"목록명": "어느군_풍경 사진", "목록유형": "FILE", "분류체계": "문화관광", "데이터 확장자": "JPG", "목록 URL": "https://www.data.go.kr/data/1007/fileData.do"},
                       {"목록명": "어느군_장례식장 현황", "목록유형": "FILE", "분류체계": "문화관광", "목록 URL": "https://www.data.go.kr/data/1006/fileData.do"}]
        got = FB.pick(rows)
        pks = [x["pk"] for x in got]
        self.assertIn("1005", pks)                       # 분류체계만 문화관광 → 2순위로 들어옴
        self.assertNotIn("1006", pks)                    # 빼는 낱말은 그대로
        self.assertNotIn("1007", pks)                    # 2순위 사진·영상은 뺌
        self.assertEqual(pks[-1], "1005")                # 내려받기 많아도 1순위 뒤


class TBucheonFirst(unittest.TestCase):
    def test_bucheon_then_gyeonggi_first(self):
        rows = [{"목록명": "서울특별시_도서관 현황", "목록유형": "FILE", "기관명": "서울특별시", "다운로드_활용신청건수": "900",
                 "목록 URL": "https://www.data.go.kr/data/2001/fileData.do"},
                {"목록명": "경기도 수원시_도서관 현황", "목록유형": "FILE", "기관명": "경기도 수원시", "다운로드_활용신청건수": "5",
                 "목록 URL": "https://www.data.go.kr/data/2002/fileData.do"},
                {"목록명": "경기도 부천시_도서관 현황", "목록유형": "FILE", "기관명": "경기도 부천시", "다운로드_활용신청건수": "1",
                 "목록 URL": "https://www.data.go.kr/data/2003/fileData.do"}]
        self.assertEqual([x["pk"] for x in FB.pick(rows)], ["2003", "2002", "2001"])


class TBrokenLetters(unittest.TestCase):
    """2026-12-25: 글자 한 개 깨진 cp949 파일을 utf-8 로 읽어 표 전체가 깨져 저장됐다."""
    def test_decode(self):
        b = "도서관명,서명\n가도서관,바다의 아이들\n".encode("cp949").replace("의".encode("cp949"), b"\xff")
        self.assertEqual(FB.table_rows(b)[0], ["도서관명", "서명"])
        self.assertEqual(FB.table_rows("도서관명\t서명\r\n가도서관\t나\r\n".encode("utf-16"))[1], [{"도서관명": "가도서관", "서명": "나"}])

    def test_broken_table_is_received_again_once(self):
        with tempfile.TemporaryDirectory() as d:
            out, raw, seen = os.path.join(d, "data"), os.path.join(d, "raw"), []
            def spy(url, timeout=0):
                seen.append(url)
                return get(url)
            FB.run(out, raw, "K", get=get, post=post, rows=LIST, today="2026-12-01", log=lambda *a: None, delay=0)
            mp = os.path.join(out, "1001", "meta.json")
            m = json.load(open(mp, encoding="utf-8"))
            m["남긴 칸"] = ["\ufffd\ufffd"]
            json.dump(m, open(mp, "w", encoding="utf-8"), ensure_ascii=False)
            FB.run(out, raw, "K", get=spy, post=post, rows=LIST, today="2026-12-26", log=lambda *a: None, delay=0)
            self.assertIn("도서관명", json.load(open(mp, encoding="utf-8"))["남긴 칸"])
            n = len(seen)
            self.assertTrue(n)
            FB.run(out, raw, "K", get=spy, post=post, rows=LIST, today="2026-12-27", log=lambda *a: None, delay=0)
            self.assertEqual(len(seen), n)


class TUnseenFirst(unittest.TestCase):
    def test_unseen_then_bucheon_then_library(self):
        # 2026-12-25: 수정일만 바뀐 자료가 많을 때 한 번도 안 본 자료를 먼저 받는다
        def row(pk, name, org):
            return {"목록명": name, "목록유형": "FILE", "기관명": org, "분류체계": "문화관광", "데이터 확장자": "CSV", "목록 수정일": "2026-11-01",
                    "다운로드_활용신청건수": "9", "목록 URL": f"https://www.data.go.kr/data/{pk}/fileData.do"}
        rows = [row(1, "가시_축제", "가시"), row(2, "나시_도서관 현황", "나시"), row(3, "부천시_축제", "경기도 부천시"), row(4, "다시_축제", "다시")]
        seen, log = [], []
        def spy(url, timeout=0):
            if url.endswith("fileData.do"):
                seen.append(url.split("/data/")[1].split("/")[0])
            raise OSError("closed connection")
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "data")
            os.makedirs(out)
            FB.save_csv(os.path.join(out, "_state.csv"), [{"pk": str(i), "수정일": "2025-01-01", "상태": "성공"} for i in (1, 2, 3)], ["pk", "수정일", "상태"])
            FB.run(out, os.path.join(d, "raw"), "K", get=spy, post=post, rows=rows, today="2026-12-25", log=log.append, delay=0)
        self.assertEqual(list(dict.fromkeys(seen)), ["4", "3", "2", "1"])


class TLicense(unittest.TestCase):
    """H27: 공공누리 3·4유형(변경금지)·미확인은 정리본·시군구 집계를 공개하지 않고 원본만 Release 로."""
    def test_type4_keeps_raw_only(self):
        def get4(url, timeout=0):
            if url.endswith("fileData.do"):
                pk = url.split("/data/")[1].split("/")[0]
                return (f"<table><tr><th>이용허락범위</th><td>공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제 4유형)</td></tr></table>"
                        f"<button onclick=\"fileDetailObj.fn_fileDataDown('{pk}', 'uddi:x', '','1', '1')\">").encode()
            return get(url, timeout)
        with tempfile.TemporaryDirectory() as d:
            out, raw = os.path.join(d, "data"), os.path.join(d, "raw")
            FB.run(out, raw, "K", get=get4, post=post, rows=LIST[:1], today="2026-12-07", log=lambda *a: None, delay=0)
            self.assertFalse(os.path.exists(os.path.join(out, "1001", "latest.csv.gz")))
            self.assertFalse(os.path.exists(os.path.join(out, "1001", "by_sigungu.csv")))
            self.assertTrue(os.path.exists(os.path.join(raw, "1001.csv")))
            m = json.load(open(os.path.join(out, "1001", "meta.json"), encoding="utf-8"))
            self.assertEqual(m["정리본"], "공개 안 함")
            self.assertIn("4유형", m["이용조건"])

    def test_purge_existing_and_keep_free(self):
        with tempfile.TemporaryDirectory() as d:
            for pk, lic in (("7001", "공공저작물 : 출처표시, 변경금지 (제 3유형)"), ("7002", "공공저작물 : 자유이용 (제 0유형)"), ("7003", "제한 없음")):
                os.makedirs(os.path.join(d, pk))
                json.dump({"이용조건": lic, "남긴 칸": ["a"]}, open(os.path.join(d, pk, "meta.json"), "w", encoding="utf-8"))
                for f in ("latest.csv.gz", "by_sigungu.csv"):
                    open(os.path.join(d, pk, f), "w").write("x")
            self.assertTrue(FB.purge_derivatives(os.path.join(d, "7001")))
            self.assertFalse(FB.purge_derivatives(os.path.join(d, "7002")))
            self.assertFalse(FB.purge_derivatives(os.path.join(d, "7003")))
            self.assertFalse(os.path.exists(os.path.join(d, "7001", "latest.csv.gz")))
            self.assertTrue(os.path.exists(os.path.join(d, "7002", "latest.csv.gz")))
            m = json.load(open(os.path.join(d, "7001", "meta.json"), encoding="utf-8"))
            self.assertEqual(m["정리본"], "공개 안 함")
            self.assertNotIn("남긴 칸", m)

    def test_unknown_license(self):
        self.assertTrue(FB.no_derivative(""))
        self.assertTrue(FB.no_derivative("미확인"))
        self.assertFalse(FB.no_derivative("공공저작물 : 출처표시, 상업적 이용금지 (제 2유형)"))


class TRefetch(unittest.TestCase):
    def test_refetch_list_redownloads_once(self):
        with tempfile.TemporaryDirectory() as d:
            out, raw = os.path.join(d, "data"), os.path.join(d, "raw")
            FB.run(out, raw, "K", get=get, post=post, rows=LIST[:1], today="2026-12-01", log=lambda *a: None, delay=0)
            lp = os.path.join(d, "refetch.txt")
            open(lp, "w", encoding="utf-8").write("# 2026-12-07 원본 없음\n1001\n")
            s = FB.run(out, os.path.join(d, "raw2"), "K", get=get, post=post, rows=LIST[:1], today="2026-12-07", log=lambda *a: None, delay=0, refetch_path=lp)
            self.assertEqual(s["이번에 본 것"], 1)
            self.assertTrue(os.path.exists(os.path.join(d, "raw2", "1001.csv")))
            s = FB.run(out, os.path.join(d, "raw3"), "K", get=get, post=post, rows=LIST[:1], today="2026-12-08", log=lambda *a: None, delay=0, refetch_path=lp)
            self.assertEqual(s["이번에 본 것"], 0)      # 한 번 다시 받았으면 끝

    def test_failed_refetch_keeps_earlier_success(self):
        # 2026-12-08: 원본 다시 받기가 망 오류로 실패해도 끝까지 가고, 앞서 받은 자료는 '받은 자료'에 남는다. 7일 뒤 다시.
        def broken(url, timeout=0):
            if "FILE_1001" in url:
                raise OSError("timed out")
            return get(url)
        with tempfile.TemporaryDirectory() as d:
            out, lp = os.path.join(d, "data"), os.path.join(d, "refetch.txt")
            go = lambda g, day: FB.run(out, os.path.join(d, "raw" + day), "K", get=g, post=post, rows=LIST, today=day, log=lambda *a: None, delay=0, refetch_path=lp)
            go(get, "2026-12-01")
            open(lp, "w", encoding="utf-8").write("# 2026-12-07 원본 없음\n1001\n1004\n")
            s = go(broken, "2026-12-07")
            self.assertEqual((s["이번에 본 것"], s["받은 자료"], s["실패"]), (2, 2, 0))
            st = FB.load_state(os.path.join(out, "_state.csv"))["1001"]
            self.assertTrue(st["상태"].startswith("성공") and st["비고"].startswith(FB.KEPT))
            self.assertEqual(go(get, "2026-12-08")["이번에 본 것"], 0)
            self.assertEqual(go(get, "2026-12-14")["이번에 본 것"], 1)
            self.assertEqual(FB.load_state(os.path.join(out, "_state.csv"))["1001"]["비고"], "")

    def test_new_version_cut_keeps_old_one(self):
        """2026-12-26: 새 판을 받다 끊겨도 앞 판이 있으면 '성공'. 기준일은 앞 판 날짜, 하루 뒤 다시 받는다."""
        def broken(url, timeout=0):
            if "/1001/" in url:
                raise OSError("Remote end closed connection without response")
            return get(url)
        new = [dict(r, **({"목록 수정일": "2026-12-05"} if "/1001/" in r["목록 URL"] else {})) for r in LIST]
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "data")
            go = lambda g, rows, day: FB.run(out, os.path.join(d, "raw" + day), "K", get=g, post=post, rows=rows, today=day, log=lambda *a: None, delay=0)
            state = lambda: FB.load_state(os.path.join(out, "_state.csv"))["1001"]
            date = lambda s: {x["폴더"]: x["기준일"] for x in s["자료"]}["1001"]
            before = go(get, LIST, "2026-12-01")
            s = go(broken, new, "2026-12-10")
            self.assertEqual((s["받은 자료"], s["실패"], date(s)), (before["받은 자료"], 0, "2026-10-01"))
            self.assertEqual((state()["건수"], state()["비고"][:len(FB.OLD) + 10]), ("2", FB.OLD + "2026-10-01"))
            self.assertEqual(go(broken, new, "2026-12-10")["이번에 본 것"], 0)      # 같은 날에는 다시 안 함
            s = go(get, new, "2026-12-11")
            self.assertEqual((s["이번에 본 것"], date(s), state()["비고"]), (1, "2026-12-05", ""))

    def test_dropped_request_is_tried_once_more(self):
        """2026-12-27: 바로 끊긴 요청은 한 번 더, 시간 초과와 원천이 답한 오류는 그대로 넘긴다."""
        for why, times in (("Remote end closed connection without response", 2), ("<urlopen error timed out>", 1), ("HTTP Error 500", 1)):
            calls = []
            def bad(url):
                calls.append(url)
                raise OSError(why)
            with self.assertRaises(OSError):
                FB.once_more(bad, 0)("x")
            self.assertEqual(len(calls), times)
        cut = set()
        def flaky(url, timeout=0):   # 주소마다 처음 한 번은 끊김
            if url not in cut:
                cut.add(url)
                raise OSError("Remote end closed connection without response")
            return get(url)
        with tempfile.TemporaryDirectory() as d:
            go = lambda g, x: FB.run(os.path.join(d, x), os.path.join(d, "raw" + x), "K", get=g, post=post, rows=LIST, today="2026-12-01", log=lambda *a: None, delay=0)
            self.assertEqual(go(flaky, "a")["받은 자료"], go(get, "b")["받은 자료"])

    def test_external_link_stays_when_cut(self):
        """2026-12-27: 외부 링크로 본 자료를 다시 보다 끊기면 '실패'로 바꾸지 않고, 하루 뒤 다시 본다."""
        prev = {"pk": "1", "상태": "외부 링크", "수정일": "2024-03-25", "비고": "", "이용허락범위": "제한 없음"}
        cut = lambda why: {"pk": "1", "상태": "실패", "수정일": "2026-02-10", "비고": why, "이용허락범위": ""}
        st = cut("Remote end closed connection without response")
        self.assertTrue(FB.keep_link(prev, st))
        self.assertEqual((st["상태"], st["이용허락범위"], FB.version_date(st)), ("외부 링크", "제한 없음", "2024-03-25"))
        again = cut("<urlopen error timed out>")
        self.assertTrue(FB.keep_link(st, again))
        self.assertEqual(FB.version_date(again), "2024-03-25")                 # 거듭 끊겨도 처음 본 판의 날짜
        self.assertFalse(FB.keep_link(prev, cut("HTTP Error 500")))            # 원천이 답한 오류는 실패
        self.assertFalse(FB.keep_link({**prev, "상태": "실패"}, cut("timed out")))
        def broken(url, timeout=0):
            if "/1001/" in url:
                raise OSError("Remote end closed connection without response")
            return get(url)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "data")
            go = lambda day: FB.run(out, os.path.join(d, "raw"), "K", get=broken, post=post, rows=LIST, today=day, log=lambda *a: None, delay=0)
            go("2026-12-01")
            sp = os.path.join(out, "_state.csv")
            text = open(sp, encoding="utf-8-sig").read()
            row = next(x for x in text.splitlines() if x.startswith("1001,"))
            open(sp, "w", encoding="utf-8-sig").write(text.replace(row, row.replace(",실패,", ",외부 링크,").replace("2026-10-01", "2026-01-01")))
            self.assertEqual((go("2026-12-10")["실패"], FB.load_state(sp)["1001"]["상태"]), (0, "외부 링크"))
            self.assertEqual([go(x)["이번에 본 것"] for x in ("2026-12-10", "2026-12-11")], [0, 1])

    def test_stops_when_portal_unreachable(self):
        """2026-12-26: 포털에 안 닿는 실행기면 다섯 건에서 그만두고 저장한다. 드문드문 실패하면 끝까지 간다."""
        rows = [{"목록명": f"어느시_박물관 유물 {i}", "목록유형": "FILE", "기관명": "어느시", "분류체계": "문화관광", "데이터 확장자": "CSV",
                 "목록 수정일": "2026-10-01", "목록 URL": f"https://www.data.go.kr/data/{2000 + i}/fileData.do"} for i in range(12)]

        def dead(ok):
            def g(url, timeout=0):
                if int(url.split("/data/")[1][:4]) % 4 == 0 and ok:
                    return b"<html></html>"
                raise OSError("<urlopen error timed out>")
            return g
        for ok, seen in ((False, FB.STALL_STOP), (True, 12)):
            with tempfile.TemporaryDirectory() as d:
                s = FB.run(os.path.join(d, "data"), os.path.join(d, "raw"), "K", get=dead(ok), post=post, rows=rows, today="2026-12-01", log=lambda *a: None, delay=0)
                self.assertEqual((s["이번에 본 것"], s["남은 것"]), (seen, 12 - seen))
                self.assertTrue(os.path.exists(os.path.join(d, "data", "_state.csv")))


class TExtra(unittest.TestCase):
    def test_add_extra(self):
        """12-14: 목록개방현황에 없는 자료를 손 목록에서 더한다. 이미 있으면 그대로."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.json")
            json.dump({"목록": [{"pk": "99", "목록명": "새 자료", "수정일": "2025-12-01"}, {"pk": "1", "목록명": "겹침"}]}, open(p, "w", encoding="utf-8"))
            cand = FB.add_extra([{"pk": "1", "목록명": "원래"}], p)
            self.assertEqual([c["pk"] for c in cand], ["1", "99"])
            self.assertEqual(cand[0]["목록명"], "원래")
            self.assertTrue(cand[1]["원천"].endswith("/data/99/fileData.do"))
            self.assertEqual(FB.add_extra([], os.path.join(d, "없음.json")), [])
            seen = {"3": {}}
            order = sorted([{"pk": "3", "기관": "", "목록명": "부천", "분야": ""}, {"pk": "9", "기관": "", "목록명": "새 자료", "분야": ""}, *cand], key=lambda c: FB.turn(c, seen))
            self.assertEqual({c["pk"] for c in order[:len(cand)]}, {c["pk"] for c in cand})   # 손으로 고른 것이 처음 보는 것보다 먼저
