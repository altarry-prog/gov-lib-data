"""도서관·독서 파일데이터 한 틀 표(collectors/lib_tables.py) 시험. 망을 쓰지 않는다."""
import csv
import gzip
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import lib_tables as T  # noqa: E402

CODES = [("경기도", "부천시", "41190"), ("경기도", "파주시", "41480"), ("인천광역시", "서해구", "28275"), ("전남광주통합특별시", "서구", "12240"), ("대구광역시", "서구", "27170"),
         ("울산광역시", "남구", "31140"), ("서울특별시", "광진구", "11215")]
NATION = [("2060141070", "파주시중앙도서관", "경기", "파주시", 1000, 500), ("2060141012", "부천시립상동도서관", "경기", "부천시", 2000, 900), ("2060131005", "울산남구도산도서관", "울산", "남구", 300, 100),
          ("2060124013", "상록도서관", "광주", "서구", 100, 100), ("2060122002", "대구광역시교육청서부도서관", "대구", "서구", 100, 100)]


def gz(path, head, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([head] + rows)


class Fixture:
    """작은 culture-files 흉내."""

    def __init__(self, d):
        self.d, self.state = d, []
        self.rules = {"프로그램": {}, "책목록": {}, "이용": {}, "안 씀": {}}
        self.add(T.NAT_PUBLIC, "문화체육관광부_국가도서관통계_전국공공도서관정보", "문화체육관광부",
                 ["평가년도", "도서관코드", "도서관명", "행정구역", "시군구", "장서수(인쇄)", "대출권수"], [["2024", c, n, s, g, h, q] for c, n, s, g, h, q in NATION])

    def add(self, pk, name, org, head, rows, license="제한 없음", rel="latest.csv.gz", **meta):
        gz(os.path.join(self.d, "data", pk, rel), head, rows)
        with open(os.path.join(self.d, "data", pk, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(dict({"자료": name, "제공기관": org, "원천": f"https://www.data.go.kr/data/{pk}/fileData.do", "이용조건": license, "기준일": "2025-12-01", "수집일": "2025-12-10"}, **meta), f, ensure_ascii=False)
        self.state = [s for s in self.state if s[0] != pk] + [[pk, name, org, license, "성공"]]

    def standard(self, pk, folder, name, head, rows):
        """culture-standard 흉내. 제공기관은 줄마다 다르다."""
        d = os.path.join(self.d, "standard", "data", folder)
        gz(os.path.join(d, "latest.csv.gz"), head, rows)
        with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"자료": name, "원천": f"https://www.data.go.kr/data/{pk}/standard.do", "수집일": "2025-12-10",
                       "이용조건": "공공데이터포털 표준데이터(공공누리 제1유형·이용허락범위 제한 없음이 원칙, 기관별 확인). 출처: 공공데이터포털"}, f, ensure_ascii=False)
        self.rules.setdefault("표준데이터", {})[pk] = folder

    def run(self, out=None, private=None):
        with open(os.path.join(self.d, "data", "_state.csv"), "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows([["pk", "목록명", "기관", "이용허락범위", "상태"]] + self.state)
        codes = os.path.join(self.d, "codes.csv")
        with open(codes, "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows([["시도", "시군구", "시군구코드"]] + [list(c) for c in CODES])
        got = T.build(self.d, self.rules, codes, log=lambda *a: None, standard=os.path.join(self.d, "standard"))
        meta = T.save(*got, out, private) if out else None
        return got[0], {s["원천번호"]: s for s in got[1]}, meta


class TestValues(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(T.date_of("2025-03-06 10:00"), ("2025-03-06", "2025-03"))
        self.assertEqual(T.date_of("20250306"), ("2025-03-06", "2025-03"))
        self.assertEqual(T.date_of("3월"), ("", ""))                       # 해를 모르면 짐작하지 않는다
        self.assertEqual(T.date_of("3월", "2015"), ("", "2015-03"))
        self.assertEqual(T.date_of("2025-02-31"), ("", ""))
        self.assertEqual(T.span_of("2025-12-09~02-11"), ("2025-12-09", "2025-12", ""))   # 해를 넘긴 끝날은 비움
        self.assertEqual(T.span_of("01-06~03-17"), ("", "", ""))
        self.assertEqual(T.span_of("2025-01-14 ~ 2025-02-25, 화"), ("2025-01-14", "2025-01", "2025-02-25"))
        self.assertEqual(T.month_of("2025", "09"), "2025-09")
        self.assertEqual(T.month_of("2025", ""), "2025")

    def test_numbers(self):
        self.assertEqual(T.whole("15명"), 15)
        self.assertEqual(T.whole("1,234"), 1234)
        self.assertIsNone(T.whole("15~20명"))
        self.assertIsNone(T.whole("데이터 미집계"))
        self.assertEqual(T.won("무료"), 0)
        self.assertEqual(T.won("4,000원"), 4000)
        self.assertIsNone(T.won(""))                                       # 빈칸은 무료가 아니다
        self.assertIsNone(T.won("개인별 상이"))
        self.assertEqual(T.seats_in("성인 25명"), 25)
        self.assertIsNone(T.seats_in("가족 8팀(1팀 4명)"))

    def test_isbn(self):
        self.assertEqual(T.isbn13("9788901251226 "), "9788901251226")
        self.assertEqual(T.isbn13("9.79119E+12"), "")
        self.assertEqual(T.isbn13("9791190000000"), "")                    # 검사 숫자가 우연히 맞는 뭉개진 번호
        self.assertEqual(T.isbn13("1160400172 9791160400175"), "9791160400175")
        self.assertEqual(T.isbn13("1160400172"), "")
        self.assertEqual(T.isbn13("893291804X"), "9788932918044")

    def test_targets(self):
        self.assertEqual(T.target_of("유아6~7세, 초등1~3학년"), "영유아+초등")
        self.assertEqual(T.target_of("미취학자녀를 둔 학부모 20명"), "성인")
        self.assertEqual(T.target_of("1927세 ~ 2007세", "2026"), "성인")      # 태어난 해로 적은 것
        self.assertEqual(T.target_of("0세 ~ 99세"), "누구나")
        self.assertEqual(T.target_of("5학년"), "초등")
        self.assertEqual(T.target_of(""), "")

    def test_people_are_hidden(self):
        self.assertEqual(T.hide_people("가나다 홍길동 작가와의 만남"), "가나다 [이름 지움] 작가와의 만남")
        self.assertEqual(T.hide_people("특강(강사 : 홍길동)"), "특강(강사 : [이름 지움])")
        self.assertEqual(T.hide_people("그림책 작가와의 만남"), "그림책 작가와의 만남")
        self.assertEqual(T.hide_people("전문 강사와 함께하는 요가"), "전문 강사와 함께하는 요가")
        self.assertEqual(T.hide_people("초등 양육자 교육: 마인드 스포츠", {"양육자", "마인드"}), "초등 양육자 교육: 마인드 스포츠")   # '웹툰작가 마인드C' 같은 제목에서 이름으로 잘못 모인 낱말
        self.assertEqual(T.hide_people("홍길동의 심리수업", {"홍길동"}), "[이름 지움]의 심리수업")
        self.assertEqual(T.hide_people("홍길동 시 읽기", writers={"홍길동"}), "[이름 지움] 시 읽기")
        self.assertEqual(T.hide_people("지구를 지켜라", writers={"지구를"}), "지구를 지켜라")
        self.assertEqual(T.hide_people("인문학 강연 - 홍길동", writers={"홍길동"}), "인문학 강연 - [이름 지움]")
        self.assertNotIn("010", T.hide_people("요가 문의 010-1234-5678"))

    def test_book_key(self):
        a = T.book_key("(흔한남매의) 흔한 호기심: 일상에서 만나는 과학 상식 . 8")
        self.assertEqual(a, T.book_key("흔한 호기심. 8"))
        self.assertNotEqual(a, T.book_key("흔한 호기심. 9"))
        self.assertEqual(T.book_key("[신착] 구의 증명 :최진영 소설"), T.book_key("구의 증명"))
        self.assertEqual(T.first_author("레이놀즈, 애런"), T.first_author("애런 레이놀즈 글 ; 피터 브라운 그림"))

    def test_library_in_text(self):
        self.assertEqual(T.lib_in("산본도서관 2층 메이커스페이스"), "산본도서관")
        self.assertEqual(T.lib_in("3층 산본도서관"), "산본도서관")
        self.assertEqual(T.lib_in("작은 도서관"), "")
        self.assertEqual(T.lib_in("감골도서관, 관산도서관"), "")

    def test_license(self):
        for ok in ("제한 없음", "공공저작물 : 출처표시 (제 1유형)", "공공저작물 : 자유이용 (제 0유형)"):
            self.assertTrue(T.license_ok(ok), ok)
        for no in ("공공저작물 : 출처표시, 변경금지 (제 3유형)", "공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제 4유형)", "출처표시, 상업적 이용금지 (제 2유형)", "", "에 제한이 없어 누구나 자유롭게 활용할 수 있습니다."):
            self.assertFalse(T.license_ok(no), no)


class TestPlaces(unittest.TestCase):
    def setUp(self):
        self.p = T.Places([dict(zip(("시도", "시군구", "시군구코드"), c)) for c in CODES], [dict(zip(("도서관코드", "도서관명", "행정구역", "시군구"), n)) for n in NATION])

    def test_region(self):
        self.assertEqual(self.p.org("광주광역시 서구"), ("전남광주통합특별시", "서구"))
        self.assertEqual(self.p.org("인천광역시서구시설관리공단"), ("인천광역시", "서해구"))
        self.assertEqual(self.p.org("광진구시설관리공단"), ("서울특별시", "광진구"))
        self.assertEqual(self.p.org("대구광역시교육청 대구광역시립서부도서관"), ("대구광역시", ""))   # 교육청은 관 이름으로 찾는다

    def test_library(self):
        self.assertEqual(self.p.find("경기도", "부천시", "상동도서관"), ("부천시", "2060141012", True))
        self.assertEqual(self.p.find("경기도", "파주시", "파주중앙도서관"), ("파주시", "2060141070", True))
        self.assertEqual(self.p.find("울산광역시", "남구", "도산도서관"), ("남구", "2060131005", True))
        self.assertEqual(self.p.find("대구광역시", "", "서부도서관"), ("서구", "2060122002", True))
        self.assertEqual(self.p.find("경기도", "부천시", "없는도서관"), ("부천시", "", False))


class TestTables(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = Fixture(self.tmp.name)

    def base(self):
        f = self.f
        f.add("15000001", "경기도 부천시_도서관 강좌", "경기도 부천시", ["도서관", "강좌명", "시작", "종료", "대상", "정원", "수강료", "강사명", "데이터기준일자"], [
            ["상동도서관", "그림책 놀이", "2025-03-04", "2025-03-25", "유아 6~7세", "12", "무료", "홍길동", "2025-11-30"],
            ["상동도서관", "홍길동 작가와의 만남", "2025-04-01", "2025-04-01", "성인", "", "", "", "2025-11-30"],
            ["상동도서관", "테스트", "2025-04-01", "", "", "", "", "", "2025-11-30"],
            ["상동도서관", "그림책 놀이", "2025-03-04", "2025-03-25", "유아 6~7세", "12", "무료", "홍길동", "2025-11-30"]])
        f.rules["프로그램"]["15000001"] = {"관": "도서관", "제목": "강좌명", "시작": "시작", "종료": "종료", "대상": "대상", "정원": "정원", "수강료": "수강료"}
        f.add("15000002", "경기도 파주시_도서관 달력", "경기도 파주시", ["관", "제목", "일자"], [["중앙도서관", "토요 영어", "2025-05-03"], ["중앙도서관", "토요 영어", "2025-05-10"], ["중앙도서관", "토요 영어", "2025-12-06"]])
        f.rules["프로그램"]["15000002"] = {"관": "관", "제목": "제목", "시작": "일자", "달력": True}
        f.add("15000003", "경기도 부천시_추천도서", "경기도 부천시", ["책", "지은이", "출판사", "해", "달", "isbn"], [["친구의 전설 : 그림책", "이지은", "웅진주니어", "2025", "3", "9788901251226"], ["아무개 책", "김아무", "가", "2025", "", "9.79E+12"]])
        f.add("15000004", "경기도 파주시_인기도서", "경기도 파주시", ["순위", "서명", "저자", "출판사", "횟수"], [["1", "친구의 전설", "이지은 글·그림", "웅진주니어", "30"], ["1", "친구의 전설", "이지은 글·그림", "웅진주니어", "30"]])
        f.rules["책목록"] = {"15000003": {"목록": "추천", "책": "책", "저자": "지은이", "출판사": "출판사", "기간": "해", "달": "달", "ISBN": "isbn"},
                          "15000004": {"목록": "인기대출", "관값": "중앙도서관", "책": "서명", "저자": "저자", "출판사": "출판사", "순위": "순위", "횟수": "횟수"}}
        f.add("15000005", "경기도 파주시_도서관 이용", "경기도 파주시", ["관", "해", "일반", "어린이", "합계"], [["중앙도서관", "2024", "300", "210", "510"], ["합계", "2024", "300", "210", "510"]])
        f.rules["이용"]["15000005"] = {"관": "관", "기간": "해", "버릴줄": {"관": "^합계$"}, "값칸": [["합계", "대출권수", "권", "그해"]], "주제칸": {"일반": "일반", "어린이": "어린이"}, "주제항목": ["대출권수", "권", "그해"], "합계칸": "합계"}

    def test_programs(self):
        self.base()
        got, srcs, _ = self.f.run()
        rows = [r for r in got["programs"] if r["원천번호"] == "15000001"]
        self.assertEqual(len(rows), 3)                                     # '테스트' 줄은 버림
        a, b = rows[0], rows[1]
        self.assertEqual((a["시군구코드"], a["도서관코드"], a["기준일"], a["기간"], a["정원"], a["수강료"], a["대상묶음"]), ("41190", "2060141012", "2025-11-30", "2025-03", 12, 0, "영유아"))
        self.assertEqual((b["정원"], b["수강료"]), ("", ""))
        self.assertIn("[이름 지움]", b["제목"])
        self.assertNotIn("홍길동", json.dumps(got, ensure_ascii=False))       # 강사 칸도 제목 속 이름도 없다
        cal = [r for r in got["programs"] if r["원천번호"] == "15000002"]
        self.assertEqual([(r["시작일"], r["종료일"], r["횟수"]) for r in cal], [("2025-05-03", "2025-05-10", 2), ("2025-12-06", "", "")])
        self.assertIn("프로그램이 아닌 안내·신청 1", srcs["15000001"]["버린 줄"])

    def test_repeats_and_summary(self):
        self.base()
        f = self.f
        f.add("15000006", "경기도 부천시_도서관 행사", "경기도 부천시", ["제목", "날"], [["그림책 놀이터 모임", "2025-06-01"]])
        f.add("15000007", "경기도 부천시_도서관 행사2", "경기도 부천시", ["제목", "날", "정원"], [["그림책 놀이터 모임", "2025-06-01", "20"]])
        f.rules["프로그램"].update({"15000006": {"제목": "제목", "시작": "날"}, "15000007": {"제목": "제목", "시작": "날", "정원": "정원"}})
        with tempfile.TemporaryDirectory() as out:
            got, _, meta = f.run(out, os.path.join(out, "priv"))
            rep = {(r["원천번호"], r["줄"]): r["되풀이"] for r in got["programs"] if r["되풀이"]}
            self.assertEqual(rep, {("15000001", 4): "15000001", ("15000006", 1): "15000007"})   # 정원이 적힌 쪽을 남긴다
            with open(os.path.join(out, "programs_by_sigungu.csv"), encoding="utf-8-sig") as fh:
                t = {(r["시군구"], r["연도"]): r for r in csv.DictReader(fh)}
            self.assertEqual(t[("부천시", "2025")]["프로그램 수"], "3")
            self.assertEqual(t[("부천시", "2025")]["무료 비율(%)"], "")           # 적힌 것이 적으면 비율을 내지 않는다
            self.assertEqual(meta["표"]["programs.csv.gz"]["자료"], 4)
            self.assertEqual(meta["수집일"], "2025-12-10")
            self.assertFalse(os.path.exists(os.path.join(out, "programs.csv")))      # 제목에 이름이 남을 수 있는 표는 공개 폴더에 쓰지 않는다
            self.assertEqual(os.listdir(os.path.join(out, "priv")), ["programs.csv.gz"])
            for name in ("book_lists", "book_picks", "usage", "sources"):
                self.assertTrue(os.path.exists(os.path.join(out, name + ".csv")), name)

    def test_unknown_is_blank_in_sigungu_counts(self):
        """2026-12-26: 대상·관을 적은 줄이 하나도 없으면 0 이 아니라 빈칸. 적힌 줄이 있으면 나머지는 진짜 0."""
        row = {"시도": "경기도", "시군구": "부천시", "시군구코드": "41190", "유형": "강좌", "되풀이": "", "표시": "", "기간": "2025-06", "원천번호": "1", "관": "", "대상묶음": "", "주제": "", "정원": "", "수강료": ""}
        a, b = T.by_sigungu_year([row, dict(row, 기간="2026-01", 관="상동도서관", 대상묶음="초등", 주제="외국어")])
        self.assertEqual((a["프로그램 수"], a["관 수"], a["대상 적힌 수"], a["대상 초등"], a["대상 어르신"], a["주제 외국어"]), (1, "", 0, "", "", ""))
        self.assertEqual((b["관 수"], b["대상 초등"], b["대상 어르신"], b["주제 외국어"], b["주제 놀이·체험"]), (1, 1, 0, 1, 0))

    def test_books(self):
        self.base()
        with tempfile.TemporaryDirectory() as out:
            got, srcs, _ = self.f.run(out)
            rows = got["book_lists"]
            self.assertEqual(len(rows), 3)                                 # 같은 목록의 복본은 한 줄
            same = {r["책묶음"] for r in rows if "전설" in r["책이름"]}
            self.assertEqual(len(same), 1)
            self.assertEqual([r["기간"] for r in rows], ["2025-03", "2025", ""])
            self.assertIn("원천 ISBN 이 깨짐", rows[1]["표시"])
            self.assertIn("기간 모름", rows[2]["표시"])
            with open(os.path.join(out, "book_picks.csv"), encoding="utf-8-sig") as fh:
                p = list(csv.DictReader(fh))
            self.assertEqual([(r["책이름"], r["추천 지자체 수"], r["인기 지자체 수"], r["ISBN"]) for r in p], [("친구의 전설", "1", "1", "9788901251226")])

    def test_isbn_shared_by_books_is_dropped(self):
        rows = [dict(원천번호="1", 줄=i, 책이름=t, 저자=a, 출판사="가", ISBN="9788901251226", 표시="") for i, (t, a) in enumerate([("긴긴밤", "루리"), ("다시 역사의 쓸모", "최아무")])]
        self.assertEqual(len(T.group_books(rows)), 2)
        self.assertEqual({r["ISBN"] for r in rows}, {""})

    def test_usage_totals_are_not_doubled(self):
        self.base()
        with tempfile.TemporaryDirectory() as out:
            got, _, _ = self.f.run(out)
            rows = got["usage"]
            whole = [r for r in rows if r["줄구실"] == "관합계"]
            self.assertEqual([(r["관"], r["기간"], r["값"], r["도서관코드"]) for r in whole], [("중앙도서관", "2024", 510, "2060141070")])   # 합계 줄은 버리고 관마다 하나
            self.assertEqual(sum(r["값"] for r in rows if r["줄구실"] == "내역"), 510)
            self.assertEqual((whole[0]["국가통계 값"], whole[0]["국가통계 대비"]), ("500(2024)", 1.02))

    def test_usage_total_is_made_from_finest_parts(self):
        f = self.f
        f.add("15000008", "경기도 파주시_장서", "경기도 파주시", ["관", "구분", "총류", "문학", "기준일자"], [["중앙도서관", "일반", "10", "20", "2025-10-01"], ["중앙도서관", "아동", "1", "2", "2025-10-01"]])
        f.rules["이용"]["15000008"] = {"관": "관", "둘째칸": "구분", "주제칸": {"총류": "총류", "문학": "문학"}, "주제항목": ["장서수", "권", "그날 현재"]}
        f.rules["프로그램"] = f.rules["책목록"] = {}
        rows = f.run()[0]["usage"]
        t = [r for r in rows if r["줄구실"] == "관합계"]
        self.assertEqual([(r["값"], r["기간"]) for r in t], [(33, "2025-10")])       # 자료별 소계까지 더해 66 이 되지 않는다
        self.assertIn("내역(주제·자료)을 더한 값", t[0]["표시"])

    def test_loan_rows_are_only_counted(self):
        f = self.f
        f.add("15000009", "경기도 파주시_도서대출 정보", "경기도 파주시", ["관", "서명", "대출일"], [["중앙도서관", "비밀 책", "2025-01-02"], ["중앙도서관", "비밀 책", "2025-01-03"], ["중앙도서관", "비밀 책", ""]])
        f.rules["이용"]["15000009"] = {"관": "관", "줄세기": "대출일", "항목": "대출권수", "단위": "권", "성격": "그달"}
        rows = f.run()[0]["usage"]
        self.assertEqual([(r["기간"], r["값"]) for r in rows], [("2025-01", 2)])
        self.assertNotIn("비밀", json.dumps(rows, ensure_ascii=False))

    LECTURE = {"지역칸": "INSTT_NM", "주소칸": "EDC_RDNMADR", "하나라도": {"OPER_INSTITUTION_NM": "도서관(?!과)", "EDC_PLACE": "도서관"}, "관": "OPER_INSTITUTION_NM", "관꼴": "도서관$", "관글": "EDC_PLACE",
               "제목": "LCTRE_NM", "대상": "EDC_TRGET_TYPE", "정원": "PSNCPA", "시작": "EDC_START_DAY", "장소": "EDC_PLACE", "표시": "표준데이터"}

    def test_standard_lectures(self):
        self.base()
        f = self.f
        f.standard("15013110", "lifelong-lecture", "전국평생학습강좌표준데이터", ["INSTT_NM", "OPER_INSTITUTION_NM", "EDC_PLACE", "EDC_RDNMADR", "LCTRE_NM", "EDC_TRGET_TYPE", "PSNCPA", "EDC_START_DAY", "REFERENCE_DATE"], [
            ["경기도 부천시", "부천시립상동도서관", "세미나실", "경기도 부천시 상이로 12", "그림책 놀이터 모임", "유아 6~7세", "12", "2025-06-01", "2025-09-09"],         # 부천이 따로 낸 자료에도 있는 강좌
            ["경기도 부천시", "부천시립상동도서관", "세미나실", "경기도 부천시 상이로 12", "어르신 스마트폰", "어르신", "10", "2025-05-04", "2025-09-09"],
            ["경기도 부천시", "부천시평생학습센터", "상동도서관 지하 1층", "경기도 부천시 상이로 12", "정리 수납", "성인", "10", "2025-05-05", "2025-09-09"],            # 도서관은 장소뿐
            ["경기도 부천시", "부천시평생학습센터", "시민학습원", "경기도 부천시", "꽃꽂이", "성인", "10", "2025-05-05", "2025-09-09"],
            ["부산광역시 해운대구", "해운대구청 교육도서관과 평생교육팀", "구청", "", "요가", "성인", "10", "2025-05-05", "2025-09-09"],                               # '교육도서관과'는 도서관이 아님
            ["대구광역시교육청 대구광역시립서부도서관", "대구광역시립 서부도서관", "문화교실", "대구광역시 서구 평리로 250", "한글 서예", "성인", "20", "2025-05-06", "2025-09-09"]])
        f.rules["프로그램"]["15013110"] = self.LECTURE
        f.add("15000030", "경기도 부천시_도서관 행사", "경기도 부천시", ["제목", "날"], [["그림책 놀이터 모임", "2025-06-01"]])
        f.rules["프로그램"]["15000030"] = {"제목": "제목", "시작": "날"}
        with tempfile.TemporaryDirectory() as out:
            got, srcs, _ = f.run(out)
            rows = {r["제목"]: r for r in got["programs"] if r["원천번호"] == "15013110"}
            self.assertEqual(set(rows), {"그림책 놀이터 모임", "어르신 스마트폰", "정리 수납", "한글 서예"})
            self.assertEqual(rows["그림책 놀이터 모임"]["되풀이"], "15000030")            # 지자체가 낸 자료를 남기고 표준데이터 쪽을 되풀이로
            self.assertEqual((rows["어르신 스마트폰"]["관"], rows["어르신 스마트폰"]["도서관코드"], rows["어르신 스마트폰"]["기준일"]), ("부천시립상동도서관", "2060141012", "2025-09-09"))
            self.assertEqual((rows["정리 수납"]["관"], rows["정리 수납"]["표시"]), ("상동도서관", "표준데이터; " + T.PLACE_ONLY))
            self.assertEqual((rows["한글 서예"]["시도"], rows["한글 서예"]["시군구"], rows["한글 서예"]["시군구코드"]), ("대구광역시", "서구", "27170"))   # 교육청 자료는 주소에서
            with open(os.path.join(out, "programs_by_sigungu.csv"), encoding="utf-8-sig") as fh:
                t = {(r["시군구"], r["연도"]): r for r in csv.DictReader(fh)}
            self.assertEqual((t[("부천시", "2025")]["프로그램 수"], t[("부천시", "2025")]["표준데이터에서 온 수"]), ("4", "1"))   # 되풀이와 장소뿐인 강좌는 세지 않는다
            self.assertEqual(srcs["15013110"]["결과 줄 수"], 4)

    def test_short_library_names(self):
        f = self.f
        f.add("15000020", "경기도 부천시_문화강좌", "경기도 부천시", ["강좌명", "운영도서관", "시작"], [["그림 그리기", "행복한", "2026-01-05"], ["글쓰기", "약대 신나는가족", "2026-01-05"], ["영어", "상동도서관", "2026-01-05"], ["책 꾸러미 몽땅 대출 : 2월", "행복한", "2026-02-01"],
              ["2026년 2월 책꾸러미(전집) 대출 서비스", "행복한", "2026-02-01"]])
        f.rules["프로그램"]["15000020"] = {"관": "운영도서관", "관꼬리": "작은도서관", "관바꿈": {"약대 신나는가족": "약대신나는가족도서관"}, "제목": "강좌명", "시작": "시작"}
        self.assertEqual([r["관"] for r in f.run()[0]["programs"]], ["행복한작은도서관", "약대신나는가족도서관", "상동도서관"])

    def test_closed_days_count_only_whole_years(self):
        """쉬는 날 달력 세 가지 꼴 → 해마다의 휴관일수. 쉰 날이 없는 달이 있는 해는 빼고, 같은 날이 두 번 적혀도 한 번만 센다."""
        f = self.f
        full = [[f"2024-{m:02d}-01"] for m in range(1, 13)]
        f.add("15000040", "경기도 파주시_휴관일", "경기도 파주시", ["관", "날"], [["중앙도서관", d] for d, in full + full[:2] + [["2024-01-08"], ["2023-05-01"]]] + [["[폐관]옛도서관", d] for d, in full])
        f.rules["이용"]["15000040"] = {"관": "관", "휴관셈": {"날": "날"}, "버릴줄": {"관": "폐관"}}
        f.add("15000041", "경기도 부천시_정기휴관일", "경기도 부천시", ["관", "월", "날들"], [["상동도서관", f"2025-{m:02d}", "01, 05, 31"] for m in range(1, 13)])
        f.rules["이용"]["15000041"] = {"관": "관", "휴관셈": {"달": "월", "날들": "날들"}}
        f.add("15000042", "울산광역시 남구_휴관일", "울산광역시 남구", ["날", "도산", "신복"], [[d, "Y", "N"] for d, in full])
        f.rules["이용"]["15000042"] = {"휴관셈": {"날": "날", "관칸": {"도산": "도산도서관", "신복": "신복도서관"}}}
        got, srcs, _ = f.run()
        self.assertEqual([(r["관"], r["기간"], r["항목"], r["값"], r["줄구실"]) for r in got["usage"]],
                         [("중앙도서관", "2024", "휴관일수", 13, "관합계"), ("상동도서관", "2025", "휴관일수", 31, "관합계"), ("도산도서관", "2024", "휴관일수", 12, "관합계")])   # 31일이 없는 달의 31은 날이 아님
        self.assertIn("계획 포함", got["usage"][1]["표시"])
        self.assertIn("쉰 날이 없는 달이 있는 해", srcs["15000040"]["버린 줄"])

    def test_outreach_points(self):
        f = self.f
        f.add("15000050", "경기도 파주시_스마트도서관", "경기도 파주시", ["곳", "주소", "운영", "일반", "어린이", "설치", "맡은"], [
            ["야당역 대합실", "경기도 파주시 소리천로 10", "(평일)05:00~23:00+(주말)06:00~23:00+(공휴일)휴관", "310", "90", "2020-04-02", "파주시중앙도서관"], ["예약대출기 앞", "", "", "00:00", "5", "", ""], ["", "", "", "", "", "", ""]])
        f.rules["거점"] = {"15000050": {"구분": "스마트도서관", "구분표": [["예약대출기", "예약대출기"]], "장소칸": "곳", "소재지": "주소", "요일글": "운영", "권수": ["일반", "어린이"], "권수뜻": "적재수량", "연때": "설치", "맡은칸": "맡은"}}
        f.standard("15013109", "lbrry", "전국도서관표준데이터", ["INSTT_NM", "RDNMADR", "LBRRY_NM", "여는", "닫는", "쉬는날", "권"], [
            ["서울특별시 광진구", "서울특별시 광진구 1", "신림역 U-도서관", "00:00", "00:00", "일+공휴일", "112"], ["경기도 부천시", "경기도 부천시 2", "상동도서관", "09:00", "18:00", "", "9"]])
        f.rules["거점"]["15013109"] = {"지역칸": "INSTT_NM", "주소칸": "RDNMADR", "고를줄": {"LBRRY_NM": "U-도서관"}, "구분": "스마트도서관", "이름칸": "LBRRY_NM", "평일": ["여는", "닫는"], "공휴일": ["여는", "닫는"], "쉬는칸": "쉬는날", "권수": "권", "권수뜻": "자료수", "표시": "표준데이터"}
        f.add("15000051", "경기도 부천시_이동도서관 일정", "경기도 부천시", ["날", "글"], [
            ["2024-01-02", "옛 정류장 10:00~11:00"], ["2025-03-04", "창우 부영 APT15:00~16:30"], ["2025-03-11", "▶ 창우부영아파트(경로당 앞) 15:00~16:40"], ["2025-03-18", "*임시휴관*창우 부영 APT15:00~16:30"], ["2025-03-20", "10:00~11:00(정문)"]])
        f.rules["거점"]["15000051"] = {"구분": "이동도서관 정류장", "일정": {"날": "날", "글": "글", "버릴글": "휴관", "이날부터": "2025-01-01"}}
        with tempfile.TemporaryDirectory() as out:
            got, srcs, meta = f.run(out)
            a, b, bus, u = got["outreach"]
            self.assertEqual((a["평일"], a["주말"], a["공휴일"], a["권수"], a["권수 뜻"], a["연 때"], a["도서관코드"]), ("05:00~23:00", "06:00~23:00", "휴관", 400, "적재수량", "2020-04-02", "2060141070"))
            self.assertEqual((b["구분"], b["권수"], b["권수 뜻"], b["평일"]), ("예약대출기", "", "", ""))                 # '00:00' 은 권수가 아니므로 비운다
            self.assertEqual((u["시군구"], u["공휴일"], u["평일"]), ("광진구", "휴관", "00:00~00:00"))
            self.assertIn("하루 종일인지", u["표시"])
            self.assertEqual((bus["이름"], bus["장소"], bus["운영시간"], bus["첫날"], bus["마지막날"], bus["날수"], bus["서는 요일"]), ("창우부영아파트", "경로당 앞", "15:00~16:40", "2025-03-04", "2025-03-11", 2, ""))
            self.assertEqual(meta["표"]["outreach.csv"]["구분"], {"스마트도서관": 2, "예약대출기": 1, "이동도서관 정류장": 1})
            self.assertIn("권수←일반+어린이", srcs["15000050"]["짝지은 칸"])
            self.assertTrue(os.path.exists(os.path.join(out, "outreach.csv")))

    def test_date_in_three_columns(self):
        f = self.f
        f.add("15000060", "경기도 부천시_영화", "경기도 부천시", ["제목", "연도", "월", "일"], [["벨루와 친구들", "2026", "1", "11"], ["날 없음", "2026", "", ""]])
        f.rules["프로그램"]["15000060"] = {"제목": "제목", "연월일": ["연도", "월", "일"], "유형": "영화상영"}
        self.assertEqual([(r["시작일"], r["기간"]) for r in f.run()[0]["programs"]], [("2026-01-11", "2026-01"), ("", "")])

    def test_rooms(self):
        f = self.f
        f.add("15000021", "경기도 부천시_도서관 대관실", "경기도 부천시", ["도서관명", "대관실명", "면적", "최소", "최대", "요금"], [
            ["상동도서관", "세미나실", "44.45", "3", "10", "무료"], ["상동도서관", "미디어 창작실", "44.67", "1", "99", "무료"], ["상동도서관", "주차장", "900", "", "", "무료"]])
        f.add("15000022", "경기도 파주시_열람실", "경기도 파주시", ["관", "실", "좌석"], [["중앙도서관", "제1열람실", "644석(칸막이포함)"], ["중앙도서관", "노트북실", "최대 3석"]])
        f.standard("15013117", "facility-open", "전국공공시설개방정보표준데이터", ["INSTT_NM", "OPEN_LC_NM", "OPEN_FCLTY_NM", "OPEN_FCLTY_TYPE", "수", "유료", "요금", "RDNMADR", "REFERENCE_DATE"], [
            ["경기도 부천시", "상동도서관", "상동도서관 세미나실", "회의실", "10", "N", "0", "", "2025-09-09"], ["경기도 파주시", "파주시중앙도서관", "파주시중앙도서관 어울림터", "다목적실", "40", "Y", "(평일)30000원", "", "2025-09-09"],
            ["경기도 파주시", "파주시중앙도서관", "파주시중앙도서관", "기타", "400", "N", "", "", "2025-09-09"], ["경기도 파주시", "시민회관", "시민회관 강당", "강당", "40", "N", "", "", "2025-09-09"]])
        f.rules["공간"] = {
            "15000021": {"관": "도서관명", "공간": "대관실명", "넓이": "면적", "최소": "최소", "최대": "최대", "최대없음": 99, "유료": "요금", "구분": "모임·행사 공간", "빌림": "빌려줌"},
            "15000022": {"관": "관", "공간": "실", "좌석": "좌석"},
            "15013117": {"지역칸": "INSTT_NM", "주소칸": "RDNMADR", "하나라도": {"OPEN_LC_NM": "도서관"}, "관": "OPEN_LC_NM", "관꼴": "도서관$", "공간": "OPEN_FCLTY_NM", "종류": "OPEN_FCLTY_TYPE", "최대": "수", "유료": "유료", "요금": "요금", "빌림": "개방", "표시": "표준데이터"}}
        with tempfile.TemporaryDirectory() as out:
            f.run(out)
            with open(os.path.join(out, "rooms.csv"), encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
        self.assertEqual([(r["원천번호"], r["공간"], r["쓰임"], r["넓이(㎡)"], r["좌석"], r["최대인원"], r["유료"], r["되풀이"]) for r in rows], [
            ("15000021", "세미나실", "회의·동아리", "44.45", "", "10", "무료", ""), ("15000021", "미디어 창작실", "미디어·창작", "44.67", "", "", "무료", ""),
            ("15000022", "제1열람실", "열람", "", "644", "", "", ""), ("15000022", "노트북실", "열람", "", "", "", "", ""),
            ("15013117", "세미나실", "회의·동아리", "", "", "10", "무료", "15000021"), ("15013117", "어울림터", "강당·공연·다목적", "", "", "40", "유료", "")])
        self.assertEqual((rows[5]["요금"], rows[4]["요금"], rows[4]["도서관코드"]), ("(평일)30000원", "", "2060141012"))

    def test_private_loan_counts(self):
        self.base()
        f = self.f
        f.rules["비공개 이용"] = {"15111936": {"폴더": "loans", "지역": ["경기도", "부천시"], "관": "관", "기간": "달", "주제": "주제", "건수": "건수", "기준일": "2025-08-11", "가림": 5}}
        head = ["관", "달", "성별", "주제", "건수"]
        gz(os.path.join(f.d, "loans", "하나.csv.gz"), head, [["부천시립상동도서관", "2021-05", "0", "문학", "40"], ["부천시립상동도서관", "2021-05", "1", "문학", "2"], ["부천시립상동도서관", "2021-05", "1", "사화과학", "9"],
                                                       ["부천시립상동도서관", "2021-05", "1", "종교", "3"], ["숲속 작은도서관", "2021-05", "1", "종교", "4"]])
        gz(os.path.join(f.d, "loans", "칸 설명.csv.gz"), ["연번", "칸"], [["1", "관"]])
        places = T.Places([dict(zip(("시도", "시군구", "시군구코드"), c)) for c in CODES], [dict(zip(("도서관코드", "도서관명", "행정구역", "시군구"), n)) for n in NATION])
        loans = T.loan_counts(f.d, f.rules, places)
        self.assertEqual([(r["관"], r["나눔"], r["값"]) for r in loans], [("부천시립상동도서관", "", 54), ("부천시립상동도서관", "문학", 42), ("부천시립상동도서관", "사회과학", ""), ("부천시립상동도서관", "종교", ""),
                                                                  ("숲속작은도서관", "", ""), ("숲속작은도서관", "종교", "")])      # 3 만 가리면 54-42-9 로 알 수 있어 9 도 가린다
        got = T.build(f.d, f.rules, os.path.join(f.d, "codes.csv"), log=lambda *a: None) if f.run() else None
        with tempfile.TemporaryDirectory() as out:
            T.save(*got, out, os.path.join(out, "priv"), loans)
            self.assertEqual(sorted(os.listdir(os.path.join(out, "priv"))), ["programs.csv.gz", "usage_private.csv.gz"])
            with open(os.path.join(out, "usage.csv"), encoding="utf-8-sig") as fh:
                self.assertNotIn("15111936", fh.read())                       # 공개 표에는 한 줄도 없다
        with tempfile.TemporaryDirectory() as out:
            T.save(*got, out, None, loans)
            self.assertFalse([n for n in os.listdir(out) if "private" in n])       # --private 없이는 어디에도 쓰지 않는다

    def test_bad_license_changed_columns_and_broken_file(self):
        self.base()
        f = self.f
        f.add("15000010", "경기도 부천시_추천도서 둘", "경기도 부천시", ["책"], [["가나다"]], license="공공저작물 : 출처표시, 변경금지 (제 3유형)")
        f.rules["책목록"]["15000010"] = {"목록": "추천", "책": "책"}
        f.add("15000011", "경기도 부천시_도서관 강좌 셋", "경기도 부천시", ["새 강좌명"], [["가나다"]])
        f.rules["프로그램"]["15000011"] = {"제목": "강좌명"}
        f.add("15000012", "경기도 부천시_도서관 강좌 넷", "경기도 부천시", ["강좌명"], [["가나다"]])
        f.rules["프로그램"]["15000012"] = {"제목": "강좌명"}
        with open(os.path.join(f.d, "data", "15000012", "latest.csv.gz"), "wb") as fh:
            fh.write(b"broken")
        got, srcs, _ = f.run()
        self.assertTrue(srcs["15000010"]["까닭·주의"].startswith("이용조건"))
        self.assertIn("강좌명", srcs["15000011"]["까닭·주의"])
        self.assertTrue(srcs["15000012"]["까닭·주의"].startswith("칸이 바뀌었거나"))
        self.assertFalse({"15000010", "15000011", "15000012"} & {r["원천번호"] for rows in got.values() for r in rows})
        self.assertTrue(got["programs"])                                   # 나머지는 끝까지 만든다


def rules_ok(kind, rule):
    """책 지은이는 서지 정보라 사람 칸으로 보지 않는다."""
    return [rule.get("저자")] if kind == "책목록" else []


class TestRules(unittest.TestCase):
    def test_real_rules_are_well_formed(self):
        rules = T.load_json(T.RULES)
        seen = [pk for k in ("프로그램", "책목록", "이용", "공간", "거점", "안 씀") for pk in rules[k]]
        self.assertEqual(len(seen), len(set(seen)))                        # 한 자료는 한 곳에만
        for pk, r in rules["프로그램"].items():
            self.assertIn("제목", r, pk)
            for k, v in r.items():
                self.assertNotRegex(str(v) if k in T.NEED else "", r"강사(?:명)?$|성명|전화|연락처", pk)
        for pk, r in rules["책목록"].items():
            self.assertIn(r["목록"], ("추천", "인기대출", "교과연계"), pk)
            self.assertIn("책", r, pk)
        for pk, r in rules["공간"].items():
            self.assertIn("공간", r, pk)
        for pk, r in rules["거점"].items():
            self.assertTrue(r.get("구분") and (r.get("이름칸") or r.get("장소칸") or r.get("일정")), pk)
            self.assertEqual(bool(r.get("권수") or r.get("권수글")), bool(r.get("권수뜻")), pk)      # 권수가 무엇을 센 것인지 늘 적는다
        for k in ("프로그램", "책목록", "이용", "공간", "거점"):
            for pk, r in rules[k].items():
                self.assertFalse([c for c in T.columns_of(r) if T.personal.is_person_col(c) and c not in rules_ok(k, r)], pk)   # 사람 칸을 쓰지 않는다
        self.assertFalse(set(rules["비공개 이용"]) & {pk for k in ("프로그램", "책목록", "이용", "공간", "거점") for pk in rules[k]})      # 비공개로 정한 자료는 공개 표에 넣지 않는다
        units = {}
        for pk, r in rules["이용"].items():
            for one in (r.get("표") or {"": r}).values():
                for _, item, unit, _ in one.get("값칸", []):
                    units.setdefault(item, set()).add(unit)
        self.assertEqual({k: v for k, v in units.items() if len(v) > 1}, {})   # 한 항목은 한 단위

    def test_no_files_folder(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(T.main(["--files", d, "--out", os.path.join(d, "o")]), 1)
            self.assertFalse(os.path.exists(os.path.join(d, "o")))

    def test_no_standard_folder(self):
        """culture-standard 를 못 받으면 반쪽 표로 앞선 결과를 덮지 않는다."""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data"))
            open(os.path.join(d, "data", "_state.csv"), "w").close()
            self.assertEqual(T.main(["--files", d, "--standard", os.path.join(d, "없음"), "--out", os.path.join(d, "o")]), 1)
            self.assertFalse(os.path.exists(os.path.join(d, "o")))


if __name__ == "__main__":
    unittest.main()
