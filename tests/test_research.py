import csv, io, json, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import research as R


def xlsx(rows):
    b = io.BytesIO()
    z = zipfile.ZipFile(b, "w")
    strs, xml = [], []
    for ri, r in enumerate(rows, 1):
        cells = []
        for ci, v in enumerate(r):
            strs.append(v)
            cells.append(f'<c r="{chr(65+ci)}{ri}" t="s"><v>{len(strs)-1}</v></c>')
        xml.append(f'<row r="{ri}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    z.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{s}</t></si>" for s in strs) + "</sst>")
    z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(xml)}</sheetData></worksheet>')
    z.close()
    return b.getvalue()


CSV = "연번,과제명,책임연구원,수행기관,계약금액,연구기간,담당자전화\n1,작은도서관 활성화 방안 연구,홍길동,가나연구원,\"30,000,000\",2024.03~2024.10,02-123-4567\n2,도로 포장 관리 연구,김철수,다라기술,15000000,2023-05-01,02-1\n"
LIST = [
    {"목록명": "가나시_정책연구용역 현황", "기관명": "가나시", "목록유형": "FILE", "데이터 확장자": "csv", "목록 URL": "https://www.data.go.kr/data/111/fileData.do"},
    {"목록명": "한국문화예술위원회_연구보고서", "기관명": "한국문화예술위원회", "목록유형": "FILE", "데이터 확장자": "xlsx", "목록 URL": "https://www.data.go.kr/data/222/fileData.do"},
    {"목록명": "어느기관_연구보고서 원문", "기관명": "어느기관", "목록유형": "FILE", "데이터 확장자": "pdf", "목록 URL": "https://www.data.go.kr/data/333/fileData.do"},
    {"목록명": "어느기관_정책연구 정보", "기관명": "어느기관", "목록유형": "API", "목록 URL": "https://www.data.go.kr/data/444/openapi.do"},
    {"목록명": "날씨 자료", "기관명": "기상", "목록유형": "FILE"},
]
X = xlsx([["보고서명", "발행연도", "저자"], ["예술인 복지 실태 조사", "2022", "이몽룡"], ["기관 운영 효율화 연구", "2021", "성춘향"]])


def fpost(url, data, timeout=0):
    return json.dumps({"status": True, "atchFileId": "FILE_000" + data["publicDataPk"], "fileDetailSn": "1", "dataSetFileDetailInfo": {"dataNm": "x"}}).encode()


def fake(url, timeout=0):
    if url.endswith("/111/fileData.do"):
        return b"<button onclick=\"fileDetailObj.fn_fileDataDown('111', 'uddi:a', '','1', '2')\">"
    if url.endswith("/222/fileData.do"):
        return b"<button onclick=\"fileDetailObj.fn_fileDataDown('222', 'uddi:b', '', '1')\">"
    if "FILE_000111" in url:
        return CSV.encode("cp949")
    if "FILE_000222" in url:
        return X
    raise OSError("no")


class T(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            m = R.run(d, get=fake, post=fpost, rows=LIST, today="2026-11-29", delay=0, log=lambda *a: None)
            self.assertEqual(m["찾은 자료"], 4)
            self.assertEqual(m["받은 자료"], 2)
            proj = list(csv.DictReader(open(os.path.join(d, R.OUT, "projects.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(proj), 4)
            p = proj[0]
            self.assertEqual((p["과제명"], p["연도"], p["금액(원)"], p["수행기관"]), ("작은도서관 활성화 방안 연구", "2024", "30000000", "가나연구원"))
            allt = open(os.path.join(d, R.OUT, "projects.csv"), encoding="utf-8-sig").read()
            for bad in ("홍길동", "이몽룡", "02-123"):
                self.assertNotIn(bad, allt)
            cul = [r["과제명"] for r in csv.DictReader(open(os.path.join(d, R.OUT, "culture.csv"), encoding="utf-8-sig"))]
            self.assertIn("작은도서관 활성화 방안 연구", cul)
            self.assertIn("예술인 복지 실태 조사", cul)
            self.assertIn("기관 운영 효율화 연구", cul)       # 문화 기관 발주
            self.assertNotIn("도로 포장 관리 연구", cul)
            src = {r["원천pk"]: r for r in csv.DictReader(open(os.path.join(d, R.OUT, "sources.csv"), encoding="utf-8-sig"))}
            self.assertIn("보고서 파일", src["333"]["상태"])
            self.assertIn("오픈API", src["444"]["상태"])

    def test_contacts_in_titles_are_removed(self):
        # 과제명 칸에 게시글 본문이 온 자료(15151160): 글 속 메일·전화는 지우고, 앞 판에서 지킨 줄도 거른다
        mail, tel = "hong" + "@example.or.kr", "010" + "-1234-5678"   # 검역이 진짜 연락처로 보지 않게 나눠 씀

        def get(url, timeout=0):
            if "FILE_000111" in url:
                return f"연번,과제명,수행기관\n1,보고서 신청은 {mail} 또는 {tel} 로,가나연구원\n".encode("cp949")
            return fake(url)
        with tempfile.TemporaryDirectory() as d:
            quiet = lambda *a: None   # noqa: E731
            R.run(d, get=get, post=fpost, rows=LIST, today="2026-12-24", delay=0, log=quiet)
            p = os.path.join(d, R.OUT, "projects.csv")
            with open(p, encoding="utf-8-sig") as f:
                text = f.read()
            self.assertNotIn("hong@", text)
            self.assertNotIn("1234-5678", text)
            self.assertIn("[메일 지움]", text)
            with open(p, "w", encoding="utf-8-sig") as f:   # 앞 판에 남아 있던 메일
                f.write(text.replace("[메일 지움]", mail))

            def down(url, timeout=0):
                raise OSError("closed")
            R.run(d, get=down, post=fpost, rows=LIST, today="2026-12-25", delay=0, log=quiet)
            for name in ("projects.csv", "culture.csv"):
                self.assertFalse(any("hong@" in r["과제명"] for r in self._read(d, name)))
            self.assertTrue(any("[메일 지움]" in r["과제명"] for r in self._read(d, "projects.csv")))

    def _read(self, d, name):
        return list(csv.DictReader(open(os.path.join(d, R.OUT, name), encoding="utf-8-sig")))

    def test_failed_source_keeps_old_rows(self):
        """2026-12-23: 접속이 끊긴 원천의 앞선 줄이 남고, 이틀 이어 실패해도 처음 받은 날을 지키며, 다시 받히면 겹치지 않는다."""
        quiet = lambda *a: None

        def broken(url, timeout=0):
            if "111" in url:
                raise OSError("Remote end closed connection without response")
            return fake(url)

        def dead(url, timeout=0):
            raise OSError("timed out")
        with tempfile.TemporaryDirectory() as d:
            R.run(d, get=fake, post=fpost, rows=LIST, today="2026-12-21", delay=0, log=quiet)
            before = self._read(d, "projects.csv")
            for day, get in (("2026-12-22", broken), ("2026-12-23", dead)):
                m = R.run(d, get=get, post=fpost, rows=LIST, today=day, delay=0, log=quiet)
                self.assertEqual((m["과제"], m["상태"]), (len(before), "일부"))
                src = {r["원천pk"]: r for r in self._read(d, "sources.csv")}
                self.assertEqual((src["111"]["상태"], src["111"]["받은 줄"]), ("앞서 받음(2026-12-21)", "2"))
            self.assertEqual(src["222"]["상태"], "앞서 받음(2026-12-22)")
            self.assertEqual(sorted(map(str, self._read(d, "projects.csv"))), sorted(map(str, before)))
            m = R.run(d, get=fake, post=fpost, rows=LIST, today="2026-12-24", delay=0, log=quiet)
            self.assertEqual((m["과제"], m["앞서 받은 자료"]), (len(before), 0))
            m = R.run(d, get=fake, post=fpost, rows=[], today="2026-12-25", delay=0, log=quiet)   # 목록이 비어 와도 줄을 잃지 않는다
            self.assertEqual((m["과제"], m["앞서 받은 자료"]), (len(before), 2))

    def test_title_column_not_number_or_org(self):
        """2026-12-24: 과제번호·사업명 칸이 앞에 있어도 과제명 칸을 고른다. 번호뿐이면 번호라도(줄을 잃지 않게)"""
        for cols, want in ((["과제번호", "연구과제명", "연구원"], 1), (["사업명", "과제명(국문)"], 1), (["과제구분", "제목"], 1), (["번호", "사업명"], 1),
                           (["국문과제명", "영문과제명"], 0), (["연구단", "과제번호"], 1), (["연구과제", "기간"], 0), (["책임연구원"], None)):
            self.assertEqual(R.title_col(cols), want, cols)
        out, used = R.normalize([["과제번호", "과제명"], ["R-0001", "도서관 이용 연구"]], "가", "9")
        self.assertEqual((out[0]["과제명"], used["제목칸"]), ("도서관 이용 연구", "과제명"))

    def test_file_without_header_line(self):
        """2026-12-25: 제목 줄 없는 파일은 첫 줄도 자료로 읽는다. 본문·참여자·파일 이름 칸을 과제명으로 읽지 않는다"""
        body = "한국어 표준 교육과정 적용 연구 Ⅰ. 연구 과제의 개요Ⅱ. 연구 내용참고문헌"
        row = lambda t, y: ["보고서", t, "홍길동", "국립국어원", y, body, "http://a.kr/1", "1유형", "출처표시", "2020-01-02"]   # noqa: E731
        out, used = R.normalize([row("한글코드에 관한 연구", "1996"), row("국립국어원 20년사", "2011. 1.")], "국어원", "15151160")
        self.assertEqual([(r["과제명"], r["연도"]) for r in out], [("한글코드에 관한 연구", "1996"), ("국립국어원 20년사", "2011")])
        self.assertEqual(used["제목 줄"], "없음")
        self.assertNotIn("홍길동", str(out))
        t = [["7", "초혁신경제 15대 분야 중소기업 현황 및 정책과제 연구", "홍길동", "2026-01-05"], ["6", "민간벤처투자 활성화 방안", "김철수", "2025-12-01"]]
        out, used = R.normalize(t, "중기연", "1")       # 칸 이름을 모르는 파일
        self.assertEqual([(r["과제명"], r["연도"]) for r in out], [(t[0][1], "2026"), (t[1][1], "2025")])
        self.assertNotIn("홍길동", str(out))
        out, used = R.normalize([["공모 과제 신청서.hwp", "1"], ["공모 과제 서식.pdf", "2"]], "재단", "2")
        self.assertEqual((out, used["제목칸"]), ([], None))
        out, _ = R.normalize([["2024년 정책연구과제 현황", ""], ["연번", "과제명"], ["1", "도서관 이용 연구"]], "가", "3")   # 위에 붙은 자료 제목
        self.assertEqual([r["과제명"] for r in out], ["도서관 이용 연구"])

    def test_named_title_columns(self):
        """2026-12-30: 과제명 칸 이름이 넓은 말('자료명'·'연구보고서')인 자료. 제목 줄이 있는데 자료 줄로 세거나 이름 칸을 읽지 않는다"""
        t = [["자료번호", "자료명", "발행기관", "발행일", "연구내용발췌"], ["B1", "스타트업 성장 방안 연구과제", "중기연", "2025-12-12", "연구 과제의 배경"]]
        out, used = R.normalize(t, "중기연", "15177202")
        self.assertEqual([(r["과제명"], r["연도"]) for r in out], [("스타트업 성장 방안 연구과제", "2025")])
        self.assertNotIn("제목 줄", used)
        out, _ = R.normalize([["연구보고서", "주관연구기관", "책임연구자"], ["국가시험 개선 연구", "가나대", "홍길동"]], "국시원", "15042312")
        self.assertEqual([(r["과제명"], r["수행기관"]) for r in out], [("국가시험 개선 연구", "가나대")])
        self.assertNotIn("홍길동", str(out))
        self.assertEqual(R.normalize([["번호", "서명"], ["1", "어느 책 이름"]], "중기연", "15177202")[0], [])   # 원천이 칸 이름을 바꾸면 지어내지 않는다
        self.assertFalse(set(R.TITLE_COLS) & set(R.NOT_RESEARCH))

    def test_year_column_is_not_org_or_number(self):
        """'발행기관명'·'발행번호'를 연도로 고르지 않고, 이름이 맞아도 비어 있는 칸은 건너뛴다. 번호 칸뿐이면 번호 칸이라도"""
        for cols, row, want in ((["제목", "발행기관명", "발행년도"], ["가나다 연구", "질병관리청", "2023"], "2023"),
                                (["제목", "발행번호", "발행일"], ["가나다 연구", "2011-3", "2012-02-01"], "2012"),
                                (["제목", "발행번호"], ["가나다 연구", "2011-3"], "2011"),
                                (["제목", "시작일", "종료일"], ["가나다 연구", "", "2020-01-01"], "2020")):
            self.assertEqual(R.normalize([cols, row], "가", "9")[0][0]["연도"], want, cols)

    def test_not_research_and_bad_rows_leave_even_when_portal_is_down(self):
        """연구가 아닌 자료 모음은 빼고, 앞 판에 남은 그 줄과 주소·첨부 이름 줄도 접속이 안 되는 날 되살리지 않는다"""
        pk = next(iter(R.NOT_RESEARCH))
        lst = LIST + [{"목록명": "가 정책연구정보", "기관명": "가", "목록유형": "FILE", "데이터 확장자": "csv", "목록 URL": f"https://www.data.go.kr/data/{pk}/fileData.do"}]
        with tempfile.TemporaryDirectory() as d:
            R.run(d, get=fake, post=fpost, rows=LIST, today="2026-12-24", delay=0, log=lambda *a: None)
            p, sp = (os.path.join(d, R.OUT, n) for n in ("projects.csv", "sources.csv"))
            old, srcs = self._read(d, "projects.csv"), self._read(d, "sources.csv")
            long = "청소년 소통 능력 교육 프로그램 개발  1. 서론 " + "본문 " * 100
            R.write(p, old + [{"원천pk": pk, "과제명": "어느 뉴스"}, {"원천pk": "111", "과제명": "http://a.kr/x"}, {"원천pk": "111", "과제명": long}])
            R.write(sp, srcs + [{"원천pk": pk, "상태": "성공"}], R.SRC_COLS)

            def dead(url, timeout=0):
                raise OSError("timed out")
            m = R.run(d, get=dead, post=fpost, rows=lst, today="2026-12-25", delay=0, log=lambda *a: None)
            names = [r["과제명"] for r in self._read(d, "projects.csv")]
            self.assertEqual(len(names), len(old) + 1)
            self.assertIn("청소년 소통 능력 교육 프로그램 개발", names)
            self.assertEqual((m["과제"], m["뺀 자료"]), (len(names), 1))
            src = {r["원천pk"]: r for r in self._read(d, "sources.csv")}
            self.assertTrue(src[pk]["상태"].startswith("뺌"))

    def test_same_rows_merged_with_count(self):
        """똑같은 줄 10,579 — 하나로 합치고 몇 줄이었는지 적는다. 이튿날 접속이 안 돼 앞 판을 지켜도 수가 그대로다"""
        r = {"원천pk": "1", "과제명": "가 연구", "연도": "2024"}
        got = R.merge_same([dict(r), dict(r), dict(r, 연도="2025"), dict(r, **{R.SAME: "3"})])
        self.assertEqual([(x["연도"], x[R.SAME]) for x in got], [("2024", 5), ("2025", 1)])
        with tempfile.TemporaryDirectory() as d:
            R.run(d, get=fake, post=fpost, rows=LIST, today="2026-12-24", delay=0, log=lambda *a: None)
            p = os.path.join(d, R.OUT, "projects.csv")
            old = self._read(d, "projects.csv")
            R.write(p, [dict(x, **{R.SAME: 4}) for x in old])

            def dead(url, timeout=0):
                raise OSError("timed out")
            m = R.run(d, get=dead, post=fpost, rows=LIST, today="2026-12-25", delay=0, log=lambda *a: None)
            self.assertEqual((m["과제"], m["원천 줄(겹침 포함)"]), (len(old), 4 * len(old)))
            self.assertEqual({x[R.SAME] for x in self._read(d, "projects.csv")}, {"4"})

    def test_slow_portal_stops_at_budget_and_keeps_rows(self):
        """2026-12-24: 포털이 느린 날 3시간 한도에 걸려 다 잃음 → 예산이 다 되면 멈추고 앞 판의 줄을 지킨다. 다음에는 오래된 원천부터"""
        quiet = lambda *a: None
        with tempfile.TemporaryDirectory() as d:
            R.run(d, get=fake, post=fpost, rows=LIST, today="2026-12-21", delay=0, log=quiet)
            before = len(self._read(d, "projects.csv"))
            clock, old = [0], R.time.time

            def slow(url, timeout=0):
                clock[0] += 90
                raise OSError("timed out")
            R.time.time = lambda: clock[0]
            try:
                m = R.run(d, get=slow, post=fpost, rows=LIST, today="2026-12-22", delay=0, log=quiet, budget=60)
            finally:
                R.time.time = old
            src = {r["원천pk"]: r for r in self._read(d, "sources.csv")}
            self.assertEqual((m["과제"], m["상태"]), (before, "일부"))
            self.assertTrue(any("미룸" in r["비고"] for r in src.values()))

    def test_failed_source_asked_again(self):
        seen = []

        def flaky(url, timeout=0):
            if url.endswith("/111/fileData.do"):
                seen.append(url)
                if len(seen) == 1:
                    raise OSError("closed")
            return fake(url)
        with tempfile.TemporaryDirectory() as d:
            m = R.run(d, get=flaky, post=fpost, rows=LIST, today="2026-12-23", delay=0, log=lambda *a: None)
            self.assertEqual((m["받은 자료"], m["과제"], len(seen)), (2, 4, 2))

    def test_culture_no_false_policy(self):
        self.assertEqual(R.culture_axes("정책 효과 분석"), [])

    def test_links(self):
        self.assertEqual(R.download_links("fn_fileDataDown('1', 'uddi:x', '','1', '2')"), [("1", "uddi:x", "", "1", "2")])


if __name__ == "__main__":
    unittest.main()
