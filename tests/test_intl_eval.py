import json, os, sys, tempfile, unittest, csv
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import intl_eval as E  # noqa: E402


def get(u):
    if "nao.org.uk" in u:
        if "page=1&" in u:
            return json.dumps([{"id": 1, "date": "2026-01-02T00:00:00", "link": "https://nao/x", "title": {"rendered": "The financial resilience of museums &amp; galleries"}},
                               {"id": 2, "date": "2026-01-03", "link": "https://nao/y", "title": {"rendered": "Innovation in transport"}}])
        raise RuntimeError("HTTP Error 400: Bad Request")
    if "hm-treasury" in u:
        return json.dumps({"total": 2, "results": [{"title": "The Green Book", "link": "/gb", "public_timestamp": "2026-01-01"},
                                                   {"title": "Budget 2026", "link": "/b", "public_timestamp": "2026-01-01"}]})
    return json.dumps({"total": 1, "results": [{"title": "Taking Part survey", "link": "/tp", "format": "official_statistics", "public_timestamp": "2025-05-01"}]})


class T(unittest.TestCase):
    def test_lists_and_culture_tag(self):
        old = E.time.sleep
        E.time.sleep = lambda *a: None
        self.addCleanup(setattr, E.time, "sleep", old)
        with tempfile.TemporaryDirectory() as d:
            m = E.run(get=get, out=d, wait=0, log=lambda *a: None)
            self.assertEqual(m["건수"]["NAO 보고서"], 2)
            rows = {r["id"]: r for r in csv.DictReader(open(os.path.join(d, "nao_reports.csv"), encoding="utf-8-sig"))}
            self.assertEqual((rows["1"]["문화"], rows["2"]["문화"]), ("Y", ""))     # transport 는 sport 가 아님
            self.assertEqual(rows["1"]["제목"], "The financial resilience of museums & galleries")
            self.assertEqual(m["건수"]["재무부 평가 지침"], 1)


if __name__ == "__main__":
    unittest.main()
