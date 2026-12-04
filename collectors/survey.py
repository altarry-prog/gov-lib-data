"""문화 데이터 총조사: 공공데이터포털 목록개방현황(15062804) 전체에서 문화 분야를 유형(FILE·API·STD)·기관별로 세고,
지금 모으는 것(standard_sets.json, file-bulk 고르기)과 비교해 빠진 것을 적는다.

결과: catalog/survey/culture_all.csv(문화 후보 전체 목록), catalog/survey/README.md(요약표).
원천: 공공데이터활용지원센터_공공데이터포털 목록개방현황(포털 15062804).
"""
import argparse
import collections
import csv
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac  # noqa: E402
import file_bulk as fb  # noqa: E402
import research as R  # noqa: E402

CULTURE_CLASS = re.compile(r"문화관광|문화|관광|체육|교육")


def classify(r):
    name = ac.g(r, "목록명")
    kind = ac.g(r, "목록유형").upper() or "?"
    by_name = bool(R.culture_axes(name))
    by_class = bool(CULTURE_CLASS.search(ac.g(r, "분류체계")))
    return kind, by_name, by_class


def survey(rows, std_pks, today):
    picked = {x["pk"] for x in fb.pick(rows)}
    out, cnt = [], collections.Counter()
    org = collections.defaultdict(collections.Counter)
    for r in rows:
        kind, by_name, by_class = classify(r)
        cnt[("전체", kind)] += 1
        if not (by_name or by_class):
            continue
        pk = (re.search(r"/data/(\d+)/", ac.g(r, "목록 URL")) or [None, ""])[1]
        now = "표준 수집중" if pk in std_pks else ("파일 수집중" if pk in picked else "안 모음")
        why = "목록명" if by_name else "분류체계만"
        cnt[(why, kind)] += 1
        cnt[(why + "·" + now, kind)] += 1
        org[ac.g(r, "기관명")][kind] += 1
        out.append({"pk": pk, "유형": kind, "목록명": ac.g(r, "목록명"), "기관": ac.g(r, "기관명"), "분류체계": ac.g(r, "분류체계"),
                    "문화 판정": why, "분야": " / ".join(R.culture_axes(ac.g(r, "목록명"))), "지금": now,
                    "확장자": ac.g(r, "데이터 확장자"), "수정일": ac.g(r, "목록 수정일"),
                    "내려받기수": ac.g(r, "다운로드_활용신청건수"), "원천": ac.g(r, "목록 URL")})
    return out, cnt, org


def write(root, out, cnt, org, today):
    d = os.path.join(root, "catalog", "survey")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "culture_all.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()) if out else ["pk"])
        w.writeheader()
        w.writerows(out)
    K = ["FILE", "API", "STD"]
    L = [f"# 문화 데이터 총조사 ({today})", "", "원천: 공공데이터포털 목록개방현황(15062804). 문화 판정 = 목록명에 문화 낱말 / 분류체계(문화관광·체육·교육)만.", "",
         "| 구분 | " + " | ".join(K) + " |", "|---|" + "---|" * len(K)]
    for k in ["전체", "목록명", "목록명·표준 수집중", "목록명·파일 수집중", "목록명·안 모음", "분류체계만", "분류체계만·안 모음"]:
        L.append(f"| {k} | " + " | ".join(str(cnt[(k, t)]) for t in K) + " |")
    L += ["", "## 기관별 상위 40", "", "| 기관 | " + " | ".join(K) + " | 합 |", "|---|" + "---|" * (len(K) + 1)]
    for o, c in sorted(org.items(), key=lambda x: -sum(x[1].values()))[:40]:
        L.append(f"| {o} | " + " | ".join(str(c[t]) for t in K) + f" | {sum(c.values())} |")
    std_left = [x for x in out if x["유형"] == "STD" and x["지금"] == "안 모음"]
    L += ["", f"## 안 모은 표준데이터 ({len(std_left)}종)", ""] + [f"- {x['pk']} {x['목록명']} ({x['기관']}, {x['문화 판정']})" for x in std_left]
    open(os.path.join(d, "README.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    return "\n".join(L)


AUTO_STD_SKIP = re.compile(r"주차|장례|묘지|화장|약국|병원|의료|어린이집|학원|교습|음식|숙박업소|이용업|미용")   # 문화 낱말에 걸려도 문화가 아닌 것


def auto_add_std(sets_path, out, today, log=print):
    """스스로 넓히기(2026-12-04): 목록명에 문화 낱말이 있는데 아직 안 모으는 표준데이터를 표준 수집 목록에 넣는다.
    키 없는 받기(pk)만 쓰므로 tn 은 비워 둔다. 빼는 낱말에 걸리면 넣지 않는다. 넣은 것을 돌려준다."""
    d = json.load(open(sets_path, encoding="utf-8"))
    sets = d if isinstance(d, list) else d.setdefault("sets", [])
    have = {s["pk"] for s in sets}
    added = []
    for x in out:
        if x["유형"] != "STD" or x["문화 판정"] != "목록명" or not x["pk"] or x["pk"] in have or AUTO_STD_SKIP.search(x["목록명"]):
            continue
        sets.append({"pk": x["pk"], "slug": f"auto-{x['pk']}", "name": x["목록명"], "tn": "", "kind": "facility",
                     "repo": "altarry-prog/culture-standard", "src": f"https://www.data.go.kr/data/{x['pk']}/standard.do",
                     "추가": f"{today} 자동(총조사)"})
        have.add(x["pk"])
        added.append(x["목록명"])
    if added:
        json.dump(d, open(sets_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log(f"표준데이터 자동 추가 {len(added)}종: " + ", ".join(added))
    return added


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--root", default=".")
    a = p.parse_args(argv)
    today = datetime.date.today().isoformat()
    rows, _, _ = ac.fetch_rows(os.environ.get("DATA_GO_KR_KEY"), log=lambda *x: None)
    sets = json.load(open(os.path.join(a.root, "catalog", "standard_sets.json"), encoding="utf-8"))
    sets = sets if isinstance(sets, list) else sets.get("sets", [])
    out, cnt, org = survey(rows, {s["pk"] for s in sets}, today)
    print(write(a.root, out, cnt, org, today))
    auto_add_std(os.path.join(a.root, "catalog", "standard_sets.json"), out, today)


if __name__ == "__main__":
    main()
