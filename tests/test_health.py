import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import health as H  # noqa: E402

NOW = dt.datetime(2026, 12, 29, 1, 0, tzinfo=dt.timezone.utc)
DAILY = ["23 18 * * *"]


def run(ago, con="success", event="schedule", status="completed", i=0):
    return {"id": i, "created_at": (NOW - dt.timedelta(hours=ago)).strftime("%Y-%m-%dT%H:%M:%SZ"), "conclusion": con, "status": status, "event": event}


def n(got, size=800000, rows=100):
    return {"받음": got, "한 표": {"줄": rows, "비율": 96.0}, "크기": size}


class THealth(unittest.TestCase):
    def test_cron_times(self):
        t = H.cron_times("41 19 3 * *", NOW)
        self.assertEqual([x.strftime("%m-%d %H:%M") for x in t], ["12-03 19:41", "11-03 19:41"])
        self.assertEqual(H.cron_times("0 */2 * * *", NOW, 1)[0].strftime("%d %H:%M"), "29 00:00")
        self.assertEqual(H.cron_times("40 22 * * 1", NOW, 1)[0].strftime("%m-%d"), "12-28")   # 월요일

    def test_two_failures_and_pushed_out(self):
        row, need = H.judge([run(2, "failure"), run(26, "cancelled"), run(50)], DAILY, NOW)
        self.assertEqual((row["이어진 실패"], need), (2, ["2번 이어서 실패·취소"]))
        row, need = H.judge([run(2), run(3, "cancelled", i=7), run(26)], DAILY, NOW, lambda r: r["id"] == 7)
        self.assertEqual((row["밀린 취소"], row["이어진 실패"], need), (1, 0, []))

    def test_missing_schedule(self):
        """예약이 하루 넘게 안 오면 알리고, 늦은 것·손으로 돈 것·새 워크플로는 알리지 않는다"""
        self.assertIn("예약이 안 옴", H.judge([run(60), run(84)], DAILY, NOW)[1][0])
        self.assertEqual(H.judge([run(28), run(52)], DAILY, NOW)[1], [])
        row, need = H.judge([run(5, event="workflow_dispatch"), run(60), run(84)], DAILY, NOW)
        self.assertEqual(("예약 빠짐" in row, need), (True, []))
        self.assertEqual(H.judge([], DAILY, NOW)[1], [])

    def test_no_success(self):
        need = H.judge([run(5, "failure"), run(80), run(110)], DAILY, NOW)[1]
        self.assertTrue(need and "성공이 없음" in need[0], need)
        self.assertEqual(H.judge([run(5, None, status="in_progress"), run(29, "failure"), run(80)], DAILY, NOW)[1], [])   # 도는 중이면 기다린다

    def test_success_but_unreached(self):
        """성공으로 끝났어도 원천에 안 닿았다는 경고가 두 번 이어지면 알린다. 한 번은 적기만, 못 읽으면 모른다고 한다"""
        def get(bad, dead=()):
            def go(path):
                k = int(path.split("/")[-2 if "annot" in path else 3])
                if k in dead:
                    raise OSError("timed out")
                return [{"message": "Node.js 20 is deprecated"}, *([{"message": "이 실행기에서는 포털에 안 닿음"}] if k in bad else [])] if "annot" in path else {"jobs": [{"id": k}]}
            return go
        runs = [run(1, None, status="in_progress", i=9), run(5, i=1), run(20, "failure", i=8), run(29, i=2), run(53, i=3)]
        for bad, dead, want in (((1, 2, 3), (), 2), ((1,), (), 1), ((2,), (), 0), ((1,), (2,), 1)):
            self.assertEqual(H.unreached(runs, get(bad, dead))["번"], want)
        self.assertIsNone(H.unreached(runs, get((), (1,))))
        self.assertEqual(H.unreached([], get(()))["번"], 0)

    def test_compare(self):
        at = lambda h: round((NOW - dt.timedelta(hours=h)).timestamp())
        a = {"가": {"받음": 100, "전체": 200}, "나": {"받음": 200, "전체": 200}}
        hist = [{"때": at(200), **n(a, 700000)}, {"때": at(25), **n(a)}, {"때": at(6), **n(a)}]
        need, grow = H.compare(n({"가": {"받음": 100, "전체": 200}, "나": {"받음": 150, "전체": 200}}, 910000, 50), hist, NOW)
        self.assertEqual([x.split(":")[0] for x in need], ["가", "나", "시군구 한 표 줄 수", "저장소 크기 910,000KB — 900,000KB 넘음"])
        self.assertEqual(grow, {"하루": 110000, "이레": 210000})
        self.assertEqual(H.compare(n(a), hist, NOW, {"나"})[0], [])   # 날마다 도는 것이 아니면 그대로여도 됨
        self.assertEqual(H.compare(n(a), [], NOW), ([], {"하루": None, "이레": None}))   # 처음

    def test_resting(self):
        rest = [{"이름": "가", "든 글": "그대로", "까닭": "원천", "다시 볼 날": "2027-01-04"}]
        need = ["가: 하루 동안 그대로", "가: 2번 이어서 실패·취소", "가나: 하루 동안 그대로"]
        self.assertEqual(H.resting(need, rest, "2026-12-29")[0], need[1:])
        self.assertEqual(H.resting(need, rest, "2027-01-04")[0], need)   # 그날이 되면 다시 올라간다

    def tree(self, d):
        for p in (".github/workflows", "docs", "catalog", "data/unified"):
            os.makedirs(os.path.join(d, p))
        for name in ("aa", "bb", "cc"):
            with open(os.path.join(d, ".github/workflows", name + ".yml"), "w", encoding="utf-8") as f:
                f.write(f'name: {name}\n# cron: "1 1 1 1 1"\non:\n  schedule: [{{ cron: "23 18 * * *" }}]\n')

    def get(self, path):
        if path == "":
            return {"size": 800000}
        if path.startswith("/actions/workflows?"):
            return {"workflows": [{"path": ".github/workflows/aa.yml", "state": "active"}, {"path": ".github/workflows/bb.yml", "state": "disabled_manually"}]}
        if "/cc.yml/" in path:
            raise OSError("timed out")
        return {"workflow_runs": [run(5), run(29), run(53)]}

    def test_network_error_goes_on_and_keeps_old(self):
        with tempfile.TemporaryDirectory() as d:
            self.tree(d)
            q = lambda *_: None
            self.assertTrue(H.main(d, self.get, NOW, q))   # 한 워크플로를 못 읽어도 나머지는 적는다
            p = os.path.join(d, "docs", "health.json")
            with open(p, encoding="utf-8") as f:
                h = json.load(f)
            self.assertEqual((h["판단 필요"], h["못 읽은 워크플로"], len(h["워크플로"])), (["bb: 워크플로가 꺼져 있음"], ["cc"], 2))
            before = open(p, "rb").read()
            self.assertFalse(H.main(d, self.get, NOW + dt.timedelta(hours=3), q))   # 여섯 시간 안에는 다시 안 만듦

            def down(path):
                raise OSError("unreachable")
            self.assertFalse(H.main(d, down, NOW + dt.timedelta(hours=9), q))
            self.assertEqual(open(p, "rb").read(), before)

    def test_real_workflows_read(self):
        w = H.workflows(os.path.join(H.ROOT, ".github", "workflows"))
        self.assertTrue(w["progress"]["끊김"])
        self.assertFalse(w["unify"]["끊김"])
        self.assertTrue(all(H.cron_times(c, NOW, 1) for x in w.values() for c in x["cron"]))


if __name__ == "__main__":
    unittest.main()
