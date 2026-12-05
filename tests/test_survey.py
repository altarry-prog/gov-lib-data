import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import survey as s


def row(pk, kind, name, cls="문화관광 - 문화예술"):
    return {"목록유형": kind, "목록명": name, "기관명": "문화체육관광부", "분류체계": cls, "목록 URL": f"https://www.data.go.kr/data/{pk}/fileData.do"}


class TSurvey(unittest.TestCase):
    def test_counts(self):
        rows = [row("1", "STD", "전국도서관표준데이터"), row("2", "STD", "전국박물관미술관정보표준데이터"),
                row("3", "API", "공연정보 조회"), row("4", "FILE", "주차장 현황", "교통물류")]
        out, cnt, org = s.survey(rows, {"1"}, "2026-11-30")
        self.assertEqual(cnt[("전체", "STD")], 2)
        self.assertEqual([x["지금"] for x in out if x["pk"] == "1"], ["표준 수집중"])
        self.assertNotIn("4", [x["pk"] for x in out])


class TAutoStd(unittest.TestCase):
    def test_auto_add(self):
        import json, tempfile
        out = [{"유형": "STD", "문화 판정": "목록명", "pk": "9001", "목록명": "전국공연장표준데이터"},
               {"유형": "STD", "문화 판정": "목록명", "pk": "9002", "목록명": "전국문화재주차장표준데이터"},
               {"유형": "STD", "문화 판정": "분류체계만", "pk": "9003", "목록명": "전국버스정류장표준데이터"},
               {"유형": "FILE", "문화 판정": "목록명", "pk": "9004", "목록명": "어느시 도서관 현황"},
               {"유형": "STD", "문화 판정": "목록명", "pk": "1", "목록명": "전국도서관표준데이터"}]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            json.dump({"sets": [{"pk": "1", "name": "전국도서관표준데이터"}]}, open(p, "w", encoding="utf-8"))
            got = s.auto_add_std(p, out, "2026-12-04", log=lambda *a: None)
            self.assertEqual(got, ["전국공연장표준데이터"])   # 주차장·분류만·파일·이미 있는 것은 빼고
            self.assertEqual(s.auto_add_std(p, out, "2026-12-05", log=lambda *a: None), [])   # 두 번 넣지 않음


if __name__ == "__main__":
    unittest.main()
