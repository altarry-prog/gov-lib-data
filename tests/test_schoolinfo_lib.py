import csv, json, os, sys, tempfile, unittest, urllib.parse, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import schoolinfo_lib as S


def get(u):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
    if "sidoCode" not in q:
        return json.dumps({"resultCode": "fail", "resultMsg": "시도 코드(sidoCode)는 필수 정보입니다."}).encode()
    if q["schulKndCode"] != "02" or q["sidoCode"] != "41":
        return json.dumps({"resultCode": "success", "list": []}).encode()
    return json.dumps({"resultCode": "success", "list": [
        {"SCHUL_NM": "부천상동초등학교", "ADRCD_NM": "경기도 부천시", "BOOK_CNT": "15000", "CHRG_NM": "홍길동", "USER_TELNO": "032"}]}).encode()


class T(unittest.TestCase):
    def test_run_drops_person_columns(self):
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="SIKEY7", get=get, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0)
            p = os.path.join(d, "2026", "초등_자료보유.csv")
            body = open(p, encoding="utf-8-sig").read()
            self.assertIn("부천상동초등학교", body)
            self.assertNotIn("홍길동", body)
            self.assertNotIn("USER_TELNO", body)
            self.assertEqual(m["상태"], "완료")
            self.assertEqual(m["줄 수"]["2026 초등 자료보유"], 1)      # 경기만 자료, 다른 시도는 빈 목록
            self.assertNotIn("SIKEY7", json.dumps(m, ensure_ascii=False))


def get_need_sgg(u):
    """2026-12-02 실제 응답: 시군구 '전체'(00000)도 안 받고 시군구 코드를 요구하는 경우."""
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
    if q.get("sggCode", "00000") == "00000":
        return json.dumps({"resultCode": "fail", "resultMsg": "시군구 코드(sggCode)는 필수 정보입니다."}).encode()
    if q["sggCode"] == "41190":
        raise OSError("timed out")        # 한 시군구 망 오류 → 그것만 건너뛰고 계속
    if q["schulKndCode"] == "02" and q["sggCode"] == "41192":
        return json.dumps({"resultCode": "success", "list": [{"SCHUL_NM": "부천상동초등학교", "BOOK_CNT": "15000"}]}).encode()
    return json.dumps({"resultCode": "success", "list": []}).encode()


class SggFallback(unittest.TestCase):
    def test_sgg_loop_and_network_error(self):
        sgg = {"41": {"41190": "부천시", "41192": "부천시 원미구"}}
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="SIKEY7", get=get_need_sgg, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0, sgg=sgg)
            body = open(os.path.join(d, "2026", "초등_자료보유.csv"), encoding="utf-8-sig").read()
            self.assertIn("부천상동초등학교", body)
            self.assertIn("41192", body)                      # 어느 시군구로 받았는지 남김
            self.assertEqual(m["상태"], "일부")                # 망 오류 한 건은 기록
            self.assertTrue(any("41190" in x for x in m["건너뜀"]))
            self.assertNotIn("SIKEY7", json.dumps(m, ensure_ascii=False))

    def test_budget_stops_and_records(self):
        ticks = iter(range(0, 10 ** 6, 100))
        with tempfile.TemporaryDirectory() as d:
            m = S.run(out=d, key="K", get=get, today=dt.date(2026, 12, 2), log=lambda *a: None, wait=0,
                      sgg={}, budget=150, clock=lambda: next(ticks))
            self.assertTrue(m["시간 다 됨"])
            self.assertEqual(m["상태"], "일부")
            self.assertTrue(any("시간 다 됨" in x for x in m["건너뜀"]))

    def test_refresh_counts_bundles_for_the_chain(self):
        """2026-12-29: 다시 받는 묶음은 '줄 수' 칸 수가 안 늘어 이어 달리기가 9묶음을 남기고 멈췄다 → 이번에 받은 묶음을 따로 적는다."""
        with tempfile.TemporaryDirectory() as d:
            go = lambda day, budget, step: S.run(out=d, key="K", get=lambda u: json.dumps({"resultCode": "success", "list": [{"SCHUL_CODE": "1", "SCHUL_NM": "가"}]}).encode(),
                                                 today=day, log=lambda *a: None, wait=0, sgg={}, budget=budget, clock=lambda c=iter(range(0, 10 ** 7, step)): next(c))
            first = go(dt.date(2026, 11, 1), 10 ** 9, 1)
            self.assertEqual((first["이번에 받은 묶음"], first["시간 다 됨"]), (45, False))
            part = go(dt.date(2026, 12, 29), 1000, 100)
            self.assertTrue(part["시간 다 됨"])
            self.assertEqual(len(part["줄 수"]), 45)
            self.assertTrue(0 < part["이번에 받은 묶음"] < 30)
            rest = go(dt.date(2026, 12, 29), 10 ** 9, 1)
            self.assertEqual(part["이번에 받은 묶음"] + rest["이번에 받은 묶음"], 30)      # 지난해·올해 묶음만 다시 받음
            again = go(dt.date(2026, 12, 29), 10 ** 9, 1)
            self.assertEqual((again["이번에 받은 묶음"], again["시간 다 됨"], again["상태"]), (0, False, "완료"))

    def test_sgg_list_file(self):
        sg = S.load_sgg()
        self.assertIn("41", sg)
        self.assertIn("부천", "".join(sg["41"].values()))


class TNoData(unittest.TestCase):
    def test_no_data_is_not_failure_and_sejong_listed(self):
        """2026-12-03: '해당 시도 및 시군구에 데이터가 존재하지 않습니다'는 빈칸, 세종은 시군구 목록에 있어야 한다."""
        self.assertIn("36110", S.load_sgg().get("36", {}))
        def get(u):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(u).query))
            if q.get("sggCode") == "00000":
                return json.dumps({"resultCode": "fail", "resultMsg": "시군구 코드(sggCode)는 필수 정보입니다."}).encode()
            return json.dumps({"resultCode": "fail", "resultMsg": "해당 시도 및 시군구에 데이터가 존재하지 않습니다."}).encode()
        rows, notes, _ = S.fetch_sido(get, "K", 0, ["11110", "11140"], pbanYr="2024", schulKndCode="05", depthNo="01", sidoCode="11")
        self.assertEqual((rows, notes), ([], []))


class SkipRecentTest(unittest.TestCase):
    def test_recent_bundle_skipped(self):
        import tempfile, json as _j, datetime as _d, os as _o
        import schoolinfo_lib as S
        with tempfile.TemporaryDirectory() as d:
            y = 2026
            for kn in S.KINDS.values():
                for dn in S.DEPTHS.values():
                    p = _o.path.join(d, str(y - 1), f"{kn}_{dn}.csv"); _o.makedirs(_o.path.dirname(p), exist_ok=True); open(p, "w").write("a\n1\n")
            keys = {f"{y-1} {kn} {dn}": 1 for kn in S.KINDS.values() for dn in S.DEPTHS.values()}
            _j.dump({"줄 수": keys, "수집일": "2026-12-01"}, open(_o.path.join(d, "meta.json"), "w"))
            asked = []
            def get(u, timeout=60):
                asked.append(u)
                if "2025" in u:
                    raise AssertionError("2025 는 25일 안에 받았으니 건너뛰어야 함")
                return '{"resultCode":"success","list":[]}'
            S.run(out=d, key="K", get=get, today=_d.date(2026, 12, 3), log=lambda *a: None, wait=0, sgg={})


class TDisk(unittest.TestCase):
    def test_existing_old_files_counted(self):
        """지난 실행이 남긴 2년 전 파일이 '줄 수'에 없으면 파일에서 세어 채운다(현황판 39/45 멈춤)."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "2024", "초등_자료보유.csv"); os.makedirs(os.path.dirname(p))
            open(p, "w", encoding="utf-8-sig").write("SCHUL_NM\n가\n나\n")
            json.dump({"줄 수": {}, "수집일": "2026-12-01"}, open(os.path.join(d, "meta.json"), "w"))
            m = S.run(out=d, key="K", get=lambda u, timeout=60: '{"resultCode":"success","list":[]}',
                      today=dt.date(2026, 12, 7), log=lambda *a: None, wait=0, sgg={})
            self.assertEqual(m["줄 수"].get("2024 초등 자료보유"), 2)
