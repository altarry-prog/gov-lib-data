"""collectors/get_repo.sh: 비공개 분야 저장소 받기. 망을 쓰지 않는다(가짜 git)."""
import os, subprocess, tempfile, unittest

SH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "collectors", "get_repo.sh"))
GIT = """#!/usr/bin/env bash
for a in "$@"; do last="$a"; done
n=$(cat "$COUNT" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$COUNT"
echo "$*" >> "$COUNT.args"
[ "$n" -gt "$FAILS" ] || exit 128
mkdir -p "$last"; echo ok > "$last/ok"
"""


class T(unittest.TestCase):
    def go(self, fails, token="", names=("culture-standard",)):
        d = tempfile.mkdtemp()
        os.makedirs(d + "/bin"); os.makedirs(d + "/work")
        with open(d + "/bin/git", "w") as f:
            f.write(GIT)
        os.chmod(d + "/bin/git", 0o755)
        env = {**os.environ, "PATH": d + "/bin:" + os.environ["PATH"], "COUNT": d + "/n", "FAILS": str(fails), "WAIT": "0", "GH_TOKEN": token}
        r = subprocess.run(["bash", SH, *names], cwd=d + "/work", env=env, capture_output=True, text=True)
        return d, r

    def test_retries_then_gets(self):
        d, r = self.go(2, "abc", ("culture-standard", "culture-files"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(d + "/culture-standard/ok") and os.path.exists(d + "/culture-files/ok"))
        self.assertIn("x-access-token:abc@github.com/altarry-prog/culture-files.git", open(d + "/n.args").read())
        self.assertNotIn("abc", r.stdout + r.stderr)

    def test_stops_when_it_cannot_get(self):
        d, r = self.go(99)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(d + "/culture-standard"))
        self.assertNotIn("x-access-token", open(d + "/n.args").read())


if __name__ == "__main__":
    unittest.main()
