import csv, json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import bundle as b  # noqa: E402
import population as pop  # noqa: E402


class TestBundle(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(b.norm("경기도", "수원시 장안구"), ("경기도", "수원시"))
        self.assertEqual(b.norm("경기도", "용인시처인구"), ("경기도", "용인시"))
        self.assertEqual(b.norm("서울특별시", "중구"), ("서울특별시", "중구"))
        self.assertEqual(b.norm("세종특별자치시", "한누리대로"), ("세종특별자치시", "세종시"))
        self.assertEqual(b.norm("인천광역시", "남구"), ("인천광역시", "미추홀구"))
        self.assertEqual(b.norm("강원도", "춘천시"), ("강원특별자치도", "춘천시"))
        self.assertEqual(b.norm("전남광주통합특별시", "광산구"), ("광주광역시", "광산구"))
        self.assertEqual(b.norm("전남광주통합특별시", "순천시"), ("전라남도", "순천시"))

    def test_rank_ties_and_median(self):
        t = {("A", "a"): {"x": 5}, ("A", "b"): {"x": 5}, ("B", "c"): {"x": 9}, ("A", "d"): {}}
        r = b.rank(t, ("A", "a"), "x")
        self.assertEqual((r["전국순위"], r["전국수"], r["시도순위"], r["시도수"]), (2, 3, 1, 2))
        self.assertIsNone(b.rank(t, ("A", "d"), "x"))

    def test_render_has_sources_and_no_invention(self):
        t = {("경기도", "부천시"): {"lib_cnt": 2, "clctnBkDataCnt": 100.0}}
        md = b.render(("경기도", "부천시"), t, {("경기도", "부천시"): ["가", "나"]}, {})
        self.assertIn("## 5. 출처", md)
        self.assertIn("인구 자료가 아직 없습니다", md)
        self.assertNotIn("보임", md)                             # 짐작한 단위는 적지 않는다(2026-12-26)


LIBCOLS = ["lbrryNm", "instAddr", "sggCd", "crtrYr", "pblshYr", "bgtAmt", "lbctCt", "operBgtDataPhct", "operBgtEtcOpct", "lbrjCnnmCnt"]


def lib_row(addr, code, year="2024", amount=700000000, n=0):
    return {"lbrryNm": f"시험{n}", "instAddr": addr, "sggCd": code, "crtrYr": year, "pblshYr": str(int(year) + 1), "bgtAmt": amount, "lbctCt": amount // 2,
            "operBgtDataPhct": amount // 10, "operBgtEtcOpct": amount - amount // 2 - amount // 10, "lbrjCnnmCnt": 1}


class TestUnit(unittest.TestCase):
    """총람 금액 단위(2026-12-26, 원 단위 값이 '천원으로 보임'으로 나가던 것)."""
    won = [lib_row("경기도 부천시 길 1", "41190", "2024", 700000000 + i * 10000, i) for i in range(120)]
    thousand = [lib_row("경기도 부천시 길 1", "41190", "2023", 688365 + i, i) for i in range(120)]

    def test_known_editions(self):
        self.assertEqual(b.amount_unit(self.won)["2024"][0], "원")
        self.assertEqual(b.amount_unit(self.thousand)["2023"][0], "천원")

    def test_new_edition_by_shape(self):
        for rows, want in ((self.won, "원"), (self.thousand, "천원")):
            got = b.amount_unit([dict(r, crtrYr="2031") for r in rows])["2031"]
            self.assertEqual(got[0], want)
            self.assertIn("맞대기 전", got[1])

    def test_refuses_when_unsure(self):
        self.assertIsNone(b.amount_unit([dict(r, crtrYr="2024") for r in self.thousand])["2024"][0])      # 확인해 둔 단위와 어긋남
        mixed = [dict(r, crtrYr="2031") for r in self.won[:60] + self.thousand[:60]]
        self.assertIsNone(b.amount_unit(mixed)["2031"][0])
        self.assertIsNone(b.amount_unit([dict(self.won[0], crtrYr="2031")])["2031"][0])                    # 몇 줄로는 정하지 않는다


class TestPlace(unittest.TestCase):
    keys = {("광주광역시", "북구"), ("전라남도", "목포시"), ("인천광역시", "중구"), ("인천광역시", "동구"), ("인천광역시", "서구"), ("강원특별자치도", "춘천시"),
            ("강원특별자치도", "횡성군"), ("서울특별시", "중구"), ("경상북도", "포항시"), ("부산광역시", "부산진구"), ("대구광역시", "군위군"), ("세종특별자치시", "세종시")}

    def test_new_names(self):
        p = lambda s, g: b.place(s, g, self.keys)
        self.assertEqual(p("전남광주통합특별시", "북구"), ("광주광역시", "북구"))
        self.assertEqual(p("전남광주통합특별시", "목포시"), ("전라남도", "목포시"))
        self.assertEqual(p("인천광역시", "서해구"), ("인천광역시", "서구"))
        self.assertEqual(p("인천광역시", "검단구"), ("인천광역시", "서구"))
        self.assertEqual(p("경상북도", "군위군"), ("대구광역시", "군위군"))
        for g in ("제물포구", "영종구"):
            self.assertIsNone(p("인천광역시", g))
            self.assertTrue(b.is_split("인천광역시", g, self.keys))
        self.assertFalse(b.is_split("인천광역시", "제물포구", self.keys | {("인천광역시", "제물포구")}))    # 총람이 새 이름으로 바뀌면 그대로 씀

    def test_sloppy_names(self):
        p = lambda s, g: b.place(s, g, self.keys)
        self.assertEqual(p("강원특별자치도", "춘천"), ("강원특별자치도", "춘천시"))
        self.assertEqual(p("강원특별자치도횡성군", "횡성읍"), ("강원특별자치도", "횡성군"))
        self.assertEqual(p("서울특별", "중구"), ("서울특별시", "중구"))
        self.assertEqual(p("포항시", "북구"), ("경상북도", "포항시"))
        self.assertEqual(p("부산광역시", "부산진구시민공원로"), ("부산광역시", "부산진구"))
        self.assertEqual(p("세종특별시", "한누리대로"), ("세종특별자치시", "세종시"))
        for bad in (("광주광역시", "중구"), ("경상북도", "하양읍"), ("", ""), ("줌", "Zoom)"), ("서울특별시", "산정로")):
            self.assertIsNone(p(*bad))


class TestBuild(unittest.TestCase):
    """작은 가짜 자료 폴더로 묶음 전체를 만들어 본다."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        w = cls.write
        lib = [lib_row("경기도 부천시 원미구 길 1", "41190", n=i) for i in range(100)] + [
            lib_row("광주광역시 북구 길 1", "29170"), lib_row("인천광역시 중구 길 1", "28110"), lib_row("인천광역시 동구 길 1", "28140"),
            lib_row("인천광역시 서구 길 1", "28260"), lib_row("세종특별자치시 한누리대로 1", "36110"), lib_row("강원특별자치도 춘천시 길 1", "51110")]
        w("chongram-lib/list.csv", LIBCOLS, lib)
        w("chongram-lib/meta.json", None, {"수집일": "2026-12-22"})
        w("chongram-literature/list.csv", ["instAddr", "sggCd"], [{"instAddr": "강원특별자치도 춘천 길 1", "sggCd": "51110"}, {"instAddr": "광주광역시 중구 신포로 1", "sggCd": "28110"}])
        w("chongram-literature/by_sigungu.csv", ["시도", "시군구", "값"], [{"시도": "강원특별자치도", "시군구": "춘천", "값": 1}])
        w("chongram-literature/meta.json", None, {"건수": 2})
        cnt = lambda *rows: [dict(zip(("시도", "시군구", "값"), r)) for r in rows]
        w("tour-festivals/by_sigungu.csv", ["시도", "시군구", "값"], cnt(("경기도", "부천시", 1), ("전남광주통합특별시", "북구", 4), ("인천광역시", "제물포구", 7), ("인천광역시", "서해구", 2), ("인천광역시", "검단구", 3)))
        w("tour-festivals/meta.json", None, {"건수": 17})
        w("reading-rooms/by_sigungu.csv", ["시도", "시군구", "값"], cnt(("경기도", "부천시", 3)))
        w("reading-rooms/meta.json", None, {"건수": 3})
        w("store_reading/by_sigungu.csv", ["시도", "시군구", "항목", "값"], [{"시도": "경기도", "시군구": "부천시", "항목": i, "값": v} for i, v in (("서점 수", 86), ("만화방 수", 9))])
        w("store_reading/meta.json", None, {"건수": 95})
        w("kopis-venues/meta.json", None, {"건수": 4333, "비공개로 옮김": {"곳": "x"}})
        w("indie-bookstores/by_sigungu.csv", ["시도", "시군구", "값"], cnt(("경기도", "부천시", 5)))    # 막 수집해 아직 안 옮긴 때: meta 에 표시가 없음
        w("indie-bookstores/meta.json", None, {"건수": 327})
        w("used-bookstores/meta.json", None, {"건수": 417})                                                # 표가 없음
        w("population/by_sigungu.csv", ["시도", "시군구", "총인구"], [{"시도": s, "시군구": g, "총인구": n} for s, g, n in (
            ("경기도", "부천시", 700000), ("경기도", "부천시 원미구", 400000), ("전남광주통합특별시", "북구", 400000), ("세종특별자치시", "", 390000),
            ("인천광역시", "제물포구", 99000), ("인천광역시", "서해구", 390000), ("인천광역시", "검단구", 280000))])
        w("population/meta.json", None, {"기준연월": "202610"})
        with mock.patch.object(b, "DATA", cls.tmp.name):
            cls.t, cls.libs, cls.pm, cls.info = b.build()
            cls.md = b.render(("경기도", "부천시"), cls.t, cls.libs, cls.pm, info=cls.info)
            cls.md_inc = b.render(("인천광역시", "중구"), cls.t, cls.libs, cls.pm, info=cls.info)

    @classmethod
    def write(cls, rel, cols, rows):
        p = os.path.join(cls.tmp.name, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            if cols is None:
                json.dump(rows, f, ensure_ascii=False)
            else:
                c = csv.DictWriter(f, cols); c.writeheader(); c.writerows(rows)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_moved_dataset_is_blank_not_zero(self):
        for id_ in ("kopis-venues", "indie-bookstores", "used-bookstores"):
            self.assertTrue(all(v[id_] is None for v in self.t.values()), id_)
            self.assertIsNone(b.rank(self.t, ("경기도", "부천시"), id_))
            self.assertEqual(self.info["자료"][id_]["상태"], "자료 없음")
        self.assertIn("| 공연시설(KOPIS) | 자료 없음 |", self.md)
        self.assertIn("0곳이라는 뜻이 아님", self.md)

    def test_real_zero_stays(self):
        self.assertEqual(self.t[("세종특별자치시", "세종시")]["tour-festivals"], 0)
        self.assertIsNone(self.t[("세종특별자치시", "세종시")]["reading-rooms"])     # 일부 시군구만 실린 자료는 0 으로 보지 않음
        self.assertEqual(self.t[("경기도", "부천시")]["reading-rooms"], 3)

    def test_items_and_codes(self):
        self.assertEqual(self.t[("경기도", "부천시")]["store_reading"], 86)
        self.assertEqual(self.t[("강원특별자치도", "춘천시")]["chongram-literature"], 1)
        self.assertEqual(self.t[("인천광역시", "중구")]["chongram-literature"], 1)     # 주소가 틀린 줄은 시군구코드로

    def test_new_district_names(self):
        self.assertEqual(self.t[("광주광역시", "북구")]["tour-festivals"], 4)
        self.assertEqual(self.t[("광주광역시", "북구")]["pop"], 400000)
        self.assertEqual(self.t[("인천광역시", "서구")]["tour-festivals"], 5)
        self.assertEqual(self.t[("인천광역시", "서구")]["pop"], 670000)
        self.assertEqual(self.t[("세종특별자치시", "세종시")]["pop"], 390000)
        self.assertEqual(self.t[("경기도", "부천시")]["pop"], 700000)
        for g in ("중구", "동구"):
            self.assertIsNone(self.t[("인천광역시", g)]["tour-festivals"])
            self.assertNotIn("pop", self.t[("인천광역시", g)])
        self.assertIn("나눌 수 없음", self.md_inc)

    def test_money_in_won_and_edition(self):
        self.assertEqual(self.t[("광주광역시", "북구")]["bgtAmt"], 700000000)
        self.assertIn("| 도서관 결산액(인건비+자료구입비+운영비) | 70,000,000,000 | 원 |", self.md)
        self.assertIn("2025 발간·2024 기준", self.md)
        self.assertNotIn("2023 기준)", self.md)

    def test_unknown_unit_leaves_blank(self):
        rows = [dict(r, crtrYr="2031") for r in TestUnit.won[:60] + TestUnit.thousand[:60]]
        with mock.patch.object(b, "read_csv", lambda p: rows if p.endswith("chongram-lib/list.csv") else []):
            t, _, _, info = b.build()
        self.assertNotIn("bgtAmt", t[("경기도", "부천시")])
        self.assertIn("lib_cnt", t[("경기도", "부천시")])
        self.assertIn("단위 확인 필요", b.why_empty(("경기도", "부천시"), "bgtAmt", info))

    def test_thousand_won_edition_is_converted(self):
        with mock.patch.object(b, "read_csv", lambda p: TestUnit.thousand if p.endswith("chongram-lib/list.csv") else []):
            t, *_ = b.build()
        self.assertEqual(t[("경기도", "부천시")]["bgtAmt"], sum(r["bgtAmt"] for r in TestUnit.thousand) * 1000)


class TestPopulation(unittest.TestCase):
    def test_rows_and_tidy(self):
        d = {"Response": {"items": {"item": [{"sggNm": "부천시 원미구", "admmCd": "4119500000", "totNmprCnt": "1,234"}]}}}
        rows = pop.rows_of(d)
        self.assertEqual(len(rows), 1)
        r = pop.tidy(rows[0], "경기도")
        self.assertEqual((r["시도"], r["시군구"], r["총인구"]), ("경기도", "부천시 원미구", 1234))

    def test_redact(self):
        os.environ["DATA_GO_KR_KEY"] = "abc+/="
        self.assertNotIn("abc", pop.redact("serviceKey=abc%2B%2F%3D&x=abc+/="))


if __name__ == "__main__":
    unittest.main()
