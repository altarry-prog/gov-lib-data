import copy, gzip, json, os, re, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
sys.path.insert(0, os.path.dirname(__file__))
import dong_partners as P
import dong_profile as D
import library_points as L
import standard as S
import test_dong_profile as T
import test_library_points as TL

HERE, put, QUIET = T.HERE, T.put, T.QUIET


def spot(addr, y, x):
    return {"주소열쇠": D.addr_key(addr), "보낸 주소": addr, "갈래": "협력", "결과": "찾음", "위도": y, "경도": x}


class Base(T.Base):
    """부천 세 동, 읍 둘인 달성군, 인천·세종. 지어낸 기관 이름만 쓴다."""

    def setUp(self):
        super().setUp()
        self.pc = D.read_json(os.path.join(HERE, "catalog", "dong_partners.json"))
        room = lambda n, a, k="청소년문화의집": {"시설명": n, "시설유형": k, "소재지도로명주소": a}  # noqa: E731
        put(os.path.join(self.files, "data/15171648/latest.csv.gz"), [
            room("가청소년센터", "경기도 부천시 원미구 새로 1"), room("가 청소년센터", "경기도 부천시 원미구 새로 1"), room("가청소년센터", "경기도 부천시 원미구 옛로 9"),   # 방마다 한 줄, 주소 하나는 틀림
            room("나청소년수련관", "경기도 부천시 소사구 송로 2", "청소년수련관"), room("다수련원", "경기도 부천시 소사구 송로 5", "청소년수련원"),
            room("라청소년문화의집", "대구광역시 달성군 구지면 들로 3"), room("마청소년문화의집", "대구광역시 달성군 유가읍 들로 4")])
        put(os.path.join(self.files, "data/15138421/latest.csv.gz"), [
            {"치매안심센터명": "부천가센터", "주소1": "경기 부천시 원미구 새로 1 (상동, 보건소)", "행정동코드": "4119459000"}, {"치매안심센터명": "부천나센터", "주소1": "경기 부천시 소사구 송로 2", "행정동코드": "4119268000"},
            {"치매안심센터명": "달성센터", "주소1": "대구 달성군 유가읍 들로 4", "행정동코드": ""}])
        self.pts = os.path.join(self.t.name, "pts")

    def points(self, *rows):
        put(os.path.join(self.pts, "addresses.csv.gz"), list(rows))
        return self.pts

    def go(self, **k):
        said = []
        m = P.run(self.geo, self.std, self.files, root=self.root, conf=self.pc, dong_conf=self.conf, log=lambda *a: said.append(" ".join(map(str, a))), **k)
        return m, {r["읍면동"]: r for r in D.read_csv(os.path.join(self.root, P.OUT, "partners.csv"))}, said


Y, Z = "청소년수련관·문화의집 수(곳)", "치매안심센터 수(곳)"
A1, A2 = spot("경기도 부천시 원미구 새로 1", 37.49, 126.75), spot("경기도 부천시 소사구 송로 2", 37.49, 126.79)


class TestCount(Base):
    def test_no_points(self):
        m, r, _ = self.go()
        self.assertEqual((r["구지읍"][Y], r["유가읍"][Y]), ("1", "1"))   # 이름이 바뀐 면도 지금 읍으로
        self.assertEqual((r["구지읍"][Z], r["유가읍"][Z]), ("0", "1"))
        for n in ("상제1동", "상2동", "송내동"):   # 자리를 모르면 0 이 아니라 빈칸과 까닭
            self.assertEqual((r[n][Y], r[n]["시군구 " + Y], r[n][Z], r[n]["시군구 " + Z]), ("", "2", "", "2"))
            self.assertIn("시군구 2곳 가운데 2곳의 자리를 모름", r[n][D.WHY])
        self.assertEqual((r["운서동"][Y], r["운서동"][Z]), ("", "0"))   # 올린 시군구만 아는 자료는 비우고, 전국 목록이면 0
        self.assertIn("줄이 자료에 없음", r["운서동"][D.WHY])
        self.assertEqual(m["상태"], "일부")
        self.assertTrue(any(x["칸"] == "지역아동센터 수(곳)" for x in m["기다리는 칸"]))
        self.assertNotIn("지역아동센터 수(곳)", r["상2동"])

    def test_points(self):
        _, r, _ = self.go(points=self.points(A1, A2))
        self.assertEqual([r[n][Y] for n in ("상제1동", "상2동", "송내동")], ["1", "0", "1"])
        self.assertEqual([r[n][Z] for n in ("상제1동", "상2동", "송내동")], ["1", "0", "1"])   # 자료의 행정동코드(뒤바뀐 값)는 쓰지 않는다
        self.assertEqual(r["상제1동"][P.NOTE] + r["상제1동"][D.WHY], "")

    def test_part_known(self):
        self.pc["적어도 덮는 비율"] = 0.5
        _, r, _ = self.go(points=self.points(A1))
        self.assertEqual([r[n][Y] for n in ("상제1동", "송내동")], ["1", "0"])
        self.assertIn("1곳의 자리를 몰라 실제로는 더 있을 수 있음", r["송내동"][P.NOTE])
        self.pc["적어도 덮는 비율"] = 0.7
        self.assertEqual(self.go(points=self.points(A1))[1]["송내동"][Y], "")

    def test_other_city_spot_is_not_used(self):
        r = self.go(points=self.points(spot("경기도 부천시 원미구 새로 1", 37.49, 126.51), A2))[1]
        self.assertEqual((r["운서동"][Z], r["송내동"][Z]), ("0", ""))

    def test_split_addresses_are_unknown(self):
        rows = [{"시설명": "가청소년센터", "시설유형": "청소년문화의집", "소재지도로명주소": a} for a in ("경기도 부천시 원미구 새로 1", "경기도 부천시 소사구 송로 2")]
        put(os.path.join(self.files, "data/15171648/latest.csv.gz"), rows)
        r = self.go(points=self.points(A1, A2))[1]
        self.assertEqual((r["상제1동"][Y], r["송내동"][Y], r["송내동"]["시군구 " + Y]), ("", "", "1"))

    def test_seniors_need_matching_stat(self):
        C = "경로당 수(곳)"
        row = lambda n, a, c, k="경로당", s="영업": {"FLCT_NM": n, "FLCT_TYP": k, "LCTN_ROAD_NM_ADDR": a, "LCTN_LOTNO_ADDR": "", "BUSI_COD_NM": s, "행정기관코드": c}  # noqa: E731
        put(os.path.join(self.std, "data/senior-center/latest.csv.gz"), [
            row("현대경로당", "경기도 부천시 원미구 가로 1", "4119268000"), row("현대경로당", "경기도 부천시 소사구 가로 2", "4119459000"),   # 이름이 같은 다른 곳
            row("닫은경로당", "경기도 부천시 원미구 가로 3", "4119268000", s="폐업"), row("마을회관", "경기도 부천시 원미구 가로 4", "4119268000", "마을회관"), row("외딴경로당", "대구광역시 달성군 유가읍 들로 1", "")])
        p = os.path.join(self.root, "data/region_profile/profile.csv")
        rows = D.read_csv(p)
        for x in rows:
            x["노인여가복지시설 수(곳)"] = {"41190": 2, "27710": 300}.get(x["시군구코드"], "")
        put(p, rows)
        r = self.go()[1]
        self.assertEqual([r[n][C] for n in ("상제1동", "상2동", "송내동")], ["1", "0", "1"])
        self.assertEqual(r["유가읍"][C], "")
        self.assertIn("목록 1곳이 시군구 통계 300곳과 크게 다름", r["유가읍"][D.WHY])


class TestSafe(Base):
    def test_no_names_or_places(self):
        self.go(points=self.points(A1, A2))
        d = os.path.join(self.root, P.OUT)
        self.assertEqual(sorted(os.listdir(d)), ["columns.csv", "meta.json", "partners.csv"])
        for n in os.listdir(d):
            with open(os.path.join(d, n), encoding="utf-8-sig") as f:
                s = f.read()
            for w in ("가청소년센터", "부천가센터", "새로 1", "송로", "37.49", "126.7"):
                self.assertNotIn(w, s)

    def test_keeps_old(self):
        self.go(points=self.points(A1, A2))
        p = os.path.join(self.root, P.OUT, "partners.csv")
        with open(p, "rb") as f:
            old = f.read()
        self.assertEqual(self.go()[0], {})   # 자리를 되돌리지 못한 날
        self.conf["경계"]["sha256"] = "0"
        self.assertEqual(self.go(points=self.pts)[0], {})
        self.pin()
        put(os.path.join(self.files, "data/15138421/latest.csv.gz"), [{"다른 칸": "1"}])
        m, _, said = self.go(points=self.pts)
        self.assertEqual(m, {})
        self.assertIn("칸이 없음", said[-1])
        with open(p, "rb") as f:
            self.assertEqual(f.read(), old)

    def test_same_table_keeps_date(self):
        self.go(today="2026-01-01")
        self.assertEqual(self.go()[0]["수집일"], "2026-01-01")


class TestAsk(TL.TestRun):
    """협력 기관 주소는 도서관을 다 물은 뒤에 묻고, 이름은 어디에도 남기지 않는다."""
    test_cache_and_retry = test_time_budget_resumes = test_expired_token = test_failure_keeps_old = test_network_error_is_not_cached_as_missing = None
    test_wrong_coordinates_are_refused = test_nothing_private_in_public_side = test_profile_uses_points = test_profile_keeps_old_when_points_are_lost = test_find = None

    def test_partner_addresses_last(self):
        one = copy.deepcopy(D.read_json(os.path.join(HERE, "catalog", "dong_partners.json")))
        os.makedirs(os.path.join(self.root, "catalog"), exist_ok=True)
        with open(os.path.join(self.root, P.CONF), "w", encoding="utf-8") as f:
            json.dump(one, f, ensure_ascii=False)
        put(os.path.join(self.files, "data/15138421/latest.csv.gz"), [{"치매안심센터명": "가센터", "주소1": "대구 달성군 유가읍 들로 4"}, {"치매안심센터명": "나센터", "주소1": "세종 새로 4"}, {"치매안심센터명": "부천센터", "주소1": "경기 부천시 소사구 협로 8 (송내동)"}])
        m = self.find()
        self.assertEqual(m["협력 기관"]["물을 주소(겹침 뺌)"], 2)
        self.assertFalse(any("들로" in a for a in self.api.asked))   # 읍·면은 주소의 이름으로 놓으니 묻지 않는다
        late = [a for a in self.api.asked if "협로 8" in a or "세종" in a]
        self.assertTrue(late[0].startswith("경기도 부천시") and late[-1].startswith("세종특별자치시"))   # 부천 먼저, 도서관 다음
        self.assertGreater(self.api.asked.index(late[0]), max(i for i, a in enumerate(self.api.asked) if "숨로" in a))
        self.assertNotIn("부천센터", json.dumps(m, ensure_ascii=False))


class TestStandardDong(T.Base):
    """표준데이터의 좌표는 버리고 행정기관코드만 남긴다."""

    def dongs(self, blob=None):
        with open(self.geo, "rb") as f:
            b = f.read()
        self.calls = []
        return S.Dongs(get=lambda u: self.calls.append(u) or (blob or b), root=self.root, conf=self.conf)

    def go(self, out, dongs):
        rows = [{"FLCT_NM": "가경로당", "LCTN_ROAD_NM_ADDR": "경기도 부천시 원미구 가로 1", "LAT": "37.49", "LOT": "126.75", "TELNO": "032-000-0000", "INSTT_NM": "경기도 부천시"},
                {"FLCT_NM": "나경로당", "LCTN_ROAD_NM_ADDR": "경기도 부천시 원미구 가로 2", "LAT": "37.49", "LOT": "126.51", "TELNO": "", "INSTT_NM": "경기도 부천시"},   # 좌표가 인천에 떨어짐
                {"FLCT_NM": "다경로당", "LCTN_ROAD_NM_ADDR": "경기도 부천시 원미구 가로 3", "LAT": "", "LOT": "", "TELNO": "", "INSTT_NM": "경기도 부천시"}]
        old, S.fetch_file = S.fetch_file, lambda pk, log=print: {"rows": rows, "total": 3, "note": "", "status": "성공", "how": S.FILE_BASE}
        try:
            return S.run(out, "senior-center,local-child-center", log=QUIET, dongs=dongs)
        finally:
            S.fetch_file = old

    def test_code_not_coords(self):
        out = os.path.join(self.t.name, "out")
        d = self.dongs()
        self.assertEqual(self.go(out, d)["senior-center"]["상태"], "성공")
        rows = D.read_csv(os.path.join(out, "senior-center", "latest.csv.gz"))
        self.assertEqual([r["행정기관코드"] for r in rows], ["4119268000", "", ""])
        self.assertFalse({"LAT", "LOT", "TELNO"} & set(rows[0]))
        self.assertEqual(len(self.calls), 1)   # 경계는 한 번만 받는다

    def test_no_boundary_keeps_old(self):
        out = os.path.join(self.t.name, "out")
        self.go(out, self.dongs())
        got = self.go(out, self.dongs(b"{}"))["senior-center"]
        self.assertEqual((got["상태"], got["건수"]), (S.KEPT, 3))
        self.assertIn("그대로 둠", got["비고"])
        self.assertEqual(len(D.read_csv(os.path.join(out, "senior-center", "latest.csv.gz"))), 3)


class TestDefinition(unittest.TestCase):
    CONF = D.read_json(os.path.join(HERE, "catalog", "dong_partners.json"))

    def read(self, *p):
        with open(os.path.join(HERE, *p), encoding="utf-8") as f:
            return f.read()

    def test_every_source_is_collected(self):
        sets = {s["slug"]: s for s in json.loads(self.read("catalog", "standard_sets.json"))["sets"]}
        for k in self.CONF["갈래"]:
            for c in ("이름", "번호", "단위", "뜻", "주의", "원천", "원천 주소", "이용조건", "목록 범위", "이름 칸", "주소 칸"):
                self.assertTrue(k.get(c), (k["이름"], c))
            self.assertIn(k["번호"], k["원천 주소"])
            if k["저장소"] == "standard":
                self.assertEqual((sets[k["폴더"]]["pk"], sets[k["폴더"]]["행정동"]), (k["번호"], True))
                self.assertFalse(k.get("주소로 찾기"))
            for x in k.get("고르기", []):
                re.compile(x["맞음"])
        extra = json.loads(self.read("catalog", "file_extra.json"))["목록"]
        self.assertEqual(len({x["pk"] for x in extra}), len(extra))
        self.assertTrue({"15075529", "15075530", "3079368"} <= {x["pk"] for x in extra})

    def test_workflow(self):
        s = self.read(".github", "workflows", "unify.yml")
        a, b, c = (s.index(x) for x in ("collectors/dong_profile.py --geo", "collectors/dong_partners.py --geo", "rm -rf /tmp/dong.geojson"))
        self.assertTrue(a < b < c)

    def test_table(self):
        d = os.path.join(HERE, P.OUT)
        rows, m = D.read_csv(os.path.join(d, "partners.csv")), D.read_json(os.path.join(d, "meta.json"))
        self.assertEqual(len({r["행정기관코드"] for r in rows}), m["건수"])
        self.assertEqual(sum(r["시군구"].startswith("부천시") for r in rows), 37)
        self.assertEqual([c["칸"] for c in D.read_csv(os.path.join(d, "columns.csv"))], [c for c in rows[0] if "수(" in c])
        for r in rows:
            for k in self.CONF["갈래"]:
                c = f"{k['이름']} 수({k['단위']})"
                if c in r and r[c] == "":
                    self.assertIn(k["이름"] + ": ", r[D.WHY])


if __name__ == "__main__":
    unittest.main()
