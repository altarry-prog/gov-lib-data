"""개인정보 규칙(2026-12-23 사용자 결정: 개인정보는 비공개 자료에만). 이름·번호는 모두 지어낸 것."""
import csv, gzip, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import culture_api as ca, file_bulk as FB, personal as P, private_move as PM, standard as ST
from test_file_bulk import LIST, get, post


def rules_file(d, section, key, rule):
    p = os.path.join(d, "rules.json")
    json.dump({"자료": {section: {key: rule}}}, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def folder(d, pk, cols, rows, **meta):
    f = os.path.join(d, pk)
    os.makedirs(f)
    FB.write_clean(f, cols, rows)
    json.dump({"자료": "시험", "원본": f"Release 첨부 {pk}.csv", "건수": len(rows), "남긴 칸": cols, "뺀 칸": [], "정리본 크기": 1, **meta},
              open(os.path.join(f, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
    return f


def meta(f):
    return json.load(open(os.path.join(f, "meta.json"), encoding="utf-8"))


def table(f):
    return list(csv.DictReader(gzip.open(os.path.join(f, "latest.csv.gz"), "rt", encoding="utf-8-sig", newline="")))


class TColumns(unittest.TestCase):
    def test_person_columns(self):
        for c in ("예약자명", "요청자", "대표", "대표명", "대 표 자", "소 유 자", "강 사", "지도자", "소유권자", "위원명", "해설사", "기증자명", "주지명(법명)",
                  "사용자아이디", "유저아이디", "회원번호", "수첩번호", "가상고객번호", "수정자 아이디", "BC_USER_ID", "tch_name", "owNm", "FNDR_NM", "개인정보책임자"):
            self.assertTrue(P.is_person_col(c), c)

    def test_board_writer_columns(self):
        """2026-12-26: 누리집 게시물 표에 글을 올리고 고친 직원 이름이 남아 있었다"""
        for c in ("게시자이름", "게시자명", "게시자아이디", "수정자이름", "수정자명", "수정자", "내부결재자", "답변자명", "회원 고유 번호", "참여자식별자"):
            self.assertTrue(P.is_person_col(c), c)
        for c in ("게시물 고유 번호", "게시일자", "수정일시", "게시판명", "수정자료", "결재일자", "참여자수"):
            self.assertFalse(P.is_person_col(c), c)

    def test_harmless_columns_stay(self):
        for c in ("지도자수", "해설사유무", "해설사 명칭", "회원수", "콘텐츠아이디", "상품아이디", "담당부서", "대표전화여부", "대표작", "사용자수", "교수학습자료", "위원회명",
                  "관리기관", "관리책임자", "도서관명", "주지사항", "연구과제명", "이용자수", "강사수", "신청기간", "참가자 수"):
            self.assertFalse(P.is_person_col(c), c)

    def test_no_hyphen_mobile_and_phone_columns(self):
        r = ca.clean_row({"설명": "문의 " + "010" + "99998888", "pbrncInqryTlphnNo": "1", "MNAGN_TLNO": "2", "번호": "2" + "010" + "999988881"})
        self.assertEqual(r, {"설명": "문의 [전화 지움]", "번호": "2" + "010" + "999988881"})


class TValues(unittest.TestCase):
    def test_name_shapes(self):
        for v in ("홍길동", "홍 길 동", "재단(홍길동)", "문중 대표 홍길동", "홍길동, 김갑순"):
            self.assertTrue(P.name_like(v), v)
        for v in ("강릉시", "남동구", "전시관", "문화원", "전주이씨 덕양군파", "홍○○", "홍*동", "(주)오디컴", "신장동 행정복지센터", "충청남도 공주시 신풍동", "소나무 작은도서관", "개인", ""):
            self.assertFalse(P.name_like(v), v)

    def test_hide_keeps_organizations(self):
        self.assertEqual(P.hide_names("홍길동"), "")
        self.assertEqual(P.hide_names("가나재단(홍길동,김갑순)"), "가나재단([이름 지움],[이름 지움])")
        self.assertEqual(P.hide_names("(주)오디컴 홍길동"), "(주)오디컴 [이름 지움]")
        self.assertEqual(P.hide_names("강릉시"), "강릉시")

    def test_lecturer_in_title(self):
        self.assertEqual(P.hide_in_title("요가(월수)홍길동"), "요가(월수)[이름 지움]")
        self.assertEqual(P.hide_in_title("수영 신기초"), "수영 신기초")


class TApply(unittest.TestCase):
    def test_mixed_column(self):
        many = [{"시설": str(i), "관리자": v} for i, v in enumerate(["홍길동", "김갑순", "이을남", "강릉시"])]
        out, gone, why = P.apply("file_bulk", "0", many)
        self.assertEqual((gone, why, list(out[0])), (["관리자"], "", ["시설"]))
        one = [{"관리자": v} for v in ["홍길동", "강릉시", "동해시", "속초시", "삼척시", "태백시"]]
        out, gone, _ = P.apply("file_bulk", "0", one)
        self.assertEqual((gone, out[0]["관리자"], out[1]["관리자"]), ([], "", "강릉시"))
        orgs = [{"관리자": "강릉시"}]
        self.assertIs(P.apply("file_bulk", "0", orgs)[0], orgs)

    def test_one_row_per_person_is_withheld(self):
        self.assertEqual(P.apply("file_bulk", "0", [{"성별": "여", "생년": "1990", "대출일": "2025-01-01"}])[0], [])
        self.assertEqual(len(P.apply("file_bulk", "0", [{"성별": "여", "연령대": "20대", "인원수": "30"}])[0]), 1)   # 집계표는 그대로

    def test_guess_people_and_ids(self):
        """규칙에 없는 새 칸이라도 값이 거의 다 사람 이름이면 뺀다. 지은이·땅 이름·기관 이름 칸은 둔다. 주민번호 꼴은 글 속에서도 지운다."""
        names = [a + b for a in ("김", "이", "박", "최") for b in ("가람", "나래", "다온")]
        rows = [{"맡은이": n, "저자": n, "행정동": n, "기관": f"{n[1:]}도서관", "FTR_USR": n, "제목": "책"} for n in names]
        out, gone, why = P.apply("file_bulk", "없는번호", rows)
        self.assertEqual((sorted(gone), why, sorted(out[0])), (["FTR_USR", "맡은이"], "", ["기관", "저자", "제목", "행정동"]))
        self.assertEqual(P.guess_people(["맡은이"], rows[:7]), [])        # 이름이 몇 안 되면 짐작하지 않는다
        self.assertEqual(ca.scrub("글쓴이 6401" + "15-1234567 씀"), "글쓴이 [번호 지움] 씀")
        self.assertEqual(ca.scrub("법인 1101" + "11-1234567"), "법인 1101" + "11-1234567")

    def test_catalog_file(self):
        d = json.load(open(P.RULES, encoding="utf-8"))
        for sec, items in d["자료"].items():
            for k, r in items.items():
                self.assertTrue(set(r) <= {"통째로 비공개", "뺄 칸", "이름만 지울 칸", "제목 속 이름 지울 칸", "휴대전화 지울 칸", "사람 표 아님", "이름 칸은 명칭"}, (sec, k))
        self.assertTrue(P.rules("file_bulk", "15111938")["통째"])


class TFileBulk(unittest.TestCase):
    def test_sweep_published_files(self):
        with tempfile.TemporaryDirectory() as d:
            a = folder(d, "1", ["아이디", "책"], [{"아이디": "x1", "책": "가"}])
            b = folder(d, "2", ["사용자아이디", "곳"], [{"사용자아이디": "x1", "곳": "가"}])
            c = folder(d, "3", ["도서관명"], [{"도서관명": "가"}])
            e = folder(d, "4", ["예약자명"], [{"예약자명": "홍길동"}], 원본="")
            before = open(os.path.join(c, "latest.csv.gz"), "rb").read()
            rp = rules_file(d, "file_bulk", "1", {"통째로 비공개": "한 사람의 이용 기록"})
            self.assertEqual([FB.personal_sweep(x, os.path.basename(x), "2026-12-23", rp) for x in (a, b, c, e)], [True, True, False, False])
            self.assertFalse(os.path.exists(os.path.join(a, "latest.csv.gz")))
            m = meta(a)
            self.assertEqual((m["정리본"], m["비공개로 옮김"]["파일"], m["건수"], "남긴 칸" in m), ("공개 안 함", "1.csv", 1, False))
            self.assertEqual((table(b), meta(b)["남긴 칸"], meta(b)["뺀 칸"]), ([{"곳": "가"}], ["곳"], ["사용자아이디"]))
            self.assertEqual(open(os.path.join(c, "latest.csv.gz"), "rb").read(), before)
            self.assertFalse(any(FB.personal_sweep(x, os.path.basename(x), "2026-12-24", rp) for x in (a, b, c)))   # 두 번째는 바뀔 것 없음

    def test_rescrub_published_text(self):
        """2026-12-28: 이미 공개된 표의 글 속 +82·080 전화를 다시 받지 않고 한 번만 지운다"""
        with tempfile.TemporaryDirectory() as d:
            a = folder(d, "1", ["곳", "글"], [{"곳": "가", "글": "Tel +82-41-000-" + "0000 끝"}, {"곳": "나", "글": "없음"}])
            b = folder(d, "2", ["글"], [{"글": "전화 없음"}])
            before = open(os.path.join(b, "latest.csv.gz"), "rb").read()
            self.assertEqual([FB.rescrub(x, "2026-12-28") for x in (a, b, os.path.join(d, "없는 폴더"))], [True, False, False])
            self.assertEqual(table(a), [{"곳": "가", "글": "Tel [전화 지움] 끝"}, {"곳": "나", "글": "없음"}])
            self.assertEqual((meta(a)["건수"], meta(a)["남긴 칸"], meta(a)["개인정보 정리한 날"], "개인정보 정리한 날" in meta(b)), (2, ["곳", "글"], "2026-12-28", False))
            self.assertEqual(open(os.path.join(b, "latest.csv.gz"), "rb").read(), before)
            self.assertFalse(FB.rescrub(a, "2026-12-29"))   # 두 번째는 표를 열지 않음

    def test_run_withholds_and_keeps_raw(self):
        old = P._cache.get(P.RULES)
        P._cache[P.RULES] = {"자료": {"file_bulk": {"1001": {"통째로 비공개": "시험"}}}}
        try:
            with tempfile.TemporaryDirectory() as d:
                out, raw = os.path.join(d, "data"), os.path.join(d, "raw")
                s = FB.run(out, raw, "K", get=get, post=post, rows=LIST, today="2026-12-23", log=lambda *a: None, delay=0)
                self.assertEqual(s["받은 자료"], 2)
                self.assertFalse(os.path.exists(os.path.join(out, "1001", "latest.csv.gz")))
                self.assertTrue(os.path.exists(os.path.join(raw, "1001.csv")))
                self.assertEqual((meta(os.path.join(out, "1001"))["상태"], meta(os.path.join(out, "1001"))["정리본"]), ("성공", "공개 안 함"))
                self.assertEqual(FB.run(out, raw, "K", get=get, post=post, rows=LIST, today="2026-12-24", log=lambda *a: None, delay=0)["이번에 본 것"], 0)
        finally:
            P._cache[P.RULES] = old if old is not None else json.load(open(P.RULES, encoding="utf-8"))


class TOthers(unittest.TestCase):
    def test_culture_api_save(self):
        job = {"id": "t", "name": "시험", "kind": "facility", "key": "X", "src": "s"}
        with tempfile.TemporaryDirectory() as d:
            m = ca.save(job, {"상태": "성공", "rows": [{"곳": "가", "owNm": "홍길동"}], "fields": ["곳", "owNm"]}, root=d, today="2026-12-23")
            self.assertEqual((m["남긴칸"], m["버린칸"]), (["곳"], ["owNm"]))
            m = ca.save(job, {"상태": "성공", "rows": [{"성별": "여", "생년": "1990"}], "fields": ["성별", "생년"]}, root=d, today="2026-12-24")
            self.assertEqual((m["정리본"], os.path.exists(os.path.join(d, "t", "list.csv"))), ("공개 안 함", False))

    def test_standard_keeps_full_table_for_private(self):
        s = {"slug": "lifelong-facility", "name": "시험", "pk": "1", "src": "s", "tn": "t"}
        rows = [{"FLCT_NM": "가학원", "FNDR_NM": "홍길동"}]
        with tempfile.TemporaryDirectory() as d:
            m = ST.write(s, {"rows": rows, "total": 1, "note": "", "status": "성공"}, os.path.join(d, "o"), "2026-12-23", os.path.join(d, "raw"))
            self.assertEqual((m["남긴칸"], m["버린칸"]), (["FLCT_NM"], ["FNDR_NM"]))
            full = list(csv.DictReader(gzip.open(os.path.join(d, "raw", "standard-lifelong-facility.csv.gz"), "rt", encoding="utf-8-sig", newline="")))
            self.assertEqual(full, rows)
            ST.write(dict(s, slug="x"), {"rows": [{"A": "1"}], "total": 1, "note": "", "status": "성공"}, os.path.join(d, "o"), "2026-12-23", os.path.join(d, "raw"))
            self.assertEqual(os.listdir(os.path.join(d, "raw")), ["standard-lifelong-facility.csv.gz"])

    def test_private_move_reason(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "catalog")); os.makedirs(os.path.join(d, "data", "a"))
            json.dump({"더 옮길 자료": ["data/a"], "개인정보로 옮길 자료": {"data/a": "강사 이름"}}, open(os.path.join(d, "catalog", "private_move.json"), "w", encoding="utf-8"))
            for n in ("list.csv", "by_sigungu.csv"):
                open(os.path.join(d, "data", "a", n), "w").write("x")
            json.dump({}, open(os.path.join(d, "data", "a", "meta.json"), "w"))
            PM.prune("data/a", root=d)
            self.assertIn("강사 이름", json.load(open(os.path.join(d, "data", "a", "meta.json"), encoding="utf-8"))["비공개로 옮김"]["까닭"])


if __name__ == "__main__":
    unittest.main()
