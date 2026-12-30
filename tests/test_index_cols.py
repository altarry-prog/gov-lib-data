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
        self.assertEqual(X.basis_of({"상태": "성공"}, "", "2026-12-22", [], 3), "수집 시점(2026-12-22)")                    # 수정일을 안 준 파일데이터(2026-12-26)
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


class TCount(unittest.TestCase):
    """2026-12-24: 건수가 표인 meta 도 색인에는 수 하나로."""
    def test_count_of(self):
        self.assertEqual(X.count_of({"a.csv.gz": 54, "b.csv": 55}), 109)
        self.assertEqual(X.count_of({"보고서": 10, "그중 문화": 3}), "")     # 겹쳐 센 수가 섞일 수 있음
        self.assertEqual([X.count_of(7), X.count_of(""), X.count_of({})], [7, "", ""])

    def test_count_at(self):
        m = {"결과": {"a": {"줄": 3}, "b": {"줄": 4}}, "건수": {"글": 10, "그중 문화": 3, "표": 2}, "받은 (주,지역)": 5}
        self.assertEqual([X.count_at(m, k) for k in ("결과/*/줄", "건수/글", ["건수/글", "건수/표"], "받은 (주,지역)")], [7, 10, 12, 5])
        self.assertEqual([X.count_at(m, k) for k in ("없음", "결과/*", "결과/*/없음", ["건수/글", "건수/없음"], "건수")], [""] * 5)

    def test_count_is_rows_not_sources(self):
        """2026-12-31: 회의록 안건의 건수가 '받은 원천 파일 수'라, 원천 몇 곳이 하루 안 열리면 자료가 준 것처럼 보였음(116 → 110, 표는 4,609줄 그대로)."""
        fill = U.load_fill()   # 실제 규칙 파일. 자료 파일은 읽지 않음(수집 도중 값이 어긋나도 워크플로 시험이 서지 않게)
        at = lambda name, m: X.count_at(m, fill[name]["건수 칸"])
        self.assertEqual(at("council_minutes", {"찾은 자료": 228, "받은 자료": 110, "앞서 받은 자료": 8, "문화 안건": 4609}), 4609)
        self.assertEqual(at("agency_reports", {"원천": {"kpipa": {"건수": 163, "첨부있음": 161}, "kcti": {"건수": 1468}}}), 1631)
        self.assertEqual(at("collection_policy", {"장서 조문": 17945, "문서": 26, "받은 문서": 21}), 17966)


class TUnitByTitle(unittest.TestCase):
    def test_item_lists(self):
        self.assertEqual(X.space_unit({}, ["title", "creator"], 0, "", "국립중앙박물관_문화유산(문화데이터광장 id 54)"), "해당 없음")
        self.assertEqual(X.space_unit({}, ["BOOK_NM"], 0, "", "중앙도서관희망도서구입목록 조회"), "해당 없음")
        self.assertEqual(X.space_unit({}, [], 0, "", "소장유물"), "미확인")                       # 칸을 모르면 어림하지 않음
        self.assertEqual(X.space_unit({}, ["신청수"], 0, "", "소장품 관람 신청 집계"), "미확인")
        # 2026-12-28: 곳을 가리키는 다른 이름의 칸, 글 목록
        self.assertEqual(X.space_unit({}, ["강좌명", "교육장소"], 0), "시설")
        self.assertEqual(X.space_unit({}, ["제목", "조회수", "등록일"], 0), "해당 없음")
        self.assertEqual(X.space_unit({}, ["제목", "건수"], 0, "", "누리집 조회 집계"), "미확인")
        self.assertEqual(X.space_unit({}, ["시도명", "장소"], 0), "시도·전국")          # 앞의 규칙이 먼저
        self.assertEqual(X.space_unit({}, ["구분", "비고"], 0), "미확인")
        self.assertEqual(X.space_unit({}, ["시군구명", "제목"], 0, "", "소장유물"), "시군구")         # 곳을 가리키는 칸이 먼저
        self.assertEqual(X.space_unit({}, ["culName", "seq"], 0, "", "도서관정보목록조회"), "시설")

    def test_space_unit_spaced_names(self):
        # 2026-12-29: 띄어 쓴 칸 이름과 앞의 규칙이 못 읽던 이름
        for cols, want in ((["명 칭", "소 재 지"], "시설"), (["시 설 명", "객실수"], "시설"), (["연번", "시군", "축 제 명"], "시군구"), (["군구별", "요트장"], "시군구"),
                           (["장소명칭", "장소상세정보"], "시설"), (["관광지명", "유료여부"], "시설"), (["대 회 명", "장 소"], "시설"), (["연번", "간행물명", "출판사"], "해당 없음"),
                           (["영화 제목", "등급"], "해당 없음"), (["번호", "게시물제목"], "해당 없음"), (["시군 수", "예산"], "미확인"), (["지역축제명", "예산"], "미확인")):
            self.assertEqual(X.space_unit({}, cols, 0), want, cols)
        self.assertEqual(X.space_unit({}, ["영화제목", "건수"], 0, "", "영화 조회 집계"), "미확인")
        self.assertEqual(X.space_unit({}, ["제목", "소 재 지"], 0), "해당 없음")      # 앞의 규칙이 정한 자료는 바뀌지 않음

    def test_space_unit_events(self):
        # 2026-12-30: 강좌·행사 한 건이 한 줄인 목록. 어디서 하는지 적은 칸이 있으면 시설
        for cols, want in ((["강좌명", "교육시작일", "정원"], "해당 없음"), (["연번", "대 회 명", "개최시기"], "해당 없음"), (["corsNm", "sn"], "해당 없음"),
                           (["강좌명", "운영도서관", "정원"], "시설"), (["EVENT_NM", "EVENT_PLACE"], "시설"), (["corsNm", "corsPlcNm"], "시설"),
                           (["강좌명"], "미확인"), (["교육명칭수", "인원"], "미확인"), (["행사명", "시도명"], "시도·전국")):
            self.assertEqual(X.space_unit({}, cols, 0), want, cols)
        self.assertEqual(X.space_unit({}, ["강좌명", "인원"], 0, "", "강좌 신청 집계"), "미확인")


class TTasks(unittest.TestCase):
    IDX = [{"저장소": "gov-lib-data", "폴더": "data/a", "건수": 7, "상태": "성공"}, {"저장소": "gov-lib-data", "폴더": "data/b", "건수": "", "상태": "완료"}]

    def test_task_rows(self):
        f = lambda *n: [f"gov-lib-data/data/{x}" for x in n]
        rows = X.task_rows([{"이름": "가", "폴더": f("a")}, {"이름": "나", "폴더": f("a"), "일부만": True}, {"이름": "다", "폴더": f("b")},
                            {"이름": "라", "폴더": f("z")}, {"이름": "마"}, {"이름": "바", "KOSIS 낱말": "격차"}], self.IDX, ["디지털격차", "인구"])
        self.assertEqual([r["판정"] for r in rows], ["받음", "일부만", "받음(건수 모름)", "색인에 없음", "후보만", "KOSIS 표 있음"])
        self.assertEqual((rows[0]["건수"], rows[5]["메모"]), (7, "KOSIS 통계명·표 이름에 '격차' 1개"))

    def test_repo_task_folders_exist(self):
        """우리 저장소 폴더를 적은 후보는 그 폴더가 실제로 있다(폴더 이름이 바뀌면 알게)."""
        tasks, _ = X.load_tasks(U.ROOT)
        fs = [p for t in tasks for p in t.get("폴더", []) if p.startswith("gov-lib-data/")]
        self.assertTrue(fs)
        miss = [p for p in fs if not os.path.isdir(os.path.join(U.ROOT, p[13:] if p[13:].startswith("data/") else "data/" + p[13:]))]
        self.assertEqual(miss, [])


class TRun(unittest.TestCase):
    def test_short_name_keeps_fields(self):
        """'색인 이름'으로 짧게 적어도 분야는 원래 이름으로 정한다. 건수 표는 수 하나로."""
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/population/by_sigungu.csv"), "시도,시군구,행정기관코드,총인구\n경기도,부천시,4119000000,750000\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"수집일": "2026-11-29"}))
            w(os.path.join(root, "data/kosis/meta.json"), json.dumps({"자료": "통계표(찾은 낱말: 공공도서관, 박물관)", "건수": {"가": 3, "나": 4}}))
            w(os.path.join(root, "catalog/meta_fill.json"), json.dumps({"폴더": {"kosis": {"색인 이름": "통계표", "건수 칸": "건수/*", "연도 범위": "2026"}}}))
            old, U.FILL_PATH = U.FILL_PATH, os.path.join(root, "catalog/meta_fill.json")
            try:
                U.run(root, today="2026-12-24", log=lambda *a: None)
            finally:
                U.FILL_PATH = old
            with open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8") as f:
                r = {x["폴더"]: x for x in json.load(f)["자료"]}["data/kosis"]
            self.assertEqual((r["자료"], r["건수"], r["연도 범위"]), ("통계표", 7, "2026"))
            self.assertIn("도서관", r["분야"])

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
