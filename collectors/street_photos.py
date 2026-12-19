"""부천 공공도서관 둘레의 열린 거리 사진(Mapillary) 수를 센다 — 사진은 받지 않고 수·최근 촬영일·360도 여부만(2026-12-19).

까닭: 디오라마(H34) 디테일용 '무료 로드뷰' 확인(gov-ax-lab handoff/inbox/2026-12-18-열린거리사진-확인.md).
원천: Mapillary API v4 https://graph.mapillary.com/images (사진 CC BY-SA 4.0, 얼굴·번호판 자동 흐림). 키 MAPILLARY_TOKEN(Secrets).
대상: catalog/street_photo_libs.json(공공시설 좌표만). 결과: data/street_photos/by_library.csv, meta.json.
개인정보: 사진 id·찍은 사람·좌표를 남기지 않는다(관별 수만). 한 관이 실패해도 건너뛰고 끝까지 간다.
"""
import csv, datetime as dt, json, math, os, sys, time, urllib.parse, urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
API = "https://graph.mapillary.com/images"
RADII = (100, 300)


def dist_m(a, b, c, d):
    r = 6371000.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def bbox(lat, lon, m):
    dlat = m / 111320.0
    dlon = m / (111320.0 * math.cos(math.radians(lat)))
    return f"{lon - dlon:.6f},{lat - dlat:.6f},{lon + dlon:.6f},{lat + dlat:.6f}"


def http_get(url, timeout=60):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gov-lib-data street-photos"}), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            if i == 3:
                raise
            time.sleep(5 * (i + 1))


def count_one(lib, token, get=http_get):
    q = {"access_token": token, "fields": "id,captured_at,is_pano,geometry", "bbox": bbox(lib["위도"], lib["경도"], max(RADII)), "limit": 2000}
    data = get(API + "?" + urllib.parse.urlencode(q)).get("data", [])
    row = {"도서관": lib["이름"]}
    for m in RADII:
        near = []
        for it in data:
            lon, lat = (it.get("geometry") or {}).get("coordinates", [None, None])[:2]
            if lat is not None and dist_m(lib["위도"], lib["경도"], lat, lon) <= m:
                near.append(it)
        days = [int(x["captured_at"]) for x in near if x.get("captured_at")]
        row[f"{m}m 사진 수"] = len(near)
        row[f"{m}m 360도 수"] = sum(1 for x in near if x.get("is_pano"))
        row[f"{m}m 최근 촬영일"] = dt.datetime.fromtimestamp(max(days) / 1000, dt.timezone.utc).date().isoformat() if days else ""
    row["2,000장 한도"] = "닿음(더 있을 수 있음)" if len(data) >= 2000 else ""
    return row


def run(token=None, root=ROOT, get=http_get, today=None, log=print):
    token = token if token is not None else os.environ.get("MAPILLARY_TOKEN", "")
    libs = json.load(open(os.path.join(root, "catalog", "street_photo_libs.json"), encoding="utf-8"))["도서관"]
    out = os.path.join(root, "data", "street_photos")
    os.makedirs(out, exist_ok=True)
    today = (today or dt.date.today()).isoformat()
    rows, fails = [], []
    if token:
        for lib in libs:
            try:
                rows.append(count_one(lib, token, get=get))
            except Exception as e:  # noqa: BLE001
                fails.append(f"{lib['이름']}: {str(e).replace(token, '***')[:100]}")
            time.sleep(0.5)
    cols = ["도서관"] + [f"{m}m {k}" for m in RADII for k in ("사진 수", "360도 수", "최근 촬영일")] + ["2,000장 한도"]
    if rows:
        with open(os.path.join(out, "by_library.csv"), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    meta = {"자료": "부천 공공도서관 둘레 열린 거리 사진 수(Mapillary)", "원천": API, "원천 안내": "https://www.mapillary.com/developer/api-documentation",
            "수집일": today, "기준일": f"수집 시점({today})", "이용조건": "사진은 CC BY-SA 4.0(Mapillary). 여기엔 관별 수만 남김(사진·찍은 사람·좌표 없음)",
            "대상": f"catalog/street_photo_libs.json {len(libs)}관", "반경(m)": list(RADII), "받은 관": len(rows), "실패": fails,
            "상태": "키 없음(MAPILLARY_TOKEN)" if not token else ("성공" if len(rows) == len(libs) else ("일부" if rows else "실패"))}
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("받은 관", "상태")}, ensure_ascii=False), "실패", len(fails))
    return meta


if __name__ == "__main__":
    m = run()
    sys.exit(0)
