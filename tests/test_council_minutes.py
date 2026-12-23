import csv, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import council_minutes as C  # noqa: E402

TABLE = [["회의록고유번호", "회의날짜", "위원회명", "발언의원명", "안건정보", "회의록본문내용"],
         ["1", "2025.03.12", "재정문화위원회", "김의원", "부천시 공공도서관 운영 조례 일부개정조례안", "도서관 운영시간을 연장..."],
         ["1", "2025.03.12", "재정문화위원회", "이의원", "부천시 공공도서관 운영 조례 일부개정조례안", "도서관 예산..."],
         ["2", "2025.03.13", "도시교통위원회", "박의원", "도로 정비 계획", "도로..."],
         ["3", "2025.03.14", "행정복지위원회", "최의원", "다문화가족 지원 조례안", "다문화..."]]


class T(unittest.TestCase):
    def test_normalize_culture_only_no_names(self):
        rows, used = C.normalize(TABLE, "경기도 부천시의회", "123")
        self.assertEqual(len(rows), 1)                 # 같은 안건 발언 두 줄 → 하나, 도로·다문화 제외
        r = rows[0]
        self.assertEqual(r["회의일"], "2025-03-12")
        self.assertEqual(r["세분화 영역"], "도서관·독서")
        self.assertEqual(used["안건칸"], "안건정보")
        self.assertNotIn("김의원", str(rows))

    def test_run_records_failures_and_continues(self):
        rows = [{"목록명": "경기도 부천시의회_회의록", "제공기관": "경기도 부천시의회", "목록 URL": "https://www.data.go.kr/data/123/fileData.do", "목록유형": "FILE", "데이터 확장자": "CSV"},
                {"목록명": "어딘가의회 회의록", "제공기관": "어딘가의회", "목록 URL": "https://www.data.go.kr/data/124/fileData.do", "목록유형": "FILE", "데이터 확장자": "CSV"},
                {"목록명": "어딘가의회 회의록 API", "제공기관": "어딘가의회", "목록 URL": "https://www.data.go.kr/data/125/openapi.do", "목록유형": "API", "데이터 확장자": ""},
                {"목록명": "도로 현황", "제공기관": "x", "목록 URL": "https://www.data.go.kr/data/9/fileData.do", "목록유형": "FILE", "데이터 확장자": "CSV"}]
        body = "\n".join(",".join(r) for r in TABLE).encode("utf-8")

        def fetch(url, get=None, post=None, log=None):
            if "/124/" in url:
                raise OSError("connection reset")
            return body, "ok"
        old = C.rs.fetch_file
        C.rs.fetch_file = fetch
        try:
            with tempfile.TemporaryDirectory() as d:
                m = C.run(root=d, rows=rows, delay=0, log=lambda *a: None, today="2026-12-02")
                self.assertEqual(m["찾은 자료"], 3)
                self.assertEqual(m["문화 안건"], 1)
                self.assertEqual(m["상태"], "일부")
                items = list(csv.DictReader(open(os.path.join(d, C.OUT, "items.csv"), encoding="utf-8-sig")))
                self.assertEqual(items[0]["의회"], "경기도 부천시의회")
                for root, _, fs in os.walk(d):
                    for f in fs:
                        t = open(os.path.join(root, f), encoding="utf-8-sig").read()
                        self.assertNotIn("김의원", t)
                        self.assertNotIn("운영시간을 연장", t)
        finally:
            C.rs.fetch_file = old

    def test_failed_source_keeps_old_rows(self):
        rows = [{"목록명": "경기도 부천시의회_회의록", "제공기관": "경기도 부천시의회", "목록 URL": "https://www.data.go.kr/data/123/fileData.do", "목록유형": "FILE", "데이터 확장자": "CSV"}]
        body = "\n".join(",".join(r) for r in TABLE).encode("utf-8")
        state = {"ok": True}

        def fetch(url, get=None, post=None, log=None):
            if not state["ok"]:
                raise OSError("connection reset")
            return body, "ok"
        old = C.rs.fetch_file
        C.rs.fetch_file = fetch
        try:
            with tempfile.TemporaryDirectory() as d:
                C.run(root=d, rows=rows, delay=0, log=lambda *a: None, today="2026-12-21")
                state["ok"] = False
                for day in ("2026-12-22", "2026-12-23"):
                    m = C.run(root=d, rows=rows, delay=0, log=lambda *a: None, today=day)
                    self.assertEqual((m["문화 안건"], m["받은 자료"], m["앞서 받은 자료"], m["상태"]), (1, 0, 1, "일부"))
                src = list(csv.DictReader(open(os.path.join(d, C.OUT, "sources.csv"), encoding="utf-8-sig")))
                self.assertEqual((src[0]["상태"], src[0]["문화 안건"]), ("앞서 받음(2026-12-21)", "1"))
                by = list(csv.DictReader(open(os.path.join(d, C.OUT, "by_council.csv"), encoding="utf-8-sig")))
                self.assertEqual(by[0]["문화 안건 수"], "1")
        finally:
            C.rs.fetch_file = old
