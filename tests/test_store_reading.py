"""상가 정보에서 서점·독서실·학원 수만 세기(store_reading). 값은 모두 지어낸 것."""
import csv, gzip, io, json, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import store_reading as S
import unify as U

COLS = ["상가업소번호", "상호명", "지점명", "상권업종대분류코드", "상권업종대분류명", "상권업종중분류코드", "상권업종중분류명", "상권업종소분류코드", "상권업종소분류명",
        "시도코드", "시도명", "시군구코드", "시군구명", "행정동코드", "행정동명", "도로명주소", "경도", "위도"]
POP = ["서울특별시,종로구,1111000000", "경기도,부천시,4119000000", "경기도,부천시 원미구,4119200000", "경기도,부천시 소사구,4119400000",
       "인천광역시,제물포구,2812500000", "전남광주통합특별시,동구,1221000000", "전남광주통합특별시,순천시,1215000000", "세종특별자치시,세종특별자치시,3611000000"]
BOOK, STUDY, EXAM, REST = ("G21301", "서점"), ("R10202", "독서실/스터디 카페"), ("P10501", "입시·교과학원"), ("I20101", "가짜 음식점")
quiet = lambda *a: None  # noqa: E731


def raw(*p):
    with open(os.path.join(*p), "rb") as f:
        return f.read()


class Shops:
    n = 0

    def row(self, kind, sido, sgg, dong, dcode="11110530", no=None):
        Shops.n += 1
        return [no or f"MA{Shops.n:08d}", f"비밀가게{Shops.n}", "", "", "", "", "", kind[0], kind[1], "", sido, "", sgg, dcode, dong, f"비밀로 {Shops.n}", "126.9876543", "37.1234567"]


def table(rows, enc="utf-8-sig", cols=COLS):
    b = io.StringIO()
    csv.writer(b).writerows([cols] + rows)
    return b.getvalue().encode(enc)


def bundle(sheets, ym="202609", more=None):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sheets.items():
            z.writestr(f"상가(상권)정보_{name}_{ym}.csv", data)
        for name, data in (more or {}).items():
            z.writestr(name, data)
    return b.getvalue()


def base(books=4):
    r = Shops().row
    return {"서울": [r(BOOK, "서울특별시", "종로구", "가상동") for _ in range(books)] + [r(REST, "서울특별시", "종로구", "빈책동", "11110999")],
            "경기": [r(BOOK, "경기도", "부천시 원미구", "나무동", "41192001"), r(STUDY, "경기도", "부천시 소사구", "바위동", "41194001"), r(EXAM, "경기도", "부천시 소사구", "바위동", "41194001"),
                    r(("P10611", "미술학원"), "경기도", "부천시 소사구", "바위동", "41194001"), r(("P10502", "입시·교과학원(인적용역)"), "경기도", "부천시 소사구", "바위동", "41194001"),
                    r(("P10603", "요가/필라테스 학원"), "경기도", "부천시 소사구", "바위동", "41194001")],
            "인천": [r(BOOK, "인천광역시", "제물포구", "바다동", "28125001")],
            "전남광주": [r(STUDY, "전남광주통합특별시", "동구", "들판동", "12210001"), r(EXAM, "전남광주통합특별시", "순천시", "갈대동", "12150001")],
            "세종": [r(EXAM, "세종특별자치시", "세종특별자치시", "호수동", "36110001")]}


def zipped(d, enc="utf-8-sig", **k):
    return bundle({n: table(v, enc) for n, v in d.items()}, **k)


class Net:
    """가짜 포털: 화면·내려받기 정보·파일."""
    def __init__(self, blob, day="2026-10-30", lic="이용허락범위 제한 없음", down=0, page_down=0):
        self.blob, self.day, self.lic, self.down, self.page_down, self.opened = blob, day, lic, down, page_down, 0

    def get(self, url, timeout=0):
        if self.page_down > 0:
            self.page_down -= 1
            raise OSError("끊김")
        return (f"<table><tr><th>이용허락범위</th><td>{self.lic}</td></tr><tr><th>수정일</th><td>{self.day}</td></tr></table>"
                "<button onclick=\"fileDetailObj.fn_fileDataDown('15083033', 'uddi:x', '','1', '1')\">").encode()

    def post(self, url, data, timeout=0):
        return json.dumps({"status": True, "atchFileId": "FILE_9", "fileDetailSn": "1"}).encode()

    def open(self, url, timeout=0):
        self.opened += 1
        if self.down > 0:
            self.down -= 1
            raise OSError("파일 끊김")
        return io.BytesIO(self.blob)


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        os.makedirs(os.path.join(self.root, "data", "population"))
        with open(os.path.join(self.root, "data", "population", "by_sigungu.csv"), "w", encoding="utf-8-sig") as f:
            f.write("시도,시군구,행정기관코드\n" + "\n".join(POP) + "\n")

    def go(self, net, today="2026-12-23", **k):
        return S.run(self.root, get=net.get, post=net.post, opener=net.open, today=today, log=quiet, sleep=quiet, **k)

    def rd(self, name):
        p = os.path.join(self.root, S.OUT, name)
        op = gzip.open(p, "rt", encoding="utf-8-sig") if name.endswith(".gz") else open(p, encoding="utf-8-sig")
        with op as f:
            return list(csv.DictReader(f))


class TRun(Case):
    def test_counts_only(self):
        m = self.go(Net(zipped(base())))
        self.assertEqual((m["상태"], m["기준일"], m["건수"], m["원천 수정일"]), ("성공", "2026-09-30", 12, "2026-10-30"))
        self.assertEqual(m["업종별 수"]["서점"], 6)
        lst = self.rd("list.csv")
        self.assertEqual(list(lst[0]), ["시도", "시군구", "시군구코드", "행정동", "행정동코드", "업종", "수", "기준일"])
        one = {(r["시군구"], r["행정동"], r["업종"]): r for r in lst}
        self.assertEqual((one[("종로구", "가상동", "서점")]["수"], one[("부천시 원미구", "나무동", "서점")]["시군구코드"]), ("4", "41192"))
        self.assertEqual(one[("종로구", "빈책동", "서점")]["수"], "0")          # 다른 상가만 있는 동은 0 으로 보임
        by = self.rd("by_sigungu.csv")
        self.assertEqual(list(by[0]), ["시도", "시군구", "항목", "값", "기준일"])
        v = {(r["시군구"], r["항목"]): r["값"] for r in by}
        self.assertEqual((v[("부천시", "서점 수")], v[("부천시", "독서실·스터디카페 수")], v[("부천시", S.SUM)]), ("1", "1", "2"))   # 구는 시로 더함
        self.assertEqual(v[("순천시", "서점 수")], "0")
        self.assertEqual(len(v), len(by))                                      # 시군구 × 항목은 한 줄씩

    def test_nothing_that_points_to_a_shop(self):
        self.go(Net(zipped(base())))
        d = os.path.join(self.root, S.OUT)
        text = ""
        for n in os.listdir(d):
            b = raw(d, n)
            text += (gzip.decompress(b) if n.endswith(".gz") else b).decode("utf-8")
        for w in ("비밀가게", "비밀로", "126.98", "37.12", "MA0"):
            self.assertNotIn(w, text)
        self.assertEqual(sorted(os.listdir(d)), ["by_sigungu.csv", "history.csv", "history_202609.csv.gz", "list.csv", "meta.json"])

    def test_classes_are_recorded(self):
        m = self.go(Net(zipped(base())))
        self.assertIn({"소분류코드": "R10202", "소분류명": "독서실/스터디 카페", "센 업종": "독서실·스터디카페", "수": 2}, m["분류 목록"])
        self.assertEqual({r["소분류명"]: r["수"] for r in m["비슷하지만 안 센 분류"]}, {"입시·교과학원(인적용역)": 1, "요가/필라테스 학원": 1})

    def test_same_date_skips_download(self):
        self.go(Net(zipped(base())))
        n = Net(b"")
        m = self.go(n, today="2027-01-23")
        self.assertEqual((n.opened, m["상태"], m["마지막 확인"], m["수집일"]), (0, "성공", "2027-01-23", "2026-12-23"))

    def test_new_quarter_keeps_history(self):
        self.go(Net(zipped(base())))
        old = raw(self.root, S.OUT, "history_202609.csv.gz")
        m = self.go(Net(zipped(base(books=6), ym="202612"), day="2027-01-29"), today="2027-02-23")
        self.assertEqual((m["기준일"], m["건수"], m["앞 판과 견줌"]["서점"]), ("2026-12-31", 14, 2))
        h = [(r["기준일"], r["값"]) for r in self.rd("history.csv") if (r["시군구"], r["항목"]) == ("종로구", "서점 수")]
        self.assertEqual(h, [("2026-09-30", "4"), ("2026-12-31", "6")])
        self.assertEqual(raw(self.root, S.OUT, "history_202609.csv.gz"), old)
        self.assertEqual({r["기준일"] for r in self.rd("list.csv")}, {"2026-12-31"})
        self.go(Net(zipped(base(books=5), ym="202612"), day="2027-02-26"), today="2027-03-23")   # 같은 분기를 고쳐 내면 그 분기만 바꿈
        h = [(r["기준일"], r["값"]) for r in self.rd("history.csv") if (r["시군구"], r["항목"]) == ("종로구", "서점 수")]
        self.assertEqual(h, [("2026-09-30", "4"), ("2026-12-31", "5")])


class TBroken(Case):
    def same(self, net, word, **k):
        """앞 자료는 한 글자도 안 바뀌고 상태에만 까닭이 남는다."""
        d = os.path.join(self.root, S.OUT)
        before = {n: raw(d, n) for n in os.listdir(d) if n != "meta.json"}
        m = self.go(net, today="2027-02-23", **k)
        self.assertTrue(m["상태"].startswith("앞 판 그대로"), m["상태"])
        self.assertIn(word, m["이번에 못 쓴 까닭"])
        self.assertEqual((m["기준일"], m["건수"], m["원천 수정일"]), ("2026-09-30", 12, "2026-10-30"))
        self.assertEqual({n: raw(d, n) for n in os.listdir(d) if n != "meta.json"}, before)

    def test_keeps_previous(self):
        self.go(Net(zipped(base())))
        few = base(books=0)
        few = {k: v[-1:] + [Shops().row(REST, v[0][10], v[0][12], "빈동")] for k, v in few.items()}
        few["전남광주"].append(Shops().row(REST, "전남광주통합특별시", "동구", "들판동"))
        self.same(Net(zipped(few, ym="202612"), day="2027-01-29"), "절반 미만")
        gone = {k: v for k, v in base().items() if k != "인천"}
        self.same(Net(zipped(gone, ym="202612"), day="2027-01-29"), "시도 빠짐 인천광역시")
        self.same(Net(zipped(base(), ym="202606"), day="2027-01-29"), "옛 분기")
        self.same(Net(b"", day="2027-01-29", down=99), "받기 실패")
        self.same(Net(b"plain,text\n1,2\n", day="2027-01-29"), "압축 묶음이 아님")
        self.same(Net(b"", page_down=99), "끊김")
        self.same(Net(zipped(base()), day="2027-01-29", lic="출처표시-변경금지 (제3유형)"), "이용조건이 바뀜")
        broken = base()
        blob = bundle({**{n: table(v) for n, v in broken.items() if n != "세종"}, "세종": table([], cols=[c for c in COLS if c != "행정동명"])}, ym="202612")
        self.same(Net(blob, day="2027-01-29"), "칸 없음")
        m = self.go(Net(b""), today="2027-03-23")                               # 다음 달에 원천이 앞 판 그대로면 상태가 돌아온다
        self.assertEqual((m["상태"], "이번에 못 쓴 까닭" in m), ("성공", False))

    def test_accept_takes_a_big_change(self):
        self.go(Net(zipped(base())))
        d = base(books=0)
        d["경기"] = d["경기"][:3]
        d["전남광주"][0] = Shops().row(REST, "전남광주통합특별시", "동구", "들판동")
        d["세종"] = [Shops().row(REST, "세종특별자치시", "세종특별자치시", "호수동")]
        net = lambda: Net(zipped(d, ym="202612"), day="2027-01-29")  # noqa: E731
        self.assertEqual(self.go(net())["건수"], 12)
        self.assertEqual(self.go(net(), accept=True)["건수"], 5)

    def test_first_run(self):
        m = self.go(Net(b"", down=99))
        self.assertEqual((m["상태"], os.listdir(os.path.join(self.root, S.OUT))), ("실패", ["meta.json"]))
        m = self.go(Net(zipped({k: v for k, v in base().items() if k != "세종"})))   # 처음부터 덜 온 자료는 '일부', 지난 분기 표에는 안 넣음
        self.assertEqual((m["상태"], m["빠진 시도"]), ("일부", ["세종특별자치시"]))
        self.assertFalse(os.path.exists(os.path.join(self.root, S.OUT, "history.csv")))
        self.assertEqual(self.go(Net(zipped(base())))["상태"], "성공")             # 수정일이 같아도 덜 온 판이면 다시 받는다

    def test_retries_after_disconnect(self):
        self.assertEqual(self.go(Net(zipped(base()), down=2, page_down=2))["상태"], "성공")

    def test_cut_download_is_noticed(self):
        class R(io.BytesIO):
            headers = {"Content-Length": "10"}
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(OSError):
                S.disk_get(t, lambda u, timeout=0: R(b"123"))("u")


class TParts(Case):
    def places(self):
        return S.Places(U.build_codes(self.root))

    def test_encoding_side_files_and_duplicates(self):
        d = base()
        d["서울"].append(list(d["서울"][0]))                                      # 같은 상가업소번호는 한 번만
        blob = bundle({"서울": table(d["서울"], "cp949")}, more={"상가(상권)정보 안내.txt": "이용 안내".encode("cp949"), "안내.xlsx": b"broken"})
        ym, c, errors = S.count(io.BytesIO(blob), self.places(), quiet)
        self.assertEqual((ym, errors, c["겹친 줄"], sum(c["수"].values())), ("202609", [], 1, 4))
        self.assertEqual(len(c["딸린 파일"]), 1)

    def test_older_quarter_in_same_bundle_is_ignored(self):
        t = table(base()["서울"])
        with io.BytesIO() as b:
            with zipfile.ZipFile(b, "w") as z:
                z.writestr("정보_서울_202606.csv", t)
                z.writestr("정보_서울_202609.csv", t)
            ym, c, _ = S.count(io.BytesIO(b.getvalue()), self.places(), quiet)
        self.assertEqual((ym, sum(c["수"].values())), ("202609", 4))

    def test_kinds(self):
        self.assertEqual(S.kind_of("X1", "독서실/스터디카페"), "독서실·스터디카페")   # 띄어쓰기·코드가 달라도 이름으로
        self.assertEqual(S.kind_of("R10202", "스터디 카페"), "독서실·스터디카페")     # 이름이 조금 바뀌어도 코드로
        self.assertEqual(S.kind_of("G21301", "꽃집"), "")                            # 코드만 같고 뜻이 다르면 안 셈
        self.assertEqual(S.kind_of("P10616", "외국어학원(인적용역)"), "")
        self.assertEqual(S.kind_of("G10720", "서적, 잡지 및 기타 인쇄물 도매업"), "")

    def test_old_region_names(self):
        p = self.places()
        self.assertEqual(p.norm("광주광역시", "동구"), ("전남광주통합특별시", "동구", "동구", "12210"))
        self.assertEqual(p.norm("전라남도", "순천시")[3], "12150")
        self.assertEqual(p.norm("인천광역시", "중구"), ("인천광역시", "제물포구", "제물포구", "28125"))
        self.assertEqual(p.norm("경기도", "부천시  원미구"), ("경기도", "부천시 원미구", "부천시", "41192"))
        self.assertEqual(p.norm("세종특별자치시", "")[2], "세종특별자치시")

    def test_dates(self):
        self.assertEqual([S.month_end(x) for x in ("202609", "202612", "202802")], ["2026-09-30", "2026-12-31", "2028-02-29"])
        self.assertEqual(S.month_of("소상공인시장진흥공단_상가(상권)정보_서울_20260930"), "202609")

    def test_registered(self):
        r = U.load_refresh()
        grade, nxt, wf = U.refresh_of("gov-lib-data", "data/store_reading", r, __import__("datetime").datetime(2026, 12, 23, tzinfo=__import__("datetime").timezone.utc))
        self.assertEqual((grade, wf), ("매월", "area-stats"))
        with open(os.path.join(U.WF_DIR, "area-stats.yml"), encoding="utf-8") as f:
            y = f.read()
        self.assertIn("collectors/store_reading.py", y)
        self.assertIn("git add -A data/store_reading", y)

    def test_unify_reads_it(self):
        self.go(Net(zipped(base())))
        U.run(self.root, today="2026-12-23", log=quiet)
        with open(os.path.join(self.root, "data", "unified", "by_sigungu.csv"), encoding="utf-8-sig") as f:
            rows = [r for r in csv.DictReader(f) if r["자료id"] == "store_reading"]
        self.assertEqual(len(rows), 6 * 10)
        self.assertTrue(all(r["시군구코드"] and r["기준일"] == "2026-09-30" and "제한 없음" in r["이용조건"] for r in rows))
        ix = next(r for r in json.load(open(os.path.join(self.root, "catalog", "all_index.json"), encoding="utf-8"))["자료"] if r["폴더"] == "data/store_reading")
        self.assertEqual((ix["공간 단위"], ix["건수"], ix["상태"]), ("읍면동", 12, "성공"))
        self.assertIn("출판·서점", ix["분야"])


if __name__ == "__main__":
    unittest.main()
