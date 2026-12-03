import json, os, sys, tempfile, unittest, csv
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import intl_sg as S  # noqa: E402

LIST = {"data": {"pages": 1, "datasets": [
    {"datasetId": "d_a", "name": "Visitor Arrivals, Monthly", "managedByAgencyName": "Singapore Tourism Board", "format": "CSV", "lastUpdatedAt": "1"},
    {"datasetId": "d_b", "name": "Traffic Lights", "managedByAgencyName": "Land Transport Authority", "format": "CSV", "lastUpdatedAt": "1"},
    {"datasetId": "d_c", "name": "Film Classification Database", "managedByAgencyName": "Info-communications Media Development Authority", "format": "CSV", "lastUpdatedAt": "1"},
    {"datasetId": "d_d", "name": "Mobile Drop Call Rate", "managedByAgencyName": "Info-communications Media Development Authority", "format": "CSV", "lastUpdatedAt": "1"},
    {"datasetId": "d_e", "name": "Newspapers-Straits Times-1900", "managedByAgencyName": "National Library Board", "format": "CSV", "lastUpdatedAt": "1"},
    {"datasetId": "d_f", "name": "Broken", "managedByAgencyName": "Sport Singapore", "format": "CSV", "lastUpdatedAt": "1"}]}}


def get(u):
    if "datasets?page" in u:
        return json.dumps(LIST).encode()
    if "poll-download" in u:
        i = u.split("/datasets/")[1].split("/")[0]
        if i == "d_f":
            raise RuntimeError("timed out")
        return json.dumps({"data": {"url": "https://s3/" + i}}).encode()
    if u.endswith("d_a"):
        return "month,region,arrivals,contact_email\n2026-01,Asia,100,a@b\n".encode()
    if u.endswith("d_c"):
        return "year,title,company_name,rating_decision,synopsis\n2024,X,Y Pte,PG,story\n2024,Z,W,PG,s\n".encode()
    raise AssertionError(u)


class T(unittest.TestCase):
    def test_pick_save_squash_and_continue_on_error(self):
        with tempfile.TemporaryDirectory() as d:
            m = S.run(get=get, out=d, wait=0, log=lambda *a: None)
            self.assertEqual(m["고른 표"], 3)          # 관광·영상심의·(실패할) 스포츠, 교통·통신요금·옛 신문은 뺌
            self.assertEqual(m["이번에 받음"], 2)
            self.assertTrue(m["실패"] and m["실패"][0].startswith("d_f"))
            a = open(os.path.join(d, "d_a.csv"), encoding="utf-8-sig").read()
            self.assertNotIn("contact_email", a)
            c = list(csv.reader(open(os.path.join(d, "d_c.csv"), encoding="utf-8-sig")))
            self.assertEqual(c[0], ["year", "rating_decision", "건수"])
            self.assertEqual(c[1], ["2024", "PG", "2"])
            # 두 번째 실행: 바뀌지 않은 표는 다시 받지 않는다
            m2 = S.run(get=get, out=d, wait=0, log=lambda *a: None)
            self.assertEqual(m2["그대로"], 2)


if __name__ == "__main__":
    unittest.main()
