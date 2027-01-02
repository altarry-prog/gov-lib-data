import csv, datetime as dt, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import collection_policy as C

MD = """---
자치법규명: '가시 도서관 운영 조례'
자치법규종류: '조례'
지자체기관명: '가시'
자치법규일련번호: '123'
시행일자: '2025-01-01'
---

# 가시 도서관 운영 조례

##### 제1조 (목적)

이 조례는 도서관 운영을 정한다.

##### 제2조 (기능)

도서관은 다음 일을 한다. 1. 도서관자료의 수집 2. 독서문화 진흥

##### 제9조 (자료의 교환·이관·폐기 및 제적)

① 관장은 훼손된 자료를 폐기할 수 있다.
"""


class T(unittest.TestCase):
    def test_articles(self):
        a = C.articles(MD)
        self.assertEqual([x[0] for x in a], ["제9조"])          # 기능 조문의 나열은 안 잡음
        self.assertIn("폐기", a[0][2])

    def test_run(self):
        with tempfile.TemporaryDirectory() as r:
            os.makedirs(os.path.join(r, "data", "ordinance", "text", "가도", "가시", "조례"))
            open(os.path.join(r, "data", "ordinance", "text", "가도", "가시", "조례", "가.md"), "w", encoding="utf-8").write(MD)
            os.makedirs(os.path.join(r, "catalog"))
            json.dump({"문서": [{"기관": "가", "제목": "가 장서개발정책", "종류": "장서개발정책", "url": "https://x/a.pdf"},
                               {"기관": "나", "제목": "나 지침", "종류": "장서개발지침", "url": "https://x/b"}]},
                      open(os.path.join(r, "catalog", "collection_policy.json"), "w", encoding="utf-8"), ensure_ascii=False)
            def get(u):
                if u.endswith("a.pdf"):
                    return b"%PDF-1.4 hello", "application/pdf"
                raise OSError("끊김")                               # 한 건 실패해도 끝까지
            out, docs = os.path.join(r, "out"), os.path.join(r, "docs")
            m = C.run(out=out, docs_dir=docs, root=r, mirror=False, get_doc=get, today=dt.date(2026, 12, 9), log=lambda *a: None)
            self.assertEqual((m["장서 조문"], m["문서"], m["받은 문서"], m["상태"]), (1, 2, 1, "일부"))
            self.assertTrue(os.path.exists(os.path.join(docs, "001.pdf")))
            idx = list(csv.DictReader(open(os.path.join(out, "index.csv"), encoding="utf-8-sig")))
            self.assertNotIn("hello", open(os.path.join(out, "index.csv"), encoding="utf-8-sig").read())   # 공개 목록엔 원문 없음
            self.assertTrue(idx[1]["상태"].startswith("실패"))

    def test_mirror_budget(self):
        t = [0.0]
        def clock():
            t[0] += 100                                              # 부를 때마다 100초 흐름
            return t[0]
        old = C.O.tree
        C.O.tree = lambda sha, get: [("가도", "tree", "r1"), ("나도", "tree", "r2"), ("다도", "tree", "r3")] if sha == C.O.BRANCH else []
        logs = []
        try:
            found, kinds = C.from_mirror([], set(), get=None, log=logs.append, minutes=3, clock=clock)
        finally:
            C.O.tree = old
        self.assertEqual(found, [])
        self.assertTrue(any("시간 예산" in x for x in logs))          # 다 못 훑어도 멈추지 않고 돌려준다

    def test_waste_ordinance_not_collected(self):
        # 2027-01-02: '폐기'가 폐기물 조례를 잡아 장서 조문 표의 92%가 쓰레기 조례였다
        names = ["가시 폐기물 관리 조례", "가시 음식물류 폐기물 수집 조례", "가시 노후 농기계 조기 폐기 지원 조례", "가시 도서 폐기·제적 규정", "가시 박물관자료 수집 및 관리 조례"]
        tr = {C.O.BRANCH: [("가도", "tree", "r")], "r": [("가시", "tree", "b")], "b": [("훈령", "tree", "k")],
              "k": [(n, "tree", "L") for n in names], "L": [("본문.md", "blob", "x")]}
        rows, old = [], C.O.tree
        C.O.tree = lambda sha, get: tr[sha]
        try:
            found, _ = C.from_mirror(rows, set(), get=lambda u, accept=None: MD, log=lambda *a: None)
        finally:
            C.O.tree = old
        self.assertEqual([f[3] for f in found], names[3:])
        self.assertEqual({r["자치법규명"] for r in rows}, set(names[3:]))

    def test_docs_keep_before_and_budget(self):
        conf = {"문서": [{"기관": "a", "제목": t, "종류": "k", "url": "https://x/" + t} for t in ("원문", "화면", "새것", "늦은것")]}
        b = {"크기": "9", "sha256": "ab", "글자수": "7"}
        before = {"https://x/원문": {"형식": "pdf", **b}, "https://x/화면": {"형식": "html", **b}}
        called, t = [], [0]
        def get(u):
            called.append(u)
            if u.endswith("화면"):
                raise OSError("timed out")
            t[0] += 10000                                            # 이 하나를 받는 데 시간 예산을 다 씀
            return b"%PDF-1.4 x", "application/pdf"
        with tempfile.TemporaryDirectory() as d:
            idx = C.docs(conf, d, get=get, log=lambda *a: None, before=before, clock=lambda: t[0])
        self.assertEqual(called, ["https://x/화면", "https://x/새것"])     # 앞서 받은 원문은 다시 안 받고, 예산이 다 되면 더 안 부름
        self.assertEqual([x["상태"][:2] for x in idx], ["받음", "받음", "받음", "실패"])
        self.assertEqual((idx[0]["sha256"], idx[1]["sha256"], idx[1]["번호"]), ("ab", "ab", 2))
        self.assertIn("시간 예산", idx[3]["상태"])


if __name__ == "__main__":
    unittest.main()


class TManual(unittest.TestCase):
    def test_skip_manual_and_excluded(self):
        """12-14: '손으로'·'제외' 문서는 받지 않고 번호는 그대로."""
        called = []
        def get(u):
            called.append(u)
            return b"%PDF-1.4 x", "application/pdf"
        conf = {"문서": [{"기관": "a", "제목": "가", "종류": "k", "url": "https://x/1", "손으로": "gov-ax-lab archive"},
                         {"기관": "b", "제목": "나", "종류": "k", "url": "https://x/2", "제외": "사용자 결정"},
                         {"기관": "c", "제목": "다", "종류": "k", "url": "https://x/3.pdf"}]}
        with tempfile.TemporaryDirectory() as d:
            idx = C.docs(conf, d, get=get, log=lambda *a: None)
            self.assertEqual(called, ["https://x/3.pdf"])
            self.assertTrue(idx[0]["상태"].startswith("받음(손으로)"))
            self.assertTrue(idx[1]["상태"].startswith("제외"))
            self.assertEqual(idx[2]["번호"], 3)
            self.assertTrue(os.path.exists(os.path.join(d, "003.pdf")))
