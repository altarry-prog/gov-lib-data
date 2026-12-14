import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import unify as U


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8-sig").write(text)


class T(unittest.TestCase):
    def test_run(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as other:
            w(os.path.join(root, "data/population/by_sigungu.csv"),
              "시도,시군구,행정기관코드,총인구,male0AgeNmprCnt,feml0AgeNmprCnt,male70AgeNmprCnt\n경기도,부천시,4119000000,750000,10,20,5\n경기도,경기도,4100000000,1,0,0,0\n서울특별시,종로구,1111000000,100,0,0,0\n세종특별자치시,세종특별자치시,3611000000,1,0,0,0\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"기준연월": "202609", "수집일": "2026-11-29"}))
            w(os.path.join(root, "data/lib/by_sigungu.csv"), "시도,시군구,값\n경기,부천시 원미구,3\n서울,종로구,2\n강원도,없는군,1\n")
            w(os.path.join(root, "data/lib/meta.json"), json.dumps({"자료": "도서관 목록", "상태": "성공", "원천": "u", "이용조건": "제한 없음"}))
            w(os.path.join(other, "data/1001/by_sigungu.csv"), "시도,시군구,항목,값,기준일\n세종특별자치시,조치원읍,축제,1,2026-10-01\n")
            w(os.path.join(other, "data/1001/meta.json"), json.dumps({"자료": "세종 축제", "상태": "성공"}))
            m = U.run(root, others=[("culture-files", other)], today="2026-11-30", log=lambda *a: None)
            rows = list(csv.DictReader(open(os.path.join(root, "data/unified/by_sigungu.csv"), encoding="utf-8-sig")))
            bc = [r for r in rows if r["자료id"] == "lib" and r["시군구"] == "부천시"][0]
            self.assertEqual((bc["시도"], bc["시군구코드"], bc["값"]), ("경기도", "41190", "3"))
            self.assertTrue(any(r["시군구"] == "세종특별자치시" for r in rows))
            pop = {(r["시군구"], r["항목"]): r["값"] for r in rows if r["자료id"] == "population"}
            self.assertEqual(pop[("부천시", "0~9세")], "30")
            un = list(csv.DictReader(open(os.path.join(root, "data/unified/unmatched.csv"), encoding="utf-8-sig")))
            self.assertEqual([(u["시도"], u["시군구"]) for u in un], [("강원특별자치도", "없는군")])
            idx = json.load(open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8"))
            self.assertEqual({r["저장소"] for r in idx["자료"]}, {"gov-lib-data", "culture-files"})
            self.assertIn("도서관·독서", open(os.path.join(root, "catalog/coverage.md"), encoding="utf-8").read())


class TSidoDash(unittest.TestCase):
    def test_dash_and_short_names(self):
        import unify as U
        self.assertEqual(U.norm_sido("-경기"), "경기도")
        self.assertEqual(U.norm_sido("-경기도"), "경기도")
        self.assertEqual(U.norm_sido(" -부산광역시 "), "부산광역시")
        self.assertEqual(U.norm_sido("-세종"), "세종특별자치시")


class TFieldRules(unittest.TestCase):
    def test_rules_file_order(self):
        import unify as U
        rules = {"새 분야": ["종교·국어", "문화 밖·기타"], "낱말 보강": {"체육": "골프", "종교·국어": "종교"},
                 "문화 밖": "식당|골프", "기관": {"평생학습·인문": "국가평생교육진흥원"}}
        self.assertEqual(U.field_of("경기도 부천시_도서관 현황", rules), ["도서관·독서"])          # 기본 낱말
        self.assertEqual(U.field_of("뉴서울CC_골프 코스", rules), ["체육"])                        # 보강 낱말이 '문화 밖'보다 먼저
        self.assertEqual(U.field_of("충청남도 논산시_종교시설", rules), ["종교·국어"])              # 새 분야
        self.assertEqual(U.field_of("전라남도_식당정보", rules), ["문화 밖·기타"])                  # 문화 밖
        self.assertEqual(U.field_of("국가평생교육진흥원_사용자진도", rules), ["평생학습·인문"])     # 기관명
        self.assertEqual(U.field_of("어느기관_알수없는 표", rules), ["(미분류)"])
        self.assertIn("문화 밖·기타", U.field_names(rules))

    def test_repo_rules_load(self):
        import unify as U
        self.assertTrue(U.RULES["낱말 보강"])                                                     # catalog/field_rules.json 을 읽음
        self.assertEqual(U.field_of("서울특별시 마포구_유동인구"), ["대상 인구·지역 기초"])           # '마포구'의 '포구'를 관광으로 잡지 않음
        # 2026-12-15 목록 세션 보강: 남은 미분류 → 분야, 기관명(한국문화정보원)은 낱말에 안 걸림
        self.assertEqual(U.field_of("경상북도 포항시_보경사 15108600"), ["종교·국어"])
        self.assertEqual(U.field_of("전북특별자치도 남원시_문화및집회시설 15041644"), ["문화시설·공간"])
        self.assertEqual(U.field_of("경상남도 거제시_불법주정차단속정보 15087238"), ["문화 밖·기타"])
        self.assertEqual(U.field_of("한국문화정보원_문화산업(문화데이터광장 id 665) kcisa-665"), ["콘텐츠·산업"])
        self.assertNotIn("국가유산·기록", U.field_of("국가평생교육진흥원_학점은행제 교재사용기관정보"))


if __name__ == "__main__":
    unittest.main()
