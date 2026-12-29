import csv, datetime as dt, json, os, sys, tempfile, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import d4l_region as R

AREAS = {("31", "경기"): [("31050", "부천시"), ("31060", "광명시")]}


def get(u, timeout=60):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
    if "loanItemSrch" in u:
        if q["dtl_region"] == "31060" and q["age"] == "20":
            raise OSError("끊김 KEYX")
        return json.dumps({"response": {"docs": [{"doc": {"ranking": "1", "bookname": "책", "authors": "사람이름", "publisher": "출판", "isbn13": "978", "class_no": "813.6", "loan_count": "50"}}]}})
    return json.dumps({"response": {"results": [{"result": {"readRate": 0.4, "quantity": 7}}]}})


class T(unittest.TestCase):
    def test_budget_fail_resume(self):
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=5, get=get, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((m["기준월"], m["이번 호출"]), ("2026-11", 5))
            m = R.run(out=d, key="KEYX", calls=100, get=get, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((m["조합"], m["받은 조합"], m["실패"]), (20, 19, 1))   # 한 조합 끊겨도 끝까지
            self.assertNotIn("KEYX", json.dumps(m, ensure_ascii=False))
            body = open(os.path.join(d, "loan_top.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("사람이름", body)                                        # 저자 안 남김
            rq = list(csv.DictReader(open(os.path.join(d, "read_qt.csv"), encoding="utf-8-sig")))
            self.assertTrue(any(r["칸"] == "readRate" for r in rq))

    def test_time_budget(self):
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=100, get=get, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0, minutes=0)
            self.assertEqual((m["이번 호출"], m["상태"]), (0, "일부"))   # 시간이 다 되면 받은 데까지 저장하고 끝

    def test_ip_limit_stops(self):
        n = [0]
        def g(u, timeout=60):
            n[0] += 1
            if n[0] > 3:
                return json.dumps({"response": {"error": "1일 500건 이상 요청 시 IP 등록이 필요합니다."}})
            return get(u)
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=100, get=g, area_map=AREAS, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((m["이번 호출"], m["받은 조합"], m["실패"]), (4, 3, 0))   # 한도에 걸리면 그날은 멈추고 실패로 안 침

    def test_areas_retry(self):
        n = [0]
        def site(path, data=None):
            n[0] += 1
            if n[0] == 1:
                raise OSError("timed out")
            if path == "/openDataL":
                return '<input name="_csrf" value="x"><option value="31">경기</option>'
            return json.dumps([{"code": 31050, "areaName": "부천시"}])
        self.assertEqual(R.areas(site, pause=0), {("31", "경기"): [("31050", "부천시")]})   # 한 번 끊겨도 다시

    def test_area_list_falls_back(self):
        def down():
            raise OSError("timed out")
        quiet = lambda *a: None
        with self.assertRaises(OSError):
            R.area_list({}, down, quiet)                                    # 적어 둔 것도 없으면 실패로 드러낸다
        st = {}
        self.assertEqual(R.area_list(st, lambda: AREAS, quiet), (AREAS, []))
        st = json.loads(json.dumps(st))
        self.assertEqual(R.area_list(st, down, quiet), (AREAS, []))         # 통째로 못 받으면 앞 목록
        got, empty = R.area_list(st, lambda: {("31", "경기"): [], ("11", "서울"): []}, quiet)
        self.assertEqual((got[("31", "경기")], empty), (AREAS[("31", "경기")], ["서울"]))   # 한 시도만 비면 그곳만 채우고, 못 채운 곳은 알린다
        gone, _ = R.area_list(st, lambda: {("12", "통합시"): [("12010", "가구")]}, quiet)
        self.assertEqual(list(gone), [("12", "통합시")])                      # 원천에서 사라진 시도는 되살리지 않는다

    def test_missing_area_is_partial_and_list_survives_month(self):
        keep = R.areas
        try:
            with tempfile.TemporaryDirectory() as d:
                ok = lambda u, timeout=60: get(u.replace("dtl_region=31060", "dtl_region=31050"))
                R.areas = lambda: {**AREAS, ("11", "서울"): []}
                m = R.run(out=d, key="KEYX", calls=100, get=ok, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
                self.assertEqual((m["남은 조합"], m["상태"], m["지역 목록을 못 받은 시도"]), (0, "일부", ["서울"]))
                def down():
                    raise OSError("timed out")
                R.areas = down
                m = R.run(out=d, key="KEYX", calls=100, get=ok, today=dt.date(2027, 1, 3), log=lambda *a: None, wait=0)
                self.assertEqual((m["기준월"], m["받은 조합"], m["상태"]), ("2026-12", 20, "성공"))   # 달이 바뀌어도 목록은 남는다
        finally:
            R.areas = keep

    def test_source_down_stops_early(self):
        n = [0]
        def dead(u, timeout=60):
            n[0] += 1
            raise OSError("timed out")
        many = {("31", "경기"): [(str(31000 + i), f"시{i}") for i in range(5)]}
        with tempfile.TemporaryDirectory() as d:
            m = R.run(out=d, key="KEYX", calls=400, get=dead, area_map=many, today=dt.date(2026, 12, 8), log=lambda *a: None, wait=0)
            self.assertEqual((n[0], m["상태"]), (R.CUT_STOP, "일부"))

    def test_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(R.run(out=d, key="", area_map=AREAS, log=lambda *a: None)["상태"], "키 없음")


if __name__ == "__main__":
    unittest.main()
