import csv, gzip, io, json, os, subprocess, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
sys.path.insert(0, os.path.dirname(__file__))
import file_bulk as FB  # noqa: E402
import open_tables as O  # noqa: E402
import personal as P  # noqa: E402
from test_unpack import dbf, zipped  # noqa: E402

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def col(j):
    return chr(65 + j)


def sheet(rows, merges=()):
    out = []
    for i, r in enumerate(rows, 1):
        cs = "".join(f'<c r="{col(j)}{i}" s="1"><v>{v[1]}</v></c>' if isinstance(v, tuple) else f'<c r="{col(j)}{i}"><v>{v}</v></c>' if isinstance(v, (int, float))
                     else f'<c r="{col(j)}{i}" t="inlineStr"><is><t>{v}</t></is></c>' for j, v in enumerate(r) if v != "")
        out.append(f'<row r="{i}">{cs}</row>')
    m = "".join(f'<mergeCell ref="{x}"/>' for x in merges)
    return f'<worksheet {NS}><sheetData>{"".join(out)}</sheetData>{f"<mergeCells>{m}</mergeCells>" if m else ""}</worksheet>'


def book(sheets):
    """sheets: [(이름, 줄, 합친 칸, 숨김)] — 파일 번호는 거꾸로 붙여 화면 순서를 지키는지 본다."""
    n = len(sheets)
    files = {"[Content_Types].xml": "<Types/>",
             "xl/workbook.xml": f'<workbook {NS} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + "".join(
                 f'<sheet name="{s[0]}" sheetId="{i + 1}" r:id="r{i}"{" state=" + chr(34) + "hidden" + chr(34) if s[3] else ""}/>' for i, s in enumerate(sheets)) + "</sheets></workbook>",
             "xl/_rels/workbook.xml.rels": "<Relationships>" + "".join(f'<Relationship Id="r{i}" Target="worksheets/sheet{n - i}.xml"/>' for i in range(n)) + "</Relationships>",
             "xl/styles.xml": f'<styleSheet {NS}><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>'}
    for i, s in enumerate(sheets):
        files[f"xl/worksheets/sheet{n - i}.xml"] = sheet(s[1], s[2])
    return zipped(files)


def table(p):
    with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


BOOK = book([("표지", [["어느시 도서관 통계"], ["2025년"]], (), False),
             ("이용", [["1. 도서관 이용 현황", "", "", "", "(단위: 명)"], ["구분", "도서관", "2024", "", "연 날짜"], ["", "", "남", "여", ""],
                      ["동부", "가도서관", 10, 20, ("d", 45658)], ["", "나도서관", 30, 40, ""], ["서부", "다도서관", 5, 6, ""]],
              ("A1:D1", "A2:A3", "B2:B3", "C2:D2", "E2:E3", "A4:A5"), False),
             ("숨김", [["가", "나"], ["1", "2"]], (), True), ("빈 것", [], (), False), ("코드", [["코드", "뜻"], ["1", "동부"], ["2", "서부"]], (), False)])


class TBook(unittest.TestCase):
    def test_every_sheet_with_two_line_head_and_dates(self):
        with tempfile.TemporaryDirectory() as d:
            r = O.build(BOOK, "1", d)
            self.assertEqual((r["건수"], r["남긴 칸"]), (3, ["구분", "도서관", "2024_남", "2024_여", "연 날짜"]))
            self.assertEqual(table(os.path.join(d, "latest.csv.gz"))[1:3], [["동부", "가도서관", "10", "20", "2025-01-01"], ["동부", "나도서관", "30", "40", ""]])   # 합친 지역 이름은 아래 줄에도
            self.assertEqual([(x["이름"], x.get("파일", ""), x.get("까닭", "")[:4]) for x in r["표 목록"]],
                             [("이용", "latest.csv.gz", ""), ("코드", "표/01_코드.csv.gz", ""), ("표지", "", "표가 아"), ("숨김", "", "숨긴 시"), ("빈 것", "", "빈 표")])
            self.assertIn("단위: 명", r["표 목록"][0]["제목 글"])
            self.assertEqual(table(os.path.join(d, "표", "01_코드.csv.gz"))[1], ["1", "동부"])

    def test_title_with_contact_is_not_copied(self):
        with tempfile.TemporaryDirectory() as d:
            r = O.build(book([("가", [["현황 담당자 어느누구"], ["이름칸", "수"], ["가", 1], ["나", 2]], (), False), ("나", [["ㄱ", "ㄴ"], ["1", "2"]], (), False)]), "1", d)
            self.assertNotIn("어느누구", json.dumps(r["표 목록"], ensure_ascii=False))


class TWhy(unittest.TestCase):
    def test_reason_without_secret(self):
        e = subprocess.CalledProcessError(1, ["gh"], stderr="gh: HTTP 403 https://x.example/a?sig=비밀 ghs_abc".encode())
        w = FB.why(e)
        self.assertIn("HTTP 403", w)
        self.assertNotIn("비밀", w)
        self.assertNotIn("ghs_", w)
        self.assertEqual(FB.why(OSError("끊김")), "")

    def test_text_original_with_escape_characters(self):
        """2026-12-27: 새 gh 는 화면 제어 글자가 섞인 첨부를 막는다 → 그 까닭일 때만 허락하는 말을 붙여 처음부터 다시 받는다."""
        calls, old = [], FB.subprocess.run
        def fake(cmd, **k):
            calls.append(FB.ESCAPES in cmd)
            if not calls[-1]:
                k["stdout"].write("앞부분만".encode())
                raise subprocess.CalledProcessError(1, cmd, stderr=self.said)
            k["stdout"].write(b"a,b\n\x1b[0m1,2\n")
        FB.subprocess.run = fake
        try:
            with tempfile.TemporaryDirectory() as t:
                p = os.path.join(t, "x")
                self.said = b"the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway"
                with open(p, "wb") as f:
                    FB.Originals()._gh("주소", stdout=f)
                with open(p, "rb") as f:
                    self.assertEqual((f.read(), calls), (b"a,b\n\x1b[0m1,2\n", [False, True]))
                self.said, calls[:] = b"gh: HTTP 502", []
                with open(p, "wb") as f, self.assertRaises(subprocess.CalledProcessError):
                    FB.Originals()._gh("주소", stdout=f)
                self.assertEqual(calls, [False])
        finally:
            FB.subprocess.run = old


class TBundle(unittest.TestCase):
    def test_stack_same_columns_and_keep_others(self):
        files = {"2023.csv": "도서관,권수\n가,1\n나,2\n".encode("cp949"), "2024.csv": "권수,도서관\n3,가\n".encode("utf-8"), "뜻.csv": "코드,뜻\n1,가\n", "사본.csv": "코드,뜻\n1,가\n",
                 "설명.txt": "이 자료는 어느시가 만든 것입니다.\n쓰임은 자유입니다.\n", "깨짐.dbf": b"\x03", "그림.jpg": b"x", "속은 엑셀.csv": book([("쪽", [["코드", "수", "때"], [1, 2, 3]], (), False)]), "깨진 글.csv": bytes(range(128, 256)) * 40 + b",a\n" + (bytes(range(255, 128, -1)) + b",b\n") * 9,
                 "모양.dbf": dbf(["CD", "MN"], [(b" ", ["1", "x"])])}
        with tempfile.TemporaryDirectory() as d:
            r = O.build(zipped(files), "1", d)
            self.assertEqual(table(os.path.join(d, "latest.csv.gz")), [["파일", "도서관", "권수"], ["2023", "가", "1"], ["2023", "나", "2"], ["2024", "가", "3"]])
            self.assertEqual(r["표 목록"][0]["묶은 파일"], {"2023": 2, "2024": 1})
            why = {x["곳"]: x["까닭"] for x in r["표 목록"] if x.get("까닭")}
            self.assertEqual(sorted(why), ["깨진 글.csv", "깨짐.dbf", "모양.dbf", "사본.csv", "설명.txt"])
            self.assertEqual([x["이름"] for x in r["표 목록"] if x.get("곳") == "속은 엑셀.csv"], ["쪽"])
            self.assertIn("내용이 같음", why["사본.csv"])
            self.assertIn("같은 표", why["모양.dbf"])                       # 줄 수·칸 수가 같은 shp 속성표는 csv 만

    def test_late_korean_is_not_garbled(self):
        body = "번호,이름표\n" + "".join(f"{i},abc\n" for i in range(20000)) + "20000,가나다\n"
        for enc in ("cp949", "utf-8"):
            with tempfile.TemporaryDirectory() as d:
                O.build(zipped({"큰 표.csv": body.encode(enc)}), "1", d)
                self.assertEqual(table(os.path.join(d, "latest.csv.gz"))[-1], ["20000", "가나다"])

    def test_personal_columns_values_and_dictionary(self):
        tel = "031-" + "000-" + "1234"
        files = {"시설.csv": f"시설,담당자,電話,GPS X축,설명\n가관,홍길동,{tel},127.1234567,강사 : 홍길동 문의 {tel}\n나관,홍길동,{tel},127.2234567,좋음\n",
                 "데이터사전.csv": "컬럼명,예시\n시설,가관\n담당자,홍길동\n"}
        with tempfile.TemporaryDirectory() as d:
            r = O.build(zipped(files), "1", d)
            self.assertEqual(r["남긴 칸"], ["시설", "설명"])
            self.assertEqual(sorted(r["뺀 칸"]), sorted(["담당자", "電話", "GPS X축"]))
            text = "".join(str(table(os.path.join(p, f))) for p, _, fs in os.walk(d) for f in fs)
            self.assertNotIn("홍길동", text)
            self.assertNotIn(tel[-4:], text)
            self.assertIn("가관", text)

    def test_one_person_table_makes_all_private(self):
        for person in ("회원번호,입장일자\n1,2024\n", "학교명,학년,도서명,대출일\n가,1,책,2024\n", "ID,Q1,Q2,Q3,Q4,Q5\n1,1,1,1,1,1\n", "성별(1.남/2.여),연령(만 나이),지역\n1,20,가\n"):
            with tempfile.TemporaryDirectory() as d:
                self.assertTrue(O.build(zipped({"가.csv": "도서관,권수\n" + "가,1\n" * 9, "나.csv": person}), "1", d)["까닭"], person)
        self.assertEqual(P.log_reason(["아이디", "제목", "등록일"]), "")          # '아이디' 가 줄 번호인 표
        self.assertEqual(P.log_reason(["도서명", "대출일", "대출건수"]), "")

    def test_size_limit(self):
        with tempfile.TemporaryDirectory() as t, self.assertRaises(ValueError):
            list(O.read_zip(zipped({"a.csv": "x,y\n" * 100}), t, budget=[10]))


def put(out, pk, src, **more):
    d = os.path.join(out, pk)
    os.makedirs(d)
    fp = FB.hashlib.sha256(src).hexdigest()[:16]
    json.dump({"자료": "자료" + pk, "기준일": "2025-01-01", "이용조건": "제한 없음", "원본": f"Release 첨부 {pk}.xlsx", "크기": len(src), "지문": fp, "건수": 0, "남긴 칸": [], "상태": "성공", **more},
              open(os.path.join(d, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
    FB.write_clean(d, [], [])
    return {"pk": pk, "상태": "성공", "건수": "0", "분야": "", "목록명": "자료" + pk, "기관": "", "수정일": "2025-01-01"}


class TReopen(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.out, self.raw = os.path.join(self.t.name, "data"), os.path.join(self.t.name, "raw")
        os.makedirs(self.out)
        self.src = {"1": zipped({"a.csv": "시도,도서관\n경기도,가\n경기도,나\n"}), "2": BOOK, "3": zipped({"b.csv": "회원번호,x\n1,2\n"}), "4": zipped({"c.csv": "가,나\n1,2\n"}),
                    "5": zipped({"mimetype": "hwp"}), "15111936": zipped({"d.csv": "가,나\n1,2\n"}), "7": b"a,b\n1,2\n", "8": zipped({"e.csv": "가,나\n1,2\n"})}
        rows = [put(self.out, pk, b, **({"이용조건": "변경금지 (제 4유형)"} if pk == "4" else {})) for pk, b in self.src.items()]
        FB.save_csv(os.path.join(self.out, "_state.csv"), rows, list(rows[0]))
        self.calls = []

    def originals(self, name, size, fp, dest):
        pk = name.split(".")[0]
        self.calls.append(pk)
        if pk == "8":
            raise LookupError("없음")
        with open(dest, "wb") as f:
            f.write(self.src[pk])
        return dest

    def go(self, day="2026-12-23", get=None):
        return FB.run(self.out, self.raw, "", rows=[], today=day, log=lambda *a: None, originals=get or self.originals)

    def meta(self, pk):
        return json.load(open(os.path.join(self.out, pk, "meta.json"), encoding="utf-8"))

    def test_reopen_once(self):
        s = self.go()
        self.assertEqual(sorted(self.calls), ["1", "2", "3", "5", "7", "8"])           # 변경금지·비공개 쪽에서 푸는 자료는 열지 않음
        self.assertEqual(s["남은 것"], 0)
        st = FB.load_state(os.path.join(self.out, "_state.csv"))
        self.assertEqual((st["1"]["건수"], st["2"]["건수"], st["5"]["상태"]), ("2", "3", "성공(원본만)"))
        self.assertEqual(self.meta("1")["남긴 칸"], ["시도", "도서관"])
        self.assertNotIn("표 목록", self.meta("1"))
        self.assertIn("경기도", open(os.path.join(self.out, "1", "by_sigungu.csv"), encoding="utf-8-sig").read())
        self.assertEqual(len(self.meta("2")["표 목록"]), 5)
        self.assertEqual((self.meta("3")["정리본"], sorted(os.listdir(os.path.join(self.out, "3")))), ("공개 안 함", ["by_sigungu.csv", "meta.json"]))
        self.assertEqual(self.meta("7")["건수"], 0)                                     # 묶음이 아니면 그대로
        before = {p: open(os.path.join(a, p), "rb").read() for a, _, fs in os.walk(self.out) for p in fs if p != "index.json"}
        self.calls.clear()
        self.assertEqual(self.go()["남은 것"], 0)                                       # 두 번째는 할 일 없음
        self.assertEqual(self.calls, [])
        self.assertEqual(before, {p: open(os.path.join(a, p), "rb").read() for a, _, fs in os.walk(self.out) for p in fs if p != "index.json"})
        self.go("2026-12-31")
        self.assertEqual(self.calls, ["8"])                                            # 못 찾은 것만 이레 뒤 다시

    def test_private_by_rule_is_only_counted(self):
        d, old = os.path.join(self.out, "1"), P.RULES
        rules = os.path.join(self.t.name, "r.json")
        json.dump({"자료": {"file_bulk": {"1": {"통째로 비공개": "시험"}}}}, open(rules, "w", encoding="utf-8"))
        P.RULES = rules
        try:
            self.go()
        finally:
            P.RULES = old
        self.assertEqual((sorted(os.listdir(d)), self.meta("1")["건수"], self.meta("1")["정리본"]), (["by_sigungu.csv", "meta.json"], 2, "공개 안 함"))

    def test_network_error_goes_to_end_without_loop(self):
        def broken(*a):
            self.calls.append(a[0])
            raise subprocess.CalledProcessError(1, "gh")
        s = self.go(get=broken)
        self.assertEqual((len(self.calls), s["남은 것"], s["받은 자료"]), (3, 0, 8))
        self.assertNotIn(O.MARK, self.meta("1"))                                       # 표시하지 않아 다음 실행에 다시

    def test_big_side_table_goes_to_release_and_rules_reach_side_tables(self):
        old, FB.BIG = FB.BIG, 20
        try:
            self.go()
        finally:
            FB.BIG = old
        x = {t["이름"]: t for t in self.meta("2")["표 목록"]}
        self.assertTrue(os.path.exists(os.path.join(self.raw, "2-latest.csv.gz")) and os.path.exists(os.path.join(self.raw, "2-table01.csv.gz")))
        self.assertEqual((x["코드"]["파일"], "2-table01" in x["코드"]["정리본"]), ("", True))
        self.assertFalse(os.path.exists(os.path.join(self.out, "2", "표")))

    def test_sweep_and_license_reach_side_tables(self):
        self.go()
        d, rules = os.path.join(self.out, "2"), os.path.join(self.t.name, "r.json")
        json.dump({"자료": {"file_bulk": {"2": {"뺄 칸": ["뜻"]}}}}, open(rules, "w", encoding="utf-8"))
        self.assertTrue(FB.personal_sweep(d, "2", "2026-12-24", rules))
        self.assertEqual(table(os.path.join(d, "표", "01_코드.csv.gz"))[0], ["코드"])
        self.assertFalse(FB.personal_sweep(d, "2", "2026-12-24", rules))
        m = self.meta("2")
        json.dump({**m, "이용조건": "변경금지 (제 3유형)"}, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"))
        self.assertTrue(FB.purge_derivatives(d))
        self.assertEqual(os.listdir(d), ["meta.json"])


XML = "<?xml version='1.0' encoding='UTF-8'?><목록><줄><제목>가 & 나</제목><해>2020</해></줄><줄><제목>다</제목><해>2021</해></줄></목록>"


class TPlain(unittest.TestCase):
    """zip 이 아닌데 속은 표인 것(확장자가 hwpx 인 csv, 줄 꼴 xml)."""
    def test_text_and_xml(self):
        for b in (XML.encode(), XML.replace(" encoding='UTF-8'", "").encode("utf-16"), "제목,해\n가 & 나,2020\n다,2021\n".encode("cp949")):
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(O.build(b, "1", d)["건수"], 2)
                self.assertEqual(table(os.path.join(d, "latest.csv.gz")), [["제목", "해"], ["가 & 나", "2020"], ["다", "2021"]])

    def test_not_tables(self):
        for b in (b"", b"\x89PNG\r\n\x1a\n\0\0", b'{"a": 1}', b"%PDF-1.4 a,b\nc,d", "그냥 글입니다.\n둘째 줄은, 쉼표가 하나.\n셋째\n".encode(), b"<html><body><p>a</p></body></html>",
                  b"<!DOCTYPE x [<!ENTITY a 'b'>]><x><y><a>1</a><b>2</b></y><y><a>1</a><b>2</b></y></x>"):
            with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError, msg=b[:20]):
                O.build(b, "1", d)

    def test_holds_table_by_names_only(self):
        for files, want in (({"a.jpg": "x", "이용안내.txt": "x"}, False), ({"a.shp": "x", "a.dbf": "x"}, True), ({"mimetype": "hwp", "표.csv": "x"}, False), ({"가/나.zip": "x"}, True), ({"~$a.xlsx": "x"}, False)):
            self.assertIs(O.holds_table(zipped(files)), want, files)
        self.assertTrue(O.holds_table(BOOK))


class Store:
    """원본 흉내: 통째로 받은 것과 일부만 본 것을 적는다."""
    def __init__(self, src):
        self.src, self.whole, self.part = src, [], []

    def __call__(self, name, size, fp, dest):
        pk = name.split(".")[0]
        self.whole.append(pk)
        with open(dest, "wb") as f:
            f.write(self.src[pk])
        return dest

    def remote(self, name, size):
        b = self.src[name.split(".")[0]]
        self.part.append(name.split(".")[0])
        return FB.Remote(lambda a, z: b[a:z + 1], len(b))


class TNeverOpened(unittest.TestCase):
    """확장자(shp·zip·hwpx)만 보고 원본만 남긴 자료를 한 번씩 연다. 사진 묶음은 통째로 받지 않는다."""
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.out, self.raw = os.path.join(self.t.name, "data"), os.path.join(self.t.name, "raw")
        os.makedirs(self.out)
        self.src = {"21": zipped({"a.shp": "x", "b.csv": "시도,수\n경기도,1\n경기도,2\n"}), "22": zipped({"a.jpg": "x"}),
                    "23": "구분,수\n가,1\n나,2\n".encode(), "24": b"\x89PNG\0\0\0", "25": zipped({"c.csv": "가,나\n1,2\n"}), "26": b""}
        rows = []
        for pk, b in self.src.items():
            x = put(self.out, pk, b, **({"이용조건": "변경금지 (제 4유형)"} if pk == "25" else {}))
            m = self.meta(pk)
            m.update({"상태": "성공(원본만)", "비고": f"{'csv' if pk in ('23', '24', '26') else 'xlsx'} 형식이라 표로 풀지 않음"})
            if pk in ("23", "24"):
                m["원본"] = m["원본"].replace(".xlsx", ".hwpx")
            m.pop("건수", None)
            json.dump(m, open(os.path.join(self.out, pk, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
            rows.append({**x, "상태": "성공(원본만)", "건수": ""})
        FB.save_csv(os.path.join(self.out, "_state.csv"), rows, list(rows[0]))
        self.store = Store(self.src)
        self.whole, self.part = self.store.whole, self.store.part

    meta = TReopen.meta

    def test_open_once(self):
        go = lambda: FB.run(self.out, self.raw, "", rows=[], today="2026-12-27", log=lambda *a: None, originals=self.store)  # noqa: E731
        go()
        self.assertEqual((sorted(self.part), sorted(self.whole)), (["21", "22", "23", "24"], ["21", "23"]))
        self.assertEqual([(self.meta(p)["상태"], self.meta(p).get("건수")) for p in ("21", "22", "23", "24", "25", "26")],
                         [("성공", 2), ("성공(원본만)", None), ("성공", 2), ("성공(원본만)", None), ("성공(원본만)", None), ("성공(원본만)", None)])
        self.assertEqual((self.meta("22")["비고"], self.meta("22")[O.MARK]["결과"]), (FB.NO_TABLE, "표 없음"))
        self.assertEqual(FB.load_state(os.path.join(self.out, "_state.csv"))["23"]["건수"], "2")
        self.part.clear()
        go()
        self.assertEqual(self.part, [])


if __name__ == "__main__":
    unittest.main()
