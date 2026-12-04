"""지방행정 인허가 데이터 — 문화·관광·체육·출판 업종 63종 (세분화 지도: 공연장·박물관·지방문화원·영화·게임·음반·출판·여행·체육, 2026-12-02).

원천: 행정안전부 인허가 조회서비스(공공데이터포털, 2026-01 지방행정 인허가 데이터 개방 포털 통합)
  https://apis.data.go.kr/1741000/<업종>/info?serviceKey=&pageNo=&numOfRows=&_type=json   (키 DATA_GO_KR_KEY, 업종마다 활용신청)
목록: catalog/localdata_culture.json. 저장은 culture_api.save 를 그대로 쓴다:
  - 시설(공연장·박물관 및 미술관·지방문화원·전통사찰·영화상영관·국제회의시설·체육시설업 일부): 목록(전화·좌표·대표자 칸 제외) + 시군구 개수(영업 중)
  - 업소(게임·노래연습장·여행업·숙박·출판사·인쇄사 등 민간 사업자): 시군구별 개수만(목록은 저장하지 않음)
결과: data/localdata-<업종>/, 점검표 data/_check/localdata/<갈래>.json. 업종 하나 실패해도 계속.
사용: python3 collectors/localdata.py [--shard 0/6] [--only performance_halls]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "localdata_culture.json")
LICENSE = "공공데이터포털 행정안전부 인허가 조회서비스(이용허락범위 제한 없음, 출처 표시). 원천: 전국 지자체 인허가 자료"


def job_of(a):
    return {"id": f"localdata-{a['slug']}", "name": f"인허가 {a['name']}", "kind": a["kind"], "key": "DATA_GO_KR_KEY",
            "url": [a["url"]], "params": {"_type": "json"}, "page": ("pageNo", "numOfRows", 1000), "src": a["src"],
            "max_pages": 400, "grow": True, "license": LICENSE}


def run(shard=None, only=None, get=None, log=print, root=ROOT, minutes=120):
    apis = json.load(open(CAT, encoding="utf-8"))["apis"]
    if only:
        apis = [a for a in apis if a["slug"] in set(only.split(","))]
    if shard:
        i, n = shard
        apis = [a for k, a in enumerate(apis) if k % n == i]
    summary = {}
    out = os.path.join(root, "data", "_check", "localdata")
    os.makedirs(out, exist_ok=True)
    name = f"{shard[0]}.json" if shard else "all.json"
    if only:   # 2026-12-04: only 로 몇 업종만 다시 받을 때 다른 업종 결과를 빈 점검표로 덮지 않는다
        try:
            summary = dict(json.load(open(os.path.join(out, name), encoding="utf-8")).get("결과") or {})
        except (OSError, ValueError):
            summary = {}

    def write():   # 2026-12-03: 업종 하나 끝날 때마다 적는다(일 제한에 끊겨도 받은 것까지는 남게)
        json.dump({"수집일": ca.TODAY.isoformat(), "결과": summary}, open(os.path.join(out, name), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    deadline = time.time() + minutes * 60
    for a in apis:
        if time.time() > deadline:
            summary[a["slug"]] = {"업종": a["name"], "칸": a["cell"], "상태": "다음 실행", "비고": "시간 한도"}
            continue
        job = dict(job_of(a), deadline=deadline)
        try:
            res = ca.run_job(job, get=get or ca.http_get, log=lambda *x: None)
            meta = ca.save(job, res, root=os.path.join(root, "data"))
            summary[a["slug"]] = {"업종": a["name"], "칸": a["cell"], **{k: meta.get(k) for k in ("상태", "건수", "받은건수", "시군구수", "비고")}}
        except Exception as e:  # noqa: BLE001
            summary[a["slug"]] = {"업종": a["name"], "칸": a["cell"], "상태": "오류", "비고": ca.redact(str(e), os.environ.get("DATA_GO_KR_KEY", ""))[:200]}
        log(f"{a['slug']}: {summary[a['slug']]['상태']} {summary[a['slug']].get('건수', '')}")
        write()
        time.sleep(0.5)
    write()
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard")
    ap.add_argument("--only")
    ap.add_argument("--minutes", type=int, default=120)
    a = ap.parse_args()
    sh = tuple(int(x) for x in a.shard.split("/")) if a.shard else None
    run(sh, a.only, minutes=a.minutes)
