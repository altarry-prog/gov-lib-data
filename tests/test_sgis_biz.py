"""읍면동 업종별 사업체(sgis_biz). 수는 모두 지어낸 것이다."""
import csv, datetime as dt, json, os, re, sys, tempfile, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import sgis_biz as B

HERE = os.path.join(os.path.dirname(__file__), "..")
QUIET = lambda *a, **k: None  # noqa: E731
CONF = {"첫 해": 2023, "차수": [{"차수": 10, "부터": 2017, "까지": 2023}, {"차수": 11, "부터": 2024, "까지": 9999}], "끊김": {"뜻": "2020년부터 세는 법이 바뀜"},
        "업종": [{"이름": "모든 업종", "갈래": "전체", "코드": "", "원천 이름": ""}, {"이름": "유치원", "갈래": "배움", "코드": "P85110", "원천 이름": "유아 교육기관"},
               {"이름": "서점", "갈래": "읽기", "코드": "G47611", "원천 이름": "서적, 신문 및 잡지류 소매업"}]}
SGG = {"31051": "부천시 원미구", "31053": "부천시 오정구", "23010": "중구"}
DONG = {"31051511": "심곡1동", "31051521": "심곡2동", "31053510": "성곡동", "23010510": "신포동", "23010520": "영종1동"}
SIDO = {"31": "경기도", "23": "인천광역시"}
# {(해, 코드): {읍면동: (사업체, 종사자)}}
DATA = {(y, c): v for y in ("2023", "2024") for c, v in {
    "": {k: (100, 500) for k in DONG},
    "P85110": {"31051511": (2, 30), "31053510": (1, "N/A"), "23010520": (3, 40)},
    "G47611": {"31051521": (4, 9), "23010510": (1, "N/A"), "23010520": (2, 5)}}.items()}


class Site:
    """지어낸 SGIS. 물은 것을 적어 둔다."""
    def __init__(self, data=None, names=None, boom=(), wrong=(), dead=False, expire=0):
        self.data, self.boom, self.wrong, self.dead, self.expire, self.asked = data or DATA, set(boom), set(wrong), dead, expire, []
        self.names = names or {"P85110": "유아 교육기관", "G47611": "서적, 신문 및 잡지류 소매업"}

    def reply(self, u):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
        path = urllib.parse.urlparse(u).path
        if path.endswith("authentication.json"):
            if self.dead:
                raise OSError("timed out")
            return json.dumps({"result": {"accessToken": "TOK123"}, "errCd": 0}).encode()
        if path.endswith("industrycode.json"):
            r = [{"class_code": c, "class_nm": n} for c, n in self.names.items() if c.startswith(q["class_code"])]
            return json.dumps({"errCd": 0, "result": r}).encode()
        y, c, a = q["year"], q.get("class_code", ""), q.get("adm_cd", "")
        self.asked.append((y, c, a))
        if self.expire:
            self.expire -= 1
            return json.dumps({"errCd": -401, "errMsg": "인증정보가 존재하지 않습니다"}).encode()
        if (y, c, a) in self.boom:
            raise OSError("끊김")
        d = self.data.get((y, c))
        if d is None:
            return json.dumps({"errCd": -100, "errMsg": "검색결과가 존재하지 않습니다"}).encode()
        if a and q["low_search"] == "2":
            r = {k: v for k, v in d.items() if k.startswith(a)}
            whole = sum(1 if v[0] == "N/A" else v[0] for v in r.values()) + ((y, c, a) in self.wrong)
            out = [{"adm_cd": k, "adm_nm": DONG[k], "corp_cnt": str(v[0]), "tot_worker": str(v[1]), "all_corp_cnt": whole} for k, v in r.items()]
        elif not a:
            out = [{"adm_cd": k, "adm_nm": v, "corp_cnt": "1", "tot_worker": "1"} for k, v in SIDO.items()]
        else:
            out = []
            for g, n in SGG.items():
                if not g.startswith(a):
                    continue
                v = [x for k, x in d.items() if k.startswith(g)]
                if v:       # 시군구 종사자 수는 읍면동이 가려져도 나온다
                    out.append({"adm_cd": g, "adm_nm": n, "corp_cnt": str(sum(1 if x[0] == "N/A" else x[0] for x in v)), "tot_worker": str(sum(7 if x[1] == "N/A" else x[1] for x in v))})
        return json.dumps({"errCd": 0, "result": out} if out else {"errCd": -100}).encode()


def read(p):
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        for d in ("catalog", "data/codes", "data/dong_profile"):
            os.makedirs(os.path.join(self.root, d))
        self.conf(CONF)
        B.write_csv(os.path.join(self.root, "data/codes/sigungu.csv"), ["시도", "시군구", "시군구코드"],
                    [dict(zip(("시도", "시군구", "시군구코드"), x)) for x in (("경기도", "부천시 원미구", "41192"), ("경기도", "부천시 오정구", "41196"), ("인천광역시", "제물포구", "28125"), ("인천광역시", "영종구", "28155"))])
        cols = ["시도", "시군구", "읍면동", "행정기관코드", "SGIS코드"]
        B.write_csv(os.path.join(self.root, "data/dong_profile/profile.csv"), cols, [dict(zip(cols, x)) for x in (
            ("경기도", "부천시 원미구", "심곡1동", "4119251000", "31051511"), ("경기도", "부천시 원미구", "심곡2동", "4119252000", "31051521"), ("경기도", "부천시 오정구", "성곡동", "4119651000", "31053999"),
            ("인천광역시", "제물포구", "신포동", "2812551000", "23010510"), ("인천광역시", "영종구", "영종1동", "2815551000", "23040510"))])

    def conf(self, c):
        with open(os.path.join(self.root, B.CONF), "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False)

    def go(self, site, **k):
        k = {"years": [2023, 2024], "today": dt.date(2026, 12, 26), **k}
        return B.run(root=self.root, key="SK9", secret="SECRET9", get=site.reply, log=QUIET, wait=0, **k)

    def table(self, name):
        return read(os.path.join(self.root, B.OUT, name))

    def dong(self, year=2024):
        return {r["읍면동"]: r for r in self.table(f"emd_{year}.csv")}

    def city(self, year="2024"):
        return {r["시군구"]: r for r in self.table("by_sigungu_year.csv") if r["연도"] == year}

    def test_values(self):
        m = self.go(Site())
        self.assertEqual((m["상태"], m["남은 물음"], m["건수"]), ("완료", 0, 10))
        d = self.dong()
        self.assertEqual((d["심곡1동"]["유치원 사업체 수(곳)"], d["심곡1동"]["유치원 종사자 수(명)"]), ("2", "30"))
        self.assertEqual((d["심곡2동"]["유치원 사업체 수(곳)"], d["심곡2동"]["유치원 종사자 수(명)"]), ("0", "0"))       # 답에 없는 읍면동 = 0
        self.assertEqual((d["성곡동"]["유치원 사업체 수(곳)"], d["성곡동"]["유치원 종사자 수(명)"]), ("1", ""))           # N/A 는 0 이 아니라 빈칸

    def test_place_names_and_codes(self):
        self.go(Site())
        d = self.dong()
        self.assertEqual((d["심곡1동"]["시군구"], d["심곡1동"]["행정기관코드"]), ("부천시 원미구", "4119251000"))
        self.assertEqual(d["성곡동"]["행정기관코드"], "4119651000")                 # SGIS 코드가 달라도 같은 시의 하나뿐인 이름
        self.assertEqual((d["영종1동"]["시군구"], d["신포동"]["시군구"]), ("영종구", "제물포구"))   # 옛 중구가 지금 구로 갈림

    def test_sigungu(self):
        self.go(Site())
        c = self.city()
        self.assertEqual(sorted(c), ["부천시", "영종구", "제물포구"])
        self.assertEqual((c["부천시"]["유치원 사업체 수(곳)"], c["부천시"]["유치원 종사자 수(명)"]), ("3", "37"))    # 구를 더하고, 종사자는 원천의 시군구 값(30 + 7)
        self.assertEqual((c["영종구"]["서점 사업체 수(곳)"], c["영종구"]["서점 종사자 수(명)"]), ("2", "5"))           # 갈라진 구는 읍면동을 더함
        self.assertEqual((c["제물포구"]["서점 사업체 수(곳)"], c["제물포구"]["서점 종사자 수(명)"]), ("1", ""))        # 읍면동이 가려졌으면 빈칸
        by = {(r["시군구"], r["항목"]): (r["값"], r["기준일"]) for r in self.table("by_sigungu.csv")}
        self.assertEqual(by[("부천시", "서점 사업체 수(곳)")], ("4", "2024-12-31"))
        self.assertFalse([k for k in by if "종사자" in k[1]])

    def test_cut_connection_leaves_blank_then_fills(self):
        m = self.go(Site(boom=[("2024", "P85110", "31")]))
        self.assertEqual((m["상태"], m["남은 물음"]), ("일부", 1))
        self.assertEqual({r["유치원 사업체 수(곳)"] for r in self.dong().values()}, {""})      # 일부 시도만 받은 업종은 싣지 않는다
        self.assertEqual(self.dong()["심곡2동"]["서점 사업체 수(곳)"], "4")
        self.assertEqual(self.dong(2023)["심곡1동"]["유치원 사업체 수(곳)"], "2")
        s = Site()
        m = self.go(s)
        self.assertEqual((m["상태"], m["이번에 새로 받은 업종"]), ("완료", 1))
        self.assertEqual({(y, c) for y, c, _ in s.asked}, {("2024", ""), ("2024", "P85110")})   # 받은 것은 다시 묻지 않는다
        self.assertEqual((self.dong()["심곡1동"]["유치원 사업체 수(곳)"], self.dong()["심곡2동"]["서점 사업체 수(곳)"]), ("2", "4"))
        self.assertEqual((self.city()["부천시"]["유치원 사업체 수(곳)"], self.city()["부천시"]["서점 사업체 수(곳)"]), ("3", "4"))

    def test_sum_must_match(self):
        m = self.go(Site(wrong=[("2024", "G47611", "23")]))
        self.assertTrue(any("시도 수" in x and "서점" in x for x in m["받지 못한 것"]))
        self.assertEqual({r["서점 사업체 수(곳)"] for r in self.dong().values()}, {""})

    def test_hidden_count_is_blank(self):
        d = {**DATA, ("2024", ""): {**DATA[("2024", "")], "23010520": ("N/A", "N/A")}, ("2024", "P85110"): {"31051511": ("N/A", "N/A"), "31053510": (1, 4)}}
        m = self.go(Site(data=d))
        self.assertEqual(m["상태"], "완료")
        self.assertEqual((self.dong()["영종1동"]["모든 업종 사업체 수(곳)"], self.dong()["심곡1동"]["유치원 사업체 수(곳)"]), ("", ""))
        c = self.city()
        self.assertEqual((c["부천시"]["유치원 사업체 수(곳)"], c["영종구"]["모든 업종 사업체 수(곳)"]), ("2", ""))      # 시군구는 원천 값, 갈라진 구는 모르면 빈칸

    def test_fits(self):
        self.assertTrue(B.fits([3, 2], 5) and B.fits([3, None], 5) and B.fits([], 0))
        self.assertFalse(B.fits([3, 2], 6) or B.fits([3, None], 9) or B.fits([3, None], 2))

    def test_renamed_class_is_not_read(self):
        m = self.go(Site(names={"P85110": "다른 업종", "G47611": "서적, 신문 및 잡지류 소매업"}))
        self.assertTrue(any("이름이 정의와 다름" in x for x in m["받지 못한 것"]))
        self.assertEqual({r["유치원 사업체 수(곳)"] for r in self.dong().values()}, {""})

    def test_nothing_in_whole_country_is_not_zero(self):
        d = {k: v for k, v in DATA.items() if k != ("2024", "G47611")}
        m = self.go(Site(data=d))
        self.assertTrue(any("전국에 하나도" in x for x in m["받지 못한 것"]))
        self.assertEqual({r["서점 사업체 수(곳)"] for r in self.dong().values()}, {""})

    def test_year_not_out_yet(self):
        m = self.go(Site(), years=[2024, 2025])
        self.assertEqual((m["상태"], list(m["해마다"]), m["받지 못한 것"]), ("완료", ["2024"], []))
        s = Site()
        self.go(s, years=[2024, 2025])
        self.assertEqual({y for y, _, _ in s.asked}, {"2025"})

    def test_time_out_keeps_and_counts_the_rest(self):
        now = iter(range(0, 100000, 40))
        m = self.go(Site(), minutes=3, clock=lambda: next(now))
        self.assertEqual(m["상태"], "일부")
        self.assertGreater(m["남은 물음"], 0)
        self.assertGreater(m["이번에 새로 받은 업종"], 0)

    def test_first_year_lost_is_not_complete(self):
        m = self.go(Site(boom=[("2023", "", "31")]))
        self.assertEqual((m["상태"], m["남은 물음"]), ("일부", 3))

    def test_no_key_or_no_answer_keeps_what_we_have(self):
        self.go(Site())
        before = self.table("emd_2024.csv")
        m = self.go(Site(dead=True))
        self.assertEqual((m["상태"], m["마지막 실패"]["상태"], m["이번에 새로 받은 업종"]), ("완료", "접속 실패(망 오류)", 0))
        self.assertEqual(self.table("emd_2024.csv"), before)

    def test_token_runs_out(self):
        m = self.go(Site(expire=1), threads=1)
        self.assertEqual(m["상태"], "완료")

    def test_no_secret_in_files(self):
        self.go(Site(boom=[("2024", "P85110", "31")]))
        for d, _, fs in os.walk(self.root):
            for f in fs:
                body = open(os.path.join(d, f), encoding="utf-8-sig").read()
                for x in ("SK9", "SECRET9", "TOK123"):
                    self.assertNotIn(x, body)

    def test_real_conf_and_workflow(self):
        c = json.load(open(os.path.join(HERE, B.CONF), encoding="utf-8"))
        n = [k["이름"] for k in c["업종"]]
        self.assertEqual((len(n), c["업종"][0]["코드"]), (len(set(n)), ""))
        self.assertTrue(all(re.fullmatch(r"[A-Z]\d{4,5}", k["코드"]) and k["원천 이름"] for k in c["업종"][1:]))
        self.assertEqual([B.deg_of(c, y) for y in (2016, 2017, 2023, 2024, 2030)], [None, 10, 10, 11, 11])
        w = open(os.path.join(HERE, ".github", "workflows", "sgis-biz.yml"), encoding="utf-8").read()
        self.assertIn('group: "${{ github.workflow }}"', w)
        self.assertIn("collectors/sgis_biz.py", w)

    def test_stored_tables_add_up(self):
        """저장소에 든 표: 읍면동을 더하면 시군구 표와 같다(원천이 수를 안 알려 준 곳이 든 시군구는 모자랄 수만 있다)."""
        o = os.path.join(HERE, B.OUT)
        if not os.path.exists(os.path.join(o, "meta.json")):
            self.skipTest("아직 받은 표가 없음")
        city = {(r["연도"], r["시도"], r["시군구"]): r for r in read(os.path.join(o, "by_sigungu_year.csv"))}
        for f in sorted(x for x in os.listdir(o) if x.startswith("emd_")):
            rows, add, hid = read(os.path.join(o, f)), {}, set()
            self.assertEqual(len({r["SGIS코드"] for r in rows}), len(rows))
            cols = [c for c in rows[0] if c.endswith("사업체 수(곳)")]
            for r in rows:
                k = (r["연도"], r["시도"], B.U.norm_sgg(r["시도"], r["시군구"]))
                for c in cols:
                    add[(k, c)] = add.get((k, c), 0) + int(r[c] or 0)
                    if r[c] == "":
                        hid.add((k, c))
            for (k, c), n in add.items():
                v = city[k][c]
                if (k, c) in hid:
                    self.assertTrue(v == "" or int(v) >= n, (k, c))
                else:
                    self.assertEqual(int(v), n, (k, c))


if __name__ == "__main__":
    unittest.main()
