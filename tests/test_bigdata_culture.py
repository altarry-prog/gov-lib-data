import io, json, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import bigdata_culture as B


def xlsx(rows):
    sh = "".join("<row>" + "".join(f'<c r="{chr(65+j)}{i+1}" t="inlineStr"><is><t>{v}</t></is></c>' for j, v in enumerate(r)) + "</row>" for i, r in enumerate(rows))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{sh}</sheetData></worksheet>')
    return b.getvalue()


class T(unittest.TestCase):
    def test_run(self):
        raw = xlsx([["데이터 상품 목록"], ["상품명", "제공기관", "가격구분", "담당자 전화번호"],
                    ["공공문화역세권", "한국문화정보원", "무료", "02-000-0000"], ["카드 소비", "카드사", "유료", "02-111-1111"]])
        with tempfile.TemporaryDirectory() as d:
            m = B.run(root=d, get=lambda u: raw, today="2026-11-30", log=lambda *a: None)
            self.assertEqual((m["건수"], m["가격 구분"]), (2, {"무료": 1, "유료": 1}))
            body = open(os.path.join(d, "catalog/bigdata_culture.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("02-000-0000", body)
            self.assertTrue(m["원천"] and m["수집일"] and m["이용조건"])

    def test_contact_in_text_removed(self):
        raw = xlsx([["상품명", "상품설명", "상품링크"], ["가", "문의처: 나팀(someone" + "@example.kr, 02-000-1525)", "https://x.kr/d?id=3604-02-000-1111"]])
        with tempfile.TemporaryDirectory() as d:
            B.run(root=d, get=lambda u: raw, today="2027-01-02", log=lambda *a: None)
            body = open(os.path.join(d, "catalog/bigdata_culture.csv"), encoding="utf-8-sig").read()
        self.assertNotIn("example.kr", body)
        self.assertNotIn("1525", body)
        self.assertIn("https://x.kr/d?id=3604-02-000-1111", body)


if __name__ == "__main__":
    unittest.main()
