"""push_reports.sh: 릴리스 첨부 1000개 한도를 넘기면 다음 릴리스로, 한 파일 올리기 실패에도 끝까지 간다(2026-12-04)."""
import csv
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "collectors", "push_reports.sh")

GH = r'''#!/usr/bin/env bash
echo "gh $*" >> "$LOG"
case "$1 $2" in
  "api repos/o/cr") echo 100 ;;
  "api repos/o/cr/releases/tags/"*)
    t="${2##*/}"; f="$STATE/rel_$t"
    # 진짜 gh 처럼 없는 릴리스는 404 본문을 표준출력에 찍고 실패
    [ -f "$f" ] || { echo '{"message":"Not Found","status":"404"}'; exit 1; }; cat "$f" ;;
  "release create") [ -f "$STATE/no_create" ] || echo 0 > "$STATE/rel_$3" ;;
  "release upload")
    case "$4" in *bad*) exit 1 ;; esac
    f="$STATE/rel_$3"; [ -f "$f" ] || { echo "release not found" >&2; exit 1; }; echo $(( $(cat "$f") + 1 )) > "$f" ;;
esac
'''
GIT = r'''#!/usr/bin/env bash
if [ "$1" = clone ]; then mkdir -p cr; exit 0; fi
exit 0
'''
PRISM = r'''
import csv, os
os.makedirs("out/files", exist_ok=True); os.makedirs("out/text", exist_ok=True)
rows = []
for k in ("a_1", "bad_1", "c_1"):
    open(f"out/files/{k}.pdf", "wb").write(b"x" * 300)
    open(f"out/text/{k}.md", "w").write("t")
    rows.append({"파일키": k, "원문 파일": f"{k}.pdf"})
with open("out/new_index.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["파일키", "원문 파일"]); w.writeheader(); w.writerows(rows)
'''


class PushReportsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.bin = os.path.join(self.d, "bin")
        self.state = os.path.join(self.d, "state")
        for p in (self.bin, self.state, os.path.join(self.d, "collectors"), os.path.join(self.d, "data", "research")):
            os.makedirs(p)
        for name, body in (("gh", GH), ("git", GIT)):
            p = os.path.join(self.bin, name)
            open(p, "w").write(body)
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        open(os.path.join(self.d, "collectors", "prism.py"), "w").write(PRISM)
        json.dump({"최종보고서 파일": 10}, open(os.path.join(self.d, "data", "research", "prism.meta.json"), "w"))

    def tearDown(self):
        shutil.rmtree(self.d)

    def run_script(self, **extra):
        env = dict(os.environ, **extra, PATH=self.bin + os.pathsep + os.environ["PATH"], GH_TOKEN="t", REPO="o/cr",
                   TAG="reports-X", RELEASE_LIMIT="10", UPLOAD_WAIT="0", LOG=os.path.join(self.d, "log"), STATE=self.state)
        return subprocess.run(["bash", SCRIPT], cwd=self.d, env=env, capture_output=True, text=True, timeout=60)

    def test_full_release_rolls_over_and_failed_upload_is_skipped(self):
        open(os.path.join(self.state, "rel_reports-X"), "w").write("9")   # 9 + 3 > 10 → 다음 릴리스
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.state, "rel_reports-X-2")))
        self.assertEqual(open(os.path.join(self.state, "rel_reports-X")).read().strip(), "9")
        rows = list(csv.DictReader(open(os.path.join(self.d, "cr", "index.csv"), encoding="utf-8-sig")))
        self.assertEqual([x["파일키"] for x in rows], ["a_1", "c_1"])   # 못 올린 bad_1 은 빼서 다음에 다시 받음
        self.assertTrue(all(x["릴리스"] == "reports-X-2" for x in rows))
        self.assertFalse(os.path.exists(os.path.join(self.d, "cr", "text", "bad_1.md")))
        prog = json.load(open(os.path.join(self.d, "data", "research", "reports_progress.json")))
        self.assertEqual((prog["이번에 받음"], prog["올리기 실패"], prog["릴리스"]), (2, 1, "reports-X-2"))

    def test_release_with_room_is_reused(self):
        open(os.path.join(self.state, "rel_reports-X"), "w").write("2")
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.state, "rel_reports-X-2")))
        self.assertEqual(open(os.path.join(self.state, "rel_reports-X")).read().strip(), "4")

    def test_missing_release_is_created(self):
        r = self.run_script()   # 오늘 릴리스가 아직 없음(404 본문이 숫자 자리에 섞이면 안 됨)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("arithmetic", r.stderr)
        self.assertEqual(open(os.path.join(self.state, "rel_reports-X")).read().strip(), "2")
        prog = json.load(open(os.path.join(self.d, "data", "research", "reports_progress.json")))
        self.assertEqual((prog["이번에 받음"], prog["올리기 실패"]), (2, 1))

    def test_stops_trying_after_consecutive_failures(self):
        open(os.path.join(self.state, "no_create"), "w").write("1")   # 릴리스가 끝내 안 생김 → 올리기 모두 실패
        r = self.run_script(STOP_AFTER="2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        uploads = [x for x in open(os.path.join(self.d, "log")).read().splitlines() if "release upload" in x]
        self.assertEqual(len(uploads), 2 * 3)   # 두 건만 3번씩 시도, 세 번째 파일은 시도 안 함
        prog = json.load(open(os.path.join(self.d, "data", "research", "reports_progress.json")))
        self.assertEqual((prog["이번에 받음"], prog["올리기 실패"]), (0, 3))

    def test_total_counts_unique_file_keys(self):
        with open(os.path.join(self.d, "data", "research", "prism_files.csv"), "w", encoding="utf-8-sig") as f:
            f.write("과제번호,fileSn\na,1\na,1\nbad,1\nc,1\nd,1\n")   # a_1 이 두 줄(12-12: 186줄 겹쳐 '남음'이 안 줄었음)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        prog = json.load(open(os.path.join(self.d, "data", "research", "reports_progress.json")))
        self.assertEqual((prog["전체 보고서"], prog["받은 보고서"], prog["남은 보고서"]), (4, 2, 2))


if __name__ == "__main__":
    unittest.main()
