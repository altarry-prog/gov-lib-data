import csv
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import schoolinfo_lib as L  # noqa: E402
import schoolinfo_more as M  # noqa: E402

SGG = {"41": {"41190": "부천시", "41590": "화성시", "41591": "화성시 만세구"}}
DAY = dt.date(2026, 12, 29)
Q = lambda *_: None


def answer(rows=None, msg="해당 시도 및 시군구에 데이터가 존재하지 않습니다."):
    return json.dumps({"resultCode": "success", "list": rows} if rows else {"resultCode": "fail", "resultMsg": msg}, ensure_ascii=False).encode()


class Src:
    def __init__(self, down=()):
        self.asked, self.down = [], down

    def __call__(self, u):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
        self.asked.append(q)
        if q["sggCode"] == "00000":
            return answer(msg="시군구 코드(sggCode)는 필수 정보입니다.")
        if q["sggCode"] in self.down:
            raise OSError("timed out key=" + q["apiKey"])
        if q["schulKndCode"] != "02" or q["apiType"] not in ("09", "27"):
            return answer()
        s = {"41190": ("S1", "경기도 부천시", "4119012345", 100), "41590": ("S2", "경기도 화성시", "4159012345", 50), "41591": ("S2", "경기도 화성시 만세구", "4159112345", 50)}[q["sggCode"]]
        return answer([{"SCHUL_CODE": s[0], "SCHUL_NM": "가상초등학교", "ADRCD_NM": s[1], "ADRCD_CD": s[2], "COL_S_SUM": s[3], "COL_C_SUM": 5, "PBAN_EXCP_YN": "N", "USER_TELNO": "0", "CHRG_NM": "아무개"}])


class TMore(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(L, "SIDOS", {"41": "경기"})
        p.start()
        self.addCleanup(p.stop)

    def test_blocked_key_is_not_done(self):
        with tempfile.TemporaryDirectory() as d:
            m = M.run(d, "K", lambda u: answer(msg="사용할 수 없는 인증키입니다."), DAY, Q, 0, SGG)
            self.assertEqual((m["상태"], m["받은 날"], m["건수"]), ("일부", {}, 0))

    def test_oldest_first_and_no_person_columns(self):
        with tempfile.TemporaryDirectory() as d:
            g = Src()
            m = M.run(d, "SIKEY7", g, DAY, Q, 0, SGG)
            years = [q["pbanYr"] for q in g.asked]
            self.assertEqual((years, set(years)), (sorted(years), {"2024", "2025", "2026"}))
            self.assertEqual({(q["depthNo"], q["depthNo2"]) for q in g.asked if q["apiType"] == "27"}, {("20", "4"), ("20", "3"), ("10", "2"), ("10", "1")})
            rows = M.load(os.path.join(d, "2024", "초등_학생수.csv.gz"))
            self.assertEqual([r["SCHUL_CODE"] for r in rows], ["S1", "S2"])   # 시 코드와 구 코드로 두 번 온 학교는 하나
            self.assertFalse({"USER_TELNO", "CHRG_NM"} & set(rows[0]))
            self.assertEqual((m["상태"], m["줄 수"]["2024 초등 학생수"], m["줄 수"]["2024 고등학교 학생수"]), ("성공", 2, 0))
            with open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig") as f:
                got = [(r["시군구"], r["항목"], r["값"], r["기준일"]) for r in csv.DictReader(f)]
            self.assertIn(("부천시", "초등 학생 수", "100", "2026년 공시"), got)
            g.asked.clear()
            M.run(d, "SIKEY7", g, DAY, Q, 0, SGG)
            self.assertEqual(g.asked, [])   # 다 받은 것은 다시 묻지 않음
            M.run(d, "SIKEY7", g, dt.date(2027, 1, 29), Q, 0, SGG)
            self.assertNotIn("2024", {q["pbanYr"] for q in g.asked})
            self.assertTrue(os.path.exists(os.path.join(d, "2024", "초등_학생수.csv.gz")))   # 사라진 해의 파일은 그대로

    def test_network_error_goes_on_and_is_asked_again(self):
        with tempfile.TemporaryDirectory() as d:
            m = M.run(d, "SIKEY7", Src({"41590", "41591"}), DAY, Q, 0, SGG)
            self.assertEqual((m["상태"], m["줄 수"]["2024 초등 학생수"], m["받은 날"]), ("일부", 1, {}))
            self.assertNotIn("SIKEY7", json.dumps(m, ensure_ascii=False))
            m = M.run(d, "SIKEY7", Src({"41190", "41590", "41591"}), DAY, Q, 0, SGG)
            self.assertEqual(len(M.load(os.path.join(d, "2024", "초등_학생수.csv.gz"))), 1)   # 더 못 받아도 앞 파일은 남는다
            m = M.run(d, "SIKEY7", Src(), DAY, Q, 0, SGG)
            self.assertEqual((m["상태"], m["줄 수"]["2024 초등 학생수"]), ("성공", 2))

    def test_time_budget(self):
        tick = iter(range(0, 10 ** 7, 60))
        with tempfile.TemporaryDirectory() as d:
            m = M.run(d, "K", Src(), DAY, Q, 0, SGG, minutes=5, clock=lambda: next(tick))
            self.assertEqual(m["상태"], "일부")
            self.assertGreater(m["남은 묶음"], 0)


class THoles(unittest.TestCase):
    def fill(self, d, sidos):
        os.makedirs(os.path.join(d, "2024"))
        for kn in L.KINDS.values():
            for dn in L.DEPTHS.values():
                with open(os.path.join(d, "2024", f"{kn}_{dn}.csv"), "w", encoding="utf-8-sig") as f:
                    f.write("SCHUL_CODE,시도코드_조회\n" + "".join(f"S{s},{s}\n" for s in sidos))
        with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"줄 수": {f"2024 {kn} {dn}": 1 for kn in L.KINDS.values() for dn in L.DEPTHS.values()}, "수집일": "2026-12-23"}, f)

    def go(self, d, get):
        asked = []

        def g(u):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            if q["pbanYr"] == "2024":
                asked.append(L.KINDS[q["schulKndCode"]])
                return get(q)
            return answer()
        L.run(out=d, key="K", get=g, today=DAY, log=Q, wait=0, sgg={})
        with open(os.path.join(d, "2024", "초등_자료보유.csv"), encoding="utf-8-sig") as f:
            return set(asked), sorted(r["SCHUL_CODE"] for r in csv.DictReader(f))

    def test_old_year_with_missing_sido_is_fetched_once_more(self):
        """2026-12-29: 2024 초등·중학교에 광주·전남이 없던 것. 특수·각종은 없는 시도가 있어도 그대로 둔다"""
        full = lambda q: answer([{"SCHUL_CODE": "S" + q["sidoCode"]}])
        with tempfile.TemporaryDirectory() as d:
            self.fill(d, [s for s in L.SIDOS if s != "12"])
            asked, got = self.go(d, full)
            self.assertEqual((asked, got), ({"초등", "중학교", "고등학교"}, sorted("S" + s for s in L.SIDOS)))
            self.assertEqual(self.go(d, full)[0], set())   # 채운 뒤에는 다시 안 물음

    def test_whole_file_not_asked_and_fewer_not_saved(self):
        with tempfile.TemporaryDirectory() as d:
            self.fill(d, L.SIDOS)
            self.assertEqual(self.go(d, lambda q: answer())[0], set())
        with tempfile.TemporaryDirectory() as d:
            have = [s for s in L.SIDOS if s != "12"]
            self.fill(d, have)
            _, got = self.go(d, lambda q: answer([{"SCHUL_CODE": "S12"}]) if q["sidoCode"] == "12" else answer())
            self.assertEqual(got, sorted("S" + s for s in have))


if __name__ == "__main__":
    unittest.main()
