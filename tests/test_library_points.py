import csv, gzip, json, math, os, re, subprocess, sys, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
sys.path.insert(0, os.path.dirname(__file__))
import dong_profile as D
import library_points as L
import test_dong_profile as T

HERE, put, lib, QUIET = T.HERE, T.put, T.lib, T.QUIET
UTM32 = (6378137.0, 1 / 298.257223563, 0.0, 9.0, 0.9996, 500000.0, 0.0)


def meters(a, b):
    return D.km(a[0], a[1], b[0], b[1]) * 1000


class TestProjection(unittest.TestCase):
    def test_known_points(self):
        x, y = L.to_plane(55, 12, UTM32)   # PROJ 문서에 널리 쓰이는 보기(위도 55, 경도 12 → UTM 32N)
        self.assertAlmostEqual(x, 691875.632137542, places=3)
        self.assertAlmostEqual(y, 6098907.825129169, places=3)
        self.assertLess(meters(L.to_degrees(1000000, 2000000), (38.0, 127.5)), 0.001)   # EPSG:5179 의 원점
        for la, lo, i, want in ((28.6, 122.71, 0, 531371.84), (28.6, 134.28, 0, 1663741.9), (40.27, 134.28, 1, 2274021.31)):   # epsg.io/5179 가 PROJ 로 적은 끝값
            self.assertAlmostEqual(L.to_plane(la, lo)[i], want, delta=0.02)
        la, lo = L.degrees_of(953809, 1953414)   # SGIS 개발자 쪽 geocode 보기: 서울 종로구 세종로
        self.assertLess(meters((la, lo), (37.5784, 126.9770)), 700)

    def test_round_trip(self):
        for la in (33.1, 35.18, 37.5129, 38.5):
            for lo in (124.7, 126.7487, 127.5, 129.4, 131.9):
                a, b = L.to_degrees(*L.to_plane(la, lo))
                self.assertLess(abs(a - la) + abs(b - lo), 1e-10)

    def test_degrees_of(self):
        self.assertEqual(L.degrees_of(127.38083451894656, 36.36172224312449), (36.36172224312449, 127.38083451894656))   # 도 단위로 오면 그대로
        for x, y in ((None, 1), (0, 0), (188387.5, 183119.9), (2.0, 48.0), (3e6, 1e6)):
            self.assertIsNone(L.degrees_of(x, y))


class TestAnswer(unittest.TestCase):
    CONF = D.read_json(os.path.join(HERE, "catalog", "library_points.json"))

    def row(self, main, sub=None, kind="6", **k):   # 2026-12-23 실제 응답에서 본 칸 이름(data/building/meta.json '주소 변환 응답 칸')
        return {"addr_type": kind, "road_nm_main_no": main, "road_nm_sub_no": sub, "jibun_main_no": None, "jibun_sub_no": None, "x": "1", "y": "2", **k}

    def test_exact(self):
        a = "경기도 부천시 길주로 1"
        self.assertEqual(L.exact([self.row(None), self.row("1", "3"), self.row("1", "0")], a), [self.row("1", "0"), self.row(None)])   # 번호 같은 줄 먼저
        self.assertEqual(L.exact([self.row("10"), self.row("1", None, "3")], a), [])   # 다른 번호·동까지만 맞은 줄은 쓰지 않는다
        self.assertEqual(len(L.exact([self.row(None, jibun_main_no="134", jibun_sub_no="2")], "서울특별시 성북구 석관동 134-2")), 1)

    def test_wordings(self):
        f = lambda a: L.wordings(a, self.CONF)  # noqa: E731
        self.assertEqual(f("전남광주통합특별시 나주시 세지면 화탑길 48-1"), ["전남광주통합특별시 나주시 세지면 화탑길 48-1", "전라남도 나주시 세지면 화탑길 48-1"])
        self.assertEqual(f("전남광주통합특별시 북구 중문로 지하58")[1:], ["광주광역시 북구 중문로 지하58", "전남광주통합특별시 북구 중문로 58", "광주광역시 북구 중문로 58"])
        self.assertIn("인천광역시 서구 담지로 24", f("인천광역시 서해구 담지로 24"))
        self.assertIn("경기도 부천시 길주로 1", f("경기도 부천시 원미구 길주로 1"))
        self.assertEqual(f("서울특별시 용산구 소월로 109"), ["서울특별시 용산구 소월로 109"])


class Fake:
    """SGIS 흉내. 주소열쇠 → (위도, 경도). 없으면 -100."""

    def __init__(self, spots, shift=0.0):
        self.spots, self.shift, self.asked, self.down, self.expire = {D.addr_key(k): v for k, v in spots.items()}, shift, [], False, 0

    def __call__(self, u):
        if "authentication" in u:
            return json.dumps({"result": {"accessToken": "비밀토큰"}, "errCd": 0})
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
        assert u.startswith("https://sgisapi.mods.go.kr/OpenAPI3/addr/geocode.json?") and q["accessToken"] == ["비밀토큰"]
        a = q["address"][0]
        self.asked.append(a)
        if self.down:
            raise OSError("HTTP Error 503 " + a)
        if self.expire:
            self.expire -= 1
            return json.dumps({"errCd": -401, "errMsg": "인증 정보가 존재하지 않습니다"})
        p = self.spots.get(D.addr_key(a))
        if not p:
            return json.dumps({"errCd": -100, "errMsg": "검색결과가 존재하지 않습니다."})
        x, y = L.to_plane(p[0] + self.shift, p[1])
        n = re.search(r"(\d+)(?:-(\d+))?$", a)
        return json.dumps({"errCd": 0, "result": {"totalcount": "1", "matching": "0", "resultdata": [
            {"addr_type": "6", "x": str(x), "y": str(y), "adm_cd": "31051690", "adm_nm": "상2동", "road_nm_main_no": n[1], "road_nm_sub_no": n[2], "jibun_main_no": None, "leg_cd": "4119210800"}]}})


SPOTS = {"경기도 부천시 상로 1": (37.4901, 126.7451), "경기도 부천시 상로 2": (37.4901, 126.7452), "경기도 부천시 송로 3": (37.49, 126.79), "경기도 부천시 상로 5": (37.49, 126.765), "경기도 부천시 상로 6": (37.49, 126.765), "경기도 부천시 상로 8": (37.485, 126.77),
         "인천광역시 서구 가로 1": (37.51, 126.67), "경기도 부천시 숨로 1": (37.4999, 126.7601), "경기도 부천시 상로 7": (37.491, 126.766), "경기도 부천시 먼로 9": (37.49, 126.51), "경기도 부천시 새로 4": (37.4902, 126.7452)}


class TestRun(T.Base):
    def setUp(self):
        super().setUp()
        self.lp = {**TestAnswer.CONF, "기준점": {"수": 5, "가운데값 문턱(m)": 300}, "연달아 실패하면 멈춤": 3}
        rows = D.read_csv(os.path.join(self.std, "data/lbrry/latest.csv.gz")) + [lib("좌표없는새도서관", "공공도서관", "", "", "경기도 부천시 원미구 새로 4")]
        self.libs(rows)
        self.stat = os.path.join(self.t.name, "stat")
        s = lambda n, a, c, g="부천시", d="경기": {"도서관명": n, "지역": d, "시군구": g, "주소": a, "도서관코드": c}  # noqa: E731
        put(os.path.join(self.stat, "2025_원자료_분석용.csv.gz"), [
            s("부천시립상동도서관", "경기도 부천시 상로 1 (상동)", "A1"), s("숨은도서관", "부천시 숨로 1 (상동) 2층", "A2"), s("먼도서관", "경기도 부천시 먼로 9", "A3"),
            s("번지없는도서관", "경기도 부천시 어느로", "A4"), s("서구도서관", "인천광역시 서구 가로 1", "B1", "서구", "인천")])
        put(os.path.join(self.stat, "2024_원자료_분석용.csv.gz"), [s("번지없는도서관", "경기도 부천시 없는로 77", "A4")])
        put(os.path.join(self.stat, "2025_편집본_바로살펴보기용.csv.gz"), [{"도서관명": "합계"}])
        self.api = Fake(SPOTS)
        self.pts = os.path.join(self.root, L.OUT)
        self.said = []

    def find(self, api=None, **k):
        return L.run(self.geo, self.std, self.files, self.stat, root=self.root, conf=self.lp, dong_conf=self.conf, key="비밀키", secret="비밀값", get=api or self.api, wait=0, pause=0, log=lambda *a: self.said.append(" ".join(map(str, a))), **k)

    def state(self):
        out = {}
        for n in sorted(os.listdir(self.pts)) if os.path.isdir(self.pts) else []:
            with open(os.path.join(self.pts, n), "rb") as f:
                out[n] = f.read()
        return out

    def public(self):
        return {r["이름"]: r for r in D.read_csv(os.path.join(self.pts, "public.csv.gz"))}

    def test_find(self):
        m = self.find(today="2026-12-26")
        p = self.public()
        self.assertEqual({n: r["상태"] for n, r in p.items()}, {"부천시립상동도서관": "표준데이터 좌표", "숨은도서관": "주소로 찾음", "먼도서관": "다른 시군구", "번지없는도서관": "결과 없음", "서구도서관": "표준데이터 좌표", "좌표없는새도서관": "주소로 찾음"})
        h = p["숨은도서관"]
        self.assertLess(meters((float(h["위도"]), float(h["경도"])), (37.4999, 126.7601)), 0.2)
        self.assertEqual((h["행정기관코드"], h["주소 원천"], p["좌표없는새도서관"]["주소 원천"], p["번지없는도서관"]["주소 원천"]), ("4119269000", "국가도서관통계 2025", "전국도서관표준데이터", "국가도서관통계 2024"))
        self.assertEqual((m["상태"], m["남은 주소"], m["공공도서관"]["통계의 관"], m["작은도서관"]["주소에 번지 없음"]), ("성공", 0, 5, 0))
        self.assertLess(m["기준점"]["가운데값(m)"], 30)

    def test_cache_and_retry(self):
        self.find(today="2026-12-26")
        first, n = self.state(), len(self.api.asked)
        m = self.find(today="2026-12-27")
        self.assertEqual((len(self.api.asked), m["이번에 물은 주소"], m["이번 호출 수"]), (n, 0, 0))   # 물은 주소는 다시 묻지 않는다
        self.assertEqual({k: v for k, v in self.state().items() if k.endswith(".gz")}, {k: v for k, v in first.items() if k.endswith(".gz")})
        self.api.spots[D.addr_key("경기도 부천시 없는로 77")] = (37.489, 126.775)
        self.find(today="2027-04-30")                    # 못 찾은 것만 몇 달 뒤 다시
        self.assertEqual(self.public()["번지없는도서관"]["상태"], "주소로 찾음")
        self.assertTrue(all("상로 1" != a[-4:] for a in self.api.asked[n:]))

    def test_time_budget_resumes(self):
        t = iter(range(0, 100000, 7))
        m = self.find(minutes=1, clock=lambda: next(t))
        self.assertEqual((m["상태"], m["멈춘 까닭"]), ("일부", "시간 다 됨"))
        self.assertTrue(m["남은 주소"] > 0)
        m = self.find()
        self.assertEqual((m["상태"], m["남은 주소"]), ("성공", 0))
        self.assertEqual(len(self.api.asked), len(set(self.api.asked)))

    def test_expired_token(self):
        self.api.expire = 1
        self.assertEqual(self.find()["상태"], "성공")

    def test_failure_keeps_old(self):
        self.api.down = True
        self.assertEqual(self.find(), {})                 # 첫 실행이 실패하면 아무것도 쓰지 않는다
        self.assertEqual(self.state(), {})
        self.assertLess(len(self.api.asked), 20)          # 연달아 실패하면 멈춘다
        self.api.down = False
        self.find(today="2026-12-26")
        old = self.state()
        self.assertEqual(self.find(api=lambda u: "<html>점검</html>", today="2027-12-26"), {})
        self.assertEqual(L.run(self.geo, self.std, self.files, os.path.join(self.t.name, "없음"), root=self.root, conf=self.lp, dong_conf=self.conf, key="a", secret="b", get=self.api, log=QUIET), {})
        self.assertEqual(L.run(self.geo, self.std, self.files, self.stat, root=self.root, conf=self.lp, dong_conf=self.conf, key="", secret="", get=self.api, log=QUIET), {})
        self.assertEqual(self.state(), old)
        os.remove(os.path.join(self.pts, "addresses.csv.gz"))   # 비공개에서 되돌리지 못한 날: 처음부터 다시 모아 앞선 묶음을 덮지 않는다
        self.assertEqual(self.find(), {})
        self.assertNotIn("addresses.csv.gz", self.state())

    def test_network_error_is_not_cached_as_missing(self):
        real = self.api
        self.assertEqual(self.find(api=lambda u: (_ for _ in ()).throw(OSError("timed out")) if "%EC%88%A8%EB%A1%9C" in u else real(u))["실패"], {"timed out": 1})   # 숨로
        self.assertEqual(self.public()["숨은도서관"]["상태"], "아직 안 물음")
        self.assertEqual(self.find()["상태"], "성공")
        self.assertEqual(self.public()["숨은도서관"]["상태"], "주소로 찾음")

    def test_wrong_coordinates_are_refused(self):
        self.assertEqual(self.find(api=Fake(SPOTS, shift=0.01)), {})   # 기준점이 1km 어긋나면 쓰지 않는다
        self.assertEqual(self.state(), {})
        self.assertIn("좌표 확인 필요", self.said[-1])

    def test_nothing_private_in_public_side(self):
        m = self.find()
        with open(os.path.join(self.pts, "meta.json"), encoding="utf-8") as f:
            text = f.read() + "\n".join(self.said)
        self.api.down = True
        self.find(today="2028-01-01")
        text += "\n".join(self.said)
        for w in ("비밀", "숨은", "상로", "숨로", "37.4", "126.7"):
            self.assertNotIn(w, text)
        self.assertTrue(m["실패"] == {})
        for name in ("addresses.csv.gz", "public.csv.gz"):
            self.assertNotIn("비밀사립", gzip.decompress(self.state()[name]).decode("utf-8"))   # 비공개 표에도 작은도서관 이름은 적지 않는다

    # ── 읍면동 표에서 ──
    def test_profile_uses_points(self):
        self.find()
        p = os.path.join(self.root, "data/region_profile/profile.csv")
        put(p, [{**x, "공공도서관 수(관)": 8 if x["시군구"] == "부천시" else x["공공도서관 수(관)"]} for x in D.read_csv(p)])
        m, r = self.go(points=self.pts)
        a = r["상2동"]
        self.assertEqual((a["공공도서관 수(관)"], a["가까운 공공도서관"]), ("1", "숨은도서관"))
        self.assertEqual([a[k + "작은도서관 수(곳)"] for k in ("", "공립 ", "사립 ")], ["3", "2", "1"])
        self.assertEqual([r["송내동"][k + "작은도서관 수(곳)"] for k in ("", "공립 ", "사립 ")], ["0", "0", "0"])
        self.assertEqual((a["시군구 공공도서관 목록 빠짐(관)"], a["도서관 자리 주의"]), ("2", "시군구 공공도서관 8관 가운데 2관의 자리를 몰라 실제로는 더 가까운 곳이 있을 수 있음"))   # 수의 차이가 아니라 자리를 모르는 관을 센다
        self.assertEqual(m["도서관 셈"]["주소로 찾아 더한 관"], 2)
        for n, b in self.all().items():
            self.assertNotIn("비밀사립", b.decode("utf-8"), n)
            self.assertNotIn("숨로", b.decode("utf-8"), n)

    def test_profile_keeps_old_when_points_are_lost(self):
        self.go()
        self.find()
        old = self.all()
        self.assertEqual(self.go(points=os.path.join(self.t.name, "못받음"))[0], {})
        self.assertEqual(self.go()[0], {})
        self.assertEqual(self.all(), old)


class TestPrivateSide(unittest.TestCase):
    """좌표·주소가 든 표가 공개 저장소에 올라갈 길이 없는가."""

    def read(self, *p):
        with open(os.path.join(HERE, *p), encoding="utf-8") as f:
            return f.read()

    def test_registered(self):
        c = json.loads(self.read("catalog", "private_move.json"))
        self.assertIn("data/library_points", c["더 옮길 자료"])
        self.assertIn("data/library_points", c["개인정보로 옮길 자료"])
        self.assertIn("비공개로 옮김", self.read("data", "library_points", "meta.json"))   # move_private.sh hold 가 앞선 모습으로 되돌리는 조건

    def test_git_ignores_tables(self):
        r = subprocess.run(["git", "-C", HERE, "check-ignore", "--no-index", "data/library_points/addresses.csv.gz", "data/library_points/public.csv.gz", "data/library_points/meta.json"], capture_output=True, text=True)
        if r.returncode > 1:
            self.skipTest("깃 저장소가 아님")
        self.assertEqual(r.stdout.split(), ["data/library_points/addresses.csv.gz", "data/library_points/public.csv.gz"])

    def test_workflows(self):
        s = self.read(".github", "workflows", "area-stats.yml")
        step = s[s.index("      - name: 도서관 자리("):s.index("      - name: 반영")]
        self.assertLess(step.index("move_private.sh restore data/library_points"), step.index("library_points.py"))
        self.assertGreater(step.index("move_private.sh data/library_points"), step.index("library_points.py"))
        for k in ("continue-on-error: true", "timeout-minutes:"):
            self.assertIn(k, step)
        self.assertEqual(re.findall(r"git add .*library_points\S*", s), ["git add data/library_points/meta.json"])
        u = self.read(".github", "workflows", "unify.yml")
        self.assertIn("--points /tmp/points/data/library_points", u)
        self.assertNotIn("restore data/library_points", u)   # 저장소 안에는 되돌리지 않는다

    def test_no_table_in_repo(self):
        self.assertEqual(os.listdir(os.path.join(HERE, "data", "library_points")), ["meta.json"])


if __name__ == "__main__":
    unittest.main()
