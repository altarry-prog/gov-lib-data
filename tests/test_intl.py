import csv, gzip, io, json, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import intl_imls as I
import intl_eurostat as E
import intl_estat as J


def zip_of(name, rows):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        s = io.StringIO()
        w = csv.DictWriter(s, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
        z.writestr(name, s.getvalue())
    return b.getvalue()


class TImls(unittest.TestCase):
    def test_state_national_and_drop(self):
        rows = [{"STABR": "AK", "LIBNAME": "A", "PHONE": "907", "LATITUDE": "59", "VISITS": "100", "TOTCIR": "-9", "F_VISITS": "R"},
                {"STABR": "AK", "LIBNAME": "B", "PHONE": "907", "LATITUDE": "60", "VISITS": "50", "TOTCIR": "20", "F_VISITS": "R"},
                {"STABR": "AL", "LIBNAME": "C", "PHONE": "205", "LATITUDE": "32", "VISITS": "10", "TOTCIR": "5", "F_VISITS": "R"}]
        page = b'<a href="/sites/default/files/2025-08/pls_fy2023_csv.zip">x</a><a href="https://www.imls.gov/sites/default/files/pupld10a_csv.zip">y</a>'
        z23, z10 = zip_of("CSV/PLS_FY23_AE_pud23i.csv", rows), zip_of("pupld10a.csv", rows)

        def get(u):
            if u == I.PAGE:
                return page
            if "fy2023" in u:
                return z23
            raise OSError("끊김")
        with tempfile.TemporaryDirectory() as d:
            m = I.run(out=d, get=get, log=lambda *a: None, wait=0)
            self.assertEqual(m["상태"], "일부")                     # FY2010 끊김은 건너뛰고 계속
            nat = {(r["연도"], r["항목"]): r for r in csv.DictReader(open(os.path.join(d, "national.csv"), encoding="utf-8-sig"))}
            self.assertEqual(float(nat[("2023", "VISITS")]["값"]), 160)
            self.assertEqual(float(nat[("2023", "TOTCIR")]["값"]), 25)   # -9 는 빼고 더함
            head = gzip.open(os.path.join(d, "ae_latest.csv.gz"), "rt", encoding="utf-8-sig").readline()
            self.assertNotIn("PHONE", head)
            self.assertNotIn("LATITUDE", head)


class TEurostat(unittest.TestCase):
    def test_flatten_and_skip_unchanged(self):
        toc = '"title"\t"code"\t"type"\t"last update of data"\n"Persons reading books"\t"cult_pcs_bka"\t"dataset"\t"01.01.2026"\n"Big"\t"cult_trd_prt"\t"dataset"\t"01.01.2026"\n'
        js = {"id": ["sex", "geo", "time"], "size": [1, 2, 2],
              "dimension": {"sex": {"category": {"index": {"T": 0}}}, "geo": {"category": {"index": {"DE": 0, "FR": 1}}},
                            "time": {"category": {"index": {"2007": 0, "2011": 1}}}},
              "value": {"0": 1.5, "3": 4.5}, "status": {"3": "b"}}
        calls = []

        def get(u):
            calls.append(u)
            return toc.encode() if u == E.TOC else json.dumps(js).encode()
        with tempfile.TemporaryDirectory() as d:
            m = E.run(out=d, get=get, log=lambda *a: None, wait=0)
            self.assertEqual(m["이번에"], ["cult_pcs_bka"])          # 큰 무역표는 뺌
            rows = list(csv.DictReader(gzip.open(os.path.join(d, "cult_pcs_bka.csv.gz"), "rt", encoding="utf-8-sig")))
            self.assertEqual({(r["geo"], r["time"], r["값"]) for r in rows}, {("DE", "2007", "1.5"), ("FR", "2011", "4.5")})
            self.assertEqual([r["표시"] for r in rows if r["geo"] == "FR"], ["b"])
            n = len(calls)
            m2 = E.run(out=d, get=get, log=lambda *a: None, wait=0)
            self.assertEqual(m2["이번에"], [])                        # 갱신일 그대로면 다시 안 받음
            self.assertEqual(len(calls), n + 1)


class TEstat(unittest.TestCase):
    def test_list_data_labels_and_key_hidden(self):
        lst = {"GET_STATS_LIST": {"RESULT": {"STATUS": 0}, "DATALIST_INF": {"TABLE_INF": [
            {"@id": "0003001", "STATISTICS_NAME": "社会教育調査", "TITLE": {"$": "図書館数"}, "SURVEY_DATE": "202410", "UPDATED_DATE": "2026-03-27"}]}}}
        data = {"GET_STATS_DATA": {"STATISTICAL_DATA": {
            "CLASS_INF": {"CLASS_OBJ": [{"@id": "area", "@name": "地域", "CLASS": [{"@code": "13000", "@name": "東京都"}]},
                                        {"@id": "time", "@name": "時間軸", "CLASS": {"@code": "2024000000", "@name": "2024年"}}]},
            "DATA_INF": {"VALUE": [{"@area": "13000", "@time": "2024000000", "@unit": "館", "$": "389"}]}}}}

        def get(u):
            if "appId=SECRETID" not in u:
                raise OSError("no key")
            if "getStatsList" in u:
                return json.dumps(lst if "00400004" in u else {"GET_STATS_LIST": {"RESULT": {"STATUS": 1, "ERROR_MSG": "なし"}}}).encode()
            return json.dumps(data).encode()
        with tempfile.TemporaryDirectory() as d:
            m = J.run(out=d, key="SECRETID", get=get, log=lambda *a: None, wait=0)
            rows = list(csv.DictReader(gzip.open(os.path.join(d, "0003001.csv.gz"), "rt", encoding="utf-8-sig")))
            self.assertEqual(rows[0]["地域"], "東京都")
            self.assertEqual(rows[0]["값"], "389")
            self.assertEqual(m["표"], 1)
            for root, _, fs in os.walk(d):
                for f in fs:
                    body = gzip.open(os.path.join(root, f), "rt", encoding="utf-8-sig").read() if f.endswith(".gz") else open(os.path.join(root, f), encoding="utf-8-sig").read()
                    self.assertNotIn("SECRETID", body)
