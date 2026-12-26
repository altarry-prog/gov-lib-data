"""경기도 돌봄·노인 기관 목록(2026-12-26): 어린이집·유치원·다함께돌봄센터·지역아동센터·경로당. 경기데이터드림 오픈API, 정의 catalog/gg_places.json.

왜: 읍면동 협력 기관 수(collectors/dong_partners.py)에 어린이집·유치원·다함께돌봄센터가 빠져 있었다. 전국 목록은 다른 누리집으로 넘기거나 변경금지라 경기도 것을 쓴다.
- 결과(data/gg_places/<서비스>.csv.gz)는 민간 기관의 이름·주소라 비공개(culture-research Release from-public)로만 옮긴다. 공개 쪽에는 meta.json 의 셈만 둔다.
- 정의에 적은 칸만 남긴다(COLS). 사람 이름(대표자·원장)·전화·팩스·누리집 칸은 비공개 표에도 적지 않는다.
- 좌표는 버리고 그 자리의 행정기관코드만 붙인다(collectors/standard.py 의 Dongs. 경계는 임시로 받아 sha256 을 맞춰 본다).
- 문을 닫은 곳은 '상태' 칸에 폐지·휴지로 적는다. 세는 쪽이 '운영'만 센다.
- 원천의 전체 줄 수와 꼭 맞고, 정의의 '적어도 줄 수'를 넘을 때만 쓴다. 아니면 앞서 받은 표를 그대로 두고 까닭을 meta 의 '이번 실행'에 원천이 준 말대로 적는다(키는 지움).
사용: GG_KEY=… python3 collectors/gg_places.py [--only ChildHouse] [--minutes 8]
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402
import dong_profile as D  # noqa: E402  주소
import gg  # noqa: E402
import standard  # noqa: E402  좌표 → 행정기관코드

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "gg_places")
CONF = os.path.join("catalog", "gg_places.json")
COLS = ["이름", "주소", "종류", "정원", "상태", "기준일", "행정기관코드"]
MOVED = "비공개로 옮김"
SAME = 0.01   # 똑같은 줄이 이보다 많으면 쪽 차례가 흔들려 빠진 곳이 있다고 본다


def text(v):
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def day(v):
    """'2016-11-02'·'20161102' → '20161102'. 날짜가 아니면(빈칸, '-', 0) ''."""
    n = re.sub(r"\D", "", text(v))
    return n[:8] if len(n) >= 8 and int(n[:8]) else ""


def state(r, t, today):
    """운영·휴지·폐지. 날짜 칸과 상태 칸 가운데 하나라도 닫았다고 하면 닫은 곳이다."""
    s = text(r.get(t.get("상태 칸")))
    if day(r.get(t.get("폐지일 칸"))) or re.search("폐|취소|말소", s):
        return "폐지"
    a, b = (day(r.get(c)) for c in t.get("휴지 칸") or ("", ""))
    if re.search("휴", s) or a and a <= today and (not b or b >= today):
        return "휴지"
    return "운영"


def shape(rows, t, dongs, today):
    """원천 줄 → COLS 칸만. 주소는 시군구까지 읽히는 첫 칸."""
    put = []
    for r in rows:
        a = [text(r.get(c)) for c in t["주소 칸"]]
        a = next((x for x in a if D.address(x)[1]), next((x for x in a if x), ""))
        put.append({"LCTN_ROAD_NM_ADDR": a, "LAT": r.get(t["좌표 칸"][0]), "LOT": r.get(t["좌표 칸"][1])})
    return [{"이름": text(r.get(t["이름 칸"])), "주소": p["LCTN_ROAD_NM_ADDR"], "종류": text(r.get(t.get("종류 칸"))), "정원": text(r.get(t.get("정원 칸"))),
             "상태": state(r, t, today), "기준일": text(r.get(t.get("기준일 칸"))), "행정기관코드": p["행정기관코드"]} for r, p in zip(rows, dongs.attach(put))]


def check(res, t):
    """써도 되는 목록인지. 안 되면 까닭."""
    rows, total = res["rows"], res["total"]
    if res["상태"] != "성공" or total is None or len(rows) != total:
        return f"{len(rows)}/{total}줄: {res['비고'] or '원천 전체 줄 수와 다름'}"
    if total < t["적어도 줄 수"]:
        return f"원천에 {total}줄뿐(적어도 {t['적어도 줄 수']}줄이어야 함). 원천이 목록을 바꾸는 중이거나 일부만 올린 것"
    lack = [c for c in [t["이름 칸"], *t["주소 칸"], *t["좌표 칸"], *([t["폐지일 칸"]] if t.get("폐지일 칸") else [])] if not any(c in r for r in rows)]
    if lack:
        return f"원천 칸이 정의와 다름: 없는 칸 {lack}"
    same = len(rows) - len({json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows})
    if same > SAME * total:
        return f"똑같은 줄이 {same}줄이라 쪽마다 차례가 흔들린 것으로 봄(빠진 곳이 있을 수 있음)"
    return ""


def write(path, rows):
    b = io.StringIO()
    w = csv.DictWriter(b, fieldnames=COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    with gzip.open(path + ".tmp", "wt", encoding="utf-8-sig", newline="") as f:
        f.write(b.getvalue())
    os.replace(path + ".tmp", path)


def tally(rows, total, t, today):
    """공개 쪽 meta 에 적을 셈(이름·주소 없음)."""
    on = [r for r in rows if r["상태"] == "운영"]
    days = sorted({r["기준일"] for r in rows if r["기준일"]})
    return {"이름": t["이름"], "수집일": today, "기준일": days[-1] if days else "", "원천 전체": total, "건수": len(rows),
            "상태마다": {s: sum(r["상태"] == s for r in rows) for s in ("운영", "휴지", "폐지")}, "운영 중 행정동을 붙인 수": sum(bool(r["행정기관코드"]) for r in on),
            "시군 수(운영)": len({D.address(r["주소"])[:2] for r in on if D.address(r["주소"])[1]}), "부천(운영)": sum(D.address(r["주소"])[:2] == ("경기도", "부천시") for r in on)}


def run(root=ROOT, only=None, get=None, dongs=None, conf=None, today=None, minutes=8.0, log=print, clock=time.monotonic):
    key = os.environ.get("GG_KEY", "")
    if not key:
        raise SystemExit("GG_KEY 가 없습니다(Secrets).")
    conf = conf or D.read_json(os.path.join(root, CONF))
    today = (today or dt.date.today()).isoformat()
    d = os.path.join(root, OUT)
    os.makedirs(d, exist_ok=True)
    old = D.read_json(os.path.join(d, "meta.json"))
    names = {t["res"] for t in conf["목록"]}
    got = {k: v for k, v in (old.get("표") or {}).items() if k in names}
    last = {}
    dongs = dongs or standard.Dongs(root=root)
    end = clock() + minutes * 60
    for t in conf["목록"]:
        k = t["res"]
        if only and k not in only:
            continue
        try:
            if clock() > end:
                raise ValueError("시간 한도로 이번에는 묻지 않음")
            res = gg.fetch(k, key, get=get, deadline=end, clock=clock)
            bad = check(res, t)
            if bad:
                raise ValueError(bad)
            rows = shape(res["rows"], t, dongs, today.replace("-", ""))
            write(os.path.join(d, k + ".csv.gz"), rows)
            got[k] = tally(rows, res["total"], t, today)
            last[k] = "성공"
        except Exception as e:  # noqa: BLE001  하나가 안 돼도 나머지는 받는다
            last[k] = ca.redact(str(e) or type(e).__name__, key)[:250]
        kept = "" if last[k] == "성공" else f" → 앞서 받은 {got[k]['수집일']} 표를 그대로 둠" if k in got else " → 표 없음"
        log(f"{k} {t['이름']}: {last[k]}{kept}")
    meta = {
        "자료": "경기도 돌봄·노인 기관 목록(어린이집·유치원·다함께돌봄센터·지역아동센터·경로당)", "원천": "https://data.gg.go.kr", "호출": "https://openapi.gg.go.kr/<서비스>", "정의": CONF.replace(os.sep, "/"),
        "수집일": max([v["수집일"] for v in got.values()], default=today), "기준일": ", ".join(f"{v['이름']} {v['기준일']}" for v in got.values() if v["기준일"]),
        "이용조건": conf["이용조건"], "상태": "실패" if not got else "성공" if set(got) == names else "일부", "건수": sum(v["건수"] for v in got.values()),
        "표": got, "이번 실행": {"날짜": today, "결과": last}, "칸": COLS,
        "저장방식": "기관마다의 표(이름·주소)는 비공개 culture-research Release from-public 에만 둔다. 공개 쪽은 이 셈과 data/dong_partners 의 읍면동마다 수뿐이다",
        "쓰는 곳": "collectors/dong_partners.py"}
    if old.get(MOVED):   # 이번에 받은 것이 없어도 앞서 옮긴 표시는 남긴다(다음 실행이 되돌려 쓴다)
        meta[MOVED] = old[MOVED]
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="쉼표로 나눈 서비스 이름")
    ap.add_argument("--minutes", type=float, default=8.0, help="이 시간이 지나면 새 쪽을 묻지 않는다")
    a = ap.parse_args()
    run(only=[x for x in a.only.split(",") if x], minutes=a.minutes)
