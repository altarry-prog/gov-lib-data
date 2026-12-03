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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rfp_pack as P  # noqa: E402
from rfp import defs, prism  # noqa: E402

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
