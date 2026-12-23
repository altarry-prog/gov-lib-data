import csv, datetime as dt, gzip, io, json, os, struct, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import unpack as U  # noqa: E402


def dbf(cols, rows, enc="utf-8", width=20):
    b = struct.pack("<4sIHH20x", b"\x03\x17\x01\x01", len(rows), 32 + 32 * len(cols) + 1, 1 + width * len(cols))
    for c in cols:
        b += c.encode(enc)[:10].ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([width]) + b"\0" * 15
    b += b"\r"
    for flag, r in rows:
        b += flag + b"".join(v.encode(enc)[:width].ljust(width) for v in r)
    return b + b"\x1a"


def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return b.getvalue()


def read(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


class T(unittest.TestCase):
    def test_bundle_or_document(self):
        self.assertTrue(U.is_bundle(zipped({"a.csv": "x"})))
        self.assertFalse(U.is_bundle(zipped({"xl/workbook.xml": "x"})))
        self.assertFalse(U.is_bundle(b"not zip"))

    def test_shp_attributes_two_encodings(self):
        for enc, cpg in (("utf-8", "UTF-8"), ("cp949", "949"), ("cp949", None), ("utf-8", None)):
            rows = [(b" ", ["가나도서관", "**********", "02-000-0000"]), (b"*", ["지운 줄", "1", ""]), (b" ", ["다라마바사아자차카타", "3", ""])]
            files = {"폴더/현황.dbf": dbf(["NAME", "CNT", "TELNO"], rows, enc), "폴더/현황.shp": b"\0" * 100}
            if cpg:
                files["폴더/현황.cpg"] = cpg
            with tempfile.TemporaryDirectory() as d:
                got, err = U.write_tables(zipped(files), d)
                self.assertEqual((err, got[0]["줄"], got[0]["뺀 칸"]), ([], 2, ["TELNO"]))
                t = read(os.path.join(d, "현황.csv.gz"))
                self.assertEqual(t[0], ["NAME", "CNT"])
                self.assertEqual(t[1], ["가나도서관", ""])              # 별표만 있는 칸은 값 없음
                self.assertTrue("다라마바사아자차카타".startswith(t[2][0]) and len(t[2][0]) >= 6)   # 칸 폭에서 잘린 글자는 버림

    def test_nested_broken_and_text(self):
        inner = zipped({"속.csv": "이름표,메모\n가,문의 010-0000-0000 a@b.kr\n".encode("cp949")})
        files = {"안.zip": inner, "깨짐.zip": b"PK\x03\x04broken", "깨짐.dbf": b"\x03", "설명.txt": "연번\t칸\n1\tid\n", "그림.png": b"x"}
        with tempfile.TemporaryDirectory() as d:
            got, err = U.write_tables(zipped(files), d)
            self.assertEqual({g["표"]: g["줄"] for g in got}, {"속": 1, "설명": 1})
            self.assertEqual(len(err), 2)                               # 깨진 것만 적고 끝까지
            t = read(os.path.join(d, "속.csv.gz"))
            self.assertNotIn("010-0000", str(t)); self.assertNotIn("a@b.kr", str(t))
            self.assertEqual(read(os.path.join(d, "설명.csv.gz"))[1], ["1", "id"])

    def test_size_limit(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            list(U.tables(zipped({"a.csv": "x\n" * 100}), budget=[10]))

    LOAN = "아이디,성별,대출연령,도서명,대출일시\nu1,0,34,어떤 책,2020-01-02 09:00:00\nu1,0,39,다른 책,2020-01-30 10:00:00\nu2,1,x,셋째 책,2020-02-01 10:00:00\n"

    def test_person_rows_only_counted(self):
        agg = {"칸": {"대출일시": "달", "성별": "그대로", "대출연령": "10살"}}
        with tempfile.TemporaryDirectory() as d:
            got, err = U.write_tables(zipped({"대출.csv": self.LOAN}), d, agg=agg)
            self.assertEqual(err, [])
            self.assertEqual(read(os.path.join(d, "대출.csv.gz")), [["대출일시", "성별", "대출연령", "건수"], ["2020-01", "0", "30대", "2"], ["2020-02", "1", "모름", "1"]])
        with tempfile.TemporaryDirectory() as d:                        # 집계 설정이 없으면 아예 쓰지 않는다
            got, err = U.write_tables(zipped({"대출.csv": self.LOAN}), d)
            self.assertEqual((got, os.listdir(d), len(err)), ([], [], 1))

    def test_run_goes_to_end_on_network_error(self):
        conf = {"묶음": [{"이름": "시험", "폴더": "data/x", "이용조건": "제한 없음", "자료": [
            {"pk": "1", "자료": "못 받음", "Release": "r", "파일": "1.xlsx"}, {"pk": "2", "자료": "받음", "Release": "r", "파일": "2.xlsx"},
            {"pk": "3", "자료": "엑셀", "Release": "r", "파일": "3.xlsx"}]}]}

        def get(tag, name, dest):
            if name == "1.xlsx":
                raise OSError("timed out")
            p = os.path.join(dest, name)
            with open(p, "wb") as f:
                f.write(zipped({"a.csv": "가,나\n1,2\n"} if name == "2.xlsx" else {"xl/workbook.xml": ""}))
            return p
        with tempfile.TemporaryDirectory() as d:
            cp = os.path.join(d, "c.json")
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(conf, f)
            U.run(conf=cp, root=d, get=get, today=dt.date(2026, 12, 23), log=lambda *a: None)
            with open(os.path.join(d, "data/x/meta.json"), encoding="utf-8") as f:
                m = json.load(f)
            self.assertEqual((m["상태"], m["건수"], [r["상태"] for r in m["자료 목록"]], len(m["오류"])), ("일부", 1, ["실패", "성공", "실패"], 2))
            self.assertEqual(read(os.path.join(d, "data/x/2/a.csv.gz")), [["가", "나"], ["1", "2"]])

    def test_repo_conf(self):
        with open(U.CONF, encoding="utf-8") as f:
            c = json.load(f)
        with open(os.path.join(U.ROOT, "catalog", "private_move.json"), encoding="utf-8") as f:
            pm = json.load(f)
        for g in c["묶음"]:
            self.assertIn(g["폴더"], pm["더 옮길 자료"])                  # 푼 표는 반드시 비공개로


if __name__ == "__main__":
    unittest.main()
