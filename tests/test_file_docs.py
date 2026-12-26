"""파일데이터 속 문서의 글 뽑기(collectors/file_docs.py, push_file_docs.sh). 망은 부르지 않는다."""
import csv
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "collectors"))
import file_docs as D  # noqa: E402

LONG = "작은도서관 운영 실태를 해마다 조사해 정리한 글입니다. " * 3


def ole(streams):
    """작은 OLE 묶음 만들기: 구역 512바이트, 이름은 '저장소/스트림' 한 겹까지."""
    end, free = 0xFFFFFFFE, 0xFFFFFFFF
    sectors, fat, mini, minifat = [], [], b"", []

    def put(data):
        first = len(sectors)
        parts = [data[i:i + 512].ljust(512, b"\0") for i in range(0, len(data), 512)]
        sectors.extend(parts)
        fat.extend([first + i + 1 for i in range(len(parts) - 1)] + [end])
        return first
    dirs = [["Root Entry", 5, free, free, free, 0, 0]]
    folders = {}
    for path, data in streams.items():
        *up, name = path.split("/")
        if len(data) >= 4096:
            at = put(data)
        else:
            at, n = len(minifat), max(1, -(-len(data) // 64))
            mini += data.ljust(n * 64, b"\0")
            minifat += [at + i + 1 for i in range(n - 1)] + [end]
        parent = 0
        if up:
            if up[0] not in folders:
                folders[up[0]] = len(dirs)
                dirs.append([up[0], 1, free, dirs[0][4], free, 0, 0])
                dirs[0][4] = folders[up[0]]
            parent = folders[up[0]]
        dirs.append([name, 2, free, dirs[parent][4], free, at, len(data)])
        dirs[parent][4] = len(dirs) - 1
    dirs[0][5], dirs[0][6] = (put(mini), len(mini)) if mini else (end, 0)
    raw = b""
    for name, kind, left, right, child, at, size in dirs:
        n = name.encode("utf-16-le")
        raw += (n.ljust(64, b"\0") + struct.pack("<HBB", len(n) + 2, kind, 1) + struct.pack("<III", left, right, child)).ljust(116, b"\0") + struct.pack("<III", at, size, 0)
    first_dir = put(raw)
    first_mini = put(struct.pack(f"<{len(minifat)}I", *minifat).ljust(-(-len(minifat) // 128) * 512, b"\xff")) if minifat else end
    me = len(sectors)
    fat.append(0xFFFFFFFD)
    sectors.append(struct.pack("<128I", *(fat + [free] * (128 - len(fat)))))
    head = (D.C.OLE + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 10
            + struct.pack("<IIIIIIII", 1, first_dir, 0, 4096, first_mini, 1 if minifat else 0, end, 0) + struct.pack("<109I", me, *[free] * 108))
    return head + b"".join(sectors)


def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, x in files.items():
            z.writestr(n, x)
    return b.getvalue()


HP = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"'


def hx_p(*runs):
    return "<hp:p>" + "".join(f"<hp:run>{r}</hp:run>" for r in runs) + "<hp:linesegarray/></hp:p>"


def hx_c(col, text, span=1):
    return f'<hp:tc><hp:subList>{hx_p(f"<hp:t>{text}</hp:t>")}</hp:subList><hp:cellAddr colAddr="{col}" rowAddr="0"/><hp:cellSpan colSpan="{span}" rowSpan="1"/></hp:tc>'


def hwpx(body=None, name="Contents/section0.xml"):
    body = body or hx_p(f"<hp:t>{LONG}</hp:t>")
    return zipped({"mimetype": "application/hwp+zip", name: f"<hs:sec {HP}>{body}</hs:sec>", "BinData/image1.bmp": b"x" * 50})


W = 'xmlns:w="w" xmlns:mc="mc" xmlns:wps="wps" xmlns:v="v"'


def docx(body):
    return zipped({"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>", "[Content_Types].xml": "<x/>"})


def w_p(t):
    return f"<w:p><w:pPr><w:rPr/></w:pPr><w:r><w:t>{t}</w:t></w:r></w:p>"


class Reading(unittest.TestCase):
    def test_hwpx_words_tables_and_notes(self):
        table = ('<hp:tbl colCnt="3"><hp:tr>' + hx_c(0, "구분") + hx_c(1, "2024") + hx_c(2, "2025") + "</hp:tr><hp:tr>" + hx_c(0, "합계", 2) + hx_c(2, "7") + "</hp:tr></hp:tbl>")
        body = (hx_p("<hp:secPr/>", "<hp:t>도서</hp:t>", "<hp:t>관<hp:lineBreak/>둘째 줄<hp:tab/>끝</hp:t>")      # 한 낱말이 두 토막으로 나뉘어도 붙는다
                + hx_p("<hp:t>앞 글</hp:t>", table, "<hp:t>뒤 글</hp:t>")
                + hx_p('<hp:t>본문</hp:t>', f'<hp:ctrl><hp:footNote><hp:subList>{hx_p("<hp:t>각주 글</hp:t>")}</hp:subList></hp:footNote></hp:ctrl>')
                + hx_p(f'<hp:rect><hp:drawText><hp:subList>{hx_p("<hp:t>글상자</hp:t>")}</hp:subList></hp:drawText><hp:shapeComment>사각형입니다.</hp:shapeComment></hp:rect>'))
        kind, text, _ = D.read_doc(hwpx(body))
        self.assertEqual(kind, "hwpx")
        self.assertEqual(text.split("\n"), ["도서관", "둘째 줄 끝", "앞 글", "", "구분 | 2024 | 2025", "합계 |  | 7", "", "뒤 글", "본문 [주: 각주 글]", "글상자"])

    def test_hwpx_sections_in_number_order(self):
        b = zipped({f"Contents/section{i}.xml": f"<hs:sec {HP}>{hx_p(f'<hp:t>{i}장</hp:t>')}</hs:sec>" for i in (10, 2, 0)})
        self.assertEqual(D.read_doc(b)[1].split("\n"), ["0장", "2장", "10장"])

    def test_one_cell_box_is_text_and_empty_columns_go(self):
        self.assertEqual(D.table_lines([["첫 줄\n둘째 줄"]]), ["첫 줄", "둘째 줄"])
        self.assertEqual(D.table_lines([["1", "", "개요"], ["", "", ""]]), ["", "1 | 개요", ""])
        self.assertEqual(D.table_lines([["가\n나", "1"], ["", "2"]]), ["", "가 / 나 | 1", " | 2", ""])

    def test_docx(self):
        row = lambda *c: "<w:tr>" + "".join(f"<w:tc>{x}</w:tc>" for x in c) + "</w:tr>"  # noqa: E731
        box = lambda k, t: f"<mc:{k}><w:txbxContent>{w_p(t)}</w:txbxContent></mc:{k}>"  # noqa: E731
        body = (w_p("제목") + "<w:tbl>" + row('<w:tcPr><w:gridSpan w:val="2"/></w:tcPr>' + w_p("합친 칸"), w_p("값")) + row(w_p("가"), w_p("나"), w_p("3")) + "</w:tbl>"
                + f"<w:p><w:r><mc:AlternateContent>{box('Choice', '글상자')}{box('Fallback', '글상자')}</mc:AlternateContent></w:r></w:p>"
                + "<w:p><w:del><w:r><w:delText>지운 글</w:delText></w:r></w:del><w:ins><w:r><w:t>넣은 글</w:t></w:r></w:ins></w:p>")
        kind, text, _ = D.read_doc(docx(body))
        self.assertEqual((kind, text.split("\n")), ("docx", ["제목", "", "합친 칸 |  | 값", "가 | 나 | 3", "", "글상자", "넣은 글"]))

    def test_pptx_in_slide_order(self):
        rel = lambda *x: "<r>" + "".join(f'<Relationship Id="{i}" Type="http://x/{t}" Target="{g}"/>' for i, t, g in x) + "</r>"  # noqa: E731
        slide = lambda t: f'<p:sld xmlns:p="p" xmlns:a="a"><a:p><a:r><a:t>{t}</a:t></a:r></a:p><a:p><a:fld type="slidenum"><a:t>9</a:t></a:fld></a:p></p:sld>'  # noqa: E731
        b = zipped({"ppt/presentation.xml": '<p:p xmlns:p="p" xmlns:r="r"><p:sldId id="256" r:id="rId2"/><p:sldId id="257" r:id="rId1"/></p:p>',
                    "ppt/_rels/presentation.xml.rels": rel(("rId1", "slide", "slides/slide1.xml"), ("rId2", "slide", "slides/slide2.xml")),
                    "ppt/slides/slide1.xml": slide("하나"), "ppt/slides/slide2.xml": slide("둘"),
                    "ppt/slides/_rels/slide2.xml.rels": rel(("rId1", "notesSlide", "../notesSlides/n.xml")), "ppt/notesSlides/n.xml": slide("발표 글")})
        kind, text, pages = D.read_doc(b)
        self.assertEqual((kind, pages), ("pptx", 2))
        self.assertEqual([x for x in text.split("\n") if x], ["[1쪽]", "둘", "[메모]", "발표 글", "[2쪽]", "하나"])

    def test_odt(self):
        ns = 'xmlns:o="o" xmlns:text="t" xmlns:table="tb"'
        cell = lambda t, a="": f"<table:table-cell {a}><text:p>{t}</text:p></table:table-cell>"  # noqa: E731
        body = ("<text:h>제<text:s text:c=\"2\"/>목</text:h><table:table><table:table-row>" + cell("가") + cell("나", 'table:number-columns-repeated="2"')
                + "<table:table-cell table:number-columns-repeated=\"1000\"/></table:table-row></table:table><text:list><text:list-item><text:p>항목</text:p></text:list-item></text:list>")
        one = lambda x, man="<m/>": zipped({"mimetype": "application/vnd.oasis.opendocument.text", "META-INF/manifest.xml": man, "content.xml": f"<o:d {ns}><o:body>{x}</o:body></o:d>"})  # noqa: E731
        self.assertEqual(D.read_doc(one(f"<o:text>{body}</o:text>"))[1].split("\n"), ["제 목", "", "가 | 나 | 나", "", "항목"])
        with self.assertRaises(D.Skip):
            D.read_doc(one("<o:spreadsheet/>"))
        with self.assertRaises(D.Skip):
            D.read_doc(one("<o:text/>", "<m><encryption-data/></m>"))

    def test_pdf_pages_and_scans(self):
        with mock.patch.object(D.C, "pdf_text", return_value=f"{LONG}   \n표   1\n\f\f{LONG}\n\f"):
            kind, text, pages = D.read_doc(b"%PDF-1.4 x")
        self.assertEqual((kind, pages), ("pdf", 3))
        self.assertIn("[1쪽]\n작은도서관", text)
        self.assertNotIn("[2쪽]", text)                    # 빈 쪽
        self.assertIn("[3쪽]", text)
        self.assertEqual(D.judge(text, 3)[0], D.GOT)
        self.assertEqual(D.judge("[1쪽]\n표지", 40)[0], "글자 없음")
        self.assertEqual(D.judge(LONG, 40)[0], "글자 없음")            # 40쪽에 몇 줄뿐이면 스캔본
        self.assertEqual(D.judge("\ue001\ue002" * 200, 1)[0], "글자 깨짐")
        self.assertEqual(D.judge("표 한 줄짜리 문서 글 스물 몇 글자는 그대로 둔다 끝", 0, "hwpx")[0], D.GOT)
        with mock.patch.object(D.C, "pdf_text", return_value=""), self.assertRaises(D.Skip):
            D.read_doc(b"%PDF-1.4 broken")

    def test_unreadable_kinds_say_why(self):
        for b in (b"", b"a,b\n1,2\n", D.C.OLE + b"\0" * 100, b"PK\x03\x04broken", zipped({"xl/workbook.xml": "x"})):
            with self.assertRaises((D.Skip,) + D.BROKEN):
                D.read_doc(b)

    def test_hwp_without_olefile(self):
        para = (LONG + "한글 문서").encode("utf-16-le")
        rec = struct.pack("<I", 67 | (len(para) << 20)) + para                  # PARA_TEXT
        big = rec + struct.pack("<I", 1 | (0xFFF << 20)) + struct.pack("<I", 6000) + os.urandom(6000)      # 큰 스트림(보통 구역)과
        for body in (rec, big):                                                 # 작은 스트림(작은 구역)
            packed = zlib.compressobj(9, zlib.DEFLATED, -15)
            packed = packed.compress(body) + packed.flush()
            b = ole({"FileHeader": b"HWP Document File".ljust(36, b"\0") + struct.pack("<I", 1), "BodyText/Section0": packed})
            kind, text, _ = D.read_doc(b)
            self.assertEqual((kind, text), ("hwp", LONG + "한글 문서"))
        with self.assertRaises(D.Skip):
            D.read_doc(ole({"WordDocument": b"x"}))                             # 옛 워드
        with self.assertRaises(D.Skip):
            D.read_doc(ole({"FileHeader": b"x" * 40}))                          # 본문이 없는 배포용 문서

    def test_mask(self):
        for s in ("☎ 042-270-7430", "전화 : 02) 123-4567", "(02)123-4567", "담당 010-1234-5678", "tel. 270-7430", "02 - 123 - 4567", "070.1234.5678", "문의: a.b@korea.kr"):
            self.assertRegex(D.mask(s), "지움", s)
            self.assertNotRegex(D.mask(s), r"\d{4}|korea", s)
        for s in ("2024. 1. 10. ~ 2025. 1. 9.", "1,021 033 1,234 5,678", "발간등록번호 12-1371604-000001-10", "ISBN 978-89-7820-1234", "예산과목 201-03", "02 123\n456 7890"):
            self.assertEqual(D.mask(s), s)


class Looking(unittest.TestCase):
    def test_remote_reads_only_the_tail(self):
        b = zipped({"사진/1.jpg": os.urandom(400000), "2.pdf": b"%PDF-"})
        got = []

        def get(a, z):
            got.append((a, z))
            return b[a:z + 1]
        k = D.peek(D.Remote(get, len(b)))
        self.assertEqual((k["문서"], k["변경금지"]), (1, False))
        self.assertEqual(got, [(len(b) - D.Remote.TAIL, len(b) - 1)])
        f = D.Remote(get, len(b))
        with zipfile.ZipFile(f) as z:
            self.assertEqual(z.read("2.pdf"), b"%PDF-")
            self.assertEqual(len(z.read("사진/1.jpg")), 400000)
        with self.assertRaises(OSError):
            D.Remote(lambda a, z: b"", 100).read(10)

    def test_peek_kinds(self):
        p = lambda b: D.peek(io.BytesIO(b))  # noqa: E731
        self.assertEqual((p(hwpx())["속"], p(hwpx())["문서"]), ("hwpx", 1))
        self.assertEqual(p(zipped({"xl/workbook.xml": "x"}))["문서"], 0)
        self.assertEqual(p(zipped({"a.jpg": "x", "b.obj": "x"}))["문서"], 0)
        self.assertEqual(p(zipped({"안.zip": zipped({"보고서.pdf": "x", "~$임시.docx": "x"})}))["문서"], 1)
        self.assertTrue(p(zipped({"글.hwpx": "x", "공공누리4유형.jpg": "x"}))["변경금지"])
        self.assertTrue(p(zipped({"글.hwpx": "x", "img_opentype03.png": "x"}))["변경금지"])
        self.assertFalse(p(zipped({"글.hwpx": "x", "공공누리1유형.jpg": "x"}))["변경금지"])
        with self.assertRaises(zipfile.BadZipFile):
            p(b"a,b\n1,2\n")

    def test_no_change_text(self):
        yes = "본 저작물은 공공누리 제4유형(출처표시+상업적 이용금지+변경금지)에 따라 이용할 수 있습니다."
        self.assertRegex(yes, D.NO_CHANGE_TEXT)
        self.assertNotRegex("공공누리 제4유형은 변경을 금지하는 조건입니다. 제1유형을 권합니다.", D.NO_CHANGE_TEXT)


class FakeStore:
    """원본을 폴더에서 준다. bad 에 든 이름은 망 오류."""
    def __init__(self, blobs, bad=()):
        self.blobs, self.bad, self.down = blobs, set(bad), []

    def remote(self, name, size):
        if name in self.bad:
            raise subprocess.CalledProcessError(1, "gh")
        if name not in self.blobs:
            raise LookupError("이름·크기가 같은 원본이 Release 에 없음")
        b = self.blobs[name]
        return D.Remote(lambda a, z: b[a:z + 1], len(b))

    def __call__(self, name, size, fp, dest):
        self.down.append(name)
        if name in self.bad:
            raise subprocess.TimeoutExpired("gh", 1)
        with open(dest, "wb") as f:
            f.write(self.blobs[name])
        return dest


class Running(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.files, self.out, self.meta = (os.path.join(self.d, x) for x in ("files", "out", "meta.json"))
        self.logs = []

    def put(self, pk, blob, ext="xlsx", lic="제한 없음", state="성공(원본만)", fp=None, name="도서관 운영계획", **more):
        os.makedirs(os.path.join(self.files, pk), exist_ok=True)
        m = {"자료": name, "제공기관": "대전광역시", "원천": f"https://www.data.go.kr/data/{pk}/fileData.do", "기준일": "2026-01-02", "이용조건": lic, "분야": "문화예술",
             "원본": f"Release 첨부 {pk}.{ext}", "크기": len(blob), "지문": fp or f"fp{pk}", "상태": state, **more}
        with open(os.path.join(self.files, pk, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
        self.blobs[f"{pk}.{ext}"] = blob

    blobs = property(lambda self: self.__dict__.setdefault("_b", {}))

    def go(self, today="2026-12-26", bad=(), **k):
        s = FakeStore(self.blobs, bad)
        m = D.run(self.files, self.out, self.meta, store=s, today=today, log=self.logs.append, **k)
        return m, s

    def index(self, name="index.csv"):
        with open(os.path.join(self.out, name), encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def text(self, rel):
        with open(os.path.join(self.out, rel), encoding="utf-8") as f:
            return f.read()

    def test_whole_run(self):
        self.put("101", hwpx(hx_p(f"<hp:t>{LONG} 홍길동 042-270-7430</hp:t>")))
        self.put("102", zipped({"보고서/10. 끝.hwpx": hwpx(), "보고서/2. 처음.docx": docx(w_p(LONG + "둘")), "보고서/같음.hwpx": hwpx(), "옛.ppt": b"x", "깨짐.docx": b"PK\x03\x04", "표지.jpg": b"x"}))
        self.put("103", zipped({"a.jpg": b"x"}), name="축제 사진")
        self.put("104", hwpx(), lic="공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제 4유형)")
        self.put("105", zipped({"글.hwpx": hwpx(), "공공누리4유형.jpg": b"x"}))
        self.put("106", b"a,b\n1,2\n", ext="hwpx")                       # 이름만 한글 파일
        self.put("107", b"", ext="pdf")
        self.put("108", b"x", ext="mp4")
        self.put("109", hwpx(), lic="미확인")
        self.put("110", zipped({"xl/workbook.xml": "x"}), state="성공", **{"표 목록": [{}], "묶음 풀기": {"판": 1}})      # 표를 푼 엑셀
        self.put("111", zipped({"표.csv": "a,b", "설명.hwpx": hwpx()}), state="성공", **{"표 목록": [{}], "묶음 풀기": {"판": 1}})   # 표를 푼 묶음 옆의 문서
        m, s = self.go()
        self.assertEqual(sorted(s.down), ["101.xlsx", "102.xlsx", "106.hwpx", "111.xlsx"])     # 사진·변경금지는 통째로 받지 않는다
        t = self.text("101.md")
        for x in ("# 도서관 운영계획", "- 제공기관: 대전광역시", "- 원천: https://www.data.go.kr/data/101/fileData.do", "- 기준일: 2026-01-02", "- 이용조건: 제한 없음", "홍길동 [전화 지움]"):
            self.assertIn(x, t)
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, "102"))), ["02_2._처음.md", "03_10._끝.md"])
        rows = {(r["번호"], r["문서 이름"]): r for r in self.index()}
        self.assertEqual(rows[("102", "보고서/같음.hwpx")]["상태"], "같은 문서")
        self.assertEqual({rows[("102", x)]["상태"] for x in ("옛.ppt", "깨짐.docx")}, {"못 엶"})
        self.assertEqual([r["상태"] for r in self.index() if r["번호"] in ("104", "105", "109")], ["뽑지 않음(이용조건)"] * 3)
        self.assertEqual([r["상태"] for r in self.index() if r["번호"] == "107"], ["못 엶"])
        self.assertFalse({"103", "106"} & {r["번호"] for r in self.index()})
        looked = {r["번호"]: r["결과"] for r in self.index("_looked.csv")}
        self.assertEqual({looked[x] for x in ("103", "106")}, {"문서 없음"})
        self.assertEqual((m["건수"], m["자료 수"], m["상태"], m["남은 자료"]), (4, 3, "성공", 0))
        self.assertEqual(m["글을 뽑은 자료 번호"], ["101", "102", "111"])
        shown = json.dumps(m, ensure_ascii=False) + "\n".join(self.logs)      # 공개되는 것에는 문서 이름·글·사람 이름이 없다
        for x in ("홍길동", "처음", "보고서/", "작은도서관 운영 실태를", "270-7430", "도서관 운영계획"):
            self.assertNotIn(x, shown)
        _, s = self.go("2027-01-20")
        self.assertEqual(s.down, [])                                         # 그대로면 다시 받지 않는다

    def test_network_error_goes_on_and_retries_later(self):
        self.put("101", hwpx())
        self.put("102", hwpx(hx_p(f"<hp:t>{LONG} 둘</hp:t>")))
        self.put("103", b"%PDF-1.4", ext="pdf")
        m, _ = self.go(bad=["101.xlsx", "103.pdf"])
        self.assertEqual((m["건수"], m["상태"], m["실패(며칠 뒤 다시)"], m["남은 자료"]), (1, "일부", 2, 0))
        _, s = self.go("2026-12-28")
        self.assertEqual(s.down, [])                                         # 며칠은 쉬고
        m, s = self.go("2027-01-02")
        self.assertIn("101.xlsx", s.down)
        self.assertEqual(m["건수"], 2)

    def test_new_original_or_license_or_version(self):
        self.put("101", hwpx())
        self.go()
        self.put("101", zipped({"가.hwpx": hwpx(), "나.docx": docx(w_p(LONG))}), fp="new")
        self.go("2026-12-27", bad=["101.xlsx"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "101.md")))      # 새 판을 못 받으면 앞서 뽑은 글을 둔다
        self.go("2027-01-05")
        self.assertFalse(os.path.exists(os.path.join(self.out, "101.md")))     # 받으면 앞 글은 지우고 새로
        self.assertEqual(len(os.listdir(os.path.join(self.out, "101"))), 2)
        with mock.patch.object(D, "VER", D.VER + 1):
            self.assertEqual(self.go("2027-01-06")[1].down, ["101.xlsx"])
            self.put("101", self.blobs["101.xlsx"], fp="new", lic="공공저작물 : 출처표시, 변경금지 (제 3유형)")
            m, _ = self.go("2027-01-07", bad=["101.xlsx"])                    # 변경금지로 바뀌면 받지 못한 날에도 글부터 뺀다
        self.assertFalse(os.path.exists(os.path.join(self.out, "101")))
        self.assertEqual(m["건수"], 0)

    def test_time_budget_leaves_the_rest(self):
        for pk in ("101", "102", "103"):
            self.put(pk, hwpx())
        t = [0]

        def clock():
            t[0] += 7
            return t[0]
        m, s = self.go(minutes=1, workers=1, clock=clock)
        self.assertLess(len(s.down), 3)
        self.assertGreater(m["남은 자료"], 0)
        self.assertEqual(self.go()[0]["남은 자료"], 0)

    def test_library_first(self):
        self.put("101", hwpx(), name="축제 안내")
        self.put("102", hwpx(hx_p(f"<hp:t>{LONG * 9}</hp:t>")))
        self.assertEqual([m["번호"] for m in D.candidates(self.files)[0]], ["102", "101"])


GH = '#!/usr/bin/env bash\necho 100\n'
PY = r'''
import json, os, sys
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
assert os.listdir(a["--files"]) == ["101"] and os.listdir(a["--files"] + "/101") == ["meta.json"], os.listdir(a["--files"] + "/101")
os.makedirs(a["--out"], exist_ok=True)
open(a["--out"] + "/101.md", "w").write("글 " + a["--only"])
json.dump({"건수": 1}, open(a["--meta"], "w"), ensure_ascii=False)
'''


class Pushing(unittest.TestCase):
    """push_file_docs.sh 를 진짜 git(내 컴퓨터 안의 빈 저장소)으로 돌린다."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
                        PATH=os.path.join(self.d, "bin") + os.pathsep + os.environ["PATH"], GH_TOKEN="t", GIT_BASE="file://" + self.d, FILES_REPO="files", REPO="research", WAIT="0", ONLY="101")
        for p in ("bin", "work/collectors"):
            os.makedirs(os.path.join(self.d, p))
        self.write("bin/gh", GH)
        os.chmod(os.path.join(self.d, "bin/gh"), stat.S_IRWXU)
        self.write("work/collectors/file_docs.py", PY)
        shutil.copy(os.path.join(ROOT, "collectors", "push_file_docs.sh"), os.path.join(self.d, "work/collectors"))
        for repo, files in (("files", {"data/101/meta.json": "{}", "data/101/latest.csv.gz": "x"}), ("research", {"text/a.md": "보고서", "index.csv": "x"})):
            self.git("init", "-q", "-b", "main", repo)
            for n, x in files.items():
                self.write(f"{repo}/{n}", x)
            self.git("-C", repo, "add", ".")
            self.git("-C", repo, "commit", "-qm", "처음")
            self.git("-C", repo, "config", "uploadpack.allowFilter", "true")
            self.git("clone", "-q", "--bare", repo, f"{repo}.git")
            self.git("-C", f"{repo}.git", "config", "uploadpack.allowFilter", "true")

    def write(self, rel, text):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def git(self, *a):
        return subprocess.run(["git", *a], cwd=self.d, env=self.env, check=True, capture_output=True, text=True).stdout

    def sh(self, **env):
        return subprocess.run(["bash", "collectors/push_file_docs.sh"], cwd=os.path.join(self.d, "work"), env={**self.env, **env}, capture_output=True, text=True, timeout=120)

    def test_push_then_public_meta(self):
        r = self.sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.git("-c", "core.quotePath=false", "-C", "research.git", "ls-tree", "-r", "--name-only", "main").split(), ["file_text/101.md", "index.csv", "text/a.md"])   # 다른 폴더는 그대로
        self.assertTrue(os.path.exists(os.path.join(self.d, "work/data/file_docs/meta.json")))
        r = self.sh()
        self.assertIn("바뀐 글 없음", r.stdout)

    def test_failed_push_leaves_no_public_meta(self):
        self.write("research.git/hooks/pre-receive", "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(self.d, "research.git/hooks/pre-receive"), stat.S_IRWXU)
        r = self.sh()
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(os.path.join(self.d, "work/data/file_docs/meta.json")))

    def test_bad_input_and_no_token(self):
        self.assertEqual(self.sh(ONLY="$(id)").returncode, 1)
        self.assertEqual(self.sh(GH_TOKEN="").returncode, 0)


if __name__ == "__main__":
    unittest.main()
