import csv, gzip, io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import facility_link as F


def gz(p, rows):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    buf = io.StringIO(); w = csv.DictWriter(buf, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    with gzip.open(p, "wt", encoding="utf-8-sig") as f:
        f.write(buf.getvalue())


class T(unittest.TestCase):
    def test_key(self):
        self.assertEqual(F.key("부천시립상동도서관", "부천시"), "상동")
        self.assertEqual(F.key("상동도서관(본관)", "부천시"), "상동")

    def test_link(self):
        with tempfile.TemporaryDirectory() as d:
            root, std = os.path.join(d, "g"), os.path.join(d, "s")
            gz(os.path.join(root, "data", "libsta_ref", "tables", "2025_원자료_분석용.csv.gz"), [
                {"도서관명": "부천시립상동도서관", "지역": "경기", "시군구": "부천시", "도서관코드": "1", "구분": "공공(일반)"},
                {"도서관명": "행복한모루도서관", "지역": "강원", "시군구": "강릉시", "도서관코드": "2", "구분": "공공(일반)"}])
            gz(os.path.join(std, "data", "lbrry", "latest.csv.gz"), [
                {"CTPRVN_NM": "경기도", "SIGNGU_NM": "부천시", "LBRRY_NM": "상동도서관", "LBRRY_SE": "공공도서관"},
                {"CTPRVN_NM": "강원특별자치도", "SIGNGU_NM": "강릉시", "LBRRY_NM": "모루도서관", "LBRRY_SE": "공공도서관"},
                {"CTPRVN_NM": "경기도", "SIGNGU_NM": "부천시", "LBRRY_NM": "아무작은도서관", "LBRRY_SE": "작은도서관"}])
            os.makedirs(os.path.join(root, "data", "lofin"))
            with open(os.path.join(root, "data", "lofin", "public_facilities.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["fyr", "waLafHgNm", "lafHgNm", "fclDvNm", "fclEplCn", "annUtztNop", "operEpnAmt"]); w.writeheader()
                w.writerow({"fyr": "2025", "waLafHgNm": "경기", "lafHgNm": "경기부천시", "fclDvNm": "공립도서관", "fclEplCn": "상동도서관(직영)", "annUtztNop": "500000", "operEpnAmt": "1"})
            m = F.run(root=root, standard=std, today="2026-12-07", log=lambda *a: None)
            self.assertEqual(m["표준데이터"]["맞춤"], 2)          # 작은도서관은 대상 아님, '모루'는 품음으로
            rows = {r["연결id"]: r for r in csv.DictReader(open(os.path.join(root, "data", "facility_link", "library_link.csv"), encoding="utf-8-sig"))}
            self.assertEqual(rows["L1"]["지방재정 연간 이용 인원"], "500000")
            self.assertEqual(rows["L2"]["표준데이터 이름 맞춘 방법"], "이름 품음")


if __name__ == "__main__":
    unittest.main()
