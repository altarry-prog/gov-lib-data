import csv
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import agency_reports as ar  # noqa: E402

KP_LIST = """<ul class="fz-list"><li class="fz-list-th"><div class="fz-num">번호</div></li>
<li class=""> <div class="fz-num"> 142 </div> <div class="fz-subject"> <a href='/p/g3_1/148?page=1' class='list-subject'>2025 출판산업 실태조사(2024년 기준)</a> </div>
<div class="fz-writer sv-empty-writer"><span class="sv_member">미래그림팀</span></div> <div class="fz-date">26.08.27.</div> <div class="fz-hit">7770</div> </li>
<li class=""> <div class="fz-num"> 141 </div> <div class="fz-subject"> <a href='/p/g3_1/142?page=1' class='list-subject'>[조사연구 2024-05] 2024 지역서점 실태조사</a> </div>
<div class="fz-writer"><span class="sv_member">홍길동</span></div> <div class="fz-date">24.11.25.</div> </li></ul>"""
KP_DETAIL = """<p>연락처: 063-000-0000</p><p>이메일: someone@kpipa.or.kr</p><section id="bo_v_file"><ul><li>
<a href="/p/download/g3_1/142/0/" class="view_file_download"> <strong>보고서 2024 지역서점 실태조사(홍길동).pdf</strong> (77.1K) </a></li>
<li><a href="https://e.kpipa.or.kr/common/fileDown.do?file_url=%2Fupload%2F2022%2F1.hwp&amp;file_nm=%ED%99%8D%EA%B8%B8%EB%8F%99.hwp" class="view_file_download"> <strong>예전 보고서(홍길동).hwp</strong> </a></li></ul></section>"""
KC_LIST = """<ul class="thumbnaillist mb20"> <li> <div class="thumbnaillist_img"><img src="/x.jpg" alt="썸네일" /></div>
<a href="javascript:contentsView('e7a13293d5db446e9a6d331e103ae2e7')" class="thumbnaillist_txt"> <dl class="name"> <dt>카테고리</dt> <dd>관광</dd> </dl>
<h4> K-뷰티 관광 현황 및 정책 추진 방안 </h4> <div class="text"> &lt;연구배경&gt; 요약 </div>
<dl class="name"> <dt>저자</dt> <dd>이원희,김진영</dd> <dt>작성일</dt> <dd>2026-11-06</dd> <dt>발간년도</dt> <dd>2026</dd>
<dt>첨부파일</dt> <dd> <button type="button" data-id="60B1CD5A1D1821D2E06338DA16AC41F7" data-board="2" data-contents="e7a1" class="krds-btn"> 미리보기</button> </dd> </dl>
<dl class="name"> <dt>구분</dt> <dd>정책과제</dd> </dl> </a> </li>
<li> <div class="thumbnaillist_img"><img src="/y.png" alt="썸네일" /></div> <a href="javascript:contentsView('2_1224')" class="thumbnaillist_txt"> <dl class="name"> <dt>카테고리</dt> <dd>문화</dd> </dl>
<h4> 성평등 문화정책 현황 및 발전방안 </h4> <dl class="name"> <dt>작성일</dt> <dd>2019-01-24</dd> </dl> </a> </li> </ul>"""


def fake(boom=()):
    def get(u, data=None):
        if any(b in u for b in boom):
            raise OSError("연결 끊김")
        if "kpipa" in u:
            if "/p/g3_1?page=1" in u:
                return KP_LIST
            if "/p/g3_1/142" in u:
                return KP_DETAIL
            if "/p/g3_1/148" in u:
                return "<p>첨부 없음</p>"
            return "<ul></ul>"
        if "kcti" in u and "boardContentsView" in u:
            return "<a onclick=\"showData('/commonfile/fileidDownLoad.do?file_id=F2_1_1224&board_id=2&contents_id=2_1224')\">미리보기</a>"
        if "kcti" in u:
            return KC_LIST if data and data["miv_pageNo"] == "1" else "<ul></ul>"
        raise AssertionError(u)
    return get


def read(p):
    return list(csv.DictReader(open(p, encoding="utf-8-sig")))


class T(unittest.TestCase):
    def test_both_sources_no_person(self):
        with tempfile.TemporaryDirectory() as d:
            meta = ar.run(out=d, get=fake(), log=lambda *a: None, wait=0)
            kp = read(os.path.join(d, "kpipa.csv"))
            self.assertEqual(len(kp), 2)
            r142 = next(r for r in kp if r["글ID"] == "142")
            self.assertEqual(r142["날짜"], "2024-11-25")
            self.assertIn("https://www.kpipa.or.kr/p/download/g3_1/142/0/", r142["첨부주소"])
            self.assertEqual(r142["첨부형식"], "hwp pdf")
            self.assertIn("e.kpipa.or.kr/common/fileDown.do?file_url=", r142["첨부주소"])
            self.assertNotIn("file_nm", r142["첨부주소"])
            kc = read(os.path.join(d, "kcti.csv"))
            old = next(r for r in kc if r["글ID"] == "2_1224")
            self.assertIn("file_id=F2_1_1224", old["첨부주소"])
            self.assertEqual(kc[0]["제목"], "K-뷰티 관광 현황 및 정책 추진 방안")
            self.assertEqual(kc[0]["분류"], "관광")
            self.assertIn("file_id=60B1CD5A1D1821D2E06338DA16AC41F7", kc[0]["첨부주소"])
            for f in ("kpipa.csv", "kcti.csv", "meta.json"):
                t = open(os.path.join(d, f), encoding="utf-8-sig").read()
                for bad in ("홍길동", "이원희", "미래그림팀", "063-000", "@kpipa", "연구배경"):
                    self.assertNotIn(bad, t)
            self.assertEqual(meta["상태"], "완료")

    def test_network_error_does_not_stop(self):
        with tempfile.TemporaryDirectory() as d:
            meta = ar.run(out=d, get=fake(boom=("/p/g3_1/142", "/p/g3_2")), log=lambda *a: None, wait=0)
            self.assertEqual(meta["상태"], "일부")
            kp = read(os.path.join(d, "kpipa.csv"))
            self.assertEqual(len(kp), 2)              # 글 화면이 끊긴 글도 목록에는 남는다
            self.assertEqual(meta["원천"]["kcti"]["건수"], 2)  # 다른 기관은 그대로 받는다
            # 다음 실행에서 첨부가 빈 글만 다시 본다
            meta2 = ar.run(out=d, get=fake(), log=lambda *a: None, wait=0)
            r142 = next(r for r in read(os.path.join(d, "kpipa.csv")) if r["글ID"] == "142")
            self.assertTrue(r142["첨부주소"])
            self.assertEqual(meta2["상태"], "완료")


if __name__ == "__main__":
    unittest.main()
