import csv, gzip, io, json, os, sys, tarfile, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import region_profile as R
import unify as U

HERE = os.path.join(os.path.dirname(__file__), "..")
QUIET = lambda *a, **k: None  # noqa: E731
NAMES = {"00": "전국", "31": "경기도", "31050": "부천시", "31051": "원미구", "31052": "소사구", "31060": "광명시", "31070": "평택시", "31080": "동두천시", "31090": "안산시",
         "23": "인천광역시", "23010": "중구", "23020": "동구", "23080": "서구", "29": "세종특별자치시", "29010": "세종시", "31003": "동부"}


def put(p, rows, bom=True):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def pop(n, young=100):
    r = {f"{s}{a}AgeNmprCnt": 0 for s in ("male", "feml") for a in range(0, 101, 10)}
    r.update({"male0AgeNmprCnt": young, "feml70AgeNmprCnt": n - young})
    return r


PLACES = [("경기도", "부천시", "41190", 1000), ("경기도", "부천시 원미구", "41192", 600), ("경기도", "부천시 소사구", "41194", 400), ("경기도", "광명시", "41210", 500), ("경기도", "평택시", "41220", 700),
          ("경기도", "동두천시", "41250", 200), ("경기도", "안산시", "41270", 900), ("인천광역시", "제물포구", "28125", 60), ("인천광역시", "영종구", "28155", 40), ("인천광역시", "서해구", "28275", 70),
          ("인천광역시", "검단구", "28290", 30), ("세종특별자치시", "", "36110", 300)]


def table(rows, items):
    """rows: {분류값: {연도: [항목 값…]}}"""
    out = []
    for c, ys in rows.items():
        for y, vs in ys.items():
            for i, (it, v) in enumerate(zip(items, vs)):
                out.append({"PRD_DE": y, "PRD_SE": "A", "C1": c, "C1_NM": NAMES[c], "ITM_ID": f"T{i}", "ITM_NM": it, "UNIT_NM": "개", "DT": v})
    return out


def text(rows):
    b = io.StringIO(); w = csv.DictWriter(b, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    return b.getvalue().encode("utf-8-sig")


def pack(path, files):
    with tarfile.open(path, "w:gz") as t:
        for n, b in files.items():
            i = tarfile.TarInfo("data/kosis/tables/" + n + ".csv"); i.size = len(b); t.addfile(i, io.BytesIO(b))


ITEMS = ["시설수＜br＞(A)", "인구＜br＞(B)", "천명당 시설수＜br＞(A÷B×1000)"]


def good():
    v = {c: {"2024": [str(i + 2), "1000", str(i + 2)], "2019": [str(i + 1), "1000", str(i + 1)]} for i, c in enumerate(("00", "31", "31050", "31060", "31070", "31080", "31090", "23010", "23020", "29", "23"))}
    v["31080"]["2024"][0] = "-"
    v["31050"]["2025"] = ["99", "99", "99"]   # 한 곳만 먼저 나온 해
    return table(v, ITEMS)


CONF = {"KOSIS": {"과거 간격(년)": 5, "표": {}},
        "칸": [{"이름": "총인구", "분류": "인구", "단위": "명", "뜻": "", "위": "인구|현재|총인구", "자리": 0, "견주기": "된다"},
              {"이름": "증감", "분류": "인구", "단위": "%", "뜻": "", "위": "인구|현재|총인구", "아래": "인구|202212|총인구", "배수": 100, "셈": "증감률", "자리": 1, "견주기": "된다"},
              {"이름": "0~9세", "분류": "인구", "단위": "%", "뜻": "", "위": "인구|현재|0-9", "아래": "인구|현재|총인구", "배수": 100, "자리": 1, "견주기": "된다"},
              {"이름": "시설", "분류": "문화시설", "단위": "곳", "뜻": "", "위": "KOSIS|DT_1YLA|시설: 시설수 \\(A\\)", "자리": 0, "견주기": "된다"},
              {"이름": "천명당 시설", "분류": "문화시설", "단위": "곳", "뜻": "", "있는 값": "KOSIS율|DT_1YLA|시설: 천명당.*", "위": "KOSIS|DT_1YLA|시설: 시설수 \\(A\\)", "아래": "KOSIS|DT_1YLA|시설: 인구 \\(B\\)", "배수": 1000, "자리": 1, "견주기": "된다"},
              {"이름": "학교", "분류": "교육", "단위": "곳", "뜻": "", "위": "폴더|sch|학교 수", "자리": 0, "견주기": "된다"}],
        "닮은 시군구": {"칸": ["총인구", "증감", "0~9세", "시설", "학교"], "로그": ["총인구"], "곳": 3, "적어도 있는 칸": 3}}


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root = d = self.t.name
        for name, k in (("by_sigungu.csv", 1), ("by_sigungu_202212.csv", 2)):
            put(os.path.join(d, "data/population", name), [{"시도": a, "시군구": b, "행정기관코드": c + "00000", "총인구": n * k, "statsYm": "202610" if k == 1 else "202212", **pop(n)} for a, b, c, n in PLACES])
        self.kosis("2026-12-01")
        put(os.path.join(d, "data/sch/by_sigungu.csv"), [{"시도": "경기도", "시군구": "부천시 원미구", "시군구코드": "41192", "항목": "학교 수", "값": 3, "기준일": "2026"},
                                                         {"시도": "경기도", "시군구": "부천시 소사구", "시군구코드": "41194", "항목": "학교 수", "값": 2, "기준일": "2026"},
                                                         {"시도": "경기도", "시군구": "광명시", "시군구코드": "41210", "항목": "학교 수", "값": 4, "기준일": "2026"}])
        self.tar = os.path.join(d, "k.tar.gz")

    def kosis(self, day):
        ts = [("DT_1YLA", "시설(시도/시/군/구)"), ("DT_1YLB", "둘째(시도/시/군/구)"), ("DT_1YLC", "셋째(시도)")]
        put(os.path.join(self.root, "data/kosis/tables.csv"), [{"기관코드": "101", "기관": "국가데이터처", "표ID": a, "표이름": b, "통계명": "e-지방지표"} for a, b in ts] +
            [{"기관코드": "999", "기관": "", "표ID": "ZZ", "표이름": "딴 표", "통계명": ""}])
        put(os.path.join(self.root, "data/kosis/_state.csv"), [{"기관코드": "101", "표ID": a, "받은날": day, "줄": 10, "상태": "성공"} for a, _ in ts])

    def rows(self, name):
        return R.read_csv(os.path.join(self.root, "data/region_profile", name))

    def profile(self):
        return {r["시군구"]: r for r in self.rows("profile.csv")}


class TRegions(unittest.TestCase):
    def setUp(self):
        self.codes = U.Codes([{"시도": a, "시군구": b or a, "시군구코드": c} for a, b, c, _ in PLACES] + [{"시도": "경기도", "시군구": "여주시", "시군구코드": "41670"}, {"시도": "부산광역시", "시군구": "중구", "시군구코드": "26110"}])

    def test_wanted_takes_waiting_tables_with_survey_name(self):
        """통계명에 원래 조사 이름이 적힌 e-지방지표도, 기다리는 칸의 지표면 편다."""
        with tempfile.TemporaryDirectory() as d:
            put(os.path.join(d, "data", "kosis", "tables.csv"), [{"기관코드": o, "표ID": t, "표이름": n, "통계명": s} for o, t, n, s in (
                ("101", "INH_1B81A01", "출생아수(시도/시/군/구)", "인구동향조사"), ("101", "INH_1SSCL030R", "문화예술 및 스포츠관람현황(시도)", "사회조사"),
                ("619", "X", "출생아수(시/군/구)", "부천통계"), ("101", "DT_1YL1", "가", "나"))])
            self.assertEqual(set(R.wanted(d, {"기다리는 칸": {"칸": [{"이름": "출생아 수", "지표": "출생아수"}]}})), {"101_INH_1B81A01", "101_DT_1YL1"})

    def test_codes_and_gu(self):
        g = R.regions(NAMES, self.codes)
        self.assertEqual(g["31050"], ("경기도", "부천시", "41190"))
        self.assertEqual(g["31051"], ("경기도", "부천시 원미구", "41192"))
        self.assertEqual(g["23010"], ("인천광역시", "중구", "28125"))      # 옛 구는 unify 와 같이 큰 쪽 코드
        self.assertEqual(g["29010"], ("세종특별자치시", "세종특별자치시", "36110"))
        self.assertFalse({"00", "31", "29", "31003"} & set(g))              # 전국·시도·동부 줄은 빼고 세종은 한 번만

    def test_other_code_shapes(self):
        """외국인주민 표처럼 앞에 글자가 붙고 구 번호가 길거나, '시도 시군구'를 한 칸에 적은 표."""
        g = R.regions({"HJG31": "경기도", "HJG31050": "부천시", "HJG3105011": "원미구", "HJG31050112": "소사구", "JG31320A": "여주시"}, self.codes)
        self.assertEqual([g[k][2] for k in ("HJG3105011", "HJG31050112", "JG31320A")], ["41192", "41194", "41670"])
        self.assertEqual(R.regions({"21010": "부산광역시 중구"}, self.codes)["21010"], ("부산광역시", "중구", "26110"))
        glued = R.regions({"31": "경기도", "31050": "부천시원미구", "45": "부천시소사구"}, self.codes)   # 등록장애인 표: 이름을 붙여 적고 번호가 시도로 시작하지 않는 줄이 있다
        self.assertEqual([glued["31050"], glued["45"]], [("경기도", "부천시 원미구", "41192"), ("경기도", "부천시 소사구", "41194")])


class TKosis(Base):
    def test_unfold(self):
        pack(self.tar, {"101_DT_1YLA": text(good()), "101_DT_1YLB": text(good()), "101_DT_1YLC": text(table({"31": {"2024": ["1"]}}, ["수"])), "999_ZZ": b"x"})
        R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET)
        now = {(r["시군구"], r["항목"]): r for r in self.rows("by_sigungu.csv") if r["표ID"] == "DT_1YLA"}
        self.assertEqual((now[("부천시", "시설: 시설수 (A)")]["값"], now[("부천시", "시설: 시설수 (A)")]["기준일"]), ("4", "2024"))   # 한 곳만 나온 2025 는 안 씀
        self.assertNotIn(("동두천시", "시설: 시설수 (A)"), now)          # '-' 는 0 이 아니라 없는 값
        self.assertIn(("세종특별자치시", "시설: 시설수 (A)"), now)
        self.assertEqual({r["기준일"] for r in self.rows("by_sigungu_before.csv")}, {"2019"})
        k = R.read_json(os.path.join(self.root, "data/region_profile/meta.json"))["KOSIS"]
        self.assertEqual((k["표"]["DT_1YLC"]["상태"], k["표"]["DT_1YLA"]["없거나 가린 값"]), ("시군구 없음", 1))
        self.assertFalse(R.need(self.root, CONF))                        # 원본이 그대로면 다시 받지 않는다
        self.kosis("2026-12-31")
        self.assertTrue(R.need(self.root, CONF))

    def test_one_bad_table_keeps_others_and_old_rows(self):
        pack(self.tar, {"101_DT_1YLA": text(good()), "101_DT_1YLB": text(good())})
        R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET)
        first = len(self.rows("by_sigungu.csv"))
        new = [dict(r, DT="7") if r["C1"] == "31050" else r for r in good()]
        for broken in (b"", b"\xff\xfe\x00bad", text([{"PRD_DE": "2024", "C1": "1"}])):   # 빈 표·깨진 글자·칸 모자람
            pack(self.tar, {"101_DT_1YLA": text(new), "101_DT_1YLB": broken})
            k = R.run_kosis(self.tar, self.root, CONF, "2026-12-26", QUIET)
            self.assertEqual(len(self.rows("by_sigungu.csv")), first)
            self.assertEqual({r["값"] for r in self.rows("by_sigungu.csv") if r["표ID"] == "DT_1YLA" and r["시군구"] == "부천시"}, {"7"})
            self.assertEqual({r["값"] for r in self.rows("by_sigungu.csv") if r["표ID"] == "DT_1YLB" and r["시군구"] == "부천시"}, {"4", "1000"})
            self.assertEqual((k["표"]["DT_1YLB"]["상태"], k["지문"]), ("앞선 값", ""))
            self.assertTrue(R.need(self.root, CONF))                     # 다음 실행에 다시

    def test_network_failure_keeps_everything(self):
        pack(self.tar, {"101_DT_1YLA": text(good()), "101_DT_1YLB": text(good()), "101_DT_1YLC": text(table({"31": {"2024": ["1"]}}, ["수"]))})
        R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET)
        before = open(os.path.join(self.root, "data/region_profile/by_sigungu.csv"), "rb").read()
        whole = open(self.tar, "rb").read()
        with open(self.tar, "wb") as f:
            f.write(whole[:len(whole) // 3])
        for p in (self.tar, os.path.join(self.root, "없는-묶음.tar.gz")):   # 가운데서 끊김, 아예 못 받음
            R.run_kosis(p, self.root, CONF, "2026-12-26", QUIET)
            self.assertEqual(open(os.path.join(self.root, "data/region_profile/by_sigungu.csv"), "rb").read(), before)
            self.assertTrue(R.need(self.root, CONF))
        self.assertEqual(R.run(self.root, CONF, "2026-12-26", QUIET)["상태"], "성공")   # 앞선 값으로 프로필은 그대로 나온다

    def test_two_values_for_one_place_is_an_error(self):
        pack(self.tar, {"101_DT_1YLA": text(good() + [dict(next(r for r in good() if r["C1"] == "31050"), DT="5000")])})
        k = R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET)
        self.assertEqual(k["표"]["DT_1YLA"]["상태"], "실패")


class TProfile(Base):
    def setUp(self):
        super().setUp()
        pack(self.tar, {"101_DT_1YLA": text(good()), "101_DT_1YLB": text(good())})
        R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET)

    def test_rows_and_blanks(self):
        m = R.run(self.root, CONF, "2026-12-25", QUIET)
        p = self.profile()
        self.assertEqual((p["부천시"]["구분"], p["부천시 원미구"]["구분"], p["세종특별자치시"]["구분"]), ("시", "일반구", "세종"))
        self.assertEqual((p["부천시"]["총인구(명)"], p["부천시"]["증감(%)"], p["부천시"]["0~9세(%)"]), ("1000", "-50", "10"))
        self.assertEqual((p["부천시"]["학교(곳)"], p["부천시 원미구"]["학교(곳)"]), ("5", "3"))       # 구 줄을 시로 더함
        self.assertEqual((p["동두천시"]["시설(곳)"], p["안산시"]["학교(곳)"]), ("", ""))              # 없으면 빈칸
        self.assertEqual((m["시군구 수"], m["일반구 줄"], m["빈 칸"]), (8, 2, []))
        c = {r["칸"]: r for r in self.rows("columns.csv")}
        self.assertEqual((c["학교(곳)"]["덮는 시군구 수"], c["학교(곳)"]["값 있는 일반구 수"], c["학교(곳)"]["기준일"]), ("2", "2", "2026"))
        self.assertEqual(c["시설(곳)"]["기준일"], "2024")

    def test_incheon_group(self):
        """인천 옛 중구·동구는 한 줄: 수는 더하고, 비율은 더하지 않고 분자·분모로 다시 셈한다. 한 구만 있으면 비운다."""
        R.run(self.root, CONF, "2026-12-25", QUIET)
        r = self.profile()["중구·동구(제물포구·영종구)"]
        self.assertEqual((r["든 코드"], r["총인구(명)"], r["시설(곳)"], r["천명당 시설(곳)"]), ("28125·28155", "100", "19", "9.5"))
        one = [x for x in good() if x["C1"] != "23020"]
        pack(self.tar, {"101_DT_1YLA": text(one), "101_DT_1YLB": text(one)})
        R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET); R.run(self.root, CONF, "2026-12-25", QUIET)
        r = self.profile()["중구·동구(제물포구·영종구)"]
        self.assertEqual((r["시설(곳)"], r["천명당 시설(곳)"]), ("", ""))

    def test_city_from_its_gu(self):
        """시 줄 없이 일반구만 낸 표는 구가 다 있을 때만 더해 시 값을 만든다."""
        def rows(gus):
            return [dict(r, C1=c, C1_NM=NAMES[c]) for r in good() if r["C1"] == "31050" and r["PRD_DE"] == "2024" for c in gus] + [r for r in good() if r["C1"] != "31050"]
        for gus, want in ((("31051", "31052"), "8"), (("31051",), "")):
            city = {"PRD_DE": "2024", "PRD_SE": "A", "C1": "31050", "C1_NM": "부천시", "ITM_ID": "T0", "ITM_NM": ITEMS[0], "UNIT_NM": "개", "DT": "-"}
            pack(self.tar, {"101_DT_1YLA": text(rows(gus) + [city]), "101_DT_1YLB": text(good())})
            R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET); R.run(self.root, CONF, "2026-12-25", QUIET)
            self.assertEqual((self.profile()["부천시"]["시설(곳)"], self.profile()["부천시 원미구"]["시설(곳)"]), (want, "4"))

    def test_published_value_wins(self):
        rows = [dict(r, DT="8") if r["C1"] == "31050" and "÷" in r["ITM_NM"] and r["PRD_DE"] == "2024" else r for r in good()]
        pack(self.tar, {"101_DT_1YLA": text(rows), "101_DT_1YLB": text(rows)})
        R.run_kosis(self.tar, self.root, CONF, "2026-12-25", QUIET)
        m = R.run(self.root, CONF, "2026-12-25", QUIET)
        self.assertEqual(self.profile()["부천시"]["천명당 시설(곳)"], "8")   # 다시 셈하면 4 지만 원천이 낸 값
        self.assertEqual(m["낸 값과 다시 셈한 값이 다른 시군구 수(낸 값을 씀)"], {"천명당 시설": 1})

    def test_one_source_broken(self):
        with open(os.path.join(self.root, "data/sch/by_sigungu.csv"), "wb") as f:
            f.write(b"\xff\xff\x00")
        m = R.run(self.root, CONF, "2026-12-25", QUIET)
        self.assertEqual((m["빈 칸"], m["상태"]), (["학교"], "일부"))
        self.assertEqual(self.profile()["부천시"]["총인구(명)"], "1000")

    def test_does_not_overwrite_when_most_is_missing(self):
        R.run(self.root, CONF, "2026-12-25", QUIET)
        before = open(os.path.join(self.root, "data/region_profile/profile.csv"), "rb").read()
        for f in ("data/region_profile/by_sigungu.csv", "data/population/by_sigungu_202212.csv", "data/sch/by_sigungu.csv"):
            os.remove(os.path.join(self.root, f))
        self.assertEqual(R.run(self.root, CONF, "2026-12-26", QUIET), {})
        self.assertEqual(open(os.path.join(self.root, "data/region_profile/profile.csv"), "rb").read(), before)

    def test_waiting_table_becomes_a_column(self):
        conf = dict(CONF, **{"기다리는 칸": {"칸": [{"이름": "둘째 비율", "분류": "교육", "지표": "둘 째"}, {"이름": "아직", "분류": "교육", "지표": "없는 표"}]}})
        m = R.run(self.root, conf, "2026-12-25", QUIET)
        self.assertEqual(self.profile()["부천시"]["둘째 비율(개)"], "4")
        self.assertEqual(m["기다리는 칸"], ["아직"])

    def test_peers(self):
        R.run(self.root, CONF, "2026-12-25", QUIET)
        near = [r for r in self.rows("peers.csv") if r["시군구"] == "부천시"]
        self.assertTrue(near and all(r["닮은 시군구"] != "부천시" and "원미" not in r["닮은 시군구"] for r in near))
        d = [float(r["거리"]) for r in near if r["범위"] == "모든 시군구"]
        self.assertEqual(d, sorted(d))
        self.assertEqual({r["닮은 시군구"] for r in near if r["범위"] == "같은 종류"} - {"광명시", "평택시", "안산시", "동두천시"}, set())


class TTwice(unittest.TestCase):
    """옛 이름(광주광역시·전라남도, 경북 군위군)과 새 이름에 같은 줄이 두 번 실린 표준데이터를 한 번만 센다."""
    PLACES = [("전남광주통합특별시", "광산구", "12330"), ("전남광주통합특별시", "목포시", "12110"), ("대구광역시", "군위군", "27720"), ("경기도", "부천시", "41190")]

    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root = self.t.name
        self.codes = U.Codes([{"시도": a, "시군구": b, "시군구코드": c} for a, b, c in self.PLACES])
        self.us = {c: {"시도": a, "시군구": b, "시군구코드": c, "구분": R.kind(b), "든 코드": c} for a, b, c in self.PLACES}
        self.parks = [("광주광역시 광산구 월계동 1", "첫째공원"), ("광주광역시 광산구 월계동 2", "어린이공원"), ("광주광역시 광산구 월계동 3 (옆)", "어린이공원"), ("광주광역시 광산구 옛길 9", "옛 줄에만"),
                      ("전남광주통합특별시 광산구 월계동 1", "첫째"), ("전남광주통합특별시 광산구 월계동 3", "어린이공원"), ("전남광주통합특별시 광산구 새길 7", "새 줄에만"),
                      ("경상북도 군위군 군위읍 1", "군위공원"), ("대구광역시 군위군 군위읍 1", "군위공원"), ("전남광주통합특별시 목포시 1", "목포공원"),
                      ("경기도 부천시 상동 1", "같은공원"), ("경기도 부천시 상동 1", "같은공원")]
        n = {}
        for a, _ in self.parks:
            n[tuple(a.split()[:2])] = n.get(tuple(a.split()[:2]), 0) + 1
        put(os.path.join(self.root, "data/unified/by_sigungu.csv"), [{"저장소": "culture-standard", "자료id": "city-park", "자료": "공원", "시도": a, "시군구": b, "시군구코드": self.codes.code(a, b), "항목": "개수", "값": v,
                                                                     "기준일": "", "수집일": "2026-12-28", "원천": "u"} for (a, b), v in n.items()])

    def raw(self):
        p = os.path.join(self.root, "std/data/city-park"); os.makedirs(p)
        with gzip.open(os.path.join(p, "latest.csv.gz"), "wt", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f); w.writerow(["PARK_NM", "LNMADR", "RDNMADR"]); w.writerows([b, a, ""] for a, b in self.parks)
        return os.path.join(self.root, "std")

    def count(self, std):
        d = R.Data(self.root, self.codes, self.us, {}, std)
        return d.get("한표|culture-standard|city-park|*")[0], d.once["city-park"]

    def test_raw_rows(self):
        v, note = self.count(self.raw())
        self.assertEqual(v, {"12330": 5, "27720": 1, "12110": 1, "41190": 2})   # 광산구 4+3 에서 겹친 둘을 뺌. 부천처럼 이름이 하나인 곳은 그대로
        self.assertEqual((note["뺀 시군구"], note["뺀 줄"]), (2, 3))

    def test_two_uploaders_under_one_name(self):
        """광주시 목록을 옛 기관 이름과 새 기관 이름으로 한 번씩 올렸고 주소는 둘 다 옛 이름, 구가 새 주소로 또 올린 경우."""
        row = lambda who, sd, n: {"INSTT_NM": who, "PARK_NM": "가", "LNMADR": f"{sd} 광산구 월계동 {n}"}  # noqa: E731
        rows = [row(w, "광주광역시", n) for w in ("광주광역시", "전남광주통합특별시") for n in (1, 2, 2)] + [row("전남광주통합특별시 광산구", "전남광주통합특별시", n) for n in (2, 3)]
        self.assertEqual(R.twice(rows, "city-park", self.codes), {"12330": 4})   # 여덟 줄 → 1·2·2·3 네 곳

    def test_missing_or_broken_raw_uses_larger_name(self):
        """원표를 못 받았거나 깨져도 끝까지 가고, 두 배로 세지 않는다."""
        std = self.raw()
        p = os.path.join(std, "data/city-park/latest.csv.gz")
        whole = open(p, "rb").read()
        for b in (whole[:len(whole) // 2], b"not gzip"):
            open(p, "wb").write(b)
            self.assertEqual(self.count(std)[0], {"12330": 4, "27720": 1, "12110": 1, "41190": 2})
        v, note = self.count(os.path.join(self.root, "없음"))
        self.assertEqual(v["12330"], 4)
        self.assertIn("큰 쪽", note["방법"])

    def test_no_address_is_not_the_same(self):
        self.assertEqual(R.same_keys({"PARK_NM": "어린이공원", "LNMADR": "", "RDNMADR": "전남광주통합특별시 광산구"}, "city-park"), [])
        self.assertEqual(R.same_keys({"PARK_NM": "가", "LNMADR": "광주광역시 광산구 월계동"}, "city-park"), [])   # 번지가 없으면 모름
        self.assertEqual(R.same_keys({"FLCT_NM": "", "LCTN_ROAD_NM_ADDR": "광주광역시 광산구 길 1"}, "lifelong-facility"), [])
        self.assertEqual(R.twice([{"PARK_NM": "가", "LNMADR": "광주광역시 광산구"}, {"PARK_NM": "가", "LNMADR": "전남광주통합특별시 광산구"}], "city-park", self.codes), {})

    def test_every_standard_column_has_keys(self):
        conf = json.load(open(os.path.join(HERE, "catalog/region_profile.json"), encoding="utf-8"))
        used = {c[k].split("|")[2] for c in conf["칸"] for k in ("있는 값", "위", "아래") if c.get(k, "").startswith("한표|culture-standard")}
        self.assertEqual(used, set(R.SAME))


class TConfig(unittest.TestCase):
    def test_definition_file(self):
        conf = json.load(open(os.path.join(HERE, "catalog/region_profile.json"), encoding="utf-8"))
        names = [c["이름"] for c in conf["칸"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(60 <= len(names) <= 90)
        ids = {i["id"] for i in json.load(open(os.path.join(HERE, "catalog/indicators.json"), encoding="utf-8"))["지표"]}
        for c in conf["칸"]:
            self.assertTrue(c["뜻"] and c["단위"] and c["견주기"] in ("된다", "낸 곳만", "일부 지역만"), c["이름"])
            for k in ("있는 값", "위", "아래"):
                kind, _, rest = c.get(k, "").partition("|")
                if kind.startswith("지표"):
                    self.assertIn(rest, ids)
                if kind:
                    self.assertTrue(hasattr(R.Data, "_" + kind.replace(" 5년전", "").replace(" 한해전", "")), kind)
        self.assertTrue(set(conf["닮은 시군구"]["칸"]) <= set(names))


if __name__ == "__main__":
    unittest.main()
