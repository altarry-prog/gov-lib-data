import csv, json, os, sys, tempfile, unittest, datetime as dt, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import nl_saseo as N

XML = """<?xml version="1.0" encoding="UTF-8"?><channel><totalCount>1</totalCount><list><item>
<recom_no>7</recom_no><recom_code>11</recom_code><drCodeName>문학</drCodeName><recom_title>어느 책</recom_title><recom_author>홍길동</recom_author>
<recom_publisher>어느 출판사</recom_publisher><recom_callno>813.7</recom_callno><recom_contents>내용 소개 본문</recom_contents><publish_year>2024</publish_year>
<recom_year>2024</recom_year><recom_month>5</recom_month><recome_isbn>9791100000000</recome_isbn></item></list></channel>"""


class T(unittest.TestCase):
    def test_run_drops_author_and_continues(self):
        def get(u, timeout=60):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            if q["start_date"].startswith("2023"):
                raise OSError("끊김")
            if q["start_date"].startswith("2024"):
                return XML.encode()
            return b'<?xml version="1.0"?><channel><totalCount>0</totalCount><list></list></channel>'
        with tempfile.TemporaryDirectory() as d:
            m = N.run(out=d, key="K9", get=get, first=2023, today=dt.date(2025, 3, 1), log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(open(os.path.join(d, "list.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["서명"], "어느 책")
            self.assertNotIn("저자", rows[0]); self.assertNotIn("홍길동", open(os.path.join(d, "list.csv"), encoding="utf-8-sig").read())
            self.assertNotIn("내용 소개", open(os.path.join(d, "list.csv"), encoding="utf-8-sig").read())
            self.assertEqual(m["상태"], "일부")              # 2023 끊김은 기록하고 2024·2025 계속
            self.assertNotIn("K9", json.dumps(m, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()


class TCamel(unittest.TestCase):
    def test_camel_case_tags(self):
        import nl_saseo as N
        xml = ("<channel><totalCount>1</totalCount><list><item><recomNo>77</recomNo><drCode>6</drCode><drCodeName>자연과학</drCodeName>"
               "<recomtitle>책 제목</recomtitle><recomauthor>저자이름</recomauthor><recompublisher>출판사A</recompublisher>"
               "<recomcontens>내용</recomcontens><publishYear>2020</publishYear><recomYear>2021</recomYear><recomMonth>3</recomMonth>"
               "<recomisbn>9780000000001</recomisbn><controlNo>CNTS-1</controlNo></item></list></channel>").encode()
        rows, total = N.parse(xml)
        r = rows[0]
        self.assertEqual((r["서명"], r["출판사"], r["추천연도"], r["ISBN"], r["추천번호"]), ("책 제목", "출판사A", "2021", "9780000000001", "77"))
        self.assertNotIn("저자이름", str(rows)); self.assertNotIn("내용", str(rows))
