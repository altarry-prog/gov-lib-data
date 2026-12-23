import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import web_boards as W  # noqa: E402

LIST = """<ul><li><a href="/citybuild/archives/68161?listPage=1">쌍문3동 구립도서관 신축 설계공모 심사결과 알림</a><span>등록일 : 2018-01-15</span></li>
<li><a href="/citybuild/archives/68182?listPage=1">흑석동 어린이집 신축 설계공모 심사결과</a> 2018.01.15</li></ul>"""
BODY = """<p>♦ 위치: 서울시 도봉구 우이천로 340</p><p>♦ 대지면적: 522m²</p><p>♦ 연면적: 600m²(±10%)</p>
<p>♦ 공모방식: 지명설계공모(6인)</p><p>♦ 설계용역비: 74.8백만원</p><p>심사위원 홍길동 대표자 김아무개</p>"""


class T(unittest.TestCase):
    def test_list_filter_fields_no_names_and_failure_continues(self):
        def get(url, timeout=40, tries=3):
            if url.endswith("robots.txt"):
                return "User-agent: *\nAllow: /\nDisallow: /blocked"
            if "bad.test" in url:
                raise OSError("connection reset")
            if "paged=1" in url:
                return LIST
            if "paged=" in url:
                return "<ul></ul>"
            return BODY
        with tempfile.TemporaryDirectory() as d:
            cat = os.path.join(d, "c.json")
            json.dump({"boards": [
                {"id": "bad", "org": "x", "name": "망 오류", "url": "https://bad.test/l?p={page}", "pages": 3, "item": "/a/\\d+"},
                {"id": "seoul", "org": "서울시", "name": "설계공모", "cells": ["B1-4"],
                 "url": "https://news.test/citybuild/archives/category/x?paged={page}", "pages": 5, "item": "/citybuild/archives/\\d+",
                 "filter": "도서관", "fields": {"위치": "위\\s*치", "대지면적": "대지\\s*면적", "연면적": "연\\s*면적", "설계용역비": "설계\\s*용역비", "심사위원": "심사위원"}}]}, open(cat, "w"))
            idx = W.run(get=get, log=lambda *a: None, delay=0, out=d, cat=cat, today="2026-12-02")
            self.assertEqual(idx["bad"]["상태"], "실패")
            self.assertEqual(idx["seoul"]["상태"], "완료")
            rows = list(csv.DictReader(open(os.path.join(d, "seoul", "list.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(rows), 1)
            r = rows[0]
            self.assertEqual(r["날짜"], "2018-01-15")
            self.assertTrue(r["주소"].endswith("/citybuild/archives/68161"))
            self.assertTrue(r["연면적"].startswith("600"))
            self.assertTrue(r["대지면적"].startswith("522"))
            self.assertNotIn("심사위원", r)
            body = open(os.path.join(d, "seoul", "list.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("홍길동", body)
            self.assertNotIn("김아무개", body)

    def test_robots_block(self):
        W.robots_ok.__defaults__[1].clear()
        def get(url, timeout=40, tries=3):
            return "User-agent: *\nDisallow: /" if url.endswith("robots.txt") else LIST
        rows, st = W.run_board({"url": "https://blk.test/x?paged={page}", "pages": 2, "item": "/citybuild/archives/\\d+"}, get=get, delay=0)
        self.assertEqual(rows, [])
        self.assertIn("robots", st["비고"])


class TKeep(unittest.TestCase):
    CAT = {"boards": [{"id": "b", "org": "x", "name": "알림", "url": "https://k.test/notice?currentPage={page}", "pages": 5, "item": "/notice/\\d+"}]}

    @staticmethod
    def page(*nos):
        return "<ul>" + "".join(f'<li><a href="/notice/{n}?currentPage=1&title=&notiType=">알림 글 {n}</a> 2026.12.01</li>' for n in nos) + "</ul>"

    def go(self, d, get):
        cat = os.path.join(d, "c.json")
        with open(cat, "w") as f:
            json.dump(self.CAT, f)
        idx = W.run(get=get, log=lambda *a: None, delay=0, out=d, cat=cat, today="2026-12-23")
        with open(os.path.join(d, "b", "list.csv"), encoding="utf-8-sig") as f:
            return idx["b"], list(csv.DictReader(f))

    def test_failure_keeps_previous_rows(self):
        def ok(url, timeout=40, tries=3):
            return "" if url.endswith("robots.txt") else self.page(1, 2, 3) if "currentPage=1" in url else "<ul></ul>"

        def dead(url, timeout=40, tries=3):
            raise OSError("timed out")

        def half(url, timeout=40, tries=3):
            if url.endswith("robots.txt"):
                return ""
            if "currentPage=1" in url:
                return self.page(4, 3)
            raise OSError("timed out")
        with tempfile.TemporaryDirectory() as d:
            st, rows = self.go(d, ok)
            self.assertEqual((st["상태"], len(rows)), ("완료", 3))
            st, rows = self.go(d, dead)                       # 1쪽부터 끊겨도 앞선 3줄은 그대로
            self.assertEqual((st["상태"], int(st["건수"]), len(rows)), ("일부", 3, 3))
            st, rows = self.go(d, half)                       # 새 글 하나 + 앞선 줄, 겹침 없음
            self.assertEqual([r["제목"][-1] for r in rows], ["4", "3", "1", "2"])

    def test_url_not_broken(self):
        r = W.parse_list(self.page(5787), {"item": "/notice/\\d+"}, "https://k.test/notice?currentPage=1")
        self.assertEqual(r[0]["주소"], "https://k.test/notice/5787?title=&notiType=")
        self.assertEqual(W.clean_url("https://k.test/notice/5787&title=¬iType="), "https://k.test/notice/5787?title=&notiType=")
        self.assertEqual(W.clean_url("https://k.test/best/1?libraryName=¤tPage=2"), "https://k.test/best/1?libraryName=")
        self.assertEqual(W.clean_url("https://k.test/archives/68161?listPage=1"), "https://k.test/archives/68161")


class TUA(unittest.TestCase):
    def test_user_agent_ascii(self):
        W.UA.encode("latin-1")
