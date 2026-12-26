import csv, glob, gzip, io, json, os, re, shutil, subprocess, sys, tarfile, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import small_library as S

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
QUIET = lambda *a, **k: None  # noqa: E731


def read(p):
    with open(p, encoding="utf-8-sig") as f:
        return f.read()


CONF = json.loads(read(os.path.join(HERE, "catalog", "small_library.json")))
B = "작년한해도서관예산현황_"
SHORT = {"경기도": "경기", "광주광역시": "광주", "인천광역시": "인천"}


def lib(name, no="", sgg="부천시", sido="경기도", opened="2010", who="사립", books=3017, loans=900, users=2000, buy=1000000, run=500000, prog=True, librarian=0):
    """관 하나. 판마다의 원표 줄은 r22·r24·r25·listed 가 만든다."""
    return dict(name=name, no=no, sgg=sgg, sido=sido, opened=opened, who=who, books=books, loans=loans, users=users, buy=buy, run=run, prog=prog, librarian=librarian)


def r22(x):
    lend, y = x["loans"] is not None, lambda b: "그렇다" if b else "그렇지 않다"
    return {"번호": x["no"], "도서관명": x["name"], "지역": SHORT[x["sido"]], "시군구": x["sgg"], "설립주체": x["who"], "개관년도": x["opened"], "건물면적": "80.5", "열람": "20", "도서자료인쇄_현재총보유장서수": x["books"],
            "도서자료인쇄_연간증가장서수": "150", "연간도서대출권수": x["loans"] if lend else " ", "이용자수_연간총이용자수": x["users"], "이용자수_1일평균이용자수": x["users"] // 250,
            "독서프로그램수및참가자수_프로그램수": "1" if x["prog"] else " ", "문화프로그램수및참가자수_프로그램수": "2" if x["prog"] else " ", "독서프로그램수및참가자수_참가자수": "10" if x["prog"] else " ", "문화프로그램수및참가자수_참가자수": "20" if x["prog"] else " ",
            "인력현황및교육현황_직원수_직원배치": "1", "인력현황및교육현황_자원봉사자수_봉사자배치": "2", B + "인건비": "0", B + "도서구입비": x["buy"], B + "운영비": x["run"], B + "합계": x["buy"] + x["run"], "이전년도지원내역_예산": " ",
            "외부도서대출여부": "가능" if lend else "불가능", "공공도서관과연계_상호대차서비스제공유무": "그렇다", "공공도서관과연계_순회사서서비스활용유무": y(x["who"] == "사립"), "공공도서관과연계_지자체및공공도서관으로부터지원여부": y(True),
            "독서및문화프로그램_실시여부": "실시" if x["prog"] else "미실시"}


def r24(x):
    lend, y = x["loans"] is not None, lambda b: "제공" if b else "미제공"
    return {"도서관일련번호": x["no"], "도서관명": x["name"], "지역": x["sido"], "시군구": x["sgg"], "설립주체": x["who"], "개관년도": x["opened"], "건물면적": "81", "열람": "20", "도서자료인쇄_현재총보유장서수": x["books"],
            "도서자료인쇄_연간증가장서수": "150", "연간대출도서수": x["loans"] if lend else " ", "연간평균이용자수": x["users"], "1일평균이용자수": x["users"] // 250, "독서및문화프로그램_프로그램수": "3" if x["prog"] else " ",
            "독서및문화프로그램_참가자수": "30" if x["prog"] else " ", "직원수": "1", "사서자격보유직원수": x["librarian"], "자원봉사자수": "2", "인건비": "0", "자료구입비": x["buy"], "운영비": x["run"], "합계": x["buy"] + x["run"], "이전년도지원내역_예산": " ",
            "도서외부대출가능여부": "가능" if lend else "불가능", "상호대차서비스제공여부": "제공", "순회사서서비스제공여부": y(x["who"] == "사립"), "지자체및공공도서관으로부터지원여부": "지원", "독서및문화프로그램_실시여부": "실시" if x["prog"] else "미실시"}


def r25(x, year="2025"):
    return {"평가년도": year, "도서관구분": "LIBTYPE000002003", "도서관명": x["name"], "행정구역": SHORT[x["sido"]], "시군구": x["sgg"], "장서수": x["books"], "사서수": x["librarian"], "방문자수": x["users"], "자료구입비(원)": x["buy"]}


def listed(x, addr=None):
    return {"도서관명": x["name"], "우편번호": "14600", "주소": addr or f"{x['sido']} {x['sgg']} 비밀로 1", "주소상세": "101동 관리동", "운영주체": x["who"], "도서수": x["books"], "개관년도": x["opened"]}


def put(p, rows, gz=False):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    with (gzip.open(p, "wt", encoding="utf-8-sig") if gz else open(p, "w", encoding="utf-8-sig", newline="")) as f:
        f.write(s.getvalue())


PEOPLE = [("경기도", "부천시", "4119000000", 1000), ("경기도", "부천시 원미구", "4119200000", 600), ("경기도", "여주시", "4167000000", 200), ("인천광역시", "제물포구", "2812500000", 100), ("인천광역시", "영종구", "2815500000", 60),
          ("전남광주통합특별시", "동구", "1221000000", 80), ("전남광주통합특별시", "담양군", "4671000000", 40)]
FILLER = [lib(f"채움{c}작은도서관", str(900 + i), books=4001 + i * 13, opened=str(1990 + i)) for i, c in enumerate("가나다")]   # 부천이 셋보다 많게


class Small(unittest.TestCase):
    def setup(self, e22, e24, e25, now, year="2025"):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, "catalog"))
        for f in ("small_library.json", "library_panel.json"):
            shutil.copy(os.path.join(HERE, "catalog", f), os.path.join(d, "catalog", f))
        for y, rows, f in (("2022", e22, r22), ("2024", e24, r24)):
            for k in {(x["sido"], x["sgg"]) for x in rows}:
                put(os.path.join(d, "밖", "data", "libsta_small", y, f"{SHORT[k[0]]}-{k[1]}.csv"), [f(x) for x in rows if (x["sido"], x["sgg"]) == k])
        put(os.path.join(d, "files", "data", "15072349", "latest.csv.gz"), [r25(x, year) for x in e25], True)
        put(os.path.join(d, "files", "data", "15152519", "latest.csv.gz"), [x if "주소" in x else listed(x) for x in now], True)
        for f in ("by_sigungu.csv", "by_sigungu_202412.csv"):
            put(os.path.join(d, "data", "population", f), [{"시도": a, "시군구": b, "행정기관코드": c, "총인구": n, "statsYm": "202412" if "2024" in f else "202610"} for a, b, c, n in PEOPLE])
        return d

    def go(self, *eds, d=None, **k):
        d = d or self.setup(*eds, **k)
        meta = S.run(root=d, small=os.path.join(d, "밖"), files=os.path.join(d, "files"), private=os.path.join(d, "몫"), today="2026-12-26", log=QUIET)
        years, prof = [], {}
        if meta:
            years = S.read_gz(os.path.join(d, "몫", "small_library_years.csv.gz"))
            prof = {r["도서관명"]: r for r in S.read_gz(os.path.join(d, "몫", "small_library_profile.csv.gz"))}
        t = {(r["판"], r["시군구"]): r for r in S.P.read_csv(os.path.join(d, S.OUT, "by_sigungu_year.csv"))}
        c = {(r["앞 판"], r["뒤 판"], r["시군구"]): r for r in S.P.read_csv(os.path.join(d, S.OUT, "changes_by_sigungu.csv"))}
        return d, meta, years, prof, t, c

    # ── 정의 ──
    def test_catalog(self):
        names = [i["이름"] for i in CONF["항목"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sorted(CONF["판"]), sorted(S.EDITIONS))
        for i in CONF["항목"] + CONF["예·아니오"]:
            self.assertLessEqual(set(i["칸"]), set(S.EDITIONS))
        self.assertLessEqual({k for k in CONF["무리"]["항목"]}, set(names))
        for it in CONF["항목"]:   # 짝지은 칸이 시험 원표 꼴에도 있다
            for e, f in (("2022", r22), ("2024", r24), ("2025", r25), ("목록", listed)):
                for c in it["칸"].get(e, []):
                    self.assertIn(c, f(lib("가")))

    def test_short_names(self):
        self.assertEqual(S.short("앞짱어린이도서관"), S.short("앞짱 작은도서관"))
        self.assertEqual(S.short("작은도서관"), "")
        self.assertEqual(S.place("전남광주통합특별시", "동구", {}), ("광주광역시", "동구"))
        self.assertEqual(S.place("전남광주통합특별시", "담양군", {}), ("전라남도", "담양군"))

    # ── 잇기 ──
    def test_serial_then_name(self):
        a = lib("햇살작은도서관", "11")
        b = dict(a, name="바람숲작은도서관", books=3203)                         # 이름이 통째로 바뀌어도 번호로 잇는다
        c = dict(b, books=3301)
        _, m, years, prof, t, ch = self.go([a] + FILLER, [b] + FILLER, [c] + FILLER, [c] + FILLER)
        p = prof["바람숲작은도서관"]
        self.assertEqual((p["도서관ID"], p["상태"], p["옛 이름"], p["나온 판"]), ("S11", "이어짐", "햇살작은도서관", "2022·2024·2025·목록"))
        self.assertIn("2024: 도서관일련번호", p["이음 근거"])
        self.assertEqual(m["상태마다 관 수"], {"이어짐": 4})
        self.assertEqual(t["2025", "부천시"]["사립"], "4")                          # 설립주체는 목록에서 옮김
        self.assertEqual(ch["2022", "2024", "부천시"]["이름 바뀜"], "1")

    def test_same_edition_never_merged(self):
        two = [lib("꿈작은도서관", "21", opened="2011", books=2011), lib("꿈작은도서관", "22", opened="2015", books=5023)]
        _, m, years, prof, *_ = self.go(two + FILLER, two + FILLER, two + FILLER, two + FILLER)
        self.assertEqual(m["같은 관 잇기"]["관"], 5)
        self.assertEqual(sorted(r["도서관ID"] for r in years if r["판"] == "2025" and r["도서관명"] == "꿈작은도서관"), ["S21", "S22"])   # 개관년도로 가른다
        for e in S.EDITIONS:
            ids = [r["도서관ID"] for r in years if r["판"] == e]
            self.assertEqual(len(ids), len(set(ids)))

    def test_ambiguous_stays_apart(self):
        old = [lib("꿈작은도서관", "21", opened="2011", books=2011), lib("꿈작은도서관", "22", opened="2011", books=5023)]
        new = [lib("꿈작은도서관", opened="2011", books=3511)]
        _, m, years, *_ = self.go(old + FILLER, old + FILLER, new + FILLER, new + FILLER)
        r = next(r for r in years if r["판"] == "2025" and r["도서관명"] == "꿈작은도서관")
        self.assertTrue(r["도서관ID"].startswith("T"))                             # 후보가 둘이면 잇지 않는다
        self.assertEqual(m["판 사이 변화(전국)"]["2024→2025"]["뒤 판에 없음"], 2)

    def test_brackets_tell_branches_apart(self):
        two = [lib("별작은도서관(무실)", "31", books=2611), lib("별작은도서관(반곡)", "32", books=2888)]
        _, _, years, *_ = self.go(two + FILLER, two + FILLER, two + FILLER, two + FILLER)
        self.assertEqual({r["도서관명"]: r["도서관ID"] for r in years if r["판"] == "2025" and "별" in r["도서관명"]}, {"별작은도서관(무실)": "S31", "별작은도서관(반곡)": "S32"})

    def test_no_name_no_link(self):
        a, b = lib("가온작은도서관", "41", books=2000), lib("나래작은도서관", books=2000)      # 개관년도·장서(어림수)가 같아도 이름이 다르면 남남
        _, _, _, prof, *_ = self.go([a] + FILLER, [a] + FILLER, [b] + FILLER, [b] + FILLER)
        self.assertEqual((prof["가온작은도서관"]["상태"], prof["나래작은도서관"]["상태"]), ("뒤 판에 없음", "새로 나옴"))
        self.assertTrue(prof["나래작은도서관"]["새로 나온 곳의 갈래"].startswith("전부터 있던 곳"))

    def test_same_name_other_year_is_marked(self):
        a, b = lib("가온작은도서관", "41", opened="2005"), lib("가온작은도서관", opened="2025")
        _, _, years, *_ = self.go([a] + FILLER, [a] + FILLER, [b] + FILLER, [b] + FILLER)
        self.assertIn("다른 관일 수 있음", next(r["표시"] for r in years if r["판"] == "2025" and r["도서관명"] == "가온작은도서관"))

    def test_states(self):
        stay, back, gone, new = lib("하나작은도서관", "1", books=2101), lib("두리작은도서관", "2", books=2203), lib("세찌작은도서관", "3", books=2307), lib("네모작은도서관", books=1033, opened="2025")
        _, m, _, prof, _, ch = self.go([stay, back, gone] + FILLER, [stay, gone] + FILLER, [stay, back, new] + FILLER, [stay, back, new] + FILLER)
        self.assertEqual([prof[n + "작은도서관"]["상태"] for n in ("하나", "두리", "세찌", "네모")], ["이어짐", "빠졌다 다시 나옴", "뒤 판에 없음", "새로 나옴"])
        self.assertEqual(prof["네모작은도서관"]["새로 나온 곳의 갈래"], "앞 판 뒤에 문 엶")
        self.assertEqual(prof["세찌작은도서관"]["마지막 나온 판"], "2024")
        r = ch["2024", "2025", "부천시"]
        self.assertEqual([r[k] for k in ("앞 판 관 수", "뒤 판 관 수", "이어짐", "새로 나옴", "새로 나옴_앞 판 뒤에 문 연 곳", "뒤 판에 없음")], ["5", "6", "4", "2", "1", "1"])
        self.assertNotIn("폐관", json.dumps(m["상태마다 관 수"], ensure_ascii=False))
        self.assertIn("문을 닫았다는 뜻이 아니다", m["읽는 법"][0])

    def test_moved_area_adds_up(self):
        a = lib("이사작은도서관", "5")
        b = dict(a, sgg="여주시")
        *_, ch = self.go([a] + FILLER, [b] + FILLER, [b] + FILLER, [b] + FILLER)
        x, y = ch["2022", "2024", "부천시"], ch["2022", "2024", "여주시"]
        self.assertEqual((x["다른 시군구로 옮김"], y["다른 시군구에서 옮겨 옴"], x["뒤 판에 없음"], y["새로 나옴"]), ("1", "1", "0", "0"))

    def test_blind_check(self):
        m = self.go(FILLER, FILLER, FILLER, FILLER)[1]["같은 관 잇기"]["번호를 가린 시험"]
        self.assertEqual((m["바르게 이음"], m["틀리게 이음"], m["못 이음"]), (3, 0, 0))

    # ── 값 ──
    def test_blank_loan_is_not_lending(self):
        a = lib("안빌려작은도서관", "6", loans=None)
        _, _, years, _, t, _ = self.go([a] + FILLER, [a] + FILLER, [a] + FILLER, [a] + FILLER)
        r = t["2024", "부천시"]
        self.assertEqual((r["관 수"], r["관외대출 하는 관"], r["대출 무응답 관"], r["대출 실적이 없는 관 비율(%)"], r["상호대차 하는 관"]), ("4", "3", "0", "25", "3"))   # 대출을 안 하는 관의 상호대차 '제공'은 세지 않는다
        self.assertEqual(next(x["대출(권)"] for x in years if x["판"] == "2024" and x["도서관명"] == a["name"]), "")
        self.assertEqual(t["2025", "부천시"]["대출(권)"], "")                         # 2025년은 묻지 않은 것이라 0 이 아니라 빈칸
        self.assertEqual(t["2025", "부천시"]["대출 실적이 없는 관 비율(%)"], "")
        self.assertEqual(t["목록", "부천시"]["장서(권)"], "")                          # 목록의 도서수는 2025년 값의 되풀이

    def test_program_parts_added(self):
        _, _, years, *_ = self.go(FILLER, FILLER, FILLER, FILLER)
        self.assertEqual({r["판"]: r["프로그램_참가(명)"] for r in years if r["도서관명"].startswith("채움가")}, {"2022": "30", "2024": "30", "2025": "", "목록": ""})

    def test_outlier_flagged_not_changed(self):
        a = lib("튐작은도서관", "7", users=6000)
        b = dict(a, users=600000)
        _, m, years, prof, t, _ = self.go([a] + FILLER, [b] + FILLER, [a] + FILLER, [a] + FILLER)
        r = next(x for x in years if x["판"] == "2024" and x["도서관명"] == "튐작은도서관")
        self.assertEqual(r["이용자(명)"], "600000")
        self.assertIn("100배 큼(이용자)", r["표시"])
        self.assertEqual(t["2024", "부천시"]["이용자(명)"], "606000")
        self.assertIn("이용자 1관", t["2024", "부천시"]["의심 값이 든 항목"])
        self.assertEqual(m["전국"]["2024"]["이용자(명)"]["의심 값을 뺀 합"], "6000")
        self.assertEqual(prof["튐작은도서관"]["이용자 2024→2025 증감률(%)"], "")

    def test_activity(self):
        a = lib("멈춤작은도서관", "8", users=10, loans=5, prog=False)
        *_, prof, t, _ = self.go([a] + FILLER, [a] + FILLER, [a] + FILLER, [a] + FILLER)
        self.assertEqual((prof["멈춤작은도서관"]["활동 정도"], prof["멈춤작은도서관"]["방문 단계"], prof["채움가작은도서관"]["활동 정도"]), ("적음", "1~299명", "활발"))   # 늘어난 책 150권만 문턱을 넘음

    # ── 가리기 ──
    def test_single_private_library_hidden(self):
        solo = lib("홀로작은도서관", "61", sgg="여주시", books=7777, run=54321)
        pubs = [lib(f"공립{c}작은도서관", str(70 + i), sgg="여주시", who="공립", opened=str(2001 + i), books=8000 + i * 7) for i, c in enumerate("가나다")]
        *_, t, ch = self.go([solo] + FILLER, [solo] + pubs + FILLER, [solo] + pubs + FILLER, [solo] + pubs + FILLER)
        for r in (t["2022", "여주시"], t["2024", "여주시"], t["2025", "여주시"]):      # 한 관뿐이거나, 사립이 하나뿐
            self.assertEqual(r["사립"], "1")
            for c in r:
                if c.endswith(("(권)", "(명)", "(원)", "(개)", "하는 관", "받는 관", "(%)")):
                    self.assertEqual(r[c], "", c)
            self.assertIn("비운 칸", r["비고"])
        self.assertEqual(ch["2022", "2024", "여주시"]["새로 나옴_공립"], "3")

    def test_two_lenders_hidden(self):
        a = [lib(f"안빌려{c}작은도서관", str(80 + i), sgg="여주시", loans=None if i else 40, opened=str(2001 + i), books=1111 + 17 * i) for i, c in enumerate("가나다라")]
        *_, t, _ = self.go(a, a, a, a)
        self.assertEqual((t["2024", "여주시"]["대출(권)"], t["2024", "여주시"]["이용자(명)"]), ("", "8000"))   # 대출한 관이 하나뿐이면 그 값만 가린다

    def test_public_has_no_names(self):
        d, *_ = self.go(FILLER, FILLER, FILLER, FILLER)
        files = sorted(os.listdir(os.path.join(d, S.OUT)))
        self.assertEqual(files, ["by_sigungu_year.csv", "changes_by_sigungu.csv", "columns.csv", "meta.json"])
        text = "".join(read(os.path.join(d, S.OUT, f)) for f in files)
        for w in ("채움", "비밀로", "101동", "14600"):
            self.assertNotIn(w, text)
        private = "".join(gzip.open(p, "rt", encoding="utf-8-sig").read() for p in glob.glob(os.path.join(d, "몫", "*.gz")))
        self.assertIn("채움", private)
        for w in ("비밀로", "101동", "14600"):                                      # 주소는 비공개 표에도 옮기지 않는다
            self.assertNotIn(w, private)

    # ── 못 받은 날 ──
    def test_keeps_old_tables(self):
        d, *_ = self.go(FILLER, FILLER, FILLER, FILLER)
        keep = read(os.path.join(d, S.OUT, "by_sigungu_year.csv"))
        shutil.move(os.path.join(d, "밖", "data", "libsta_small", "2024"), os.path.join(d, "치움"))
        self.assertEqual(self.go(d=d)[1], {})
        shutil.move(os.path.join(d, "치움"), os.path.join(d, "밖", "data", "libsta_small", "2024"))
        with open(os.path.join(d, "files", "data", "15072349", "latest.csv.gz"), "wb") as f:
            f.write(b"not gzip")
        self.assertEqual(self.go(d=d)[1], {})
        put(os.path.join(d, "files", "data", "15072349", "latest.csv.gz"), [r25(x, "2026") for x in FILLER], True)
        self.assertEqual(self.go(d=d)[1], {})                                        # 새 해로 덮어써진 파일을 2025년으로 읽지 않는다
        self.assertEqual(read(os.path.join(d, S.OUT, "by_sigungu_year.csv")), keep)

    def test_missing_column_left_blank(self):
        d = self.setup(FILLER, FILLER, FILLER, FILLER)
        p = os.path.join(d, "밖", "data", "libsta_small", "2024", "경기-부천시.csv")
        put(p, [{k: v for k, v in r.items() if k != "운영비"} for r in S.P.read_csv(p)])
        put(os.path.join(d, "밖", "data", "libsta_small", "2026", "경기-부천시.csv"), [r24(FILLER[0])])
        _, m, _, _, t, _ = self.go(d=d)
        self.assertEqual((m["원표에서 못 찾은 칸"], m["짝을 아직 안 맞춘 판"], m["상태"]), (["2024 운영비: 운영비"], ["2026"], "일부"))
        self.assertEqual(t["2024", "부천시"]["운영비(원)"], "")

    def test_private_folder_outside_repo(self):
        r = subprocess.run([sys.executable, os.path.join(HERE, "collectors", "small_library.py"), "--private", os.path.join(HERE, "data", "small_library")], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("저장소 밖", r.stderr)

    # ── 워크플로 ──
    def step(self):
        steps = re.split(r"\n      - ", read(os.path.join(HERE, ".github", "workflows", "unify.yml")))
        find = lambda k: next(i for i, s in enumerate(steps) if re.search(k, s))  # noqa: E731
        return steps, find

    def test_workflow_step(self):
        steps, find = self.step()
        i = find("collectors/small_library.py")
        self.assertLess(find("get_repo.sh"), i)
        self.assertLess(i, find(r"run: bash collectors/move_private.sh\s*$"))
        self.assertIn("continue-on-error: true", steps[i])
        self.assertRegex(steps[i], r"--private /tmp/")
        self.assertNotIn("data/libsta_small", steps[find("move_private.sh restore")])   # 관마다의 원표를 저장소 안에 되돌리지 않는다
        self.assertIn("data/libsta_small", json.loads(read(os.path.join(HERE, "catalog", "private_move.json")))["더 옮길 자료"])

    def shell(self, d, upload_ok, download_ok=True):
        """워크플로의 단계 글을 그대로 꺼내 가짜 gh 로 돌린 뒤 '비공개로 옮기기'와 '반영'(git add -A data)까지 해 본다. 올라갈 파일 이름을 돌려준다."""
        steps, find = self.step()
        lines = steps[find("collectors/small_library.py")].split("run: |", 1)[1].split("\n")[1:]
        repo, tmp, bin_ = (os.path.join(d, x) for x in ("repo", "tmp", "bin"))
        for x in (repo, tmp, bin_):
            os.makedirs(x)
        shutil.copytree(os.path.join(HERE, "collectors"), os.path.join(repo, "collectors"), ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(repo, "catalog"))
        for f in ("small_library.json", "library_panel.json", "private_move.json", "license_rules.json"):
            shutil.copy(os.path.join(HERE, "catalog", f), os.path.join(repo, "catalog", f))
        shutil.copytree(os.path.join(d, "data"), os.path.join(repo, "data"))
        os.makedirs(os.path.join(repo, "data", "libsta_small"))
        with open(os.path.join(repo, "data", "libsta_small", "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"자료": "작은", "비공개로 옮김": {"파일": "data_libsta_small.tar.gz"}}, f, ensure_ascii=False)
        os.rename(os.path.join(d, "files"), os.path.join(d, "culture-files"))
        with tarfile.open(os.path.join(d, "small.tar.gz"), "w:gz") as t:
            t.add(os.path.join(d, "밖", "data", "libsta_small"), "data/libsta_small")
        log = os.path.join(d, "올린것")
        fake = {"gh": f"""#!/bin/bash
if [ "$1 $2" = "release download" ]; then
  [ {int(download_ok)} = 1 ] || exit 1
  while [ $# -gt 0 ]; do [ "$1" = -D ] && D="$2"; [ "$1" = -p ] && P="$2"; shift; done
  [ "$P" = data_libsta_small.tar.gz ] && mkdir -p "$D" && cp "{d}/small.tar.gz" "$D/$P"; exit
fi
if [ "$1 $2" = "release upload" ]; then echo "$*" >> "{log}"; [ {int(upload_ok)} = 1 ]; exit; fi
if [ "$1 $2" = "release view" ]; then case "$*" in *assets*) echo data_libsta_small.tar.gz;; esac; fi
exit 0
""", "sleep": "#!/bin/bash\nexit 0\n"}
        for n, s in fake.items():
            with open(os.path.join(bin_, n), "w") as f:
                f.write(s)
            os.chmod(os.path.join(bin_, n), 0o755)
        env = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"], GH_TOKEN="x", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com", PYTHONDONTWRITEBYTECODE="1")
        sh = lambda s: subprocess.run(["bash", "-e", "-c", s], cwd=repo, env=env, capture_output=True, text=True)  # noqa: E731
        sh("git init -q && git add -A && git commit -qm first")
        self.shell_out = sh("\n".join(x[10:] for x in lines).replace("/tmp/", tmp + "/"))
        sh("bash collectors/move_private.sh")
        sh("git add -A data")
        names = sh("git -c core.quotePath=false diff --cached --name-only").stdout.split("\n")
        self.uploaded = read(log) if os.path.exists(log) else ""
        self.repo, self.sh = repo, sh
        return sorted(filter(None, names))

    PUBLIC = [f"data/small_library/{f}" for f in ("by_sigungu_year.csv", "changes_by_sigungu.csv", "columns.csv", "meta.json")]

    def test_nothing_private_is_committed(self):
        for ok in (True, False):   # 비공개 쪽 올리기가 모두 실패한 날에도
            d = self.setup(FILLER, FILLER, FILLER, FILLER)
            self.assertEqual(self.shell(d, ok), self.PUBLIC, self.shell_out.stderr)
            self.assertIn("small_library_years.csv.gz", self.uploaded)
            self.assertIn("small_library_profile.csv.gz", self.uploaded)
            self.assertNotIn("data_libsta_small", self.uploaded)                     # 원표 묶음은 건드리지 않는다

    def test_download_failure_changes_nothing(self):
        d = self.setup(FILLER, FILLER, FILLER, FILLER)
        self.assertEqual(self.shell(d, True, download_ok=False), [])
        self.assertEqual(self.uploaded, "")

    # ── 올린 표 ──
    def test_committed_tables(self):
        d = os.path.join(HERE, "data", "small_library")
        rows = S.P.read_csv(os.path.join(d, "by_sigungu_year.csv"))
        if not rows:
            self.skipTest("아직 만들지 않음")
        self.assertFalse({"도서관명", "도서관일련번호", "도서관ID", "주소"} & set(rows[0]))
        m = json.loads(read(os.path.join(d, "meta.json")))
        shut = ["장서(권)", "이용자(명)", "자료구입비(원)", "운영비(원)", "지출_합계(원)", "직원(명)"]   # 모든 관이 답하는 항목(지원받은 예산처럼 일부만 적는 것은 답한 관만으로 따진다)
        for e, n in m["판"].items():
            mine = [r for r in rows if r["판"] == e]
            self.assertEqual(sum(int(r["관 수"]) for r in mine), n["관 수"])
            for r in mine:
                if int(r["관 수"]) < 3 or int(r["사립"]) + int(r["설립주체 모름"]) == 1:
                    self.assertFalse(any(r[c] for c in shut), (e, r["시군구"]))
        for e in ("2022", "2024", "2025"):
            self.assertEqual(m["판"][e]["관 수"], CONF["공표 값"][e]["값"]["관"])
        for r in S.P.read_csv(os.path.join(d, "changes_by_sigungu.csv")):
            n = {k: int(v) for k, v in r.items() if v.isdigit()}
            self.assertEqual(n["앞 판 관 수"], n["이어짐"] + n["뒤 판에 없음"] + n["다른 시군구로 옮김"])
            self.assertEqual(n["뒤 판 관 수"], n["이어짐"] + n["새로 나옴"] + n["다른 시군구에서 옮겨 옴"])


if __name__ == "__main__":
    unittest.main()
