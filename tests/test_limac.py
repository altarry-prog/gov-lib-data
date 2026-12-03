import os, sys, tempfile, unittest, csv
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import limac as L  # noqa: E402

PROJ = """<ul><li><div class="pl">
<a href="javascript:void('0');" class="db con"><p class="tit fs18">경기 성남 위례 문화ㆍ체육복합시설 건립사업 </p>
<p class="info"><span class="loca"><strong class="fs0">지역</strong> 경기도 > 성남시 </span>
<span class="calendar"><strong class="fs0">날짜</strong>2025-4차</span><span class="category"><strong class="fs0">구분</strong>타당성조사</span></p></a>
</div></li></ul>"""
DOCS = """<table><tr><th>구분</th></tr><tr><td class="tc"></td>
<td class="tc"><a href="javascript:go_to_form('?idx=2031&&amp;page=1');"><b>문화·체육시설 건립의 편익 추정을 위한 객단가 적용 방법론 연구</b></a></td>
<td class="tc">기타</td><td class="tc"><a href="javascript:open_person('1')">홍길동</a></td><td class="tc">2025</td><td>10</td>
<td><a href="https://krila.re.kr/download_report.php?idx=2031&type=pdf">Download</a></td></tr></table>"""


class T(unittest.TestCase):
    def test_parse_and_no_researcher_names(self):
        def get(u):
            if "page=1" not in u:
                return "<html></html>"
            return PROJ if "investment" in u else DOCS
        with tempfile.TemporaryDirectory() as d:
            m = L.run(get=get, out=d, wait=0, log=lambda *a: None)
            self.assertEqual(m["건수"]["수행 사업"], 1)
            p = list(csv.DictReader(open(os.path.join(d, "projects.csv"), encoding="utf-8-sig")))[0]
            self.assertEqual((p["시도"], p["시군구"], p["구분"], p["분야"]), ("경기도", "성남시", "타당성조사", "체육"))
            g = open(os.path.join(d, "guidelines.csv"), encoding="utf-8-sig").read()
            self.assertIn("객단가", g)
            self.assertNotIn("홍길동", g)


if __name__ == "__main__":
    unittest.main()
