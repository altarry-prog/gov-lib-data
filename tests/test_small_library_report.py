"""작은도서관 보고서 표(small_library_report). 표의 수는 모두 지어낸 것이고, 마지막 묶음만 저장소에 든 결과를 PDF 와 맞대 본 값으로 확인한다."""
import copy, csv, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import small_library_report as S

HERE = os.path.join(os.path.dirname(__file__), "..")
CONF = json.load(open(os.path.join(HERE, S.CONF), encoding="utf-8"))
QUIET = lambda *a, **k: None  # noqa: E731
PLACE = {"서울특별시": ["강남구", "중구"], "부산광역시": ["중구"], "대구광역시": ["남구"], "인천광역시": ["동구", "중구", "서구"], "광주광역시": ["동구"], "대전광역시": ["중구"], "울산광역시": ["울주군"], "세종특별자치시": ["세종시"], "경기도": ["고양시", "부천시", "성남시"],
         "강원도": ["고성군"], "충청북도": ["단양군"], "충청남도": ["천안시"], "전라북도": ["전주시"], "전라남도": ["여수시"], "경상북도": ["구미시", "군위군"], "경상남도": ["고성군"], "제주특별자치도": ["제주시"]}


def rows_of(rows, item="한 관 장서"):
    """[(이름, (공, 사, 합), (공립 값, 사립 값, 합계 값))] → judge 가 받는 줄들과 관 수"""
    good = {("시도", n): c for n, c, _ in rows}
    out = [{"이름": n, "값": {item: dict(zip(S.PARTS, v))}} for n, _, v in rows]
    return out, good


def whole(rows, item="한 관 장서"):
    """맞는 줄들로 시도 줄을 만든다."""
    c = tuple(sum(r[1][i] for r in rows) for i in range(3))
    v = [round(sum(r[2][i] * r[1][i] for r in rows) / c[i]) for i in range(3)]
    return {"이름": "전체", "값": {item: dict(zip(S.PARTS, v))}}, c


def fair(n, a, b, x, y):
    return (n, (a, b, a + b), (x, y, round((a * x + b * y) / (a + b))))


class TestNumbers(unittest.TestCase):
    def test_value(self):
        self.assertEqual(S.value("12,952"), (12952.0, ""))
        self.assertEqual(S.value("3.266"), (3266.0, "점"))
        self.assertEqual(S.value("38.534.390"), (38534390.0, "점"))
        self.assertEqual(S.value("5,2587"), (None, "깨짐"))
        self.assertEqual(S.value("2,94"), (None, "깨짐"))
        self.assertEqual((S.value("-"), S.value("")), ((None, ""), (None, "")))
        self.assertEqual((S.value("3.266", False), S.value("26%", False)), ((3.266, ""), (26.0, "")))

    def test_stuck_numbers_are_split_and_words_dropped(self):
        self.assertEqual(S.numbers(" 11,096,710 6,381,517 17,478,22712,589,610"), ["11,096,710", "6,381,517", "17,478,227", "12,589,610"])
        self.assertEqual(S.numbers("1관당 평균 7,488 1,862"), ["7,488", "1,862"])
        self.assertEqual(S.numbers("2022년 공립 1,067 67.6"), ["1,067", "67.6"])
        self.assertEqual(S.numbers("  2017    공립    783   55.7"), ["783", "55.7"])

    def test_missing_cell_is_found_by_place(self):
        full = ["강서구     2     24    26    235   275   258   12,445", "금정구     3     35    38    188   257   252    1,085"]
        self.assertEqual(S.place_gaps("북구       2     24    26          283   294   10,822", 7, full), ["2", "24", "26", "", "283", "294", "10,822"])
        self.assertIsNone(S.place_gaps("북구  2", 7, []))

    def test_implied(self):
        v = {"공립": 100.0, "사립": 40.0, "합계": 70.0}
        self.assertEqual((S.mean(v, (2, 2, 4)), S.implied(v, (2, 2, 4), "공립"), S.implied(v, (0, 4, 4), "공립")), (70, 100, None))
        self.assertIsNone(S.implied({"공립": 10.0, "사립": 10.0, "합계": 360.0}, (1, 3, 4), "공립", 366))   # 한 해가 366일을 넘을 수 없다

    def test_slip(self):
        self.assertTrue(S.slip(264, 564) and S.slip(119, 1120) is False and S.slip(107, 10))
        self.assertFalse(S.slip(258, 192))


class TestJudge(unittest.TestCase):
    base = [fair("가시", 2, 8, 9000, 3000), fair("나시", 5, 5, 12000, 4100), fair("다시", 1, 9, 7000, 5300), fair("라시", 4, 2, 15000, 6200), fair("마시", 3, 3, 8100, 2500)]

    def judge(self, change, item="한 관 장서", base=None):
        base = base or self.base
        total, c = whole(base, item)
        rows, good = rows_of([(n, k, change.get(n, v)) for n, k, v in base], item)
        good["시도", ""] = c
        return {r["이름"]: (p, why, x) for r, p, why, x in S.judge(rows, total, item, good, "시도")}

    def test_clean_table(self):
        self.assertEqual(self.judge({}), {})

    def test_column_moved_down_one_line(self):
        t = [v[2] for _, _, v in self.base]
        moved = {n: (*v[:2], t[i - 1]) for i, (n, _, v) in enumerate(self.base)}
        got = self.judge(moved)
        self.assertEqual({p for p, _, _ in got.values()}, {"합계"})
        self.assertEqual({w for _, w, _ in got.values()}, {"원문 열이 한 줄 밀림"})
        self.assertAlmostEqual(got["나시"][2], 8050, delta=1)

    def test_two_lines_swapped(self):
        a, b = self.base[0][2], self.base[3][2]
        got = self.judge({"가시": (b[0], *a[1:]), "라시": (a[0], *b[1:])})
        self.assertEqual(sorted(got), ["가시", "라시"])
        self.assertEqual({v[:2] for v in got.values()}, {("공립", "원문 두 줄의 값이 서로 바뀜")})

    def test_total_repeats_private(self):
        got = self.judge({n: (v[0], v[1], v[1]) for n, _, v in self.base[:2]})
        self.assertEqual({v[:2] for v in got.values()}, {("합계", "원문 합계 칸에 사립 값이 들어감")})

    def test_one_wrong_cell_found_by_total_line(self):
        got = self.judge({"나시": (3000, *self.base[1][2][1:])})
        self.assertEqual(got["나시"][:2], ("공립", "원문 값이 틀림(시도 줄과 맞대 가림)"))

    def test_undecided_stays(self):
        base = [("가시", (1, 9, 10), (290, 280, 281)), ("나시", (5, 5, 10), (270, 260, 265)), ("다시", (3, 3, 6), (250, 240, 245))]
        got = self.judge({"가시": (290, 280, 283)}, "한 관 운영일", base)
        self.assertEqual(got["가시"][0], "")


class TestBody(unittest.TestCase):
    page = "\n".join(["  <표 2-49> 연도별 연간 총 대출권 수 ········ 60", "  <표 2-49> 연도별 연간 총 대출권 수", "      2020년      2021년    2022년", " 관외 대출 실시  10  20 30  11 21 32  12 22 34", " 도서관 수",
                      " 연간 총", "  1,000  2,000 3,000 1,100 2,100 3,200 1,200 2,200 3,400", " 1관당 평균 100 100 100 100 100 100 100 100 100", "  - 관외 대출은 12관 늘었음 1 2 3 4 5 6 7 8 9"])

    def test_wide_table(self):
        conf = copy.deepcopy(CONF)
        conf["본문 전국 표"] = [t for t in conf["본문 전국 표"] if t["이름"] == "대출" and 2022 in t["책"]]
        conf["책"]["2022"]["본문 표 시작 쪽"] = 1
        errs = S.Log()
        got, lost = S.national({"2022": [self.page]}, conf, errs)
        self.assertEqual((lost, len(errs)), ([], 0))
        self.assertEqual({p: got[2021, "대출", "권"]["2022"][p] for p in S.PARTS}, {"공립": 1100.0, "사립": 2100.0, "합계": 3200.0})
        self.assertEqual(got[2022, "대출하는 관", "관"]["2022"]["합계"], 34)

    def test_missing_table_is_told(self):
        conf = copy.deepcopy(CONF)
        got, lost = S.national({"2022": ["아무 표도 없음"]}, conf, S.Log())
        self.assertTrue(lost and not got)

    def test_latest_book_wins_and_difference_is_kept(self):
        e = {"2019": {"공립": 10.0, "사립": 20.0, "합계": 30.0}, "2020": {"공립": 11.0, "사립": 20.0, "합계": 31.0}, "2021": {"공립": 11.0, "사립": 20.0, "합계": 31.0}}
        y, v, other = S.latest(e)
        self.assertEqual((y, v["공립"], [k for k, _ in other]), ("2021", 11, ["2019"]))


def make_book(counts=None, edit=None):
    """부록 한 권의 글. 시군구마다 공립 2관·사립 6관, 값은 자리마다 조금씩 다르게."""
    page, names = [], [k["종류"] for k in CONF["부록 표"]]
    title = {k["종류"]: k["제목 낱말"] for k in CONF["부록 표"]}
    n = 0
    for sd, gs in PLACE.items():
        for kind in names:
            n += 1
            lines = [f"   <표 3-{n}> {sd} " + (title[kind] if kind == "현황" else f"작은도서관 {title[kind]}"), "   항목   공립  사립  전체"]
            body = []
            for i, g in enumerate(gs):
                a, b = (counts or {}).get((sd, g), (2, 6))
                t = a + b
                x, y = 9000 + 100 * i, 3000 + 40 * i
                m = lambda p, q: round((p * a + q * b) / t) if t else 0  # noqa: E731
                pop = 80000 + 1000 * i
                body.append((g, a, b, {"현황": f"{a} {round(100 * a / max(t, 1))}% {b} {round(100 * b / max(t, 1))}% {t} {pop:,} {round(pop / max(t, 1)):,}",
                                       "시설": f"{a} {b} {t} 150 90 {m(150, 90)} {x:,} {y:,} {m(x, y):,}", "운영": f"{a} {b} {t} 290 270 {m(290, 270)} {x:,} {y:,} {m(x, y):,}",
                                       "인력": f"{a} {b} {t} 3 1 {m(3, 1)} 8 4 {m(8, 4)}", "예산": f"{a} {b} {t} 40,000,000 6,000,000 {m(40000000, 6000000):,}",
                                       "지원": f"{a} {b} {t} {a} {100 if a else 0} {b // 2} {50 if b else 0} {a + b // 2} {round(100 * (a + b // 2) / max(t, 1), 1)}"}[kind], pop, x, y))
            A, B = sum(r[1] for r in body), sum(r[2] for r in body)
            T = A + B
            X, Y = (round(sum(r[k] * r[5 + j] for r in body) / max(c, 1)) for j, (k, c) in enumerate(((1, A), (2, B))))
            M = lambda p, q: round((p * A + q * B) / T)  # noqa: E731
            P = sum(r[4] for r in body)
            tail = {"현황": f"{A} {round(100 * A / T)}% {B} {round(100 * B / T)}% {T} {P:,} {round(P / T):,}", "시설": f"{A} {B} {T} 150 90 {M(150, 90)} {X:,} {Y:,} {M(X, Y):,}", "운영": f"{A} {B} {T} 290 270 {M(290, 270)} {X:,} {Y:,} {M(X, Y):,}",
                    "인력": f"{A} {B} {T} 3 1 {M(3, 1)} 8 4 {M(8, 4)}", "예산": f"{A} {B} {T} 40,000,000 6,000,000 {M(40000000, 6000000):,}",
                    "지원": f"{A} {B} {T} {A} 100 {sum(r[2] // 2 for r in body)} 50 {A + sum(r[2] // 2 for r in body)} {round(100 * (A + sum(r[2] // 2 for r in body)) / T, 1)}"}[kind]
            lines += [f"   {r[0]}   " + "   ".join(r[3].split()) for r in body] + ["   전체   " + "   ".join(tail.split()), "", f"    - {n} -"]
            text = "\n".join(lines)
            page.append(edit(sd, kind, text) if edit else text)
    return page


class TestRun(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = self.t.name
        for p in (("catalog", "library_panel.json"), ("data", "population", "by_sigungu.csv")):
            os.makedirs(os.path.join(self.root, *p[:-1]), exist_ok=True)
            shutil.copy(os.path.join(HERE, *p), os.path.join(self.root, *p))
        self.conf = copy.deepcopy(CONF)
        self.conf["책"] = {"2019": dict(CONF["책"]["2019"])}
        self.conf["본문 시도 표"], self.conf["본문 전국 표"] = [], []

    def go(self, **k):
        log = []
        m = S.run(None, root=self.root, conf=self.conf, today="2026-12-26", log=log.append, text={"2019": make_book(**k)})
        rows = lambda n: list(csv.DictReader(open(os.path.join(self.root, S.OUT, n), encoding="utf-8-sig")))  # noqa: E731
        return (m, {(r["시도"], r["시군구"]): r for r in rows("by_sigungu_year.csv")}, rows) if m else (log, None, None)

    def test_clean_book(self):
        m, t, rows = self.go()
        r = t["경기도", "부천시"]
        self.assertEqual((r["관 수"], r["공립"], r["사립"], r["한 관 장서_공립(권)"], r["한 관 장서(권)"], r["지원받는 관(관)"], r["시군구코드"], r["확인"]), ("8", "2", "6", "9100", "4555", "5", "41190", ""))
        self.assertEqual(r["장서(권, 어림)"], str(4555 * 8))
        self.assertIn(("대구광역시", "군위군"), t)   # 원문은 경상북도
        self.assertEqual(t["대구광역시", "군위군"]["원문 시도"], "경상북도")
        self.assertEqual((t["세종특별자치시", "세종특별자치시"]["시군구코드"], t["강원특별자치도", "고성군"]["시군구코드"], t["경상남도", "고성군"]["시군구코드"]), ("36110", "51820", "48820"))
        self.assertEqual([r for r in rows("source_errors.csv")], [])
        self.assertEqual(m["건수"], len(t))

    def test_incheon_is_folded_and_old_lines_are_kept(self):
        _, t, rows = self.go(counts={("인천광역시", "동구"): (1, 1), ("인천광역시", "중구"): (3, 5)})
        k = next(k for k in t if "제물포구" in k[1])
        r = t[k]
        self.assertEqual((r["관 수"], r["공립"], r["한 관 장서_공립(권)"], r["한 관 직원(명)"]), ("10", "4", str(round((9000 + 3 * 9100) / 4)), ""))
        self.assertEqual([x["원문 시군구"] for x in rows("incheon_old_gu.csv")], ["동구", "중구"])
        self.assertEqual({x["시군구"] for x in rows("by_sigungu.csv") if x["시도"] == "인천광역시"}, {"동구", "중구", "서구"})

    def test_wrong_cell_is_blanked_and_told(self):
        def edit(sd, kind, text):
            return text.replace("9,100   3,040   4,555", "9,100   3,040   4,55") if (sd, kind) == ("경기도", "시설") else text
        _, t, rows = self.go(edit=edit)
        r = t["경기도", "부천시"]
        self.assertEqual((r["한 관 장서(권)"], r["한 관 장서_공립(권)"], r["장서(권, 어림)"]), ("", "9100", ""))
        self.assertIn("원문 4,55, 셈하면 4,555", r["확인"])
        e = rows("source_errors.csv")
        self.assertEqual([(x["시군구"], x["부분"], x["처리"]) for x in e], [("부천시", "합계", "비움")])

    def test_wrong_count_is_found_by_averages(self):
        def edit(sd, kind, text):
            return text.replace("부천시   2   25%   6", "부천시   2   25%   9") if (sd, kind) == ("경기도", "현황") else text
        _, t, _ = self.go(edit=edit)
        r = t["경기도", "부천시"]
        self.assertEqual((r["사립"], r["공립"], r["관 수"]), ("", "2", "8"))
        self.assertIn("사립: 원문 9, 셈하면 6", r["확인"])

    def test_names_moved_in_support_table(self):
        def edit(sd, kind, text):
            if (sd, kind) != ("경기도", "지원"):
                return text
            return text.replace("고양시", "@").replace("부천시", "고양시").replace("성남시", "부천시").replace("@", "성남시")
        _, t, _ = self.go(counts={("경기도", "고양시"): (1, 2), ("경기도", "부천시"): (2, 6), ("경기도", "성남시"): (4, 10)}, edit=edit)
        self.assertEqual([t["경기도", g]["지원받는 관(관)"] for g in ("고양시", "부천시", "성남시")], ["2", "5", "9"])
        self.assertIn("고양시 줄에 적혀", t["경기도", "부천시"]["확인"])

    def test_missing_table_writes_nothing(self):
        log, t, _ = self.go(edit=lambda sd, kind, text: "" if (sd, kind) == ("제주특별자치도", "운영") else text)
        self.assertIsNone(t)
        self.assertIn("2019 운영 16/17", log[-1])
        self.assertFalse(os.path.exists(os.path.join(self.root, S.OUT)))


class TestCommitted(unittest.TestCase):
    """저장소에 든 결과. 부천시 값은 PDF 쪽 그림과 눈으로 맞대 본 것이다."""
    @classmethod
    def setUpClass(cls):
        rd = lambda n: list(csv.DictReader(open(os.path.join(HERE, S.OUT, n), encoding="utf-8-sig")))  # noqa: E731
        cls.t, cls.nat, cls.sido = rd("by_sigungu_year.csv"), rd("national_year.csv"), rd("by_sido_year.csv")

    def test_bucheon(self):
        b = {r["실적연도"]: r for r in self.t if r["시군구"] == "부천시"}
        want = {"2014": (19, 53, 6903, 6505, 17826076), "2016": (18, 58, 6667, 9004, 16072948), "2017": (19, 58, 6545, 5609, 17416421), "2019": (21, 65, 7546, 6188, 21545985), "2020": (22, 63, 7509, 2727, 23218917),
                "2021": (22, 50, 8377, 5512, 27062230), "2022": (22, 55, 8533, 4763, 23713263), "2023": (19, 59, 7768, 4240, 22849282), "2024": (19, 62, 7448, 3751, 21660852), "2025": (19, 60, 7346, 3614, 18172295)}
        self.assertEqual({y: tuple(int(r[k]) for k in ("공립", "사립", "한 관 장서(권)", "한 관 대출(권)", "한 관 지출(원)")) for y, r in b.items()}, want)

    def test_counts_and_codes(self):
        for y in sorted({r["실적연도"] for r in self.t}):
            rows = [r for r in self.t if r["실적연도"] == y]
            n = next(r for r in self.nat if (r["실적연도"], r["항목"]) == (y, "관 수"))
            self.assertEqual(sum(int(r["관 수"]) for r in rows), int(n["합계"]), y)
            self.assertEqual(len({r["시군구코드"] for r in rows}), len(rows))
        self.assertTrue(all(r["시군구코드"] for r in self.t))
        for y in range(2010, 2026):
            self.assertEqual(sum(int(r["관 수"] or 0) for r in self.sido if r["실적연도"] == str(y)), int(next(r["합계"] for r in self.nat if (r["실적연도"], r["항목"]) == (str(y), "관 수"))), y)

    def test_national_agrees_with_small_library(self):
        known = json.load(open(os.path.join(HERE, "catalog", "small_library.json"), encoding="utf-8"))["보고서에만 있는 값"]
        got = {(r["실적연도"], r["항목"]): r for r in self.nat}
        name = {"관": "관 수", "관외대출": "대출하는 관", "상호대차": "상호대차 하는 관", "순회사서": "순회사서 받는 관", "지원": "지원받는 관", "프로그램": "프로그램 하는 관"}
        for y in ("2023", "2025"):
            for k, v in known[y].items():
                r = got[y, "관 수" if k in ("공립", "사립") else name.get(k, k)]
                self.assertEqual(float(r[k if k in ("공립", "사립") else "합계"]), v, (y, k))


if __name__ == "__main__":
    unittest.main()
