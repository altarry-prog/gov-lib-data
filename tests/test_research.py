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
