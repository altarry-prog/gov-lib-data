"""공공데이터포털 전체 목록에서 문화정책에 쓸 오픈API 고르기(api-catalog).

원천: 공공데이터활용지원센터_공공데이터포털 목록개방현황(포털 15062804, 매월, 이용허락범위 제한 없음).
이 파일데이터의 자동 변환 API(api.odcloud.kr)로 전체 목록을 읽고, 오픈API만 남겨 점수를 매긴 뒤
기관당 개수를 묶어 폭넓게 N개(기본 200)를 고른다.

결과
- catalog/api_catalog.csv : 고른 N개(점수·분야·기관·이용허락범위·활용신청 건수·목록 URL). 전화번호 칸은 저장하지 않는다
- catalog/api_catalog.meta.json : 원천·수집일·이용조건·전체/오픈API/고른 수
- --to-candidates : 고른 것을 catalog/candidates.json 에 더한다(spec-fetch 가 명세를 받게)

사용: DATA_GO_KR_KEY=... python3 collectors/api_catalog.py run [--top 200] [--per-org 8] [--to-candidates]
"""
import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import spec_fetch  # noqa: E402  화면에 박힌 명세 읽기를 같이 쓴다

PK = "15062804"
SRC = f"https://www.data.go.kr/data/{PK}/fileData.do"
OUT_CSV = "catalog/api_catalog.csv"
OUT_META = "catalog/api_catalog.meta.json"
LICENSE = "공공데이터포털 목록개방현황(이용허락범위 제한 없음). 각 API 이용조건은 '이용허락범위' 칸"

# 분야: (이름, 낱말들). 목록명·키워드·설명·분류체계에서 찾는다.
AXES = [
    ("도서관·독서·출판", "도서관 독서 도서 책읽기 출판 서지 사서 작은도서관 서점 문해"),
    ("문화예술", "문화 예술 공연 전시 박물관 미술관 문예 음악 미술 연극 무용 국악 공예 예술인"),
    ("생활문화·축제·관광", "축제 관광 여가 생활문화 동호회 문화시설 관광지 행사 체험"),
    ("국가유산·기록", "문화재 국가유산 유물 기록물 아카이브 고문서 역사 향토"),
    ("콘텐츠·미디어", "콘텐츠 영화 방송 게임 웹툰 저작권 음반 미디어 언론 뉴스"),
    ("체육", "체육 스포츠 생활체육 운동"),
    ("교육·평생학습", "교육 학교 평생학습 강좌 학습 늘봄 돌봄 진로 대학"),
    ("대상 인구", "인구 주민등록 아동 청소년 청년 노인 고령 다문화 외국인 장애 1인가구 가구 출생 영유아 여성 가족"),
    ("복지·포용", "복지 취약 저소득 바우처 문화누리 기초생활 돌봄 접근성"),
    ("재정·공모·행정", "예산 재정 보조금 공모 지원사업 계약 입찰 조례 법령 입법 의회 회의록 감사 민원 정책"),
    ("지역·공간", "행정구역 행정동 상권 유동인구 생활인구 도시 지역 마을 공간 시설"),
    ("디지털·AI", "디지털 정보화 AI 인공지능 데이터 정보격차 메타데이터 LOD"),
]
CATS = {"문화관광": 3, "교육": 2, "사회복지": 2, "일반공공행정": 1, "지역개발": 1, "과학기술": 1, "보건": 1, "재정금융": 1}
DROP = re.compile(r"기상|날씨|미세먼지|대기|수질|하천|댐|선박|항만|어업|농산물 가격|축산|병해충|지하수|교통사고|버스 노선|지하철|항공|특허|의약품|식품첨가|부동산 실거래|아파트 매매|주차장 실시간")


def http_get(url, timeout=60):
    req = urllib.request.Request(url, headers=spec_fetch.UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _day_of(text):
    """'…목록개방현황_20261130' 의 날짜(yyyymmdd). '_10/31/2021' 처럼 적힌 것도 읽는다. 없으면 빈 글."""
    m = re.search(r"(20\d\d)[-./]?(0[1-9]|1[0-2])[-./]?([0-3]\d)\s*$", text or "")
    if m:
        return "".join(m.groups())
    m = re.search(r"(\d{1,2})/(\d{1,2})/(20\d\d)\s*$", text or "")
    return f"{m[3]}{int(m[1]):02d}{int(m[2]):02d}" if m else ""


def find_paths(raw):
    """화면(또는 명세)에 적힌 목록개방현황 odcloud 경로를 새 판부터: [(날짜, 경로)]. 날짜를 모르면 빈 글.
    2026-12-23: 경로 이름(uddi)은 무작위 글자라 줄 세워 마지막 것을 고르면 늘 2025-04-30 판이 나왔다 → 기능 이름 끝의 날짜로 고른다."""
    specs, _ = spec_fetch.embedded_specs(raw)
    out = {}
    for s in specs:
        for p, ops in (s.get("paths") or {}).items():
            if PK in p:
                out[p] = max([out.get(p, "")] + [_day_of(str((o or {}).get("summary") or "")) for o in (ops or {}).values() if isinstance(o, dict)])
    if not out:
        out = {p: "" for p in re.findall(r"/" + PK + r"/v1/uddi:[0-9a-f-]+", raw)}
    return sorted(((d, p) for p, d in out.items()), reverse=True)


def find_path(raw):
    """가장 새 판의 경로. 없으면 None."""
    found = find_paths(raw)
    return found[0][1] if found else None


def get_retry(get, url, tries=4, wait=(5, 15, 30), log=print):
    """한 쪽 요청이 5xx·끊김으로 실패하면 쉬었다가 다시(2026-12-01 file-bulk 가 odcloud 500 한 번에 실행째 멈춤)."""
    for i in range(tries):
        try:
            return get(url)
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            if (code is not None and code < 500 and code != 429) or i == tries - 1:
                raise
            log(f"목록 쪽 다시 시도 {i + 1}/{tries - 1}: {str(e)[:60]}")
            time.sleep(wait[min(i, len(wait) - 1)])


MUST = ("목록유형", "목록명", "기관명", "분류체계", "목록 URL", "목록 수정일", "데이터 확장자")   # 받는 프로그램들이 읽는 칸


# 판마다 칸 이름이 다르다(2026-12-24: 새 판은 '수정일'·'제공기관'·'확장자(데이터포맷)' 로 적는다). 받는 프로그램들이 쓰는 이름으로 맞춘다
SAME = {"목록 수정일": ("수정일", "목록수정일"), "목록 등록일": ("등록일", "목록등록일"), "기관명": ("제공기관", "제공기관명"), "기관코드": ("제공기관코드",),
        "데이터 확장자": ("확장자(데이터포맷)", "확장자"), "목록 URL": ("목록URL",), "목록설명": ("설명",)}


def same_names(rows):
    """새 칸 이름의 값을 우리가 쓰는 이름으로도 넣는다(원래 칸은 그대로 둔다)."""
    for r in rows:
        for want, others in SAME.items():
            if r.get(want) in (None, ""):
                v = next((r[o] for o in others if r.get(o) not in (None, "")), None)
                if v is not None:
                    r[want] = v
    return rows


def lacking(rows):
    """우리가 읽는 칸 가운데 이 판에 없거나 절반 넘게 빈 칸. 빈 채로 쓰면 모든 자료가 '바뀜'으로 보인다."""
    return [c for c in MUST if sum(r.get(c) not in (None, "") for r in rows) < len(rows) * 0.5]


def _iso(v):
    m = re.match(r"\s*(20\d\d|19\d\d)[-./]?(\d{2})[-./]?(\d{2})(?!\d)", str(v or ""))
    return "-".join(m.groups()) if m else v


def fetch_rows(key, get=http_get, per=1000, delay=0.3, log=print):
    """전체 목록을 가장 새 판에서 읽는다. 판이 안 열리거나 우리가 읽는 칸이 없거나 비어 있으면 한 달 앞 판으로 물러난다.
    맞는 판이 하나도 없으면 멈춘다(칸이 빈 목록으로 받으면 만 건을 헛되이 다시 받는다, 2026-12-24 에 겪음)."""
    broken = None
    try:
        raw = get_retry(get, SRC, log=log).decode("utf-8", "replace")   # 2026-12-13 file-bulk: 첫 화면 연결 시간 초과 한 번에 실행째 멈춤
    except Exception as e:  # noqa: BLE001 — 2026-12-24: 화면이 5분 가까이 안 열려 file-bulk 가 12시간에 세 번 멈춤 → 다른 서버의 명세를 본다
        broken, raw = e, ""
        log(f"목록 화면이 안 열려 명세로 넘어감: {str(e)[:60]}")
    found = find_paths(raw)
    if not any(d for d, _ in found):  # 화면에서 판 날짜를 못 읽으면 파일데이터 자동 변환 API 의 명세(키 없이 열림)
        for u in (f"https://infuser.odcloud.kr/oas/docs?namespace={PK}/v1", f"https://www.data.go.kr/data/{PK}/openapi.do"):
            try:
                more = find_paths(get(u).decode("utf-8", "replace"))
            except Exception as e:  # noqa: BLE001
                log(f"명세 못 읽음 {u}: {str(e)[:80]}")
                continue
            if more and (not found or more[0][0]):
                found = more
                break
    if broken is not None:   # 화면 없이는 어느 판이 새것인지 알 수 있을 때만 쓴다(옛 판을 새것으로 알면 만 건을 헛되이 다시 받는다)
        found = [x for x in found if x[0]]
        if not found:
            raise broken
    if not found:
        raise RuntimeError("목록개방현황 API 경로를 화면에서 못 찾음")

    def ask(path, page):
        q = urllib.parse.urlencode({"page": page, "perPage": per, "returnType": "JSON", "serviceKey": key})
        return json.loads(get_retry(get, f"https://api.odcloud.kr/api{path}?{q}", log=log).decode("utf-8", "replace"))
    data, why = None, ""
    for day, path in found:
        try:
            data = ask(path, 1)
        except Exception as e:  # noqa: BLE001
            if len(found) == 1:
                raise
            why = f"못 읽음({type(e).__name__})"
        else:
            got = same_names(data.get("data") or [])
            miss = lacking(got)
            if got and not miss:
                break
            why = f"칸이 없거나 비어 있음({', '.join(miss)})" if miss else "줄이 없음"
        log(f"::warning::목록개방현황 {day or path} 판을 쓰지 않음: {why}")
        data = None
    if data is None:
        raise RuntimeError(f"쓸 수 있는 목록개방현황 판이 없음(마지막 까닭: {why})")
    rows, page, total = [], 1, None
    while True:
        total = data.get("totalCount", total)
        got = same_names(data.get("data") or [])
        rows += got
        if not got or (total and len(rows) >= total) or page > 400:
            break
        page += 1
        time.sleep(delay)
        data = ask(path, page)
    for r in rows:
        if r.get("목록 수정일"):
            r["목록 수정일"] = _iso(r["목록 수정일"])   # 날짜 적는 꼴이 판마다 달라도 같은 자료를 다시 받지 않게
    log(f"목록 {len(rows)}/{total}건 (판 {day or '날짜 모름'}, {path})")
    return rows, total, path


def g(r, *names):
    for n in names:
        if r.get(n) not in (None, ""):
            return str(r[n])
    return ""


def _hits(text):
    return [name for name, words in AXES
            if any((re.search(r"(?<![A-Za-z])%s(?![A-Za-z])" % w, text) if w.isascii() else w in text) for w in words.split())]


def score(r):
    """분야는 목록명·키워드·분류체계로 정한다(설명은 길어서 거의 모든 낱말이 걸리므로 가산 1점만)."""
    clean = lambda t: re.sub(r"(?<![A-Za-z])API(?![A-Za-z])", " ", t)   # "_API" 꼬리가 디지털·AI 의 "AI" 로 잡히지 않게
    head = clean(" ".join(g(r, k) for k in ("목록명", "키워드", "분류체계")))
    desc = clean(g(r, "설명", "목록설명"))
    if DROP.search(head + " " + desc):
        return 0, []
    axes = _hits(head)
    if not axes:
        return 0, []
    cat = g(r, "분류체계").split("-")[0].strip()
    base = 3 * len(axes) + CATS.get(cat, 0) + (1 if _hits(desc) else 0)
    try:
        used = float(g(r, "다운로드_활용신청건수", "다운로드(활용신청)건수") or 0)
        views = float(g(r, "조회수") or 0)
    except ValueError:
        used = views = 0
    pop = math.log10(1 + used) * 2 + math.log10(1 + views)
    free = 1 if "제한 없음" in g(r, "이용허락범위") else 0
    return round(base + pop + free, 2), axes


def is_kind(r, kind):
    t = g(r, "목록유형").upper()   # 실제 값: FILE / API / STD (2026-11 확인)
    return (t == "FILE" or "파일" in t) if kind == "file" else (t == "API" or "오픈API" in t)


def pick(rows, top=200, per_org=8, kind="api"):
    api = [r for r in rows if is_kind(r, kind)]
    scored = []
    for r in api:
        s, axes = score(r)
        if s > 0:
            scored.append((s, axes, r))
    scored.sort(key=lambda x: -x[0])
    out, per, seen_axis = [], {}, {}
    # 1차: 분야마다 최소 8개 보장(폭), 2차: 점수 순. 기관당 per_org 개까지
    for want_axis in [name for name, _ in AXES]:
        for s, axes, r in scored:
            if len(out) >= top or seen_axis.get(want_axis, 0) >= 8:
                break
            org, key = g(r, "제공기관", "기관명"), g(r, "목록키")
            if want_axis in axes and per.get(org, 0) < per_org and key not in {g(x[2], "목록키") for x in out}:
                out.append((s, axes, r)); per[org] = per.get(org, 0) + 1
                for a in axes:
                    seen_axis[a] = seen_axis.get(a, 0) + 1
    for s, axes, r in scored:
        if len(out) >= top:
            break
        org, key = g(r, "제공기관", "기관명"), g(r, "목록키")
        if per.get(org, 0) < per_org and key not in {g(x[2], "목록키") for x in out}:
            out.append((s, axes, r)); per[org] = per.get(org, 0) + 1
    out.sort(key=lambda x: -x[0])
    return api, scored, out


COLS = ["순위", "점수", "분야", "pk", "목록명", "제공기관", "분류체계", "API 유형", "데이터포맷", "이용허락범위", "업데이트 주기",
        "활용신청 건수", "조회수", "수정일", "키워드", "목록 URL"]


def to_row(i, s, axes, r, kind="api"):
    key = g(r, "목록키")
    page = "fileData.do" if kind == "file" else "openapi.do"
    url = g(r, "목록 URL", "목록URL") or (f"https://www.data.go.kr/data/{key}/{page}" if key.isdigit() else "")
    return {"순위": i, "점수": s, "분야": " / ".join(axes), "pk": key, "목록명": g(r, "목록명"), "제공기관": g(r, "제공기관", "기관명"),
            "분류체계": g(r, "분류체계"), "API 유형": g(r, "API 유형"), "데이터포맷": g(r, "확장자(데이터포맷)", "확장자", "데이터 확장자"),
            "이용허락범위": g(r, "이용허락범위"), "업데이트 주기": g(r, "업데이트 주기"),
            "활용신청 건수": g(r, "다운로드_활용신청건수"), "조회수": g(r, "조회수"), "수정일": g(r, "수정일", "목록 수정일"),
            "키워드": spec_fetch.mask(g(r, "키워드"))[:200], "목록 URL": url}


OUTS = {"api": (OUT_CSV, OUT_META, "문화정책용 공공데이터포털 오픈API 목록"),
        "file": ("catalog/file_catalog.csv", "catalog/file_catalog.meta.json", "문화정책용 공공데이터포털 파일데이터 목록(포털이 오픈API로 자동 변환해 주는 것 포함)")}


def run(root=".", key=None, get=http_get, top=200, per_org=8, to_candidates=False, today=None, log=print, kind="api"):
    today = today or dt.date.today().isoformat()
    rows, total, path = fetch_rows(key, get=get, log=log)
    api, scored, chosen = pick(rows, top=top, per_org=per_org, kind=kind)
    out = [to_row(i + 1, s, axes, r, kind) for i, (s, axes, r) in enumerate(chosen)]
    with open(os.path.join(root, OUTS[kind][0]), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(out)
    axes_count = {name: sum(name in x["분야"].split(" / ") for x in out) for name, _ in AXES}
    meta = {"자료": OUTS[kind][2], "종류": kind, "해당 종류 수": len(api), "원천": SRC, "원천 API 경로": path, "수집일": today, "이용조건": LICENSE,
            "전체 목록": total, "받은 목록": len(rows), "오픈API": len(api), "관련 있음": len(scored), "고른 수": len(out),
            "분야별": axes_count, "기관 수": len({x["제공기관"] for x in out}),
            "고르는 법": "목록명·키워드·설명·분류체계에서 분야 낱말 수 ×3 + 분류 가산 + 활용신청·조회 로그 + 제한 없음 1점. 분야마다 최소 8개, 기관당 최대 %d개" % per_org}
    with open(os.path.join(root, OUTS[kind][1]), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    if to_candidates and kind == "api":
        p = os.path.join(root, spec_fetch.CANDIDATES)
        with open(p, encoding="utf-8") as f:
            c = json.load(f)
        have = {x["pk"] for x in c["candidates"]}
        for x in out:
            if x["pk"].isdigit() and x["pk"] not in have:
                c["candidates"].append({"pk": x["pk"], "이름": x["목록명"], "쓰는 곳": "api-catalog " + x["분야"]})
                have.add(x["pk"])
        with open(p, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("전체 목록", "오픈API", "관련 있음", "고른 수", "기관 수")}, ensure_ascii=False))
    return out, meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--top", type=int, default=200)
    r.add_argument("--per-org", type=int, default=8)
    r.add_argument("--to-candidates", action="store_true")
    r.add_argument("--kind", choices=["api", "file"], default="api", help="file: 파일데이터 목록(catalog/file_catalog.csv)")
    a = ap.parse_args(argv)
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key:
        print("DATA_GO_KR_KEY 가 없습니다")
        return 1
    try:
        run(key=key, top=a.top, per_org=a.per_org, to_candidates=a.to_candidates, kind=a.kind)
    except Exception as e:  # noqa: BLE001
        print("실패:", spec_fetch.mask(str(e)).replace(key, "***")[:300])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
