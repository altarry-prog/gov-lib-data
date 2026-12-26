import contextlib, copy, datetime as dt, gzip, io, json, os, sys, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
sys.path.insert(0, os.path.dirname(__file__))
import dong_partners as P
import dong_profile as D
import gg
import gg_places as G
import private_move as M
import standard as S
import test_dong_profile as T

HERE, put, QUIET, KEY = T.HERE, T.put, T.QUIET, "SECRETKEY99"
A, B, C = (37.49, 126.75), (37.49, 126.79), (37.49, 126.77)   # 상제1동, 송내동, 상2동(tests/test_dong_profile.py 의 지어낸 네모)


def house(name, addr, at=A, closed="", rest=("", ""), kind="민간", state=""):
    return {"DATA_STD_DE": "20250725", "KIDGARTN_NM": name, "SIGNGU_NM": "부천시", "KIDGARTN_DIV_NM": kind, "PSN_CAPA_CNT": 20, "LOCPLC_ROADNM_ADDR": addr, "REFINE_ROADNM_ADDR": addr, "KIDGARTN_TELNO": "032-000-1111",
            "KIDGARTN_FAXNO": "032-000-2222", "HMPG_ADDR": "http://blog.example/x", "WGS84_LAT": at and f"{at[0]}000", "WGS84_LOGT": at and f"{at[1]}000", "TEMP_CONT01": "2001-01-01",
            "TEMP_CONT02": rest[0], "TEMP_CONT03": rest[1], "TEMP_CONT04": closed, "TEMP_CONT06": state}


def place(name, addr, at=A, **k):
    return {"SIGUN_NM": "부천시", "FACLT_NM": name, "REFINE_ROADNM_ADDR": addr, "REFINE_LOTNO_ADDR": None, "REFINE_WGS84_LAT": at and str(at[0]), "REFINE_WGS84_LOGT": at and str(at[1]), "DETAIL_TELNO": "032-000-3333", **k}


def school(name, addr, at=A):
    return {"KDGT_NM": name, "REPRSNTV_NM": "대표홍길동", "KDGT_DIRECTOR_NM": "원장홍길동", "TELNO": "032-000-4444", "FNDN_TYPE": "사립(사인)", "PBLNTF_ODR": "20262", "REFINE_ROADNM_ADDR": addr, "REFINE_LOTNO_ADDR": "", "REFINE_WGS84_LAT": str(at[0]), "REFINE_WGS84_LOGT": str(at[1]), "CONFMTN_TOT_FNOP_CNT": 100}


class Api:
    """경기데이터드림 흉내. total 을 주면 원천이 말하는 전체 줄 수를 속인다."""

    def __init__(self, data):
        self.data, self.total, self.broken, self.asked = data, {}, {}, []

    def __call__(self, url):
        u = urllib.parse.urlparse(url)
        q, res = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}, u.path.strip("/")
        self.asked.append(res)
        assert q["KEY"] == KEY
        if res in self.broken:
            raise self.broken[res]
        rows = self.data.get(res)
        if not rows:
            return json.dumps({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}, ensure_ascii=False)
        n, p = int(q["pSize"]), int(q["pIndex"])
        return json.dumps({res: [{"head": [{"list_total_count": self.total.get(res, len(rows))}, {"RESULT": {"CODE": "INFO-000"}}]}, {"row": rows[(p - 1) * n:p * n]}]}, ensure_ascii=False)


class Base(T.Base):
    def setUp(self):
        super().setUp()
        self.gc = copy.deepcopy(D.read_json(os.path.join(HERE, "catalog", "gg_places.json")))
        for t in self.gc["목록"]:
            t["적어도 줄 수"] = 1
        self.api = Api({
            "ChildHouse": [house("가어린이집", "경기도 부천시 원미구 가로 1 관리동(상동, 가아파트)"), house("나어린이집", "경기도 부천시 소사구 나로 2 101동 101호", B, kind="가정"), house("닫은어린이집", "경기도 부천시 원미구 가로 3", closed="2016-11-02"),
                           house("쉬는어린이집", "경기도 부천시 원미구 가로 4", rest=("2025-03-01", "")), house("다시연어린이집", "경기도 부천시 원미구 가로 5", rest=("2020-03-01", "2020-09-01")), house("말로닫은어린이집", "경기도 부천시 원미구 가로 6", state="폐지")],
            "Kndrgrschoolstus": [school("라유치원", "경기도 부천시 원미구 라로 1", C)],
            "TBTGTHERCAREFACLTM": [place("마돌봄센터", "경기도 부천시 소사구 마로 1", B, AGRGT_DE="20251231", FACLT_FNOP="25")],
            "ChildWelfareRegionChildCener": [place("바지역아동센터", "경기도 부천시 소사구 바로 1", B, TMP02="2025-12-31")],
            "SenircentFaclt": [place("사경로당", "경기도 부천시 원미구 사로 1"), place("아경로당", "경기도 부천시 소사구 아로 1", B)]})
        os.environ["GG_KEY"] = KEY
        self.addCleanup(os.environ.pop, "GG_KEY", None)
        with open(self.geo, "rb") as f:
            b = f.read()
        self.dongs = S.Dongs(get=lambda u: b, root=self.root, conf=self.conf)
        self.said = []

    def collect(self, **k):
        sleep, gg.time.sleep = gg.time.sleep, lambda s: None
        try:
            return G.run(root=self.root, get=self.api, conf=self.gc, today=k.pop("today", dt.date(2026, 12, 26)), log=self.said.append, dongs=k.pop("dongs", self.dongs), **k)
        finally:
            gg.time.sleep = sleep

    def rows(self, res="ChildHouse"):
        return D.read_csv(os.path.join(self.root, G.OUT, res + ".csv.gz"))


class TestCollect(Base):
    def test_state_and_dong(self):
        m = self.collect()
        self.assertEqual([r["상태"] for r in self.rows()], ["운영", "운영", "폐지", "휴지", "운영", "폐지"])
        self.assertEqual([r["행정기관코드"] for r in self.rows()][:2], ["4119268000", "4119459000"])
        t = m["표"]["ChildHouse"]
        self.assertEqual((m["상태"], t["건수"], t["원천 전체"], t["상태마다"]["운영"], t["부천(운영)"], t["기준일"]), ("성공", 6, 6, 3, 3, "20250725"))

    def test_people_phones_and_coordinates_are_dropped(self):
        self.collect()
        d = os.path.join(self.root, G.OUT)
        for n in os.listdir(d):
            with (gzip.open if n.endswith(".gz") else open)(os.path.join(d, n), "rt", encoding="utf-8-sig") as f:
                s = f.read()
            for w in ("홍길동", "032-000", "37.49", "126.7", "blog.example", KEY):
                self.assertNotIn(w, s)
            if n == "meta.json":
                for w in ("가어린이집", "라유치원", "가로 1", "바로 1"):
                    self.assertNotIn(w, s)
        self.assertFalse([x for x in self.said if "가어린이집" in x or KEY in x])   # 실행 기록은 공개다

    def test_short_list_keeps_old_table(self):
        self.collect()
        self.api.data["ChildHouse"] = self.api.data["ChildHouse"][:2]
        self.api.total["ChildHouse"] = 6
        self.api.data["Kndrgrschoolstus"] = []
        self.api.broken["SenircentFaclt"] = TimeoutError(f"timed out KEY={KEY}")
        m = self.collect(today=dt.date(2027, 1, 13))
        self.assertEqual((len(self.rows()), len(self.rows("Kndrgrschoolstus")), len(self.rows("SenircentFaclt"))), (6, 1, 2))
        r = m["이번 실행"]["결과"]
        self.assertIn("2/6줄", r["ChildHouse"])
        self.assertIn("INFO-200 해당하는 데이터가 없습니다.", r["Kndrgrschoolstus"])
        self.assertIn("timed out", r["SenircentFaclt"])
        self.assertNotIn(KEY, json.dumps(m))
        self.assertEqual((r["TBTGTHERCAREFACLTM"], m["표"]["ChildHouse"]["수집일"], m["표"]["TBTGTHERCAREFACLTM"]["수집일"]), ("성공", "2026-12-26", "2027-01-13"))

    def test_source_that_shrank_is_refused(self):   # 2026-12-26: 유치원 현황이 2천 곳이 아니라 수원 182줄만 주었다
        self.gc["목록"][1]["적어도 줄 수"] = 1500
        m = self.collect()
        self.assertIn("원천에 1줄뿐", m["이번 실행"]["결과"]["Kndrgrschoolstus"])
        self.assertEqual((m["상태"], os.path.exists(os.path.join(self.root, G.OUT, "Kndrgrschoolstus.csv.gz"))), ("일부", False))

    def test_shaky_pages_and_changed_columns(self):
        self.api.data["SenircentFaclt"] *= 2
        for r in self.api.data["ChildHouse"]:
            del r["TEMP_CONT04"]
        r = self.collect()["이번 실행"]["결과"]
        self.assertIn("똑같은 줄이 2줄", r["SenircentFaclt"])
        self.assertIn("TEMP_CONT04", r["ChildHouse"])   # 폐지일자 칸이 사라지면 닫은 곳까지 세게 된다

    def test_no_boundary_writes_nothing(self):
        m = self.collect(dongs=S.Dongs(get=lambda u: b"{}", root=self.root, conf=self.conf))
        self.assertEqual((m["상태"], os.listdir(os.path.join(self.root, G.OUT))), ("실패", ["meta.json"]))
        self.assertIn("sha256", m["이번 실행"]["결과"]["ChildHouse"])

    def test_time_limit_and_only(self):
        self.collect(minutes=0, clock=iter(range(1, 999)).__next__)
        self.assertEqual(self.api.asked, [])
        self.collect(only=["SenircentFaclt"])
        self.assertEqual(set(self.api.asked), {"SenircentFaclt"})

    def test_moved_mark_survives_a_failed_run(self):
        self.collect()
        p = os.path.join(self.root, G.OUT, "meta.json")
        m = D.read_json(p)
        m[G.MOVED] = {"파일": "data_gg_places.tar.gz"}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
        self.api.data = {}
        m = self.collect()
        self.assertTrue(m[G.MOVED])
        self.assertEqual(len(m["표"]), 5)


class TestCount(Base):
    """읍면동 협력 기관 표에 셈으로만 들어간다."""

    def setUp(self):
        super().setUp()
        self.pc = D.read_json(os.path.join(HERE, "catalog", "dong_partners.json"))
        self.gg = os.path.join(self.root, G.OUT)
        p = os.path.join(self.root, "data/region_profile/by_sigungu.csv")
        put(p, [{"시도": "경기도", "시군구": "부천시", "구분": "시", "항목": "유아 천명당 보육시설수: 보육시설 (A)", "기준일": "2025", "값": "3"}])

    def go(self, gg_dir=None):
        m = P.run(self.geo, self.std, self.files, root=self.root, conf=self.pc, dong_conf=self.conf, log=self.said.append, gg=self.gg if gg_dir is None else gg_dir)
        return m, {r["읍면동"]: r for r in D.read_csv(os.path.join(self.root, P.OUT, "partners.csv"))}

    def seniors(self, stat):
        p = os.path.join(self.root, "data/region_profile/profile.csv")
        rows = D.read_csv(p)
        for x in rows:
            x["노인여가복지시설 수(곳)"] = stat if x["시군구코드"] == "41190" else ""
        put(p, rows)

    def test_open_places_only(self):
        self.collect()
        m, r = self.go()
        self.assertEqual([r[n]["어린이집 수(곳)"] for n in ("상제1동", "상2동", "송내동")], ["2", "0", "1"])   # 폐지 둘, 휴지 하나는 빠짐
        self.assertEqual([r[n]["유치원 수(곳)"] for n in ("상제1동", "상2동", "송내동")], ["0", "1", "0"])
        self.assertEqual((r["상2동"]["다함께돌봄센터 수(곳)"], r["송내동"]["시군구 다함께돌봄센터 수(곳)"]), ("0", "1"))
        self.assertEqual((r["운서동"]["어린이집 수(곳)"], r["운서동"]["시군구 어린이집 수(곳)"]), ("", ""))
        self.assertIn("어린이집: 경기도 자료만 있음", r["운서동"][D.WHY])
        self.assertEqual(m["경기 목록"], sorted(t["res"] for t in self.gc["목록"]))
        c = {x["칸"]: x for x in D.read_csv(os.path.join(self.root, P.OUT, "columns.csv"))}
        self.assertEqual(c["어린이집 수(곳)"]["기준일"], "20250725")

    def test_stat_far_off_is_blank(self):
        self.collect()
        put(os.path.join(self.root, "data/region_profile/by_sigungu.csv"), [{"시도": "경기도", "시군구": "부천시", "구분": "시", "항목": "유아 천명당 보육시설수: 보육시설 (A)", "기준일": "2025", "값": "6"}])
        r = self.go()[1]["상2동"]
        self.assertEqual(r["어린이집 수(곳)"], "")
        self.assertIn("목록 3곳이 시군구 통계 6곳과 크게 다름", r[D.WHY])

    def test_city_without_rows_is_unknown(self):
        self.api.data["TBTGTHERCAREFACLTM"] = [place("자돌봄센터", "경기도 수원시 장안구 자로 1", None)]
        self.collect()
        r = self.go()[1]["상2동"]
        self.assertEqual(r["다함께돌봄센터 수(곳)"], "")
        self.assertIn("다함께돌봄센터: 이 시군구의 줄이 자료에 없음", r[D.WHY])

    def test_fills_only_what_the_national_list_lacks(self):
        self.seniors(2)
        self.collect()
        C = "경로당 수(곳)"
        m, r = self.go()   # 표준데이터가 아예 없을 때
        self.assertEqual([r[n][C] for n in ("상제1동", "상2동", "송내동")], ["1", "0", "1"])
        self.assertEqual((r["상2동"]["지역아동센터 수(곳)"], r["송내동"]["지역아동센터 수(곳)"], r["구지읍"][C]), ("0", "1", ""))
        self.assertEqual(m["갈래마다"]["경로당"]["메운 시군구"], ["경기도 부천시"])
        row = lambda n, a, c: {"FLCT_NM": n, "FLCT_TYP": "경로당", "LCTN_ROAD_NM_ADDR": a, "LCTN_LOTNO_ADDR": "", "BUSI_COD_NM": "영업", "행정기관코드": c}  # noqa: E731
        p = os.path.join(self.std, "data/senior-center/latest.csv.gz")
        put(p, [row("표준하나", "경기도 부천시 원미구 가로 1", "4119268000"), row("표준둘", "경기도 부천시 원미구 가로 2", "4119268000")])
        m, r = self.go()   # 표준데이터로 셀 수 있으면 그것으로
        self.assertEqual((r["상제1동"][C], r["송내동"][C], m["갈래마다"]["경로당"]["메운 시군구"]), ("2", "0", []))
        put(p, [row("표준하나", "경기도 부천시 원미구 가로 1", "4119268000"), row("표준둘", "경기도 부천시 원미구 가로 2", "")])
        m, r = self.go()   # 자리를 절반만 알면 두 목록을 섞지 않고 시군구째로 바꾼다
        self.assertEqual((r["상제1동"][C], r["송내동"][C], r["송내동"]["시군구 " + C]), ("1", "1", "2"))
        c = {x["칸"]: x for x in D.read_csv(os.path.join(self.root, P.OUT, "columns.csv"))}[C]
        self.assertIn("SenircentFaclt", c["원천"])
        self.assertIn("경기도 부천시", c["주의"])

    def test_lost_private_list_keeps_the_table(self):
        self.collect()
        self.go()
        with open(os.path.join(self.root, P.OUT, "partners.csv"), "rb") as f:
            old = f.read()
        self.assertEqual(self.go(os.path.join(self.t.name, "none"))[0], {})
        self.assertIn("경기도 기관 목록(비공개)을 되돌리지 못함", self.said[-1])
        with open(os.path.join(self.root, P.OUT, "partners.csv"), "rb") as f:
            self.assertEqual(f.read(), old)

    def test_no_names_in_public_table(self):
        self.collect()
        self.go()
        d = os.path.join(self.root, P.OUT)
        for n in os.listdir(d):
            with open(os.path.join(d, n), encoding="utf-8-sig") as f:
                s = f.read()
            for t in ("가어린이집", "나어린이집", "라유치원", "마돌봄", "사경로당", "가로 1", "나로 2"):
                self.assertNotIn(t, s)


class TestDefinition(unittest.TestCase):
    def read(self, *p):
        with open(os.path.join(HERE, *p), encoding="utf-8") as f:
            return f.read()

    def test_every_gg_kind_is_collected(self):
        got = {t["res"]: t for t in json.loads(self.read("catalog", "gg_places.json"))["목록"]}
        used = [x for k in json.loads(self.read("catalog", "dong_partners.json"))["갈래"] for x in (k, k.get("메울 목록") or {}) if x.get("저장소") == "gg"]
        self.assertEqual({x["폴더"] for x in used}, set(got))
        for x in used:
            self.assertEqual((x["번호"], x["목록 범위"]), (got[x["폴더"]]["inf"], ["경기도"]))
            self.assertIn(x["번호"], x["원천 주소"])
            self.assertTrue({x["이름 칸"], *x["주소 칸"], *(c["칸"] for c in x["고르기"])} <= set(G.COLS))

    def test_stat_item_is_in_the_repo(self):
        k = next(k for k in json.loads(self.read("catalog", "dong_partners.json"))["갈래"] if k["이름"] == "어린이집")
        s = P.official(HERE, k["시군구 통계"])
        self.assertGreater(len(s), 200)
        self.assertGreater(s[("경기도", "부천시")], 100)

    def test_private(self):
        c = json.loads(self.read("catalog", "private_move.json"))
        self.assertIn("data/gg_places", c["더 옮길 자료"])
        self.assertIn("data/gg_places", c["개인정보로 옮길 자료"])
        g = self.read(".gitignore").splitlines()
        self.assertLess(g.index("data/gg_places/*"), g.index("!data/gg_places/meta.json"))
        self.assertIn("data/gg_places", M.conf(HERE)["더 옮길 자료"])

    def test_workflows(self):
        s = self.read(".github", "workflows", "gg.yml")
        a, b, c = (s.index(x) for x in ("restore data/gg_places", "collectors/gg_places.py --minutes", "move_private.sh data/gg_places"))
        self.assertTrue(a < b < c < s.index("name: 반영"))
        u = self.read(".github", "workflows", "unify.yml")
        a, b, c = (u.index(x) for x in ("data_gg_places.tar.gz -C /tmp/points", "--gg /tmp/points/data/gg_places", "rm -rf /tmp/dong.geojson /tmp/points"))
        self.assertTrue(a < b < c)

    def test_culture_step_skips_other_names(self):
        old, gg.run = gg.run, lambda **k: self.fail("문화 단계가 돌면 안 됨")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(gg.main(["run", "--only", "places"]), 0)
        finally:
            gg.run = old


if __name__ == "__main__":
    unittest.main()
