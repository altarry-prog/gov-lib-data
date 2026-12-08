import gzip, os, pathlib, subprocess, sys, tarfile, tempfile, time, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collectors"))
import d4l_month as d  # noqa: E402

ROW = "<a>가 장서 대출목록 ({y}년 {m}월)</a><a class=\"normal_bt download_link\" data-addAuthYn=\"{a}\" data-url='/comn/fileDownload?cn={n}'>"


class Fake:
    def get(self, path, data=None):
        if path == "/openDataV":
            if data["libcode"] == "2":
                raise OSError("망 오류")
            return (ROW.format(y=2026, m="11", a="N", n=data["libcode"]) if data["libcode"] != "3" else ROW.format(y=2026, m="09", a="N", n=9)).encode()
        return ("<html>" if path.endswith("=4") else d.HEAD + ",\n").encode("utf-8-sig")


class T(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(d.parse_libs("<a onclick=\"detailView('43');\">상동도서관 장서/대출 데이터 </a>"), {"43": "상동도서관"})
        t = ROW.format(y=2026, m="11", a="N", n=1) + ROW.format(y=2026, m="10", a="Y", n=2)
        self.assertEqual(d.parse_months(t), {"2026-11": "/comn/fileDownload?cn=1"})

    def test_collect_goes_on_after_errors(self):
        with tempfile.TemporaryDirectory() as t:
            out = pathlib.Path(t)
            (out / "5.csv.gz").write_bytes(b"x")                       # 이미 받은 것
            r = d.collect(["1", "2", "3", "4", "5"], "2026-11", out, time.time() + 60, Fake, 2)
            self.assertEqual([r[c][0] for c in "12345"], ["받음", "오류 OSError", "그 달 자료 없음", "형식 다름", "받음"])
            self.assertTrue(gzip.decompress((out / "1.csv.gz").read_bytes()))
            self.assertEqual(d.collect(["9"], "2026-11", out, 0, Fake)["9"][0], "시간 부족")

    def test_pack_splits(self):
        with tempfile.TemporaryDirectory() as t:
            out = pathlib.Path(t)
            for i in range(3):
                (out / f"{i}.csv.gz").write_bytes(b"x" * 1000)
            made = d.pack(out.glob("*.csv.gz"), out, "m_31", limit=7000)
            names = []
            for p in made:
                with tarfile.open(p) as f:
                    names += f.getnames()
            self.assertEqual((len(made), names), (2, ["0.csv.gz", "1.csv.gz", "2.csv.gz"]))

    def run_sh(self, gh):
        with tempfile.TemporaryDirectory() as t:
            b = pathlib.Path(t)
            (b / "gh").write_text("#!/bin/bash\necho \"$@\" >> %s/log\n%s\n" % (t, gh))
            (b / "python3").write_text("#!/bin/bash\ntouch $WORK/2026-11_31_1.tar $WORK/2026-11_31_list.csv; echo py >> %s/log\n" % t)
            for f in ("gh", "python3"):
                os.chmod(b / f, 0o755)
            (b / "w").mkdir()
            e = dict(os.environ, PATH=f"{t}:{os.environ['PATH']}", GH_TOKEN="x", REGION="31", MONTH="2026-11", WORK=str(b / "w"), UPLOAD_WAIT="0")
            p = subprocess.run(["bash", str(ROOT / "collectors/d4l_month.sh")], env=e, cwd=ROOT, capture_output=True, text=True)
            return p.returncode, (b / "log").read_text()

    def test_sh_uploads(self):
        rc, log = self.run_sh("exit 0")
        self.assertEqual(rc, 0)
        self.assertEqual(log.count("release upload"), 2)

    def test_sh_stops_early_without_write_permission(self):
        rc, log = self.run_sh("exit 1")
        self.assertEqual(rc, 1)
        self.assertNotIn("py", log.split())


if __name__ == "__main__":
    unittest.main()
