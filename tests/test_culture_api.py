import json, os, re, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import culture_api as ca


class T(unittest.TestCase):
    def test_failure_keeps_previous_data(self):
        job = {"id": "x", "name": "x", "kind": "facility", "key": "NOKEY", "src": "s"}
        with tempfile.TemporaryDirectory() as d:
            ca.save(job, {"상태": "성공", "rows": [{"facNm": "가", "ctprvnNm": "경기도", "signguNm": "부천시"}]}, root=d, today="2026-11-26")
            m = ca.save(job, {"상태": "실패", "rows": [], "비고": "HTTP Error 503"}, root=d, today="2026-12-01")
            self.assertIn("앞선 정리본 유지", m["상태"])
            meta = json.load(open(os.path.join(d, "x", "meta.json"), encoding="utf-8"))
            self.assertEqual(meta["건수"], 1)
            self.assertEqual(meta["마지막 실패"]["날짜"], "2026-12-01")
            self.assertIn("부천시", open(os.path.join(d, "x", "by_sigungu.csv"), encoding="utf-8-sig").read())

    def test_cdata_shell_removed(self):
        # 2027-01-02: 국고보조금 JSON 은 값마다 '<![CDATA[…]]>' 가 글자로 남아 금액이 숫자로 읽히지 않았다
        w = lambda v: f"<![CDATA[{v}]]>"
        page = {"response": {"body": {"items": [{"NM": w("가 사업\n둘째 줄"), "GOVSUBY": w("25000000"), "ETC": w(""), "EA": 3, "PLAIN": "a < b"},
                                                {"NM": w("나") + " " + w("다"), "GOVSUBY": w("0"), "ETC": None, "EA": 4, "PLAIN": ""}], "totalCount": 2}}}
        job = {"id": "x", "name": "x", "kind": "facility", "key": "K1", "src": "s", "url": ["https://a.example/x"]}
        with mock.patch.dict(os.environ, {"K1": "k"}), mock.patch.object(ca.time, "sleep"):
            r = ca.run_job(job, get=lambda u: json.dumps(page, ensure_ascii=False), log=lambda *a: None)
        self.assertEqual((r["상태"], len(r["rows"])), ("성공", 2))
        self.assertEqual(r["rows"][0], {"NM": "가 사업\n둘째 줄", "GOVSUBY": "25000000", "ETC": "", "EA": 3, "PLAIN": "a < b"})
        self.assertEqual(r["rows"][1]["NM"], "나 다")
        self.assertEqual(ca.real_rows([{"a": w(""), "b": w(" ")}]), [])   # 껍데기만 있는 줄은 빈 줄

    def test_gz_same_rows_same_file(self):
        # 2027-01-02: 압축 파일에 만든 시각이 들어가, 같은 표를 다시 받아도 저장소가 압축 파일만큼 커졌다
        job = {"id": "x", "name": "x", "kind": "facility", "key": "NOPE", "src": "s"}
        rows = [{"이름": f"t{i}", "글": "가" * 300} for i in range(20)]
        got = []
        with mock.patch.object(ca, "GZIP_BYTES", 2000), tempfile.TemporaryDirectory() as d:
            for now in (1_800_000_000, 1_900_000_000):
                with mock.patch("time.time", return_value=now):
                    ca.save(job, {"상태": "성공", "rows": rows}, root=d, today="2027-01-02")
                got.append(open(os.path.join(d, "x", "list.csv.gz"), "rb").read())
            self.assertEqual(len(ca.load_rows(os.path.join(d, "x"))), 20)
        self.assertEqual(got[0], got[1])

    def test_wide_rows_compressed_by_size(self):
        # 2026-12-03: 줄 수는 적어도 칸이 길어 100MB 를 넘던 kcisa-580 — 크기로 재서 압축한다
        import gzip, tempfile, os
        job = {"id": "kcisa-x", "name": "x", "kind": "facility", "key": "NOPE", "src": "s", "url": ["u"]}
        old = ca.GZIP_BYTES
        ca.GZIP_BYTES = 2000
        try:
            with tempfile.TemporaryDirectory() as d:
                rows = [{"title": f"t{i}", "description": "가" * 300, "ctprvnNm": "경기도", "signguNm": "부천시"} for i in range(20)]
                ca.save(job, {"상태": "성공", "rows": rows}, root=d, today="2026-12-03")
                out = os.path.join(d, "kcisa-x")
                self.assertTrue(os.path.exists(os.path.join(out, "list.csv.gz")))
                self.assertFalse(os.path.exists(os.path.join(out, "list.csv")))
                with gzip.open(os.path.join(out, "list.csv.gz"), "rt", encoding="utf-8-sig") as f:
                    self.assertEqual(len(f.read().splitlines()), 21)
                ca.save(job, {"상태": "성공", "rows": rows[:1]}, root=d, today="2026-12-04")
                self.assertTrue(os.path.exists(os.path.join(out, "list.csv")))
                self.assertFalse(os.path.exists(os.path.join(out, "list.csv.gz")))
        finally:
            ca.GZIP_BYTES = old

    def test_find_items_and_region(self):
        obj = {"response": {"body": {"totalCount": 2, "items": {"item": [
            {"facNm": "가도서관", "ROAD_NM_ADDR": "경기도 부천시 원미구 길주로 1", "TELNO": "032-000"},
            {"facNm": "나도서관", "ctprvnNm": "서울특별시", "signguNm": "구로구", "latitude": "37"}]}}}}
        items = ca.find_items(obj)
        self.assertEqual(len(items), 2)
        self.assertEqual(ca.region_of(items[0]), ("경기도", "부천시"))
        self.assertEqual(ca.region_of(items[1]), ("서울특별시", "구로구"))
        self.assertEqual(ca.total_count(obj), 2)

    def test_region_chongram_and_sports(self):
        self.assertEqual(ca.region_of({"instAddr": "경기도 용인시 수지구 성복1로 6 성복도서관", "sggCd": "41460"}), ("경기도", "용인시"))
        self.assertEqual(ca.region_of({"addr_ctpv_nm": "경기도", "fcob_nm": "간이운동장",
                                       "faci_road_addr": "경기도 화성시 동탄구 동탄대로 153"}), ("경기도", "화성시"))

    def test_bookstores_counts_only_and_region(self):
        jobs = {j["id"]: j for j in ca.JOBS}
        self.assertEqual(jobs["indie-bookstores"]["kind"], "business")
        self.assertEqual(jobs["used-bookstores"]["kind"], "business")
        self.assertEqual(ca.region_of({"ADDRESS": "경기도 부천시 원미구 길주로 1"}), ("경기도", "부천시"))
        self.assertEqual(ca.region_of({"ADDRESS": "(14709) 경기도 부천시 원미구 길주로 1"}), ("경기도", "부천시"))
        r = ca.clean_row({"FCLTY_NM": "a", "FCLTY_LA": "37.5", "FCLTY_LO": "127.0", "COORDINATES": "37,127"})
        self.assertEqual(set(r), {"FCLTY_NM"})

    def test_clean_drops_geo_and_lot(self):
        r = ca.clean_row({"RDFS_label": "a", "GEO_location": "http://x/loc", "faci_lot": "127.1"})
        self.assertEqual(set(r), {"RDFS_label"})

    def test_clean_drops_phone_coords(self):
        r = ca.clean_row({"이름": "홍길동", "인명": "김", "좌석정보_이름": "A1", "시설 이름": "도서관", "내용": "독주회"})
        self.assertNotIn("이름", r); self.assertNotIn("인명", r)
        self.assertIn("좌석정보_이름", r); self.assertIn("시설 이름", r); self.assertIn("내용", r)
        r = ca.clean_row({"facNm": "a", "TELNO": "1", "latitude": "2", "lon": "3", "rprsvNm": "홍", "addr": "x"})
        self.assertEqual(set(r), {"facNm", "addr"})

    def test_business_saves_counts_only_and_no_key(self):
        job = {"id": "license-x", "name": "x", "kind": "business", "key": "ZZ_KEY", "src": "s"}
        os.environ["ZZ_KEY"] = "SECRETKEY"
        pages = [json.dumps({"response": {"body": {"totalCount": 3, "items": {"item": [
            {"BPLC_NM": "업소1", "ROAD_NM_ADDR": "경기도 부천시 a"}, {"BPLC_NM": "업소2", "ROAD_NM_ADDR": "경기도 부천시 b"},
            {"BPLC_NM": "업소3", "LOTNO_ADDR": "서울특별시 구로구 c"}]}}}})]
        job["url"] = "https://example/info"
        res = ca.run_job(job, get=lambda u: pages[0], max_pages=2)
        with tempfile.TemporaryDirectory() as d:
            meta = ca.save(job, res, root=d, today="2026-11-26")
            self.assertEqual(meta["건수"], 3)
            self.assertFalse(os.path.exists(os.path.join(d, "license-x", "list.csv")))
            txt = open(os.path.join(d, "license-x", "by_sigungu.csv"), encoding="utf-8-sig").read()
            self.assertIn("부천시,2", txt)
            self.assertNotIn("SECRETKEY", json.dumps(meta, ensure_ascii=False))

    def test_error_redacts_key(self):
        os.environ["ZZ_KEY"] = "SECRETKEY"
        job = {"id": "x", "name": "x", "kind": "facility", "key": "ZZ_KEY", "src": "s", "url": "https://e/x"}
        res = ca.run_job(job, get=lambda u: "<html>bad SECRETKEY</html>", max_pages=1)
        self.assertNotIn("SECRETKEY", res["비고"])

    def test_xml_items(self):
        x = "<dbs><db><mt10id>1</mt10id><fcltynm>A</fcltynm><sidonm>경기</sidonm><gugunnm>부천시</gugunnm></db></dbs>"
        self.assertEqual(ca.xml_items(x)[0]["fcltynm"], "A")

    def test_check_merges_other_jobs_across_days(self):
        import tempfile as _t
        with _t.TemporaryDirectory() as d:
            chk = os.path.join(d, "_check", "culture_api.json")
            os.makedirs(os.path.dirname(chk))
            json.dump({"수집일": "2026-12-01", "결과": {"a": "성공 1건", "b": "실패 0건", "gone": "성공 2건"}}, open(chk, "w"))
            m = ca.write_check(chk, {"b": "성공 3건"}, "2026-12-03", {"a", "b"})
            self.assertEqual(m, {"a": "성공 1건", "b": "성공 3건"})
            self.assertEqual(json.load(open(chk))["결과"], m)


class DropCoords3(unittest.TestCase):
    def test_more_coordinate_columns(self):
        # 2026-12-07 저녁 점검: 이름이 다른 좌표 칸과, 원천이 칸을 밀어 넣어 좌표가 들어온 홈페이지 칸
        r = ca.clean_row({"TTL": "a", "adresLa": "35.17", "adresLo": "129.1", "lttd": "35.1", "LGTD": "129.1", "logitude": "128.1", "gpsX": "126.9", "gpsY": "37.5",
                          "XCNTS": "37.5", "YDNTS": "127.0", "delegatee": "홍길동", "hompage": "35.12345", "majorContents": "126.12345", "homepage": "http://a.kr"})
        self.assertEqual(r, {"TTL": "a", "hompage": "", "majorContents": "", "homepage": "http://a.kr"})


class DropPersonNames2(unittest.TestCase):
    def test_representative_teacher_and_coord_value(self):
        # 2026-12-07 점검: 대표자(RPRSNTV_NM)·기관장·강사·직원 이름과 nttCn 칸의 좌표가 공개 저장소에 남음
        import culture_api as ca
        r = ca.clean_row({"BSSH_NM": "가상사", "RPRSNTV_NM": "홍길동", "REPRSNTV_NM": "홍", "rprsntvNm": "홍", "reprsntcoach": "홍", "ins_head_officer": "홍",
                          "ins_officer": "홍", "teacherNm": "홍", "staffnm": "홍", "nttCn1": "홍", "nttCn": "128.566268477565,35.22235", "nttCn6": "127.044707894",
                          "nttCn2": "서울특별시", "ratio": "35.12345"})
        self.assertEqual(r, {"BSSH_NM": "가상사", "nttCn": "", "nttCn6": "", "nttCn2": "서울특별시", "ratio": "35.12345"})


if __name__ == "__main__":
    unittest.main()


class TPartial(unittest.TestCase):
    def test_partial_marked(self):
        os.environ["ZZ_KEY"] = "K"
        calls = {"n": 0}
        page = json.dumps({"items": [{"a": i, "ROAD_NM_ADDR": "경기도 부천시"} for i in range(2)]})

        def get(u):
            calls["n"] += 1
            if calls["n"] > 1:
                raise OSError("timed out")
            return page
        job = {"id": "x", "name": "x", "kind": "business", "key": "ZZ_KEY", "src": "s", "url": "https://e/x",
               "page": ("pageNo", "numOfRows", 2)}
        self.assertEqual(ca.run_job(job, get=get, max_pages=5)["상태"], "일부")


class TPagesAndLabels(unittest.TestCase):
    def setUp(self):
        os.environ["ZZ_KEY"] = "SECRETKEY123"
        self._sleep = ca.time.sleep
        ca.time.sleep = lambda s: None

    def tearDown(self):
        ca.time.sleep = self._sleep

    def job(self, **kw):
        j = {"id": "x", "name": "x", "kind": "facility", "key": "ZZ_KEY", "src": "s", "url": "https://e/x",
             "page": ("pageNo", "numOfRows", 2)}
        j.update(kw)
        return j

    def test_page_cap_without_total_is_partial(self):
        def get(u):
            n = int(u.split("pageNo=")[1].split("&")[0])
            return json.dumps({"items": [{"a": n * 10 + 1}, {"a": n * 10 + 2}]})
        res = ca.run_job(self.job(), get=get, max_pages=3)
        self.assertEqual(res["상태"], "일부")
        self.assertIn("페이지 한도 3쪽", res["비고"])
        self.assertEqual(len(res["rows"]), 6)

    def test_page_cap_with_total_is_partial(self):
        def get(u):
            n = int(u.split("pageNo=")[1].split("&")[0])
            return json.dumps({"totalCount": 100, "items": [{"a": n * 10 + 1}, {"a": n * 10 + 2}]})
        res = ca.run_job(self.job(max_pages=2), get=get)
        self.assertEqual(res["상태"], "일부")
        self.assertIn("4/100건", res["비고"])
        self.assertEqual(res["전체건수"], 100)

    def test_repeated_page_stops(self):
        full = json.dumps({"items": [{"a": 1}, {"a": 2}]})
        res = ca.run_job(self.job(max_pages=50), get=lambda u: full)
        self.assertEqual(len(res["rows"]), 2)
        self.assertIn("같은 쪽 반복", res["비고"])

    def test_grow_cap_with_total(self):
        def get(u):
            n = int(u.split("pageNo=")[1].split("&")[0])
            return json.dumps({"totalCount": 10, "items": [{"a": n * 10 + 1}, {"a": n * 10 + 2}]})
        res = ca.run_job(self.job(max_pages=2, grow=True), get=get)
        self.assertEqual(res["상태"], "성공")
        self.assertEqual(len(res["rows"]), 10)

    def test_deadline_keeps_partial(self):
        def get(u):
            n = int(u.split("pageNo=")[1].split("&")[0])
            return json.dumps({"totalCount": 100, "items": [{"a": n * 10 + 1}, {"a": n * 10 + 2}]})
        res = ca.run_job(self.job(max_pages=50, deadline=1), get=get)   # 이미 지난 시각: 첫 쪽만 받고 멈춤
        self.assertEqual(res["상태"], "일부")
        self.assertEqual(len(res["rows"]), 2)
        self.assertIn("시간 한도", res["비고"])

    def test_complete_with_total_is_success(self):
        pages = {1: [{"a": 1}, {"a": 2}], 2: [{"a": 3}]}

        def get(u):
            n = int(re.search(r"pageNo=(\d+)", u).group(1))
            return json.dumps({"totalCount": 3, "items": pages.get(n, [])})
        res = ca.run_job(self.job(), get=get)
        self.assertEqual(res["상태"], "성공")
        self.assertEqual(len(res["rows"]), 3)

    def test_earlier_url_failure_does_not_mark_partial(self):
        def get(u):
            if u.startswith("https://bad/"):
                raise OSError("HTTP Error 404 key=SECRETKEY123")
            first = "pageNo=1&" in u or u.endswith("pageNo=1")
            return json.dumps({"items": [{"a": 1}] if first else []})
        res = ca.run_job(self.job(url=["https://bad/x", "https://good/x"]), get=get)
        self.assertEqual(res["상태"], "성공")
        self.assertEqual(res["비고"], "")
        self.assertEqual(len(res["시도"]), 1)
        self.assertNotIn("SECRETKEY123", json.dumps(res, ensure_ascii=False))

    def test_year_fallback_is_success_with_year_note(self):
        def get(u):
            yr = re.search(r"pblshYr=(\d+)", u).group(1)
            if yr == str(ca.TODAY.year) or "pageNo=1&" not in u:
                return json.dumps({"items": []})
            return json.dumps({"items": [{"a": 1}]})
        res = ca.run_job(self.job(year_param="pblshYr"), get=get)
        self.assertEqual(res["상태"], "성공")
        self.assertIn(f"pblshYr={ca.TODAY.year - 1}", res["비고"])

    def test_cli_cap_only_lowers(self):
        full = json.dumps({"items": [{"a": 1}, {"a": 2}]})
        calls = []
        ca.run_job(self.job(max_pages=2), get=lambda u: calls.append(u) or full, max_pages=50)
        self.assertEqual(len(calls), 2)

    def test_all_failed_keeps_reasons_redacted(self):
        def get(u):
            raise OSError("timed out SECRETKEY123")
        res = ca.run_job(self.job(), get=get)
        self.assertEqual(res["상태"], "실패")
        self.assertIn("1쪽에서 끊김", res["비고"])
        self.assertNotIn("SECRETKEY123", res["비고"])


class TScrub(unittest.TestCase):
    def test_scrub_contacts_in_text(self):
        import culture_api as ca
        row = {"설명": "문의: hong123@naver.com / 010-1234-5678, 02-123-4567, 대표 1588-1234", "기간": "1990-2000 2026-12-01", "이름": "국립극장"}
        out = ca.clean_row(row)
        self.assertNotIn("naver.com", out["설명"])
        self.assertNotIn("1234-5678", out["설명"])
        self.assertNotIn("123-4567", out["설명"])
        self.assertNotIn("1588-1234", out["설명"])
        self.assertEqual(out["기간"], "1990-2000 2026-12-01")


    def test_scrub_country_code_and_toll_free(self):
        import culture_api as ca
        for v in ("+82-41-000-0000", "+82-2-0000-0000", "+82-2- 0000-0000", "+82 2 0000 0000", "+82-(0)31-000-0000", "82-2-000-0000", "82)31-000-0000",
                  "+82.10.0000.0000", "+82-000-0000", "080-000-0000", "080) 000-0000",
                  "+ 82 51-000-0000", "+ 82-0000-0000", "+ 822-000-0000", "+82-2\u20120000\u20120000", "+82-2-0000 \u2013 0000", "+82-2-0000&ndash;0000"):
            self.assertEqual(ca.scrub(f"문의 {v} 까지"), "문의 [전화 지움] 까지", v)
        for v in ("080-2026-0001", "1982-2000 2026-12-01", "총 82-3 권 1234-5678", "182-2-000-0000", "+82 (한국)", "82,000,1234원", "+82-2-1330 (한국어)", "점수 + 82 2026년"):
            self.assertEqual(ca.scrub(f"글 {v} 끝"), f"글 {v} 끝", v)

    def test_scrub_account(self):
        """2026-12-31: 강좌 안내 글 속 강사 개인 계좌와 예금주 이름(번호와 이름은 지어낸 것)"""
        for v, w in (("(농협 111-2222-3333-44 홍길동)", "(농협 [계좌 지움] [이름 지움])"),
                     ("(입금계좌 : 우리은행 홍길동 1111-222-333333)", "(입금계좌 : 우리은행 [이름 지움] [계좌 지움])"),
                     ("입금계좌:홍길동 농협(111-22-333***)추후", "입금계좌:[이름 지움] 농협([계좌 지움])추후"),
                     ("동일(홍길동담당자: 농협 111-22-333333)", "동일([이름 지움]담당자: 농협 [계좌 지움])"),
                     ("하나은행 111-222222-33333(시민사랑협의회)", "하나은행 [계좌 지움](시민사랑협의회)")):
            self.assertEqual(ca.scrub(v), w)
        for v in ("우리은행 2026-01-02 - 2026-03-04 접수", "과제 111-2222-3333-44", "농협 3-4층 12-3-4567"):
            self.assertEqual(ca.scrub(v), v)
        self.assertEqual(ca.scrub("농협 055-222-3333 문의"), "농협 [전화 지움] 문의")

    def test_scrub_spaced_dash(self):
        """2026-12-29: 줄표 앞뒤를 띄운 국내 전화(코리아넷 행사 정보에 남은 꼴)"""
        import culture_api as ca
        for v in ("02) 0000 \u2013 0000", "02) 0000 - 0000", "032 - 000 - 0000", "(02) 000\u20130000", "010 \u2014 0000 \u2014 0000", "02-0000&ndash;0000"):
            self.assertEqual(ca.scrub(f"Tel: {v} 끝"), "Tel: [전화 지움] 끝", v)
        for v in ("0.02 1990 \u2013 2000", "02 1990 \u2013 2000", "2026-02-01 - 2026-03-01", "2026.02.10 \u2013 2026.03.01", "102 - 000 - 0000", "10:02 000 \u2013 00"):
            self.assertEqual(ca.scrub(f"글 {v} 끝"), f"글 {v} 끝", v)


class TScrubGz(unittest.TestCase):
    def test_scrub_public_gz_drops_owner_col(self):
        import gzip, csv, tempfile, os, subprocess, sys
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "latest.csv.gz")
            with gzip.open(p, "wt", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows([["명칭", "소유자 (보유자)", "비고"], ["가", "홍길동", "문의 010-1111-2222"]])
            root = os.path.join(os.path.dirname(__file__), "..")
            subprocess.run([sys.executable, os.path.join(root, "tools", "scrub_public.py"), d], check=True, capture_output=True)
            with gzip.open(p, "rt", encoding="utf-8-sig") as f:
                t = f.read()
            self.assertNotIn("홍길동", t)
            self.assertNotIn("1111-2222", t)
            self.assertIn("명칭", t)


class DropBareLaLo(unittest.TestCase):
    def test_geometry_text_is_coordinate(self):
        self.assertEqual([ca.keep_col(c) for c in ("GEOM", "the_geom", "WKT", "geometry", "geometry_type", "종류")], [False] * 4 + [True] * 2)

    def test_bare_la_lo_are_coordinates(self):
        # 2026-12-02 점검: 세종 보물 현황(15098414)·교육시설(15098473)에 좌표 칸 'la'·'lo' 가 남았음
        import culture_api as ca
        for c in ("la", "lo", "LA", "Lo"):
            self.assertTrue(ca.DROP.search(c), c)
        for c in ("addr", "dc", "trsureNm", "ercEra", "fcltyNm", "local", "class"):
            self.assertFalse(ca.DROP.search(c), c)


class DropFounderName(unittest.TestCase):
    def test_founder_name_dropped(self):
        # 2026-12-06 점검: 경기데이터드림 작은도서관(TBGGIBLLBR) 설립자 이름 INSTLEDR_NM 이 공개 저장소에 남음
        import culture_api as ca
        r = ca.clean_row({"LIBRRY_NM": "작은도서관", "INSTLEDR_NM": "홍길동", "OPERT_INST_NM": "지자체", "설립자": "김"})
        self.assertEqual(set(r), {"LIBRRY_NM", "OPERT_INST_NM"})
        for c in ("LIBRRY_NM", "OPERT_METH", "READROOM_OPEN_TM_INFO", "DMSTC_BOOK_DATA_CNT", "FACLT_NM"):
            self.assertFalse(ca.DROP.search(c), c)


class TSkipPages(unittest.TestCase):
    def setUp(self):
        os.environ["ZZ_KEY"] = "SECRETKEY123"
        self._sleep = ca.time.sleep
        ca.time.sleep = lambda s: None

    def tearDown(self):
        ca.time.sleep = self._sleep

    def job(self, **kw):
        j = {"id": "x", "name": "x", "kind": "facility", "key": "ZZ_KEY", "src": "s", "url": "https://e/x",
             "page": ("pageNo", "numOfRows", 2)}
        j.update(kw)
        return j

    def test_skip_one_bad_page_and_continue(self):
        # 2026-12-11: 망 오류가 나도 끝까지 간다 — 늘 끊기는 한 쪽만 건너뛴다
        def get(u):
            n = int(re.search(r"pageNo=(\d+)", u).group(1))
            if n == 2:
                raise OSError("The read operation timed out SECRETKEY123")
            return json.dumps({"totalCount": 8, "items": [{"a": n * 10 + 1}, {"a": n * 10 + 2}] if n <= 4 else []})
        res = ca.run_job(self.job(skip_pages=True), get=get)
        self.assertEqual(res["상태"], "일부")
        self.assertEqual(len(res["rows"]), 6)
        self.assertIn("건너뛴 쪽 2", res["비고"])
        self.assertNotIn("SECRETKEY123", json.dumps(res, ensure_ascii=False))

    def test_three_bad_pages_in_a_row_stop(self):
        def get(u):
            n = int(re.search(r"pageNo=(\d+)", u).group(1))
            if n >= 2:
                raise OSError("timed out")
            return json.dumps({"totalCount": 100, "items": [{"a": 1}, {"a": 2}]})
        res = ca.run_job(self.job(skip_pages=True, max_pages=50), get=get)
        self.assertEqual(res["상태"], "일부")
        self.assertEqual(len(res["rows"]), 2)
        self.assertIn("4쪽에서 끊김", res["비고"])

    def test_without_flag_stops_at_first_bad_page(self):
        def get(u):
            n = int(re.search(r"pageNo=(\d+)", u).group(1))
            if n == 2:
                raise OSError("timed out")
            return json.dumps({"totalCount": 8, "items": [{"a": 1}, {"a": 2}]})
        res = ca.run_job(self.job(), get=get)
        self.assertIn("2쪽에서 끊김", res["비고"])

    def test_main_sets_deadline_from_budget(self):
        seen = {}
        def fake(job, max_pages=None, log=print, get=None):
            seen['dl'] = job.get('deadline')
            seen['get'] = get
            return {"상태": "키 없음", "키": job["key"]}
        orig = ca.run_job
        ca.run_job = fake
        try:
            with tempfile.TemporaryDirectory() as d, mock.patch.object(ca, "ROOT", d), \
                    mock.patch.dict(os.environ, {"JOB_BUDGET_MIN": "35"}):
                ca.main(["run", "--only", "mcst-press"])
        finally:
            ca.run_job = orig
        self.assertIsNotNone(seen.get('dl'))
        self.assertGreater(seen['dl'], time.time() + 30 * 60)
        self.assertIs(seen['get'], ca.press_get)   # 느린 원천은 기다림을 늘려 가며 묻는다
        self.assertNotIn("deadline", [j for j in ca.JOBS if j["id"] == "mcst-press"][0])

    def test_mcst_press_has_flag(self):
        self.assertTrue([j for j in ca.JOBS if j["id"] == "mcst-press"][0].get("skip_pages"))
