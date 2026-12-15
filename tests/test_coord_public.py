"""공공시설만 좌표를 남기는 규칙(2026-12-15 사용자 결정) 시험."""
import csv, gzip, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import culture_api as ca  # noqa: E402
import standard as st  # noqa: E402


LIB_RULE = {"칸": "LBRRY_SE", "공공": "^(공공|어린이|장애인)도서관$", "작은": "^작은도서관$", "운영칸": "OPER_INSTITUTION_NM"}


def lib(se, oper, name="가도서관"):
    return {"LBRRY_NM": name, "LBRRY_SE": se, "OPER_INSTITUTION_NM": oper, "CTPRVN_NM": "경기도", "SIGNGU_NM": "부천시",
            "LATITUDE": "37.5031", "LONGITUDE": "126.7660", "PHONE_NUMBER": "032-000-0000", "LON_CO": "5"}


class TestCoordPublic(unittest.TestCase):
    def test_default_still_drops_coords(self):
        r = ca.clean_row(lib("공공도서관", "경기도 부천시"))
        self.assertNotIn("LATITUDE", r)
        self.assertNotIn("LONGITUDE", r)
        self.assertNotIn("PHONE_NUMBER", r)
        self.assertEqual(r["LON_CO"], "5")

    def test_public_row_keeps_coords_but_never_phone(self):
        r = ca.clean_row(lib("공공도서관", "경기도 부천시"), coord=True)
        self.assertEqual((r["LATITUDE"], r["LONGITUDE"]), ("37.5031", "126.7660"))
        self.assertNotIn("PHONE_NUMBER", r)
        # 좌표처럼 보여도 연락처·사람 이름 칸이면 뺀다
        r = ca.clean_row({"x_tel_lat": "37.5", "대표자_위도": "37.5", "mapx": "126.7"}, coord=True)
        self.assertEqual(r, {"mapx": "126.7"})

    def test_library_rule(self):
        self.assertTrue(ca.coord_ok(lib("공공도서관", ""), LIB_RULE))
        self.assertTrue(ca.coord_ok(lib("어린이도서관", ""), LIB_RULE))
        self.assertTrue(ca.coord_ok(lib("작은도서관", "경기도 부천시청"), LIB_RULE))
        self.assertTrue(ca.coord_ok(lib("작은도서관", "인천광역시 부평구 산곡4동행정복지센터"), LIB_RULE))
        self.assertTrue(ca.coord_ok(lib("작은도서관", "서울특별시 중구청(문화정책과)"), LIB_RULE))
        for oper in ("", "홍길동", "OO아파트 입주자대표회의", "OO관리사무소", "빛과진리교회", "OO지역아동센터", "라온누리도서관", "행복한도시"):
            self.assertFalse(ca.coord_ok(lib("작은도서관", oper), LIB_RULE), oper)
        self.assertFalse(ca.coord_ok(lib("전문도서관", "경기도 부천시"), LIB_RULE))
        self.assertFalse(ca.coord_ok(lib("", "경기도 부천시"), LIB_RULE))

    def test_private_mark_and_all(self):
        rule = {"칸": "FCLTY_TYPE", "공공": "^(국립|공립)$"}
        self.assertTrue(ca.coord_ok({"FCLTY_TYPE": "공립"}, rule))
        self.assertFalse(ca.coord_ok({"FCLTY_TYPE": "사립"}, rule))
        self.assertFalse(ca.coord_ok({"FCLTY_TYPE": "대학"}, rule))
        self.assertFalse(ca.coord_ok({"RCRFRST_TYPE": "사유림"}, {"칸": "RCRFRST_TYPE", "공공": "림$"}))
        self.assertTrue(ca.coord_ok({}, "전부"))
        self.assertFalse(ca.coord_ok({"FCLTY_TYPE": "공립"}, None))

    def test_catalog_rules_load(self):
        cat = json.load(open(ca.COORD_RULES, encoding="utf-8"))
        self.assertEqual(cat["culture_api"]["sports-facilities"]["칸"], "faci_gb_nm")
        self.assertEqual(ca.coord_rule("standard", "lbrry")["운영칸"], "OPER_INSTITUTION_NM")
        self.assertIsNone(ca.coord_rule("standard", "academy"))      # 학원·업소 같은 자료는 좌표 없음
        self.assertIsNone(ca.coord_rule("culture_api", "license-karaoke"))
        job_ids = {j["id"] for j in ca.JOBS}
        self.assertTrue(set(cat["culture_api"]) <= job_ids)
        slugs = {s["slug"] for s in json.load(open(st.CAT, encoding="utf-8"))["sets"]}
        self.assertTrue(set(cat["standard"]) <= slugs)
        for sec in ("culture_api", "standard", "file_bulk"):
            for k, rule in cat[sec].items():
                self.assertTrue(rule == "전부" or ("칸" in rule and ("공공" in rule or "작은" in rule)), k)

    def test_nlon_columns_are_not_coords(self):
        r = ca.clean_row({"NLON_libraryType": "공공도서관", "NLON_openingYear": "1999", "GEO_lat": "37.5", "GEO_long": "126.7"})
        self.assertEqual(r, {"NLON_libraryType": "공공도서관", "NLON_openingYear": "1999"})

    def test_standard_write_keeps_public_coords_only(self):
        rows = [lib("공공도서관", "경기도 부천시", "공공관"), lib("작은도서관", "경기도 부천시청", "공립작은관"),
                lib("작은도서관", "OO아파트 입주자대표회의", "아파트작은관")]
        res = {"rows": rows, "total": 3, "note": "", "status": "성공"}
        with tempfile.TemporaryDirectory() as d:
            m = st.write({"slug": "lbrry", "name": "도서관", "pk": "1", "src": "s", "tn": ""}, res, d, "2026-12-15")
            got = {r["LBRRY_NM"]: r for r in csv.DictReader(gzip.open(os.path.join(d, "lbrry", "latest.csv.gz"), "rt", encoding="utf-8-sig"))}
        self.assertEqual(m["좌표 남긴 줄"], 2)
        self.assertEqual(got["공공관"]["LATITUDE"], "37.5031")
        self.assertEqual(got["공립작은관"]["LONGITUDE"], "126.7660")
        self.assertEqual((got["아파트작은관"]["LATITUDE"], got["아파트작은관"]["LONGITUDE"]), ("", ""))
        self.assertNotIn("PHONE_NUMBER", m["남긴칸"])

    def test_save_facility_uses_rule(self):
        job = {"id": "sports-facilities", "name": "공공체육시설", "kind": "facility", "key": "X", "src": "s"}
        rows = [{"faci_nm": "가체육관", "faci_gb_nm": "공공", "addr_ctpv_nm": "경기도", "addr_cpb_nm": "부천시",
                 "faci_lat": "37.5", "faci_lot": "126.7", "faci_mng_user_telno": "032-1"},
                {"faci_nm": "나체육관", "faci_gb_nm": "민간", "addr_ctpv_nm": "경기도", "addr_cpb_nm": "부천시",
                 "faci_lat": "37.6", "faci_lot": "126.8"}]
        with tempfile.TemporaryDirectory() as d:
            m = ca.save(job, {"상태": "성공", "rows": rows}, root=d, today="2026-12-15")
            got = {r["faci_nm"]: r for r in csv.DictReader(open(os.path.join(d, "sports-facilities", "list.csv"), encoding="utf-8-sig"))}
        self.assertEqual(m["좌표 남긴 줄"], 1)
        self.assertEqual((got["가체육관"]["faci_lat"], got["가체육관"]["faci_lot"]), ("37.5", "126.7"))
        self.assertEqual(got["나체육관"]["faci_lat"], "")
        self.assertNotIn("faci_mng_user_telno", m["남긴칸"])


if __name__ == "__main__":
    unittest.main()
