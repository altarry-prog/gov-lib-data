"""경기데이터드림(openapi.gg.go.kr) 문화 오픈API 31종을 받는다(catalog/gg_apis.json).

- 요청: https://openapi.gg.go.kr/<서비스>?KEY=&Type=json&pIndex=N&pSize=1000 (화면의 요청주소·기본인자, 2026-11-30 확인)
- 응답: {"<서비스>": [{"head": [{"list_total_count": n}, {"RESULT": {"CODE": "INFO-000"}}]}, {"row": [...]}]}
- 저장은 culture_api.save 그대로(전화·좌표·사람 이름 칸 빼기, 시군구 개수, meta.json). 시군 이름(SIGUN_NM)이 있으면 시도=경기도.
- 키는 Secrets GG_KEY. 파일·기록에 남기지 않는다(오류 문장에서도 지움).
사용: python3 collectors/gg.py run [--only TBGGIBLLBR]
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "gg_apis.json")
OUT = os.path.join(ROOT, "data", "gg")
LICENSE = "경기데이터드림 공공데이터(공공누리 제1유형 원칙, 데이터별 확인). 출처: 경기데이터드림 data.gg.go.kr"


def parse(text, res):
    d = json.loads(text)
    if res not in d:   # 자료 없음·키 오류는 {"RESULT": {"CODE": ..., "MESSAGE": ...}}
        r = d.get("RESULT") or {}
        return [], None, f"{r.get('CODE', '')} {r.get('MESSAGE', '')}".strip()
    total, rows, code = None, [], ""
    for part in d[res]:
        for h in part.get("head", []) or []:
            if "list_total_count" in h:
                total = int(h["list_total_count"])
            if "RESULT" in h:
                code = h["RESULT"].get("CODE", "")
        rows += part.get("row", []) or []
    return rows, total, "" if code in ("", "INFO-000") else code


def fetch(res, key, get=None, size=300, max_pages=600, log=print, deadline=None, clock=time.monotonic):
    get = get or (lambda u: ca.http_get(u, timeout=150))   # 2026-11-30: 1000줄씩은 학교도서관·전문도서관·출판사에서 시간 초과 → 300줄, 150초
    rows, total, note = [], None, ""
    for p in range(1, max_pages + 1):
        if deadline is not None and clock() > deadline:   # 2026-12-04: 실행 시간 한도에 걸리면 받은 것까지 다 잃는다 → 그 전에 멈추고 일부로 남김
            note = f"시간 한도로 {p}쪽에서 멈춤(다음 실행에서 다시)"
            break
        q = urllib.parse.urlencode({"KEY": key, "Type": "json", "pIndex": p, "pSize": size})
        try:
            got, t, err = parse(get(f"https://openapi.gg.go.kr/{res}?{q}"), res)
        except Exception as e:  # noqa: BLE001
            note = f"{p}쪽에서 끊김: " + ca.redact(str(e), key)[:150]
            break
        if err:
            note = ca.redact(err, key)[:150]
            break
        total = t if t is not None else total
        rows += got
        if not got or (total is not None and len(rows) >= total) or len(got) < size:
            break
        time.sleep(0.3)
    for r in rows:
        if r.get("SIGUN_NM") and not any(r.get(k) for k in ca.ADDR_KEYS):
            r.setdefault("시도", "경기도")
            r.setdefault("시군구", r["SIGUN_NM"])
    status = "실패" if not rows else ("일부" if note or (total and len(rows) < total) else "성공")
    return {"rows": rows, "total": total, "비고": note, "상태": status, "url": f"https://openapi.gg.go.kr/{res}"}


def run(only=None, get=ca.http_get, out=OUT, cat=CAT, log=print, today=None, budget_min=None, clock=time.monotonic):
    key = os.environ.get("GG_KEY", "")
    if not key:
        raise SystemExit("GG_KEY 가 없습니다(Secrets).")
    today = (today or dt.date.today()).isoformat()
    with open(cat, encoding="utf-8") as f:
        items = json.load(f)["목록"]
    # 2026-12-04: 워크플로 60분 한도에 걸려 취소되면 아무것도 반영되지 않는다(12-04 03:53Z, 체육시설 응답 지연).
    #   GG_BUDGET_MIN(기본 40분)이 지나면 새 쪽·새 서비스를 시작하지 않고 받은 것만 남긴다.
    budget_min = float(budget_min if budget_min is not None else os.environ.get("GG_BUDGET_MIN") or 40)
    deadline = clock() + budget_min * 60
    # only 로 일부만 다시 받아도 다른 서비스의 지난 결과는 지우지 않는다
    sp = os.path.join(out, "_summary.json")
    try:
        summary = (json.load(open(sp, encoding="utf-8")) or {}).get("결과") or {}
    except (OSError, ValueError):
        summary = {}
    for it in items:
        if only and it["res"] not in only:
            continue
        if clock() > deadline:
            old = summary.get(it["res"]) or {"이름": it["이름"], "상태": "실패", "건수": 0, "전체": None}
            summary[it["res"]] = {**old, "비고": "시간 한도로 이번 실행에서 건너뜀(지난 결과 유지)"}
            log(f"{it['res']} {it['이름']}: 시간 한도로 건너뜀")
            continue
        res = fetch(it["res"], key, get=get, log=log, deadline=deadline, clock=clock)
        job = {"id": it["res"], "name": it["이름"], "kind": "facility", "key": "GG_KEY",
               "src": f"https://data.gg.go.kr/portal/data/service/selectServicePage.do?infId={it['inf']}", "license": LICENSE}
        old = summary.get(it["res"]) or {}
        if res["상태"] != "성공" and int(old.get("건수") or 0) > len(res["rows"]):
            # 2026-12-07: 시간 초과로 600줄만 받은 출판사가 앞서 다 받은 29,262줄을 덮어썼다 → 끊긴 결과가 더 적으면 앞선 정리본을 지킨다
            summary[it["res"]] = {**old, "비고": f"이번엔 {len(res['rows'])}줄에서 끊겨 앞선 정리본 유지({today}): {res['비고']}"[:250]}
            log(f"{it['res']} {it['이름']}: {res['상태']} {len(res['rows'])}줄 → 앞선 {old['건수']}줄 유지")
            continue
        if res["rows"]:
            ca.save(job, {**res, "rows": [ca.clean_row(r) for r in res["rows"]]}, root=out, today=today)
        summary[it["res"]] = {"이름": it["이름"], "상태": res["상태"], "건수": len(res["rows"]), "전체": res["total"], "비고": res["비고"]}
        log(f"{it['res']} {it['이름']}: {res['상태']} {len(res['rows'])}/{res['total']} {res['비고']}")
    names = {it["res"] for it in items}
    summary = {k: v for k, v in summary.items() if k in names}   # 목록에서 뺀 서비스는 지운다
    os.makedirs(out, exist_ok=True)
    with open(sp, "w", encoding="utf-8") as f:
        json.dump({"수집일": today, "이용조건": LICENSE, "결과": summary}, f, ensure_ascii=False, indent=1)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--only", default="")
    a = ap.parse_args(argv)
    only = [x for x in a.only.split(",") if x]
    with open(CAT, encoding="utf-8") as f:
        known = {it["res"] for it in json.load(f)["목록"]}
    if only and not known & set(only):   # 다른 단계의 이름(예: places)만 적은 실행: 요약의 날짜를 바꾸지 않고 끝낸다(2026-12-26)
        print("문화 목록에 없는 이름이라 받지 않음:", ",".join(only))
        return 0
    run(only=only or None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
