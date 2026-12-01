"""프리즘 과제 목록(gov-lib-data data/research/prism.csv) 읽기와 선행 연구 찾기."""
import csv
import datetime
import io
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rfp import defs  # noqa: E402

PRISM = "data/research/prism.csv"
PRISM_META = "data/research/prism.meta.json"
SIDO = ["서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시", "울산광역시", "세종특별자치시",
        "경기도", "강원특별자치도", "강원도", "충청북도", "충청남도", "전북특별자치도", "전라북도", "전라남도", "경상북도", "경상남도",
        "제주특별자치도"]
SIDO_SHORT = {"서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시", "광주": "광주광역시", "대전": "대전광역시",
              "울산": "울산광역시", "세종": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도", "충북": "충청북도", "충남": "충청남도",
              "전북": "전북특별자치도", "전남": "전라남도", "경북": "경상북도", "경남": "경상남도", "제주": "제주특별자치도"}


def read_text(base, rel):
    from rfp.evidence import read_text as rt   # 같은 읽기 함수(로컬 클론·raw 주소 둘 다)
    return rt(base, rel)


def load(lib_data):
    rows = list(csv.DictReader(io.StringIO(read_text(lib_data, PRISM))))
    for r in rows:
        r["_유형"] = defs.classify(r["과제명"])["id"]
        r["_시도"], r["_시군구"] = region_of_agency(r["발주기관"])
        r["_보고서"] = int(r["최종보고서"] or 0) > 0
        r["_끝"] = end_date(r)
    return rows


def region_of_agency(agency):
    """'경기도 화성시' → ('경기도', '화성시'), '경기도' → ('경기도', ''), '문화체육관광부' → ('', '')."""
    toks = (agency or "").split()
    if not toks or toks[0] not in SIDO:
        return "", ""
    sido = "강원특별자치도" if toks[0] == "강원도" else ("전북특별자치도" if toks[0] == "전라북도" else toks[0])
    return sido, (toks[1] if len(toks) > 1 else "")


def end_date(r):
    """정렬용 날짜. 연구종료가 비었거나 너무 먼 미래(입력 오류로 보임)면 연구시작."""
    e, s = r.get("연구종료", ""), r.get("연구시작", "")
    if e and e[:4].isdigit() and int(e[:4]) <= 2027:
        return e
    return s or e or ""


def months(r):
    try:
        a = datetime.date.fromisoformat(r["연구시작"])
        b = datetime.date.fromisoformat(r["연구종료"])
    except ValueError:
        return None
    m = (b - a).days / 30.44
    return round(m, 1) if 0.5 <= m <= 36 else None   # 36개월 넘는 것은 입력 오류·다년 과제로 보고 뺌


def parse_region(text):
    """과제명이나 --region 에서 (시도, 시군구, 지우개 낱말들)."""
    t = text or ""
    sido = next((s for s in SIDO if s in t), "")
    if not sido:
        for k, v in SIDO_SHORT.items():
            if re.search(rf"(^|\s){k}(\s|$)", t):
                sido = v
    m = re.search(r"([가-힣]{1,4}(?:시|군|구))(?=\s|$|의|립)", t.replace(sido, " ") if sido else t)
    sgg = m.group(1) if m else ""
    if not sgg:   # '부천 작은도서관' 처럼 '시' 없이 쓴 경우: 시군구 목록과 맞춰 본다(호출하는 쪽이 names 를 줌)
        sgg = ""
    erase = [x for x in (sido, sgg, sgg[:-1] if len(sgg) > 2 else "") if x]
    return sido, sgg, erase


def tier(r, ty, field, subj):
    """관련도 단계: 0(가장 가까움)~3. 유형·분야·주제 낱말이 얼마나 맞는지."""
    same_type = r["_유형"] == ty
    same_field = field in r["분야"]
    hit = any(w in r["과제명"] for w in subj) if subj else False
    if same_type and same_field and hit:
        return 0
    if same_field and hit:
        return 1
    if same_type and same_field:
        return 2
    return 3


def prior(rows, title, sido="", sgg="", n=10, ty=None, field=None, subj=None, today=None):
    """선행 연구: 관련도 단계 → 2023년 이후 → 과제명 낱말 겹침 → 보고서 있음 → 같은 시군구·시도 → 최근 순. 같은 입력이면 같은 결과."""
    ty = ty or defs.classify(title)["id"]
    field = field or defs.field_of(title)
    if subj is None:
        _, _, erase = parse_region(title)
        subj = defs.subject_words(title, erase + [sgg, sgg[:-1] if sgg else ""], drop=defs.type_by_id(ty)["판별"])
    today = today or "9999-12-31"
    _, _, erase0 = parse_region(title)
    words = [w for w in re.findall(r"[가-힣A-Za-z]{2,}", title.replace(" ", " ")) if w not in erase0 and w not in (sgg, sgg[:-1] if sgg else "")]
    words = [w for w in words if w not in subj]
    cands = []
    for r in rows:
        t = tier(r, ty, field, subj)
        if t == 3:
            continue
        if r["_끝"] > today:
            pass   # 진행 중 과제도 넣되 표에 진행상태를 보인다
        recent = r["_끝"][:4] >= "2023"
        local = 2 if (sgg and r["_시군구"] == sgg and r["_시도"] == sido) else (1 if sido and r["_시도"] == sido else 0)
        ov = min(2, sum(w in r["과제명"].replace(" ", "") for w in words))
        key = (t, not recent, -ov if recent else 0, not r["_보고서"], -local, _neg(r["_끝"]), r["과제번호"])
        cands.append((key, r, t, local))
    cands.sort(key=lambda x: x[0])
    out = []
    for key, r, t, local in cands[:n]:
        out.append({"과제번호": r["과제번호"], "과제명": r["과제명"], "발주기관": r["발주기관"], "연구기간": f"{r['연구시작']}~{r['연구종료']}",
                    "진행상태": r["진행상태"], "최종보고서": "있음" if r["_보고서"] else "없음", "유형": defs.type_by_id(r["_유형"])["이름"],
                    "분야": r["분야"], "관련도": ["유형·분야·주제 일치", "분야·주제 일치", "유형·분야 일치"][t],
                    "지역": ["다른 지역", "같은 시도", "같은 시군구"][local], "원천": r["원천"]})
    return out, {"유형": ty, "분야": field, "주제 낱말": subj, "후보 수": len(cands)}


def _neg(d):
    """날짜 문자열을 내림차순 정렬용으로."""
    return "".join(chr(0x10FFFF - ord(c)) for c in d) if d else "\U0010FFFF"


def type_stats(rows, recent_from="2022"):
    """types.json 에 넣을 유형별 통계(건수·최근 건수·보고서 있는 비율·기간 중앙값·대표 과제)."""
    out = {}
    for ty in defs.TYPES + [defs.DEFAULT_TYPE]:
        rs = [r for r in rows if r["_유형"] == ty["id"]]
        rec = [r for r in rs if r["_끝"][:4] >= recent_from]
        ms = [m for m in (months(r) for r in rs) if m]
        by_field = {}
        for r in rs:
            for f in r["분야"].split(" / "):
                by_field[f] = by_field.get(f, 0) + 1
        reps = sorted([r for r in rs if r["_보고서"]], key=lambda r: (_neg(r["_끝"]), r["과제번호"]))[:5]
        lib_reps = sorted([r for r in rs if r["_보고서"] and "도서관" in r["분야"]], key=lambda r: (_neg(r["_끝"]), r["과제번호"]))[:5]
        out[ty["id"]] = {
            "건수": len(rs), f"{recent_from}년 이후": len(rec), "보고서 있음": sum(r["_보고서"] for r in rs),
            "연구기간 중앙값(개월)": round(statistics.median(ms), 1) if ms else None, "기간 표본": len(ms),
            "분야별": dict(sorted(by_field.items(), key=lambda x: -x[1])),
            "대표 과제": [{"과제번호": r["과제번호"], "과제명": r["과제명"], "연구종료": r["연구종료"]} for r in reps],
            "대표 과제(도서관)": [{"과제번호": r["과제번호"], "과제명": r["과제명"], "연구종료": r["연구종료"]} for r in lib_reps],
        }
    return out


def duration(rows, ty, field):
    """같은 유형·분야 과제의 연구기간 중앙값(개월). 표본이 5건 아래면 같은 유형 전체로."""
    ms = [m for m in (months(r) for r in rows if r["_유형"] == ty and field in r["분야"]) if m]
    scope = f"유형={ty}, 분야={field}"
    if len(ms) < 5:
        ms = [m for m in (months(r) for r in rows if r["_유형"] == ty) if m]
        scope = f"유형={ty}(분야 표본 부족)"
    return (round(statistics.median(ms), 1) if ms else None), len(ms), scope


def local_prior(rows, sido, sgg, field, n=8):
    """같은 시군구가 낸 같은 분야 과제(유형 무관), 최근 순. 그 지역이 예전에 무엇을 맡겼는지 본다."""
    rs = [r for r in rows if r["_시도"] == sido and r["_시군구"] == sgg and field in r["분야"]]
    rs.sort(key=lambda r: (_neg(r["_끝"]), r["과제번호"]))
    return [{"과제번호": r["과제번호"], "과제명": r["과제명"], "연구기간": f"{r['연구시작']}~{r['연구종료']}",
             "최종보고서": "있음" if r["_보고서"] else "없음", "유형": defs.type_by_id(r["_유형"])["이름"], "원천": r["원천"]} for r in rs[:n]]
