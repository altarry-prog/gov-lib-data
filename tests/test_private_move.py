import json, os, shutil, sys, tempfile, unittest, datetime as dt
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


if __name__ == "__main__":
    unittest.main()
