import datetime as dt, hashlib, json, os, re, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import gg_moving as M  # noqa: E402

KEY = "SECRETKEY99"
CONF = M.load(M.CAT)
RES = {t["이름"]: t["res"] for t in CONF["표"]}
MONTHS = [f"{y}{m:02d}" for y in (2024, 2025) for m in range(1, 13)][:18]   # 2024-01 ~ 2025-06
DONG = {"4119267000": "상동", "4111156000": "파장동"}
TZ = {"TZ01": 10, "TZ02": 30, "TZ03": 60}


def data():
    d = {k: [] for k in RES}
    for i, ym in enumerate(MONTHS):
        for a, nm in DONG.items():
            for q, v in TZ.items():
                d["행정동 시간대"].append({"STD_YM": ym, "TMZON_CD": q, "ADSTRD_CD": a, "ADSTRD_NM": nm, "DYNMC_POPLTN_CNT": v * (i + 1), "DYNMC_POPLTN_CNT_RATE": float(v), "BFYM_INCNDECR_VAL": 0E-20})
            for n, w in enumerate(M.DAYS + ["TOT"]):
                d["행정동 요일"].append({"STD_YM": ym, "ADMDONG_CD": a, "WDAY_CD": w, "DYNMC_POPLTN_CNT": 100.0 if n < 5 else (50 if n < 7 else 600 / 7), "DYNMC_POPLTN_CNT_RATE": 100})
        for g in ("41192", "41111"):
            for q, v in TZ.items():
                d["시군구 시간대"].append({"STD_YM": ym, "SIGNGU_CD": g, "TMZON_CD": q, "DYNMC_POPLTN_CNT": v, "DYNMC_POPLTN_CNT_RATE": v})
            for q, v in {"TOT": 100, "M": 40, "F": 60, "M10": 40, "F60O": 60}.items():
                d["시군구 성·나이"].append({"STD_YM": ym, "SIGNGU_CD": g, "SEX_AGE_CD": q, "DYNMC_POPLTN_CNT": v, "DYNMC_POPLTN_CNT_RATE": v})
    vals = next(t for t in CONF["표"] if t["이름"] == "부천 시간별")["값"]
    for day in range(1, 32):
        for h in range(24):
            for f in ("내국인", "외국인"):
                d["부천 시간별"].append({"CTY_CD": "41190", "CTY_NM": "부천시", "TIME_CD": str(h), "FORN_GB": f, "ETL_YMD": f"202312{day:02d}", **{c: (day if f == "내국인" else 0) for c in vals}})
    return d


class Api:
    """가짜 원천. 부른 주소를 센다."""
    def __init__(self, d):
        self.d, self.calls, self.hook = d, [], None

    def __call__(self, url):
        assert f"KEY={KEY}" in url
        res = re.search(r"kr/(\w+)\?", url).group(1)
        p, n = int(re.search(r"pIndex=(\d+)", url).group(1)), int(re.search(r"pSize=(\d+)", url).group(1))
        self.calls.append((res, p, n))
        rows = self.d[{v: k for k, v in RES.items()}[res]]
        if self.hook:
            r = self.hook(res, p, n, rows)
            if r is not None:
                return r
        return body(res, len(rows), rows[(p - 1) * n:p * n])


def body(res, total, rows):
    return json.dumps({res: [{"head": [{"list_total_count": total}, {"RESULT": {"CODE": "INFO-000", "MESSAGE": "정상 처리되었습니다."}}, {"api_version": "1.0"}]}, {"row": rows}]}, ensure_ascii=False)


class TMoving(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out, self.work = os.path.join(self.tmp.name, "out"), os.path.join(self.tmp.name, "work")
        os.environ["GG_KEY"] = KEY
        self.addCleanup(os.environ.pop, "GG_KEY", None)
        self.page, M.PAGE = M.PAGE, 50   # 작은 자료로 여러 쪽을 시험
        self.addCleanup(setattr, M, "PAGE", self.page)
        self.logs = []

    def go(self, api, day=26, **kw):
        return M.run(self.work, get=api, out=self.out, today=dt.date(2026, 12, day), sleep=lambda s: None, log=self.logs.append, **kw)

    def rows(self, f):
        return M.rows_of(os.path.join(self.out, f))

    def raw(self, f):
        with open(os.path.join(self.out, f), "rb") as fh:
            return fh.read()

    def meta(self):
        return M.load(os.path.join(self.out, "meta.json"))

    def test_all_tables(self):
        api = Api(data())
        r = self.go(api, only=list(RES))
        self.assertEqual({x["상태"] for x in r.values()}, {"성공"}, r)
        s = next(x for x in self.rows("dong_time.csv") if x["행정동"] == "상동")
        self.assertEqual((s["시군구"], s["달 수"], s["몫 TZ01(%)"], s["몫 TZ03(%)"], s["가장 많은 시간대"]), ("부천시 원미구", "12", "10", "60", "TZ03"))
        self.assertEqual(s["유동인구수 합(최근 12달 평균, 단위 미확인)"], "1250")   # 100 × (7..18 의 평균 12.5)
        w = next(x for x in self.rows("dong_weekday.csv") if x["행정동코드"] == "4119267000")
        self.assertEqual((w["행정동"], w["월"], w["일"], w["토일÷평일(%)"]), ("상동", "100", "50", "50"))
        self.assertEqual([len(self.rows(f)) for f in ("bucheon_dong_time_month.csv", "bucheon_dong_weekday_month.csv", "dong_year.csv")], [18, 18, 4])
        a = {x["성연령코드"]: x for x in self.rows("sgg_age.csv") if x["시군구코드"] == "41192"}
        self.assertEqual((a["M10"]["뜻"], a["F60O"]["뜻"], a["F60O"]["몫(%)"], a["TOT"]["뜻"]), ("남 10대", "여 60살 이상", "60", "모두"))
        h = self.rows("bucheon_hour.csv")
        self.assertEqual(len(h), 3 * 24 * 3)
        n = {x["요일"]: int(x["날 수"]) for x in h}
        self.assertEqual(n, {"평일": 20, "토요일": 5, "일요일·공휴일": 6})   # 2023-12: 일요일 5 + 성탄절(월)
        self.assertEqual(next(x["모두(0~69살)"] for x in h if x["요일"] == "토요일" and x["내외국인"] == "모두"), str(26 * 16))   # (2+9+16+23+30)/5=16
        m = self.meta()
        self.assertEqual((m["상태"], m["기준일"], m["못 받은 표"]), ("성공", "2025-06", []))
        self.assertEqual(m["표"]["행정동 시간대"]["원천 비율과 맞대 봄"], "108칸 가운데 0칸이 0.5%p 넘게 다름")
        self.assertIn("0/36", m["표"]["행정동 요일"]["원천 TOT 과 맞대 봄"])
        for t in m["표"].values():
            for f, x in t["파일"].items():
                raw = self.raw(f)
                self.assertEqual((x["sha256"], x["줄"]), (hashlib.sha256(raw).hexdigest(), len(self.rows(f))))
        for root, _, fs in os.walk(self.tmp.name):
            for f in fs:
                self.assertNotIn(KEY.encode(), self.raw(os.path.join(root, f)))
        # 원천 줄 수가 그대로면 표마다 한 번만 묻는다
        api.calls.clear()
        r = self.go(api, 27, only=list(RES))
        self.assertEqual({x["상태"] for x in r.values()}, {"그대로"})
        self.assertEqual([c[1:] for c in api.calls], [(1, 1)] * 5)

    def test_resume_and_keep_good_table(self):
        d = data()
        api = Api(d)
        t = [0.0]
        api.hook = lambda *a: t.__setitem__(0, t[0] + 60)   # 한 번 묻는 데 1분
        only = ["행정동 요일"]                              # 288줄 = 6쪽
        r = self.go(api, only=only, budget_min=3.5, clock=lambda: t[0])
        self.assertIn("6쪽 가운데 3쪽 받음", r["행정동 요일"]["비고"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "dong_weekday.csv")))   # 덜 받은 것으로 표를 만들지 않는다
        self.assertFalse(os.path.exists(os.path.join(self.out, "meta.json")))
        api.hook = None
        api.calls.clear()
        self.assertEqual(self.go(api, only=only)["행정동 요일"]["상태"], "성공")
        self.assertEqual([c[1] for c in api.calls], [1, 4, 5, 6])   # 전체 묻기 + 남은 쪽만
        good = self.raw("dong_weekday.csv")
        # 원천이 늘었는데 받다가 끊기면 앞 표가 그대로
        d["행정동 요일"].append({**d["행정동 요일"][0], "STD_YM": "202507"})

        def down(res, p, n, rows):
            if n > 1:
                raise TimeoutError(f"timed out {KEY}")
        api.hook = down
        r = self.go(api, only=only)
        self.assertEqual(r["행정동 요일"]["상태"], "못 받음(앞 표 유지)")
        self.assertIn("TimeoutError", r["행정동 요일"]["비고"])
        self.assertNotIn(KEY, json.dumps(r) + "".join(self.logs))
        self.assertEqual(self.raw("dong_weekday.csv"), good)
        self.assertEqual(self.meta()["상태"], "일부")

    def test_big_page_fails_then_split(self):
        api = Api(data())

        def hook(res, p, n, rows):
            if n == 50:
                return json.dumps({"RESULT": {"CODE": "ERROR-500", "MESSAGE": "서버 오류입니다."}}, ensure_ascii=False)
        api.hook = hook
        r = self.go(api, only=["행정동 시간대"])
        self.assertEqual(r["행정동 시간대"]["상태"], "성공", r)
        self.assertEqual(sum(c[2] == 50 for c in api.calls), 3 * 2)   # 세 쪽 × 두 번. 그 뒤로는 나눠서만
        self.assertEqual(next(x["몫 TZ02(%)"] for x in self.rows("dong_time.csv")), "30")

    def test_key_error_stops_everything(self):
        api = Api(data())
        api.hook = lambda *a: json.dumps({"RESULT": {"CODE": "ERROR-290", "MESSAGE": "인증키가 유효하지 않습니다."}}, ensure_ascii=False)
        r = self.go(api)
        self.assertEqual(len(api.calls), 1)
        self.assertTrue(all("인증키가 유효하지 않습니다" in x["비고"] for x in r.values()))
        self.assertTrue(os.path.exists(os.path.join(self.out, "_last_run.json")))

    def test_one_table_down_others_go_on(self):
        api = Api(data())

        def hook(res, *a):
            if res == RES["시군구 시간대"]:
                raise OSError("Connection reset")
        api.hook = hook
        r = self.go(api)
        self.assertEqual([k for k, v in r.items() if v["상태"] != "성공"], ["시군구 시간대"])
        m = self.meta()
        self.assertEqual((m["상태"], m["못 받은 표"]), ("일부", ["시군구 시간대"]))

    def test_unstable_order_and_total_change(self):
        only = ["행정동 요일"]
        api = Api(data())
        seen = [0]

        def swap(res, p, n, rows):   # 둘째 쪽이 첫째 쪽을 되풀이하고, 두 번째 받을 때는 다섯째 쪽이 그렇다
            if n == 50:
                seen[0] += 1
                bad = 2 if seen[0] <= 6 else 5
                if p == bad:
                    return body(res, len(rows), rows[:50])
        api.hook = swap
        r = self.go(api, only=only)
        self.assertEqual(r["행정동 요일"]["상태"], "성공", r)   # 두 번 받은 것을 합치면 빠짐이 없다
        self.assertEqual(self.meta()["표"]["행정동 요일"]["원천에 겹친 줄"], 0)
        api.hook = lambda res, p, n, rows: body(res, len(rows) + 1, rows[(p - 1) * n:p * n]) if p == 3 else None
        r = self.go(api, only=only, force=True)
        self.assertIn("전체 줄 수가 바뀜", r["행정동 요일"]["비고"])
        self.assertFalse(os.path.exists(os.path.join(self.work, RES["행정동 요일"])))   # 섞이지 않게 처음부터

    def test_source_duplicates_and_conflict(self):
        d = data()
        only = ["시군구 시간대"]
        d["시군구 시간대"].append(dict(d["시군구 시간대"][0]))
        r = self.go(Api(d), only=only)
        self.assertEqual(r["시군구 시간대"]["상태"], "성공")
        self.assertEqual(self.meta()["표"]["시군구 시간대"]["원천에 겹친 줄"], 1)
        d["시군구 시간대"].append({**d["시군구 시간대"][0], "DYNMC_POPLTN_CNT": 999})
        self.assertIn("같은 칸에 다른 값", self.go(Api(d), only=only)["시군구 시간대"]["비고"])

    def test_missing_cells_and_changed_columns(self):
        d = data()
        d["행정동 시간대"] = [r for r in d["행정동 시간대"] if not (r["STD_YM"] == "202506" and r["TMZON_CD"] == "TZ02" and r["ADSTRD_NM"] == "상동")]
        r = self.go(Api(d), only=["행정동 시간대"])
        self.assertEqual(r["행정동 시간대"]["상태"], "성공")
        self.assertEqual({x["행정동"]: x["달 수"] for x in self.rows("dong_time.csv")}, {"상동": "11", "파장동": "12"})   # 빠진 달은 0 으로 치지 않는다
        for x in d["행정동 시간대"]:
            x["CNT"] = x.pop("DYNMC_POPLTN_CNT")
        r = self.go(Api(d), only=["행정동 시간대"], force=True)
        self.assertIn("원천 칸이 정의와 다름: KeyError 'DYNMC_POPLTN_CNT'", r["행정동 시간대"]["비고"])
        self.assertEqual(len(self.rows("dong_time.csv")), 2)

    def test_real_sample_rows(self):
        # 2026-12-26 원천 예시 응답에 실제로 온 줄(칸 이름·숫자 꼴)
        t = {x["이름"]: x for x in CONF["표"]}
        raw = '{"STD_YM":"202503","TMZON_CD":"TZ04","ADSTRD_CD":"4111156000","ADSTRD_NM":"파장동","ADSTRD_NM_ENG":"Pajang-dong","DYNMC_POPLTN_CNT":700245.940,"DYNMC_POPLTN_CNT_RATE":9.57,"BFYM_INCNDECR_VAL":23180.39000000000000000000}'
        self.assertEqual(M.compact(json.loads(raw), t["행정동 시간대"]), [["202503", "4111156000", "TZ04"], [700245.94, 9.57], "파장동"])
        raw = '{"STD_YM":"201801","ADMDONG_CD":"4111156000","WDAY_CD":"FRI","DYNMC_POPLTN_CNT":17885.170,"DYNMC_POPLTN_CNT_RATE":100.05,"BFYM_INCNDECR_VAL":0E-20,"BFYY_SMMN_INCNDECR_RATE":null}'
        self.assertEqual(M.compact(json.loads(raw), t["행정동 요일"]), [["201801", "4111156000", "FRI"], [17885.17, 100.05], ""])
        self.assertEqual([M.age_ko(c) for c in ("M50", "M60O", "TOT", "F", "F10", "X1")], ["남 50대", "남 60살 이상", "모두", "여 모두", "여 10대", ""])

    def test_workflow_and_catalog(self):
        with open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "gg.yml"), encoding="utf-8") as f:
            y = f.read()
        self.assertIn("inputs.only != 'moving'", y)
        self.assertIn("collectors/gg_moving.py run", y)
        self.assertIn("move_private.sh data/gg_moving", y)
        self.assertNotIn("git add data/gg_moving\n", y)
        self.assertEqual(sum(t["확인한 줄 수"] for t in CONF["표"]), 1062287)
        self.assertEqual(set(RES), set(M.SHAPE))

    def test_day_with_two_sets_is_dropped(self):
        """한 날짜에 서로 다른 값이 두 벌이면 그 날만 빼고 적는다. 까닭에 원천의 값은 적지 않는다."""
        d, only = data(), ["부천 시간별"]
        for x in d["부천 시간별"]:
            if x["ETL_YMD"] == "20231205":
                x["ETL_YMD"] = "20231206"
        r = self.go(Api(d), only=only)
        self.assertEqual(r["부천 시간별"]["상태"], "성공", r)
        m = self.meta()["표"]["부천 시간별"]
        self.assertEqual((m["값이 두 벌이라 뺀 날"], m["날 수"]), (["20231206"], 29))
        for x in d["부천 시간별"]:
            if x["ETL_YMD"] < "20231215" and int(x["ETL_YMD"]) % 2:
                x["ETL_YMD"] = str(int(x["ETL_YMD"]) + 1)
        r = self.go(Api(d), only=only, force=True)
        self.assertIn("서로 다른 값이 두 벌씩", r["부천 시간별"]["비고"])
        self.assertEqual(self.meta()["표"]["부천 시간별"]["날 수"], 29)   # 앞 표는 그대로

    def test_copied_dong_table_is_refused_and_skipped(self):
        """시군구 값을 동마다 되풀이한 자료는 표로 쓰지 않는다. 받지 않기로 한 표는 이름을 댈 때만 받고, 앞서 만든 파일은 안내 글로 덮는다."""
        d, t = data(), "행정동 시간대"
        for i in range(4):
            d[t] += [{**x, "ADSTRD_CD": f"41192{i}0000", "ADSTRD_NM": f"가{i}동"} for x in d[t] if x["ADSTRD_NM"] == "상동"]
        r = self.go(Api(d), only=[t])
        self.assertIn("모든 동의 값이 똑같음", r[t]["비고"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "dong_time.csv")))
        self.assertEqual(self.go(Api(data()), only=[t])[t]["상태"], "성공")      # 동마다 다르면 쓴다
        api = Api(data())
        r = self.go(api)                                                      # 이름을 대지 않은 실행
        self.assertNotIn(t, r)
        self.assertNotIn(RES[t], {c[0] for c in api.calls})
        m = self.meta()
        self.assertNotIn(t, m["표"])
        self.assertEqual((m["상태"], m["못 받은 표"], list(m["받지 않는 표"])), ("성공", [], [t]))
        self.assertEqual(list(self.rows("dong_time.csv")[0]), ["쓰지 않는 표"])

    def test_tables_stay_private(self):
        """유동인구를 공개 저장소에 둘지는 사용자에게 묻기로 했다(gov-ax-lab H21). 공개 쪽 meta 에는 값이 없고 표는 비공개로 옮긴다."""
        import private_move as PM
        self.go(Api(data()))
        self.assertEqual(self.meta()["표끼리 맞대 봄"], "cross.json(표와 함께 비공개)")
        self.assertTrue(M.load(os.path.join(self.out, "cross.json")))
        root = os.path.join(os.path.dirname(__file__), "..")
        with open(os.path.join(root, "catalog", "private_move.json"), encoding="utf-8") as f:
            c = json.load(f)
        self.assertIn("data/gg_moving", c["더 옮길 자료"])
        with open(os.path.join(root, ".gitignore"), encoding="utf-8") as f:
            g = f.read().split("\n")
        self.assertTrue({"data/gg_moving/*", "!data/gg_moving/meta.json"} <= set(g))
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "gg_moving")); os.makedirs(os.path.join(d, "catalog"))
            with open(os.path.join(d, "catalog", "private_move.json"), "w", encoding="utf-8") as f:
                json.dump(c, f)
            for n in os.listdir(self.out):
                with open(os.path.join(self.out, n), "rb") as a, open(os.path.join(d, "data", "gg_moving", n), "wb") as b:
                    b.write(a.read())
            PM.prune("data/gg_moving", root=d)
            self.assertEqual(sorted(os.listdir(os.path.join(d, "data", "gg_moving"))), ["_last_run.json", "meta.json"])
            self.assertIn("H21", M.load(os.path.join(d, "data", "gg_moving", "meta.json"))["비공개로 옮김"]["까닭"])


if __name__ == "__main__":
    unittest.main()
