"""전국 공공도서관 주제(KDC)·독자대상별 장서·대출 집계 (H31 1순위, 장서진단의 전국 비교 기준, 2026-12-08).

원천: 정보나루 「도서관별 장서/대출 데이터」 월별 CSV. **정보나루에서 다시 받지 않고** d4l-month 가 비공개 lib-collection
Release(<달>)에 받아 둔 파일을 시도 묶음씩 내려받아 집계만 남긴다(원본 CSV는 저장하지 않음).
- 이용조건이 저장소 규칙상 애매(정보나루 집계)하므로 결과 폴더는 비공개 culture-research 로 옮긴다(catalog/private_move.json).
결과: data/d4l_kdc/
- by_lib_kdc.csv : 도서관·기준월·주제(KDC 대분류)·독자대상별 종수·권수·대출건수·무대출 권수·노후(발행 10년 넘음) 권수·최근 1년 등록 권수
- by_lib.csv     : 도서관별 합계와 비율(무대출 비율, 노후 비율, 권당 대출)
- meta.json, _state.json(이어받기: 도서관 코드 → 받은 달)
한 관 실패는 건너뛰고 기록한다. 같은 달을 이미 집계한 관은 다시 하지 않는다.
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os

HEAD = "번호,도서명,저자,출판사,발행년도,ISBN,세트 ISBN,부가기호,권,주제분류번호,도서권수,대출건수,등록일자"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "d4l_kdc")
KDC = {"0": "총류", "1": "철학", "2": "종교", "3": "사회과학", "4": "자연과학", "5": "기술과학", "6": "예술", "7": "언어", "8": "문학", "9": "역사"}
# 부가기호 첫 자리(독자대상): 한국문헌번호 부가기호 규칙
READER = {"0": "일반", "1": "일반", "2": "일반", "3": "일반", "4": "청소년", "5": "학습참고", "6": "학습참고", "7": "아동", "8": "일반", "9": "일반"}
FIELDS = ["도서관", "지역", "정보나루코드", "기준월", "주제", "독자대상", "종수", "권수", "대출건수", "무대출권수", "노후권수", "최근1년등록권수"]


def num(x):
    try:
        return int(float(str(x).strip() or 0))
    except ValueError:
        return 0


def aggregate(raw, month):
    """CSV 바이트 → {(주제, 독자대상): [종수, 권수, 대출, 무대출권수, 노후권수, 최근1년등록권수]}"""
    text = raw.decode("utf-8-sig", "ignore")
    if not text.startswith(HEAD):
        raise ValueError("CSV 머리줄이 다름")
    y, mo = int(month[:4]), int(month[5:7])
    old_year = y - 10
    recent = f"{y - 1:04d}-{mo:02d}"
    agg = {}
    rd = csv.reader(io.StringIO(text))
    next(rd)
    for r in rd:
        if len(r) < 13:
            continue
        kdc = (r[9].strip()[:1] or "?")
        subj = KDC.get(kdc, "미분류")
        reader = READER.get((r[7].strip()[:1] or "?"), "미상")
        cnt, loan = num(r[10]) or 1, num(r[11])
        pub = num(r[4])
        a = agg.setdefault((subj, reader), [0, 0, 0, 0, 0, 0])
        a[0] += 1
        a[1] += cnt
        a[2] += loan
        if loan == 0:
            a[3] += cnt
        if 0 < pub <= old_year:
            a[4] += cnt
        if r[12].strip()[:7] >= recent:
            a[5] += cnt
    return agg


def run(src, out=OUT, today=None, log=print):
    """src: d4l_month 결과 폴더(시도별 <달>_<시도코드>_list.csv + 도서관마다 <내부번호>.csv.gz).
    정보나루에서 다시 받지 않는다(d4l-month 가 비공개 lib-collection Release 에 둔 파일을 읽음, 원천 부담 없음)."""
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    sp = os.path.join(out, "_state.json")
    state = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {"받음": {}, "실패": {}}
    lp = os.path.join(out, "by_lib_kdc.csv")
    rows = {}
    if os.path.exists(lp):
        for r in csv.DictReader(open(lp, encoding="utf-8-sig")):
            rows.setdefault(r["정보나루코드"], []).append(r)
    libs = {}
    for f in sorted(os.listdir(src)):
        if f.endswith("_list.csv"):
            for r in csv.DictReader(open(os.path.join(src, f), encoding="utf-8-sig")):
                libs[r["내부번호"]] = {"이름": r["도서관"], "지역": r["시도"], "달": r["달"]}
    for lc, info in sorted(libs.items()):
        gz = os.path.join(src, f"{lc}.csv.gz")
        if not os.path.exists(gz):
            continue
        if state["받음"].get(lc) == info["달"]:
            continue
        try:   # 한 관 실패는 건너뛴다
            agg = aggregate(gzip.open(gz).read(), info["달"])
            rows[lc] = [{"도서관": info["이름"], "지역": info["지역"], "정보나루코드": lc, "기준월": info["달"], "주제": k[0], "독자대상": k[1],
                         "종수": v[0], "권수": v[1], "대출건수": v[2], "무대출권수": v[3], "노후권수": v[4], "최근1년등록권수": v[5]}
                        for k, v in sorted(agg.items())]
            state["받음"][lc] = info["달"]
            state["실패"].pop(lc, None)
        except Exception as e:  # noqa: BLE001
            state["실패"][lc] = f"{today}: {str(e)[:120]}"
    allrows = [r for lc in sorted(rows) for r in rows[lc]]
    with open(lp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(allrows)
    summ = {}
    for r in allrows:
        a = summ.setdefault(r["정보나루코드"], {"도서관": r["도서관"], "지역": r["지역"], "정보나루코드": r["정보나루코드"], "기준월": r["기준월"],
                                               "권수": 0, "대출건수": 0, "무대출권수": 0, "노후권수": 0, "최근1년등록권수": 0})
        for k in ("권수", "대출건수", "무대출권수", "노후권수", "최근1년등록권수"):
            a[k] += int(r[k])
    with open(os.path.join(out, "by_lib.csv"), "w", encoding="utf-8-sig", newline="") as f:
        cols = ["도서관", "지역", "정보나루코드", "기준월", "권수", "대출건수", "무대출권수", "노후권수", "최근1년등록권수", "무대출비율", "노후비율", "권당대출"]
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for a in summ.values():
            b = a["권수"] or 1
            w.writerow(dict(a, 무대출비율=round(a["무대출권수"] / b, 4), 노후비율=round(a["노후권수"] / b, 4), 권당대출=round(a["대출건수"] / b, 3)))
    json.dump(state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    meta = {"자료": "전국 공공도서관 주제(KDC)·독자대상별 장서·대출 집계", "원천": "정보나루 도서관별 장서/대출 데이터(https://www.data4library.kr/openDataL), d4l-month 가 받아 둔 파일",
            "수집일": today.isoformat(), "이용조건": "정보나루 공개 파일(저작자표시). 원본은 저장하지 않고 집계만 남김. 저장소 규칙상 비공개로 둠",
            "집계한 도서관": len(summ), "이번 폴더 도서관": len(libs), "실패": len(state["실패"]), "상태": "성공" if not state["실패"] else "일부",
            "정의": {"대출건수": "원천 파일의 누적 대출 횟수(그 책이 들어온 뒤 전체)", "무대출권수": "누적 대출 0회인 책의 권수",
                     "노후권수": "발행년도가 기준월 해보다 10년 넘게 이른 책의 권수", "최근1년등록권수": "등록일자가 기준월 1년 안", "독자대상": "ISBN 부가기호 첫 자리",
                     "정보나루코드": "정보나루 '도서관별 장서/대출 데이터' 파일(openDataL) 내부번호. Open API libCode(libSrch·loanItemSrch, 예: 상동 141321)와 다른 번호다(상동 4300). 둘을 잇는 표는 비공개 gov-ax-lab data/clean/library-code-link('정보나루_파일번호' 칸)"}}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("집계한 도서관", "이번 폴더 도서관", "실패", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="d4l-month 파일을 푼 폴더")
    run(ap.parse_args().src)
