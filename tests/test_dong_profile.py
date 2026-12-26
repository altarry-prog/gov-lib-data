import csv, gzip, hashlib, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import dong_profile as D

HERE = os.path.join(os.path.dirname(__file__), "..")
QUIET = lambda *a, **k: None  # noqa: E731


def put(p, rows):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with (gzip.open if p.endswith(".gz") else open)(p, "wt", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def square(x, y, s=0.02, hole=None):
    ring = lambda a, b, c: [[a, b], [a + c, b], [a + c, b + c], [a, b + c], [a, b]]  # noqa: E731
    return [ring(x, y, s)] + ([ring(*hole)] if hole else [])


# (이름, 행정기관코드, SGIS, 경계 다각형들)
DONGS = [("경기도 부천시원미구 상제1동", "4119268000", "31051680", [square(126.74, 37.48)]), ("경기도 부천시원미구 상2동", "4119269000", "31051690", [square(126.76, 37.48)]),
         ("경기도 부천시소사구 송내동", "4119459000", "31052590", [square(126.78, 37.48)]), ("인천광역시 영종구 운서동", "2815560000", "23100510", [square(126.50, 37.48)]),
         ("인천광역시 서해구 가정동", "2827551000", "23110510", [square(126.66, 37.50)]), ("세종특별자치시 세종시 반곡동", "3611055000", "29010610", [square(127.30, 36.49)]),
         ("세종특별자치시 세종시 집현동", "3611056000", "29010620", [square(127.32, 36.49)]), ("대구광역시 달성군 구지읍", "2771026000", "22510130", [square(128.40, 35.65), square(128.6, 35.65, .001)]),
         ("대구광역시 달성군 유가읍", "2771025300", "22510120", [square(128.44, 35.65)])]
GU = {"41192": ("경기도", "부천시 원미구"), "41194": ("경기도", "부천시 소사구"), "28155": ("인천광역시", "영종구"), "28275": ("인천광역시", "서해구"), "36110": ("세종특별자치시", "세종특별자치시"), "27710": ("대구광역시", "달성군")}
OLD = {"경기도 부천시원미구": ("경기도", "부천시 원미구"), "경기도 부천시소사구": ("경기도", "부천시 소사구"), "인천광역시 영종구": ("인천광역시", "중구"), "인천광역시 서해구": ("인천광역시", "서구"),
       "세종특별자치시 세종시": ("세종특별자치시", "세종시"), "대구광역시 달성군": ("대구광역시", "달성군")}


def lib(name, kind, x, y, addr, who="부천시", day="2026-06-26"):
    return {"LBRRY_NM": name, "LBRRY_SE": kind, "LONGITUDE": x, "LATITUDE": y, "RDNMADR": addr, "INSTT_NM": who, "REFERENCE_DATE": day}


def school(name, kind, x, y, addr):
    return {"SCHOOL_NM": name, "SCHOOL_SE": kind, "LONGITUDE": x, "LATITUDE": y, "RDNMADR": addr, "LNMADR": "", "OPER_STTUS": "운영"}


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root, self.std, self.files = (os.path.join(self.t.name, x) for x in ("r", "standard", "files"))
        with open(os.path.join(HERE, "catalog", "dong_profile.json"), encoding="utf-8") as f:
            self.conf = json.load(f)
        self.conf["닮은 동"]["가장 적은 인구"] = 1
        self.geo = os.path.join(self.t.name, "g.geojson")
        with open(self.geo, "w", encoding="utf-8") as f:
            json.dump({"features": [{"properties": {"adm_nm": n, "adm_cd2": a, "adm_cd": b}, "geometry": {"type": "MultiPolygon", "coordinates": g}} for n, a, b, g in DONGS]}, f, ensure_ascii=False)
        self.pin()
        d = os.path.join(self.root, "data")
        put(os.path.join(d, "codes/sigungu.csv"), [{"시도": a, "시군구": b, "시군구코드": c} for c, (a, b) in GU.items()])
        for y in range(2020, 2026):
            rows = []
            for i, (n, _, s, _) in enumerate(DONGS):
                if n.endswith("집현동"):
                    continue
                gu, name = n.rsplit(" ", 1)
                a, b = OLD[gu]
                name = {"구지읍": "구지면", "상제1동": "상1동"}.get(name, name)
                if name == "유가읍" and y < 2024:
                    name = "유가면"
                rows.append({"시도": a, "시군구": b, "행정구역코드": s, "행정구역명": name, "인구": 1000 * (i + 1) + (y - 2020) * 20, "가구": 400 * (i + 1), "평균가구원수": 2 + i / 10})
            put(os.path.join(d, f"sgis/emd_{y}.csv"), rows)
        put(os.path.join(d, "store_reading/list.csv"), [
            {"시도": "경기도", "시군구": "부천시 원미구", "행정동": "상1동", "행정동코드": "41192680", "업종": k, "수": v, "기준일": "2026-09-30"} for k, v in (("서점", 2), ("입시·교과학원", 5), ("외국어학원", 1))] + [
            {"시도": a, "시군구": b, "행정동": n, "행정동코드": c, "업종": "음악학원", "수": 1, "기준일": "2026-09-30"} for a, b, n, c in (
                ("경기도", "부천시 원미구", "상2동", "41192690"), ("경기도", "부천시 소사구", "송내동", "41194590"), ("인천광역시", "영종구", "운서동", "28155600"),
                ("대구광역시", "달성군", "구지면", "27710380"), ("세종특별자치시", "세종특별자치시", "반곡동", "36110550"))])
        put(os.path.join(d, "region_profile/profile.csv"), [{"시도": a, "시군구": b, "시군구코드": c, "구분": k, "든 코드": m, "공공도서관 수(관)": n} for a, b, c, k, m, n in (
            ("경기도", "부천시", "41190", "시", "41190", 2), ("경기도", "부천시 원미구", "41192", "일반구", "41192", ""), ("경기도", "부천시 소사구", "41194", "일반구", "41194", ""),
            ("인천광역시", "중구·동구(제물포구·영종구)", "28125", "자치구", "28125·28155", 0), ("인천광역시", "서구(서해구·검단구)", "28275", "자치구", "28275·28290", 10),
            ("세종특별자치시", "세종특별자치시", "36110", "세종", "36110", 1), ("대구광역시", "달성군", "27710", "군", "27710", 0))])
        put(os.path.join(d, "region_profile/by_sigungu.csv"), [{"시도": "경기도", "시군구": "부천시", "구분": "시", "항목": "1인가구비율: 일반가구 (B)", "기준일": "2025", "값": "2400"},
                                                               {"시도": "대구광역시", "시군구": "달성군", "구분": "군", "항목": "1인가구비율: 일반가구 (B)", "기준일": "2025", "값": "1"}])
        put(os.path.join(d, "reading-rooms/list.csv"), [
            {"pblibId": "1", "pblibNm": "동네도서관", "pblibTypeNm": "공공도서관", "lat": 37.49, "lot": 126.51, "pblibRoadNmAddr": "인천광역시 영종구 어느로 1", "totCrtrYmd": "20260101"},
            {"pblibId": "2", "pblibNm": "부천시립상동도서관", "pblibTypeNm": "공공도서관", "lat": 37.499, "lot": 126.759, "pblibRoadNmAddr": "경기도 부천시 원미구 상로 9", "totCrtrYmd": "20260101"}])
        put(os.path.join(d, "schoollib/2026/초등_자료보유.csv"), [{"SCHUL_NM": n, "ADRCD_NM": a, "PBAN_YR_ALL_STDNT_FGR": s, "SUMCNT": b} for n, a, s, b in (
            ("상일초등학교", "경기도 부천시 원미구", 100, 1500), ("작은초등학교", "경기도 부천시 원미구", 7, 900), ("없는초등학교", "경기도 부천시 소사구", 50, 1))])
        put(os.path.join(self.std, "data/school-location/latest.csv.gz"), [
            school("상일초등학교", "초등학교", 126.75, 37.49, "경기도 부천시 원미구 가로 1"), school("작은초등학교", "초등학교", 126.77, 37.49, "경기도 부천시 원미구 나로 1"),
            school("이름다른초등학교", "초등학교", 126.79, 37.49, "경기도 부천시 소사구 다로 1"), school("어느중학교", "중학교", 126.75, 37.485, "경기도 부천시 원미구 가로 2"), school("비밀사립고등학교", "고등학교", "", "", "경기도 부천시 원미구 가로 3")])
        self.libs([lib("상동도서관", "공공도서관", 126.745, 37.49, "경기도 부천시 원미구 상로 1(상동)"), lib("경기도교육청 상동도서관", "공공도서관", 126.7452, 37.4901, "경기도 부천시 원미구 상로 2", "경기도교육청", "2025-01-01"),
                   lib("송내어린이도서관", "어린이도서관", 126.79, 37.49, "경기도 부천시 소사구 송로 3"), lib("송내새이름도서관", "공공도서관", 126.795, 37.495, "경기도 부천시 소사구 송로 3 (송내동)", "경기도교육청", "2025-01-01"),
                   lib("비밀사립작은도서관", "작은도서관", "", "", "경기도 부천시 원미구 상로 7"), lib("시청작은도서관", "공공도서관", 126.765, 37.49, "경기도 부천시 원미구 상로 5"),
                   lib("역스마트도서관", "공공도서관", 126.765, 37.49, "경기도 부천시 원미구 상로 6"), lib("솔밭도서관", "공공도서관", 126.77, 37.485, "경기도 부천시 원미구 상로 8"),
                   lib("서구도서관", "공공도서관", 126.67, 37.51, "인천광역시 서구 가로 1", "인천광역시교육청")])
        put(os.path.join(self.files, "data/15152519/latest.csv.gz"), [{"도서관명": n, "주소": a, "운영주체": k} for n, a, k in (
            ("시청작은도서관", "경기도 부천시 원미구 상로 5 (상동)", "공립"), ("솔밭도서관", "경기도 부천시 원미구 상로 8 (상동)", "공립"), ("비밀사립작은도서관", "경기도 부천시 원미구 상로 7 (상동)", "사립"),
            ("구지문고", "대구광역시 달성군 구지면 가로 1", "사립"), ("유가작은도서관", "대구광역시 달성군 유가읍 가로 2", "공립"))])
        put(os.path.join(self.files, "data/15072611/latest.csv.gz"), [{"행정구역": "경기", "시군구": "부천시", "도서관명": "부천시립상동도서관"}])

    def pin(self):
        with open(self.geo, "rb") as f:
            self.conf["경계"]["sha256"] = hashlib.sha256(f.read()).hexdigest()

    def libs(self, rows):
        put(os.path.join(self.std, "data/lbrry/latest.csv.gz"), rows)

    def all(self):
        out = {}
        for n in os.listdir(os.path.join(self.root, D.OUT)):
            with open(os.path.join(self.root, D.OUT, n), "rb") as f:
                out[n] = f.read()
        return out

    def go(self, **k):
        m = D.run(self.geo, self.std, self.files, root=self.root, conf=self.conf, log=QUIET, **k)
        rows = D.read_csv(os.path.join(self.root, D.OUT, "profile.csv"))
        return m, {r["읍면동"]: r for r in rows}


class TestLand(unittest.TestCase):
    def test_area_center_and_hole(self):
        self.assertAlmostEqual(D.km2([square(126.75, 37.5, 0.01)]), 1.110 * 0.8838, places=2)
        x, y, moved = D.point_of([square(1, 1, .001), square(126.75, 37.5, 0.01)])   # 가장 큰 땅덩이
        self.assertEqual((round(x, 4), round(y, 4), moved), (126.755, 37.505, False))
        ring = square(126.75, 37.5, 0.03, (126.755, 37.505, 0.018))   # 가운데가 빈 고리: 점은 경계 안으로 옮긴다
        x, y, moved = D.point_of([ring])
        self.assertTrue(moved and D.in_poly(x, y, ring))
        self.assertLess(D.km2([ring]), D.km2([square(126.75, 37.5, 0.03)]))

    def test_distance(self):
        self.assertAlmostEqual(D.km(37.5, 126.75, 37.5, 126.76), 0.882, places=2)
        self.assertEqual(D.km(37.5, 126.75, 37.5, 126.75), 0)

    def test_names(self):
        self.assertEqual(D.dong_name("상일제1동"), D.dong_name("상일1동"))
        self.assertEqual(D.dong_name("종로1.2.3.4가동"), "종로1·2·3·4가동")
        self.assertEqual(D.dong_name("제기동"), "제기동")
        self.assertEqual(D.lib_name("전남광주통합특별시립산수도서관"), D.lib_name("산수도서관"))
        self.assertEqual(D.city("광주광역시", "동구"), D.city("전남광주통합특별시", "동구"))
        self.assertEqual(D.address("경기도 용인시 처인구 모현읍 가로 1"), ("경기도", "용인시", "모현읍"))
        self.assertEqual(D.address("경기도 부천시 원미구 읍내로 1")[2], "")


class TestAddress(unittest.TestCase):
    def test_road_address(self):
        for a, b in (("경기도 부천시 길주로 1 (상동)", "경기도 부천시 길주로 1"), ("전라남도 무안군 무안읍 면성1길130 복합문화센터", "전라남도 무안군 무안읍 면성1길 130"), ("경상남도 창원시 마산합포구 3&middot;15대로 지하351", "경상남도 창원시 마산합포구 3·15대로 지하351"),
                     ("부산광역시 강서구 명지국제8로 235번지, 501호", "부산광역시 강서구 명지국제8로 235"), ("경기도 남양주시 화도읍 수레로1260번길", ""), ("전라남도 해남군 해남읍", ""), ("서울특별시 성북구 석관동 134-2", "서울특별시 성북구 석관동 134-2"), ("", "")):
            self.assertEqual(D.road_address(a), b)

    def test_key(self):
        self.assertEqual(D.addr_key("경기도 부천시 원미구 길주로 1"), D.addr_key("경기도 부천시 길주로1 (상동)"))
        self.assertEqual(D.addr_key("전라남도 나주시 세지면 화탑길 48-1"), D.addr_key("전남광주통합특별시 나주시 화탑길 48-1"))
        self.assertNotEqual(D.addr_key("경기도 부천시 길주로 1"), D.addr_key("경기도 부천시 길주로 1-1"))
        self.assertNotEqual(D.addr_key("인천광역시 중구 중앙로 1"), D.addr_key("인천광역시 서구 중앙로 1"))
        self.assertEqual(D.addr_key("경기도 부천시"), "")


class TestTable(Base):
    def test_people_and_changes(self):
        m, r = self.go(today="2026-12-26")
        self.assertEqual((m["건수"], m["상태"]), (9, "성공"))
        self.assertEqual((r["상제1동"]["인구(명)"], r["상제1동"]["인구 5년 증감률(%)"]), ("1100", "10"))
        self.assertEqual(r["운서동"]["인구(명)"], "4100")          # 옛 이름 중구 → 영종구
        self.assertEqual(r["구지읍"]["인구(명)"], "8100")          # 면 → 읍
        self.assertEqual(r["유가읍"]["인구 5년 증감률(%)"], "")     # 다섯 해 전에 그 이름이 없으면 0 이 아니라 빈칸
        self.assertIn("이어지는 같은 이름이 없음", r["유가읍"][D.WHY])
        for n in ("반곡동", "집현동"):                              # 뒤에 갈라진 동은 나누어 짐작하지 않는다
            self.assertEqual((r[n]["인구(명)"], r[n]["서점 수(곳)"]), ("", ""))
            self.assertIn("갈라짐", r[n][D.WHY])
        self.assertEqual(m["맞대 보기"]["다른 곳"], ["대구광역시 달성군 6800≠1"])

    def test_libraries(self):
        m, r = self.go()
        a = r["상제1동"]
        self.assertEqual((a["공공도서관 수(관)"], a["가까운 공공도서관"], a["시군구 공공도서관 목록 빠짐(관)"]), ("1", "상동도서관", "0"))   # 교육청이 또 올린 같은 관은 하나
        self.assertAlmostEqual(float(a["가까운 공공도서관 거리(km)"]), 0.44, delta=.01)
        self.assertEqual(r["송내동"]["공공도서관 수(관)"], "1")      # 주소가 같고 올린 기관이 다르면 같은 관
        self.assertEqual((r["상2동"]["공공도서관 수(관)"], r["상2동"]["공립 작은도서관 수(곳)"]), ("0", "2"))   # 작은·스마트도서관은 공공도서관이 아니다
        self.assertEqual((r["가정동"]["가까운 공공도서관"], r["가정동"]["공공도서관 수(관)"]), ("", "1"))   # 열 관 가운데 하나만 알면 거리를 적지 않는다
        self.assertIn("10관 가운데 1관", r["가정동"][D.WHY])
        self.assertEqual(r["운서동"]["가까운 공공도서관"], "동네도서관")   # 열람실 자료에서 채움
        self.assertEqual(m["도서관 셈"]["열람실 자료에서 더한 관"], 1)     # 이미 있는 상동도서관은 더하지 않는다
        self.assertEqual([r["구지읍"][k + "작은도서관 수(곳)"] for k in ("", "공립 ", "사립 ")], ["1", "0", "1"])   # 읍·면은 주소에 적힌 이름으로
        self.assertEqual([r["상2동"][k + "작은도서관 수(곳)"] for k in ("", "공립 ", "사립 ")], ["", "2", ""])          # 동의 사립은 자리를 모르면 0 이 아니라 빈칸
        self.assertIn("사립 1곳 가운데 0곳만", r["상2동"][D.WHY])
        self.assertIn("10관 가운데 9관의 자리를 몰라", r["가정동"]["도서관 자리 주의"])
        self.assertEqual(a["도서관 자리 주의"], "")

    def test_same_building(self):
        rule = {"도서관": "만화도서관", "시도": "경기도", "시군구": "부천시", "자료": "museum", "이름 칸": "FCLTY_NM", "시설 이름": "만화박물관"}
        self.conf["도서관"]["같은 건물 자료에서 좌표"] = {"목록": [rule]}
        self.assertEqual(self.go()[1]["송내동"]["가까운 공공도서관"], "송내어린이도서관")   # 그 자료가 없으면 전과 같다
        put(os.path.join(self.std, "data/museum/latest.csv.gz"), [{"FCLTY_NM": "만화박물관", "LATITUDE": y, "LONGITUDE": x} for y, x in ((37.49, 126.761), (37.49, 126.51), ("", ""))])   # 둘째는 다른 시의 같은 이름
        m, r = self.go()
        self.assertEqual((r["상2동"]["공공도서관 수(관)"], r["상2동"]["가까운 공공도서관"], m["도서관 셈"]["같은 건물 자료에서 좌표를 얻은 관"]), ("1", "만화도서관", 1))
        put(os.path.join(self.std, "data/museum/latest.csv.gz"), [{"FCLTY_NM": "만화박물관", "LATITUDE": y, "LONGITUDE": 126.77} for y in (37.485, 37.495)])   # 같은 시에 떨어진 두 곳이면 쓰지 않는다
        self.assertEqual(self.go()[0]["도서관 셈"]["같은 건물 자료에서 좌표를 얻은 관"], 0)

    def test_stat_name_keeps_public(self):
        put(os.path.join(self.files, "data/15072611/latest.csv.gz"), [{"행정구역": "경기", "시군구": "부천시", "도서관명": "부천시 솔밭도서관"}])
        self.assertEqual(self.go()[1]["상2동"]["공공도서관 수(관)"], "1")

    def test_shops_and_schools(self):
        _, r = self.go()
        self.assertEqual((r["상제1동"]["서점 수(곳)"], r["상제1동"]["교과·외국어 학원 수(곳)"], r["상2동"]["서점 수(곳)"]), ("2", "6", "0"))
        self.assertEqual(r["구지읍"]["음악·미술학원 수(곳)"], "1")   # 상가 코드가 옛 면 번호여도 이름으로
        self.assertEqual(r["가정동"]["서점 수(곳)"], "")
        self.assertEqual((r["상제1동"]["국공립 초등학생 수(명)"], r["상제1동"]["초등 학교도서관 학생 1인당 장서(권)"], r["상제1동"]["국공립 중·고등학교 수(곳)"]), ("100", "15", "1"))
        self.assertEqual((r["상2동"]["국공립 초등학생 수(명)"], r["상2동"]["초등 학교도서관 학생 1인당 장서(권)"]), ("", ""))   # 10명 미만은 가림
        self.assertIn("가림", r["상2동"][D.WHY])
        self.assertEqual((r["송내동"]["국공립 초등학교 수(곳)"], r["송내동"]["국공립 초등학생 수(명)"]), ("1", ""))   # 못 이은 학교

    def test_no_private_names(self):
        self.go()
        for n in os.listdir(os.path.join(self.root, D.OUT)):
            with open(os.path.join(self.root, D.OUT, n), encoding="utf-8") as f:
                self.assertNotIn("비밀사립", f.read())

    def test_peers_same_kind_and_stable(self):
        m1, _ = self.go(today="2026-12-26")
        first = self.all()
        m2, _ = self.go(today="2026-12-26")
        self.assertEqual(first, self.all())
        kind = {r["행정기관코드"]: r["구분"] for r in D.read_csv(os.path.join(self.root, D.OUT, "profile.csv"))}
        near = D.read_csv(os.path.join(self.root, D.OUT, "peers.csv"))
        self.assertTrue(near)
        for p in near:
            self.assertEqual(kind[p["행정기관코드"]], kind[p["닮은 코드"]])
            self.assertNotEqual(p["행정기관코드"], p["닮은 코드"])
        a = [float(p["거리"]) for p in near if p["읍면동"] == "상제1동"]
        self.assertEqual(a, sorted(a))

    def test_bad_input_keeps_old_table(self):
        self.go()
        old = self.all()
        self.assertEqual(D.run(os.path.join(self.t.name, "없음"), self.std, self.files, root=self.root, conf=self.conf, log=QUIET), {})   # 망 오류로 못 받은 날
        with open(self.geo, "a") as f:
            f.write(" ")
        self.assertEqual(self.go()[0], {})                         # 다른 판
        self.pin()
        os.remove(os.path.join(self.std, "data/lbrry/latest.csv.gz"))
        self.assertEqual(self.go()[0], {})
        self.assertEqual(self.all(), old)

    def test_same_table_keeps_date(self):
        self.go(today="2026-01-01")
        self.assertEqual(self.go()[0]["수집일"], "2026-01-01")


class TestAges(Base):
    """행정안전부 읍면동 나이대 인구(data/population_dong)가 있을 때와 없을 때."""

    def ages(self, state="성공", drop=(), rename=None):
        rows = []
        for i, (n, code, _, _) in enumerate(DONGS):
            gu, name = n.rsplit(" ", 1)
            if name in drop:
                continue
            r = {"시도": gu.split()[0], "시군구": OLD[gu][1], "읍면동": (rename or {}).get(name, name), "행정기관코드": code}
            band = {a: 10 * (i + 1) + (k % 3) * i for k, a in enumerate(["0~9세", "10~19세", "20~29세", "30~39세", "40~49세", "50~59세", "60~69세", "70~79세", "80~89세", "90~99세", "100세 이상"])}
            rows.append({**r, "총인구": sum(band.values()), "남": 1, "여": 1, **band})
        put(os.path.join(self.root, "data/population_dong/by_dong.csv"), rows)
        with open(os.path.join(self.root, "data/population_dong/meta.json"), "w", encoding="utf-8") as f:
            json.dump({"상태": state, "기준연월": "202610"}, f)

    def test_absent_is_as_before(self):
        self.go(today="2026-12-26")
        old = self.all()
        head = list(D.read_csv(os.path.join(self.root, D.OUT, "profile.csv"))[0])
        self.assertFalse([c for c in head if "세" in c or "주민등록" in c])
        self.assertIn("0~9세", json.loads(old["meta.json"])["기다리는 칸"][0]["칸"])
        self.ages(state="대기")                                       # 다 맞추지 못한 표는 쓰지 않는다
        self.go(today="2026-12-26")
        self.assertEqual(self.all(), old)

    def test_columns_and_peers(self):
        self.ages(drop=("가정동",), rename={"상제1동": "상1동", "유가읍": "다른읍"})
        m, r = self.go(today="2026-12-26")
        a = r["상제1동"]                                               # '상제1동' = '상1동'
        self.assertEqual([a[k] for k in ("주민등록 인구(명)", "0~9세(명)", "10~19세(명)", "60세 이상(명)", "70세 이상(명)", "0~9세 비율(%)", "60세 이상 비율(%)")], ["110", "10", "10", "50", "40", "9.1", "45.5"])
        self.assertEqual((r["집현동"]["인구(명)"], r["집현동"]["주민등록 인구(명)"]), ("", "830"))   # 갈라진 뒤의 동도 주민등록 인구는 코드로 온다
        self.assertEqual((r["가정동"]["주민등록 인구(명)"], r["가정동"]["0~9세 비율(%)"]), ("", ""))
        self.assertIn("코드가 없음", r["가정동"][D.WHY])
        self.assertEqual(r["유가읍"]["0~9세(명)"], "")                  # 코드가 같아도 이름이 다르면 잇지 않는다
        self.assertIn("이름이 다름(다른읍)", r["유가읍"][D.WHY])
        s = m["주민등록 인구 셈"]
        self.assertEqual((s["이은 곳"], len(s["코드가 없는 곳"]), len(s["이름이 다른 곳"]), s["잇지 못한 줄"]), (7, 1, 1, ["달성군 다른읍 2771025300"]))
        self.assertIn("0~9세 비율", m["닮은 동"]["칸"])
        self.assertNotIn("인구 1천 명당 학원", m["닮은 동"]["칸"])
        self.assertFalse([x for x in m["기다리는 칸"] if "0~9세" in x["칸"]])
        self.assertFalse([c for c in D.read_csv(os.path.join(self.root, D.OUT, "profile.csv"))[0] if "65세" in c])
        c = {x["칸"]: x for x in D.read_csv(os.path.join(self.root, D.OUT, "columns.csv"))}
        self.assertEqual((c["0~9세(명)"]["기준일"], c["0~9세(명)"]["값 있는 곳 수"]), ("2026-10 말일", "7"))

    def test_branch_offices_and_split(self):
        """출장소의 사람은 딸린 읍면에 더하고, 나뉜 동은 정의의 목록으로 합치고, 못 이은 줄은 적어 둔다."""
        dongs = [{"행정기관코드": c, "시": ("경기도", "가시"), "시군구": "가시", "읍면동": n, "이름": D.dong_name(n), "구분": k} for c, n, k in
                 (("4100025000", "해읍", "읍"), ("4100031000", "달면", "면"), ("4100060000", "별동", "동"), ("4100061000", "홍제1동", "동"), ("4100062000", "용담·산성동", "동"))]
        ages = ("0~9세", "10~19세", "60~69세", "70~79세", "80~89세", "90~99세", "100세 이상")
        table = {c: {"시군구": "가시", "읍면동": n, "총인구": str(t), **{a: str(t // 10) for a in ages}} for c, n, t in
                 (("4100025000", "해읍", 100), ("4100025100", "해읍동부출장소", 1000), ("4100031000", "달면", 50), ("4100031900", "섬출장소", 20), ("4100060100", "별1동", 30), ("4100060200", "별2동", 40),
                  ("4100061000", "홍제제1동", 70), ("4100062000", "용담산성동", 80), ("4100070900", "먼출장소", 10))}
        conf = {"이름만 바뀐 동": {"목록": []}, "주민등록 인구에서 합칠 곳": {"목록": [{"읍면동 코드": "4100060000", "코드": ["4100060100", "4100060200"], "나뉜 동": True}]}}
        val, why = [{} for _ in dongs], [[] for _ in dongs]
        s = D.add_ages(dongs, val, why, table, conf)
        self.assertEqual([v.get("주민등록 인구") for v in val], [1100, 70, 70, 70, 80])
        self.assertEqual((val[0]["0~9세"], val[0]["60세 이상"]), (110, 550))
        self.assertEqual(why, [[] for _ in dongs])
        self.assertEqual((s["이은 인구"], s["표의 인구"], s["읍면동에 더한 줄"], s["잇지 못한 줄"]), (1390, 1400, 4, ["가시 먼출장소 4100070900"]))

    def test_peers_follow_age(self):
        conf = D.with_ages(self.conf, True)
        base = {"인구": 1000, "인구밀도": 100, "평균 가구원수": 2.0, "인구 5년 증감률": 0.0, "10~19세 비율": 10.0, "60세 이상 비율": 20.0, "교과·외국어 학원 수": 0, "음악·미술학원 수": 0}
        val = [{**base, "0~9세 비율": x} for x in (5.0, 15.0, 5.2, 14.0)]
        dongs = [{"구분": "동", "시도": "가", "시군구": "나", "읍면동": f"{i}동", "행정기관코드": str(i)} for i in range(4)]
        first = {p["읍면동"]: p["닮은 읍면동"] for p in D.peers(dongs, val, conf) if p["차례"] == 1}
        self.assertEqual(first, {"0동": "2동", "1동": "3동", "2동": "0동", "3동": "1동"})


class TestPublished(unittest.TestCase):
    """저장소에 든 표가 정의와 맞는가. 원천이 바뀌면 달라질 수(동 수·합계)는 여기서 보지 않는다(날마다의 unify 를 멈추지 않게)."""

    def test_table(self):
        d = os.path.join(HERE, D.OUT)
        rows, cols, meta = D.read_csv(os.path.join(d, "profile.csv")), D.read_csv(os.path.join(d, "columns.csv")), D.read_json(os.path.join(d, "meta.json"))
        if not rows:
            self.skipTest("표 없음")
        self.assertEqual(len({r["행정기관코드"] for r in rows}), len(rows))
        self.assertEqual(list(rows[0]), D.KEYS + [c["칸"] for c in cols] + [D.WHY])
        sang3 = next(r for r in rows if r["행정기관코드"] == "4119270000")   # 만화도서관은 부천 상3동 안에 있다(2026-12-26: 부평기적의도서관이라고 잘못 적었던 곳)
        self.assertEqual(sang3["가까운 공공도서관"], "만화도서관")
        n = [int(r["국공립 초등학생 수(명)"]) for r in rows if r["국공립 초등학생 수(명)"]]
        self.assertFalse([x for x in n if 0 < x < 10])
        self.assertTrue(all(r["인구(명)"] or r[D.WHY] for r in rows))
        for k in ("원천", "수집일", "기준일", "이용조건", "상태", "만든 방법"):
            self.assertTrue(meta[k])

    def test_definition(self):
        c = D.read_json(os.path.join(HERE, "catalog", "dong_profile.json"))
        self.assertRegex(c["경계"]["sha256"], r"^[0-9a-f]{64}$")
        names = [x["이름"] for x in c["칸"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(set(c["닮은 동"]["학원 칸"]) <= set(names))
        self.assertTrue(set(c["닮은 동"]["나이대 인구가 있을 때"]["칸"]) <= set(names))
        self.assertTrue(all(x.get("글") or "자리" in x for x in c["칸"]))
        for b in c["도서관"]["같은 건물 자료에서 좌표"]["목록"]:
            self.assertEqual(set(b), {"도서관", "시도", "시군구", "자료", "이름 칸", "시설 이름", "근거"})   # 좌표를 손으로 적지 않는다


if __name__ == "__main__":
    unittest.main()
