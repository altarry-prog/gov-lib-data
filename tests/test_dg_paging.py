"""2026-12-23: 명세와 다른 쪽 변수로 첫 쪽만 받던 것, 오류 답·머리글 줄을 자료로 세던 것, 한 번 다시 받기. 값은 모두 지어낸 것."""
import csv
import datetime as dt
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import culture_api as C  # noqa: E402
import dg_auto as D  # noqa: E402

HEAD = ["항목명(국문)", "항목명(영문)", "항목크기", "항목구분", "샘플데이터", "항목설명"]
KEYROW = ["인증키", "serviceKey", "100", "필", "-", "인증키"]
OK = "<header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE</resultMsg></header>"


def row(ko, en):
    return [ko, en, "4", "필", "1", ko]


def table_spec(pk, *rows, tail="getX"):
    """화면에 요청 변수 표만 있고 스웨거가 없는 명세."""
    return {"pk": pk, "주소 후보": [f"https://apis.data.go.kr/1/svc{pk}", f"https://apis.data.go.kr/1/svc{pk}/{tail}"], "기능": [], "명세": [],
            "표": [{"머리": HEAD, "줄": [KEYROW, *rows]}, {"머리": HEAD, "줄": [row("결과코드", "resultCode"), row("쪽", "pageNo"), row("수", "numOfRows")]}]}


def xml(items, total=None, name="totalCount"):
    body = "".join("<item>" + "".join(f"<{k}>{v}</{k}>" for k, v in it.items()) + "</item>" for it in items)
    t = f"<{name}>{total}</{name}><pageNo>1</pageNo>" if total is not None else ""
    return f"<response>{OK}<body><items>{body}</items>{t}</body></response>"


def q(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def job(**kw):
    return dict({"id": "1-1-x", "name": "시험", "kind": "facility", "key": "ZZ_KEY", "src": "s", "url": "https://e/x",
                 "page": ("pageNo", "numOfRows", 1000), "max_pages": 50, "grow": True}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(os.environ, {"ZZ_KEY": "ZZSECRET", "DATA_GO_KR_KEY": "ZZSECRET"}), mock.patch.object(C.time, "sleep", lambda *_: None)):
            p.start()
            self.addCleanup(p.stop)


class Plan(Base):
    def page(self, spec, i=0):
        setup, need = D.plan(D.operations(spec)[i])
        return (*setup["page"][:2], setup["page_base"]), need

    def test_names_come_from_page_table(self):
        self.assertEqual(self.page(table_spec("1", row("페이지 번호", "currentPage"), row("한 페이지 결과 수", "perPage"))), (("currentPage", "perPage", 1), []))
        self.assertEqual(self.page(table_spec("1", row("페이지 번호", "pageIndex"), row("한 페이지 결과 수", "pageUnit"))), (("pageIndex", "pageUnit", 1), []))

    def test_page_index_that_means_size(self):
        # 보령·괴산: pageIndex 가 한 쪽 결과 수, firstIndex 가 쪽 번호
        self.assertEqual(self.page(table_spec("1", row("한 페이지 결과 수", "pageIndex"), row("페이지 번호", "firstIndex")))[0], ("firstIndex", "pageIndex", 1))
        # 설명이 그렇게 적혀 있지 않으면 짐작하지 않는다
        self.assertEqual(self.page(table_spec("1", row("페이지 번호", "pageIndex"), row("시작 번호", "firstIndex")))[0], ("pageNo", "numOfRows", 1))

    def test_zero_based_first_page(self):
        self.assertEqual(self.page(table_spec("1", row("페이지 크기(기본10)", "pageSize"), row("시작 페이지(기본0)", "startPage")))[0], ("startPage", "pageSize", 0))
        self.assertEqual(self.page(table_spec("1", row("페이지 크기(기본10)", "pageSize"), row("시작 페이지(기본 1)", "startPage")))[0], ("startPage", "pageSize", 1))

    def test_required_page_names_are_not_missing(self):
        op = {"url": "https://x/y", "req": [{"이름": "pageIndex", "구분": "필수", "설명": "한 페이지 결과 수"}, {"이름": "firstIndex", "구분": "필수", "설명": "페이지 번호"},
                                             {"이름": "kind", "구분": "필수"}]}
        self.assertEqual(D.plan(op)[1], ["kind"])

    def test_sibling_names_need_evidence_in_answer(self):
        def spec(ans):
            return {"기능": [{"주소": "http://o.kr/a", "기능": "가", "요청": [{"이름": "PageNo", "구분": "필수", "설명": "페이지번호"}, {"이름": "numOfrows", "구분": "필수", "설명": "한 페이지 결과 수"}]}],
                    "명세": [{"주소": "apis.data.go.kr/1/s", "경로": [{"경로": "/b", "방식": "GET", "요청": [], "응답": [{"이름": n} for n in ans]}]}]}
        self.assertEqual(self.page(spec(["PageNo", "numOfrows", "nm"]), 1), (("PageNo", "numOfrows", 1), []))   # 대소문자 그대로
        self.assertEqual(self.page(spec(["nm"]), 1), (("pageNo", "numOfRows", 1), []))

    def test_plain_specs_unchanged(self):
        self.assertEqual(self.page({"주소 후보": ["https://apis.data.go.kr/1/s/getX"]})[0], ("pageNo", "numOfRows", 1))
        self.assertEqual(self.page(table_spec("1", row("페이지 번호", "pageNo"), row("한 페이지 결과 수", "numOfRows")))[0], ("pageNo", "numOfRows", 1))


class Xml(Base):
    def test_header_groups_are_not_rows(self):
        self.assertEqual(C.xml_items(xml([{"nm": "가", "addr": "나"}], 1)), [{"nm": "가", "addr": "나"}])
        err = C.xml_items("<r><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg><returnAuthMsg>DATABASE ERROR</returnAuthMsg></cmmMsgHeader></r>")
        self.assertIn("DATABASE ERROR", C.error_text(err))   # 자료가 없으면 오류 문구를 읽게 돌려준다

    def test_nested_photo_list_keeps_the_row(self):
        t = ("<r><items><item><nm>가</nm><desc>나</desc><imgList><img><imgUrl>u1</imgUrl><n>1</n></img><img><imgUrl>u2</imgUrl><n>2</n></img></imgList></item>"
             "<item><nm>다</nm><desc>라</desc><imgList/></item></items></r>")
        got = C.xml_items(t)
        self.assertEqual([r["nm"] for r in got], ["가", "다"])
        self.assertIn("u2", got[0]["imgList"])

    def test_total_from_envelope_only(self):
        self.assertEqual(C.xml_total(xml([{"nm": "가", "a": "나"}], 7, "totCnt")), 7)
        self.assertIsNone(C.xml_total("<r><items><item><nm>가</nm><totCnt>9</totCnt></item></items></r>"))
        self.assertEqual(C.total_count({"response": {"header": {}, "body": {"totalRows": "12", "items": []}}}), 12)
        self.assertIsNone(C.total_count({"data": [{"totalRows": 5}]}))


class Repeat(Base):
    A = [{"nm": f"n{i}", "a": "x"} for i in range(4)]

    def run_with(self, get, **kw):
        return C.run_job(job(**kw), get=get, log=lambda *_: None)

    def test_same_page_without_total_is_partial(self):
        r = self.run_with(lambda u: xml(self.A))
        self.assertEqual((r["상태"], len(r["rows"])), ("일부", 4))
        self.assertIn(C.STUCK, r["비고"])

    def test_same_page_with_complete_total_is_success(self):
        r = self.run_with(lambda u: json.dumps({"items": self.A, "totalCount": 4}))
        self.assertEqual(r["상태"], "성공")
        ten = [{"nm": f"n{i}", "a": "x"} for i in range(10)]   # 첫 쪽이 딱 떨어지면 한 쪽 더 보고, 같은 쪽이면 끝
        r = self.run_with(lambda u: xml(ten, 10))
        self.assertEqual((r["상태"], len(r["rows"])), ("성공", 10))

    def test_same_page_with_larger_total_is_partial(self):
        self.assertEqual(self.run_with(lambda u: xml(self.A, 30))["상태"], "일부")

    def test_sliding_by_one_row_is_detected(self):
        all_rows = [{"nm": f"n{i}", "a": "x"} for i in range(20)]
        r = self.run_with(lambda u: xml(all_rows[int(q(u)["pageNo"]) - 1:][:5], 20))
        self.assertEqual((r["상태"], len(r["rows"])), ("일부", 5))
        self.assertIn("줄 번호", r["비고"])

    def test_small_pages_reach_total(self):
        rows = [{"nm": f"n{i}", "a": "x"} for i in range(730)]   # 쪽마다 10줄, 73쪽(기본 한도 50쪽보다 많음)
        def get(u):
            p = int(q(u)["pageNo"])
            return xml(rows[(p - 1) * 10:p * 10], 730)
        r = self.run_with(get)
        self.assertEqual((r["상태"], len(r["rows"]), r["전체건수"]), ("성공", 730, 730))

    def test_quota_error_midway_is_partial_and_network_error_keeps_rows(self):
        rows = [{"nm": f"n{i}", "a": "x"} for i in range(5)]
        limit = "<r><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg><returnAuthMsg>LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR</returnAuthMsg></cmmMsgHeader></r>"
        r = self.run_with(lambda u: xml(rows) if q(u)["pageNo"] == "1" else limit)
        self.assertEqual((r["상태"], len(r["rows"]), r["다음쪽"]), ("일부", 5, 2))
        def broken(u):
            if q(u)["pageNo"] == "1":
                return xml(rows)
            raise OSError("timed out ZZSECRET")
        r = self.run_with(broken)
        self.assertEqual((r["상태"], len(r["rows"])), ("일부", 5))
        self.assertNotIn("ZZSECRET", r["비고"])

    def test_blank_and_wrapped_rows(self):
        self.assertEqual(self.run_with(lambda u: json.dumps({"items": [{"item": ""}], "totalCount": 0}))["상태"], "실패")
        r = self.run_with(lambda u: json.dumps({"items": [{"item": {"nm": "가", "a": "나"}}], "totalCount": 1}))
        self.assertEqual(r["rows"], [{"nm": "가", "a": "나"}])


class Envelope(unittest.TestCase):
    def test_error_only_wider(self):
        self.assertIn("DATABASE ERROR", D.error_only([{"errMsg": "SERVICE ERROR", "returnAuthMsg": "DATABASE ERROR", "returnReasonCode": "102"}]))
        self.assertIn("인증실패", D.error_only([{"numOfRows": "10", "pageNo": "1", "resultCode": "99", "resultMsg": "인증실패", "totalCnt": ""}]))
        self.assertEqual(D.cause("원천 오류: 99 인증실패"), "권한·신청")
        self.assertEqual(D.cause("원천 오류: 102 SERVICE ERROR DATABASE ERROR"), "원천 서버 오류")
        self.assertIsNotNone(D.error_only([{"nm": "", "addr": None}]))   # 모두 빈 줄
        self.assertIsNone(D.error_only([{"resultCode": "00", "nm": ""}, {"nm": "가"}]))


def write(folder, head, rows, meta=None):
    os.makedirs(folder)
    with open(os.path.join(folder, "list.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    with open(os.path.join(folder, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([["시도", "시군구", "값"], ["", "", 2], ["경기도", "부천시", len(rows) - 2]])
    with open(os.path.join(folder, "meta.json"), "w", encoding="utf-8") as f:
        json.dump({"상태": "성공", "건수": len(rows), "받은건수": len(rows), "시군구수": 2, "필드": head, "남긴칸": head, **(meta or {})}, f, ensure_ascii=False)


class Sweep(unittest.TestCase):
    def test_header_rows_removed_once_and_real_rows_kept(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "1-1-a")
            write(f, ["nm", "resultCode", "resultMsg"], [["", "00", "OK"], ["가", "", ""], ["나", "", ""], ["", "00", "OK"]])
            state = {"1-1-a": {"상태": "성공", "건수": 4}}
            self.assertEqual(D.sweep(state, d, "2026-12-23", log=lambda *_: None), (0, 1))
            self.assertEqual(C.load_rows(f), [{"nm": "가"}, {"nm": "나"}])
            m = json.load(open(os.path.join(f, "meta.json"), encoding="utf-8"))
            self.assertEqual((m["건수"], m["받은건수"], m["시군구수"], state["1-1-a"]["건수"]), (2, 2, 1, 2))
            self.assertNotIn("\r\n,,", open(os.path.join(f, "by_sigungu.csv"), encoding="utf-8-sig", newline="").read())
            self.assertEqual(D.sweep(state, d, "2026-12-24", log=lambda *_: None), (0, 0))

    def test_junk_only_when_no_data(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "1-1-err"), ["errMsg", "returnAuthMsg"], [["SERVICE ERROR", "DATABASE ERROR"]])
            write(os.path.join(d, "1-2-blank"), [], [[]], {"건수": 1, "받은건수": 1, "필드": ["item"]})
            write(os.path.join(d, "1-3-real"), ["resultMsg", "nm"], [["OK", ""], ["", "가"]])
            write(os.path.join(d, "1-4-hidden"), [], [[]], {"건수": 30, "받은건수": 30, "필드": ["item"]})
            write(os.path.join(d, "2-1-other"), ["errMsg"], [["SERVICE ERROR"]])   # 다른 조각 몫
            state = {"1-1-err": {"상태": "성공", "건수": 1}}
            self.assertEqual(D.sweep(state, d, "2026-12-23", mine={"1"}, log=lambda *_: None)[0], 2)
            self.assertEqual(sorted(os.listdir(d)), ["1-3-real", "1-4-hidden", "2-1-other"])
            self.assertEqual((state["1-1-err"]["상태"], state["1-1-err"]["건수"]), ("실패", 0))

    def test_no_derivative_license_also_removes_gz(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "1-1-a")
            write(f, ["nm"], [["가"]])
            os.rename(os.path.join(f, "list.csv"), os.path.join(f, "list.csv.gz"))
            self.assertTrue(D.apply_license(f, "변경금지 (제 4유형)"))
            self.assertEqual(os.listdir(f), ["meta.json"])


class Retry(Base):
    ID = "1-1-getX"

    def go(self, d, get, day, **kw):
        cat = os.path.join(d, "cat.json")
        os.makedirs(os.path.join(d, "specs"), exist_ok=True)
        json.dump(table_spec("1", row("페이지 번호", "currentPage"), row("한 페이지 결과 수", "perPage")), open(os.path.join(d, "specs", "1.json"), "w"))
        json.dump({"목록": [{"pk": "1", "이름": "시험"}]}, open(cat, "w"))
        out = os.path.join(d, "out")
        D.run(out=out, specs=os.path.join(d, "specs"), cat=cat, get=get, log=lambda *_: None, today=dt.date.fromisoformat(day), licenses="/없음",
              retry={self.ID: "묶음1"}, **kw)
        return json.load(open(os.path.join(out, "_state.json"), encoding="utf-8"))[self.ID]

    def seed(self, d, n):
        out = os.path.join(d, "out")
        write(os.path.join(out, self.ID), ["nm"], [[f"옛{i}"] for i in range(n)])
        json.dump({self.ID: {"상태": "성공", "건수": n, "수집일": "2026-12-20"}}, open(os.path.join(out, "_state.json"), "w"))
        return os.path.join(out, self.ID)

    @staticmethod
    def source(n):
        calls = []
        def get(u):
            p = q(u)
            calls.append(p)
            a, b = int(p["currentPage"]), int(p["perPage"])
            return json.dumps({"response": {"body": {"totalRows": n, "items": [{"nm": f"새{i}", "a": "x"} for i in range(n)][(a - 1) * b:a * b]}}})
        return get, calls

    def test_refetched_once_with_spec_names(self):
        with tempfile.TemporaryDirectory() as d:
            f = self.seed(d, 20)
            get, calls = self.source(33)
            rec = self.go(d, get, "2026-12-23")   # 30일이 안 됐지만 묶음에 있으니 다시
            self.assertEqual((rec["상태"], rec["건수"], rec["다시"]), ("성공", 33, "묶음1"))
            self.assertEqual((calls[0]["currentPage"], calls[0]["perPage"]), ("1", "1000"))
            self.assertNotIn("pageNo", calls[0])
            self.assertEqual(len(C.load_rows(f)), 33)
            n = len(calls)
            self.go(d, get, "2026-12-23")         # 같은 날 또 돌아도 한 번만
            self.assertEqual(len(calls), n)

    def test_failed_or_smaller_refetch_keeps_good_rows(self):
        def down(u):
            raise OSError("HTTP Error 500")
        for get, want in ((down, "실패"), (lambda u: json.dumps({"items": [{"nm": "새", "a": "x"}]}), "일부")):
            with tempfile.TemporaryDirectory() as d:
                f = self.seed(d, 20)
                self.assertEqual(self.go(d, get, "2026-12-23")["상태"], want)
                self.assertEqual(len(C.load_rows(f)), 20)

    def test_smaller_page_size_when_1000_refused(self):
        def get(u):
            p = q(u)
            if int(p["perPage"]) > 100:
                return "<r><h><resultCode>10</resultCode><resultMsg>INVALID_REQUEST_PARAMETER_ERROR</resultMsg></h></r>"
            return json.dumps({"totalRows": 2, "items": [{"nm": "가", "a": "1"}, {"nm": "나", "a": "2"}]})
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.go(d, get, "2026-12-23")["건수"], 2)

    def test_settled_partial_waits(self):
        day = dt.date(2026, 12, 23)
        self.assertTrue(D.fresh({"상태": "일부", "수집일": "2026-12-22", "비고": C.STUCK}, day))
        self.assertFalse(D.fresh({"상태": "일부", "수집일": "2026-12-22", "비고": "3쪽에서 끊김 / 전체 건수보다 적음"}, day))
        self.assertFalse(D.fresh({"상태": "일부", "수집일": "2026-12-15", "비고": C.STUCK}, day))


class Catalog(unittest.TestCase):
    """저장소에 있는 목록·명세 그대로 점검."""

    def test_retry_ids_exist_and_are_callable(self):
        ok = {}
        for it in D.load_catalog():
            sp = None if it.get("제외") else D.load_spec(it["pk"])
            for i, op in enumerate(D.operations(sp) if sp else []):
                setup, need = D.plan(op)
                need = [n for n in need if n not in (it.get("고정 변수") or {})]   # run 과 같은 차례: catalog 의 고정 값, 남은 것이 연도 하나면 해마다 부른다
                ok[D.job_for(it, op, i, setup, 1)["id"]] = [] if len(need) == 1 and D.YEARP.fullmatch(need[0]) else need
        off = {str(x["pk"]) for x in D.load_catalog() if x.get("제외")}   # 나중에 제외로 바뀐 API 는 어차피 부르지 않는다
        for k in D.load_retry():
            if k.split("-")[0] not in off:
                self.assertEqual(ok.get(k), [], k)

    def test_personal_columns_dropped(self):
        for sid, r, gone in (("15080982-1-getCulturalHeritageInfo", {"BLDG_NM": "시험각", "OWNR": "홍길동", "MNGR_NM": "홍길동"}, {"OWNR", "MNGR_NM"}),
                             ("15085519-1-getLearningCourseInfo", {"crseNm": "요가", "instrNm": "홍길동"}, {"instrNm"}),
                             ("15096037-1-getctlsttBizplcEventInfo", {"EVENT_NM": "음악회", "REFRNC": "000-0000"}, {"REFRNC"}),
                             ("15096054-1-getsmallLbrrySttus", {"LBRRY_NM": "시험도서관", "CTTPC": "000-0000"}, {"CTTPC"}),
                             ("15096055-1-getrelgnFcltySttus", {"FCLTY_NM": "시험사", "TELNO": "000-0000"}, {"TELNO"}),
                             ("15098452-1-sj-00000730", {"mtlty": "시험인쇄", "roadNmAddr": "시험로 1"}, {"roadNmAddr"})):
            with tempfile.TemporaryDirectory() as d:
                C.save({"id": sid, "name": "n", "kind": "facility", "key": "K", "src": "s"}, {"상태": "성공", "rows": [r], "fields": list(r)}, root=d, today="2026-12-23")
                self.assertEqual(set(C.load_rows(os.path.join(d, sid))[0]), set(r) - gone, sid)


if __name__ == "__main__":
    unittest.main()
