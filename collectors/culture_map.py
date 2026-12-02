"""문화 자료 세분화 지도 자동 집계 (2026-12-02).

가진 자료(데이터셋·통계표·조사 원자료·보고서·게시판)를 세분화 기준으로 나눠 센다.
- 정책 영역·세부: A 문화예술(장르) · B 문화기반시설 · C 콘텐츠·미디어 · D 국가유산·기록 · E 관광 · F 체육 · G 국어·종교 · H 문화정책 공통
- 업무 단계: 1 현황·시설 · 2 이용·수요 · 3 계획·정책 · 4 건립·공간 · 5 운영·인력 · 6 예산·재정 · 7 프로그램·사업 · 8 평가·성과 · 9 해외
기준 문서: gov-ax-lab handoff/세분화-지도.md (장르는 문화예술진흥법 제2조, 시설은 문체부 전국 문화기반시설 총람 분류)
결과:
- catalog/culture_map.csv        : 자료 한 줄 = 출처종류·이름·칸(세부)·단계
- catalog/culture_map_matrix.csv : 칸 × 단계 개수(출처종류별 합)
- catalog/culture_map.md         : 사람이 읽는 표(굵게 = 3건 이하 빈 칸)
분류는 이름 낱말로 하는 어림이다(한 자료가 여러 칸·단계에 들 수 있음). 망 요청 없음.
사용: python3 collectors/culture_map.py
"""
import csv
import datetime as dt
import json
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

CELLS = [
    ("A1", "문화예술", "문학", r"문학|시인|소설|작가"),
    ("A2", "문화예술", "미술·사진", r"미술(?!관)|갤러리|화랑|사진|미술시장"),
    ("A3", "문화예술", "음악", r"음악|오케스트라|합창|클래식|대중음악"),
    ("A4", "문화예술", "무용", r"무용|발레"),
    ("A5", "문화예술", "연극·뮤지컬", r"연극|뮤지컬"),
    ("A6", "문화예술", "국악·전통예술", r"국악|전통예술|판소리"),
    ("A7", "문화예술", "공연 전반·예술인", r"공연(?!장)|예술인|예술활동|KOPIS|kopis|예술단"),
    ("A8", "문화예술", "건축·디자인·공예", r"건축문화|디자인|공예"),
    ("B1", "문화기반시설", "공공도서관", r"공공도서관|도서관|독서|사서|장서|대출|libsta|library"),
    ("B2", "문화기반시설", "작은·학교·전문도서관", r"작은도서관|학교도서관|대학도서관|전문도서관|schoollib"),
    ("B3", "문화기반시설", "박물관", r"박물관|museum"),
    ("B4", "문화기반시설", "미술관", r"미술관|gallery"),
    ("B5", "문화기반시설", "공연장·문예회관", r"공연장|문예회관|아트홀|극장|예술의전당|arts-hall"),
    ("B6", "문화기반시설", "지방문화원·문화의집", r"문화원|문화의집|culture-center|culture-house"),
    ("B7", "문화기반시설", "생활문화센터·복합문화공간·문학관", r"생활문화센터|복합문화|문화센터|문화공간|문학관|문화기반시설|문화시설|lvcl"),
    ("C1", "콘텐츠·미디어", "출판·서점", r"출판|서점|ISBN|도서(?!관)|indie-bookstores"),
    ("C2", "콘텐츠·미디어", "영화·영상", r"영화|영상|KOBIS|kobis|애니메이션"),
    ("C3", "콘텐츠·미디어", "게임·웹툰·만화", r"게임|웹툰|만화"),
    ("C4", "콘텐츠·미디어", "방송·음악산업·콘텐츠 일반", r"방송|음반|콘텐츠|캐릭터|저작권|한류"),
    ("D1", "국가유산·기록", "국가유산", r"유산|문화재|heritage|사찰|향교|고궁|무형"),
    ("D2", "국가유산·기록", "기록물", r"기록물|기록관|아카이브"),
    ("E1", "관광", "관광", r"관광|숙박|여행|캠핑|외래객|관광객"),
    ("F1", "체육", "체육", r"체육|스포츠|경기장|수영장|운동|올림픽"),
    ("G1", "국어·종교", "국어·종교", r"국어|한글|세종학당|언어|종교"),
    ("H1", "문화정책 공통", "지역문화·생활문화·축제", r"지역문화|생활문화|문화도시|축제|문화재단|문화관광재단"),
    ("H2", "문화정책 공통", "문화복지·향유·여가", r"문화누리|통합문화이용권|향유|여가|문화복지|문화향수|장애인\s*문화"),
    ("H3", "문화정책 공통", "문화예술교육·평생학습·인문", r"예술교육|평생학습|평생교육|강좌|인문"),
    ("H4", "문화정책 공통", "재정·인력·법·인구", r"예산|결산|세출|재정|조례|법률|법령|의안|종사자|고용|인구|population|openfiscal|lofin|ordinance|assembly"),
]
STAGES = [
    ("1", "현황·시설", r"현황|목록|시설|정보|위치|분포|총람|기본정보"),
    ("2", "이용·수요", r"이용|관람|방문|대출|수요|실태|만족|관객|참여|향유|소비|독서율|인구"),
    ("3", "계획·정책", r"계획|정책|연구|용역|보고서|회의록|안건|의안|조례|법"),
    ("4", "건립·공간", r"건립|건축|(?<!문화)(?<!복합)공간(?!정보)|리모델링|면적|설계|facility_space|library_facility"),
    ("5", "운영·인력", r"운영|인력|직원|종사|학예|사서|고용|일자리|인건"),
    ("6", "예산·재정", r"예산|결산|세출|지원금|보조|사업비|재정|매출|수입|지출|openfiscal|lofin"),
    ("7", "프로그램·사업", r"프로그램|강좌|교육|공모|사업|행사|축제|공연정보|전시정보"),
    ("8", "평가·성과", r"평가|성과|지표|통계|순위|인증"),
    ("9", "해외", r"해외|국외|국제|외국|OECD|Eurostat|IMLS|e-Stat|intl"),
]
CELL_RE = [(c, a, n, re.compile(p)) for c, a, n, p in CELLS]
STAGE_RE = [(s, n, re.compile(p, re.I)) for s, n, p in STAGES]
NOT_CULTURE = re.compile(r"다문화|조직문화|안전문화|기업문화|청렴문화")


def classify(text):
    t = text or ""
    if NOT_CULTURE.search(t) and not re.search(r"도서관|박물관|미술관|체육|관광", t):
        t = NOT_CULTURE.sub(" ", t)
    cells = [c for c, _, _, r in CELL_RE if r.search(t)]
    stages = [s for s, _, r in STAGE_RE if r.search(t)] or ["1"]
    return cells, stages


def rd(p):
    return list(csv.DictReader(open(p, encoding="utf-8-sig"))) if os.path.exists(p) else []


def sources(root):
    """(출처종류, id, 이름, 분류에 쓸 글) 을 낸다."""
    p = os.path.join(root, "catalog", "all_index.json")
    if os.path.exists(p):
        for x in json.load(open(p, encoding="utf-8")).get("자료", []):
            name = str(x.get("자료", ""))
            yield "데이터셋", f"{x.get('저장소', '')}/{x.get('폴더', '')}", name, f"{name} {x.get('폴더', '')}"
    for r in rd(os.path.join(root, "data", "kosis", "tables.csv")):
        yield "KOSIS 통계표", r.get("표ID", ""), r.get("표이름", ""), f"{r.get('표이름', '')} {r.get('통계명', '')} {r.get('주제', '')}"
    for r in rd(os.path.join(root, "data", "mcst", "tables.csv")):
        yield "문체부 통계표", r.get("관리번호", ""), r.get("표이름", ""), f"{r.get('표이름', '')} {r.get('조사', '')} {r.get('분류경로', '')}"
    for r in rd(os.path.join(root, "data", "mcst", "reports.csv")):
        yield "문체부 통계 보고서", r.get("보고서ID", ""), r.get("제목", ""), f"{r.get('제목', '')} 보고서"
    seen = set()
    for r in rd(os.path.join(root, "data", "mcst", "mdss", "catalog.csv")):
        k = r.get("조사", "")
        if k and k not in seen:
            seen.add(k)
            yield "조사 원자료(MDSS)", k, k, f"{k} 실태 이용"
    for r in rd(os.path.join(root, "data", "web_boards", "index.csv")):
        yield "공공 게시판", r.get("id", ""), r.get("자료", ""), f"{r.get('자료', '')} {r.get('기관', '')}"


def run(root=ROOT, today=None, log=print):
    today = today or dt.date.today().isoformat()
    rows, matrix, kinds = [], {}, {}
    for kind, sid, name, text in sources(root):
        cells, stages = classify(text)
        kinds[kind] = kinds.get(kind, 0) + 1
        rows.append({"출처종류": kind, "id": sid, "이름": name[:120], "칸": " ".join(cells), "단계": " ".join(stages)})
        for c in cells:
            for s in stages:
                matrix[(c, s)] = matrix.get((c, s), 0) + 1
    cat = os.path.join(root, "catalog")
    os.makedirs(cat, exist_ok=True)
    with open(os.path.join(cat, "culture_map.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["출처종류", "id", "이름", "칸", "단계"])
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(cat, "culture_map_matrix.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["칸", "영역", "세부"] + [f"{s} {n}" for s, n, _ in STAGES] + ["합"])
        for c, a, n, _ in CELLS:
            vals = [matrix.get((c, s), 0) for s, _, _ in STAGES]
            w.writerow([c, a, n] + vals + [sum(vals)])
    lines = [f"# 문화 자료 세분화 지도 — 자동 집계 ({today})", "",
             f"자료 {len(rows)}건({', '.join(f'{k} {v}' for k, v in kinds.items())})을 이름 낱말로 나눈 어림값. 한 자료가 여러 칸에 셀 수 있음. 굵게 = 3건 이하.",
             "기준·순서표: gov-ax-lab handoff/세분화-지도.md. 다시 만들기: python3 collectors/culture_map.py", "",
             "| 칸 | 영역 | 세부 | " + " | ".join(f"{s} {n}" for s, n, _ in STAGES) + " |",
             "|---|---|---|" + "---|" * len(STAGES)]
    for c, a, n, _ in CELLS:
        vals = [matrix.get((c, s), 0) for s, _, _ in STAGES]
        lines.append(f"| {c} | {a} | {n} | " + " | ".join(f"**{v}**" if v <= 3 else str(v) for v in vals) + " |")
    empty = [(c, s) for c, _, _, _ in CELLS for s, _, _ in STAGES if matrix.get((c, s), 0) <= 3]
    lines += ["", f"빈 칸(3건 이하): {len(empty)} / {len(CELLS) * len(STAGES)}"]
    open(os.path.join(cat, "culture_map.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    log(f"세분화 지도: 자료 {len(rows)}, 빈 칸 {len(empty)}/{len(CELLS) * len(STAGES)}")
    return {"자료": len(rows), "출처종류": kinds, "빈 칸": len(empty)}


if __name__ == "__main__":
    run()
