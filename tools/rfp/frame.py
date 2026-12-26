"""보고서 틀(표준 목차·장별 과업·장별 근거 지표). gov-ax-lab scripts/rfp/engine.py(H20, 커밋 4b23b66)에서 옮겼다(2026-12-01, H23).

고친 곳: 장별 과업의 '부천 적용 조건' → '{지역} 적용 조건'(받는 쪽이 지역 이름을 넣음), 표준 목차는 장 제목 예시를 뺀 toc_counts.json 을 읽음.
"""
import json
import os

from rfp import defs

HERE = os.path.dirname(os.path.abspath(__file__))


def load_json(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


def skeleton(ty, field):
    """표준 목차: 유형 필수 장 ∪ 선행 보고서 30% 이상에서 나온 장. 장마다 몇 건에서 나왔는지."""
    toc = load_json("toc_counts.json")["유형"].get(ty, {})
    t = toc.get(field) or toc.get("전체")
    scope = field if toc.get(field) else "전체"
    req = defs.REQUIRED.get(ty, defs.REQUIRED["research"])
    have = {c["장"]: c for c in (t["장"] if t else [])}
    keys = [k for k in defs.ORDER if k in req or (k in have and have[k]["비율"] >= 0.3)]
    out = []
    for k in keys:
        c = have.get(k)
        out.append({"장": k, "이름": defs.SECTION_NAME[k], "건수": c["건수"] if c else 0, "필수": k in req})
    return out, (t["보고서 수"] if t else 0), scope, (t["표본"] if t else [])


# 장마다 과업 내용(유형 과업 낱말을 장에 붙인다)
SECTION_TASKS = {
    "개요": ["과업 배경·목적·범위·방법", "관련 계획·조례와의 관계"],
    "정책": ["국가·광역 계획과 법령(도서관법·독서문화진흥법 등) 검토", "상위 계획과 정합성"],
    "여건": ["인구·생활권 여건", "시설·장서·인력·예산 현황", "전국·광역·비슷한 시와 비교(원자료 재계산)"],
    "성과": ["이전 계획·사업 목표 대비 실적", "성과와 한계"],
    "사례": ["국내(비슷한 시)·해외 사례", "{지역} 적용 조건(예산·인력·법령)"],
    "수요": ["주민·이용자 설문(표본 설계 명시)", "실무자·이해관계자 면담"],
    "비전": ["비전·목표·전략 체계", "성과지표와 목표값"],
    "과제": ["추진 과제와 우선순위", "과제별 대상·규모·근거"],
    "시설": ["시설 배치·규모·공간 구성", "건립·리모델링 필요성", "구별 공급(좌석·면적·작은도서관)과 대상 구의 위치", "법정 시설·자료 기준(도서관법 시행령 별표) 대조"],
    "운영": ["조직·인력(사서 배치 기준)", "운영 방식·협력 체계"],
    "재원": ["연차별 실행계획", "사업비·재원 조달", "성과 관리"],
    "결론": ["요약과 정책 제언", "발주처가 결정할 사항"],
}

# 장마다 붙이는 근거 지표 키
SECTION_EVIDENCE = {
    "여건": ["pop", "pop0", "pop10", "pop60", "pop70", "lib_cnt", "clctnBkDataCnt", "lib_10k", "books_pc", "lbrry",
             "museum", "gallery", "artshall", "lvcl", "kopis", "perfhall", "festival", "tourfest", "lecture", "perf", "indie", "kidsbook", "bookstore"],
    "수요": ["pop0", "pop10", "pop60", "pop70", "ctmrCnt", "utlzBkCnt"],
    "시설": ["lib_cnt", "fcltLbceCnt", "fcar", "lib_10k", "seat_1k"],
    "운영": ["lbrjCnnmCnt", "empCnnmCnt", "staff_10k"],
    "재원": ["bgtAmt", "operBgtDataPhct", "bgt_pc"],
    "성과": ["ctmrCnt", "utlzBkCnt"],
}
