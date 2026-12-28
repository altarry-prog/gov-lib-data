import csv, datetime as dt, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import heritage as h


def lst(items, total):
    body = "".join("<item>" + "".join(f"<{k}>{v}</{k}>" for k, v in it.items()) + "</item>" for it in items)
    return f"<result><totalCnt>{total}</totalCnt>{body}</result>".encode()


ITEMS = [{"ccbaMnm1": f"유산{i}", "ccmaName": "국가민속문화유산" if i % 2 else "보물", "ccbaCtcdNm": "경기", "ccsiName": "부천시",
          "ccbaAdmin": "홍길동", "longitude": "126.7", "latitude": "37.5", "ccbaKdcd": "13", "ccbaAsno": f"{i:08d}", "ccbaCtcd": "31"} for i in range(5)]


class THeritage(unittest.TestCase):
    def get(self, url):
        if url.startswith(h.LIST):
            page = int(url.split("pageIndex=")[1].split("&")[0])
            return lst(ITEMS[(page - 1) * 2: page * 2], len(ITEMS))
        return lst([{"subTitle": "궁궐 야간개방", "sido": "서울", "gugun": "종로구", "groupName": "궁능유적본부 02-123-4567",
                     "subPath": "https://example.org/e"}], 1)

    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            h.fetch_list.__defaults__  # noqa
            m1, m2 = h.run(root=d, get=self.get, months=2, today=dt.date(2026, 11, 29), log=lambda *a: None, delay=0)
            self.assertEqual((m1["상태"], m1["건수"], m1["원천전체건수"]), ("성공", 5, 5))
            raw = open(os.path.join(d, "data/heritage/list.csv"), encoding="utf-8-sig").read()
            for bad in ("홍길동", "126.7", "37.5"):
                self.assertNotIn(bad, raw)                 # 관리자·좌표 저장 안 함
            rows = list(csv.reader(open(os.path.join(d, "data/heritage/by_sigungu.csv"), encoding="utf-8-sig")))
            self.assertIn(["경기", "부천시", "보물", "3"], rows)
            self.assertEqual(m2["건수"], 2)                 # 두 달
            ev = open(os.path.join(d, "data/heritage-events/events.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("02-123-4567", ev)
            self.assertIn("2026-12", ev)
            for m in (m1, m2):
                self.assertTrue(m["원천"] and m["수집일"] and m["이용조건"])

    def test_moved_county_counted_once(self):
        row = lambda sido, sgg, name, kind="시도기념물": {"ccbaCtcdNm": sido, "ccsiName": sgg, "ccbaMnm1": name, "ccmaName": kind}  # noqa: E731
        rows = [row("경북", "군위군", "화산산성"), row("대구", "군위군", "화산 산성"), row("경북", "군위군", "옛 목록에만"), row("경북", "군위군", "화산산성", "사적"),
                row("경북", "울릉군", "같은 이름"), row("경북", "울릉군", "같은 이름")]
        self.assertEqual(h.listed_again(rows), rows[:1])

    def test_page_cap_is_partial(self):
        with tempfile.TemporaryDirectory() as d:
            m1, _ = h.run(root=d, get=self.get, months=1, max_pages=1, today=dt.date(2026, 11, 29), log=lambda *a: None, delay=0)
            self.assertEqual((m1["상태"], m1["건수"]), ("일부", 2))
            self.assertTrue(os.path.exists(os.path.join(d, "data/heritage/_resume.json")))
            m1, _ = h.run(root=d, get=self.get, months=1, max_pages=9, today=dt.date(2026, 11, 29), log=lambda *a: None, delay=0)
            self.assertEqual((m1["상태"], m1["건수"]), ("성공", 5))   # 다음 실행이 이어 받아 다 채움
            self.assertFalse(os.path.exists(os.path.join(d, "data/heritage/_resume.json")))

    def test_event_month_failure_keeps_old_rows_and_goes_on(self):
        """2026-12-18: 한 달 끊김(Remote end closed)이 세 번 이어지면 그 달은 앞선 줄을 남기고, 다음 달은 받는다"""
        def ok(url):
            if url.startswith(h.EVENT) and url.endswith("searchMonth=1"):
                return lst([{"subTitle": f"행사{url[-1]}", "sido": "서울"}] * 3, 3)
            return self.get(url)
        with tempfile.TemporaryDirectory() as d:
            h.run(root=d, get=ok, months=2, today=dt.date(2026, 12, 18), log=lambda *a: None, delay=0)

            def bad(url):
                if url.startswith(h.EVENT) and url.endswith("searchMonth=1"):
                    raise OSError("Remote end closed connection without response")
                return self.get(url)
            _, m2 = h.run(root=d, get=bad, months=2, today=dt.date(2026, 12, 18), log=lambda *a: None, delay=0)
            self.assertEqual(m2["건수"], 4)                     # 12월 새로 1 + 1월 앞선 값 3
            self.assertEqual(m2["상태"], "일부")
            self.assertIn("앞선 값 3건 유지", m2["비고"][0])
            ev = open(os.path.join(d, "data/heritage-events/events.csv"), encoding="utf-8-sig").read()
            self.assertEqual(ev.count("2027-01"), 3)


if __name__ == "__main__":
    unittest.main()
