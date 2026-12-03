"""유럽연합 Eurostat 문화 통계 — 문화 고용·기업·가계 지출, 독서·문화 참여, 정부 문화 지출(COFOG) (2026-12-02).

원천: Eurostat 통계 API(키 없음, JSON-stat 2.0)  https://ec.europa.eu/eurostat/web/culture
- 목록(TOC)  https://ec.europa.eu/eurostat/api/dissemination/catalogue/toc/txt?lang=en
- 자료        https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/<코드>?format=JSON&lang=EN[&거르기]
고르는 것: cult_*·sprt_* 전부(상대국별 무역 표는 커서 뺌), 지역 관광 tour_cap_nuts2·tour_occ_nin2·tour_occ_arn2, ilc_scp(문화·스포츠 참여, 독서 — 2015·2022),
           gov_10a_exp 는 문화 기능(GF08 여가·문화·종교, GF0802 문화 서비스)만 거름.
결과: data/intl/eurostat/<코드>.csv.gz (차원 이름별 칸 + 시간 + 값, 긴 표), index.csv(코드·제목·갱신일·줄 수)
원천 갱신일(TOC)이 그대로면 다시 받지 않는다. 한 표 실패는 건너뛰고 기록.
이용조건: Eurostat 저작권 고지 — 출처 표시 후 재사용 가능(상업 포함).
사용: python3 collectors/intl_eurostat.py run
"""
import csv
import datetime as dt
import gzip
import io
import itertools
import json
import os
import time
import urllib.parse
import urllib.request

TOC = "https://ec.europa.eu/eurostat/api/dissemination/catalogue/toc/txt?lang=en"
API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "intl", "eurostat")
SKIP = {"cult_trd_prt", "sprt_trd_prt"}
# 2026-12-03 해외 ⑤ 국제기구: 체육(sprt_* — 고용·기업·가계·정부 지출·참여)과 지역(NUTS2) 관광 수용력·숙박
TOUR = {"tour_cap_nuts2", "tour_occ_nin2", "tour_occ_arn2"}
SCP = {f"ilc_scp{n:02d}" for n in list(range(1, 9)) + list(range(27, 35)) + [37, 38]}
FILTERS = {"gov_10a_exp": [("cofog99", "GF08"), ("cofog99", "GF0801"), ("cofog99", "GF0802"), ("cofog99", "GF0803"),
                           ("na_item", "TE"), ("sector", "S13"), ("sector", "S1313"),
                           ("unit", "MIO_EUR"), ("unit", "PC_GDP"), ("unit", "PC_TOT")]}
LICENSE = "Eurostat 자료(출처: Eurostat). Eurostat 저작권 고지에 따라 출처 표시 후 재사용 가능"


def http(u, timeout=180):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data eurostat"}), timeout=timeout) as r:
        return r.read()


def fetch(get, u, tries=3, wait=3):
    last = ""
    for i in range(tries):
        try:
            return get(u)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def pick(toc_text):
    out = {}
    for r in csv.reader(io.StringIO(toc_text), delimiter="\t"):
        if len(r) < 4 or r[2].strip() != "dataset":
            continue
        code = r[1].strip()
        if code in SKIP or code in out:
            continue
        if code.startswith(("cult_", "sprt_")) or code in SCP or code in FILTERS or code in TOUR:
            out[code] = {"제목": r[0].strip(), "갱신일": r[3].strip()}
    return out


def flatten(js):
    ids, sizes = js["id"], js["size"]
    dims = js["dimension"]
    cats = []
    for d in ids:
        idx = dims[d]["category"]["index"]
        order = sorted(idx, key=lambda k: idx[k]) if isinstance(idx, dict) else list(idx)
        cats.append(order)
    vals = js.get("value", {})
    if isinstance(vals, list):
        vals = {str(i): v for i, v in enumerate(vals) if v is not None}
    status = js.get("status", {}) or {}
    rows = []
    strides = [1] * len(sizes)
    for i in range(len(sizes) - 2, -1, -1):
        strides[i] = strides[i + 1] * sizes[i + 1]
    for k, v in vals.items():
        n = int(k)
        rec = {}
        for d, cs, st in zip(ids, cats, strides):
            rec[d] = cs[(n // st) % len(cs)]
        rec["값"] = v
        rec["표시"] = status.get(k, "") if isinstance(status, dict) else ""
        rows.append(rec)
    return ids, rows


def run(out=OUT, get=http, log=print, today=None, wait=3):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    idxp = os.path.join(out, "index.csv")
    old = {}
    if os.path.exists(idxp):
        old = {r["코드"]: r for r in csv.DictReader(open(idxp, encoding="utf-8-sig"))}
    sel = pick(fetch(get, TOC, wait=wait).decode("utf-8", "replace"))
    skipped, done, index = [], [], []
    for code, info in sorted(sel.items()):
        prev = old.get(code, {})
        p = os.path.join(out, f"{code}.csv.gz")
        if prev.get("갱신일") == info["갱신일"] and os.path.exists(p):
            index.append(prev)
            continue
        q = [("format", "JSON"), ("lang", "EN")] + FILTERS.get(code, [])
        try:
            js = json.loads(fetch(get, API + code + "?" + urllib.parse.urlencode(q), wait=wait))
            ids, rows = flatten(js)
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{code}: {str(e)[:100]}")
            if prev:
                index.append(prev)
            continue
        with gzip.open(p, "wt", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=ids + ["값", "표시"])
            w.writeheader()
            w.writerows(rows)
        index.append({"코드": code, "제목": info["제목"], "갱신일": info["갱신일"], "줄 수": len(rows), "차원": " ".join(ids),
                      "거르기": " ".join(f"{a}={b}" for a, b in FILTERS.get(code, [])), "원천주소": API + code, "받은날": today})
        done.append(code)
        time.sleep(0.5)
    with open(idxp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["코드", "제목", "갱신일", "줄 수", "차원", "거르기", "원천주소", "받은날"], extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(index, key=lambda r: r["코드"]))
    meta = {"원천": "Eurostat 통계 API(문화 통계)", "원천주소": "https://ec.europa.eu/eurostat/web/culture", "수집일": today, "이용조건": LICENSE,
            "표": len(index), "이번에": done, "건너뜀": skipped[:40],
            "주의": "국가 코드는 Eurostat geo(예: EU27_2020, DE). 참여·독서 조사는 2015·2022 두 해. 한국 비교 때 조사 문항 차이 확인",
            "상태": "일부" if skipped else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"Eurostat: 표 {len(index)}, 이번에 {len(done)}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
