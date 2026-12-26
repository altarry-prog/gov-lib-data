import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import progress as P


class T(unittest.TestCase):
    def test_build_shape_and_bounds(self):
        csv_text = "pk,상태,비고\n1,성공,\n2,실패,내려받기 단추 못 찾음\n3,실패,HTTP Error 500\n"
        p = P.build(get_text=lambda u: csv_text)
        self.assertIn("전체 진행률", p)
        fb = next(r for r in p["워크플로"] if r["워크플로"] == "file-bulk")
        self.assertEqual(fb["받음"], 3)
        self.assertIn("외부 링크 1", fb["비고"])
        for r in p["워크플로"]:
            if isinstance(r.get("진행률"), (int, float)):
                self.assertTrue(0 <= r["진행률"] <= 100)

    def test_file_bulk_candidates_from_index(self):
        ix = json.dumps({"후보": 5, "남은 것": 2})
        p = P.build(get_text=lambda u: ix if u.endswith("culture-files/main/data/index.json") else "pk,상태,비고\n1,성공,\n")
        fb = next(r for r in p["워크플로"] if r["워크플로"] == "file-bulk")
        self.assertEqual((fb["받음"], fb["전체"]), (1, 5))
        self.assertIn("다시 볼 것 2", fb["비고"])

    def test_network_failure_does_not_break(self):
        def boom(u):
            raise OSError("끊김")
        p = P.build(get_text=boom)
        fb = next(r for r in p["워크플로"] if r["워크플로"] == "file-bulk")
        self.assertIsNone(fb["진행률"])

    def test_private_repo_read_with_token(self):
        """2026-12-25: 두 저장소가 비공개라 열쇠가 있으면 GitHub API 로 읽는다. 열쇠는 그 주소에만 보낸다."""
        u = P.RAW.format(repo="culture-files", path="data/_state.csv")
        r = P.request(u, "열쇠")
        self.assertEqual(r.full_url, "https://api.github.com/repos/altarry-prog/culture-files/contents/data/_state.csv?ref=main")
        self.assertEqual(r.get_header("Authorization"), "Bearer 열쇠")
        self.assertIsNone(P.request(u).get_header("Authorization"))
        for other in ("https://example.org/a", "https://raw.githubusercontent.com/someone/x/main/a"):
            self.assertEqual((P.request(other, "열쇠").full_url, P.request(other, "열쇠").get_header("Authorization")), (other, None))

    def test_status_pct(self):
        self.assertEqual((P.status_pct("성공"), P.status_pct("일부"), P.status_pct("실패")), (100, 50, 0))


class TestLocaldataFromFolders(unittest.TestCase):
    """2026-12-04: 점검표가 덮여 32/63 으로 보이던 것 → 업종 폴더 meta.json 으로 센다."""
    def test_folder_meta_wins_over_stale_check(self):
        import json as _j, os as _o, tempfile as _t, sys as _s
        _s.path.insert(0, _o.path.join(_o.path.dirname(__file__), "..", "collectors"))
        import progress as P
        with _t.TemporaryDirectory() as d:
            _o.makedirs(_o.path.join(d, "data", "_check", "localdata"))
            _j.dump({"결과": {"a": {"상태": "성공", "건수": 1}}}, open(_o.path.join(d, "data", "_check", "localdata", "0.json"), "w"))
            for slug, st in (("a", "성공"), ("b", "성공"), ("c", "일부")):
                _o.makedirs(_o.path.join(d, "data", f"localdata-{slug}"))
                _j.dump({"자료": f"인허가 {slug}", "상태": st, "건수": 5}, open(_o.path.join(d, "data", f"localdata-{slug}", "meta.json"), "w"))
            old = P.ROOT
            P.ROOT = d
            try:
                r = P.localdata_results()
            finally:
                P.ROOT = old
            self.assertEqual(sorted(r), ["a", "b", "c"])
            self.assertEqual(r["a"]["건수"], 5)
            self.assertEqual(r["c"]["상태"], "일부")


class TGot(unittest.TestCase):
    def test_kept_previous_counts_as_received(self):
        self.assertTrue(P.has_rows({"상태": "실패(앞선 정리본 유지)", "건수": 247075}))
        self.assertTrue(P.has_rows({"상태": "일부", "건수": 1}))
        self.assertFalse(P.has_rows({"상태": "실패(앞선 정리본 유지)", "건수": 0}))
        self.assertFalse(P.has_rows({"상태": "실패", "건수": 0}))
