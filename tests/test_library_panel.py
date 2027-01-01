import copy, csv, gzip, io, json, os, re, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import library_panel as L

HERE = os.path.join(os.path.dirname(__file__), "..")
QUIET = lambda *a, **k: None  # noqa: E731


def read(p):
    with open(p, encoding="utf-8-sig") as f:
        return f.read()


CONF = json.loads(read(os.path.join(HERE, "catalog", "library_panel.json")))
COLS = {"연면적": "연면적", "장서_도서": "장서", "좌석": "좌석", "대출_어린이": "어린이", "대출_청소년": "청소년", "대출_성인": "성인", "정규직_사서": "사서", "정규직": "정규직", "개관일수": "개관일"}


def mini(years):
    """진짜 정의에서 항목 몇 개만 남기고 칸 이름을 쉬운 것으로 바꾼 정의. 2012년만 표가 두 장."""
    c = copy.deepcopy(CONF)
    c["표"] = {y: [f"{y}_표_{i}" for i in (1, 2)] if y == "2012" else [f"{y}_표"] for y in years}
    c["공표 합계가 든 표"] = {"2025": "2025_편집본"}
    ident = {"구분": "구분", "시도": "지역", "시군구": "시군구", "설립주체": "설립주체", "운영방식": "운영방식", "개관년도": "개관년도", "도서관명": "도서관명", "주소": "주소"}
    c["식별 칸"] = {y: dict(ident, **({} if y == "2014" else {"도서관코드": "도서관코드"})) for y in years}
    items = []
    for it in c["항목"]:
        if it["이름"] in COLS:
            it["칸"] = {y: [("2:" if y == "2012" and it["이름"].startswith("대출") else "1:" if y == "2012" else "") + COLS[it["이름"]]] for y in years}
            items.append(it)
        elif it["이름"] == "대출":
            items.append(it)
        elif it["이름"] in {x[1] for x in L.PER} | set(c["프로필"]["항목"]):   # 인구로 나눌 항목은 정의에 있어야 한다
            it["칸"] = {}
            it.pop("더한 항목", None)
            items.append(it)
    c["항목"] = items
    c["손으로 이은 것"] = []
    return c


def lib(name, code="", sgg="부천시", sido="경기", opened="2000", area=1000, loans=30000, books=50000, owner="지자체", addr="", kind="공공(일반)", **more):
    return dict({"구분": kind, "지역": sido, "시군구": sgg, "설립주체": owner, "운영방식": "직영", "개관년도": opened, "도서관명": name, "주소": addr, "도서관코드": code, "연면적": area, "장서": books, "좌석": 200,
                 "어린이": loans // 3, "청소년": loans // 3, "성인": loans - loans // 3 * 2, "사서": 3, "정규직": 5, "개관일": 300}, **more)


def put_table(p, rows, drop=()):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    head = [k for k in rows[0] if k not in drop]
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=head, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    with gzip.open(p, "wt", encoding="utf-8-sig") as f:
        f.write(s.getvalue())


def put_csv(p, rows):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


PEOPLE = [("경기도", "부천시", "4119000000", 1000), ("경기도", "부천시 원미구", "4119200000", 600), ("경기도", "여주시", "4167000000", 200), ("인천광역시", "제물포구", "2812500000", 100), ("인천광역시", "영종구", "2815500000", 60),
          ("인천광역시", "서해구", "2827500000", 90), ("인천광역시", "검단구", "2829000000", 50), ("대구광역시", "군위군", "2772000000", 20), ("세종특별자치시", "", "3611000000", 300), ("전남광주통합특별시", "동구", "1221000000", 80)]


class Panel(unittest.TestCase):
    def root(self, tables):
        d = tempfile.mkdtemp()
        src = os.path.join(d, "data", "libsta_ref", "tables")
        for y, rows in tables.items():
            if y == "2012":   # 둘째 장은 차례를 뒤집어 도서관코드로 잇는지 본다
                put_table(os.path.join(src, "2012_표_1.csv.gz"), rows, drop=("어린이", "청소년", "성인"))
                put_table(os.path.join(src, "2012_표_2.csv.gz"), rows[::-1], drop=("연면적", "장서", "좌석", "사서", "정규직", "개관일"))
            else:
                put_table(os.path.join(src, f"{y}_표.csv.gz"), rows, drop=("도서관코드",) if y == "2014" else ())
        put_csv(os.path.join(d, "data", "population", "by_sigungu.csv"), [{"시도": a, "시군구": b, "행정기관코드": c, "총인구": n, "statsYm": "202610"} for a, b, c, n in PEOPLE])
        old = [(a, {"제물포구": "중구", "영종구": "동구", "서해구": "서구"}.get(b, b), c, n) for a, b, c, n in PEOPLE if b != "검단구"]
        put_csv(os.path.join(d, "data", "population", "by_sigungu_202512.csv"), [{"시도": a, "시군구": b, "행정기관코드": c, "총인구": n, "statsYm": "202512"} for a, b, c, n in old])
        return d

    def go(self, tables, conf=None):
        d = self.root(tables)
        p = os.path.join(d, "밖")
        meta = L.run(root=d, conf=conf or mini(sorted(tables)), private=p, today="2026-12-26", log=QUIET)
        with gzip.open(os.path.join(p, "library_panel.csv.gz"), "rt", encoding="utf-8-sig") as f:
            panel = list(csv.DictReader(f))
        return d, meta, panel, L.read_csv(os.path.join(d, L.OUT, "by_sigungu_year.csv"))

    # ── 수와 이름 ──
    def test_number(self):
        self.assertEqual(L.number("1,234"), (1234.0, ""))
        self.assertEqual(L.number(""), (None, ""))
        self.assertEqual(L.number("-"), (None, ""))
        self.assertEqual(L.number("2430㎡"), (2430.0, "글이 섞인 값"))
        self.assertEqual(L.number("280788//자동화 구축"), (280788.0, "글이 섞인 값"))
        self.assertEqual(L.number("1.021.9"), (None, "못 읽은 값"))       # 짐작하지 않는다
        self.assertEqual(L.number("공공(일반)에만 있는 통계항목"), (None, ""))

    def test_place(self):
        old = CONF["옛 시군구"]
        self.assertEqual(L.place("경기도", "부천시 원미구", old), ("경기도", "부천시"))
        self.assertEqual(L.place("충북", "청원군", old), ("충청북도", "청주시"))
        self.assertEqual(L.place("경북", "군위군", old), ("대구광역시", "군위군"))
        self.assertEqual(L.place("충남", "연기군", old), (L.SEJONG, L.SEJONG))
        self.assertEqual(L.place("세종", "", old), (L.SEJONG, L.SEJONG))
        self.assertEqual(L.place("인천", "서구", old), ("인천광역시", "서구"))    # 2026년 나뉜 구로는 가르지 않는다

    def test_old_name_in_brackets(self):
        self.assertIn("소하어린이도서관", L.names_of("광명시충현도서관(구 소하어린이도서관)"))
        self.assertEqual(L.loose("경기도교육청여주가남도서관", "여주시"), L.loose("여주가남교육도서관", "여주시"))

    # ── 정의 ──
    def test_catalog(self):
        years = [str(y) for y in range(2007, 2026)]
        self.assertEqual(sorted(CONF["표"]), years)
        self.assertEqual(sorted(L.by_year(CONF["식별 칸"])), years)
        names = [i["이름"] for i in CONF["항목"]]
        self.assertEqual(len(names), len(set(names)))
        for it in CONF["항목"]:
            self.assertTrue(bool(it.get("칸")) != bool(it.get("더한 항목")), it["이름"])
            self.assertIn(it["집계"], ("합", "평균", "없음"))
            self.assertEqual(it["집계"] == "없음", "공개" not in it, it["이름"])
            for p in it.get("더한 항목", []):
                self.assertIn(p, names)
            seen = []
            for k, cols in it.get("칸", {}).items():
                self.assertEqual(len(cols), len(set(cols)), (it["이름"], k))
                for y in L.years_of(k):
                    seen.append(y)
                    two = len(CONF["표"][y]) == 2
                    self.assertTrue(all(bool(re.match(r"[12]:", c)) == two for c in cols), (it["이름"], y))
                    for c in cols:
                        self.assertNotRegex(c, r"성명|직급|비고|전화|홈페이지|주소")   # 사람을 가리키는 칸은 쓰지 않는다
            self.assertEqual(len(seen), len(set(seen)), it["이름"])
        for n in CONF["프로필"]["항목"] + list({x[1] for x in L.PER}):
            self.assertIn(n, names)

    # ── 잇기 ──
    def test_link_across_code_gap(self):
        conf = mini(["2012", "2014", "2019", "2025"])
        t = {"2012": [lib("부천시립상동도서관", "206", "부천시 원미구"), lib("여주군립도서관", "207", "여주군", area=700)],
             "2014": [lib("부천시립 상동도서관", sgg="부천시 원미구"), lib("세종도서관(구 여주군립도서관)", sgg="여주군", area=700), lib("잠깐있던도서관", opened="2013", area=90)],
             "2019": [lib("부천시립상동도서관", "206"), lib("세종도서관", "207", "여주시", area=700)],
             "2025": [lib("부천시립상동도서관", "206"), lib("세종도서관", "207", "여주시", area=700)]}
        _, meta, panel, sgg = self.go(t, conf)
        by = {}
        for r in panel:
            by.setdefault(r["도서관ID"], []).append(r["실적연도"])
        self.assertEqual(by["L206"], ["2012", "2014", "2019", "2025"])
        self.assertEqual(by["L207"], ["2012", "2014", "2019", "2025"])
        self.assertEqual([v for k, v in by.items() if k.startswith("N")], [["2014"]])
        self.assertEqual({r["시군구"] for r in panel if r["도서관ID"] == "L207"}, {"여주시"})
        self.assertEqual(meta["같은 도서관 잇기"]["코드 있는 관에 못 이은 줄"], 1)
        self.assertEqual(meta["상태"], "완료")
        self.assertEqual(next(r["대출(권)"] for r in panel if r["실적연도"] == "2012" and r["도서관ID"] == "L206"), "30000")   # 둘째 장에서 온 값

    def test_never_merge_two_in_one_year(self):
        t = {"2012": [lib("푸른도서관", "1"), lib("부천시립푸른도서관", "2", opened="2005", area=3000)],
             "2014": [lib("푸른어린이도서관", opened="2010", area=50), lib("시립푸른도서관", opened="2011", area=60)],
             "2019": [lib("푸른도서관", "1"), lib("부천시립푸른도서관", "2", opened="2005", area=3000)], "2025": [lib("푸른도서관", "1"), lib("부천시립푸른도서관", "2", opened="2005", area=3000)]}
        _, _, panel, _ = self.go(t)
        seen = [(r["도서관ID"], r["실적연도"]) for r in panel]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(sum(1 for r in panel if r["실적연도"] == "2014" and r["도서관ID"].startswith("L")), 0)   # 후보가 둘이면 잇지 않는다

    def test_changed_code_same_name(self):
        t = {"2012": [lib("새날도서관", "1")], "2014": [lib("새날도서관")], "2019": [lib("새날도서관", "1")], "2025": [lib("새날도서관", "9")]}
        _, _, panel, _ = self.go(t)
        self.assertEqual({r["도서관ID"] for r in panel}, {"L1"})
        self.assertEqual([r["이음 근거"] for r in panel], ["도서관코드", "이름 같음", "도서관코드", "코드 바뀜(이름 같음)"])
        self.assertEqual(panel[-1]["도서관코드"], "9")

    def test_manual_pair(self):
        conf = mini(["2012", "2019", "2025"])
        conf["손으로 이은 것"] = [{"앞 코드": "1", "뒤 코드": "9", "까닭": "같은 건물"}]
        t = {"2012": [lib("대야어린이도서관", "1")], "2019": [lib("대야어린이도서관", "1")], "2025": [lib("빛도서관", "9")]}
        self.assertEqual({r["도서관ID"] for r in self.go(t, conf)[2]}, {"L1"})

    def test_blank_sigungu(self):
        t = {"2012": [lib("물푸레도서관", "1", ""), lib("길가람골도서관", "2", "", addr="경기도 여주시 어느길 1"), lib("모름도서관", "3", "", addr="경기도 어딘가")], "2019": [lib("물푸레도서관", "1", "부천시")], "2025": [lib("물푸레도서관", "1")]}
        got = {r["도서관명"]: r["시군구"] for r in self.go(t)[2] if r["실적연도"] == "2012"}
        self.assertEqual(got, {"물푸레도서관": "부천시", "길가람골도서관": "여주시", "모름도서관": ""})

    # ── 표시 ──
    def test_spike_is_marked_not_changed(self):
        t = {"2012": [lib("가람골도서관", "1")], "2014": [lib("가람골도서관", loans=3000000)], "2019": [lib("가람골도서관", "1")], "2025": [lib("가람골도서관", "1")]}
        conf = mini(sorted(t))
        conf["튐"]["이웃 해"] = 9
        d, meta, panel, sgg = self.go(t, conf)
        r = next(r for r in panel if r["실적연도"] == "2014")
        self.assertEqual(r["대출(권)"], "3000000")
        self.assertIn("앞뒤 해보다 100배 큼(대출)", r["표시"])
        self.assertIn("대출 1관", next(r for r in sgg if r["실적연도"] == "2014")["의심 값이 든 항목"])
        nat = {(r["실적연도"], r["항목"]): r for r in L.read_csv(os.path.join(d, L.OUT, "national_year.csv"))}
        self.assertEqual((nat["2014", "대출"]["값"], nat["2014", "대출"]["의심 값을 뺀 값"], nat["2014", "대출"]["의심 관 수"]), ("3000000", "", "1"))

    def test_first_year_low_is_not_doubt(self):
        t = {"2012": [lib("가람골도서관", "1", opened="2012", loans=300)], "2014": [lib("가람골도서관", opened="2012")], "2019": [lib("가람골도서관", "1", opened="2012")], "2025": [lib("가람골도서관", "1", opened="2012")]}
        self.assertFalse(any("대출" in r["표시"] for r in self.go(t)[2]))

    # ── 공개 집계 ──
    def test_public_tables(self):
        two = [lib("가람골도서관", "1"), lib("나래골도서관", "2", area=2000, loans=60000)]
        t = {"2012": two, "2014": two, "2019": two, "2025": two + [lib("옛중구도서관", "3", "중구", "인천"), lib("옛동구도서관", "4", "동구", "인천"), lib("무등골도서관", "6", "동구", "광주"), lib("홀로도서관", "5", "여주시")]}
        d, meta, panel, sgg = self.go(t)
        b = next(r for r in sgg if (r["실적연도"], r["시군구"]) == ("2025", "부천시"))
        self.assertEqual((b["도서관 수"], b["연면적(㎡)"], b["대출(권)"], b["1인당 대출(권)"], b["인구"], b["한 관 평균 개관일수(일)"], b["시군구코드"]), ("2", "3000", "90000", "90", "1000", "300", "41190"))
        old = next(r for r in sgg if (r["실적연도"], r["시군구"]) == ("2014", "부천시"))
        self.assertEqual((old["인구"], old["1인당 대출(권)"]), ("", ""))                       # 인구가 없는 해는 비운다
        i = next(r for r in sgg if r["시도"] == "인천광역시")
        self.assertEqual((i["시군구"], i["든 코드"], i["도서관 수"], i["인구"]), ("중구·동구(제물포구·영종구)", "28125·28155", "2", "160"))
        self.assertEqual(next(r for r in sgg if r["시도"] == "광주광역시")["시군구코드"], "12210")   # 인천 동구와 섞이지 않는다
        one = next(r for r in sgg if (r["실적연도"], r["시군구"]) == ("2025", "여주시"))
        self.assertEqual((one["연면적(㎡)"], one["정규직(명)"], one["대출_성인(권)"], one["대출(권)"], one["좌석(석)"]), ("", "", "", "30000", "200"))
        self.assertIn("하나뿐", one["비고"])
        for f in os.listdir(os.path.join(d, L.OUT)):   # 공개 폴더 어디에도 관 이름·코드 줄이 없다
            s = read(os.path.join(d, L.OUT, f))
            for word in ("가람골도서관", "홀로도서관", "무등골도서관"):
                self.assertNotIn(word, s, f)
        self.assertEqual(sorted(os.listdir(os.path.join(d, L.OUT))), ["by_sido_year.csv", "by_sigungu_year.csv", "columns.csv", "meta.json", "national_year.csv"])
        self.assertEqual(sorted(os.listdir(os.path.join(d, "밖"))), ["library_panel.csv.gz", "library_peers.csv.gz", "library_profile.csv.gz"])

    def test_same_as_indicators(self):
        t = {"2025": [lib("가람골도서관", "1"), lib("나래골도서관", "2")]}
        d = self.root(t)
        put_csv(os.path.join(d, "data", "indicators", "by_sigungu_2025.csv"), [{"시도": "경기", "시군구": "부천시", "지표id": "lib_count", "지표": "공공도서관 수", "값": "2.0"}, {"시도": "경기", "시군구": "부천시", "지표id": "loans_pc", "지표": "1인당 대출", "값": "61.0"}])
        put_table(os.path.join(d, "data", "libsta_ref", "tables", "2025_편집본.csv.gz"), [{"연면적_㎡_2000": "", "장서_권_100000": "", "좌석_1": ""}])
        m = L.run(root=d, conf=mini(["2025"]), today="2026-12-26", log=QUIET)["맞대 보기"]
        self.assertEqual(m["근거 숫자 표(data/indicators)"]["2025"], {"견준 값": 2, "다름": 1, "보기": ["경기 부천시 1인당 대출: 61.0 / 60"]})
        got = m["공표 전국 합(편집본 칸 이름에 적힌 수)"]["2025"]
        self.assertEqual(got["견준 원표 칸"] - got["공표 합과 같음"], len(got["다름"]))
        self.assertIn("좌석=400", got["다름"])
        self.assertNotIn("연면적=2000", got["다름"])

    def test_share_written_again_is_dropped_from_sums(self):
        """한 관에 적힌 전체를 다른 관이 나눠 또 적은 값은 합에서만 빠지고 관마다의 값은 남는다."""
        c = mini(["2025"])
        next(i for i in c["항목"] if i["이름"] == "전자자료_이용")["칸"] = {"2025": ["전자"]}
        d = self.root({"2025": [lib("가람골도서관", "1", **{"전자": 300}), lib("나래골도서관", "2", **{"전자": 100}), lib("다솜골도서관", "3", **{"전자": 100}), lib("홀로도서관", "5", "여주시", **{"전자": 100})]})
        one = {"해": "2025", "시도": "경기", "시군구": "부천시", "지표id": "e_use_pc", "항목": "전자자료_이용", "전체": 300, "되풀이한 값": [100], "되풀이한 관 수": 2}
        os.makedirs(os.path.join(d, "catalog"), exist_ok=True)
        with open(os.path.join(d, "catalog", "indicators.json"), "w", encoding="utf-8") as f:
            json.dump({"두 번 더해진 값": {"줄": [one]}}, f, ensure_ascii=False)
        m = L.run(root=d, conf=c, private=os.path.join(d, "밖"), today="2027-01-01", log=QUIET)
        b = next(r for r in L.read_csv(os.path.join(d, L.OUT, "by_sigungu_year.csv")) if r["시군구"] == "부천시")
        self.assertEqual((b["전자자료_이용(회)"], b["1인당 전자자료 이용(회)"], b["도서관 수"]), ("300", "0.3", "3"))
        self.assertIn("200", b["비고"])
        nat = {r["항목"]: r["값"] for r in L.read_csv(os.path.join(d, L.OUT, "national_year.csv"))}
        self.assertEqual(nat["전자자료_이용"], "400")                                 # 여주의 같은 값은 그대로
        self.assertEqual(m["두 번 더해져 뺀 값"][0]["뺀 관"], 2)
        with gzip.open(os.path.join(d, "밖", "library_panel.csv.gz"), "rt", encoding="utf-8-sig") as f:
            p = {r["도서관명"]: r for r in csv.DictReader(f)}
        self.assertEqual(p["나래골도서관"]["전자자료_이용(회)"], "100")
        self.assertIn("합에서 뺌", p["나래골도서관"]["표시"])

    def test_population_kept(self):
        """KOSIS 표에서 지난 해 인구가 밀려나도 앞서 쓴 값을 이어 쓴다."""
        t = {y: [lib("가람골도서관", "1"), lib("나래골도서관", "2")] for y in ("2019", "2025")}
        d = self.root(t)
        put_csv(os.path.join(d, L.OUT, "by_sigungu_year.csv"), [{"실적연도": "2019", "시도": "경기도", "시군구": "부천시", "인구": "500", "인구 출처": "KOSIS e-지방지표의 주민등록 인구 201912"}])
        L.run(root=d, conf=mini(["2019", "2025"]), today="2026-12-26", log=QUIET)
        r = next(r for r in L.read_csv(os.path.join(d, L.OUT, "by_sigungu_year.csv")) if r["실적연도"] == "2019")
        self.assertEqual((r["인구"], r["1인당 대출(권)"], r["인구 출처"]), ("500", "120", "KOSIS e-지방지표의 주민등록 인구 201912"))

    # ── 프로필·닮은 도서관 ──
    def test_profile_and_peers(self):
        many = lambda n: [lib(f"도서관{chr(0xAC00 + i * 30)}{i}", str(100 + i), area=1000 + i * 100, books=50000 + i * 1000, loans=10000 * (i + 1)) for i in range(n)]  # noqa: E731
        t = {"2014": many(12), "2019": many(12), "2025": [dict(r, 성인=r["성인"] * 2) for r in many(12)] + [lib("어린이관", "900", kind="공공(어린이)"), lib("교육청관", "901", owner="교육청")]}
        d = self.go(t)[0]
        def rd(n):
            with gzip.open(os.path.join(d, "밖", n), "rt", encoding="utf-8-sig") as f:
                return list(csv.DictReader(f))
        p = {r["도서관명"]: r for r in rd("library_profile.csv.gz")}
        top = p[max((n for n in p if n[-2:] == "11"))]
        self.assertGreater(int(top["대출 무리 안 백분위"]), 90)
        self.assertEqual(p["어린이관"]["대출 무리 안 백분위"], "")                              # 무리가 열 관이 안 되면 비운다
        self.assertEqual(top["대출 5년 증감률(%)"], "")                                      # 2020년 표가 없다
        near = rd("library_peers.csv.gz")
        self.assertNotIn("교육청관", {r["닮은 도서관명"] for r in near})                       # 설립주체가 다르면 견주지 않는다
        for i in {r["도서관ID"] for r in near}:
            x = [float(r["거리"]) for r in near if r["도서관ID"] == i]
            self.assertEqual(x, sorted(x))
            self.assertLessEqual(len(x), 10)
            self.assertNotIn(i, [r["닮은 도서관ID"] for r in near if r["도서관ID"] == i])

    def test_growth_skips_covid_and_doubt(self):
        t = {"2015": [lib("가람골도서관", "1", loans=60000)], "2019": [lib("가람골도서관", "1", loans=40000)], "2020": [lib("가람골도서관", "1", loans=9000)], "2025": [lib("가람골도서관", "1", loans=30000)]}
        d = self.go(t)[0]
        with gzip.open(os.path.join(d, "밖", "library_profile.csv.gz"), "rt", encoding="utf-8-sig") as f:
            r = next(csv.DictReader(f))
        self.assertEqual((r["대출 5년 증감률(%)"], r["대출 10년 증감률(%)"], r["대출 2019년 대비 증감률(%)"], r["장서_도서 5년 증감률(%)"]), ("", "-50", "-25", "0"))

    def test_incheon_new_district(self):
        t = {"2025": [lib("검단골도서관", "7", "서구", "인천"), lib("가정골도서관", "8", "서구", "인천")]}
        d = self.root(t)
        put_csv(os.path.join(d, "data", "libsta", "2025", "인천-검단구.csv"), [{"libCode": "7", "x": "1"}])
        p = os.path.join(d, "밖")
        L.run(root=d, conf=mini(["2025"]), private=p, today="2026-12-26", log=QUIET)
        with gzip.open(os.path.join(p, "library_panel.csv.gz"), "rt", encoding="utf-8-sig") as f:
            got = {r["도서관코드"]: (r["시군구"], r["시군구코드"], bool(r["표시"])) for r in csv.DictReader(f)}
        self.assertEqual(got, {"7": ("서구", "28290", False), "8": ("서구", "28275", True)})

    # ── 깨진 입력 ──
    def test_missing_column_left_blank(self):
        t = {"2019": [lib("가람골도서관", "1"), lib("나래골도서관", "2")], "2025": [lib("가람골도서관", "1"), lib("나래골도서관", "2")]}
        d = self.root(t)
        put_table(os.path.join(d, "data", "libsta_ref", "tables", "2025_표.csv.gz"), t["2025"], drop=("장서",))
        m = L.run(root=d, conf=mini(["2019", "2025"]), today="2026-12-26", log=QUIET)
        self.assertEqual(m["원표에서 못 찾은 칸"], ["2025 장서_도서: 장서"])
        self.assertEqual(m["상태"], "일부")
        self.assertEqual({r["실적연도"]: r["장서_도서(권)"] for r in L.read_csv(os.path.join(d, L.OUT, "by_sigungu_year.csv"))}, {"2019": "100000", "2025": ""})

    def test_new_year_waits(self):
        t = {"2019": [lib("가람골도서관", "1")], "2025": [lib("가람골도서관", "1")]}
        d = self.root(t)
        put_table(os.path.join(d, "data", "libsta_ref", "tables", "2026_표.csv.gz"), t["2025"])
        m = L.run(root=d, conf=mini(["2019", "2025"]), today="2026-12-26", log=QUIET)
        self.assertEqual((m["짝을 아직 안 맞춘 해"], m["상태"]), (["2026"], "일부"))
        self.assertNotIn("2026", {r["실적연도"] for r in L.read_csv(os.path.join(d, L.OUT, "by_sigungu_year.csv"))})

    def test_broken_input(self):
        t = {y: [lib("가람골도서관", "1")] for y in ("2012", "2019", "2025")}
        d = self.root(t)
        with open(os.path.join(d, "data", "libsta_ref", "tables", "2019_표.csv.gz"), "wb") as f:
            f.write(b"not gzip")
        m = L.run(root=d, conf=mini(sorted(t)), today="2026-12-26", log=QUIET)
        self.assertEqual((m["못 읽은 해"], m["상태"]), (["2019"], "일부"))                       # 한 해가 깨져도 끝까지
        keep = read(os.path.join(d, L.OUT, "by_sigungu_year.csv"))
        os.remove(os.path.join(d, "data", "libsta_ref", "tables", "2025_표.csv.gz"))
        self.assertEqual(L.run(root=d, conf=mini(sorted(t)), today="2026-12-27", log=QUIET), {})    # 원표를 못 되돌린 날은 앞선 표를 지킨다
        self.assertEqual(read(os.path.join(d, L.OUT, "by_sigungu_year.csv")), keep)

    def test_private_folder_outside_repo(self):
        r = subprocess.run([sys.executable, os.path.join(HERE, "collectors", "library_panel.py"), "--private", os.path.join(HERE, "data", "library_panel")], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("저장소 밖", r.stderr)

    # ── 워크플로 ──
    def test_workflow_step(self):
        wf = read(os.path.join(HERE, ".github", "workflows", "unify.yml"))
        steps = re.split(r"\n      - ", wf)
        at = {k: next(i for i, s in enumerate(steps) if re.search(k, s)) for k in ("move_private.sh restore", "collectors/indicators.py", "collectors/library_panel.py", r"run: bash collectors/move_private.sh\s*$")}
        order = list(at.values())
        self.assertEqual(order, sorted(order))                                        # 원표를 되돌린 뒤, 다시 옮기기 앞
        mine = steps[at["collectors/library_panel.py"]]
        self.assertIn("continue-on-error: true", mine)                                # 실패해도 나머지를 막지 않는다
        self.assertRegex(mine, r"--private /tmp/")
        self.assertNotIn("data/library_panel/library_", mine)

    # ── 올린 표 ──
    def test_committed_tables(self):
        d = os.path.join(HERE, "data", "library_panel")
        rows = L.read_csv(os.path.join(d, "by_sigungu_year.csv"))
        if not rows:
            self.skipTest("아직 만들지 않음")
        self.assertFalse({"도서관명", "도서관코드", "도서관ID", "주소", "전화"} & set(rows[0]))
        shut = [L.head_of(i) for i in CONF["항목"] if i.get("공개") == "둘부터"]
        for r in rows:
            if r["도서관 수"] == "1":
                self.assertFalse(any(r[c] for c in shut), (r["실적연도"], r["시군구"]))
        nat = {(r["실적연도"], r["항목"]): float(r["값"]) for r in L.read_csv(os.path.join(d, "national_year.csv"))}
        for y in {r["실적연도"] for r in rows}:
            self.assertEqual(sum(int(r["도서관 수"]) for r in rows if r["실적연도"] == y), nat[y, "도서관 수"])
            self.assertAlmostEqual(sum(float(r["대출(권)"] or 0) for r in rows if r["실적연도"] == y), nat[y, "대출"], delta=2)


if __name__ == "__main__":
    unittest.main()
