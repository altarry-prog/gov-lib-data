"""수집 진행률 한 장 — 현황 사이트(docs/index.html)가 읽는 docs/progress.json 을 만든다 (2026-12-02 사용자 요청).

워크플로마다 "받은 것 / 받을 것"을 그 수집의 meta 에서 읽어 백분율로 만든다. 받을 것의 총량을 모르는 수집은
'완료형'(마지막 상태가 성공·완료면 100%, 일부면 50%, 실패면 0%)으로 셈한다. 전체 진행률은 워크플로 평균.
공개 저장소 culture-files 의 _state.csv 는 raw 주소로 읽는다(키 없음). 비공개 저장소는 읽지 않는다.
사용: python3 collectors/progress.py  (결과 docs/progress.json)
"""
import csv
import datetime as dt
import io
import json
import os
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "docs", "progress.json")
RAW = "https://raw.githubusercontent.com/altarry-prog/{repo}/main/{path}"
FILE_BULK_TOTAL = 9100   # 공공데이터포털 문화 분야 파일데이터 후보 수(대략, file_bulk.pick 기준)


def jload(rel):
    p = os.path.join(ROOT, rel)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def http_text(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data progress"}), timeout=timeout) as r:
        return r.read().decode("utf-8-sig", "replace")


def status_pct(st):
    s = str(st or "")
    if s.startswith(("성공", "완료")):
        return 100
    if s.startswith("일부"):
        return 50
    return 0


def item(wf, done, total, unit, note="", kind="수량"):
    pct = round(100 * done / total, 1) if total else 0
    return {"워크플로": wf, "받음": done, "전체": total, "단위": unit, "진행률": min(100.0, pct), "비고": note, "셈법": kind}


def done_item(wf, meta, note=""):
    st = (meta or {}).get("상태", "")
    if not st and (meta or {}).get("수집일"):   # 상태 칸 없이 수집일만 남기는 수집(조례 등)은 받은 것으로 본다
        return {"워크플로": wf, "받음": None, "전체": None, "단위": "", "진행률": 100, "비고": note or f"수집일 {meta['수집일']}", "셈법": "완료형"}
    return {"워크플로": wf, "받음": None, "전체": None, "단위": "", "진행률": status_pct(st), "비고": note or f"마지막 상태 {st or '없음'}", "셈법": "완료형"}


def build(get_text=http_text, today=None):
    rows = []

    # 문화 파일데이터(file-bulk): culture-files _state.csv
    try:
        st = list(csv.DictReader(io.StringIO(get_text(RAW.format(repo="culture-files", path="data/_state.csv")))))
        ok = sum(1 for r in st if str(r.get("상태", "")).startswith("성공"))
        ext = sum(1 for r in st if r.get("상태") == "외부 링크" or r.get("비고") == "내려받기 단추 못 찾음")
        bad = sum(1 for r in st if r.get("상태") == "실패") - sum(1 for r in st if r.get("비고") == "내려받기 단추 못 찾음")
        rows.append(item("file-bulk", len(st), FILE_BULK_TOTAL, "건", f"받음 {ok} · 외부 링크 {ext} · 실패(원천 오류) {max(bad, 0)} · 후보 약 {FILE_BULK_TOTAL:,}"))
    except Exception as e:  # noqa: BLE001
        rows.append({"워크플로": "file-bulk", "진행률": None, "비고": f"읽기 실패: {str(e)[:60]}"})

    # 공공데이터포털 API(dg-auto): API 단위로 한 번이라도 처리한 것
    s = jload("data/dg/_summary.json")
    stt = jload("data/dg/_state.json") or {}
    if s:
        seen = {k.split("-")[0] for k in stt}
        got = {k.split("-")[0] for k, v in stt.items() if v.get("상태") in ("성공", "일부")}
        rows.append(item("dg-auto", len(seen), int(s.get("대상 API") or 0), "API",
                         f"자료 받은 API {len(got)} · " + " · ".join(f"{k} {v}" for k, v in (s.get("기능별 상태") or {}).items())))

    m = jload("data/mcst/meta.json")
    if m:
        d = m.get("통계표자료") or {}
        rows.append(item("mcst-stat", int(d.get("누적") or 0), int(m.get("통계표") or 0), "표", f"문체부 통계표 · 실패 {d.get('실패', 0)} · 조사 원자료(MDSS) {(m.get('MDSS') or {}).get('조사연도', '')}개 조사·연도"))

    m = jload("data/mcst/report_files.meta.json")
    if m:
        rows.append(item("mcst-reports", int(m.get("받음(누적)") or 0), int(m.get("보고서") or 0), "보고서", f"건너뜀 {len(m.get('건너뜀') or [])}"))

    m = jload("data/_check/kcisa.json")
    if m and isinstance(m.get("결과"), dict):
        res = m["결과"]
        ok = sum(1 for v in res.values() if str(v.get("상태", "")).startswith(("성공", "일부")))
        rows.append(item("kcisa", ok, len(res), "API", f"키 {m.get('키수', '')}개"))

    m = jload("data/research/meta.json")
    if m:
        rows.append(item("research", int(m.get("받은 자료") or 0), int(m.get("찾은 자료") or 0), "자료", f"과제 {m.get('과제', '')} · 문화 {m.get('문화 분야 과제', '')}"))

    m = jload("data/kosis/meta.json")
    if m:
        got, left = int(m.get("받은 표") or 0), int(m.get("남은 표") or 0)
        rows.append(item("keyed-stats", got, got + left, "표", "KOSIS 문화·독서 통계표"))

    m = jload("data/libsta_ref/meta.json")
    if m:
        ys = m.get("결과표 연도") or []
        rows.append(item("libsta-ref", len(ys), 2025 - 2007 + 1, "연도", f"공공도서관 결과표 {min(ys) if ys else ''}~{max(ys) if ys else ''} · 자료실 글 {m.get('글', '')}건"))

    m = jload("data/lofin/meta.json")
    if m:
        ys = (m.get("세부사업 연도별 줄") or {})
        span = (today or dt.date.today()).year - 2016 + 1
        rows.append(item("lofin", len(ys), span, "연도", f"분야별 {m.get('분야별(시도) 줄', 0)}줄 · 공공시설 {m.get('공공시설 줄', 0)}줄"))
    else:
        rows.append({"워크플로": "lofin", "진행률": 0, "비고": "아직 결과 없음", "셈법": "완료형"})

    m = jload("data/schoollib/meta.json")
    sg = jload("data/sgis/meta.json")
    if m or sg:
        a = len((m or {}).get("줄 수") or {})
        b = len((sg or {}).get("연도별 줄") or {})
        rows.append(item("area-stats", a + b, 45 + 5, "묶음", f"학교도서관 {a}/45 · 읍면동 인구 {b}/5"))

    im, eu, es = jload("data/intl/imls/meta.json"), jload("data/intl/eurostat/meta.json"), jload("data/intl/estat/meta.json")
    if im or eu or es:
        parts = [status_pct((x or {}).get("상태")) for x in (im, eu, es)]
        rows.append({"워크플로": "intl-stats", "진행률": round(sum(parts) / 3, 1),
                     "비고": f"미국 IMLS 공공도서관 조사 {(im or {}).get('연도', '')} · Eurostat 문화 표 {(eu or {}).get('표', '')}개 · 일본 e-Stat 표 {(es or {}).get('표', '대기')}" + "".join(
                         f" · {nm} 공개자료 목록 {(jload(f'data/intl/{c}/meta.json') or {}).get('목록')}건"
                         for c, nm in (("fr", "프랑스"), ("us", "미국"), ("uk", "영국"), ("de", "독일"), ("ca", "캐나다"), ("au", "호주"), ("fi", "핀란드"), ("dk", "덴마크"))
                         if (jload(f"data/intl/{c}/meta.json") or {}).get("목록")), "셈법": "완료형"})

    def n(v):
        try:
            return f"{int(v):,}"
        except (TypeError, ValueError):
            return str(v or "")

    def amount(wf, mm):   # 2026-12-02 사용자 요청: 완료된 수집은 무엇을 얼마나 받았는지 대략
        if wf == "openfiscal":
            ar = mm.get("영역별 줄(by_area.csv)") or {}
            return f"{mm.get('연도', '')} {len(mm.get('소관') or [])}개 소관 {n(mm.get('받음'))}묶음 · 도서관·독서 관련 사업 {n(mm.get('관심 사업 줄'))}줄 · 문화 영역 꼬리표 {n(sum(ar.values()))}줄"
        if wf == "heritage":
            return f"국가유산 목록 {n(mm.get('건수'))}건"
        if wf == "ordinance":
            return f"도서관·독서 자치법규 {n(mm.get('건수'))}건(광역 {len(mm.get('광역별') or {})}곳)"
        if wf == "population":
            return f"시군구 {n(mm.get('시군구수'))}곳 성·연령별 주민등록 인구(기준 {mm.get('기준연월', '')})"
        if wf == "agency-reports":
            src = mm.get("원천") or {}
            return " · ".join(f"{k} 보고서 목록 {n((v or {}).get('건수'))}건" for k, v in src.items() if isinstance(v, dict))
        if wf == "unify":
            return f"자료 {n(mm.get('자료 수'))}개를 시군구 한 표 {n(mm.get('줄'))}줄로(코드 붙은 줄 {n(mm.get('코드 붙은 줄'))})"
        return ""

    for wf, rel in [("openfiscal", "data/openfiscal/meta.json"), ("heritage", "data/heritage/meta.json"), ("ordinance", "data/ordinance/meta.json"),
                    ("population", "data/population/meta.json"), ("agency-reports", "data/agency_reports/meta.json"), ("unify", "data/unified/meta.json")]:
        mm = jload(rel)
        if mm:
            rows.append(done_item(wf, mm, amount(wf, mm)))

    kp, kb = jload("data/kopis/meta.json"), jload("data/kobis/meta.json")
    if kp or kb:
        rows.append(done_item("culture-stats", kp or kb, f"KOPIS 공연 통계(지역·장르 월별, {(kp or {}).get('기준일', '')}) · KOBIS 지역별 주간 박스오피스 {len((kb or {}).get('지역') or []) if isinstance((kb or {}).get('지역'), list) else (kb or {}).get('지역', '')}개 지역"))

    wb = os.path.join(ROOT, "data", "web_boards", "index.csv") if "ROOT" in globals() else "data/web_boards/index.csv"
    try:
        bs = list(csv.DictReader(open(wb, encoding="utf-8-sig")))
        ok = [b for b in bs if b.get("상태") in ("완료", "일부")]
        rows.append(item("web-boards", len(ok), len(bs), "게시판", f"글 목록 {n(sum(int(b.get('건수') or 0) for b in bs))}건 · " + " · ".join(f"{b['id']} {b.get('건수')}" for b in bs)))
    except (OSError, ValueError):
        pass

    known = [r["진행률"] for r in rows if isinstance(r.get("진행률"), (int, float))]
    return {"갱신": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
            "전체 진행률": round(sum(known) / len(known), 1) if known else None, "워크플로 수": len(rows),
            "셈법": "워크플로마다 받은 것/받을 것(모르면 마지막 상태로 100·50·0) — 전체는 평균", "워크플로": rows}


if __name__ == "__main__":
    p = build()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)
    print(f"전체 진행률 {p['전체 진행률']}% · 워크플로 {p['워크플로 수']}")
