import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import api_catalog as ac

PATH = "/15062804/v1/uddi:aaaa-1111"
PAGE = '<script>var s={"swagger":"2.0","paths":{"%s":{"get":{"parameters":[]}}}};</script>' % PATH


def row(i, name, kw="", org="기관A", typ="오픈API", cat="문화관광 - 문화예술", used=10, lic="이용허락범위 제한 없음"):
    return {"목록키": str(15000000 + i), "목록유형": typ, "목록명": name, "키워드": kw, "설명": "", "분류체계": cat, "제공기관": org,
            "관리부서 전화번호": "02-123-4567", "다운로드_활용신청건수": used, "조회수": 100, "이용허락범위": lic,
            "수정일": "2026-10-06", "목록 URL": f"https://www.data.go.kr/data/{15000000 + i}/openapi.do", "확장자(데이터포맷)": "JSON"}


ROWS = ([row(i, f"공연 정보 {i}", org=f"예술기관{i % 3}") for i in range(20)] +
        [row(100 + i, f"도서관 대출 {i}", org=f"도서관기관{i}") for i in range(5)] +
        [row(200, "미세먼지 예보", kw="대기"), row(201, "문화 축제 파일", typ="파일데이터"),
         row(202, "행정동별 주민등록 인구", cat="일반공공행정 - 일반행정", org="행정안전부")])


class TCatalog(unittest.TestCase):
    def get(self, url):
        if url.startswith(ac.SRC):
            return PAGE.encode()
        page = int(url.split("page=")[1].split("&")[0])
        chunk = ROWS[(page - 1) * 10: page * 10]
        return json.dumps({"totalCount": len(ROWS), "data": chunk}).encode()

    def test_find_path(self):
        self.assertEqual(ac.find_path(PAGE), PATH)

    def test_newest_edition_by_date_not_by_id(self):
        """2026-12-23: 경로 이름 차례로 고르면 옛 판(2025-04-30)이 뽑혔다. 이름 끝 날짜로 고르고, 칸이 모자란 판은 건너뛴다."""
        P = lambda x: f"/{ac.PK}/v1/uddi:{x}"
        spec = lambda d: {"swagger": "2.0", "paths": {P(k): {"get": {"summary": f"공공데이터포털 목록개방현황_{v}"}} for k, v in d.items()}}
        page = json.dumps(spec({"fe00": "20250430", "a100": "20261031", "3900": "20261130", "ff00": "10/31/2021"}), ensure_ascii=False)
        self.assertEqual([d for d, _ in ac.find_paths(page)], ["20261130", "20261031", "20250430", "20211031"])
        self.assertEqual(ac.find_path(page), P("3900"))
        full = dict.fromkeys(ac.MUST, "가") | {"목록 수정일": "20261029"}

        def server(bad):
            def get(u):
                if u.startswith(ac.SRC):
                    return page.encode()
                k = u.split("uddi:")[1].split("?")[0]
                r = {"목록명": "나"} if k == bad else full
                return json.dumps({"totalCount": 1, "data": [r]}).encode()
            return get
        for bad, want in (("", "3900"), ("3900", "a100")):
            rows, total, path = ac.fetch_rows("K", get=server(bad), delay=0, log=lambda *a: None)
            self.assertEqual((path, total, rows[0]["목록 수정일"]), (P(want), 1, "2026-10-29"))

    def test_new_column_names_and_empty_editions(self):
        """2026-12-24: 새 판은 칸 이름이 달라(수정일·제공기관·확장자(데이터포맷)) 수정일이 빈 채로 모든 자료를 다시 받기 시작했다."""
        P = lambda x: f"/{ac.PK}/v1/uddi:{x}"
        page = json.dumps({"paths": {P(k): {"get": {"summary": f"목록개방현황_{v}"}} for k, v in {"aa": "20261130", "bb": "20261031", "cc": "20260930", "dd": "20260831"}.items()}}, ensure_ascii=False)
        good, seen = row(1, "공연"), []

        def server(ok):
            def get(u):
                if u.startswith(ac.SRC):
                    return page.encode()
                k = u.split("uddi:")[1].split("?")[0]
                seen.append(k)
                r = good if k in ok else {**good, "수정일": ""}
                return json.dumps({"totalCount": 1, "data": [r]}).encode()
            return get
        rows, _, path = ac.fetch_rows("K", get=server("aa"), delay=0, log=lambda *a: None)
        self.assertEqual(path, P("aa"))
        self.assertEqual((rows[0]["목록 수정일"], rows[0]["기관명"], rows[0]["데이터 확장자"]), ("2026-10-06", "기관A", "JSON"))
        self.assertEqual(ac.fetch_rows("K", get=server("dd"), delay=0, log=lambda *a: None)[2], P("dd"))   # 넷째 판까지도 물러난다
        with self.assertRaises(RuntimeError):   # 맞는 판이 없으면 빈 칸으로 받지 않고 멈춘다
            ac.fetch_rows("K", get=server(""), delay=0, log=lambda *a: None)

    def test_fallback_to_infuser(self):
        def get(u):
            if "infuser" in u:
                return json.dumps({"swagger": "2.0", "paths": {PATH: {"get": {}}}}).encode()
            if u.startswith(ac.SRC):
                return b"<html>no spec</html>"
            return json.dumps({"totalCount": 1, "data": [row(1, "공연")]}).encode()
        with mock.patch.object(ac.time, "sleep"):
            rows, total, path = ac.fetch_rows("K", get=get, log=lambda *a: None)
        self.assertEqual((path, total, len(rows)), (PATH, 1, 1))

    def test_page_retry_on_500(self):   # 2026-12-01 odcloud 500 한 번에 file-bulk 실행이 멈춤
        import urllib.error
        calls = {"n": 0}
        def get(u):
            if "infuser" in u:
                return json.dumps({"swagger": "2.0", "paths": {PATH: {"get": {}}}}).encode()
            if u.startswith(ac.SRC):
                return b"<html>no spec</html>"
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.HTTPError(u, 500, "Internal Server Error", {}, None)
            return json.dumps({"totalCount": 1, "data": [row(1, "공연")]}).encode()
        with mock.patch.object(ac.time, "sleep"):
            rows, total, path = ac.fetch_rows("K", get=get, log=lambda *a: None)
        self.assertEqual((len(rows), calls["n"]), (1, 3))

    def test_src_retry_on_timeout(self):   # 2026-12-13 목록 화면 연결 시간 초과 한 번에 file-bulk 실행이 멈춤
        import urllib.error
        calls = {"n": 0}
        def get(u):
            if u.startswith(ac.SRC):
                calls["n"] += 1
                if calls["n"] < 2:
                    raise urllib.error.URLError(TimeoutError("timed out"))
                return PAGE.encode()
            return json.dumps({"totalCount": 1, "data": [row(1, "공연")]}).encode()
        with mock.patch.object(ac.time, "sleep"):
            rows, total, path = ac.fetch_rows("K", get=get, log=lambda *a: None)
        self.assertEqual((path, len(rows), calls["n"]), (PATH, 1, 2))

    def test_src_down_uses_dated_spec_only(self):   # 2026-12-24 화면이 계속 안 열려 file-bulk 가 12시간에 세 번 멈춤
        import urllib.error
        def server(summary):
            def get(u):
                if u.startswith(ac.SRC):
                    raise urllib.error.URLError(TimeoutError("timed out"))
                if "infuser" in u or "openapi.do" in u:
                    return json.dumps({"swagger": "2.0", "paths": {PATH: {"get": {"summary": summary}}}}).encode()
                return json.dumps({"totalCount": 1, "data": [row(1, "공연")]}).encode()
            return get
        with mock.patch.object(ac.time, "sleep"):
            self.assertEqual(ac.fetch_rows("K", get=server("목록개방현황_20261130"), log=lambda *a: None)[2], PATH)
            with self.assertRaises(urllib.error.URLError):   # 어느 판인지 모르면 옛 판을 새것으로 쓰지 않고 멈춘다
                ac.fetch_rows("K", get=server("목록개방현황"), log=lambda *a: None)

    def test_page_no_retry_on_4xx(self):
        import urllib.error
        def get(u):
            raise urllib.error.HTTPError(u, 401, "Unauthorized", {}, None)
        with mock.patch.object(ac.time, "sleep") as sl:
            with self.assertRaises(urllib.error.HTTPError):
                ac.get_retry(get, "https://x", log=lambda *a: None)
        sl.assert_not_called()

    def test_run(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "catalog"))
            with open(os.path.join(d, "catalog/candidates.json"), "w", encoding="utf-8") as f:
                json.dump({"candidates": [{"pk": "15000100", "이름": "이미"}]}, f)
            with mock.patch.object(ac.time, "sleep"), mock.patch.object(ac, "fetch_rows", wraps=ac.fetch_rows) as fr:
                out, meta = ac.run(root=d, key="SECRETKEY", get=lambda u: self.get(u.replace("perPage=1000", "perPage=10")),
                                   top=10, per_org=2, to_candidates=True, today="2026-11-27", log=lambda *a: None)
            names = [x["목록명"] for x in out]
            self.assertNotIn("미세먼지 예보", names)                       # 빼는 분야
            self.assertNotIn("문화 축제 파일", names)                      # 파일데이터는 뺌
            self.assertLessEqual(max(sum(x["제공기관"] == o for x in out) for o in {x["제공기관"] for x in out}), 2)   # 기관당 한도
            self.assertTrue(any("도서관" in n for n in names) and any("인구" in n for n in names))   # 분야 폭
            self.assertEqual(len(out), 10)
            raw = open(os.path.join(d, ac.OUT_CSV), encoding="utf-8-sig").read()
            self.assertNotIn("02-123-4567", raw)
            self.assertNotIn("SECRETKEY", raw + json.dumps(meta, ensure_ascii=False))
            self.assertEqual((meta["전체 목록"], meta["원천"], meta["수집일"]), (len(ROWS), ac.SRC, "2026-11-27"))
            with open(os.path.join(d, "catalog/candidates.json"), encoding="utf-8") as f:
                pks = [x["pk"] for x in json.load(f)["candidates"]]
            self.assertEqual(len(pks), len(set(pks)))
            self.assertGreater(len(pks), 5)



class TestColumns2026(unittest.TestCase):
    """2026-10 판 목록개방현황 칸 이름(기관명·목록설명·목록 수정일·데이터 확장자)."""
    def test_new_columns(self):
        import collectors.api_catalog as ac
        rows = [{"목록키": str(15000000 + i), "목록유형": "오픈API", "목록명": f"기관{i}_도서관 이용 현황", "목록설명": "공공도서관 대출",
                 "분류체계": "문화관광 - 문화예술", "기관명": f"기관{i}", "다운로드_활용신청건수": "10", "조회수": "100",
                 "키워드": "도서관", "목록 수정일": "2026-10-01", "데이터 확장자": "JSON"} for i in range(30)]
        api, scored, out = ac.pick(rows, top=20, per_org=8)
        self.assertEqual(len(out), 20)
        row = ac.to_row(1, out[0][0], out[0][1], out[0][2])
        self.assertTrue(row["제공기관"].startswith("기관"))
        self.assertEqual(row["수정일"], "2026-10-01")

    def test_api_suffix_is_not_ai(self):
        import collectors.api_catalog as ac
        s, axes = ac.score({"목록명": "문화체육관광부_정책브리핑_정책뉴스_API", "분류체계": "문화관광 - 문화체육관광일반"})
        self.assertNotIn("디지털·AI", axes)
        self.assertNotIn("도서관·독서·출판", axes)



class TFileKind(unittest.TestCase):
    def test_file_kind(self):
        rows = [row(1, "도서관 문화강좌", typ="파일데이터", org="부천시"), row(2, "공연 정보", org="예술기관")]
        api, scored, out = ac.pick(rows, top=5, kind="file")
        self.assertEqual([g["목록명"] for _, _, g in out], ["도서관 문화강좌"])
        r = ac.to_row(1, 1.0, ["도서관·독서·출판"], {**rows[0], "목록 URL": ""}, "file")   # 주소가 비면 번호로 만든다
        self.assertTrue(r["목록 URL"].endswith("/fileData.do"))


if __name__ == "__main__":
    unittest.main()
