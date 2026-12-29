import csv, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import facility_space as S  # noqa: E402


class T(unittest.TestCase):
    def test_merge_kinds_no_address(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "codes"))
            with open(os.path.join(d, "data", "codes", "sigungu.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,시군구,시군구코드,행정기관코드\n경기도,부천시,41190,4119000000\n")
            for folder, head, row in [
                ("chongram-museum", "msmNm,fcar,siar,empCnt,fyerVwngNope,sggCd,crtrYr,instAddr", "부천박물관,2000,5000,4,33950,41190,2023,경기도 부천시 어딘가로 1"),
                ("chongram-lvcl", "lvclCntrNm,fcar,sggCd,crtrYr,instAddr", "생활문화센터A,170.86,99999,2023,대구광역시 서구 어딘가로 2")]:
                os.makedirs(os.path.join(d, "data", folder))
                with open(os.path.join(d, "data", folder, "list.csv"), "w", encoding="utf-8-sig") as f:
                    f.write(head + "\n" + row + "\n")
            m = S.run(root=d, today="2026-12-02", log=lambda *a: None)
            self.assertEqual(m["시설종류별 수"], {"박물관": 1, "생활문화센터": 1})
            rows = list(csv.DictReader(open(os.path.join(d, "data", "facility_space", "facilities.csv"), encoding="utf-8-sig")))
            self.assertEqual(rows[0]["시군구"], "부천시")
            self.assertEqual(rows[0]["연간 이용(관람)자"], "33950")
            self.assertEqual(rows[1]["시도"], "대구광역시")   # 코드표에 없으면 주소 앞 두 낱말
            self.assertEqual(rows[1]["시군구"], "서구")
            for root, _, fs in os.walk(os.path.join(d, "data", "facility_space")):
                for f in fs:
                    self.assertNotIn("어딘가", open(os.path.join(root, f), encoding="utf-8-sig").read())

    def test_zero_area_is_blank(self):
        """2026-12-26: 연면적 0 은 안 적은 것. 한 곳도 안 적은 시군구의 합은 0 이 아니라 빈칸, 일부만 적었으면 적은 곳만 더함"""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "codes"))
            with open(os.path.join(d, "data", "codes", "sigungu.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,시군구,시군구코드,행정기관코드\n충청남도,아산시,44200,4420000000\n경기도,부천시,41190,4119000000\n")
            os.makedirs(os.path.join(d, "data", "chongram-lvcl"))
            with open(os.path.join(d, "data", "chongram-lvcl", "list.csv"), "w", encoding="utf-8-sig") as f:
                f.write("lvclCntrNm,fcar,sggCd,crtrYr\n가,0,44200,2024\n나,0,41190,2024\n다,120.5,41190,2024\n")
            m = S.run(root=d, today="2026-12-26", log=lambda *a: None)
            with open(os.path.join(d, "data", "facility_space", "by_sigungu.csv"), encoding="utf-8-sig") as f:
                got = {(r["시군구"], r["항목"]): r["값"] for r in csv.DictReader(f)}
        self.assertEqual(m["연면적을 안 적은 시설 수"], {"생활문화센터": 2})
        self.assertEqual([got["아산시", "생활문화센터 수"], got["아산시", "생활문화센터 연면적 합(㎡)"]], ["1", ""])
        self.assertEqual(got["부천시", "생활문화센터 연면적 합(㎡)"], "120.5")

    def test_one_name_per_code(self):
        """2026-12-29: 코드표에 없는 곳은 같은 코드에서 절반 넘게 쓰인 이름으로(신안문화원은 목포에 있음). 반반이면 그대로 둔다"""
        row = lambda c, g, s="전라남도": {"시군구코드": c, "시도": s, "시군구": g}
        rows = [row("46910", "신안군"), row("46910", "신안군"), row("46910", "목포시"), row("46110", "목포시"), row("46000", ""), row("11110", "딴이름", "서울특별시"),
                row("28110", "중구", "인천광역시"), row("28110", "중구", "광주광역시")]
        self.assertEqual(S.one_name(rows, {"11110": ("서울특별시", "종로구")}), 1)
        self.assertEqual([r["시군구"] for r in rows], ["신안군", "신안군", "신안군", "목포시", "", "딴이름", "중구", "중구"])
        self.assertEqual([r["시도"] for r in rows[-2:]], ["인천광역시", "광주광역시"])

    def test_metro_foundation_is_sido_row(self):
        """2026-12-25: 시도 코드(…000)로 온 광역 문화재단이 있는 곳의 시군구(춘천시·수원시) 줄로 섞이지 않는다"""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "codes"))
            with open(os.path.join(d, "data", "codes", "sigungu.csv"), "w", encoding="utf-8-sig") as f:
                f.write("시도,시군구,시군구코드,행정기관코드\n강원특별자치도,춘천시,51110,5111000000\n")
            os.makedirs(os.path.join(d, "data", "chongram-foundation"))
            with open(os.path.join(d, "data", "chongram-foundation", "list.csv"), "w", encoding="utf-8-sig") as f:
                f.write("lcclFndtNm,fcar,sggCd,crtrYr,instAddr\n강원문화재단,1197,51000,2024,강원특별자치도 춘천시 어딘가로 1\n"
                        "춘천문화재단,500,51110,2024,강원특별자치도 춘천시 어딘가로 2\n")
            m = S.run(root=d, today="2026-12-25", log=lambda *a: None)
            self.assertEqual(m["시설종류별 수"], {"지역문화재단": 1, "광역문화재단": 1})
            with open(os.path.join(d, "data", "facility_space", "by_sigungu.csv"), encoding="utf-8-sig") as f:
                got = [(r["시도"], r["시군구"], r["시군구코드"], r["항목"], r["값"]) for r in csv.DictReader(f) if r["항목"].endswith(" 수")]
            self.assertEqual(sorted(got), [("강원특별자치도", "", "51000", "광역문화재단 수", "1"), ("강원특별자치도", "춘천시", "51110", "지역문화재단 수", "1")])
