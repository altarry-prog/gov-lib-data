import glob, os, re, unittest

WF = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")


class GitIdentity(unittest.TestCase):
    def test_commit_after_conditional_step_sets_identity(self):
        # 2026-12-07: research 가 '목록 반영'(git config 가 있는 단계)을 건너뛰면 다음 커밋이 실패했다.
        # 커밋하는 단계보다 앞(또는 그 단계)에 조건 없는 git config user.name 이 있어야 한다.
        seen = 0
        for p in glob.glob(os.path.join(WF, "*.yml")):
            ident = False
            with open(p, encoding="utf-8") as f:
                text = f.read()
            for step in re.split(r"\n      - ", text):
                here = "git config user.name" in step or "git config --global user.name" in step
                if "git commit" in step:
                    seen += 1
                    self.assertTrue(ident or here or "-c user.name" in step, f"{os.path.basename(p)}: {step[:40]}")
                if here and not re.search(r"\n        if: (?!.*cancelled|always)", step):
                    ident = True
        self.assertGreater(seen, 5)


if __name__ == "__main__":
    unittest.main()
