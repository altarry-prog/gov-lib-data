#!/usr/bin/env python3
"""색인 화면 자료와 변경 기록 만들기(2026-12-12).

catalog/all_index.json(unify 가 만드는 전체 색인)을 읽어
- docs/index_data.json : 색인 화면(docs/catalog.html)이 읽는 가벼운 표(칸 이름 + 줄)
- docs/changes.json    : 실행마다 '새 자료·없어진 자료·건수 바뀜·상태 바뀜'(최근 60번)
을 쓴다. 바뀐 것은 지난 docs/index_data.json 과 견줘 찾는다. 망을 쓰지 않는다.
"""
import datetime as dt
import json
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
COLS = ["저장소", "폴더", "자료", "분야", "원천", "수집일", "기준일", "이용조건", "상태", "건수", "시군구 자료", "갱신 주기", "다음 갱신",
        "공간 단위", "연도 범위", "코드 붙은 줄", "비공개로 옮김",   # 갱신 칸 2026-12-16, 뒤 네 칸 2026-12-23(H45)
        "칸 수", "꼬리표", "자료 연도", "연도 근거", "시군구 수", "부천", "같은 자료", "살펴볼 것"]   # 2026-12-25 collectors/index_more.py
KEEP, CAP = 60, 200   # 기록 남길 실행 수, 한 실행에서 목록마다 남길 줄 수


def num(v):
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None


def next_month(o, r):
    """기준월이 다음 달로 넘어가 처음부터 다시 받는 중인가(2027-01-02: 정보나루 시군구 인기대출이 달마다 2,617 → 360 조합으로 '크게 준 자료'가 됨). 줄을 잃은 것이 아니다."""
    a, b = str(o.get("기준일") or ""), str(r.get("기준일") or "")
    return bool(re.fullmatch(r"\d{4}-\d{2}", a) and re.fullmatch(r"\d{4}-\d{2}", b) and b > a and str(r.get("상태") or "").startswith("일부"))


def diff(old_rows, new_rows):
    """(저장소, 폴더)로 견줘 바뀐 것을 돌려준다."""
    k = lambda r: f"{r.get('저장소', '')}/{r.get('폴더', '')}"
    old, new = {k(r): r for r in old_rows}, {k(r): r for r in new_rows}
    out = {"새 자료": [], "없어진 자료": [], "건수 바뀜": [], "상태 바뀜": []}
    for key, r in new.items():
        o = old.get(key)
        if o is None:
            out["새 자료"].append({"자료": r.get("자료", ""), "저장소": r.get("저장소", ""), "폴더": r.get("폴더", ""), "건수": r.get("건수", "")})
            continue
        a, b = num(o.get("건수")), num(r.get("건수"))
        if a is not None and b is not None and a != b:
            fresh = next_month(o, r)
            out["건수 바뀜"].append({"자료": r.get("자료", ""), "저장소": r.get("저장소", ""), "폴더": r.get("폴더", ""), "앞": a, "지금": b, "차이": b - a,
                                 "크게 줆": bool(a and b < a * 0.8 and not fresh), **({"새 달을 받는 중": True} if fresh else {})})   # 20% 넘게 줄면 살펴볼 것
        if (o.get("상태") or "") != (r.get("상태") or ""):
            out["상태 바뀜"].append({"자료": r.get("자료", ""), "저장소": r.get("저장소", ""), "폴더": r.get("폴더", ""), "앞": o.get("상태", ""), "지금": r.get("상태", "")})
    for key, o in old.items():
        if key not in new:
            out["없어진 자료"].append({"자료": o.get("자료", ""), "저장소": o.get("저장소", ""), "폴더": o.get("폴더", "")})
    out["건수 바뀜"].sort(key=lambda x: -abs(x["차이"]))
    return out


def run(root=ROOT, now=None, log=print):
    now = now or dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    src = json.load(open(os.path.join(root, "catalog", "all_index.json"), encoding="utf-8"))
    rows = src.get("자료", [])
    docs = os.path.join(root, "docs")
    os.makedirs(docs, exist_ok=True)
    dp, cp = os.path.join(docs, "index_data.json"), os.path.join(docs, "changes.json")
    first = not os.path.exists(dp)
    old_rows = []
    if not first:
        try:
            od = json.load(open(dp, encoding="utf-8"))
            old_rows = [dict(zip(od["칸"], r)) for r in od["줄"]]
        except Exception:  # noqa: BLE001  깨진 앞 파일은 처음으로 본다
            first = True
    json.dump({"갱신": now.strftime("%Y-%m-%d %H:%M"), "자료 수": len(rows), "칸": COLS, "줄": [[r.get(c, "") for c in COLS] for r in rows]},
              open(dp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    hist = []
    if os.path.exists(cp):
        try:
            hist = json.load(open(cp, encoding="utf-8")).get("기록", [])
        except Exception:  # noqa: BLE001
            hist = []
    if first:
        entry = {"때": now.strftime("%Y-%m-%d %H:%M"), "자료 수": len(rows), "처음": True, "수": {}}
    else:
        d = diff(old_rows, rows)
        if not any(d.values()):
            log(f"색인 {len(rows)}묶음, 바뀐 것 없음")
            return {"자료 수": len(rows), "바뀜": 0}
        entry = {"때": now.strftime("%Y-%m-%d %H:%M"), "자료 수": len(rows), "수": {k: len(v) for k, v in d.items()},
                 "늘어난 줄": sum(x["차이"] for x in d["건수 바뀜"] if x["차이"] > 0),
                 "크게 준 자료": sum(1 for x in d["건수 바뀜"] if x["크게 줆"])}
        entry.update({k: v[:CAP] for k, v in d.items()})
    hist = ([entry] + hist)[:KEEP]
    json.dump({"갱신": entry["때"], "기록": hist}, open(cp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    log(f"색인 {len(rows)}묶음, 바뀜 {entry['수']}")
    return {"자료 수": len(rows), "바뀜": sum(entry["수"].values())}


if __name__ == "__main__":
    run()
