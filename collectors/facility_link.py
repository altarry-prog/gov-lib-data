"""시설 ID 잇기(H25 다듬기 2번, 2026-12-07): 같은 공공도서관이 여러 자료에 다른 이름으로 나오는 것을 한 줄로 묶는다.

잇는 자료
- 국가도서관통계 결과표(data/libsta_ref/tables/<최근 연도>_원자료_분석용.csv.gz): 도서관코드가 있어 기준으로 삼는다.
- 전국도서관표준데이터(culture-standard data/lbrry/latest.csv.gz): 공공·어린이·장애인 도서관만(작은도서관은 결과표에 없음).
- 지방재정365 공공시설 운영현황(data/lofin/public_facilities.csv): 시설 구분에 '도서관'이 든 것, 연도별 연간 이용 인원.
맞추는 순서: ① 시도+시군구+이름(괄호·'도서관'·띄어쓰기·'시립' 등 뺀 것)이 같음 ② 같은 시도·시군구 안에서 한쪽 이름이 다른 쪽을 품음(후보가 하나일 때만).
결과: data/facility_link/library_link.csv(한 도서관 한 줄), data/facility_link/meta.json(맞춘 수·못 맞춘 수). 기관 이름만 쓰고 사람·연락처·좌표는 쓰지 않는다.
"""
import argparse
import csv
import datetime as dt
import glob
import gzip
import io
import json
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SIDO = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전", "울산광역시": "울산",
        "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원", "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북",
        "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주"}
DROP = re.compile(r"\(.*?\)|\[.*?\]|[\s·\-_.,]|도서관|시립|구립|군립|도립|공공|어린이|분관|본관|직영|위탁")


def sido(x):
    x = (x or "").strip()
    return SIDO.get(x, x[:2])


def sgg(x):
    return re.sub(r"\s+", "", (x or "").strip())


def key(name, area=""):
    k = DROP.sub("", name or "")
    stem = re.sub(r"(특별자치시|특별자치도|광역시|특별시|시|군|구)$", "", area or "")
    if len(stem) >= 2 and k.startswith(stem) and len(k) > len(stem):   # '부천꿈빛' → '꿈빛'
        k = k[len(stem):]
    return k


def read_gz_csv(p):
    return list(csv.DictReader(io.StringIO(gzip.open(p, "rt", encoding="utf-8-sig").read())))


def latest_libsta(root):
    fs = sorted(glob.glob(os.path.join(root, "data", "libsta_ref", "tables", "*_원자료_분석용.csv.gz")))
    return (fs[-1], os.path.basename(fs[-1])[:4]) if fs else (None, "")


def match(base, others, label):
    """base: [{'시도','시군구','k','이름',...}] 에 others 의 이름을 label 칸으로 붙인다. 붙은 수를 돌려준다."""
    idx = {}
    for b in base:
        idx.setdefault((b["시도"], b["시군구"], b["k"]), []).append(b)
    by_area = {}
    for b in base:
        by_area.setdefault((b["시도"], b["시군구"]), []).append(b)
    n = 0
    left = []
    for o in others:
        hit = idx.get((o["시도"], o["시군구"], o["k"]))
        how = "이름 같음"
        if not hit and o["k"]:
            cand = [b for b in by_area.get((o["시도"], o["시군구"]), []) if b["k"] and (b["k"] in o["k"] or o["k"] in b["k"])]
            hit, how = (cand, "이름 품음") if len(cand) == 1 else (None, "")
        if hit and not hit[0].get(label):
            hit[0][label] = o["이름"]
            hit[0][label + " 맞춘 방법"] = how
            for k, v in o.items():
                if k.startswith("+"):
                    hit[0][k[1:]] = v
            n += 1
        else:
            left.append(o)
    return n, left


def run(root=ROOT, standard=None, out=None, today=None, log=print):
    today = today or dt.date.today().isoformat()
    out = out or os.path.join(root, "data", "facility_link")
    lp, year = latest_libsta(root)
    if not lp:
        log("국가도서관통계 결과표 없음")
        return {}
    base = []
    for r in read_gz_csv(lp):
        nm = r.get("도서관명", "")
        if not nm:
            continue
        base.append({"연결id": "L" + (r.get("도서관코드") or r.get("번호", "")), "시도": sido(r.get("지역")), "시군구": sgg(r.get("시군구")), "이름": nm,
                     "k": key(nm, sgg(r.get("시군구"))), "국가도서관통계 구분": r.get("구분", ""), "국가도서관통계 기준연도": year})
    st_rows = []
    sp = os.path.join(standard, "data", "lbrry", "latest.csv.gz") if standard else ""
    if sp and os.path.exists(sp):
        for r in read_gz_csv(sp):
            if r.get("LBRRY_SE") in ("공공도서관", "어린이도서관", "장애인도서관"):
                st_rows.append({"시도": sido(r.get("CTPRVN_NM")), "시군구": sgg(r.get("SIGNGU_NM")), "이름": r.get("LBRRY_NM", ""), "k": key(r.get("LBRRY_NM"), sgg(r.get("SIGNGU_NM")))})
    n_st, left_st = match(base, st_rows, "표준데이터 이름")
    lo_rows = []
    lfp = os.path.join(root, "data", "lofin", "public_facilities.csv")
    if os.path.exists(lfp):
        rows = [r for r in csv.DictReader(open(lfp, encoding="utf-8-sig")) if "도서관" in (r.get("fclDvNm", "") + r.get("fclEplCn", ""))]
        newest = {}
        for r in rows:
            k_ = (r.get("waLafHgNm"), r.get("lafHgNm"), r.get("fclEplCn"))
            if k_ not in newest or r.get("fyr", "") > newest[k_].get("fyr", ""):
                newest[k_] = r
        for r in newest.values():
            area = re.sub(r"^" + re.escape(r.get("waLafHgNm", "")), "", r.get("lafHgNm", ""))
            nm = r.get("fclEplCn", "")
            lo_rows.append({"시도": sido(r.get("waLafHgNm")), "시군구": sgg(area), "이름": nm, "k": key(nm, sgg(area)),
                            "+지방재정 기준연도": r.get("fyr", ""), "+지방재정 연간 이용 인원": r.get("annUtztNop", ""), "+지방재정 운영비": r.get("operEpnAmt", "")})
    n_lo, left_lo = match(base, lo_rows, "지방재정 이름")
    fields = ["연결id", "시도", "시군구", "이름", "국가도서관통계 구분", "국가도서관통계 기준연도", "표준데이터 이름", "표준데이터 이름 맞춘 방법",
              "지방재정 이름", "지방재정 이름 맞춘 방법", "지방재정 기준연도", "지방재정 연간 이용 인원", "지방재정 운영비"]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "library_link.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(base, key=lambda b: (b["시도"], b["시군구"], b["이름"])))
    with open(os.path.join(out, "unmatched.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["자료", "시도", "시군구", "이름"], extrasaction="ignore")
        w.writeheader()
        w.writerows([dict(o, 자료="표준데이터") for o in left_st] + [dict(o, 자료="지방재정") for o in left_lo])
    meta = {"자료": "공공도서관 시설 ID 잇기(국가도서관통계 결과표 기준)", "만든 날": today, "기준": f"국가도서관통계 {year}년 결과표 {len(base)}관",
            "표준데이터": {"대상": len(st_rows), "맞춤": n_st, "못 맞춤": len(left_st)}, "지방재정 공공시설": {"대상": len(lo_rows), "맞춤": n_lo, "못 맞춤": len(left_lo)},
            "원천": ["https://www.libsta.go.kr", "https://www.data.go.kr/data/15013109/standard.do", "https://www.lofin365.go.kr"],
            "이용조건": "각 원천 이용조건을 따른다(국가도서관통계·표준데이터·지방재정365 공개 자료). 기관 이름만, 사람·연락처·좌표 없음",
            "주의": "이름으로 맞춘 것이라 틀릴 수 있다. '이름 품음'은 같은 시군구에 후보가 하나일 때만. 못 맞춘 것은 unmatched.csv", "상태": "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"시설 ID 잇기: 기준 {len(base)} · 표준데이터 {n_st}/{len(st_rows)} · 지방재정 {n_lo}/{len(lo_rows)}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--standard", default="../culture-standard")
    a = ap.parse_args()
    run(standard=a.standard)
