"""정책용역 근거 묶음(tools/rfp_pack.py, H23) 시험: 이름 맞추기, 같은 입력 같은 결과, 숫자마다 근거, 넣으면 안 되는 칸, 빈칸 표시."""
import csv
import gzip
import io
import json
import os
import re
import sys
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rfp_pack as P  # noqa: E402
import bundle  # noqa: E402
from rfp import defs, engine, prism, standard  # noqa: E402

HAS_DATA = all(os.path.exists(os.path.join(ROOT, p)) for p in ("bundles/index.json", "data/unified/by_sigungu.csv", "data/research/prism.csv"))
COLS = ["BOOK_CO", "BULD_AR", "CTPRVN_NM", "LBRRY_NM", "LBRRY_SE", "NONE_BOOK_CO", "PBLICTN_CO", "RDNMADR", "REFERENCE_DATE", "SEAT_CO", "SIGNGU_NM"]
FAKE = [  # 시험용 가짜 표준데이터(실제 시설 아님). 주소는 구를 읽는 데만 쓰이고 묶음에 나오면 안 된다.
    ["30000", "1500", "경기도", "가나도서관", "공공도서관", "100", "10", "경기도 부천시 원미구 시험로 1", "2026-10-01", "300", "부천시"],
    ["9000", "300", "경기도", "다라도서관", "공공도서관", "0", "0", "경기도 부천시 소사구 시험로 2", "2026-10-01", "80", "부천시"],
    ["0", "0", "경기도", "마바작은도서관", "작은도서관", "0", "0", "경기도 부천시 오정구 시험로 3", "2026-10-01", "10", "부천시"],
    ["2000", "40", "전남광주통합특별시", "사아작은도서관", "작은도서관", "0", "0", "전남광주통합특별시 북구 시험로 4", "2026-10-01", "12", "북구"],
]


def fake_std(d):
    os.makedirs(os.path.join(d, "data/lbrry"))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLS)
    w.writerows(FAKE)
    with gzip.open(os.path.join(d, P.STD_REL), "wt", encoding="utf-8") as f:
        f.write(buf.getvalue())
    json.dump({"원천": "https://www.data.go.kr/data/15013109/standard.do", "수집일": "2026-11-30", "이용조건": "시험"},
              open(os.path.join(d, P.STD_META), "w", encoding="utf-8"), ensure_ascii=False)


class TNames(unittest.TestCase):
    def test_norm_lib(self):
        self.assertEqual(P.norm_lib("전남광주통합특별시", "북구"), ("광주광역시", "북구", ""))
        self.assertEqual(P.norm_lib("전남광주통합특별시", "순천시"), ("전라남도", "순천시", ""))
        self.assertEqual(P.norm_lib("서울특별시", "서울특별시 도봉구"), ("서울특별시", "도봉구", ""))
        self.assertEqual(P.norm_lib("경상남도", "창원시 마산합포구"), ("경상남도", "창원시", "마산합포구"))
        self.assertEqual(P.norm_lib("세종특별자치시", "없음", "세종특별자치시 한누리대로 1"), ("세종특별자치시", "세종시", ""))
        self.assertEqual(P.norm_lib("경기도", "부천시", "경기도 부천시 원미구 소사로 1"), ("경기도", "부천시", "원미구"))

    def test_rules_regex_compile(self):
        r = P.rules()
        for t in r["유형"]:
            re.compile(t["판별"] or "x")
        for f in r["분야"]:
            re.compile(f["판별"])
        self.assertIn("{지역} 적용 조건(예산·인력·법령)", r["장별과업"]["사례"])
        self.assertFalse(any("부천" in x for v in r["장별과업"].values() for x in v))
        self.assertNotIn("예시", json.dumps(r["표준목차"], ensure_ascii=False))    # 보고서 장 제목은 공개판에 없음


KEYS = {("광주광역시", "북구"), ("인천광역시", "중구"), ("인천광역시", "동구"), ("인천광역시", "서구"), ("경상북도", "경산시"), ("경기도", "부천시")}


class FakeRegion:
    """엔진 값 셈만 보는 작은 지역 자료(시군구 여섯 곳)."""
    def __init__(self, rows, by=None, info=None):
        self.by = {k: dict({"시도": k[0], "시군구": k[1]}, **(by or {}).get(k, {})) for k in KEYS}
        self.info = info or {"총람": {}, "자료": {}}
        self.std, self.urows = {}, {}
        for s, g, d, it, v in rows:
            self.urows.setdefault((s, g, d, it), []).append({"값": v})


class TValues(unittest.TestCase):
    """이름 맞추기·빈칸(2026-12-26): 광주·전남 27곳이 한 줄만 세어지고, 순위 분모에 묶음에 없는 이름이 섞이던 것."""
    def test_names_joined_and_only_bundle_places(self):
        R = FakeRegion([("광주광역시", "북구", "lbrry", "x", "2"), ("전남광주통합특별시", "북구", "lbrry", "x", "97"), ("경상북도", "하양읍", "lbrry", "x", "1"),
                        ("인천광역시", "서해구", "lbrry", "x", "75"), ("인천광역시", "검단구", "lbrry", "x", "5"), ("인천광역시", "제물포구", "lbrry", "x", "38"),
                        ("경기도", "부천시", "lbrry", "x", "35"), ("경기도", "부천시 원미구", "lbrry", "x", "20")])
        D = engine.metric_values(R, ("lbrry", None), "정리층")
        self.assertEqual(D["값"], {("광주광역시", "북구"): 99, ("인천광역시", "서구"): 80, ("경기도", "부천시"): 35})
        self.assertIn(("광주광역시", "북구"), D["더함"])
        self.assertEqual(D["까닭"](("인천광역시", "중구")), bundle.SPLIT_WHY)
        self.assertIn("0이라고 볼 수 없음", D["까닭"](("경상북도", "경산시")))

    def test_blank_dataset_has_no_rank(self):
        info = {"총람": {}, "자료": {"kopis-venues": {"상태": "자료 없음", "까닭": bundle.MOVED_WHY}, "tour-festivals": {"상태": "있음", "빈 곳": {"인천광역시 중구": bundle.SPLIT_WHY}}}}
        R = FakeRegion([], {k: {"kopis-venues": 0, "tour-festivals": None if k[1] == "중구" else 0} for k in KEYS}, info)   # 옛 묶음처럼 0 이 들어 있어도
        D = engine.metric_values(R, ("kopis-venues", None), "정리층")
        self.assertEqual((D["값"], D["까닭"](("경기도", "부천시"))), ({}, bundle.MOVED_WHY))
        D = engine.metric_values(R, ("tour-festivals", None), "정리층")
        self.assertEqual(len(D["값"]), 5)                                          # 진짜 0 은 남는다
        self.assertEqual(D["까닭"](("인천광역시", "중구")), bundle.SPLIT_WHY)

    def test_money_blocked_without_unit(self):
        R = FakeRegion([], {k: {"bgtAmt": 5.0, "lib_cnt": 1} for k in KEYS}, {"총람": {"금액 빈칸 까닭": bundle.UNIT_WHY}, "자료": {}})
        self.assertEqual(engine.metric_values(R, "bgtAmt", "묶음")["값"], {})
        self.assertIn("단위 확인 필요", engine.metric_values(R, "bgtAmt", "묶음")["까닭"](("경기도", "부천시")))
        self.assertEqual(len(engine.metric_values(R, "lib_cnt", "묶음")["값"]), 6)


class TStandard(unittest.TestCase):
    def test_same_event_listed_twice(self):
        row = lambda sido, date, name="봄축제", inst="": {"RDNMADR": f"{sido} 북구 길 1", "FSTVL_NM": name, "FSTVL_START_DATE": date, "INSTT_NM": inst}
        c = standard.count([row("광주광역시", "2026-04-01"), row("전남광주통합특별시", "2026-04-01", "봄 축제"), row("전남광주통합특별시", "2027-04-01"),
                            {"RDNMADR": "경상북도 하양읍 길 1", "FSTVL_NM": "가", "FSTVL_START_DATE": "", "INSTT_NM": "경상북도 경산시"},
                            {"RDNMADR": "인천광역시 제물포구 길 1", "FSTVL_NM": "나", "FSTVL_START_DATE": "", "INSTT_NM": "인천광역시 제물포구"},
                            {"RDNMADR": "인천광역시 중구 길 1", "FSTVL_NM": "다", "FSTVL_START_DATE": "", "INSTT_NM": "인천광역시 중구"}], "festival", KEYS)
        self.assertEqual(c["값"], {("광주광역시", "북구"): 2, ("경상북도", "경산시"): 1})
        self.assertEqual(c["겹침"], {("광주광역시", "북구"): 1})
        self.assertEqual(set(c["까닭"]), {("인천광역시", "중구"), ("인천광역시", "동구")})

    def test_libraries_merged(self):
        d = lambda n, road, date, kind="공공도서관": {"이름": n, "_길": road, "기준일": date, "구분": kind, "도서": 1}
        keep, n = standard.merge_libraries([d("산수도서관", "경양로355", "2026-08-20"), d("전남광주통합특별시립산수도서관", "경양로355", "2026-07-31"),
                                            d("행복 작은도서관", "가로1", "2026-01-01", "작은도서관"), d("행복작은도서관", "나로2", "2026-01-01", "작은도서관"),
                                            d("서구도서관", "건지로1", "2026-01-01"), d("가재울꿈도서관", "건지로1", "2026-01-01")])
        self.assertEqual(n, 1)
        self.assertIn("산수도서관", [x["이름"] for x in keep])                       # 기준일이 늦은 줄이 남는다

    def test_incheon_split_by_address(self):
        rows = [["1", "1", "인천광역시", n, "공공도서관", "0", "0", a, dt, "1", g] for n, a, dt, g in (
            ("꿈벗도서관", "인천광역시 중구 홍예문로 32", "2026-01-01", "중구"), ("꿈벗도서관", "인천광역시 제물포구 홍예문로 32", "2026-09-01", "제물포구"),
            ("화도진도서관", "인천광역시 동구 화도진로 122", "2026-09-01", "제물포구"), ("새도서관", "인천광역시 제물포구 새길 1", "2026-09-01", "제물포구"))]
        for n, left in ((3, False), (4, True)):
            with tempfile.TemporaryDirectory() as t, unittest.mock.patch(__name__ + ".FAKE", rows[:n]):
                fake_std(t)
                std, meta = P.load_std(t, KEYS)
            self.assertEqual((len(std[("인천광역시", "중구")]), len(std[("인천광역시", "동구")])), (1, 1))
            c = P.std_library_counts(std, meta, KEYS)
            self.assertEqual(("인천광역시", "중구") in c["까닭"], left)
            self.assertEqual(("인천광역시", "중구") in c["값"], not left)


@unittest.skipUnless(HAS_DATA, "저장소 자료 없음")
class TBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        std = os.path.join(cls.tmp.name, "std")
        fake_std(std)
        cls.out1 = os.path.join(cls.tmp.name, "a")
        cls.out2 = os.path.join(cls.tmp.name, "b")
        P.build(ROOT, std, cls.out1, only=["부천시", "광주광역시 북구", "옥천군"])
        P.build(ROOT, std, cls.out2, only=["부천시", "광주광역시 북구", "옥천군"])
        cls.p = json.load(open(os.path.join(cls.out1, "경기도/부천시.json"), encoding="utf-8"))
        cls.g = json.load(open(os.path.join(cls.out1, "광주광역시/북구.json"), encoding="utf-8"))
        cls.o = json.load(open(os.path.join(cls.out1, "충청북도/옥천군.json"), encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_input_same_output(self):
        for rel in ("경기도/부천시.json", "광주광역시/북구.json", "rules.json", "prism.json"):
            self.assertEqual(open(os.path.join(self.out1, rel), encoding="utf-8").read(), open(os.path.join(self.out2, rel), encoding="utf-8").read())

    def test_every_number_has_evidence(self):
        for pk in (self.p, self.g, self.o):
            n = len(pk["근거"])
            self.assertEqual([r[0] for r in pk["근거"]], list(range(1, n + 1)))
            sids = {s["id"] for s in pk["출처"]}
            self.assertTrue(all(r[2] in sids for r in pk["근거"]))
            text = json.dumps(pk, ensure_ascii=False)
            for ref in re.findall(r"\[(\d+)\]", text):
                self.assertLessEqual(int(ref), n)
            for m in pk["지표"].values():
                if m.get("값"):
                    self.assertEqual(pk["근거"][m["값"][1] - 1][1], m["값"][0])

    def test_no_forbidden_fields(self):
        text = json.dumps(self.p, ensure_ascii=False) + json.dumps(self.g, ensure_ascii=False)
        self.assertNotIn("시험로", text)                     # 주소
        for bad in ("phoneNumber", "PHONE", "LATITUDE", "LONGITUDE", "latitude", "data4library", "loanCnt"):
            self.assertNotIn(bad, text)

    def test_facility_and_gu(self):
        F = self.p["시설"]
        self.assertEqual(F["상태"], "있음")
        self.assertEqual([d["구"] for d in F["목록"]], ["소사구", "오정구", "원미구"])
        self.assertEqual(F["종류"]["공공도서관"][0], 2)
        self.assertEqual(F["공공_좌석"][0], 380)
        self.assertIn("원미구", F["구별"])
        G = self.g["시설"]                                   # 전남광주통합특별시 북구 → 광주광역시 북구
        self.assertEqual(G["목록"][0]["이름"], "사아작은도서관")
        self.assertEqual(self.o["시설"]["상태"], "자료 없음")  # 가짜 표준데이터에 옥천 줄 없음

    def test_legal(self):
        L = self.p["법정"]
        self.assertEqual(L["면적기준"][0], 330)
        per = L["공공도서관당인구"][0]
        self.assertGreater(per, 0)
        rows = {r["이름"]: r for r in L["공공"]["목록"]}
        self.assertEqual(rows["가나도서관"]["면적"], "충족")
        self.assertEqual(rows["다라도서관"]["면적"], "미달")
        # 4 + ⌊(인구당−2만)/2만⌋ + ⌊(1500−330)/330⌋
        self.assertEqual(rows["가나도서관"]["최소사서"][0], 4 + max(0, per - 20000) // 20000 + (1500 - 330) // 330)
        self.assertEqual((L["작은"]["면적미달"][0], L["작은"]["미달목록"]), (0, []))   # 0·빈칸은 미달로 세지 않음(미확인)

    def test_gaps_visible(self):
        self.assertEqual(self.p["작은도서관"]["상태"], "자료 없음")
        # 2026-12-03: 전남광주 인구가 정리층에 들어오면(#118) 광주 북구도 인구가 생긴다 → 실제 자료에 따라 둘 중 하나여야 한다
        if self.g["인구"][0] is None:
            self.assertTrue(any("주민등록 인구가 정리층에 없음" in x for x in self.g["빈칸"]))
            self.assertEqual(self.g["약점"]["전체"], [])
            self.assertIsNone(self.g["법정"]["공공도서관당인구"])
        else:
            self.assertGreater(self.g["인구"][0], 0)
            self.assertFalse(any("주민등록 인구가 정리층에 없음" in x for x in self.g["빈칸"]))
        self.assertTrue(any("작은도서관 실태조사" in x for x in self.o["빈칸"]))

    def test_no_fake_zero_or_guessed_unit(self):
        n = len(json.load(open(os.path.join(ROOT, "bundles/index.json"), encoding="utf-8")))
        for pk in (self.p, self.g, self.o):
            text = json.dumps(pk, ensure_ascii=False)
            self.assertNotIn("보임", text)
            self.assertNotIn("정의 미확인", text)
            for k, m in pk["지표"].items():
                if m.get("값"):
                    self.assertLessEqual(int(m["전국"][0].split("/")[1]), n, k)      # 순위 분모에 묶음 밖 이름이 없음
                else:
                    self.assertNotIn("전국", m)
                    self.assertTrue(m["메모"].startswith(engine.NONE), k)
            for k in ("kopis", "indie", "kidsbook"):
                m = pk["지표"][k]
                self.assertTrue(m["값"] is None or m["값"][0] > 0 or m["전국"][0].split("/")[0] != "1", k)
        info = json.load(open(os.path.join(ROOT, "bundles/meta.json"), encoding="utf-8"))["총람"]
        self.assertIn(f"{info['발간연도']} 발간·{info['기준연도']} 기준", self.p["출처"][0]["원천"])

    def test_prism_slim(self):
        sl = json.load(open(os.path.join(self.out1, "prism.json"), encoding="utf-8"))
        rows = prism.load(ROOT)
        self.assertEqual(len(sl["줄"]), len(rows))
        i = sl["칸"].index("유형")
        self.assertEqual(sl["줄"][0][i], defs.classify(sl["줄"][0][1])["id"])

    def test_missing_standard_still_builds(self):
        out = os.path.join(self.tmp.name, "c")
        P.build(ROOT, os.path.join(self.tmp.name, "없는곳"), out, only=["부천시"])
        pk = json.load(open(os.path.join(out, "경기도/부천시.json"), encoding="utf-8"))
        self.assertEqual(pk["시설"]["상태"], "자료 없음")
        self.assertEqual(pk["법정"]["상태"], "자료 없음")
        self.assertTrue(pk["지표"]["lib_cnt"]["값"])


if __name__ == "__main__":
    unittest.main()
