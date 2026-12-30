"""공공데이터포털 표준데이터(전국 단위)를 받아 분야 저장소(예: altarry-prog/culture-standard)에 올릴 파일을 만든다.

- 목록: catalog/standard_sets.json (pk, slug, 이름, tn 서비스 이름, 갈래, 올릴 저장소)
- 호출: http://api.data.go.kr/openapi/<tn>?serviceKey=…&type=json&pageNo=&numOfRows=1000  (키 DATA_GO_KR_KEY, 기록에서 가림)
- 저장: <out>/<slug>/latest.csv.gz(정리본), <slug>/meta.json, <slug>/by_sigungu.csv(시군구 개수)
  전화·팩스·대표자 같은 칸은 빼고(gov-lib-data 와 같은 원칙), 나머지는 원천 칸 그대로 둔다.
  좌표는 catalog/coord_public.json(standard)에 적은 자료의 공공시설 줄만 남긴다(2026-12-15 사용자 결정).
- 개인정보(2026-12-23 사용자 결정): 사람을 가리키는 칸·이름은 뺀다(collectors/personal.py). 그런 자료의 온전한 표는 --raw 폴더에 두고
  워크플로가 비공개 culture-research Release(standard-full)로 올린다.
- 행정동 붙이기(2026-12-26): 목록에 "행정동": true 인 자료(경로당·지역아동센터)는 좌표를 버리기 전에 그 자리의 행정기관코드만 붙인다(읍면동마다 세는 collectors/dong_partners.py 가 씀).
  경계 파일은 catalog/dong_profile.json 의 주소에서 임시로 받아 sha256 을 맞춰 본다. 못 받은 날은 앞서 받은 표를 그대로 둔다.
- 저장소 크기를 늘리지 않게, 매달 원본 묶음은 Release 첨부파일로 올리고(워크플로가 함), 저장소 본문에는 최신 정리본만 둔다.
"""
import argparse, contextlib, csv, gzip, io, json, os, re, signal, sys, tempfile, threading, time, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402
import personal  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "standard_sets.json")
BASE = "http://api.data.go.kr/openapi/"
LICENSE = "공공데이터포털 표준데이터(공공누리 제1유형·이용허락범위 제한 없음이 원칙, 기관별 확인). 출처: 공공데이터포털"


def get_json(url, timeout=60):  # noqa: D401
    req = urllib.request.Request(url, headers={"User-Agent": "gov-lib-data"})
    for i in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(4 * (i + 1))
    raise last


def fetch(tn, key, get=get_json, size=1000, max_pages=500, log=print, seconds=0):
    rows, total, note, t0 = [], None, "", time.time()
    for page in range(1, max_pages + 1):
        if seconds and time.time() - t0 > seconds:   # 느린 날 자료 하나의 시간(SET_SECONDS)을 넘겨 파일로 받은 것까지 잃지 않게
            note = f"{page}쪽에서 시간이 다 됨"
            break
        q = urllib.parse.urlencode({"serviceKey": key, "type": "json", "pageNo": page, "numOfRows": size})
        try:
            d = get(f"{BASE}{tn}?{q}")
        except Exception as e:  # noqa: BLE001
            note = f"{page}쪽에서 끊김: " + ca.redact(str(e), key)[:150]
            break
        body = (d.get("response") or {}).get("body") or {}
        head = (d.get("response") or {}).get("header") or {}
        if head.get("resultCode") not in (None, "00", "0", "0000"):
            note = f"원천 응답 {head.get('resultCode')}: {head.get('resultMsg', '')}"[:150]
            break
        items = body.get("items") or []
        if isinstance(items, dict):
            items = items.get("item") or []
        if isinstance(items, dict):
            items = [items]
        if total is None:
            try:
                total = int(body.get("totalCount"))
            except (TypeError, ValueError):
                total = None
        rows += [{k.upper() if "_" in k else k: v for k, v in r.items()} for r in items]   # instt_code 처럼 작은 글자로 오는 칸을 파일 받기와 같은 이름으로
        if not items or (total is not None and len(rows) >= total) or len(items) < size:
            break
        time.sleep(0.2)
    status = "실패" if not rows else ("일부" if note or (total and len(rows) < total) else "성공")
    return {"rows": rows, "total": total, "note": note, "status": status}


FILE_BASE = "https://www.data.go.kr/download/"
FULL = 50000   # 포털 화면 안내(2026-12-28 봄): "그리드 형태의 데이터는 다운로드 건수가 5만 건으로 제한되며, 전체 데이터가 필요한 경우 API를 활용" → 넘는 자료는 catalog/standard_sets.json 에 tn 을 적어 API 로 받는다


def fetch_file(pk, get=get_json, per=10000, log=print):
    """키 없이 표준데이터 화면의 '다운로드' 순서대로 받는다(2026-11-29 확인):
    columList.json?pk=&ext=CSV → 칸·전체 건수·테이블 이름 → standard.json?publicDataPk=&colNmList=…&page=N"""
    try:
        h = get(f"{FILE_BASE}columList.json?pk={pk}&ext=CSV")
    except Exception as e:  # noqa: BLE001
        if "404" in str(e) or "Expecting value" in str(e):   # 2026-12-03: 유치원·학원은 파일 받기 화면이 없어짐(404)
            return {"rows": [], "total": None, "note": "포털 파일 받기 화면 없음(404)", "status": "원천 없음", "how": "file"}
        return {"rows": [], "total": None, "note": "파일 받기 칸 목록 실패: " + str(e)[:100], "status": "실패", "how": "file"}
    tv = h.get("tableVO") or {}
    total = int(h.get("totalCount") or 0)
    if not total:   # 2026-12-03: 영화상영관·체육시설·초중등학교·어린이놀이시설은 포털 파일 받기가 0건(칸 1개)
        return {"rows": [], "total": 0, "note": "포털 파일 받기 0건(원천이 비어 있음)", "status": "원천 없음", "how": "file"}
    cols = tv.get("colNmList") or [c.get("columCode") for c in h.get("columList") or []]
    if isinstance(cols, str):
        cols = [c for c in re.split(r"\s*,\s*", cols) if c]
    rows, note = [], ""
    for page in range(1, max(1, -(-total // per)) + 1):
        q = urllib.parse.urlencode([("publicDataPk", pk), ("totalCount", total), ("svcTableNm", tv.get("svcTableNm", "")),
                                    ("perPage", per), ("page", page)] + [("colNmList", c) for c in cols])
        try:
            d = get(f"{FILE_BASE}standard.json?{q}", timeout=180)
        except Exception as e:  # noqa: BLE001
            note = f"{page}쪽에서 끊김: " + str(e)[:100]
            break
        got = d if isinstance(d, list) else (d.get("data") or d.get("records") or [])
        rows += got
        if not got:
            break
        time.sleep(0.5)
    if not note and total == len(rows) == FULL:
        note = f"포털 파일 받기가 {FULL:,}건에서 잘림(포털 안내). 빠진 기관이 있어 시군구 개수를 전체로 보지 않기"
    status = "실패" if not rows else ("일부" if note or (total and len(rows) < total) else "성공")
    return {"rows": rows, "total": total, "note": note, "status": status, "how": f"{FILE_BASE}standard.json?publicDataPk={pk}"}


def get_bytes(url, timeout=120):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(4 * (i + 1))
    raise last


class Dongs:
    """좌표 → 행정기관코드. 경계는 처음 쓸 때 한 번만 받고 저장하지 않는다."""
    def __init__(self, get=get_bytes, root=ROOT, conf=None):
        self.get, self.root, self.conf, self.dongs, self.places = get, root, conf, None, None

    def load(self):
        import dong_profile as D   # 이 자료를 받을 때만
        conf = self.conf or D.read_json(os.path.join(self.root, "catalog", "dong_profile.json"))
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "dong.geojson")
            with open(p, "wb") as f:
                f.write(self.get(conf["경계"]["주소"]))
            if D.sha(p) != conf["경계"]["sha256"]:
                raise ValueError("행정동 경계의 sha256 이 정의와 다름")
            self.dongs = D.load_dongs(p, D.read_csv(os.path.join(self.root, "data", "codes", "sigungu.csv")), conf)
        self.D, self.places = D, D.Places(self.dongs)

    def code(self, r):
        """줄 하나의 행정기관코드. 좌표가 없거나 주소의 시군구와 다른 곳에 떨어지면 빈 글."""
        y, x = (next((v for v in (self.D.num(r.get(k)) for k in ks) if v), None) for ks in (("LAT", "LATITUDE"), ("LOT", "LONGITUDE")))
        i = self.places.find(x, y) if x and y else None
        if i is None:
            return ""
        a = next((v for v in (r.get(k) for k in ("LCTN_ROAD_NM_ADDR", "LCTN_ROAD_NM", "LCTN_LOTNO_ADDR", "RDNMADR", "LNMADR")) if v), "")
        return self.dongs[i]["행정기관코드"] if self.D.address(a)[:2] == self.dongs[i]["시"] else ""

    def attach(self, rows):
        if self.places is None:
            self.load()
        return [{**r, "행정기관코드": self.code(r)} for r in rows]


def write_gz(path, text):
    """내용이 같으면 파일도 같게(압축 머리글에 시각을 넣지 않음). 2026-12-30: 시각이 달라 원천이 그대로인 날에도 표 26종(9.5MB)이 새 파일로 쌓였다."""
    with open(path, "wb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as g:
        g.write(text.encode("utf-8-sig"))


def write(s, res, out, today, raw=None):
    d = os.path.join(out, s["slug"])
    os.makedirs(d, exist_ok=True)
    clean, n_coord = ca.clean_rows(res["rows"], ca.coord_rule("standard", s["slug"]))   # 공공시설 줄만 좌표 남김(2026-12-15)
    before = clean
    clean, _, why = personal.apply("standard", s["slug"], clean)   # 개인정보(2026-12-23)
    if raw and (why or clean is not before):
        os.makedirs(raw, exist_ok=True)
        full = list(dict.fromkeys(k for r in res["rows"] for k in r))
        with gzip.open(os.path.join(raw, f"standard-{s['slug']}.csv.gz"), "wt", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=full); w.writeheader(); w.writerows(res["rows"])
    cols = sorted({k for r in clean for k in r})
    dropped = sorted({k for r in res["rows"] for k in r} - set(cols))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols); w.writeheader(); w.writerows(clean)
    lp = os.path.join(d, "latest.csv.gz")
    if not why:
        write_gz(lp, buf.getvalue())
    elif os.path.exists(lp):
        os.remove(lp)
    counts = {}
    for r in res["rows"]:
        k = ca.region_of(r)
        counts[k] = counts.get(k, 0) + 1
    with open(os.path.join(d, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f); w.writerow(["시도", "시군구", "값"])
        for (a, b), v in sorted(counts.items()):
            w.writerow([a, b, v])
    meta = {"자료": s["name"], "pk": s["pk"], "원천": s["src"], "호출": res.get("how") or BASE + s["tn"], "받은 방법": "포털 화면 다운로드(키 없음)" if res.get("how", "").startswith(FILE_BASE) else "표준 API", "수집일": today,
            "상태": res["status"], "건수": len(res["rows"]), "원천전체건수": res["total"], "비고": res["note"],
            "남긴칸": cols, "버린칸": dropped, "좌표 남긴 줄": n_coord, "시군구수": len([k for k in counts if k[1]]),
            "저장방식": "최신 정리본(latest.csv.gz) + 시군구 개수. 원본 월별 묶음은 Release 첨부", "이용조건": LICENSE}
    if why:
        personal.private_meta(meta, why, "culture-research(비공개) Release standard-full")
    json.dump(meta, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return meta


def kept_rows(d, res):
    """받다가 끊겨 '일부'만 왔는데 앞서 받은 표가 더 길면 그 줄 수를, 아니면 0. 짧은 표가 온전한 표를 덮지 않게 한다(2026-12-25: 포털이 자주 끊긴 날)."""
    if res["status"] != "일부":
        return 0
    try:
        with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
            old = int(json.load(f).get("건수") or 0)
    except (OSError, ValueError):
        return 0
    return old if old > len(res["rows"]) else 0


API_SECONDS = 300   # 파일 받기가 모자랄 때 표준 API 에 쓸 시간(1,000줄씩)
SET_SECONDS = 600   # 한 자료에 쓸 시간. 평소 24종을 모두 받는 데 11분이다


STALLED = re.compile(r"timed out|timeout|Connection refused|unreachable", re.I)
UNREACHED = 75   # 포털에 안 닿아 한 종도 못 받았을 때의 끝남 값(standard-run.yml 이 본다)
STALL_STOP = 3   # 이만큼 잇달아 포털에 닿지도 못하면 그 실행은 그만둔다(한 자료에 5~9분씩 기다린다)


class SetTimeout(BaseException):   # 안쪽의 except Exception(다시 시도)이 삼키지 않게
    pass


class Unreached(Exception):
    pass


@contextlib.contextmanager
def set_limit(seconds):
    """한 자료가 멈추면 끊는다(주 갈래에서만)."""
    if seconds <= 0 or threading.current_thread() is not threading.main_thread():
        yield
        return
    def stop(*_):
        raise SetTimeout()
    old = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def last_day(d):
    try:
        with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
            return str(json.load(f).get("수집일") or "")
    except (OSError, ValueError):
        return ""


KEPT = "실패(앞선 정리본 유지)"   # kcisa 와 같은 말. progress.has_rows 가 받은 것으로 센다


def before(out, s, why):
    """이번에 못 받았지만 앞서 받은 표가 폴더에 그대로 있으면 요약에 그 표의 건수를 함께 적는다(실패는 실패로 보인다). 없으면 None.
    2026-12-27: 포털에 안 닿는 실행기에 걸린 날 32종이 모두 '실패'로 적혀, 표 26종이 그대로 있는데도 진행판이 0종 0줄이 되었다."""
    try:
        with open(os.path.join(out, s["slug"], "meta.json"), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    if not str(m.get("상태", "")).startswith(("성공", "일부")) or not m.get("건수"):
        return None
    return {"자료": s["name"], "상태": KEPT, "건수": m["건수"], "시군구수": m.get("시군구수"),
            "비고": " / ".join(x for x in (f"앞 표({m.get('수집일') or '날짜 모름'}): {why}", m.get("비고")) if x)}


def old_summary(out):
    try:
        with open(os.path.join(out, "_summary.json"), encoding="utf-8") as f:
            return json.load(f).get("결과") or {}
    except (OSError, ValueError):
        return {}


def receive(s, key, log):
    res = fetch_file(s["pk"], log=log)          # 먼저 키 없는 파일 받기(표준 API 는 2026-11-29 전부 시간 초과)
    if res["status"] != "성공" and key and s.get("tn"):
        api = fetch(s["tn"], key, log=log, seconds=API_SECONDS)
        if len(api["rows"]) > len(res["rows"]):
            res = api
        else:   # 파일 받기 결과를 쓰되(하나도 못 받았어도), API 로 왜 못 채웠는지 남긴다(활용신청 전이면 여기에 보인다)
            res = {**res, "note": f"{res['note']} / API 로도 못 채움: {api['note'] or str(len(api['rows'])) + '줄'}"}
    return res


def run(out, only=None, log=print, raw=None, minutes=0, dongs=None):
    """minutes 를 주면 그 시간이 지난 뒤에는 새 자료를 시작하지 않고 받은 것까지 저장한다. 2026-12-25: 포털이 느려 3시간 한도에 취소되면서
    그 실행에서 받은 것을 모두 잃었다. 못 받은 자료는 앞서 받은 표가 그대로 남고, 다음 실행이 가장 오래된 것부터 받는다."""
    key = os.environ.get("DATA_GO_KR_KEY", "")
    sets = json.load(open(CAT, encoding="utf-8"))["sets"]
    if only:
        sets = [s for s in sets if s["slug"] in only.split(",") or s["pk"] in only.split(",")]
    today = ca.TODAY.isoformat()
    summary = {s["slug"]: None for s in sets}   # 요약의 차례는 목록 그대로
    t0, dongs, stalled, fresh = time.time(), dongs or Dongs(), 0, 0
    for s in sorted(sets, key=lambda s: last_day(os.path.join(out, s["slug"]))):
        if minutes and time.time() - t0 > minutes * 60:
            res = {"rows": [], "status": "실패", "note": "시간이 다 되어 다음 실행에 받음. 앞서 받은 표는 그대로"}
        elif stalled >= STALL_STOP:   # 2026-12-27: 두 시간 내내 한 종도 못 받고 '성공'으로 끝남. 다음 실행은 다른 실행기라 거의 된다
            res = {"rows": [], "status": "실패", "note": "이 실행기에서는 포털에 안 닿아 그만둠. 다음 실행에 받음"}
        else:
            try:
                with set_limit(SET_SECONDS if minutes else 0):
                    res = receive(s, key, log)
            except SetTimeout:
                res = {"rows": [], "status": "실패", "note": f"{SET_SECONDS}초 넘게 걸려 건너뜀. 앞서 받은 표는 그대로"}
            stalled = stalled + 1 if not res["rows"] and res["status"] == "실패" and STALLED.search(res["note"]) else 0
            if stalled == STALL_STOP:
                log(f"::warning::잇달아 {stalled}종 접속 시간 초과 — 이 실행기에서는 포털에 안 닿음, 나머지는 다음 실행")
        if s.get("행정동") and res["rows"]:
            try:
                res = {**res, "rows": dongs.attach(res["rows"])}
            except (OSError, ValueError, KeyError) as e:
                res = {"rows": [], "status": "실패", "note": f"행정동을 붙이지 못해 앞서 받은 표를 그대로 둠: {str(e)[:80]}"}
        old = kept_rows(os.path.join(out, s["slug"]), res)
        if old:
            m = {"자료": s["name"], "상태": "실패", "비고": f"{len(res['rows'])}줄만 받아 앞서 받은 {old}줄을 그대로 둠. {res['note']}".strip()}
        elif res["rows"]:
            m = write(s, res, out, today, raw)
            fresh += 1
        else:
            m = {"자료": s["name"], "상태": res["status"], "비고": res["note"]}
        if m["상태"] == "실패":
            m = before(out, s, m["비고"]) or m
        summary[s["slug"]] = {k: m.get(k) for k in ("자료", "상태", "건수", "시군구수", "비고")}
        log(f"{s['slug']}: {m.get('상태')} {m.get('건수', '')} {m.get('비고', '')}")
    os.makedirs(out, exist_ok=True)
    if only:   # 골라 받은 실행이 나머지 자료를 요약에서 지우지 않게(2026-12-26: 두 종만 받자 진행판이 24종 → 2종)
        summary = {**old_summary(out), **summary}
    json.dump({"수집일": today, "이번에 받은 자료": fresh, "결과": summary}, open(os.path.join(out, "_summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    if stalled >= STALL_STOP and not fresh:   # 한 종도 못 받았으면 '성공'으로 끝내지 않는다(점검이 보고 다시 부르게)
        raise Unreached("이 실행기에서는 포털에 안 닿아 한 종도 못 받음. 앞서 받은 표는 그대로, 다시 부르면 됨")
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--only")
    ap.add_argument("--raw", help="개인정보 때문에 덜 공개하는 자료의 온전한 표를 둘 폴더(비공개 Release 로 올림)")
    ap.add_argument("--minutes", type=float, default=0, help="이 시간이 지나면 새 자료를 시작하지 않는다(0 은 제한 없음)")
    a = ap.parse_args(argv)
    try:
        run(a.out, a.only, raw=a.raw, minutes=a.minutes)
    except Unreached as e:   # 워크플로가 이 값을 보고 다른 실행기에서 한 번 더 받는다
        print(f"::error::{e}")
        return UNREACHED
    return 0


if __name__ == "__main__":
    sys.exit(main())
