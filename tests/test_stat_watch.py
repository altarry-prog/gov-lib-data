"""통계 누리집 새 글 감시(2026-12-16)."""
import csv, json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import stat_watch as S  # noqa: E402

CAT = {"watch": [
    {"id": "rep", "kind": "json", "url": "https://x.test/list", "키": "reportId", "제목": "title", "날짜": "createDate",
     "부를 워크플로": "mcst-reports.yml"},
    {"id": "board", "kind": "html", "url": "https://y.test/data?currentPage=1", "item": "/data/\\d+",
     "부를 워크플로": "web-boards.yml", "입력": {"only": "board"}},
    {"id": "down", "kind": "json", "url": "https://z.test/list", "키": "id", "제목": "t"}]}


def page(reports, posts):
    def get(u):
        if "x.test" in u:
            return json.dumps([{"reportId": r, "title": f"보고서 {r}", "createDate": "2026-12-15"} for r in reports])
        if "y.test" in u:
            return "".join(f'<tr><td><a href="/data/{p}">글 {p}</a></td><td>2026.12.{p:02d}</td></tr>' for p in posts)
        raise OSError("timed out")   # 망 오류
    return get


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.cat = os.path.join(self.d, "cat.json")
        json.dump(CAT, open(self.cat, "w", encoding="utf-8"), ensure_ascii=False)
        self.out = os.path.join(self.d, "w")

    def run_(self, reports, posts, today):
        return S.run(get=page(reports, posts), cat=self.cat, out=self.out, today=today, log=lambda *a: None)

    def test_first_run_only_remembers(self):
        r = self.run_(["R1", "R2"], [1, 2], "2026-12-16")
        self.assertEqual(r["새 글"], 0)
        self.assertEqual(r["부를 것"], {})
        self.assertFalse(os.path.exists(os.path.join(self.out, "stat_watch_new.csv")))

    def test_workflow_saves_state_without_new_items(self):
        # 새 글이 없는 날(new.csv 없음)에도 상태 파일이 올라가야 다음 날 견줄 수 있다: 워크플로의 git add 줄을 그대로 돌려 본다
        wf = open(os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "stat-watch.yml"), encoding="utf-8").read()
        lines = [x.strip() for x in wf.splitlines() if "git add" in x and not x.strip().startswith("#")]
        self.assertTrue(lines)
        os.makedirs(os.path.join(self.d, "data", "_watch"))
        open(os.path.join(self.d, "data", "_watch", "stat_watch.json"), "w").close()
        subprocess.run(["git", "init", "-q", self.d], check=True)
        # GitHub 의 실행 껍데기(bash -e)와 같게. 뒤에 줄이 더 있으니 여기서 멈추지 않는지도 본다
        r = subprocess.run(["bash", "-e", "-c", "\n".join(lines) + "\necho next"], cwd=self.d, capture_output=True, text=True)
        self.assertIn("next", r.stdout)
        staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=self.d, capture_output=True, text=True).stdout
        self.assertEqual(staged.split(), ["data/_watch/stat_watch.json"])

    def test_new_items_are_logged_and_dispatched_once(self):
        self.run_(["R1"], [1], "2026-12-16")
        r = self.run_(["R3", "R2", "R1"], [2, 1], "2026-12-17")
        self.assertEqual(r["새 글"], 3)
        self.assertEqual(r["부를 것"], {"mcst-reports.yml": {}, "web-boards.yml": {"only": "board"}})
        rows = list(csv.DictReader(open(os.path.join(self.out, "stat_watch_new.csv"), encoding="utf-8-sig")))
        self.assertEqual([x["키"] for x in rows if x["감시"] == "rep"], ["R3", "R2"])
        self.assertEqual(json.load(open(os.path.join(self.out, "_dispatch.json"), encoding="utf-8"))["web-boards.yml"], {"only": "board"})
        # 다음 날 같은 목록이면 새 글 없음·부르지 않음, 새 줄은 csv 에 이어 붙음
        r = self.run_(["R3", "R2", "R1"], [2, 1], "2026-12-18")
        self.assertEqual((r["새 글"], r["부를 것"]), (0, {}))
        r = self.run_(["R4", "R3"], [2, 1], "2026-12-19")
        rows = list(csv.DictReader(open(os.path.join(self.out, "stat_watch_new.csv"), encoding="utf-8-sig")))
        self.assertEqual(rows[-1]["키"], "R4")

    def test_network_error_does_not_stop_others(self):
        # 망 오류가 나도 끝까지 간다: 실패한 감시는 '마지막 실패'만 남기고 다른 감시는 처리
        r = self.run_(["R1"], [1], "2026-12-16")
        self.assertEqual(r["요약"]["down"], "실패")
        self.assertEqual(r["요약"]["rep"], "처음(본 것으로 적음)")
        st = json.load(open(os.path.join(self.out, "stat_watch.json"), encoding="utf-8"))
        self.assertIn("timed out", st["down"]["마지막 실패"]["오류"])

    def test_repeated_failure_warns_so_health_sees_it(self):
        import health
        json.dump({"watch": [{**w, "이름": w["id"]} for w in CAT["watch"]]}, open(self.cat, "w", encoding="utf-8"), ensure_ascii=False)
        said = []
        for i, posts in enumerate(([1], [], [], [1], [])):
            said.append([])
            S.run(get=page(["R1"], posts), cat=self.cat, out=self.out, today=f"2026-12-2{i}", log=said[-1].append)
        warn = [[x for x in day if x.startswith("::warning::")] for day in said]
        self.assertEqual([len(x) for x in warn], [0, 0, 1, 1, 1])     # 세 번째부터. 가운데 살아난 게시판은 다시 센다
        self.assertIn("down", warn[2][0])
        self.assertTrue(health.UNREACHED.search(warn[2][0]))

    def test_first_contact_finds_posts_since_last_collection(self):
        """오래 막혀 있다가 처음 닿은 날: 마지막으로 다 받은 날부터 올라온 글은 새 글이다."""
        w = dict(CAT["watch"][0], **{"처음 기준일": "2026-12-16"})
        json.dump({"watch": [CAT["watch"][2], w]}, open(self.cat, "w", encoding="utf-8"), ensure_ascii=False)

        def get(u):
            if "x.test" not in u:
                raise OSError("timed out")
            return json.dumps([{"reportId": k, "title": k, "createDate": d} for k, d in (("R3", "2026-12-22 10:00"), ("R2", "2026-12-15"), ("R0", ""))])
        go = lambda: S.run(get=get, cat=self.cat, out=self.out, today="2027-01-02", log=lambda *a: None)  # noqa: E731
        r = go()
        self.assertEqual((r["새 글"], r["부를 것"], r["요약"]["down"]), (1, {"mcst-reports.yml": {}}, "실패"))   # 앞 감시가 망 오류여도 끝까지
        self.assertEqual(go()["새 글"], 0)

    def test_empty_list_is_failure_not_reset(self):
        self.run_(["R1"], [1], "2026-12-16")
        r = self.run_([], [1], "2026-12-17")
        self.assertEqual(r["요약"]["rep"], "빈 목록")
        st = json.load(open(os.path.join(self.out, "stat_watch.json"), encoding="utf-8"))
        self.assertEqual(st["rep"]["본 키"], ["R1"])

    def test_catalog_is_valid(self):
        c = json.load(open(S.CAT, encoding="utf-8"))
        ids = [w["id"] for w in c["watch"]]
        self.assertEqual(len(ids), len(set(ids)))
        wf = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")
        for w in c["watch"]:
            self.assertIn(w["kind"], ("json", "html"))
            if w.get("부를 워크플로"):
                self.assertTrue(os.path.exists(os.path.join(wf, w["부를 워크플로"])), w["부를 워크플로"])


if __name__ == "__main__":
    unittest.main()
