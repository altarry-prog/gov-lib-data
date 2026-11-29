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


if __name__ == "__main__":
    unittest.main()
