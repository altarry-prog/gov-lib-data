import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import index_cols as X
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
            self.assertTrue(all("갱신 주기" in r and "다음 갱신" in r for r in idx["자료"]))   # 2026-12-16
            self.assertIn("도서관·독서", open(os.path.join(root, "catalog/coverage.md"), encoding="utf-8").read())


class TNotRegion(unittest.TestCase):
    """2026-12-25: 시도 칸에 외국어 주소·번지·누리집 주소가 온 줄이 한 표의 70%(141,130줄)였다. 싣지 않고 수만 적는다."""

    def test_only_korean_region_names(self):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/population/by_sigungu.csv"), "시도,시군구,행정기관코드,총인구\n전라남도,목포시,4611000000,200000\n")
            w(os.path.join(root, "data/eat/by_sigungu.csv"),
              "시도,시군구,값\n전남,목포시,3\n\"5,\",Hadang-ro,1\n全南道康津郡,(미상),1\nhttp://a.kr/1,(미상),1\n강원도,없는군,1\n?전남,목포시,2\n")
            w(os.path.join(root, "data/eat/meta.json"), json.dumps({"자료": "식당", "상태": "성공"}))
            U.run(root, today="2026-12-25", log=lambda *a: None)
            rows, un = (list(csv.DictReader(open(os.path.join(root, "data/unified", n), encoding="utf-8-sig"))) for n in ("by_sigungu.csv", "unmatched.csv"))
            self.assertEqual([(r["시군구"], r["값"]) for r in rows if r["자료id"] == "eat"], [("목포시", "5"), ("없는군", "1")])   # 시도에 군더더기가 붙어도 코드가 맞으면 버리지 않고 더한다(2026-12-29)
            self.assertEqual({(u["시도"], u["줄 수"]) for u in un}, {(U.NOT_REGION[0], "3"), ("강원특별자치도", "1")})


class TGuRows(unittest.TestCase):
    """2026-12-25: 시 전체 줄과 구 줄이 함께 있는 자료, 항목 이름이 다른 칸에 있는 자료."""

    def test_city_row_only_and_item_column(self):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/population/by_sigungu.csv"),
              "시도,시군구,행정기관코드,총인구\n경기도,부천시,4119000000,5\n경기도,고양시,4128000000,5\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"기준연월": "202609"}))
            body = "시도,시군구,값\n경기도,부천시,10\n경기도,부천시 원미구,7\n경기도,부천시 소사구,6\n경기도,고양시 덕양구,3\n경기도,고양시 일산동구,4\n"
            for n in ("visit", "count"):
                w(os.path.join(root, f"data/{n}/by_sigungu.csv"), body)
                w(os.path.join(root, f"data/{n}/meta.json"), json.dumps({"자료": n}))
            w(os.path.join(root, "data/ind/by_sigungu.csv"), "시도,시군구,지표,값\n경기도,부천시,관 수,2\n경기도,부천시,좌석 수,9\n")
            w(os.path.join(root, "data/ind/meta.json"), json.dumps({"자료": "숫자 표"}))
            w(os.path.join(root, "catalog/meta_fill.json"), json.dumps({"폴더": {"visit": {"구 줄 빼기": True}, "ind": {"항목 칸": "지표"}}}))
            U.run(root, today="2026-12-25", log=lambda *a: None)
            rows = list(csv.DictReader(open(os.path.join(root, "data/unified/by_sigungu.csv"), encoding="utf-8-sig")))
            got = lambda n: [(r["시군구"], r["값"]) for r in rows if r["자료id"] == n]
            self.assertEqual(got("visit"), [("부천시", "10"), ("고양시", "7")])   # 시 줄이 없는 고양은 구 줄을 더함(2026-12-26)
            self.assertEqual(got("count"), [("부천시", "23"), ("고양시", "7")])   # 센 표는 시·구 줄을 더해 한 줄
            self.assertEqual({r["항목"]: r["값"] for r in rows if r["자료id"] == "ind"}, {"관 수": "2", "좌석 수": "9"})


class TFold(unittest.TestCase):
    """2026-12-26: 이름을 맞춘 뒤 한 시군구가 여러 줄이 되지 않는다(등록장애인 부천 세 줄)."""
    B = [("부천시 원미구", "17534"), ("부천시 소사구", "11301"), ("부천시 오정구", "8558")]
    GU = {("경기도", "부천시"): [{"부천시 원미구", "부천시 소사구", "부천시 오정구"}], ("인천광역시", "제물포구"): [{"중구", "동구"}]}

    def go(self, pairs, item="인원 · 합계", unit="명", whole=None, sido="경기도", sgg="부천시", tally=None):
        block = [({"시도": sido, "시군구": sgg, "시군구코드": "1", "항목": item, "기준일": "2025", "값": v}, (sido, n), unit, True) for n, v in pairs]
        return [r["값"] for r in U.fold(block, whole, tally)]

    def test_sum_only_when_all_gu(self):
        t = {}
        self.assertEqual(self.go(self.B, whole=self.GU, tally=t), ["37393"])
        self.assertEqual(t, {"더해서 한 줄이 된 줄": 3})
        self.assertEqual(self.go(self.B[:2], whole=self.GU), [])       # 통계표에서 구가 모자라면 시 값이 아니다
        self.assertEqual(self.go(self.B[:1], whole=self.GU), [])
        self.assertEqual(self.go(self.B[:2]), ["28835"])                # 센 표는 없는 구가 0
        self.assertEqual(self.go([("부천시", "37393")], whole=self.GU), ["37393"])

    def test_rates_are_not_summed(self):
        for item, unit in (("재정자립도: 재정자립도(세입과목개편후)", "%"), ("1인가구비율: 1인가구비율 (A÷B×100)", ""), ("교통문화지수: 지수 · 계", "점"),
                           ("유아 천명당 보육시설수: 유아 천명당 보육시설수 (A÷B×1000)", "")):
            self.assertEqual(self.go([("중구", "3.1"), ("동구", "4.2")], item, unit, self.GU, "인천광역시", "제물포구"), [], item)
        self.assertEqual(self.go([("중구", "3"), ("동구", "4")], "유아 천명당 보육시설수: 보육시설 (A)", "개", self.GU, "인천광역시", "제물포구"), ["7"])
        self.assertEqual(self.go([("부천시", "5.0"), ("부천시 원미구", "4.0")], "참여율", "%"), ["5.0"])
        self.assertTrue(U.additive("법률 수") and U.additive("공립 초중고 학교 수") and U.additive("도서관 연면적 합(㎡)"))

    def test_city_total_same_place_and_text(self):
        self.assertEqual(self.go(self.B + [("부천시", "37393")]), ["37393"])   # 시 줄이 이미 품은 합
        self.assertEqual(self.go([("부천시", "1"), ("부천시", "1")]), ["1", "1"])   # 원천이 같은 곳을 두 번 적은 것은 까닭을 모르므로 그대로
        self.assertEqual(self.go([("부천시 원미구", "약 3"), ("부천시 소사구", "4")]), ["약 3", "4"])

    def test_sido_in_sgg(self):
        self.assertEqual(U.norm_sgg("대구광역시", "대구광역시 중구"), "중구")
        self.assertEqual(U.norm_sgg("경기도", "부천시 원미구"), "부천시")
        self.assertEqual(U.norm_sgg("인천광역시", "인천광역시 서구"), "서해구")
        self.assertEqual(U.norm_sgg("경기도", "광주시"), "광주시")
        self.assertEqual(U.norm_sgg("제주특별자치도", "제주도 일원"), "제주도 일원")


class TPrivate(unittest.TestCase):
    """2026-12-23 H42: 비공개 판정 자료의 값은 공개 시군구 표에 들어가지 않는다(값은 지어낸 것)."""

    def test_private_values_left_out(self):
        head = "시도,시군구,항목,값\n"
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as other:
            w(os.path.join(root, "data/population/by_sigungu.csv"), "시도,시군구,행정기관코드,총인구\n경기도,부천시,4119000000,5\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"기준연월": "202609"}))
            w(os.path.join(root, "catalog/private_move.json"), json.dumps(
                {"옮길 판정": ["협의 필요"], "더 옮길 자료": ["data/listed"], "용량으로 옮길 자료": ["data/bigone"]}))
            w(os.path.join(root, "catalog/license_rules.json"), json.dumps({"규칙": [{"자료id": "^data/judged$", "판정": "협의 필요"}]}))
            metas = {"open": {"자료": "공개"}, "listed": {"자료": "목록에 든 것"}, "judged": {"자료": "판정된 것"},
                     "moved": {"자료": "옮긴 것", "비공개로 옮김": {"곳": "x"}},
                     "stays": {"자료": "그대로 두는 것", "비공개로 옮김": {"그대로 둠": "사용자 결정"}},
                     "bigone": {"자료": "용량만", "비공개로 옮김": {"까닭": "용량"}}}
            for name, m in metas.items():
                w(os.path.join(root, f"data/{name}/by_sigungu.csv"), head + f"경기도,부천시,SECRET-{name},7\n")
                w(os.path.join(root, f"data/{name}/meta.json"), json.dumps(m))
            w(os.path.join(other, "data/listed/by_sigungu.csv"), head + "경기도,부천시,other,7\n")   # 다른 저장소의 같은 이름은 상관없음
            w(os.path.join(other, "data/listed/meta.json"), json.dumps({"자료": "다른 저장소"}))
            U.run(root, others=[("culture-files", other)], today="2026-12-23", log=lambda *a: None)
            text = open(os.path.join(root, "data/unified/by_sigungu.csv"), encoding="utf-8-sig").read()
            rows = list(csv.DictReader(text.splitlines()))
            self.assertEqual({(r["저장소"], r["자료id"]) for r in rows},
                             {("gov-lib-data", n) for n in ("open", "stays", "bigone", "population")} | {("culture-files", "listed")})
            idx = {(r["저장소"], r["폴더"]): r for r in json.load(open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8"))["자료"]}
            row = idx[("gov-lib-data", "data/listed")]     # 색인에는 남는다
            self.assertEqual((row["코드 붙은 줄"], row["공간 단위"]), (0, idx[("gov-lib-data", "data/open")]["공간 단위"]))
            self.assertEqual(idx[("gov-lib-data", "data/moved")]["비공개로 옮김"], "예")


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
        self.assertEqual(U.field_of("충청북도_아키비움_충북도지 목록 15154898"), ["국가유산·기록"])               # 2026-12-29
        self.assertEqual(U.field_of("강원특별자치도_강원상품권 15033669"), ["문화 밖·기타"])
        self.assertEqual(U.field_of("인천광역시_인천데이터포털_공공시설개방정보 15175276"), ["문화시설·공간"])
        # 2026-12-30: '학교회계'의 '교회', '나라장터'의 '장터'를 종교·관광으로 잡지 않음
        self.assertEqual(U.field_of("학교알리미 학생수·방과후학교·학교회계(학교마다) schoolinfo"), ["평생학습·인문", "대상 인구·지역 기초"])
        self.assertIn("대상 인구·지역 기초", U.field_of("시군구 프로필(KOSIS 지방지표·닮은 시군구) region_profile"))   # 2027-01-02
        self.assertEqual(U.field_of("나라장터 용역 과업지시서·제안요청서 원문 g2b_docs"), ["재정·정책"])
        self.assertEqual(U.field_of("어느시_교회 현황"), ["종교·국어"])
        self.assertEqual(U.field_of("어느군_오일장터 현황"), ["생활문화·축제·관광"])


class TCountFill(unittest.TestCase):
    """2026-12-19 목록 세션: meta 에 건수가 없으면 meta_fill '건수 칸'(정수만)을 건수로 — 변경 기록이 크게 준 자료를 잡게."""
    def test_count_from_fill_key(self):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/population/by_sigungu.csv"), "시도,시군구,행정기관코드,총인구\n경기도,부천시,4119000000,750000\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"수집일": "2026-11-29"}))
            w(os.path.join(root, "data/clip/meta.json"), json.dumps({"자료": "게시판", "받은 첨부": 255, "상태": "일부"}))
            w(os.path.join(root, "data/kopis/meta.json"), json.dumps({"자료": "공연", "건수": 7, "받은 첨부": 3}))
            w(os.path.join(root, "data/sgis/meta.json"), json.dumps({"자료": "격자", "연도별 줄": {"2024": 1}}))
            w(os.path.join(root, "catalog/meta_fill.json"), json.dumps({"폴더": {
                "clip": {"건수 칸": "받은 첨부"}, "kopis": {"건수 칸": "받은 첨부"}, "sgis": {"건수 칸": "연도별 줄"}}}))
            U.run(root, today="2026-12-19", log=lambda *a: None)
            idx = {r["폴더"]: r for r in json.load(open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8"))["자료"]}
            self.assertEqual(idx["data/clip"]["건수"], 255)
            self.assertEqual(idx["data/kopis"]["건수"], 7)     # meta 건수가 먼저
            self.assertEqual(idx["data/sgis"]["건수"], "")     # 표 모양은 쓰지 않음

    def test_repo_fill_keys_exist(self):
        """저장소 meta_fill 의 '건수 칸'이 그 폴더 meta 에 정수로 있다(수집기가 칸 이름을 바꾸면 알게)."""
        fill = U.load_fill()
        bad = []
        for f, v in fill.items():
            k = v.get("건수 칸")
            p = os.path.join(U.ROOT, "data", f, "meta.json")
            if k and os.path.exists(p):
                m = json.load(open(p, encoding="utf-8-sig"))
                if not isinstance(X.count_at(m, k), int):   # 2026-12-24: 안쪽 길·목록도
                    bad.append((f, k))
        self.assertEqual(bad, [])


class TRefresh(unittest.TestCase):
    """2026-12-16 목록 세션: 색인 '갱신 주기'·'다음 갱신' 칸."""
    def test_cron_grade_and_next(self):
        import datetime as dt
        import unify as U
        now = dt.datetime(2026, 12, 15, 21, 0, tzinfo=dt.timezone.utc)   # 한국 12-16(수) 06:00
        self.assertEqual(U.cron_grade("41 19 3 * *"), "매월")
        self.assertEqual(U.cron_grade("41 21 * * 1"), "매주")
        self.assertEqual(U.cron_grade("10 */4 * * *"), "매일")
        self.assertEqual(U.cron_next("41 19 3 * *", now), "2027-01-04")    # 3일 19:41 UTC = 4일 한국
        self.assertEqual(U.cron_next("41 21 * * 1", now), "2026-12-22")    # 월 21:41 UTC = 화 한국
        self.assertEqual(U.cron_next("17 21 * * 0", now), "2026-12-21")    # 일 21:17 UTC = 월 한국
        self.assertEqual(U.cron_next("41 17 * * *", now), "2026-12-17")
        self.assertEqual(U.cron_next("30 21 * * *", now), "2026-12-16")    # 오늘 21:30 UTC 이 아직 안 옴
        self.assertEqual(U.cron_next("bad", now), "")

    def test_rules_first_match_and_repo(self):
        import datetime as dt
        import unify as U
        now = dt.datetime(2026, 12, 15, 21, 0, tzinfo=dt.timezone.utc)
        ref = {"규칙": [{"저장소": "culture-files", "폴더": ".*", "워크플로": "file-bulk", "주기": "수시(이어 받기)", "다음": False},
                        {"폴더": "^clip$", "워크플로": "clip-boards"},
                        {"폴더": "^libsta$", "워크플로": "culture-stats", "주기": "연 1회", "다음": False}],
               "cron": {"file-bulk": "40 */2 * * *", "clip-boards": "41 19 3 * *", "culture-stats": "20 */6 * * *"}}
        self.assertEqual(U.refresh_of("culture-files", "data/15156828", ref, now), ("수시(이어 받기)", "", "file-bulk"))
        self.assertEqual(U.refresh_of("gov-lib-data", "data/clip", ref, now), ("매월", "2027-01-04", "clip-boards"))
        self.assertEqual(U.refresh_of("gov-lib-data", "data/libsta", ref, now), ("연 1회", "", "culture-stats"))
        self.assertEqual(U.refresh_of("gov-lib-data", "data/없는것", ref, now), ("미정", "", ""))
        self.assertEqual(U.refresh_of("culture-standard", "data/clip", ref, now), ("미정", "", ""))   # 저장소 없는 규칙은 gov-lib-data 만

    def test_repo_rules_cover_every_index_row(self):
        import unify as U
        ref = U.load_refresh()
        self.assertTrue(ref["규칙"])
        self.assertTrue(all(ref["cron"].values()), [k for k, v in ref["cron"].items() if not v])   # 규칙의 워크플로가 모두 있음
        idx = json.load(open(os.path.join(os.path.dirname(__file__), "..", "catalog", "all_index.json"), encoding="utf-8"))
        und = [r["폴더"] for r in idx["자료"] if U.refresh_of(r["저장소"], r["폴더"], ref, __import__("datetime").datetime.now(__import__("datetime").timezone.utc))[0] == "미정"]
        self.assertLessEqual(len(und), 20, und[:20])   # 새 폴더가 생기면 규칙에 더한다(목록 세션). 몇 개는 다음 목록 세션까지 봐줌


class TBundleAndFill(unittest.TestCase):
    """2026-12-17 목록 세션: 묶음 폴더는 하위 폴더마다 한 줄, meta 빈 이름·표 모양 원천은 meta_fill 로."""
    def test_bundle_rows_and_fill(self):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/population/by_sigungu.csv"), "시도,시군구,행정기관코드,총인구\n경기도,부천시,4119000000,750000\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"수집일": "2026-11-29"}))
            w(os.path.join(root, "data/gg/A/meta.json"), json.dumps({"자료": "경기 공연장", "원천": "u1", "상태": "성공"}))
            w(os.path.join(root, "data/gg/A/by_sigungu.csv"), "시도,시군구,값\n경기,부천시,3\n")
            w(os.path.join(root, "data/gg/B/meta.json"), json.dumps({"자료": "경기 도서관", "원천": "u2", "상태": "일부"}))
            os.makedirs(os.path.join(root, "data/gg/_tmp"))
            w(os.path.join(root, "data/agency_reports/meta.json"), json.dumps({"원천": {"kpipa": {"건수": 1}}, "상태": "완료"}))
            w(os.path.join(root, "data/mcst/meta.json"), json.dumps({"원천": "문화셈터", "상태": "완료"}))
            w(os.path.join(root, "catalog/meta_fill.json"), json.dumps({"폴더": {
                "agency_reports": {"자료": "기관 보고서 목록", "원천": "https://a · https://b", "이용조건": "목록만"},
                "mcst": {"자료": "문화셈터 목록", "원천": "덮으면 안 됨"}}}))
            U.run(root, today="2026-12-17", log=lambda *a: None)
            idx = {r["폴더"]: r for r in json.load(open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8"))["자료"]}
            self.assertNotIn("data/gg", idx)
            self.assertEqual(idx["data/gg/A"]["자료"], "경기 공연장")
            self.assertEqual(idx["data/gg/B"]["상태"], "일부")
            self.assertNotIn("data/gg/_tmp", idx)
            ar = idx["data/agency_reports"]
            self.assertEqual((ar["자료"], ar["원천"], ar["이용조건"]), ("기관 보고서 목록", "https://a · https://b", "목록만"))
            self.assertEqual((idx["data/mcst"]["자료"], idx["data/mcst"]["원천"]), ("문화셈터 목록", "문화셈터"))   # meta 원천이 먼저
            rows = list(csv.DictReader(open(os.path.join(root, "data/unified/by_sigungu.csv"), encoding="utf-8-sig")))
            self.assertFalse(any(r["자료id"] == "A" for r in rows))   # 묶음 하위는 아직 긴 표에 넣지 않음

    def test_bundle_refresh_uses_parent_rule(self):
        ref = {"규칙": [{"폴더": "^gg$", "워크플로": "gg"}], "cron": {"gg": "0 1 13 * *"}}
        import datetime as dt
        g, n, wf = U.refresh_of("gov-lib-data", "data/gg", ref, dt.datetime(2026, 12, 17, tzinfo=dt.timezone.utc))
        self.assertEqual((g, wf), ("매월", "gg"))
        g2, n2, wf2 = U.refresh_of("gov-lib-data", "data/gg/CSST", ref, dt.datetime(2026, 12, 17, tzinfo=dt.timezone.utc))
        self.assertEqual((g2, n2, wf2), (g, n, wf))   # 하위 폴더도 윗 폴더 규칙(2026-12-18)
        self.assertEqual(U.refresh_of("gov-lib-data", "data/없는것/CSST", ref, dt.datetime(2026, 12, 17, tzinfo=dt.timezone.utc)), ("미정", "", ""))


class TMadeAndListSource(unittest.TestCase):
    """2026-12-18 목록 세션: 만든 자료는 '만든 날'을 수집일로, 원천 주소 목록은 한 줄로."""
    def test_made_date_and_list_source(self):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/population/by_sigungu.csv"), "시도,시군구,행정기관코드,총인구\n경기도,부천시,4119000000,750000\n")
            w(os.path.join(root, "data/population/meta.json"), json.dumps({"수집일": "2026-11-29"}))
            w(os.path.join(root, "data/indicators/meta.json"), json.dumps({"자료": "근거 숫자 표", "만든 날": "2026-12-17", "원천": ["https://a", "https://b"], "상태": "완료"}))
            w(os.path.join(root, "data/intl/fi/meta.json"), json.dumps({"자료": "핀란드", "상태": "접속 안 됨", "수집일": "2026-12-16"}))
            w(os.path.join(root, "catalog/meta_fill.json"), json.dumps({"폴더": {"intl/fi": {"원천": "https://fi"}}}))
            U.run(root, today="2026-12-18", log=lambda *a: None)
            idx = {r["폴더"]: r for r in json.load(open(os.path.join(root, "catalog/all_index.json"), encoding="utf-8"))["자료"]}
            self.assertEqual(idx["data/indicators"]["수집일"], "2026-12-17")
            self.assertEqual(idx["data/indicators"]["원천"], "https://a · https://b")
            self.assertEqual(idx["data/intl/fi"]["원천"], "https://fi")
        self.assertEqual(U.text_or({"bid": "https://x", "result": "https://y"}), "bid: https://x · result: https://y")
        self.assertEqual(U.text_or({"kpipa": {"건수": 1}}), {"kpipa": {"건수": 1}})   # 값이 표면 그대로(meta_fill 로)


class TMergedSido(unittest.TestCase):
    def test_gwangju_gu_gets_code(self):
        # 2026-12-25: '동구'는 여러 시에 있어 이름만으로 코드를 못 찾았다
        c = U.Codes([{"시도": a, "시군구": b, "시군구코드": k} for a, b, k in
                         (("전남광주통합특별시", "동구", "12210"), ("부산광역시", "동구", "26170"), ("전남광주통합특별시", "목포시", "12110"))])
        self.assertEqual([c.code(U.norm_sido(s), g) for s, g in (("광주광역시", "동구"), ("전남광주", "동구"), ("부산", "동구"), ("전라남도", "목포시"))],
                         ["12210", "12210", "26170", "12110"])
        self.assertEqual(c.code("대구광역시", "동구"), "")        # 다른 시로 잘못 붙이지 않음


class TPlaces(unittest.TestCase):
    """2026-12-27: 시도 칸에 시군구가 온 줄, 옛 이름, 시 없이 적은 일반구에 코드 붙이기."""
    ROWS = [{"시도": a, "시군구": b, "시군구코드": c} for a, b, c in (
        ("전북특별자치도", "전주시", "52110"), ("전북특별자치도", "전주시 완산구", "52111"), ("전북특별자치도", "전주시 덕진구", "52113"),
        ("경기도", "여주시", "41670"), ("경기도", "광주시", "41610"), ("전남광주통합특별시", "북구", "12300"), ("부산광역시", "북구", "26320"),
        ("강원특별자치도", "고성군", "51820"), ("경상남도", "고성군", "48820"), ("충청북도", "청주시", "43110"), ("충청북도", "청주시 상당구", "43111"))]

    def test_names(self):
        p = U.Places(self.ROWS)
        self.assertEqual(p("전주시", "완산구"), ("전북특별자치도", "전주시", "전주시 완산구", True))
        self.assertEqual(p("경기도", "여주군"), ("경기도", "여주시", "여주군", False))
        self.assertEqual(p("충청북도", "상당구"), ("충청북도", "청주시", "청주시 상당구", True))
        self.assertEqual(p("충청북도", "청원군")[:2], ("충청북도", "청주시"))
        self.assertEqual(p("광주시", "태전동")[:2], ("경기도", "광주시"))
        for a in (("광주시", "북구"), ("고성군", "고성읍"), ("북구", "금곡동"), ("각산,", "와룡산"), ("경기도", "(미상)"), ("충청남도", "연기군")):
            self.assertIsNone(p(*a))      # 여러 곳이거나 이름이 아니면 짐작하지 않는다

    def test_gather_adds_and_skips_rates(self):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/x/meta.json"), json.dumps({"자료": "종교시설", "수집일": "2026-12-01", "상태": "성공"}))
            w(os.path.join(root, "data/x/by_sigungu.csv"), "시도,시군구,값\n전주시,완산구,17\n전주시,덕진구,14\n전북,전주시,2\n고성군,고성읍,3\n")
            w(os.path.join(root, "data/y/meta.json"), json.dumps({"자료": "지표", "수집일": "2026-12-01", "상태": "성공"}))
            w(os.path.join(root, "data/y/by_sigungu.csv"), "시도,시군구,항목,값\n전주시,완산구,이용률(%),40\n경기도,여주군,이용률(%),30\n")
            tally = {}
            long, _i, un = U.gather([("gov-lib-data", os.path.join(root, "data"))], U.Codes(self.ROWS), "2026-12-27", fill={}, root=root, tally=tally, places=U.Places(self.ROWS))
        got = {(r["자료id"], r["시군구"]): (r["시군구코드"], r["값"]) for r in long}
        self.assertEqual(got[("x", "전주시")], ("52110", "33"))
        self.assertEqual(got[("x", "고성읍")], ("", "3"))
        self.assertEqual(got[("y", "여주시")], ("41670", "30"))
        self.assertEqual(got[("y", "완산구")], ("", "40"))         # 구의 비율은 시 값이 아니다
        self.assertEqual(tally["이름을 다시 읽어 코드를 붙인 줄"], 3)
        self.assertEqual(sum(un.values()), 2)

    def test_glued_address(self):
        # 2026-12-28: 띄어쓰기 없이 붙은 주소
        p = U.Places(self.ROWS)
        self.assertEqual(p("전북전주시완산구풍남문1길19-3", "(미상)")[:2], ("전북특별자치도", "전주시"))
        self.assertEqual(p("전북특별자치도", "전주시덕진구")[:2], ("전북특별자치도", "전주시"))
        self.assertEqual(p("부산광역시북구", "금곡동")[:2], ("부산광역시", "북구"))
        self.assertEqual(p("광주광역시", "북구용봉로77")[:2], ("광주광역시", "북구"))
        for a in (("전북특별자치도", "(미상)"), ("경기도", "여주시민회관"), ("부산시민공원", "부산광역시"), ("경남고등학교", "(미상)")):
            self.assertIsNone(p(*a))

    def test_short_names(self):
        # 2027-01-01: '시·군·구'를 뺀 이름, 시도를 붙여 적은 이름, 제주의 읍·면
        p = U.Places(self.ROWS + [{"시도": "제주특별자치도", "시군구": n, "시군구코드": c} for n, c in (("제주시", "50110"), ("서귀포시", "50130"))])
        self.assertEqual(p("전북특별자치도", "전주"), ("전북특별자치도", "전주시", "전주", False))
        self.assertEqual(p("경기도", "광주")[:2], ("경기도", "광주시"))
        self.assertEqual(p("강원특별자치도", "강원고성군")[:2], ("강원특별자치도", "고성군"))
        self.assertEqual(p("광주광역시", "광주북구")[:2], ("광주광역시", "북구"))
        self.assertEqual(p("제주특별자치도", "애월읍"), ("제주특별자치도", "제주시", "애월읍", True))
        self.assertEqual(p("제주특별자치도", "성산읍")[1], "서귀포시")
        self.assertEqual(p("전주", "덕진구")[:2], ("전북특별자치도", "전주시"))
        self.assertEqual(p("여주", "대신면")[:2], ("경기도", "여주시"))
        for a in (("전주", "봉황대"), ("고성", "고성읍"), ("광주", "태전동"), ("경상남도", "강원고성군"), ("부산광역시", "북"), ("제주특별자치도", "건입동")):
            self.assertIsNone(p(*a))

    def test_synthetic_left_out(self):
        # 2027-01-01: 지어낸 값은 한 표에 싣지 않는다
        body = "시도,시군구,값\n경기도,여주시,85\n"
        self.assertEqual(self.gather_one("박물관_교육정보_합성데이터", body)[0], {})
        self.assertEqual(len(self.gather_one("박물관_교육정보", body)[0]), 1)

    def gather_list(self, title, lists, body="시도,시군구,값\n,,9\n", base="data/dg", lic="제한 없음"):
        """폴더마다 받은 목록이 있는 오픈API 자료. 돌려주는 것은 {(폴더, 시도, 시군구): (코드, 값)}, tally, 다시 센 폴더."""
        with tempfile.TemporaryDirectory() as root:
            for name, text in lists.items():
                w(os.path.join(root, base, name, "meta.json"), json.dumps({"자료": title, "수집일": "2027-01-01", "상태": "성공", "이용조건": lic}))
                w(os.path.join(root, base, name, "by_sigungu.csv"), body)
                w(os.path.join(root, base, name, "list.csv"), text)
            tally, again = {}, {}
            long, _i, _u = U.gather([("gov-lib-data", os.path.join(root, base))], U.Codes(self.ROWS), "2027-01-02", fill={}, root=root, tally=tally, places=U.Places(self.ROWS), recounted=again)
        return {(r["자료id"], r["시도"], r["시군구"]): (r["시군구코드"], r["값"]) for r in long}, tally, again

    def test_recount_from_list(self):
        # 2027-01-02: 수집기가 주소 칸 이름을 몰라 시군구가 통째로 빈 자료를 받은 목록에서 다시 센다
        got, tally, again = self.gather_list("경기도_박물관 · getMuseum", {"1-1-a": "nm,hmpgAddr,roadaddress\n가,https://a,여주시 세종로 1\n나,https://b,경기도 여주시 강변로 2\n다,https://c,경기 광주시 중앙로 3\n라,https://d,\n"})
        self.assertEqual(got, {("1-1-a", "경기도", "여주시"): ("41670", "2"), ("1-1-a", "경기도", "광주시"): (U.Codes(self.ROWS).code("경기도", "광주시"), "1")})
        self.assertEqual((tally["주소 칸을 다시 읽어 센 자료"], tally["그 자료에서 곳을 못 읽어 안 센 줄"]), (1, 1))
        self.assertEqual(len(again["dg/1-1-a"]), 2)

    def test_recount_reads_sgg_column_and_short_names(self):
        got, *_ = self.gather_list("전북특별자치도_문화시설", {"1-1-a": "nm,signgu\n가,전주\n나,전주시\n"})
        self.assertEqual({k[1:]: v[1] for k, v in got.items()}, {("전북특별자치도", "전주시"): "2"})

    def test_recount_leaves_others_alone(self):
        L = "nm,addr\n가,여주시 세종로 1\n"
        self.assertEqual(self.gather_list("경상남도_박물관", {"1-1-a": L})[0], {})                       # 그 시도에 없는 시군구
        self.assertEqual(self.gather_list("어느 기관_박물관", {"1-1-a": L})[0], {})                       # 시도를 모름
        self.assertEqual(self.gather_list("경기도_박물관", {"1-1-a": "nm,hmpgAddr,mnagn_addr\n가,여주시 1,여주시 2\n"})[0], {})   # 그 줄이 있는 곳이 아닌 칸
        self.assertEqual(self.gather_list("경기도_박물관", {"1-1-a": "nm,addr\n가,여주시 1\n나,\n다,\n"})[0], {})               # 읽은 줄이 절반이 안 됨
        self.assertEqual(self.gather_list("경기도_박물관", {"1-1-a": L}, lic="공공누리 제3유형(변경금지)")[0], {})
        kept = self.gather_list("경기도_박물관", {"1-1-a": L}, body="시도,시군구,값\n경기도,여주시,7\n")      # 이미 읽힌 집계는 그대로
        self.assertEqual((list(kept[0].values())[0][1], kept[2]), ("7", {}))
        self.assertEqual(self.gather_list("경기도_박물관", {"x": L}, base="data")[2], {})                 # 오픈API 목록만

    def test_recount_same_api_once(self):
        L = "nm,addr\n가,여주시 세종로 1\n"
        got = self.gather_list("경기도_박물관", {"15-1-a": L, "15-2-a": L, "16-1-a": L})[0]
        self.assertEqual(sorted(k[0] for k in got), ["15-1-a", "16-1-a"])

    def gather_one(self, title, body):
        with tempfile.TemporaryDirectory() as root:
            w(os.path.join(root, "data/x/meta.json"), json.dumps({"자료": title, "수집일": "2026-12-01", "상태": "성공"}))
            w(os.path.join(root, "data/x/by_sigungu.csv"), body)
            tally = {}
            long, _i, _u = U.gather([("gov-lib-data", os.path.join(root, "data"))], U.Codes(self.ROWS), "2026-12-28", fill={}, root=root, tally=tally, places=U.Places(self.ROWS))
        return {(r["시도"], r["시군구"]): (r["시군구코드"], r["값"]) for r in long}, tally

    def test_title_names_the_city(self):
        # 2026-12-28: '전라남도 목포시_종교시설현황' 592곳 가운데 520곳이 동·길 이름만 와서 72곳으로 보였다
        got, tally = self.gather_one("전북특별자치도 전주시_종교시설 현황", "시도,시군구,값\n전북특별자치도,전주시,2\n중화산동,12-3,1\n백제대로,77,3\n덕진구,가리내로,1\n전북특별자치도,효자동,4\n"
                                     "북구,용봉동,5\n부산광역시,금곡동,6\n국립국악원,(미상),7\n1024,12동,9\n전북특별자치도,(미상),8\n")
        self.assertEqual(got[("전북특별자치도", "전주시")], ("52110", "11"))
        self.assertEqual({k for k, v in got.items() if not v[0]}, {("북구", "용봉동"), ("부산광역시", "금곡동"), ("국립국악원", "(미상)"), ("전북특별자치도", "(미상)")})
        self.assertEqual(tally["자료 이름의 시군구로 코드를 붙인 줄"], 4)

    def test_title_without_city_or_rate(self):
        got, tally = self.gather_one("전북특별자치도_종교시설 현황", "시도,시군구,값\n중화산동,12-3,1\n")
        self.assertEqual(got[("중화산동", "12-3")], ("", "1"))
        got, _t = self.gather_one("경기도 여주시_이용률", "시도,시군구,항목,값\n대신면,1,이용률(%),40\n")
        self.assertEqual(got[("대신면", "1")], ("", "40"))        # 한 동네의 비율은 시 값이 아니다

    def test_meaningless_counts_left_out(self):
        # 2026-12-29: 통계표의 줄 수는 한 표에 싣지 않되 색인에는 남는다
        with tempfile.TemporaryDirectory() as root:
            for n in ("1", "2"):
                w(os.path.join(root, f"data/{n}/meta.json"), json.dumps({"자료": "치매현황", "수집일": "2026-12-01", "상태": "성공"}))
                w(os.path.join(root, f"data/{n}/by_sigungu.csv"), "시도,시군구,값\n경기도,여주시,240\n")
            long, index, _u = U.gather([("culture-files", os.path.join(root, "data"))], U.Codes(self.ROWS), "2026-12-29", fill={"1": {"한 표에서 빼기": "줄 수"}}, root=root, places=U.Places(self.ROWS))
        self.assertEqual([r["자료id"] for r in long], ["2"])
        self.assertEqual([(r["폴더"], r["코드 붙은 줄"]) for r in index], [("data/1", 0), ("data/2", 1)])

    def test_wrong_sido_is_fixed_and_joined(self):
        # 2026-12-29: 시군구 이름으로 코드는 붙었는데 시도 칸이 오타거나 시군구 이름인 줄이 따로 한 줄로 남던 것
        got, tally = self.gather_one("평생교육시설 목록", "시도,시군구,값\n전북특별자치도,전주시,7\n전북특별차치도,전주시,3\n경개도,여주시,2\n기타,전주시,4\n북구,북구,5\n")
        self.assertEqual(got[("전북특별자치도", "전주시")], ("52110", "10"))
        self.assertEqual(got[("경기도", "여주시")], ("41670", "2"))
        self.assertEqual(got[("기타", "전주시")], ("52110", "4"))         # 원천이 '기타'로 나눈 것은 그대로
        self.assertEqual(got[("북구", "북구")][0], "")                     # 여러 곳에 있는 이름은 짐작하지 않는다
        self.assertEqual(tally["시도 이름을 바로잡은 줄"], 2)
        got, _t = self.gather_one("이용률", "시도,시군구,항목,값\n전북특별자치도,전주시,이용률(%),40\n전북특별차치도,전주시,이용률(%),30\n")
        self.assertEqual(len(got), 2)                                       # 비율은 더할 수 없어 그대로

    def test_title_merged_sido_stays_one_row(self):
        got, _t = self.gather_one("전남광주통합특별시 북구_체육시설", "시도,시군구,값\n광주광역시,북구,12\n용봉동,1,3\n")
        self.assertEqual(got, {("광주광역시", "북구"): ("12300", "15")})


if __name__ == "__main__":
    unittest.main()
