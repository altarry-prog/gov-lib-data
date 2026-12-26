"""초등학교 통학구역과 공공도서관(school_zones). 도형·학교·도서관은 모두 지어낸 것."""
import copy, hashlib, json, os, struct, sys, unittest, zipfile
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
sys.path.insert(0, os.path.dirname(__file__))
import dong_profile as D
import library_points as L
import school_zones as S
import test_dong_profile as T

HERE = os.path.join(os.path.dirname(__file__), "..")
QUIET = lambda *a, **k: None  # noqa: E731
PRJ = ('PROJCS["Korea_2000_Korea_Central_Belt_2010",GEOGCS["GCS_Korea_2000",DATUM["D_Korea_2000",SPHEROID["GRS_1980",6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
       'PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",200000.0],PARAMETER["False_Northing",600000.0],PARAMETER["Central_Meridian",127.0],PARAMETER["Scale_Factor",1.0],PARAMETER["Latitude_Of_Origin",38.0],UNIT["Meter",1.0]]')
PLANE = S.plane_of(PRJ)
COLS = [("OBJECTID", "N", 10), ("HAKGUDO_ID", "C", 10), ("HAKGUDO_NM", "C", 60), ("HAKGUDO_GB", "C", 1), ("SD_CD", "C", 2), ("SGG_CD", "C", 3), ("EDU_CD", "C", 10), ("EDU_NM", "C", 40), ("UPD_DT", "C", 10), ("BASE_DT", "C", 10)]


def dbf(rows, gone=()):
    size = 1 + sum(w for _, _, w in COLS)
    head = struct.pack("<4BIHH20x", 3, 126, 9, 20, len(rows), 32 + 32 * len(COLS) + 1, size)
    for n, k, w in COLS:
        head += n.encode().ljust(11, b"\0") + k.encode() + b"\0" * 4 + bytes([w, 0]) + b"\0" * 14
    body = b"".join((b"*" if i in gone else b" ") + b"".join(str(r.get(n, "")).encode("cp949").ljust(w) for n, _, w in COLS) for i, r in enumerate(rows))
    return head + b"\r" + body + b"\x1a"


def ring(x, y, s, t=None, ccw=False):
    """도 단위 네모(왼쪽 아래, 가로, 세로) → 평면 고리. shp 의 바깥은 시계 방향."""
    t = s if t is None else t
    p = [(x, y), (x, y + t), (x + s, y + t), (x + s, y), (x, y)]
    return [L.to_plane(b, a, PLANE) for a, b in (p[::-1] if ccw else p)]


def shp(shapes):
    out = b""
    for i, rings in enumerate(shapes, 1):
        pts = [q for r in rings for q in r]
        if pts:
            at, n = [], 0
            for r in rings:
                at.append(n); n += len(r)
            xs, ys = [q[0] for q in pts], [q[1] for q in pts]
            b = struct.pack("<i4d2i", 5, min(xs), min(ys), max(xs), max(ys), len(rings), n) + struct.pack(f"<{len(at)}i", *at) + b"".join(struct.pack("<2d", *q) for q in pts)
        else:
            b = struct.pack("<i", 0)
        out += struct.pack(">2i", i, len(b) // 2) + b
    return struct.pack(">7i", 9994, 0, 0, 0, 0, 0, (100 + len(out)) // 2) + struct.pack("<2i8d", 1000, 5, *[0.0] * 8) + out


def pack(path, zones, gone=(), prj=PRJ, drop=""):
    rows = [{"OBJECTID": i, "HAKGUDO_ID": z[0], "HAKGUDO_NM": z[1], "HAKGUDO_GB": z[2], "SD_CD": z[3][:2], "SGG_CD": z[3][2:], "EDU_CD": "7581000", "EDU_NM": "경기도부천교육지원청", "UPD_DT": "2026-03-01", "BASE_DT": "2026-09-20"} for i, z in enumerate(zones)]
    with zipfile.ZipFile(path, "w") as f:
        for n, b in ((".shp", shp([z[4] for z in zones])), (".dbf", dbf(rows, gone)), (".prj", prj), (".cpg", "EUC-KR"), (".qmd", b"\xa9")):
            if n != drop:
                f.writestr("초등학교통학구역" + n, b)


# (학구ID, 이름, 구분, 시군구코드, 고리들). 상제1동 126.74~.76, 상2동 126.76~.78, 송내동 126.78~.80, 모두 위도 37.48~37.50
ZONES = [("Z000000003", "상일초작은초공동(일방)통학구역", "1", "41192", [ring(126.755, 37.48, .01, .02)]),
         ("Z000000001", "상일초통학구역", "0", "41192", [ring(126.74, 37.48, .015, .02), ring(126.748, 37.488, .004, .004, ccw=True)]),
         ("Z000000002", "작은초통학구역", "0", "41192", [ring(126.765, 37.48, .015, .02)]),
         ("Z000000004", "이름다른초통학구역", "0", "41194", [ring(126.78, 37.48, .012, .02), ring(126.798, 37.48, .002)]),
         ("Z000000005", "문닫은초통학구역", "0", "41194", [ring(126.80, 37.48, .01)])]
LINK = [("Z000000001", "S1", "상일초등학교"), ("Z000000002", "S2", "작은초등학교"), ("Z000000003", "S1", "상일초등학교"), ("Z000000003", "S2", "작은초등학교"), ("Z000000005", "S9", "문닫은초등학교(폐교)")]


def school(i, n, x, y, addr, who="공립", kind="초등학교", state="운영"):
    return {**T.school(n, kind, x, y, addr), "SCHOOL_ID": i, "FOND_TYPE": who, "BNHH_SE": "본교", "EDC_SPORT": "7581000", "OPER_STTUS": state}


class Base(T.Base):
    def setUp(self):
        super().setUp()
        self.dc, self.zc = self.conf, D.read_json(os.path.join(HERE, S.CONF))
        self.zc["적어도"] = {"구역": 1, "학교를 못 이은 구역의 비율(이하)": 0.5}
        T.put(os.path.join(self.std, "data/school-location/latest.csv.gz"), [
            school("S1", "상일초등학교", 126.75, 37.485, "경기도 부천시 원미구 가로 1"), school("S2", "작은초등학교", 126.77, 37.49, "경기도 부천시 원미구 나로 1"),
            school("S3", "이름다른초등학교", 126.785, 37.49, "경기도 부천시 소사구 다로 1"), school("S4", "나라초등학교", 126.7601, 37.49, "경기도 부천시 원미구 다로 1", who="국립"),
            school("S5", "비밀사립초등학교", "", "", "경기도 부천시 원미구 라로 1", who="사립"), school("S6", "쉬는초등학교", 126.76, 37.49, "경기도 부천시 원미구 마로 1", state="휴교"),
            school("S7", "어느중학교", 126.75, 37.485, "경기도 부천시 원미구 가로 2", kind="중학교")])
        self.points = os.path.join(self.t.name, "points")
        self.listed([("2060141125", "부천시립상동도서관", "표준데이터 좌표", "예"), ("2060149999", "소새울도서관", "주소로 찾음", "예")])
        self.zip = os.path.join(self.t.name, "z.zip")
        self.link = os.path.join(self.t.name, "l.csv.gz")
        pack(self.zip, ZONES)
        self.links(LINK)

    def listed(self, rows):
        T.put(os.path.join(self.points, "public.csv.gz"), [{"도서관코드": c, "시도": "경기도", "시군구": "부천시", "이름": D.lib_name(n), "보일 이름": n, "상태": s, "위도": 37.482, "경도": 126.799, "행정기관코드": "", "주소열쇠": "", "주소 원천": "", "통계": k} for c, n, s, k in rows])

    def links(self, rows):
        T.put(self.link, [{"학구ID": z, "학교ID": s, "학교명": n, "학교급구분": "초등학교", "데이터기준일자": "2026-09-20"} for z, s, n in rows] + [{"학구ID": "Z000000001", "학교ID": "S7", "학교명": "어느중학교", "학교급구분": "중학교", "데이터기준일자": "2026-09-20"}])

    def go(self, **k):
        k = {"points": self.points, "zip_path": self.zip, "link_path": self.link, **k}
        m = S.run(self.geo, self.std, self.files, root=self.root, conf=self.zc, dong_conf=self.dc, log=k.pop("log", QUIET), **k)
        return m, *({r[c]: r for r in D.read_csv(os.path.join(self.root, S.OUT, t))} for t, c in (("zones.csv", "통학구역"), ("schools.csv", "학교"), ("libraries.csv", "도서관")))

    def tables(self):
        d = os.path.join(self.root, S.OUT)
        out = {}
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            with open(os.path.join(d, n), "rb") as f:
                out[n] = f.read()
        return out


class TestShapes(unittest.TestCase):
    def test_dbf_and_deleted_row(self):
        r = S.read_dbf(dbf([{"HAKGUDO_ID": "Z1", "HAKGUDO_NM": "가초통학구역"}, {"HAKGUDO_ID": "Z2"}], gone=(1,)), "cp949")
        self.assertEqual((r[0]["HAKGUDO_NM"], r[0]["EDU_NM"], r[1]), ("가초통학구역", "", None))
        with self.assertRaises(ValueError):
            S.read_dbf(dbf([{"HAKGUDO_ID": "Z1"}] * 3)[:-150], "cp949")

    def test_shp_holes_islands_and_empty(self):
        a, b = list(S.read_shp(shp([[ring(127, 37, .03), ring(127.01, 37.01, .01, ccw=True), ring(127.014, 37.014, .002), ring(127.1, 37, .001)], []])))
        p = S.polygons(a)
        self.assertEqual((sorted(len(x) for x in p), b, S.polygons(b)), ([1, 1, 2], [], []))
        at = lambda x, y: sum(D.in_poly(*L.to_plane(y, x, PLANE), q) for q in p)  # noqa: E731
        self.assertEqual([at(127.005, 37.005), at(127.012, 37.012), at(127.015, 37.015), at(127.1005, 37.0005), at(127.05, 37.0)], [1, 0, 1, 1, 0])
        with self.assertRaises(ValueError):
            list(S.read_shp(shp([[ring(127, 37, .03)]])[:-20]))

    def test_plane(self):
        self.assertEqual(PLANE[2:], (38.0, 127.0, 1.0, 200000.0, 600000.0))
        x, y = L.to_plane(38.0, 127.0, PLANE)
        self.assertAlmostEqual(x, 200000, places=4)
        self.assertAlmostEqual(y, 600000, places=4)
        with self.assertRaises(ValueError):
            S.plane_of('PROJECTION["Lambert"]')

    def test_shares(self):
        me = [[(0, 0), (0, 10), (10, 10), (10, 0), (0, 0)]]
        left, tri = [[[(-5, -5), (-5, 20), (3, 20), (3, -5), (-5, -5)]]], [[[(3, 0), (10, 10), (10, 0), (3, 0)]]]
        far = [[[(50, 50), (50, 60), (60, 60), (50, 50)]]]
        got, area = S.shares([me], (0, 0, 10, 10), [(S.box(x), x) for x in (left, tri, far)], 400)
        self.assertAlmostEqual(got[0], .3)
        self.assertAlmostEqual(got[1], .35, places=3)
        self.assertNotIn(2, got)
        self.assertAlmostEqual(area, 100)
        self.assertAlmostEqual(S.common([0, 4, 6, 9], [3, 7, 8, 20]), 1 + 1 + 1)

    def test_edge_and_near(self):
        sq = [[[(0, 0), (0, 10), (10, 10), (10, 0), (0, 0)]]]
        self.assertAlmostEqual(S.edge(13, 14, sq), 5)
        self.assertAlmostEqual(S.edge(5, 9, sq), 1)
        a, b = S.near(37.5, 126.75, [(37.51, 126.75, "나"), (37.5, 126.76, "가"), (37.6, 126.75, "다")], 1, 1.2)
        self.assertEqual((a[0][1], [g[1] for g in b]), ("가", ["가", "나"]))
        self.assertAlmostEqual(a[0][0], D.km(37.5, 126.75, 37.5, 126.76))

    def test_names(self):
        sc = {"1": {"지원청": "A", "이름": "홍성초등학교"}, "2": {"지원청": "A", "이름": "용봉초등학교"}, "3": {"지원청": "B", "이름": "용봉초등학교"}}
        self.assertEqual(S.by_name("홍성초용봉초공동(일방)통학구역", "A", sc), ["1", "2"])
        self.assertEqual(S.by_name("홍성초내포초공동통학구역", "A", sc), [])   # 하나라도 못 맞추면 잇지 않는다
        self.assertEqual([S.kind_of(n, j) for n, j in (("가초통학구역", 0), ("가초나초공동통학구역", 1), ("가초나초공동(일방)통학구역", 1), ("가초광역통학구역", 1), ("가초제한적공동통학구역", 1))], ["", "공동", "일방", "광역", "제한적"])


class TestTable(Base):
    def test_zones(self):
        m, z, _, _ = self.go()
        self.assertEqual([r["학구ID"] for r in D.read_csv(os.path.join(self.root, S.OUT, "zones.csv"))], [f"Z00000000{i}" for i in range(1, 6)])
        a = z["상일초통학구역"]
        self.assertEqual((a["구분"], a["공동 종류"], a["시군구"], a["학교"], a["학교ID"], a["학교 학생 수(명)"]), ("통학구역", "", "부천시 원미구", "상일초등학교", "S1", "100"))
        self.assertAlmostEqual(float(a["면적(㎢)"]), D.km2([T.square(126.74, 37.48)]) * .75 - D.km2([T.square(126.748, 37.488, .004)]), places=2)
        self.assertEqual((a["겹치는 읍면동"], a["겹치는 읍면동 코드"], a["읍면동 경계 밖(%)"]), ("상제1동 100%", "4119268000:100.0", "0"))
        self.assertEqual((a["구역 안 공공도서관 수(관)"], a["구역 안 공공도서관"], a["학교에서 가까운 공공도서관"]), ("1", "상동도서관", "상동도서관"))
        self.assertEqual(a["학교에서 거리(km)"], str(round(D.km(37.485, 126.75, 37.49, 126.745), 2)))
        j = z["상일초작은초공동(일방)통학구역"]
        self.assertEqual((j["구분"], j["공동 종류"], j["학교 수(곳)"], j["학교"], j["학교 학생 수(명)"], j["학교에서 거리(km)"]), ("공동통학구역", "일방", "2", "상일초등학교·작은초등학교", "", ""))
        self.assertIn("공동통학구역이라 비움", j[D.WHY])
        self.assertEqual(sorted(j["겹치는 읍면동"].split("·")), ["상2동 50%", "상제1동 50%"])
        s = z["작은초통학구역"]
        self.assertEqual((s["학교 학생 수(명)"], s["구역 안 공공도서관 수(관)"]), ("", "0"))
        self.assertIn("가림", s[D.WHY])
        self.assertNotIn("7", s[D.WHY].split("명")[0])
        n = z["이름다른초통학구역"]   # 연계정보에 없음 → 이름으로 이음
        self.assertEqual((n["학교ID"], n["학교 학생 수(명)"]), ("S3", ""))
        self.assertIn("이름으로 이음", n["주의"])
        self.assertIn("못 이음", n[D.WHY])
        c = z["문닫은초통학구역"]
        self.assertEqual((c["학교 수(곳)"], c["학교"], c["시군구"], c["겹치는 읍면동"], c["읍면동 경계 밖(%)"]), ("", "", "부천시 소사구", "", "100"))
        self.assertIn("문닫은초등학교(폐교)", c["주의"])
        self.assertEqual((m["건수"], m["셈"]["구역"], m["셈"]["두 구역에 함께 든 점"], m["상태"]), (5, {"통학구역": 4, "공동통학구역": 1}, 0, "성공"))

    def test_schools(self):
        m, _, s, _ = self.go()
        self.assertEqual(sorted(s), sorted(["상일초등학교", "작은초등학교", "이름다른초등학교", "나라초등학교"]))   # 사립·휴교·중학교는 뺌
        a = s["상일초등학교"]
        self.assertEqual((a["읍면동"], a["행정기관코드"], a["통학구역 학구ID"], a["공동통학구역 수(곳)"], a["공동통학구역 학구ID"], a["구역 안 공공도서관 수(관)"]), ("상제1동", "4119268000", "Z000000001", "1", "Z000000003", "1"))
        d = [float(a[f"거리 {i}(km)"]) for i in (1, 2, 3)]
        self.assertEqual((a["가까운 공공도서관 1"], d), ("상동도서관", sorted(d)))
        self.assertEqual(a["1km 안 공공도서관 수(관)"], "1")
        self.assertIn("국립이라", s["나라초등학교"][D.WHY])
        self.assertEqual((s["나라초등학교"]["구역 안 공공도서관 수(관)"], s["작은초등학교"]["학생 수(명)"]), ("", ""))
        self.assertEqual(m["셈"]["운영 중인 초등학교"], {"공립": 3, "국립": 1, "사립": 1})

    def test_libraries(self):
        _, _, _, b = self.go()
        a = b["상동도서관"]
        self.assertEqual((a["도서관코드"], a["든 통학구역"], a["든 통학구역 학교"], a["가까운 초등학교"]), ("2060141125", "상일초통학구역", "상일초등학교", "상일초등학교"))
        self.assertEqual((a["1km 안 초등학교 수(곳)"], a["1km 안 초등학교 학생 수(명)"]), ("1", "100"))
        self.assertTrue(a["1km 안 초등학교"].startswith("상일초등학교 0.7"))
        self.assertEqual(a["2km 안 초등학교 학생 수(명)"], "")   # 학생 수를 모르는 나라초가 들어 있음
        self.assertEqual((b["소새울도서관"]["든 통학구역"], b["소새울도서관"]["도서관코드"]), ("이름다른초통학구역", "2060149999"))   # 주소로 찾은 관
        g = b["송내새이름도서관"] if "송내새이름도서관" in b else b["송내어린이도서관"]
        self.assertTrue(g["읍면동"] == "송내동" and g["든 통학구역"])
        out = b["서구도서관"]
        self.assertEqual((out["든 통학구역"], out["바로 옆 통학구역"]), ("", ""))
        self.assertIn("어느 구역도 그려지지 않은", out[D.WHY])

    def test_library_in_a_gap_gets_the_zone_beside(self):
        pack(self.zip, [z if z[0] != "Z000000001" else (*z[:4], [ring(126.74, 37.48, .015, .02), ring(126.743, 37.488, .006, .004, ccw=True)]) for z in ZONES])
        _, z, s, b = self.go()
        a = b["상동도서관"]
        self.assertEqual((a["든 통학구역"], a["바로 옆 통학구역"], a["바로 옆 통학구역 학교"], z["상일초통학구역"]["구역 안 공공도서관 수(관)"]), ("", "상일초통학구역", "상일초등학교", "0"))
        self.assertAlmostEqual(float(a["바로 옆 통학구역 거리(km)"]), D.km(37.49, 126.745, 37.49, 126.743), delta=.011)
        self.assertEqual(s["상일초등학교"]["구역 안 공공도서관 수(관)"], "0")

    def test_overlapping_zones_are_both_kept(self):
        pack(self.zip, ZONES + [("Z000000009", "겹친초통학구역", "0", "41192", [ring(126.74, 37.485, .01)])])
        m, z, _, b = self.go()
        self.assertEqual(b["상동도서관"]["든 통학구역 학구ID"], "Z000000001·Z000000009")
        self.assertGreaterEqual(m["셈"]["두 구역에 함께 든 점"], 1)
        self.assertEqual((z["겹친초통학구역"]["학교 수(곳)"], m["상태"]), ("", "일부"))

    def test_unknown_library_place_is_told_or_blanked(self):
        self.listed([("2060141125", "부천시립상동도서관", "표준데이터 좌표", "예"), ("2060149999", "소새울도서관", "주소로 찾음", "예"), ("2060149998", "모르는도서관", "주소에 번지 없음", "예")])
        _, z, s, _ = self.go()
        self.assertIn("1관의 자리를 몰라", s["상일초등학교"]["주의"])
        self.assertTrue(s["상일초등학교"]["거리 1(km)"])
        self.listed([(str(i), f"모르는{i}도서관", "주소에 번지 없음", "예") for i in range(9)])
        _, z, s, _ = self.go()
        self.assertEqual((s["상일초등학교"]["거리 1(km)"], z["상일초통학구역"]["대표점에서 거리(km)"]), ("", ""))
        self.assertIn("거리: ", s["상일초등학교"][D.WHY])

    def test_same_school_name_is_not_joined(self):
        p = os.path.join(self.std, "data/school-location/latest.csv.gz")
        T.put(p, D.read_csv(p) + [school("S8", "상일초등학교", 126.79, 37.485, "경기도 부천시 소사구 바로 1")])
        _, z, _, _ = self.go()
        self.assertEqual(z["상일초통학구역"]["학교 학생 수(명)"], "")

    def test_stable_and_only_when_changed(self):
        self.go(today="2026-12-26")
        a = self.tables()
        with mock.patch.object(S, "build", side_effect=AssertionError("다시 만들면 안 됨")):
            self.go()
        self.assertEqual(self.tables(), a)
        self.go(force=True)
        self.assertEqual(self.tables(), a)   # 날짜까지 그대로
        self.libs([T.lib("상동도서관", "공공도서관", 126.7451, 37.49, "경기도 부천시 원미구 상로 1(상동)")])
        said = []
        m = self.go(log=said.append)[0]
        self.assertIn("공공도서관", said[0])
        self.assertNotIn("학교", said[0].split("바뀐 것")[1])
        self.assertNotEqual(m["파일"]["libraries.csv"], json.loads(a["meta.json"])["파일"]["libraries.csv"])

    def test_bad_inputs_keep_the_table(self):
        self.go(today="2026-12-26")
        a = self.tables()
        bad = os.path.join(self.t.name, "bad.zip")
        for kw in ({"drop": ".prj"}, {"prj": "GEOGCS"}):
            pack(bad, ZONES, **kw)
            self.assertEqual(self.go(zip_path=bad, force=True)[0], {})
        with open(bad, "wb") as f:
            f.write(b"not a zip")
        self.assertEqual(self.go(zip_path=bad, force=True)[0], {})
        self.assertEqual(self.go(points="")[0], {})
        self.zc["적어도"]["구역"] = 6
        self.assertEqual(self.go()[0], {})
        self.dc = copy.deepcopy(self.dc)
        self.dc["경계"]["sha256"] = "0"
        self.assertEqual(self.go()[0], {})
        self.assertEqual(self.tables(), a)

    def test_nothing_private_goes_out(self):
        self.go()
        text = b"".join(self.tables().values()).decode()
        for w in ("비밀사립", "상로 1", "가로 1", "126.745", "37.482"):
            self.assertNotIn(w, text)


class TestFetch(Base):
    META = {"상태": "성공(원본만)", "원본": "Release 첨부 15159265.xlsx", "크기": 3, "지문": "f" * 16}

    def setUp(self):
        super().setUp()
        p = os.path.join(self.files, "data/15159265/meta.json")
        os.makedirs(os.path.dirname(p))
        with open(p, "w", encoding="utf-8") as f:
            json.dump(self.META, f)
        with open(self.link, "rb") as f:
            self.gz = f.read()
        self.lm = {"건수": 6, "원본 sha256": "a" * 64, "표": [{"파일": self.zc["연계정보"]["표 주소 앞"] + "portal-6/x.csv.gz"}]}

    def net(self, url, timeout=60):
        self.asked.append(url)
        return json.dumps(self.lm).encode() if url.endswith("meta.json") else self.gz

    def fetch(self, **k):
        self.asked = []
        with mock.patch.object(S, "get", side_effect=self.net), mock.patch.object(S, "fetch_zip", side_effect=lambda m, dest: self.asked.append(m["원본"]) or self.zip) as z:
            return self.go(zip_path=None, link_path=None, **k)[0], z.call_count

    def test_original_comes_only_when_its_print_changed(self):
        m, n = self.fetch()
        self.assertEqual((m["건수"], n, len(self.asked)), (5, 1, 3))
        self.assertEqual(self.fetch()[1], 0)
        self.assertEqual(len(self.asked), 1)   # 연계정보 meta 한 번만
        with open(os.path.join(self.files, "data/15159265/meta.json"), "w", encoding="utf-8") as f:
            json.dump({**self.META, "지문": "e" * 16}, f)
        self.assertEqual(self.fetch()[1], 1)

    def test_network_down(self):
        self.fetch()
        a = self.tables()
        with mock.patch.object(S, "get", side_effect=OSError("끊김")):
            m = self.go(zip_path=None, link_path=None)[0]
            self.assertEqual(m["건수"], 5)   # 그대로면 앞선 표
            m = self.go(zip_path=None, link_path=None, force=True)[0]
        self.assertEqual((m, self.tables()), ({}, a))

    def test_link_checks(self):
        for bad in ({"건수": 99}, {"표": [{"파일": "https://example.com/x.csv.gz"}]}):
            keep = dict(self.lm)
            self.lm.update(bad)
            self.assertEqual(self.fetch()[0], {})
            self.lm = keep
        self.assertEqual(self.tables(), {})

    def test_every_files_tag_is_searched(self):
        import file_bulk as F
        body = b"zip"
        fp = hashlib.sha256(body).hexdigest()[:16]
        calls = []

        def run(cmd, **k):
            calls.append(cmd[-1])
            if cmd[2].endswith("releases?per_page=100"):
                self.assertIn('startswith("files-")', cmd[-1])   # files-날짜, files-날짜-2 …
                return mock.Mock(stdout=b"11\n12\n")
            if "/assets?" in cmd[2]:
                return mock.Mock(stdout=b"2026-12-26\t7\t3\t15159265.xlsx\n" if "/12/" in cmd[2] else b"2026-12-27\t8\t9\t15159265.xlsx\n")
            k["stdout"].write(body)
        dest = os.path.join(self.t.name, "got.zip")
        with mock.patch.object(F.subprocess, "run", side_effect=run):
            S.fetch_zip({**self.META, "지문": fp}, dest)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), body)
        self.assertTrue(calls[-1].endswith("/assets/7"))


class TestDefinition(unittest.TestCase):
    CONF = D.read_json(os.path.join(HERE, S.CONF))

    def read(self, *p):
        with open(os.path.join(HERE, *p), encoding="utf-8") as f:
            return f.read()

    def test_columns_are_explained(self):
        self.assertEqual(tuple(self.CONF["표"]), S.TABLES)
        for t in S.TABLES:
            cols = self.CONF["표"][t]["칸"]
            self.assertEqual(len({c["이름"] for c in cols}), len(cols))
            for c in cols:
                self.assertTrue(c["뜻"] and c["원천"] in self.CONF["원천"], c)

    def test_wiring(self):
        y = self.read(".github", "workflows", "unify.yml")
        a, b, c = (y.index(x) for x in ("-o /tmp/dong.geojson", "collectors/school_zones.py --geo", "rm -rf /tmp/dong.geojson"))
        self.assertTrue(a < b < c)
        self.assertRegex(y, r"timeout \d+ python3 -u collectors/school_zones\.py .*\|\| echo")   # 이 줄이 틀어져도 읍면동 프로필은 이어진다
        self.assertIn("15159265", {x["pk"] for x in json.loads(self.read("catalog", "file_extra.json"))["목록"]})
        self.assertIn("|school_zones)$", self.read("catalog", "license_rules.json"))
        self.assertIn('"^school_zones$"', self.read("catalog", "refresh_rules.json"))

    def test_table(self):
        d = os.path.join(HERE, S.OUT)
        m = D.read_json(os.path.join(d, "meta.json"))
        cols = D.read_csv(os.path.join(d, "columns.csv"))
        for t in S.TABLES:
            rows = D.read_csv(os.path.join(d, t))
            self.assertEqual((len(rows), D.sha(os.path.join(d, t))[:16]), (m["파일"][t]["줄"], m["파일"][t]["지문"]))
            self.assertEqual([c["칸"] for c in cols if c["표"] == t], list(rows[0]))
        z = D.read_csv(os.path.join(d, "zones.csv"))
        self.assertEqual(len({r["학구ID"] for r in z}), len(z))
        for r in z:
            self.assertTrue(r["학교 수(곳)"] or "학교: " in r[D.WHY])
            self.assertTrue(r["구분"] == "통학구역" or not r["학교 학생 수(명)"])
            self.assertFalse(r["학교 학생 수(명)"] and int(r["학교 학생 수(명)"]) < 10)


if __name__ == "__main__":
    unittest.main()
