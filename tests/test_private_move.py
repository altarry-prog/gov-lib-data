import json, os, shutil, subprocess, sys, tempfile, unittest, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import private_move as P

ROOT = os.path.join(os.path.dirname(__file__), "..")


def mk(root, rel, lic, files=("list.csv", "by_sigungu.csv")):
    d = os.path.join(root, rel)
    os.makedirs(d, exist_ok=True)
    json.dump({"자료": rel, "이용조건": lic}, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
    for f in files:
        open(os.path.join(d, f), "w").write("a,b\n")


class T(unittest.TestCase):
    def test_list_and_prune(self):
        with tempfile.TemporaryDirectory() as r:
            os.makedirs(os.path.join(r, "catalog"))
            for f in ("license_rules.json", "private_move.json"):
                shutil.copy(os.path.join(ROOT, "catalog", f), os.path.join(r, "catalog", f))
            mk(r, "data/kcisa-104", "각 원천 기관 이용조건(공공데이터포털 이용허락범위·공공누리)을 따른다")
            mk(r, "data/kcisa-900", "공공누리 제1유형")                 # 유형이 분명하면 그대로 둠
            mk(r, "data/indie-bookstores", "각 원천 기관 이용조건")       # '더 옮길 자료'
            mk(r, "data/research/gri", "목록 정보만")                     # 목록만 → 그대로
            mk(r, "data/kcisa-105", "각 원천", files=("_state.json",))   # 공개 파일 없음 → 건너뜀
            self.assertEqual(P.targets(r), ["data/indie-bookstores", "data/kcisa-104"])
            gone = P.prune("data/kcisa-104", root=r, today=dt.date(2026, 12, 7))
            self.assertEqual(sorted(gone), ["by_sigungu.csv", "list.csv"])
            d = os.path.join(r, "data", "kcisa-104")
            self.assertEqual(os.listdir(d), ["meta.json"])
            m = json.load(open(os.path.join(d, "meta.json"), encoding="utf-8"))
            self.assertEqual(m["비공개로 옮김"]["파일"], "data_kcisa-104.tar.gz")
            self.assertEqual(P.targets(r), ["data/indie-bookstores"])   # 옮긴 뒤엔 다시 안 잡힘

    def test_size_move_keeps_index_and_removes_subdir(self):
        with tempfile.TemporaryDirectory() as r:
            os.makedirs(os.path.join(r, "catalog"))
            for f in ("license_rules.json", "private_move.json"):
                shutil.copy(os.path.join(ROOT, "catalog", f), os.path.join(r, "catalog", f))
            mk(r, "data/kosis", "KOSIS 공유서비스 이용약관", files=("tables.csv", "_state.csv"))
            os.makedirs(os.path.join(r, "data/kosis/tables"))
            for n in ("101_A.csv", "101_B.csv"):
                open(os.path.join(r, "data/kosis/tables", n), "w").write("a\n")
            self.assertNotIn("data/kosis", P.targets(r))          # 이름 없이 부르면 안 잡음(다른 워크플로)
            self.assertIn("data/kosis", P.targets(r, big=True))
            gone = P.prune("data/kosis", root=r, today=dt.date(2026, 12, 7))
            self.assertEqual(gone, ["tables/ (2개)"])
            self.assertEqual(sorted(os.listdir(os.path.join(r, "data/kosis"))), ["_state.csv", "meta.json", "tables.csv"])
            m = json.load(open(os.path.join(r, "data/kosis/meta.json"), encoding="utf-8"))
            self.assertIn("용량", m["비공개로 옮김"]["까닭"])
            self.assertNotIn("data/kosis", P.targets(r, big=True))   # 색인만 남으면 다시 안 잡힘


class TShell(unittest.TestCase):
    """12-08: 앞서 옮긴 묶음을 남은 일부로 덮어쓰지 않는다(가짜 gh 로 move_private.sh 를 돌림)."""
    GH = """#!/usr/bin/env bash
a="$*"
case "$2" in
 view) [ -n "$FAIL_VIEW" ] && [[ "$a" == *assets* ]] && exit 1; [[ "$a" == *assets* ]] && ls "$STORE"; exit 0;;
 download) [ -n "$FAIL_DOWN" ] && exit 1; while [ $# -gt 0 ]; do [ "$1" = -p ] && p=$2; [ "$1" = -D ] && D=$2; shift; done; cp "$STORE/$p" "$D/";;
 upload) cp "$4" "$STORE/";;
esac
"""

    def go(self, **env):
        r = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, r)
        shutil.copytree(os.path.join(ROOT, "collectors"), os.path.join(r, "collectors"))
        os.makedirs(os.path.join(r, "catalog"))
        for f in ("license_rules.json", "private_move.json"):
            shutil.copy(os.path.join(ROOT, "catalog", f), os.path.join(r, "catalog", f))
        store, b = os.path.join(r, "store"), os.path.join(r, "bin")
        os.makedirs(store), os.makedirs(b)
        for n, t in (("gh", self.GH), ("sleep", "#!/bin/sh\n")):
            open(os.path.join(b, n), "w").write(t)
            os.chmod(os.path.join(b, n), 0o755)
        mk(r, "old/data/mcst", "문화셈터", files=("tables.csv",))
        os.remove(os.path.join(r, "old/data/mcst/meta.json"))
        subprocess.run(["tar", "czf", os.path.join(store, "data_mcst.tar.gz"), "-C", os.path.join(r, "old"), "data/mcst"], check=True)
        mk(r, "data/mcst", "문화셈터", files=("report_files.meta.json",))
        mk(r, "data/mcst/mdss", "문화셈터", files=("x.csv",))
        subprocess.run(["bash", "collectors/move_private.sh"], cwd=r, check=True, capture_output=True,
                       env={**os.environ, "PATH": b + ":" + os.environ["PATH"], "STORE": store, "GH_TOKEN": "t", **env})
        names = subprocess.run(["tar", "tzf", os.path.join(store, "data_mcst.tar.gz")], capture_output=True, text=True).stdout.split()
        return r, [n for n in names if not n.endswith("/")]

    def test_merges_with_earlier_archive(self):
        r, names = self.go()
        for n in ("data/mcst/tables.csv", "data/mcst/mdss/x.csv", "data/mcst/mdss/meta.json"):
            self.assertIn(n, names)
        self.assertNotIn("data/mcst/meta.json", names)
        self.assertEqual(sorted(os.listdir(os.path.join(r, "data/mcst"))), ["meta.json", "report_files.meta.json"])

    def test_network_error_leaves_everything(self):
        for env in ({"FAIL_DOWN": "1"}, {"FAIL_VIEW": "1"}):
            r, names = self.go(**env)
            self.assertEqual(names, ["data/mcst/tables.csv"])
            self.assertTrue(os.path.exists(os.path.join(r, "data/mcst/mdss/x.csv")))


if __name__ == "__main__":
    unittest.main()
