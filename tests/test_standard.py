import gzip, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import standard as st  # noqa: E402


class TestStandard(unittest.TestCase):
    def test_fetch_and_write_drops_phone_coords(self):
        rows = [{"lbrryNm": "가도서관", "ctprvnNm": "경기도", "signguNm": "부천시", "phoneNumber": "032-000", "latitude": "37.5",
                 "longitude": "126.7", "rdnmadr": "경기도 부천시 길주로 1"}] * 3
        def get(url):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": rows, "totalCount": "3"}}}
        res = st.fetch("tn_x", "KEY", get=get)
        self.assertEqual((res["status"], len(res["rows"])), ("성공", 3))
        with tempfile.TemporaryDirectory() as d:
            m = st.write({"slug": "lbrry", "name": "도서관", "pk": "1", "src": "s", "tn": "tn_x"}, res, d, "2026-11-29")
            txt = gzip.open(os.path.join(d, "lbrry", "latest.csv.gz"), "rt", encoding="utf-8-sig").read()
            self.assertNotIn("032-000", txt); self.assertNotIn("37.5", txt)
            self.assertIn("phoneNumber", m["버린칸"])
            self.assertEqual(m["시군구수"], 1)

    def test_error_header(self):
        res = st.fetch("tn_x", "K", get=lambda u: {"response": {"header": {"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED"}}})
        self.assertEqual(res["status"], "실패")
        self.assertIn("30", res["note"])

    def test_catalog(self):
        sets = json.load(open(st.CAT, encoding="utf-8"))["sets"]
        self.assertTrue(all((not s["tn"] or s["tn"].startswith("tn_pubr_")) and s["repo"] and s["pk"].isdigit() for s in sets))   # tn 은 키 없는 다운로드가 실패할 때만 씀(새로 넣은 것은 비워 둠)
        self.assertEqual(len({s["slug"] for s in sets}), len(sets))


if __name__ == "__main__":
    unittest.main()


class TPersonal(unittest.TestCase):
    def test_person_name_columns_dropped(self):
        import culture_api as c
        r = c.clean_row({"INSTRCTR_NM": "홍길동", "LCTRE_NM": "강좌", "INSTT_NM": "기관", "WRITER": "김", "CHRGR_NM": "이"})
        self.assertEqual(set(r), {"LCTRE_NM", "INSTT_NM"})

    def test_region_from_edu_addr_and_inst(self):
        import culture_api as c
        self.assertEqual(c.region_of({"EDC_RDNMADR": "경상남도 창원시 마산합포구 용마산길 12"}), ("경상남도", "창원시"))
        self.assertEqual(c.region_of({"INSTT_NM": "전남광주통합특별시 화순군"}), ("전남광주통합특별시", "화순군"))


class TKeepFull(unittest.TestCase):
    """받다가 끊긴 짧은 표가 앞서 받은 온전한 표를 덮지 않는다."""
    def go(self, d, n, status):
        s = json.load(open(st.CAT, encoding="utf-8"))["sets"][0]
        rows = [{"FCLTY_NM": f"곳{i}", "CTPRVN_NM": "경기도", "SIGNGU_NM": "부천시"} for i in range(n)]
        old, key = st.fetch_file, os.environ.pop("DATA_GO_KR_KEY", None)
        st.fetch_file = lambda pk, log=print: {"rows": rows, "total": 5, "note": "" if status == "성공" else "2쪽에서 끊김", "status": status,
                                               "how": st.FILE_BASE}
        try:
            got = st.run(d, s["slug"], log=lambda *a: None)[s["slug"]]
        finally:
            st.fetch_file = old
            if key is not None:
                os.environ["DATA_GO_KR_KEY"] = key
        return got, json.load(open(os.path.join(d, s["slug"], "meta.json"), encoding="utf-8"))["건수"]

    def test_partial_keeps_longer_table(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(d, 5, "성공")
            got, n = self.go(d, 2, "일부")
            self.assertEqual((got["상태"], n), ("실패", 5))
            self.assertIn("5줄을 그대로 둠", got["비고"])

    def test_partial_written_when_nothing_better(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.go(d, 2, "일부")[1], 2)      # 처음 받는 자료는 일부라도 남긴다
            self.assertEqual(self.go(d, 3, "일부")[1], 3)      # 앞보다 길면 바꾼다

    def test_full_but_shorter_replaces(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(d, 5, "성공")
            self.assertEqual(self.go(d, 4, "성공")[1], 4)      # 원천이 정말 줄었으면 따른다
