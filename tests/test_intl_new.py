"""해외 새 수집기 셋(노르웨이·에스토니아, 네덜란드, OECD)과 프랑스 고침의 시험.

가짜 응답의 꼴과 숫자는 2026-12-25 원천 API 응답을 열어 본 것을 줄인 것(에스토니아 POST 응답과 프랑스 CSV 는 문서대로 지어냄)."""
import csv
import gzip
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import intl_common as C  # noqa: E402
import intl_nl as N  # noqa: E402
import intl_oecd as D  # noqa: E402
import intl_pxweb as P  # noqa: E402

QUIET = {"log": lambda *a: None, "wait": 0, "today": "2026-12-25"}


def gz(*p):
    with gzip.open(os.path.join(*p), "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def folder_text(d):
    t = ""
    for r, _, fs in os.walk(d):
        for f in fs:
            raw = open(os.path.join(r, f), "rb").read()
            t += (gzip.decompress(raw) if f.endswith(".gz") else raw).decode("utf-8-sig")
    return t


def ssb(tid, value=None, updated="2026-06-15T06:00:00Z"):
    """표 11758 의 핼든(옛·새)과 전국, 2024·2025년."""
    return {"class": "dataset", "label": f"{tid}: Activities in public libraries", "updated": updated,
            "note": ["[See list](https://www.ssb.no/x)", ". = Category not applicable. a@ssb.no"],
            "role": {"time": ["Tid"], "geo": ["R"], "metric": ["ContentsCode"]}, "id": ["R", "ContentsCode", "Tid"], "size": [3, 2, 2],
            "dimension": {"R": {"label": "region", "category": {"index": {"0101": 0, "3101": 1, "EAK": 2}, "label": {"0101": "Halden (-2019)", "3101": "Halden", "EAK": "The whole country"}}},
                          "ContentsCode": {"label": "contents", "category": {"index": {"V": 0, "L": 1}, "label": {"V": "Visits", "L": "Libraries"},
                                                                             "unit": {"V": {"base": "number", "decimals": 0}, "L": {"base": "number", "decimals": 0}},
                                                                             "note": {"L": ["Numbers are available from 2022"]}}},
                          "Tid": {"label": "year", "category": {"index": {"2024": 0, "2025": 1}, "label": {"2024": "2024", "2025": "2025"}}}},
            "extension": {"contact": [{"name": "Kari Nordmann", "phone": "+47 99", "mail": "kari@ssb.no"}]},
            "value": value if value is not None else [None, None, None, None, 145875, 147956, 1, 1, 26805345, 27766380, 631, 618],
            "status": {"0": ".", "1": ".", "2": ".", "3": ".."}}


class TPxweb(unittest.TestCase):
    def setUp(self):
        s = {k: dict(v) for k, v in P.SOURCES.items()}
        s["no"]["표"] = {"11758": "방문", "12059": "인력"}
        s["ee"]["표"] = {"KU017": "지자체"}
        p = mock.patch.object(P, "SOURCES", s)
        p.start()
        self.addCleanup(p.stop)

    def test_norway_values_status_contact_and_failure(self):
        calls = []

        def get(u, body=None, wait=0):
            calls.append(u)
            if "12059" in u:
                raise RuntimeError("timed out")
            return json.dumps(ssb("11758")).encode()
        with tempfile.TemporaryDirectory() as d:
            m = P.run(only="no", get=get, root=d, **QUIET)["no"]
            self.assertEqual((m["상태"], m["표"], m["건수"]), ("일부", 1, 8))       # 한 표가 끊겨도 끝까지, '일부'
            self.assertIn("12059", m["건너뜀"][0])
            rows = gz(d, "data", "intl", "no", "11758.csv.gz")
            self.assertEqual([r["값"] for r in rows if r["region"] == "Halden" and r["contents"] == "Visits"], ["145875", "147956"])
            self.assertEqual((rows[0]["region 코드"], rows[0]["단위"], rows[0]["year"]), ("3101", "number", "2024"))
            c = C.read_csv(os.path.join(d, "data", "intl", "no", "catalog.csv"), "표")["11758"]
            self.assertEqual((c["값 없는 칸"], c["기간"]), (".:3 ..:1", "2024~2025"))
            self.assertIn("available from 2022", c["주석"])
            t = folder_text(d)
            for bad in ("Nordmann", "kari@", "a@ssb.no", "+47"):
                self.assertNotIn(bad, t)
            self.assertIn("valueCodes%5BR%5D=*", calls[1])
            # 둘째 날: 갱신일이 같으면 자료를 다시 부르지 않고, 앞 표는 남는다
            calls.clear()
            m = P.run(only="no", get=get, root=d, **QUIET)["no"]
            self.assertEqual((m["표"], m["이번에"]), (1, []))
            self.assertFalse([u for u in calls if "/data?" in u])

    def test_short_answer_is_not_saved_and_all_down(self):
        short = ssb("11758", value=[1, 2, 3])

        def get(u, body=None, wait=0):
            return json.dumps(short).encode()

        def down(u, body=None, wait=0):
            raise RuntimeError("reset")
        with tempfile.TemporaryDirectory() as d:
            m = P.run(only="no", get=get, root=d, **QUIET)["no"]
            self.assertEqual(m["상태"], "접속 안 됨")
            self.assertIn("덜 받음", m["건너뜀"][0])
            self.assertFalse(os.path.exists(os.path.join(d, "data", "intl", "no", "11758.csv.gz")))
            r = P.run(get=down, root=d, **QUIET)
            self.assertEqual([r["no"]["상태"], r["ee"]["상태"]], ["접속 안 됨"] * 2)

    def test_estonia_posts_all_values(self):
        var = {"title": "KU017", "variables": [{"code": "Aasta", "text": "Year", "values": ["2024", "2025"], "time": True},
                                               {"code": "Piirkond/Haldusüksus", "text": "Region", "values": ["1", "2"]},
                                               {"code": "Näitaja", "text": "Indicator", "values": ["1"]}]}
        ans = {"label": "KU017", "id": ["Aasta", "Piirkond/Haldusüksus", "Näitaja"], "size": [2, 2, 1], "updated": "2026-05-22T08:00:00Z",
               "dimension": {"Aasta": {"label": "Year", "category": {"index": {"2024": 0, "2025": 1}, "label": {"2024": "2024", "2025": "2025"}}},
                             "Piirkond/Haldusüksus": {"label": "Region", "category": {"index": {"1": 0, "2": 1}, "label": {"1": "Whole country", "2": "Tartu"}}},
                             "Näitaja": {"label": "Indicator", "category": {"index": {"1": 0}, "label": {"1": "Libraries"}}}},
               "value": {"0": 500, "1": 9, "3": 8}}
        sent = []

        def get(u, body=None, wait=0):
            if body is None:
                return json.dumps(var).encode()
            sent.append(body)
            return json.dumps(ans).encode()
        with tempfile.TemporaryDirectory() as d:
            m = P.run(only="ee", get=get, root=d, **QUIET)["ee"]
            self.assertEqual((m["상태"], m["건수"]), ("완료", 3))
            self.assertIn("2025", m["기준일"])
            self.assertEqual(sent[0]["query"][1], {"code": "Piirkond/Haldusüksus", "selection": {"filter": "all", "values": ["*"]}})
            rows = gz(d, "data", "intl", "ee", "KU017.csv.gz")
            self.assertEqual([(r["Year"], r["Region"], r["값"]) for r in rows], [("2024", "Whole country", "500"), ("2024", "Tartu", "9"), ("2025", "Tartu", "8")])


PROPS = [{"ID": 0, "ParentID": None, "Type": "GeoDetail", "Key": "WijkenEnBuurten", "Title": "Wijken en buurten"},
         {"ID": 138, "ParentID": None, "Type": "TopicGroup", "Key": "", "Title": "Vrije tijd en cultuur"},
         {"ID": 139, "ParentID": 138, "Type": "Topic", "Key": "AfstandTotBibliotheek_92", "Title": "Afstand tot bibliotheek", "Unit": "km", "Description": "De gemiddelde afstand."},
         {"ID": 142, "ParentID": 138, "Type": "Topic", "Key": "AfstandTotMuseum_95", "Title": "Afstand tot museum", "Unit": "km"}]


def cbs(broken=(), short=False):
    lib = [{"ID": 0, "ParentID": None, "Type": "TimeDimension", "Key": "Perioden", "Title": "Perioden"},
           {"ID": 7, "ParentID": None, "Type": "TopicGroup", "Key": "", "Title": "Uitleningen"},
           {"ID": 8, "ParentID": 7, "Type": "Topic", "Key": "Totaal_6", "Title": "Totaal", "Unit": "x 1 000"}]
    near = {"NL": [("NL00      ", "Nederland", 2.0, 4.0)], "GM": [("GM1680    ", "Aa en Hunze", 2.6, 8.0), ("GM0358    ", "Aalsmeer", 2.7, None)],
            "WK": [("WK168000  ", "Wijk 00 Annen", 0.8, 5.7), ("WK168001  ", "Wijk 01 Eext", 3.8, 5.0)]}

    def get(u, body=None, wait=0):
        u = urllib.parse.unquote(u)
        tid = u.split("/odata/")[1].split("/")[0]
        if tid in broken:
            raise RuntimeError("HTTP Error 503")
        if "TableInfos" in u:
            v = [{"Title": "Openbare bibliotheken", "Modified": "2026-09-10T06:30:00"}]
        elif "DataProperties" in u:
            v = PROPS if tid == "86270NED" else lib
        elif "Perioden" in u:
            v = [{"Key": "2024JJ00", "Status": "Definitief"}, {"Key": "2025JJ00", "Status": "Voorlopig"}]
        elif tid != "86270NED":
            v = [{"ID": 0, "Perioden": "2024JJ00", "Totaal_6": 54374}, {"ID": 1, "Perioden": "2025JJ00", "Totaal_6": 54177}]
        else:
            pre = u.split("substringof('")[1][:2]
            if "/WijkenEnBuurten?" in u:
                v = [{"Key": k, "Title": t} for k, t, _, _ in near[pre]]
            else:
                v = [{"WijkenEnBuurten": k, "Gemeentenaam_1": "Aa en Hunze   ", "AfstandTotBibliotheek_92": a, "AfstandTotMuseum_95": b} for k, _, a, b in near[pre]]
                if pre == "WK" and "skiptoken" not in u:   # 두 쪽으로 나뉘어 옴
                    more = {} if short else {"odata.nextLink": u + "&$skiptoken=1"}
                    return json.dumps({"value": v[:1], **more}).encode()
                v = v[1:] if pre == "WK" else v
        return json.dumps({"odata.metadata": "x", "value": v}).encode()
    return get


class TNl(unittest.TestCase):
    def test_distance_and_yearly(self):
        with tempfile.TemporaryDirectory() as d:
            m = N.run(get=cbs(), root=d, **QUIET)
            self.assertEqual((m["상태"], m["표"]), ("완료", 3))
            rows = gz(d, "data", "intl", "nl", "nabijheid-2025.csv.gz")
            self.assertEqual([(r["지역코드"], r["지역"], r["지역 종류"], r["도서관까지 평균 거리(km)"]) for r in rows],
                             [("NL00", "Nederland", "전국", "2.0"), ("GM1680", "Aa en Hunze", "시군(gemeente)", "2.6"), ("GM0358", "Aalsmeer", "시군(gemeente)", "2.7"),
                              ("WK168000", "Wijk 00 Annen", "동네(wijk)", "0.8"), ("WK168001", "Wijk 01 Eext", "동네(wijk)", "3.8")])   # 다음 쪽까지
            self.assertEqual(rows[2]["박물관까지 평균 거리(km)"], "")                 # 빈 값을 0 으로 만들지 않음
            y = gz(d, "data", "intl", "nl", "82469NED.csv.gz")
            self.assertEqual((y[-1]["연도"], y[-1]["확정 여부"], y[-1]["항목"], y[-1]["값"]), ("2025", "잠정", "Uitleningen > Totaal", "54177"))
            self.assertEqual(m["도서관 거리 뜻(원문)"], "De gemiddelde afstand.")

    def test_error_and_short_pages(self):
        with tempfile.TemporaryDirectory() as d:
            N.run(get=cbs(), root=d, **QUIET)
            m = N.run(get=cbs(broken=("70763ned",), short=True), root=d, **QUIET)
            self.assertEqual((m["상태"], m["표"], m["이번에"]), ("일부", 3, ["82469NED"]))
            self.assertTrue(any("줄 1 / 지역 목록 2" in s for s in m["건너뜀"]))
            self.assertEqual(len(gz(d, "data", "intl", "nl", "nabijheid-2025.csv.gz")), 5)   # 덜 받은 표가 앞 표를 덮지 않음
            m = N.run(get=cbs(broken=("70763ned", "82469NED", "86270NED")), root=d, log=lambda *a: None, wait=0, today="2027-01-11")
            self.assertEqual((m["상태"], m["표"], m["수집일"], m["마지막 실패"]), ("일부", 3, "2026-12-25", "2027-01-11"))
            self.assertEqual(m["도서관 거리 뜻(원문)"], "De gemiddelde afstand.")
        with tempfile.TemporaryDirectory() as d:
            m = N.run(get=cbs(broken=("70763ned", "82469NED", "86270NED")), root=d, **QUIET)
            self.assertEqual((m["상태"], len(m["건너뜀"])), ("접속 안 됨", 3))

    def test_next_link_outside_source_is_not_followed(self):
        def get(u, body=None, wait=0):
            return json.dumps({"value": [{}], "odata.nextLink": "https://example.com/x"}).encode()
        with self.assertRaises(RuntimeError):
            N.values(get, "https://opendata.cbs.nl/ODataFeed/odata/x/TypedDataSet", 0)


def oecd(obs):
    ids = ["FREQ", "REF_AREA", "SECTOR", "COUNTERPART_SECTOR", "ACCOUNTING_ENTRY", "TRANSACTION", "INSTR_ASSET", "EXPENDITURE", "UNIT_MEASURE",
           "VALUATION", "PRICE_BASE", "TRANSFORMATION", "TABLE_IDENTIFIER", "TIME_PERIOD"]
    vals = {"REF_AREA": [("NOR", "Norway"), ("KOR", "Korea")], "SECTOR": [("S13", "General government"), ("S1313", "Local government")],
            "EXPENDITURE": [("GF08", "Recreation"), ("_T", "Total")], "TIME_PERIOD": [("2024", "2024")]}
    dims = [{"id": i, "keyPosition": n, "values": [{"id": a, "name": b} for a, b in vals.get(i, [("x", "x")])]} for n, i in enumerate(ids)]
    att = [{"id": "OBS_STATUS", "values": [{"id": "A"}]}, {"id": "UNIT_MULT", "values": [{"id": "6"}]}, {"id": "CURRENCY", "values": [{"id": "NOK"}, {"id": "KRW"}]}]
    o = {f"0:{c}:{s}:0:0:0:0:{f}:0:0:0:0:0:0": [v, 0, 0, c] for (c, s, f), v in obs.items()}
    return json.dumps({"data": {"dataSets": [{"observations": o}], "structure": {"dimensions": {"observation": dims[::-1]}, "attributes": {"observation": att}}}}).encode()


class TOecd(unittest.TestCase):
    OBS = {(1, 0, 0): 23879000, (1, 0, 1): 906029100, (1, 1, 0): 15394100, (1, 1, 1): 394662700, (0, 0, 0): 80029, (0, 0, 1): 2570589, (0, 1, 0): 43337, (0, 1, 1): 836093}

    def test_share_and_keep_old_on_failure(self):
        self.assertEqual(D.KEY.count("."), 12)                                   # 차원 13개
        with tempfile.TemporaryDirectory() as d:
            m = D.run(get=lambda u, wait=0: oecd(self.OBS), root=d, **QUIET)
            self.assertEqual((m["상태"], m["건수"], m["나라 수"]), ("완료", 8, 2))
            s = C.read_csv(os.path.join(d, "data", "intl", "oecd", "share.csv"), "나라코드")
            self.assertEqual(s["KOR"]["총지출 가운데 문화·여가·종교(%)"], "2.64")
            self.assertEqual(s["KOR"]["문화·여가·종교 지출 가운데 지방정부 몫(%)"], "64.47")
            self.assertEqual(s["NOR"]["총지출 가운데 문화·여가·종교(%)"], "3.11")
            self.assertEqual(s["KOR"]["총지출 가운데 문화서비스(%)"], "")          # 없는 값을 0 으로 적지 않음
            k = [r for r in gz(d, "data", "intl", "oecd", "cofog_culture.csv.gz") if r["나라코드"] == "KOR"]
            self.assertEqual((k[0]["통화"], k[0]["정부"]), ("KRW", "일반정부"))

            def down(u, wait=0):
                raise RuntimeError("timed out")
            for bad in (down, lambda u, wait=0: oecd({(1, 0, 0): 1})):
                m = D.run(get=bad, root=d, log=lambda *a: None, wait=0, today="2027-01-11")
                self.assertEqual((m["상태"], m["건수"], m["수집일"]), ("일부", 8, "2026-12-25"))
                self.assertIn("2027-01-11", m["마지막 실패"])
            self.assertEqual(len(gz(d, "data", "intl", "oecd", "cofog_culture.csv.gz")), 8)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(D.run(get=down, root=d, **QUIET)["상태"], "접속 안 됨")


class THttp(unittest.TestCase):
    def test_retry_then_give_up(self):
        n = []

        def err(code):
            def f(*a, **k):
                n.append(code)
                raise urllib.error.HTTPError("u", code, "x", {}, None)
            return f
        with mock.patch.object(C.time, "sleep"):
            for code, times in ((503, 4), (429, 4), (404, 1)):
                n.clear()
                with mock.patch.object(C.urllib.request, "urlopen", err(code)), self.assertRaises(RuntimeError):
                    C.http("https://x.test")
                self.assertEqual(len(n), times)


if __name__ == "__main__":
    unittest.main()
