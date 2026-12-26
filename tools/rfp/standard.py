"""전국 표준데이터(culture-standard)를 묶음 시군구마다 세기(2026-12-26).

정리층(data/unified)의 개수는 원천이 적은 이름 그대로라, 광주·전남은 같은 시군구가 옛 이름(광주광역시·전라남도)과 새 이름(전남광주통합특별시) 두 줄로 나뉘어 있다.
지자체가 새 이름으로 다시 올리면서 옛 이름 줄을 지우지 않은 자료가 많아(광산구 강좌 400여 건, 광양시 도서관 7곳) 두 줄을 더하면 두 번 센다.
그래서 여기서는 표준데이터 줄을 바로 읽어 ① 이름을 묶음 시군구로 맞추고 ② 같은 곳을 두 번 올린 줄은 한 번만 센다(기준일이 늦은 줄을 남김).
"""
import csv
import gzip
import json
import os
import re

import bundle
import culture_api as ca

# 같은 줄로 볼 칸(시군구와 함께). 이름·날짜·시각·곳이 모두 같을 때만 같은 것으로 본다
SAME = {"festival": ("FSTVL_NM", "FSTVL_START_DATE"),
        "lifelong-lecture": ("LCTRE_NM", "EDC_START_DAY", "EDC_START_TIME", "OPER_DAY", "EDC_PLACE"),
        "performance-event": ("EVENT_NM", "EVENT_START_DATE", "EVENT_START_TIME", "OPAR")}
ONLY_LISTED = "표준데이터에 이 지역 줄이 없음(지자체가 올린 것만 실려 0이라고 볼 수 없음)"


def squash(s):
    return re.sub(r"[\s()·\-,.\[\]]", "", s or "")


def read_rows(std_dir, did):
    with gzip.open(os.path.join(std_dir, "data", did, "latest.csv.gz"), "rt", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    with open(os.path.join(std_dir, "data", did, "meta.json"), encoding="utf-8") as f:
        return rows, json.load(f)


def owner(r, keys):
    """올린 기관('경상북도 경산시')으로 시군구를 찾는다. 주소가 잘못 적힌 줄에만 쓴다."""
    t = (r.get("INSTT_NM") or "").split()
    return bundle.place(t[0], " ".join(t[1:2]), keys) if len(t) >= 2 else None


def road(addr):
    """시도·시군구를 뗀 도로명 주소(괄호 앞까지)."""
    return squash("".join((addr or "").split()[2:]).split("(")[0])


def count(rows, did, keys):
    """{"값": {곳: 수}, "까닭": {곳: 빈 까닭}, "겹침": {곳: 한 번만 센 줄 수}, "못 찾음": 수}"""
    seen, vals, twice, lost, split = set(), {}, {}, 0, False
    for r in rows:
        a = ca.region_of(r)
        k = bundle.place(*a, keys)
        if k is None and bundle.is_split(*a, keys):
            split = True
            continue
        k = k or owner(r, keys)
        if k is None:
            lost += 1
            continue
        same = k + tuple(squash(r.get(c)) for c in SAME[did])
        if same in seen:
            twice[k] = twice.get(k, 0) + 1
            continue
        seen.add(same)
        vals[k] = vals.get(k, 0) + 1
    why = {}
    if split:
        for k in bundle.SPLIT_OLD:
            if k in keys:
                vals.pop(k, None)
                why[k] = bundle.SPLIT_WHY
    return {"값": vals, "까닭": why, "겹침": twice, "못 찾음": lost}


def counts(std_dir, keys):
    """표준데이터 셋(축제·평생학습 강좌·공연행사)의 시군구 개수. 없는 자료는 뺀다(그러면 정리층을 씀)."""
    out = {}
    for did in SAME:
        try:
            rows, meta = read_rows(std_dir, did)
        except OSError:
            continue
        out[did] = dict(count(rows, did, keys), meta=meta)
    return out


def merge_libraries(items):
    """한 시군구의 도서관 줄에서 두 번 올린 것을 한 줄로: 도로명 주소가 같고 이름이 같거나(띄어쓰기·괄호 무시), 종류도 같으면서 한쪽 이름이 다른 쪽의 끝과 같을 때
    ('산수도서관'과 '전남광주통합특별시립산수도서관'). 기준일이 늦은 줄을 남긴다. (남은 줄, 뺀 수)"""
    keep = []
    for d in sorted(items, key=lambda d: (d["기준일"], d["도서"]), reverse=True):
        n = squash(d["이름"])
        for e in keep:
            m = squash(e["이름"])
            if not d["_길"] or d["_길"] != e["_길"]:
                continue
            short, long_ = sorted((n, m), key=len)
            if n == m or (d["구분"] == e["구분"] and len(short) >= 5 and long_.endswith(short)):
                break
        else:
            keep.append(d)
    return keep, len(items) - len(keep)
