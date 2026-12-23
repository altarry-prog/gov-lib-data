import csv, datetime as dt, json, os, sys, tempfile, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import nabo_reports as N  # noqa: E402

ITEMS = [{"subj": "공공도서관 지원사업 평가", "cdNm": "사회예산분석과", "pubDt": "2026-10-02", "text": "<p>도서관</p>", "count": 3, "detailUrl": "/ko/report/view.do?idx=1", "files": [{"name": "a.pdf", "url": "/f"}]},
         {"subj": "2027년도 예산안 총괄 분석", "cdNm": "홍길동", "pubDt": "2026.11.01", "text": "문화 분야 포함 비밀본문", "count": 3, "detailUrl": "https://www.nabo.go.kr/ko/report/view.do?idx=2"},
         {"subj": "국민연금 재정 전망", "cdNm": "추계세제분석실", "pubDt": "20250801", "text": "", "detailUrl": "/ko/report/view.do?idx=3"}]


def server(items, style="json", fail_page=None, calls=None):
    def get(u, timeout=0):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
        p, s = int(q["page"]), int(q["size"])
        if calls is not None:
            calls.append(p)
        if p == fail_page:
            raise OSError("timed out key=" + q["key"])
        part = items[(p - 1) * s:p * s]
        if style == "json":
            return json.dumps({"page": p, "size": s, "total": len(items), "list": part}, ensure_ascii=False).encode()
        x = "".join("<item>" + "".join(f"<{k}><![CDATA[{r[k]}]]></{k}>" for k in ("subj", "cdNm", "pubDt", "text", "detailUrl")) + "</item>" for r in part)
        return f"<?xml version='1.0' encoding='UTF-8'?><result><total>{len(items)}</total><items>{x}</items></result>".encode()
    return get


class T(unittest.TestCase):
    def go(self, d, get, **kw):
        return N.run(get=get, out=d, key=kw.pop("key", "SECRETKEY"), today=dt.date(2026, 12, 23), log=lambda *a: None, wait=(0, 0), **kw)

    def setUp(self):
        self.slept, N.time.sleep = N.time.sleep, lambda *a: None

    def tearDown(self):
        N.time.sleep = self.slept

    def rows(self, d):
        with open(os.path.join(d, "reports.csv"), encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_name_that_ends_like_a_dept_is_blank(self):
        """2026-12-23: '…실'로 끝나는 세 글자 사람 이름이 부서로 남았다. 새로 받은 줄도, 앞서 받은 줄도 비운다."""
        name = "홍길" + "실"
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "reports.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=N.COLS)
                w.writeheader()
                w.writerow({"제목": "옛 보고서", "게시일": "2008-01-01", "담당 부서": name, "문화": "", "주소": "https://www.nabo.go.kr/x?idx=9"})
            self.go(d, server([dict(ITEMS[1], cdNm=name), ITEMS[0], dict(ITEMS[2], cdNm="사업평가국")], "json"))
            got = {r["제목"]: r["담당 부서"] for r in self.rows(d)}
        self.assertEqual(got, {"옛 보고서": "", ITEMS[1]["subj"]: "", ITEMS[0]["subj"]: "사회예산분석과", ITEMS[2]["subj"]: "사업평가국"})

    def test_json_and_xml(self):
        for style in ("json", "xml"):
            with tempfile.TemporaryDirectory() as d:
                m = self.go(d, server(ITEMS, style), size=2)
                self.assertEqual((m["상태"], m["건수"], m["원천 전체"], m["문화(제목)"], m["문화(본문만)"]), ("성공", 3, 3, 1, 1), style)
                r = {x["주소"][-1]: x for x in self.rows(d)}
                self.assertEqual((r["1"]["담당 부서"], r["2"]["담당 부서"], r["2"]["게시일"], r["3"]["게시일"]), ("사회예산분석과", "", "2026-11-01", "2025-08-01"))
                allt = "".join(open(os.path.join(d, f), encoding="utf-8-sig").read() for f in os.listdir(d))
                for bad in ("홍길동", "비밀본문", "SECRETKEY"):
                    self.assertNotIn(bad, allt)

    def test_network_error_keeps_old_and_finishes(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(d, server(ITEMS), size=2)
            m = self.go(d, server(ITEMS, fail_page=2), size=2)
            self.assertEqual((m["상태"], m["건수"], m["앞서 받은 것 지킴"]), ("일부", 3, 1))
            self.assertNotIn("SECRETKEY", json.dumps(m))
            m = self.go(d, server(ITEMS, fail_page=1), size=2)
            self.assertEqual((m["상태"], m["건수"], len(self.rows(d))), ("일부", 3, 3))

    def test_key_waiting(self):
        for body in (b'{"code":"NOT_APPROVED","message":"x"}', b"<r><code>NOT_APPROVED</code></r>"):
            calls = []
            with tempfile.TemporaryDirectory() as d:
                m = self.go(d, lambda u, timeout=0: (calls.append(1), body)[1])
                self.assertEqual((m["상태"], len(calls)), ("승인 대기(NOT_APPROVED)", 1))
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(self.go(d, server(ITEMS), key="")["상태"].startswith("키 없음"))

    def test_server_ignoring_page_stops(self):
        calls = []

        def get(u, timeout=0):
            calls.append(1)
            return json.dumps({"list": ITEMS}).encode()     # total 도 없고 늘 같은 쪽
        with tempfile.TemporaryDirectory() as d:
            m = self.go(d, get)
            self.assertEqual((m["상태"], m["건수"], len(calls)), ("성공", 3, 2))

    def test_html_page_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.go(d, lambda u, timeout=0: b"<!DOCTYPE html><html></html>")["상태"], "실패")


if __name__ == "__main__":
    unittest.main()
