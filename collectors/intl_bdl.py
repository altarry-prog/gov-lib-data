"""폴란드 통계청(GUS) 지역 자료은행(BDL) — 공공도서관 표(전국·주별, 1995~) (2026-12-25).

원천 API(열쇠 없이 씀. 2026-12-25 안내 쪽과 응답을 열어 봄): https://bdl.stat.gov.pl/api/v1
- GET /variables/{번호}?format=json&lang=en → {"id", "subjectId", "n1", "n2", "level", "measureUnitName", "years"}
- GET /data/by-variable/{번호}?format=json&lang=en&unit-level=0(전국)|2(주)&page-size=100
  → {"totalRecords", "variableId", "results": [{"id", "name", "values": [{"year", "val", "attrId"}]}]}
이용조건 CC BY 4.0, 열쇠 없는 한도 1초 5번·15분 100번(https://api.stat.gov.pl/Home/BdlApi?lang=en). 여기서는 18번 부른다.
변수 번호는 응답으로 하나씩 확인한 것만 둔다. 번호의 뜻(subjectId·n1)이 적어 둔 것과 다르면 그 변수는 받지 않는다.
결과: data/intl/pl/libraries.csv.gz(한 줄 = 값 하나), catalog.csv(변수·이름·단위·기간), meta.json
사용: python3 collectors/intl_bdl.py
"""
import argparse
import csv
import datetime as dt
import gzip
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intl_common as C  # noqa: E402

API = "https://bdl.stat.gov.pl/api/v1"
# 번호: (묶음, 원래 이름(n1), 쓰임)
VARS = {
    1230: ("P1688", "libraries and branches", "공공도서관과 분관 수"),
    1232: ("P1688", "employees of principal activity in the library", "직원(사람 수, 2010~2018년은 모든 직원)"),
    1233: ("P1688", "library collection", "장서"),
    1234: ("P1688", "library users in the library during the year", "한 해 이용자(독자)"),
    1235: ("P1688", "out-of-library loans of collection", "관외 대출"),
    72305: ("P2137", "total", "총인구(12월 31일)"),
}
LEVELS = {0: "전국", 2: "주"}
# 값 자리에 0 이 적혀 있지만 '자료 없음'을 뜻하는 표시(/attributes 안내): 줄로 두지 않고 수만 센다
NO_DATA = {4: "x", 14: "X", 15: "-", 50: "n", 91: "x"}
MARK = {3: "k(합이 덜 찼을 수 있음)", 9: "s(잠정)", 11: "M(방법 바뀜)", 13: "K(방법 바뀜, 합이 덜 찼을 수 있음)", 20: "v(정밀도 낮음)", 21: "v(정밀도 낮음)"}
HEAD = ["변수", "항목", "단위", "지역 단위", "지역코드", "지역", "연도", "값", "표시"]
FIELDS = ["변수", "묶음", "항목", "쓰임", "단위", "기간", "줄 수", "값 없는 칸", "원천주소", "받은날"]


def one(vid, get, wait):
    """변수 하나 → (줄, 단위, 값 없는 칸 수). 덜 온 응답과 뜻이 바뀐 번호는 오류."""
    sub, name, _ = VARS[vid]
    v = C.load(get(f"{API}/variables/{vid}?format=json&lang=en", wait=wait), str(vid))
    if v.get("subjectId") != sub or " ".join(str(v.get("n1", "")).split()) != name:   # 원천 이름에 빈칸이 둘 든 것이 있다(1234)
        raise RuntimeError(f"번호의 뜻이 다름: {v.get('subjectId')} {str(v.get('n1'))[:60]}")
    unit, rows, empty = str(v.get("measureUnitName") or ""), [], 0
    for lev, ko in LEVELS.items():
        time.sleep(min(wait, 0.5))
        d = C.load(get(f"{API}/data/by-variable/{vid}?format=json&lang=en&unit-level={lev}&page-size=100", wait=wait), str(vid))
        res = d.get("results") or []
        if d.get("variableId") != vid or not res or len(res) != d.get("totalRecords"):
            raise RuntimeError(f"덜 받음({ko}): {len(res)} / {d.get('totalRecords')}")
        for u in res:
            for x in u["values"]:
                a = x.get("attrId")
                if x.get("val") is None or a in NO_DATA:
                    empty += 1
                    continue
                rows.append([vid, name, unit, ko, u["id"], u["name"], str(x["year"]), x["val"], "" if a == 1 else MARK.get(a, f"attrId {a}")])
    if not rows:
        raise RuntimeError("값이 하나도 없음")
    return rows, unit, empty


def http(url, wait=5):
    return C.http(url, tries=2, wait=wait, timeout=60)   # 한도에 걸리면 한 번에 90초까지만 쉰다(네 번이면 5분)


def run(get=http, log=print, today=None, wait=5, root=C.ROOT, budget=300):
    """budget 초가 지나면 남은 변수는 다음에 받고, 받은 것까지 저장한다(단계 제한 10분에 걸려 다 잃지 않게)."""
    today = today or dt.date.today().isoformat()
    out = os.path.join(root, "data", "intl", "pl")
    f, cp = os.path.join(out, "libraries.csv.gz"), os.path.join(out, "catalog.csv")
    old, was = C.read_csv(cp, "변수"), {}
    if os.path.exists(f):
        with gzip.open(f, "rt", encoding="utf-8-sig", newline="") as fh:
            for r in list(csv.reader(fh))[1:]:
                was.setdefault(r[0], []).append(r)
    os.makedirs(out, exist_ok=True)
    rows, cat, skipped, done = [], [], [], []
    t0 = time.monotonic()
    late, turn = [], 0   # 한도(429)에 걸린 변수는 쉬었다가 맨 끝에 한 번만 더 받는다
    todo = list(VARS)
    while todo:
        vid = todo.pop(0)
        sub, name, use = VARS[vid]
        try:
            if time.monotonic() - t0 > budget:
                raise RuntimeError("시간 예산이 다 됨, 다음에 받음")
            got, unit, empty = one(vid, get, wait)
            ys = sorted({r[6] for r in got})
            cat.append({"변수": vid, "묶음": sub, "항목": name, "쓰임": use, "단위": unit, "기간": f"{ys[0]}~{ys[-1]}", "줄 수": len(got),
                        "값 없는 칸": empty or "", "원천주소": f"{API}/data/by-variable/{vid}", "받은날": today})
            rows += got
            done.append(vid)
        except Exception as e:  # noqa: BLE001
            if "429" in str(e) and not turn:
                late.append(vid)
            else:
                skipped.append(f"{vid} {use}: {str(e)[:120]}")
                if old.get(str(vid)) and was.get(str(vid)):   # 앞서 받은 변수는 그대로 둔다
                    cat.append(old[str(vid)])
                    rows += was[str(vid)]
        if not todo and late and not turn:
            time.sleep(wait * 12)
            todo, turn = late, 1
        time.sleep(min(wait, 0.5))
    seq = {str(v): n for n, v in enumerate(VARS)}
    cat.sort(key=lambda r: seq[str(r["변수"])])
    rows.sort(key=lambda r: seq[str(r[0])])
    if done:
        C.write_gz(f, HEAD, rows)
        C.write_csv(cp, FIELDS, cat)
    ends = [str(r["기간"]).split("~")[-1] for r in cat]
    meta = {"자료": "폴란드 공공도서관 통계(전국·주별, 1995~)", "원천": "폴란드 통계청(Statistics Poland, GUS) 지역 자료은행 BDL API", "원천주소": "https://bdl.stat.gov.pl",
            "수집일": today, "기준일": f"해마다 12월 31일(가장 늦은 값 {max(ends)}년)" if ends else "",
            "이용조건": "CC BY 4.0(BDL API 안내 쪽). 출처(Statistics Poland, Local Data Bank) 표시", "이용조건 주소": "https://api.stat.gov.pl/Home/BdlApi?lang=en",
            "표": len(cat), "건수": len(rows), "이번에": done, "건너뜀": skipped, "공간 단위": "주·전국",
            "가공함": "한 줄에 값 하나로 폄. 숫자는 고치지 않음. '자료 없음' 표시가 붙은 0은 줄로 두지 않고 catalog.csv 에 수만 적음",
            "주의": "직원은 2009년까지와 2019년부터는 주된 일로 하는 사람만, 2010~2018년은 도서관에 고용된 모든 사람이라 앞뒤를 바로 잇지 않는다(원천 설명). "
                    "이용자(1234)는 한 해 이용한 사람, 대출(1235)은 관외 대출", "세분화": "해외 지도 PL"}
    C.save_meta(out, meta, len(cat))
    log(f"pl: {meta['상태']} 변수 {len(cat)}/{len(VARS)}, 이번에 {len(done)}, 건너뜀 {len(skipped)}" + "".join(f"\n  - {s}" for s in skipped))
    return meta


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    run()
