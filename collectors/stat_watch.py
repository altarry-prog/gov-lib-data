"""통계 누리집 새 글 감시(2026-12-16).

catalog/stat_watch.json 의 감시마다 목록 첫 쪽(목록 API 또는 게시판)만 받아, 앞서 본 글과 견준다.
- 새 글 → data/_watch/stat_watch_new.csv 맨 끝에 한 줄(감시·날짜·제목·키), '부를 워크플로'가 있으면 data/_watch/_dispatch.json 에 적는다
  (워크플로가 gh 로 부른다. 같은 워크플로는 한 번만).
- 처음 보는 감시는 지금 있는 글을 '본 것'으로만 적는다(부르지 않음).
- 감시 하나가 실패해도(망 오류·주소 바뀜) 다음 감시로 간다. 실패는 상태 파일에 '마지막 실패'로.
- 글 본문·개인 이름·연락처는 저장하지 않는다(제목·날짜·주소만).
사용: python3 collectors/stat_watch.py [--only id1,id2]
"""
import argparse
import csv
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import web_boards as W  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "stat_watch.json")
OUT = os.path.join(ROOT, "data", "_watch")
KEEP = 300   # 감시마다 기억하는 키 수(오래된 것부터 버림)


def items_of(w, get):
    """감시 하나의 지금 목록: [{키, 제목, 날짜}]."""
    raw = get(w["url"])
    if w["kind"] == "json":
        d = json.loads(raw)
        for k in (w.get("목록") or "").split(".") if w.get("목록") else []:
            d = d[k]
        return [{"키": str(x.get(w["키"], "")), "제목": str(x.get(w["제목"], ""))[:200], "날짜": str(x.get(w.get("날짜", ""), ""))[:10]}
                for x in d if str(x.get(w["키"], "")).strip()]
    rows = W.parse_list(raw, {"item": w["item"]}, w["url"])
    return [{"키": r["주소"], "제목": r["제목"][:200], "날짜": r["날짜"]} for r in rows]


def run(only=None, get=None, cat=CAT, out=OUT, today=None, log=print):
    get = get or (lambda u: W.http(u, timeout=40, tries=3, wait=5))
    today = today or dt.date.today().isoformat()
    watches = json.load(open(cat, encoding="utf-8"))["watch"]
    os.makedirs(out, exist_ok=True)
    sp = os.path.join(out, "stat_watch.json")
    try:
        with open(sp, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    new_rows, dispatch, summary = [], {}, {}
    for w in watches:
        if only and w["id"] not in only:
            continue
        st = state.setdefault(w["id"], {"본 키": []})
        try:
            items = items_of(w, get)
        except Exception as e:  # noqa: BLE001 — 한 감시 실패로 멈추지 않는다
            st["마지막 실패"] = {"날짜": today, "오류": str(e)[:160]}
            summary[w["id"]] = "실패"
            log(f"{w['id']}: 실패 {str(e)[:120]}")
            continue
        if not items:
            st["마지막 실패"] = {"날짜": today, "오류": "목록 0건(주소·글 모양이 바뀌었는지 확인)"}
            summary[w["id"]] = "빈 목록"
            log(f"{w['id']}: 빈 목록")
            continue
        seen = set(st["본 키"])
        first = not st["본 키"]
        fresh = [x for x in items if x["키"] not in seen]
        if not first:
            for x in fresh:
                new_rows.append({"찾은날": today, "감시": w["id"], "날짜": x["날짜"], "제목": x["제목"], "키": x["키"]})
            if fresh and w.get("부를 워크플로"):
                dispatch[w["부를 워크플로"]] = w.get("입력") or {}
        st["본 키"] = ([x["키"] for x in fresh] + st["본 키"])[:KEEP]
        st["마지막 확인"] = today
        st.pop("마지막 실패", None)
        summary[w["id"]] = "처음(본 것으로 적음)" if first else f"새 {len(fresh)}"
        log(f"{w['id']}: {summary[w['id']]} / 목록 {len(items)}")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    if new_rows:
        np = os.path.join(out, "stat_watch_new.csv")
        head = not os.path.exists(np)
        with open(np, "a", encoding="utf-8-sig" if head else "utf-8", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=["찾은날", "감시", "날짜", "제목", "키"])
            if head:
                wr.writeheader()
            wr.writerows(new_rows)
    with open(os.path.join(out, "_dispatch.json"), "w", encoding="utf-8") as f:
        json.dump(dispatch, f, ensure_ascii=False)
    return {"요약": summary, "새 글": len(new_rows), "부를 것": dispatch}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    r = run(only={x for x in a.only.split(",") if x} or None)
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
