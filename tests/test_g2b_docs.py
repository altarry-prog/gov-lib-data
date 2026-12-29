import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import g2b_docs as G  # noqa: E402

H = G.HOST


def table(d, name, rows):
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(d, name), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


class TG2bDocs(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.src, self.out = os.path.join(self.t.name, "src"), os.path.join(self.t.name, "out")
        os.mkdir(self.src)
        table(self.src, "bid-2020.csv", [
            {"_id": "A1-000", "bidNtceNo": "A1", "bidNtceNm": "가 사업", "ntceSpecDocUrl1": H + "a", "ntceSpecFileNm1": "공고.pdf", "ntceSpecDocUrl2": H + "b", "ntceSpecFileNm2": "제안.pdf"},
            {"_id": "Z9-000", "bidNtceNo": "Z9", "bidNtceNm": "딴 사업", "ntceSpecDocUrl1": H + "z", "ntceSpecFileNm1": "z.pdf"}])
        table(self.src, "prespec-2020.csv", [{"bidNtceNoList": "Q0,A1", "prdctClsfcNoNm": "가 사업", "specDocFileUrl1": H + "s", "specDocFileUrl2": "http://example.com/x"}])

    def tearDown(self):
        self.t.cleanup()

    def go(self, get, nos=("A1",)):
        return G.run(list(nos), self.out, self.src, get=get, today="2026-12-29", log=lambda *_: None, wait=0, ocr=False)

    def files(self):
        with open(os.path.join(self.out, "files.csv"), encoding="utf-8-sig", newline="") as f:
            return {r["주소"][len(H):]: r["상태"] for r in csv.DictReader(f)}

    def test_only_listed_and_only_g2b(self):
        self.assertEqual([a[5] for a in G.attachments(["A1"], self.src)], [H + "a", H + "b", H + "s"])

    def test_network_error_goes_on_and_next_run_fills(self):
        asked = []

        def get(u):
            asked.append(u)
            if u.endswith("a"):
                raise RuntimeError("Connection reset by peer")
            return b"<html>\xec\x98\xa4\xeb\xa5\x98</html>" if u.endswith("b") else b"PK\x03\x04" + b"0" * 30
        m = self.go(get, ("A1", "없음1"))
        self.assertEqual((m["상태"], m["받은 첨부"], m["첨부"], m["첨부 주소를 못 찾은 공고"]), ("일부", 1, 3, ["없음1"]))
        self.assertEqual([v.split(":")[0] for v in self.files().values()], ["실패", "실패", "받음"])
        asked.clear()
        m = self.go(lambda u: asked.append(u) or b"PK\x03\x04" + b"1" * 30)
        self.assertEqual((m["상태"], asked), ("성공", [H + "a", H + "b"]))   # 받은 것은 다시 묻지 않음

    def test_all_down(self):
        def get(u):
            raise RuntimeError("timed out")
        self.assertEqual(self.go(get)["상태"], "실패")

    def test_kind(self):
        self.assertEqual([G.kind(b"%PDF-1.4"), G.kind(G.C.OLE + b"x", "가.hwp"), G.kind(b"PK\x03\x04", "나.hwpx"), G.kind(b"  <!DOCTYPE html>"), G.kind(b"")], [".pdf", ".hwp", ".hwpx", "", ""])

    def test_private(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        with open(os.path.join(root, "catalog", "private_move.json"), encoding="utf-8") as f:
            self.assertIn("data/g2b_docs", json.load(f)["더 옮길 자료"])


if __name__ == "__main__":
    unittest.main()
