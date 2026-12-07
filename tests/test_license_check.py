import csv, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import license_check as L


class T(unittest.TestCase):
    def test_kind(self):
        self.assertEqual(L.kind_of("공공저작물 : 출처표시, 상업적 이용금지, 변경금지 (제 4유형)"), "4")
        self.assertEqual(L.kind_of("공공누리 제3유형(출처표시+변경금지)"), "3")
        self.assertEqual(L.kind_of("이용허락범위 제한 없음"), "제한 없음")
        self.assertEqual(L.kind_of("각 원천 기관 이용조건을 따른다"), "확인 필요")

    def test_run_portal_and_network_error(self):
        with tempfile.TemporaryDirectory() as d:
            for name, src, files in (("a", "https://www.data.go.kr/data/15000001/openapi.do", ["list.csv"]),
                                     ("b", "https://www.data.go.kr/data/15000002/openapi.do", []),
                                     ("c", "https://kosis.kr", ["by_sigungu.csv"])):
                os.makedirs(os.path.join(d, "data", name))
                json.dump({"자료": name, "원천": src, "이용조건": "각 원천 기관 이용조건을 따른다"}, open(os.path.join(d, "data", name, "meta.json"), "w", encoding="utf-8"))
                for f in files:
                    open(os.path.join(d, "data", name, f), "w").write("x")
            def get(u, timeout=25):
                if "15000002" in u:
                    raise OSError("끊김")
                return '<script>{"license":{"name":"공공저작물 : 출처표시, 변경금지 (제 3유형)"}}</script>'
            out = os.path.join(d, "cat")
            rows = L.run([("t", d)], out_dir=out, get=get, delay=0, log=lambda *a: None, wait=0)
            by = {r["자료id"]: r for r in rows}
            self.assertEqual(by["data/a"]["유형"], "3")
            self.assertEqual(by["data/a"]["조치"], "공개 정리본·집계 빼기")
            self.assertEqual(by["data/b"]["유형"], "확인 필요")        # 망 오류는 그 건만 '확인 필요', 끝까지 감
            self.assertEqual(by["data/c"]["조치"], "이용조건 확인 뒤 판단")
            self.assertTrue(os.path.exists(os.path.join(out, "license_check.md")))
            self.assertEqual(json.load(open(os.path.join(out, "license_portal.json")))["15000002"], "읽기 실패")


if __name__ == "__main__":
    unittest.main()
