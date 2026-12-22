"""색인 칸 넓히기·후보 대조표(2026-12-23 목록 세션, H45)."""
import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import index_cols as X
import unify as U


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write(text)


class TYears(unittest.TestCase):
    def test_span_and_ranges(self):
        self.assertEqual(X.span(X.years_in("2016-01~2018-12")), "2016~2018")
        self.assertEqual(X.span(X.years_in("FY1992~FY2024")), "1992~2024")
        self.assertEqual(X.span(X.years_in("2022·2024년 실적(빈 해 2023·2025 — 원천 미제공)")), "2022·2024")   # 빈 해를 있는 것처럼 적지 않음
        self.assertEqual(X.span(X.years_in("2007~2025(조사 연도 19개. 원천 고침 2026-12-18)")), "2007~2025")
        self.assertEqual(X.span(X.years_in("202610")), "2026")
        self.assertEqual(X.span(X.years_in("전화 0212345678, 15108072")), "")

    def test_year_range_from_title_and_dates(self):
        self.assertEqual(X.year_range({"수집일": "2026-12-22"}, "박스오피스(상위 10편, 2020~)", "", [], "/없음"), "2020~2026")
        self.assertEqual(X.year_range({}, "문화유산(문화데이터광장 id 2012)", "", [], "/없음"), "")
        self.assertEqual(X.year_range({}, "어느 시_도서관 현황", "2024-11-21", [], "/없음"), "")      # 파일 수정일 하나는 자료의 연도가 아님
        self.assertEqual(X.year_range({}, "어느 시_도서관 현황", "수집 시점(2026-12-22)", ["2019년", "2020년"], "/없음"), "2019~2020")

    def test_broken_table_does_not_stop(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "latest.csv.gz"), "wb") as f:
                f.write(b"not gzip")
            self.assertEqual(X.columns({}, d), [])
            self.assertEqual(X.column_years(d, "연도"), set())


class TBasis(unittest.TestCase):
    def test_order(self):
        api = {"호출주소": "u", "상태": "성공"}
        self.assertEqual(X.basis_of(api, "2024-01-01", "2026-12-22", [], 3), "2024-01-01")          # meta 가 먼저
        self.assertEqual(X.basis_of(api, "", "2026-12-22", [], 3), "수집 시점(2026-12-22)")
        self.assertEqual(X.basis_of(api, "", "2026-12-22", ["데이터기준일자"], 3), "줄마다 다름(데이터기준일자 칸)")
        self.assertEqual(X.basis_of(api, "", "2026-12-22", [], 0), "")                               # 받은 줄이 없으면 비움
        self.assertEqual(X.basis_of({"호출주소": "u", "상태": "실패"}, "", "2026-12-22", [], 3), "")
        self.assertEqual(X.basis_of({}, "", "2026-12-22", [], 3), "")                                # 목록 API 꼴이 아니면 짐작하지 않음
        self.assertEqual(X.basis_of({}, "", "2026-12-22", [], 3, "수집 시점({수집일})"), "수집 시점(2026-12-22)")
        self.assertEqual(X.basis_of({"기간": ["2026-12", "2027-01"]}, "", "", [], 3), "2026-12~2027-01")

    def test_base_year_column(self):
        with tempfile.TemporaryDirectory() as d:
            w(os.path.join(d, "list.csv"), "name,crtrYr\nA,2024\nB,2024\n")
            self.assertEqual(X.basis_of({"호출주소": "u"}, "", "2026-12-22", ["name", "crtrYr"], 2, "", d), "2024년(crtrYr 칸)")


class TUnit(unittest.TestCase):
    def test_units(self):
        self.assertEqual(X.space_unit({}, ["도서관명", "소재지도로명주소", "시군구명"], 5), "시설")
        self.assertEqual(X.space_unit({}, ["읍면동명", "인구"], 5), "읍면동")
        self.assertEqual(X.space_unit({}, ["항목"], 5), "시군구")
        self.assertEqual(X.space_unit({}, ["시도명", "값"], 0), "시도·전국")
        self.assertEqual(X.space_unit({}, ["제목"], 0), "미확인")
        self.assertEqual(X.space_unit({}, ["주소"], 0, "해당 없음"), "해당 없음")

    def test_repo_fill_units_are_known(self):
        self.assertEqual([k for k, v in U.load_fill().items() if v.get("공간 단위") and v["공간 단위"] not in X.UNITS], [])


class TCandidates(unittest.TestCase):
    def test_status(self):
        idx = [{"저장소": "g", "폴더": "dg/15000001-1-list", "원천": "", "건수": 3, "상태": "성공"},
               {"저장소": "g", "폴더": "dg/15000001-2-view", "원천": "", "건수": 4, "상태": "성공"},
               {"저장소": "f", "폴더": "data/15000002", "원천": "https://www.data.go.kr/data/15000002/fileData.do", "건수": 0, "상태": "성공(원본만)"},
               {"저장소": "g", "폴더": "data/arte", "원천": "https://www.data.go.kr/data/15000003/openapi.do", "건수": 0, "상태": "실패"},
               {"저장소": "g", "폴더": "data/sgis", "원천": "https://www.data.go.kr/data/15000004/openapi.do", "건수": "", "상태": "완료"}]
        r = {x["pk"]: x for x in X.candidate_rows([{"pk": f"1500000{i}", "이름": "", "쓰는 곳": ""} for i in range(1, 6)], idx)}
        self.assertEqual([r[f"1500000{i}"]["판정"] for i in range(1, 6)], ["받음", "0줄", "못 받음", "받음(건수 모름)", "후보만"])
        self.assertEqual(r["15000001"]["건수"], 7)


class TRun(unittest.TestCase):
    def test_index_has_new_columns(self):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/population/by_sigungu.csv"), "시도,시군구,행정기관코드,총인구\n경기도,부천시,4119000000,750000\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"수집일": "2026-11-29", "기준연월": "202610"}))
            w(os.path.join(root, "data/lib/by_sigungu.csv"), "시도,시군구,값\n경기,부천시,3\n강원,없는군,1\n")
            w(os.path.join(root, "data/lib/meta.json"), json.dumps({"자료": "도서관", "수집일": "2026-12-22", "호출주소": "u", "건수": 4, "상태": "성공",
                                                                 "원천": "어느 기관", "원천주소": "https://x.kr/a"}))
            w(os.path.join(root, "data/lofin/meta.json"), json.dumps({"자료": "재정", "비공개로 옮김": {"곳": "r"}}))
            w(os.path.join(root, "data/research/meta.json"), json.dumps({"자료": "연구용역 목록"}))
            w(os.path.join(root, "data/research/bdi/meta.json"), json.dumps({"자료": "부산연구원 목록", "건수": 202}))
            w(os.path.join(root, "catalog/candidates.json"), json.dumps({"candidates": [{"pk": "15000009", "이름": "가", "쓰는 곳": "나"}]}))
            U.run(root, today="2026-12-23", log=lambda *a: None)
            with open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8") as f:
                idx = {r["폴더"]: r for r in json.load(f)["자료"]}
            a = idx["data/lib"]
            self.assertEqual((a["기준일"], a["공간 단위"], a["코드 붙은 줄"], a["비공개로 옮김"]), ("수집 시점(2026-12-22)", "시군구", 1, ""))
            self.assertEqual(a["원천"], "어느 기관 (https://x.kr/a)")
            self.assertEqual(idx["data/lofin"]["비공개로 옮김"], "예")
            self.assertEqual(idx["data/population"]["코드 붙은 줄"], 5)
            self.assertIn("data/research", idx)                      # 윗 폴더도, 하위도
            self.assertEqual(idx["data/research/bdi"]["건수"], 202)
            with open(os.path.join(root, "data/unified/by_sigungu.csv"), encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual({r["기준일"] for r in rows if r["자료id"] == "lib"}, {""})   # 긴 표 기준일은 그대로
            self.assertEqual({r["원천"] for r in rows if r["자료id"] == "lib"}, {"어느 기관"})
            with open(os.path.join(root, "catalog/candidates_status.csv"), encoding="utf-8-sig") as f:
                self.assertEqual([r["판정"] for r in csv.DictReader(f)], ["후보만"])


if __name__ == "__main__":
    unittest.main()
