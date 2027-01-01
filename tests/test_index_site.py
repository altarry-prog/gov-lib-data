import datetime as dt, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import index_site as S


def put(root, rows):
    os.makedirs(os.path.join(root, "catalog"), exist_ok=True)
    json.dump({"자료": rows}, open(os.path.join(root, "catalog", "all_index.json"), "w", encoding="utf-8"), ensure_ascii=False)


def row(folder, n, st="성공", name=None):
    return {"저장소": "gov-lib-data", "폴더": folder, "자료": name or folder, "분야": "도서관·독서", "원천": "https://x", "수집일": "2026-12-12",
            "기준일": "", "이용조건": "", "상태": st, "건수": n, "시군구 자료": "있음"}


class T(unittest.TestCase):
    def test_first_then_changes(self):
        with tempfile.TemporaryDirectory() as r:
            put(r, [row("data/a", 100), row("data/b", 50), row("data/c", "")])
            now = dt.datetime(2026, 12, 12, 9, 0)
            S.run(root=r, now=now, log=lambda *a: None)
            d = json.load(open(os.path.join(r, "docs", "index_data.json"), encoding="utf-8"))
            self.assertEqual((d["자료 수"], d["칸"][0], d["줄"][0][1]), (3, "저장소", "data/a"))
            c = json.load(open(os.path.join(r, "docs", "changes.json"), encoding="utf-8"))
            self.assertTrue(c["기록"][0]["처음"])                       # 처음엔 전부를 '새 자료'로 적지 않는다
            put(r, [row("data/a", 160), row("data/b", 30, "일부"), row("data/d", 7)])
            S.run(root=r, now=now, log=lambda *a: None)
            e = json.load(open(os.path.join(r, "docs", "changes.json"), encoding="utf-8"))["기록"]
            self.assertEqual(len(e), 2)
            self.assertEqual(e[0]["수"], {"새 자료": 1, "없어진 자료": 1, "건수 바뀜": 2, "상태 바뀜": 1})
            self.assertEqual((e[0]["늘어난 줄"], e[0]["크게 준 자료"]), (60, 1))   # b 는 50→30(40% 줆)
            self.assertEqual(e[0]["건수 바뀜"][0]["폴더"], "data/a")

    def test_no_change_adds_no_entry(self):
        with tempfile.TemporaryDirectory() as r:
            put(r, [row("data/a", 1)])
            S.run(root=r, log=lambda *a: None)
            S.run(root=r, log=lambda *a: None)
            self.assertEqual(len(json.load(open(os.path.join(r, "docs", "changes.json"), encoding="utf-8"))["기록"]), 1)

    def test_broken_previous_file_is_treated_as_first(self):
        with tempfile.TemporaryDirectory() as r:
            put(r, [row("data/a", 1)])
            os.makedirs(os.path.join(r, "docs"))
            open(os.path.join(r, "docs", "index_data.json"), "w").write("{깨짐")
            self.assertEqual(S.run(root=r, log=lambda *a: None)["자료 수"], 1)

    def test_next_month_is_not_a_loss(self):
        # 2027-01-02: 달마다 처음부터 다시 받는 자료(정보나루 시군구 인기대출)가 '크게 준 자료'로 잡히지 않게
        row = lambda n, basis, st: [{"저장소": "g", "폴더": "x", "건수": n, "기준일": basis, "상태": st}]
        one = lambda a, b: S.diff(a, b)["건수 바뀜"][0]
        x = one(row(2617, "2026-11", "일부"), row(360, "2026-12", "일부"))
        self.assertEqual((x["크게 줆"], x["새 달을 받는 중"]), (False, True))
        for b in (row(360, "2026-11", "일부"), row(360, "2026-12", "성공"), row(360, "", "일부")):   # 같은 달, 다 받은 달, 달을 모름
            y = one(row(2617, "2026-11", "일부"), b)
            self.assertTrue(y["크게 줆"])
            self.assertNotIn("새 달을 받는 중", y)


if __name__ == "__main__":
    unittest.main()
