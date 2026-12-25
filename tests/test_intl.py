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


class TOds(unittest.TestCase):
    def test_old_mac_newlines(self):
        import intl_ods as O
        cols, rows = O.clean_csv(b"Library,Loans\rA,1\rB,2\r")
        self.assertEqual((cols, len(rows)), (["Library", "Loans"], 2))

    def test_udata_drops_contact_and_continues(self):
        import intl_ods as O
        cat = {"data": [
            {"slug": "bibliotheques", "title": "Bibliothèques", "license": "lov2", "last_modified": "2026-11-01", "tags": ["livre"],
             "resources": [{"format": "csv", "url": "https://x.test/b.csv"}]},
            {"slug": "casse", "title": "x", "resources": [{"format": "csv", "url": "https://x.test/casse.csv"}]},
            {"slug": "pdf-seul", "title": "y", "resources": [{"format": "pdf", "url": "https://x.test/y.pdf"}]}], "next_page": None}
        csvb = "nom,commune,telephone,courriel,latitude,surface\nMédiathèque A,Lyon,0102,a@b.fr,45.7,1200\n".encode()

        def get(u, timeout=120, tries=3, wait=0):
            if "/api/1/organizations/" in u:
                return json.dumps(cat).encode()
            if "casse" in u:
                raise OSError("reset")
            return csvb
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "data", "intl", "fr"))
            open(os.path.join(d, "data", "intl", "fr", "ancien.csv.gz"), "wb").write(b"x")
            r = O.run(only="fr-culture", get=get, log=lambda *a: None, wait=0, root=d)
            self.assertEqual(r["fr-culture"], "일부")
            rows = list(csv.reader(gzip.open(os.path.join(d, "data", "intl", "fr", "bibliotheques.csv.gz"), "rt", encoding="utf-8-sig")))
            self.assertEqual(rows[0], ["nom", "commune", "surface"])
            self.assertFalse(os.path.exists(os.path.join(d, "data", "intl", "fr", "ancien.csv.gz")))   # 목록에 없는 파일은 지움
            c = {x["id"]: x for x in csv.DictReader(open(os.path.join(d, "data", "intl", "fr", "catalog.csv"), encoding="utf-8-sig"))}
            self.assertEqual(c["pdf-seul"]["받음"], "목록만(CSV 없음)")
            self.assertEqual(c["casse"]["받음"], "실패")

    def test_drops_coord_and_phone_variants(self):
        # 2026-12-16: 독일 Telefon·X_koordina, 호주 Lat·Long·X·Y 칸이 빠져나갔음 — 해외 자료는 coord_public.json 에 없으므로 모두 뺀다
        import intl_ods as O
        raw = "Library,Address,Long,Lat,X,Y,Telefon,X_koordina,LONG TERM,Floor Space (m2)\nA,1 St,151.2,-33.8,1,2,0234 1,3,y,10\n".encode()
        cols, rows = O.clean_csv(raw)
        self.assertEqual(cols, ["Library", "Address", "LONG TERM", "Floor Space (m2)"])
        self.assertEqual(rows, [["A", "1 St", "y", "10"]])

    def test_non_json_reports_head(self):
        import intl_ods as O
        with self.assertRaises(RuntimeError) as cm:
            O.jload(b"<!doctype html><html>blocked</html>", "https://x.test")
        self.assertIn("JSON 아님", str(cm.exception))


class TPortals(unittest.TestCase):
    def test_ckan(self):
        import intl_ods as O
        soc = {"resultSetSize": 1, "results": [{"resource": {"id": "abcd-1234", "name": "Museum Data Files", "data_updated_at": "2026-10-01"},
                                                "classification": {"categories": ["Museums"]}, "metadata": {"license": "Public Domain"}}]}
        ck = {"result": {"results": [
            {"name": "public-libraries-england", "title": "Public libraries in England", "organization": {"title": "Department for Culture, Media and Sport"},
             "license_title": "OGL", "metadata_modified": "2026-09-01", "resources": [{"format": "CSV", "url": "https://x.test/libs.csv"}]},
            {"name": "roads", "title": "Roads", "organization": {"title": "Department for Transport"}, "resources": [{"format": "CSV", "url": "https://x.test/r.csv"}]},
            {"name": "hospitality-ceo", "title": "Hospitality received by senior officials", "organization": {"title": "The National Archives"}, "resources": [{"format": "CSV", "url": "https://x.test/h.csv"}]},
            {"name": "museum-xls", "title": "Museums", "organization": {"title": "Arts Council England"}, "resources": [{"format": "XLSX", "url": "https://x.test/m.xlsx"}]}]}}
        body = "name,city,email,visits\nMuseum A,Boston,a@b.org,100\n".encode()

        def get(u, timeout=120, tries=3, wait=0):
            if "package_search" in u:
                return json.dumps(ck).encode()
            return body
        with tempfile.TemporaryDirectory() as d:
            r = O.run(only="uk-gov", get=get, log=lambda *a: None, wait=0, root=d)
            self.assertEqual(r, {"uk-gov": "완료"})
            rows = list(csv.reader(gzip.open(os.path.join(d, "data", "intl", "uk", "public-libraries-england.csv.gz"), "rt", encoding="utf-8-sig")))
            self.assertEqual(rows[0], ["city", "visits"])   # name 칸도 버림
            uk = {x["id"]: x for x in csv.DictReader(open(os.path.join(d, "data", "intl", "uk", "catalog.csv"), encoding="utf-8-sig"))}
            self.assertIn("public-libraries-england", uk)
            self.assertNotIn("roads", uk)
            self.assertNotIn("hospitality-ceo", uk)
            self.assertEqual(uk["museum-xls"]["받음"], "목록만(CSV 없음)")


class TDk(unittest.TestCase):
    def test_statbank(self):
        import intl_dk as K
        tables = [{"id": "BIB1", "text": "Public libraries by region", "updated": "2026-05-01"},
                  {"id": "BIL1", "text": "Cars by region", "updated": "2026-05-01"},
                  {"id": "MUS1", "text": "Museums visitors", "updated": "2026-05-01"}]

        def get(u, timeout=120, tries=3, wait=0):
            if "/tables?" in u:
                return json.dumps(tables).encode()
            if "/tableinfo/MUS1" in u:
                raise OSError("reset")
            if "/tableinfo/" in u:
                return json.dumps({"variables": [{"id": "OMRÅDE"}, {"id": "Tid"}]}).encode()
            self.assertIn("Tid=*", u)
            return "OMRÅDE;TID;INDHOLD\nAll Denmark;2024;12345\n".encode()
        with tempfile.TemporaryDirectory() as d:
            m = K.run(get=get, log=lambda *a: None, wait=0, root=d)
            self.assertEqual(m["목록"], 2)          # 자동차 표는 안 받음
            self.assertEqual(m["상태"], "일부")
            rows = list(csv.reader(gzip.open(os.path.join(d, "data", "intl", "dk", "BIB1.csv.gz"), "rt", encoding="utf-8-sig")))
            self.assertEqual(rows[1], ["All Denmark", "2024", "12345"])


class TUis(unittest.TestCase):
    def test_uis_culture_only(self):
        import intl_uis as U
        defs = [{"indicatorCode": "220174", "name": "Total number of indoor cinemas", "theme": "CULTURE", "lastDataUpdate": "x"},
                {"indicatorCode": "10", "name": "Entrance age", "theme": "EDUCATION"},
                {"indicatorCode": "BAD", "name": "x", "theme": "CULTURE"}]

        def get(u, timeout=120, tries=3, wait=0):
            if "definitions" in u:
                return json.dumps(defs).encode()
            if "BAD" in u:
                raise OSError("reset")
            return json.dumps({"records": [{"geoUnit": "KOR", "year": 2020, "value": 500}]}).encode()
        with tempfile.TemporaryDirectory() as d:
            m = U.run(get=get, log=lambda *a: None, wait=0, root=d)
            self.assertEqual((m["지표"], m["줄"], m["한국 줄"], m["상태"]), (2, 1, 1, "일부"))
class TBea(unittest.TestCase):
    def test_bea_zip(self):
        import intl_bea as B, io as _io, zipfile as _zf
        def mk(files):
            b = _io.BytesIO()
            with _zf.ZipFile(b, "w") as z:
                for n, c in files.items():
                    z.writestr(n, c)
            return b.getvalue()

        def get(u, timeout=180, tries=3, wait=0):
            if "SAACPSA" in u:
                return mk({"SAACArtsVA__ALL_AREAS_2001_2023.csv": "GeoName,2023\nUnited States,1000\n", "SAACArtsVA_AK_2001_2023.csv": "x"})
            raise OSError("reset")
        with tempfile.TemporaryDirectory() as d:
            m = B.run(get=get, log=lambda *a: None, wait=0, root=d)
            self.assertEqual((m["파일"], m["상태"]), (1, "일부"))
            self.assertTrue(os.path.exists(os.path.join(d, "data", "intl", "us_bea", "SAACArtsVA.csv.gz")))
