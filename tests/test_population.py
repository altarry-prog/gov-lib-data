import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import population as P  # noqa: E402


class TestNewSido(unittest.TestCase):
    """2026-12-03: 시도 코드가 바뀐 통합 시도는 전국 조회로 채운다."""
    def test_fills_missing_sido_from_nationwide(self):
        def fake(params, timeout=90):
            lv, cd = params.get("lv"), params.get("admmCd")
            if lv == "1":
                return {"items": {"item": []}}
            if cd:   # 시도별: 광주(옛 코드)만 0줄, 서울은 1줄
                if cd == "1100000000":
                    return {"items": {"item": [{"admmCd": "1111000000", "ctpvNm": "서울특별시", "sggNm": "종로구", "totNmprCnt": "10"}]}}
                return {"items": {"item": []}}
            return {"items": {"item": [{"admmCd": "1211000000", "ctpvNm": "전남광주통합특별시", "sggNm": "동구", "totNmprCnt": "5"},
                                       {"admmCd": "1111000000", "ctpvNm": "서울특별시", "sggNm": "종로구", "totNmprCnt": "10"}]}}
        old_get, old_root, old_sido = P.get, P.ROOT, P.SIDO
        os.environ["DATA_GO_KR_KEY"] = "K"
        with tempfile.TemporaryDirectory() as d:
            P.get, P.ROOT, P.SIDO = fake, d, {"1100000000": "서울특별시", "2900000000": "광주광역시"}
            old_sleep, P.time.sleep = P.time.sleep, (lambda *a: None)
            try:
                m = P.run(ym="202609")
            finally:
                P.get, P.ROOT, P.SIDO = old_get, old_root, old_sido
                P.time.sleep = old_sleep
            body = open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig").read()
            self.assertIn("전남광주통합특별시", body)
            import csv
            rows = list(csv.DictReader(open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig")))
            self.assertEqual(sum(r["행정기관코드"] == "1111000000" for r in rows), 1)
            self.assertTrue(any("전국 조회로 채움" in e for e in m["오류"]))



class TestMergedCode(unittest.TestCase):
    def test_merged_sido_code_1200000000(self):
        def fake(params, timeout=90):
            cd = params.get("admmCd")
            if params.get("lv") == "1" or not cd:
                return {"items": {"item": []}}
            if cd == "1100000000":
                return {"items": {"item": [{"admmCd": "1111000000", "ctpvNm": "서울특별시", "sggNm": "종로구", "totNmprCnt": "10"}]}}
            if cd == "1200000000":
                return {"items": {"item": [{"admmCd": "1233000000", "ctpvNm": "전남광주통합특별시", "sggNm": "광산구", "totNmprCnt": "7"}]}}
            return {"items": {"item": []}}
        old_get, old_root, old_sido = P.get, P.ROOT, P.SIDO
        os.environ["DATA_GO_KR_KEY"] = "K"
        with tempfile.TemporaryDirectory() as d:
            P.get, P.ROOT, P.SIDO = fake, d, {"1100000000": "서울특별시", "2900000000": "광주광역시", "4600000000": "전라남도"}
            old_sleep, P.time.sleep = P.time.sleep, (lambda *a: None)
            try:
                m = P.run(ym="202610")
            finally:
                P.get, P.ROOT, P.SIDO = old_get, old_root, old_sido
                P.time.sleep = old_sleep
            self.assertEqual(m["상태"], "성공")
            self.assertIn("광산구", open(os.path.join(d, "by_sigungu.csv"), encoding="utf-8-sig").read())


def raw(code, sgg, dong, n, ym="202610", **more):
    """원천 응답과 같은 칸(data/population/by_sigungu.csv 의 칸 + dongNm). 나이대마다 남 n, 여 n+1 명."""
    r = {"admmCd": code, "ctpvNm": "경기도", "sggNm": sgg, "dongNm": dong, "tong": "", "ban": "", "statsYm": ym}
    for a in P.AGES:
        r[f"male{a}AgeNmprCnt"], r[f"feml{a}AgeNmprCnt"] = str(n), str(n + 1)
    r.update({"maleNmprCnt": str(11 * n), "femlNmprCnt": str(11 * (n + 1)), "totNmprCnt": str(22 * n + 11)})
    return {**r, **more}


def total(code, sido, sgg, rows):
    """그 읍면동들을 더한 시군구 줄(우리 표의 모양)."""
    r = {"시도": sido, "시군구": sgg, "행정기관코드": code, "admmCd": code, "ctpvNm": sido, "sggNm": sgg, "dongNm": "", "tong": "", "ban": "", "statsYm": rows[0]["statsYm"]}
    r.update({k: str(sum(int(x[k]) for x in rows)) for k in P.RAW_SUMS})
    return {**r, "총인구": r["totNmprCnt"]}


class TestDong(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.src, self.root = os.path.join(t.name, "population"), os.path.join(t.name, "population_dong")
        os.makedirs(self.src)
        self.dongs = {"4119200000": [raw("4119251000", "부천시 원미구", "심곡1동", 5), raw("4119268000", "부천시 원미구", "상1동", 9)],
                      "4119400000": [raw("4119459000", "부천시 소사구", "송내1동", 3)],
                      "3611000000": [raw("3611025000", "", "조치원읍", 7), raw("3611055600", "", "반곡동", 0)],
                      "1230000000": [raw(f"12300{i:03d}00", "북구", f"가{i}동", i) for i in range(500, 620)]}   # 한 쪽(100줄)을 넘김
        self.asked = []
        self.patch(P, "get", self.fake); self.patch(P.time, "sleep", lambda *a: None)
        env = mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": "SECRETKEY"}); env.start(); self.addCleanup(env.stop)
        self.sigungu()

    def patch(self, o, k, v):
        old = getattr(o, k); setattr(o, k, v); self.addCleanup(setattr, o, k, old)

    def sigungu(self, name="by_sigungu.csv", ym="202610"):
        import csv
        d = self.dongs
        rows = [total("4119000000", "경기도", "부천시", d["4119200000"] + d["4119400000"]), total("4119200000", "경기도", "부천시 원미구", d["4119200000"]), total("4119400000", "경기도", "부천시 소사구", d["4119400000"]),
                total("3611000000", "세종특별자치시", "", d["3611000000"]), total("1230000000", "전남광주통합특별시", "북구", d["1230000000"])]
        with open(os.path.join(self.src, name), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
        with open(os.path.join(self.src, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"기준연월": ym}, f)

    def fake(self, q, timeout=90, tries=5):
        self.asked.append((q["admmCd"], q["lv"], q["srchFrYm"]))
        self.assertLessEqual(int(q["numOfRows"]), 100)
        n, page = int(q["numOfRows"]), int(q["pageNo"])
        got = self.dongs.get(q["admmCd"], [])
        if isinstance(got, Exception):
            raise got
        if not got:
            return {"Response": {"head": {"resultCode": "3", "resultMsg": "NODATA"}, "items": None}}
        return {"Response": {"head": {"resultCode": "0", "resultMsg": "NORMAL SERVICE", "totalCount": str(len(got))}, "items": {"item": got[(page - 1) * n:page * n]}}}

    def go(self, **k):
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            ok = P.run_dong(root=self.root, src=self.src, today="2026-12-26", **k)
        with open(os.path.join(self.root, "meta.json"), encoding="utf-8") as f:
            return ok, json.load(f)

    def table(self, name="by_dong.csv"):
        import csv
        with open(os.path.join(self.root, name), encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_all_match(self):
        ok, m = self.go()
        rows = self.table()
        self.assertTrue(ok)
        self.assertEqual((m["상태"], m["건수"], m["기준연월"], len(rows)), ("성공", 125, "202610", 125))
        self.assertNotIn("4119000000", {c for c, _, _ in self.asked})   # 일반구가 있는 시는 구로만 묻는다
        self.assertEqual({lv for _, lv, _ in self.asked}, {"3"})
        self.assertEqual(list(rows[0]), P.DONG_COLS)
        a = next(r for r in rows if r["읍면동"] == "상1동")
        self.assertEqual((a["시군구"], a["행정기관코드"], a["총인구"], a["남"], a["여"], a["0~9세"], a["100세 이상"]), ("부천시 원미구", "4119268000", "209", "99", "110", "19", "19"))
        self.assertEqual(next(r for r in rows if r["읍면동"] == "조치원읍")["시군구"], "세종특별자치시")
        self.assertEqual(m["맞대 보기"]["읍면동 총인구 합"], m["맞대 보기"]["시군구 총인구 합"])
        n = len(self.asked)
        self.assertTrue(self.go()[0])                                  # 같은 달은 다시 묻지 않는다
        self.assertEqual(len(self.asked), n)

    def test_sejong_by_sido_code(self):
        self.dongs["3600000000"] = self.dongs.pop("3611000000")
        self.assertTrue(self.go()[0])

    def test_error_keeps_going_and_old_table(self):
        """망 오류가 한 곳 나도 나머지는 끝까지 묻고, 앞선 표를 그대로 둔다."""
        self.assertTrue(self.go()[0])
        with open(os.path.join(self.root, "by_dong.csv"), "rb") as f:
            old = f.read()
        self.dongs["4119200000"] = RuntimeError("끊김 serviceKey=SECRETKEY")
        self.asked.clear()
        ok, m = self.go(force=True)
        self.assertFalse(ok)
        self.assertEqual({c for c, _, _ in self.asked}, {"4119200000", "4119400000", "3611000000", "1230000000"})
        with open(os.path.join(self.root, "by_dong.csv"), "rb") as f:
            self.assertEqual(f.read(), old)
        self.assertEqual((m["상태"], m["건수"], m["마지막 시도"]["못 맞춘 수"], m["마지막 시도"]["맞은 시군구"]), ("성공", 125, 1, 3))
        self.assertIn("부천시 원미구(4119200000)", m["마지막 시도"]["까닭"][0])
        self.assertNotIn("SECRETKEY", json.dumps(m, ensure_ascii=False))

    def test_never_partial(self):
        """줄이 빠지거나, 읍면동이 아닌 줄이 오거나, 값이 다르면 첫 실행이라도 표를 만들지 않는다."""
        good = self.dongs["4119200000"]
        for bad, why in ((good[:1], "합이 시군구 값과 다름"), ([], "NODATA"), ([total("4119200000", "경기도", "부천시 원미구", good)], "읍면동 코드가 아님"),
                         ([{**good[0], "tong": "1"}, good[1]], "읍면동 줄이 아님"), ([{**good[0], "admmCd": "4119451000"}, good[1]], "읍면동 코드가 아님"), ([good[0], good[0], good[1]], "두 번"),
                         ([{**good[0], "statsYm": "202609"}, good[1]], "다른 연월"), ([{**good[0], "male10AgeNmprCnt": ""}, good[1]], "비었거나"), ([{**good[0], "sggNm": "부천시 오정구"}, good[1]], "다른 시군구"),
                         ([{**good[0], "male10AgeNmprCnt": "6", "male20AgeNmprCnt": "4"}, good[1]], "male10AgeNmprCnt 합이")):
            self.dongs["4119200000"] = bad
            ok, m = self.go()
            self.assertEqual((ok, m["상태"], m["건수"], os.path.exists(os.path.join(self.root, "by_dong.csv"))), (False, "대기", 0, False), why)
            self.assertIn(why, m["마지막 시도"]["까닭"][0])

    def test_second_try(self):
        good, n = self.dongs["4119400000"], []
        def once(q, timeout=90, tries=5):
            if q["admmCd"] == "4119400000" and not n:
                n.append(1)
                raise RuntimeError("한 번 끊김")
            return self.fake(q)
        P.get = once
        self.assertTrue(self.go()[0])
        self.assertTrue(good and n)

    def test_resume(self):
        """다 못 받은 날의 맞은 시군구는 다음 실행이 이어받고, 다 맞으면 이어받기 파일을 지운다."""
        good, part = self.dongs["4119200000"], os.path.join(self.root, "part.json")
        self.dongs["4119200000"] = RuntimeError("timed out")
        ok, m = self.go()
        self.assertFalse(ok)
        self.assertIn("timed out", m["마지막 시도"]["까닭"][0])
        self.assertTrue(os.path.exists(part))
        self.assertFalse(os.path.exists(os.path.join(self.root, "by_dong.csv")))
        self.dongs["4119200000"] = good
        self.asked.clear()
        self.assertTrue(self.go()[0])
        self.assertEqual({c for c, _, _ in self.asked}, {"4119200000"})
        self.assertEqual((len(self.table()), os.path.exists(part)), (125, False))

    def test_resume_drops_changed(self):
        self.dongs["4119200000"], good = RuntimeError("timed out"), self.dongs["4119200000"]
        self.go()
        self.dongs["4119200000"] = good
        self.dongs["4119400000"] = [raw("4119459000", "부천시 소사구", "송내1동", 4)]   # 시군구 값이 새로 나옴
        self.sigungu(); self.asked.clear()
        self.assertTrue(self.go()[0])
        self.assertEqual({c for c, _, _ in self.asked}, {"4119200000", "4119400000"})

    def test_dead_source_stops(self):
        self.patch(P, "DEAD", 2)
        for c in self.dongs:
            self.dongs[c] = RuntimeError("timed out")
        ok, m = self.go(workers=1)
        self.assertEqual((ok, len(self.asked), m["마지막 시도"]["맞은 시군구"]), (False, 2, 0))
        self.assertIn("timed out", m["마지막 시도"]["까닭"][0])

    def test_no_key_no_time_no_month(self):
        self.assertIn("시간 예산", self.go(minutes=-1)[1]["마지막 시도"]["까닭"][0])
        self.sigungu(ym="202611")                                       # meta 와 표의 달이 어긋남
        self.assertIn("연월이 다름", self.go()[1]["마지막 시도"]["까닭"][0])
        self.assertFalse(self.asked)
        os.environ["DATA_GO_KR_KEY"] = ""
        self.assertIn("인증키 없음", self.go()[1]["마지막 시도"]["까닭"][0])

    def test_past_month_apart(self):
        self.go()
        for rows in self.dongs.values():
            for r in rows:
                r["statsYm"] = "202212"
        self.sigungu("by_sigungu_202212.csv", ym="202610")
        self.assertTrue(self.go(ym="202212")[0])
        self.assertEqual((len(self.table("by_dong_202212.csv")), len(self.table())), (125, 125))
        self.assertEqual(self.go()[1]["기준연월"], "202610")

    def test_names(self):
        for n in ("종로1.2.3.4가동", "상일제1동", "금호2.3가동", "장단출장소", "근북면", "제기동"):
            self.assertTrue(P.DONG_NAME.fullmatch(n), n)
        for n in ("", "부천시", "원미구", "합계", "1통"):
            self.assertFalse(P.DONG_NAME.fullmatch(n), n)


class TestDongPublished(unittest.TestCase):
    def test_table(self):
        import csv
        m = P.read_json(os.path.join(P.DONG_ROOT, "meta.json"))
        self.assertIn(m["상태"], ("성공", "대기"))
        p = os.path.join(P.DONG_ROOT, "by_dong.csv")
        self.assertEqual(os.path.exists(p), m["상태"] == "성공")
        if m["상태"] == "성공":
            with open(p, encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual((list(rows[0]), len(rows)), (P.DONG_COLS, m["건수"]))
            self.assertEqual(sum(int(r["총인구"]) for r in rows), m["맞대 보기"]["시군구 총인구 합"])
            self.assertTrue(all(int(r["총인구"]) == sum(int(r[a]) for a in P.AGES.values()) == int(r["남"]) + int(r["여"]) for r in rows))


if __name__ == "__main__":
    unittest.main()
