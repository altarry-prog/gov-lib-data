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

    def test_skip_done_posts_and_defer_failed_files(self):
        calls = []
        state = {"fail": True}
        def get(u, timeout=90):
            calls.append(u)
            if "board/list" in u:
                return LIST.encode() if "page=1" in u else b""
            if "storageNo=3683" in u and state["fail"]:
                raise RuntimeError("시간 초과")
            if "download" in u:
                return b"%PDF-1.4 fake"
            return READ.encode()
        board = [("시행계획", 9, "boardNo", "menuLevel=2&menuNo=12")]
        import datetime as dt
        d0 = dt.date(2026, 12, 18)
        with tempfile.TemporaryDirectory() as d:
            m = C.run(out=d, get=get, boards=board, log=lambda *a: None, wait=0, today=d0)
            self.assertEqual(m["받은 첨부"], 1)
            self.assertEqual(m["미룬 첨부(실패, 며칠 뒤 다시)"], 1)
            calls.clear()
            C.run(out=d, get=get, boards=board, log=lambda *a: None, wait=0, today=d0 + dt.timedelta(days=1))
            self.assertFalse(any("storageNo=3683" in u for u in calls))   # 최근 실패한 첨부는 미룬다
            state["fail"] = False
            calls.clear()
            m = C.run(out=d, get=get, boards=board, log=lambda *a: None, wait=0, today=d0 + dt.timedelta(days=4))
            self.assertTrue(any("storageNo=3683" in u for u in calls))    # 며칠 뒤 다시 해 본다
            self.assertEqual(m["받은 첨부"], 2)
            calls.clear()
            m = C.run(out=d, get=get, boards=board, log=lambda *a: None, wait=0, today=d0 + dt.timedelta(days=5))
            self.assertFalse(any("board/read" in u for u in calls))   # 첨부를 다 받은 글은 다시 읽지 않는다
            posts = list(csv.DictReader(open(os.path.join(d, "posts.csv"), encoding="utf-8-sig")))
            self.assertEqual(len(posts), 2)   # 예전 줄은 남는다
            self.assertEqual(m["받은 첨부"], 2)


if __name__ == "__main__":
    unittest.main()


def _rec(tag, body):
    return (tag | (len(body) << 20)).to_bytes(4, "little") + body


class THwp(unittest.TestCase):
    """12-15: HWP(한글 5.0) 글자 뽑기, 글자 0 첨부 다시 뽑기(수집-요청 12-14 clip ①)."""
    def test_para_text_records(self):
        txt = "도서관 발전".encode("utf-16-le")
        ctrl = (11).to_bytes(2, "little") + b"\x00" * 14   # 8글자 자리 조절 문자(표 등)는 건너뜀
        raw = _rec(66, b"\x00" * 8) + _rec(C.PARA_TEXT, txt + ctrl + "계획".encode("utf-16-le") + (13).to_bytes(2, "little"))
        self.assertEqual(C.hwp_records_text(raw), "도서관 발전계획")

    def test_hwp5_with_fake_ole_and_bad_file(self):
        import zlib
        sec = _rec(C.PARA_TEXT, "시행계획".encode("utf-16-le"))
        comp = zlib.compressobj(wbits=-15)
        data = comp.compress(sec) + comp.flush()

        class S:
            def __init__(self, b): self.b = b
            def read(self): return self.b

        class Ole:
            def openstream(self, n):
                return S(b"\x00" * 36 + (1).to_bytes(4, "little")) if n == "FileHeader" else S(data)
            def listdir(self):
                return [["FileHeader"], ["BodyText", "Section0"]]
        self.assertEqual(C.hwp5_text(C.OLE + b"rest", ole_open=lambda b: Ole()), "시행계획")
        self.assertEqual(C.hwp5_text(b"not ole"), "")
        self.assertEqual(C.hwp5_text(C.OLE + b"broken"), "")   # 깨진 파일은 빈 글자(멈추지 않음)

    def test_reextract_surrogate_text_is_written(self):
        # 2026-12-15: HWP 글자 속 짝 없는 surrogate 로 파일 쓰기가 멈춰 실행째 실패
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "files"))
            rows = [{"게시판": "종합계획", "글번호": "1", "storageNo": "7", "파일 이름": "a.hwp", "크기": "9", "sha256": "", "글자 수": "0", "상태": "받음"}]
            with open(os.path.join(d, "files.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=C.FIELDS_F)
                w.writeheader()
                w.writerows(rows)
            open(os.path.join(d, "files", "7.hwp"), "wb").write(b"x")
            old = C.text_of
            C.text_of = lambda b, name, tmp, ocr=False, deadline=None: "도서관\ud835계획"
            self.addCleanup(setattr, C, "text_of", old)
            r = C.reextract(out=d, log=lambda *a: None)
            self.assertEqual(r["다시 뽑음"], 1)
            self.assertEqual(open(os.path.join(d, "files", "7.txt"), encoding="utf-8").read(), "도서관계획")
        self.assertEqual(C.clean_text(None), "")

    def test_reextract_only_zero_and_skips_failures(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "files"))
            rows = [{"게시판": "종합계획", "글번호": "1", "storageNo": "1", "파일 이름": "a.hwp", "크기": "9", "sha256": "", "글자 수": "0", "상태": "받음"},
                    {"게시판": "종합계획", "글번호": "1", "storageNo": "2", "파일 이름": "b.pdf", "크기": "9", "sha256": "", "글자 수": "50", "상태": "받음"},
                    {"게시판": "종합계획", "글번호": "1", "storageNo": "3", "파일 이름": "c.hwp", "크기": "9", "sha256": "", "글자 수": "0", "상태": "받음"},
                    {"게시판": "종합계획", "글번호": "1", "storageNo": "4", "파일 이름": "d.hwp", "크기": "0", "sha256": "", "글자 수": "0", "상태": "실패: 망"}]
            with open(os.path.join(d, "files.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=C.FIELDS_F)
                w.writeheader()
                w.writerows(rows)
            for n in ("1.hwp", "3.hwp"):
                open(os.path.join(d, "files", n), "wb").write(b"x")
            seen = []
            old = C.text_of
            def fake(b, name, tmp, ocr=False, deadline=None):
                seen.append(name)
                if name == "c.hwp":
                    raise RuntimeError("깨짐")   # 한 파일 실패해도 끝까지
                return "뽑은 글자"
            C.text_of = fake
            self.addCleanup(setattr, C, "text_of", old)
            r = C.reextract(out=d, log=lambda *a: None)
            self.assertEqual(seen, ["a.hwp", "c.hwp"])
            self.assertEqual((r["다시 뽑음"], r["아직 0"]), (1, 1))
            out = {x["storageNo"]: x["글자 수"] for x in csv.DictReader(open(os.path.join(d, "files.csv"), encoding="utf-8-sig"))}
            self.assertEqual((out["1"], out["2"], out["3"]), ("5", "50", "0"))
            self.assertTrue(os.path.exists(os.path.join(d, "files", "1.txt")))
