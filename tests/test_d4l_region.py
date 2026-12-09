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

    def test_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(R.run(out=d, key="", area_map=AREAS, log=lambda *a: None)["상태"], "키 없음")


if __name__ == "__main__":
    unittest.main()
