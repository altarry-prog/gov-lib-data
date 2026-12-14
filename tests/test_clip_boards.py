import csv, json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import clip_boards as C  # noqa: E402

LIST = ('<a href="https://www.clip.go.kr:443/base/board/read?boardManagementNo=9&amp;boardNo=1839&amp;page=1">'
        '<a href="/base/board/read?boardManagementNo=9&boardNo=36">')
READ = ('<article class="basic-view"><h3 class="basic-view__top__title">제4차 도서관발전종합계획 2025년도 시행계획</h3>'
        '<li><strong>작성일</strong> : 2025.03.24</li><p>본문 내용</p>'
        '<div class="basic-view__file"><ul><li><a href="https://www.clip.go.kr:443/download/BASIC_ATTACH?storageNo=3686" download '
        'title="요약본.pdf">요약본.pdf</a></li><li><a href="https://www.clip.go.kr:443/download/BASIC_ATTACH?storageNo=3683" download '
        'title="전체본.zip">전체본.zip</a></li></ul></div></article>')


class T(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(C.list_posts(LIST, 9, "boardNo"), ["1839", "36"])
        title, date, body, files = C.read_post(READ)
        self.assertEqual(title, "제4차 도서관발전종합계획 2025년도 시행계획")
        self.assertEqual(date, "2025.03.24")
        self.assertIn("본문 내용", body)
        self.assertNotIn("요약본.pdf", body)
        self.assertEqual(files, [("3686", "요약본.pdf"), ("3683", "전체본.zip")])

    def test_run_resume_and_skip_failures(self):
        calls = []
        def get(u, timeout=90):
            calls.append(u)
            if "board/list" in u:
                return LIST.encode() if "page=1" in u else b""
            if "boardNo=36" in u:
                raise RuntimeError("망 오류")   # 글 하나 실패해도 끝까지 간다
            if "storageNo=3683" in u:
                raise RuntimeError("시간 초과")  # 첨부 하나 실패도 건너뛴다
            if "download" in u:
                return b"%PDF-1.4 fake"
            return READ.encode()
        board = [("시행계획", 9, "boardNo", "menuLevel=2&menuNo=12")]
        with tempfile.TemporaryDirectory() as d:
            m = C.run(out=d, get=get, boards=board, log=lambda *a: None, wait=0)
            self.assertEqual(m["받은 첨부"], 1)
            self.assertEqual(m["상태"], "일부")
            posts = list(csv.DictReader(open(os.path.join(d, "posts.csv"), encoding="utf-8-sig")))
            self.assertEqual([p["상태"][:2] for p in posts], ["받음", "실패"])
            self.assertTrue(os.path.exists(os.path.join(d, "files", "3686.pdf")))
            n = sum("storageNo=3686" in u for u in calls)
            C.run(out=d, get=get, boards=board, log=lambda *a: None, wait=0)
            self.assertEqual(sum("storageNo=3686" in u for u in calls), n)   # 받은 첨부는 다시 안 받음
            self.assertIn("3686", json.load(open(os.path.join(d, "_state.json"), encoding="utf-8"))["받은 첨부"])


if __name__ == "__main__":
    unittest.main()
