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
 upload) [ -n "$FAIL_UP" ] && [[ "$4" == *$FAIL_UP* ]] && exit 1; cp "$4" "$STORE/";;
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

    # 2026-12-25: 파일 하나 한도 2GiB 에 가까운 data/clip 은 원본을 조각으로 나눠 묶는다
    def clip(self):
        r = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, r)
        shutil.copytree(os.path.join(ROOT, "collectors"), os.path.join(r, "collectors"))
        os.makedirs(os.path.join(r, "catalog"))
        for f in ("license_rules.json", "private_move.json"):
            shutil.copy(os.path.join(ROOT, "catalog", f), os.path.join(r, "catalog", f))
        for n, t in (("gh", self.GH), ("sleep", "#!/bin/sh\n")):
            p = os.path.join(r, "bin", n)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(t)
            os.chmod(p, 0o755)
        os.makedirs(os.path.join(r, "store"))
        mk(r, "old/data/clip", "x", files=("files.csv", "_state.json"))
        os.remove(os.path.join(r, "old/data/clip/meta.json"))
        self.put_files(os.path.join(r, "old/data/clip/files"), ("10.pdf", "10.txt", "11.hwp", "13.zip"))
        subprocess.run(["tar", "czf", os.path.join(r, "store/data_clip.tar.gz"), "-C", os.path.join(r, "old"), "data/clip"], check=True)
        mk(r, "data/clip", "미확인", files=("files.csv", "_state.json"))
        self.put_files(os.path.join(r, "data/clip/files"), ("14.pdf", "14.txt"))
        return r

    @staticmethod
    def put_files(d, names):
        os.makedirs(d, exist_ok=True)
        for n in names:
            with open(os.path.join(d, n), "w") as f:
                f.write(n)

    def sh(self, r, *a, **env):
        return subprocess.run(["bash", "collectors/move_private.sh", *a], cwd=r, check=True, capture_output=True, text=True,
                              env={**os.environ, "PATH": os.path.join(r, "bin") + ":" + os.environ["PATH"], "STORE": os.path.join(r, "store"), "GH_TOKEN": "t", **env}).stdout

    def inside(self, r):
        out = {}
        for b in sorted(os.listdir(os.path.join(r, "store"))):
            t = subprocess.run(["tar", "tzf", os.path.join(r, "store", b)], capture_output=True, text=True, check=True).stdout.split()
            out[b] = sorted(os.path.basename(n) for n in t if not n.endswith("/"))
        return out

    def test_big_folder_split_into_parts_and_restored(self):
        r = self.clip()
        self.assertIn("옮김 1, 실패 0", self.sh(r, "data/clip"))
        want = {"data_clip.raw0.tar.gz": [], "data_clip.raw1.tar.gz": ["13.zip"], "data_clip.raw2.tar.gz": ["10.pdf", "14.pdf"],
                "data_clip.raw3.tar.gz": ["11.hwp"], "data_clip.tar.gz": ["10.txt", "14.txt", "_state.json", "files.csv"]}
        self.assertEqual(self.inside(r), want)
        with open(os.path.join(r, "data/clip/meta.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["비공개로 옮김"]["원본 조각"], sorted(want)[:4])
        self.assertFalse(os.path.exists(os.path.join(r, "data/clip/files")))
        self.sh(r, "restore", "data/clip")       # 다음 달: 원본·글자가 모두 돌아온다
        self.assertEqual(sorted(os.listdir(os.path.join(r, "data/clip/files"))), ["10.pdf", "10.txt", "11.hwp", "13.zip", "14.pdf", "14.txt"])
        mk(r, "data/clip", "미확인", files=())
        self.put_files(os.path.join(r, "data/clip/files"), ("15.pdf",))
        self.sh(r, "data/clip")                  # 두 번째 옮기기에서도 앞선 조각이 남는다
        got = self.inside(r)
        self.assertEqual((got["data_clip.raw3.tar.gz"], got["data_clip.raw2.tar.gz"]), (["11.hwp", "15.pdf"], ["10.pdf", "14.pdf"]))

    def test_part_upload_failure_keeps_old_bundle_and_folder(self):
        r = self.clip()
        self.assertIn("옮김 0, 실패 1", self.sh(r, "data/clip", FAIL_UP="raw2"))
        self.assertIn("10.pdf", self.inside(r)["data_clip.tar.gz"])      # 앞선 본 묶음 그대로
        self.assertTrue(os.path.exists(os.path.join(r, "data/clip/files/14.pdf")))

    def test_over_limit_is_not_uploaded(self):
        r = self.clip()
        out = self.sh(r, "data/clip", LIMIT="10")
        self.assertIn("한도를 넘어", out)
        self.assertEqual(list(self.inside(r)), ["data_clip.tar.gz"])
        self.assertTrue(os.path.exists(os.path.join(r, "data/clip/files/14.pdf")))

    # 2026-12-26: 되돌려 쓴 비공개 원표가 올리기에 실패한 날 'git add -A data' 로 공개 쪽에 올라가지 않게
    def repo(self, moved):
        r = self.clip()
        g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=r, check=True, capture_output=True, text=True).stdout  # noqa: E731
        shutil.rmtree(os.path.join(r, "data/clip"))
        mk(r, "data/clip", "미확인", files=("_state.json",))
        if moved:
            p = os.path.join(r, "data/clip/meta.json")
            json.dump({"자료": "x", "이용조건": "미확인", "비공개로 옮김": {"날짜": "2026-12-23"}}, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        g("init", "-q"), g("add", "data"), g("commit", "-qm", "a")
        mk(r, "data/clip", "미확인", files=("files.csv", "_state.json"))   # 수집기가 새로 쓴 meta 에는 옮긴 표시가 없다
        self.put_files(os.path.join(r, "data/clip/files"), ("14.pdf", "14.txt"))
        open(os.path.join(r, "data/clip/_state.json"), "w").write("새 상태")
        return r, g

    def test_already_private_folder_never_left_in_public(self):
        for env in ({"FAIL_UP": "clip"}, {"FAIL_DOWN": "1"}, {"FAIL_VIEW": "1"}, {"GH_TOKEN": ""}, {"LIMIT": "10"}):
            r, g = self.repo(moved=True)
            out = self.sh(r, "data/clip", **env)
            self.assertIn("되돌림", out, env)
            g("add", "-A", "data")
            self.assertEqual(g("diff", "--cached", "--name-only"), "", env)      # 원표도 새 상태도 남지 않아 다음 실행이 다시 받는다
            self.assertIn("10.pdf", self.inside(r)["data_clip.tar.gz"])

    def test_not_yet_moved_folder_stays(self):
        r, _ = self.repo(moved=False)
        self.assertIn("공개 쪽에 남김", self.sh(r, "data/clip", FAIL_UP="clip"))
        self.assertTrue(os.path.exists(os.path.join(r, "data/clip/files/14.pdf")))

    def test_success_and_restore_unchanged_in_repo(self):
        r, g = self.repo(moved=True)
        self.assertIn("옮김 1, 실패 0", self.sh(r, "data/clip"))
        g("add", "-A", "data")
        self.assertEqual(g("diff", "--cached", "--name-only").split(), ["data/clip/_state.json", "data/clip/meta.json"])


if __name__ == "__main__":
    unittest.main()
