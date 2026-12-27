"""수집 진행률 한 장 — 현황 사이트(docs/index.html)가 읽는 docs/progress.json 을 만든다 (2026-12-02 사용자 요청).

워크플로마다 "받은 것 / 받을 것"을 그 수집의 meta 에서 읽어 백분율로 만든다. 받을 것의 총량을 모르는 수집은
'완료형'(마지막 상태가 성공·완료면 100%, 일부면 50%, 실패면 0%)으로 셈한다. 전체 진행률은 워크플로 평균.
culture-files 의 _state.csv 와 culture-standard 의 _summary.json 은 다른 저장소에서 읽는다. 2026-12-25 부터 비공개라 GH_TOKEN 이 있으면
GitHub API 로, 없으면 공개 주소로 읽는다. 여기서 내보내는 것은 전과 같은 개수와 주제 이름뿐이다.
사용: python3 collectors/progress.py  (결과 docs/progress.json)
"""
import csv
import datetime as dt
import io
import json
import re
import os
import urllib.request
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "progress.json")
RAW = "https://raw.githubusercontent.com/altarry-prog/{repo}/main/{path}"
GONE_STANDARD = {"cinema", "sports-facility", "school-basic", "playground", "kindergarten", "academy", "bus-stop"}   # bus-stop: 12-08 파일 없음(오픈API만)   # 2026-12-03 포털 파일 받기 0건·404 확인(브라우저)
FILE_BULK_TOTAL = 9100   # culture-files index.json 을 못 읽을 때만 쓰는 후보 수(대략)


def has_rows(v):
    """받아 둔 것으로 셀지. 이번 실행이 실패해도 '(앞선 정리본 유지)'면 자료는 그대로 있다(2026-12-23: kcisa 55·131 이 한 번 끊겨 81만 줄이 준 것처럼 보임)."""
    s = str(v.get("상태", ""))
    return s.startswith(("성공", "일부")) or ("앞선 정리본 유지" in s and int(v.get("건수") or 0) > 0)


def jload(rel):
    p = os.path.join(ROOT, rel)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None



def localdata_results():
    """인허가 업종별 결과. 2026-12-04: 점검표(data/_check/localdata/<갈래>.json)는 갈래 수를 바꾼 실행끼리 덮여
    32/63 으로 보였지만 실제 업종 폴더는 63개 다 있었다 → 업종 폴더 meta.json 을 먼저 보고, 없는 것만 점검표에서 채운다."""
    ld = {}
    dd = os.path.join(ROOT, "data", "_check", "localdata")
    for f in sorted(os.listdir(dd) if os.path.isdir(dd) else []):
        if f.endswith(".json"):
            ld.update((jload(f"data/_check/localdata/{f}") or {}).get("결과") or {})
    data = os.path.join(ROOT, "data")
    for d in sorted(os.listdir(data) if os.path.isdir(data) else []):
        if d.startswith("localdata-"):
            m = jload(f"data/{d}/meta.json") or {}
            if m.get("상태"):
                ld[d[len("localdata-"):]] = {"업종": str(m.get("자료", "")).replace("인허가 ", ""), "상태": m["상태"], "건수": m.get("건수"), "비고": m.get("비고")}
    return ld

def request(u, token=None):
    """우리 저장소의 raw 주소는 열쇠(GH_TOKEN)가 있으면 GitHub API 로 바꿔 읽는다. 열쇠는 api.github.com 에만 보낸다."""
    head = {"User-Agent": "gov-lib-data progress"}
    m = re.fullmatch(r"https://raw\.githubusercontent\.com/altarry-prog/([^/]+)/main/(.+)", u)
    if token and m:
        u = f"https://api.github.com/repos/altarry-prog/{m[1]}/contents/{m[2]}?ref=main"
        head.update({"Accept": "application/vnd.github.raw+json", "Authorization": "Bearer " + token})
    return urllib.request.Request(u, headers=head)


def http_text(u, timeout=60):
    with urllib.request.urlopen(request(u, os.environ.get("GH_TOKEN")), timeout=timeout) as r:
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


# ---- 2026-12-02 사용자 요청: "무엇을(어떤 형태의 파일·자료를) 얼마나 받았는지 대략 범주로" ----
GROUPS = [   # 세분화 표 칸 → 보기 쉬운 묶음
    ("도서관·독서", ("B1", "B2")), ("박물관·미술관", ("B3", "B4")), ("공연·예술", ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "B5")),
    ("생활문화·지역문화", ("B6", "B7", "H1")), ("출판·콘텐츠·영화", ("C1", "C2", "C3", "C4")), ("국가유산·기록", ("D1", "D2")),
    ("관광", ("E1",)), ("체육", ("F1",)), ("문화복지·교육", ("H2", "H3")), ("재정·법·인구", ("H4",)), ("국어·종교", ("G1",)),
]


def topics(names, top=5):
    """이름 목록을 세분화 묶음으로 세어 '도서관·독서 120 · 관광 80 …' 로."""
    try:
        import culture_map as cm
    except ImportError:
        return ""
    cnt = {}
    for nm in names:
        cells, _ = cm.classify(nm)
        hit = {g for g, cs in GROUPS if any(c in cs for c in cells)} or {"기타"}
        for g in hit:
            cnt[g] = cnt.get(g, 0) + 1
    other = cnt.pop("기타", 0)   # 2026-12-03: '기타'가 맨 앞에 오면 무엇을 받았는지 안 보임 → 맨 뒤에 '분류 안 됨'으로
    items = sorted(cnt.items(), key=lambda x: -x[1])[:top]
    if other:
        items.append(("분류 안 됨", other))
    return " · ".join(f"{g} {v:,}" for g, v in items)


def csv_rows(rel):
    p = os.path.join(ROOT, rel)
    return list(csv.DictReader(open(p, encoding="utf-8-sig"))) if os.path.exists(p) else []


def received(get_text=None):
    """워크플로별 '받은 것' 한 줄: [형태] 수량 — 주제 묶음."""
    out = {}
    try:
        st = list(csv.DictReader(io.StringIO((get_text or http_text)(RAW.format(repo="culture-files", path="data/_state.csv")))))
        ok = [r for r in st if str(r.get("상태", "")).startswith("성공")]
        ext = {}
        for r in ok:
            ext[(r.get("확장자") or "?").lower()] = ext.get((r.get("확장자") or "?").lower(), 0) + 1
        out["file-bulk"] = (f"표 파일 {len(ok):,}개(" + " · ".join(f"{k} {v:,}" for k, v in sorted(ext.items(), key=lambda x: -x[1])[:3]) + ") — "
                            + topics([r.get("목록명", "") for r in ok]))
    except Exception:  # noqa: BLE001
        pass
    dg = jload("data/dg/_state.json") or {}
    if dg:
        got = {k for k, v in dg.items() if v.get("상태") in ("성공", "일부")}
        out["dg-auto"] = f"API 응답 표 {len(got):,}개(기능별) — " + topics([str(v.get("이름") or v.get("자료") or k) for k, v in dg.items() if k in got])
    t = csv_rows("data/mcst/tables.csv")
    if t:
        sv = {}
        for r in t:
            sv[r.get("조사", "")] = sv.get(r.get("조사", ""), 0) + 1
        out["mcst-stat"] = f"통계표 {len(t):,}개(CSV) · 조사 {len(sv)}종 — " + " · ".join(f"{k} {v:,}" for k, v in sorted(sv.items(), key=lambda x: -x[1])[:5])
    rf = csv_rows("data/mcst/report_files.csv")
    if rf:
        mb = sum(int(r.get("크기") or 0) for r in rf) / 1e6
        out["mcst-reports"] = f"보고서 원문 PDF {len(rf):,}개(약 {mb:,.0f}MB, 비공개 저장소) — " + topics([r.get("제목", "") for r in rf])
    m = jload("data/_check/kcisa.json")
    if m and isinstance(m.get("결과"), dict):
        ok = {k: v for k, v in m["결과"].items() if has_rows(v)}
        rows = sum(int(v.get("건수") or 0) for v in ok.values())
        out["kcisa"] = f"API 목록 {len(ok)}종 {rows:,}줄 — " + topics([v.get("자료", "") for v in ok.values()])
    pf = csv_rows("data/research/prism_files.csv")
    pm = jload("data/research/meta.json") or {}
    if pf or pm:
        gb = sum(int(r.get("크기") or 0) for r in pf) / 1e9
        out["research"] = (f"정책연구 보고서 원문 PDF·HWP {len(pf):,}개(약 {gb:,.0f}GB, 비공개) · 연구용역 목록 {int(pm.get('과제') or 0):,}건 — "
                           + topics([r.get("파일명", "") for r in pf]))
    kt = csv_rows("data/kosis/tables.csv")
    if kt:
        sv = {}
        for r in kt:
            sv[r.get("통계명", "")] = sv.get(r.get("통계명", ""), 0) + 1
        out["keyed-stats"] = f"KOSIS 통계표 {len(kt):,}개(CSV) · 통계 {len(sv)}종 — " + " · ".join(f"{k} {v:,}" for k, v in sorted(sv.items(), key=lambda x: -x[1])[:5])
    lm = jload("data/libsta_ref/meta.json") or {}
    if lm:
        ys = lm.get("결과표 연도") or []
        lf = jload("data/library_facility/meta.json") or {}
        out["libsta-ref"] = (f"공공도서관 통계 결과표(엑셀→CSV) {len(ys)}년치({min(ys) if ys else ''}~{max(ys) if ys else ''}) · 자료실 글 {lm.get('글', '')}건"
                             + (f" · 시설·공간 지표 {sum(v.get('도서관', 0) for v in (lf.get('연도') or {}).values()):,}줄" if lf else ""))
    om = jload("data/openfiscal/meta.json") or {}
    if om:
        ar = om.get("영역별 줄(by_area.csv)") or {}
        out["openfiscal"] = f"중앙정부 세부사업 예산 표 {om.get('받음', '')}묶음 — 문화 사업 {sum(ar.values()):,}줄: " + " · ".join(
            f"{k.split(' ', 1)[-1]} {v:,}" for k, v in sorted(ar.items(), key=lambda x: -x[1])[:5] if v)
    hm = jload("data/heritage/meta.json") or {}
    if hm:
        out["heritage"] = f"국가유산 목록 {int(hm.get('건수') or 0):,}건(종목·지정번호·시군구)"
    od = jload("data/ordinance/meta.json") or {}
    if od:
        out["ordinance"] = f"자치법규 목록·본문 {int(od.get('건수') or 0):,}건(도서관·독서 조례·규칙, 광역 {len(od.get('광역별') or {})}곳)"
    pm2 = jload("data/population/meta.json") or {}
    if pm2:
        out["population"] = f"시군구 {pm2.get('시군구수', '')}곳 성·연령별 인구 표(기준 {pm2.get('기준연월', '')})"
    ag = jload("data/agency_reports/meta.json") or {}
    if ag:
        src = ag.get("원천") or {}
        nm = {"kpipa": "출판진흥원", "kcti": "문화관광연구원"}
        out["agency-reports"] = "기관 보고서 목록(PDF 링크) " + " · ".join(f"{nm.get(k, k)} {int((v or {}).get('건수') or 0):,}건" for k, v in src.items() if isinstance(v, dict))
    um = jload("data/unified/meta.json") or {}
    if um:
        out["unify"] = f"시군구 한 표 {int(um.get('줄') or 0):,}줄(자료 {int(um.get('자료 수') or 0):,}개를 시도·시군구·항목·값으로) + 세분화 표 자동 집계"
    parts = []
    for c, nmk in (("imls", "미국 IMLS 도서관 조사"), ("eurostat", "Eurostat 문화 표"), ("estat", "일본 e-Stat 도서관 표"), ("fr", "프랑스"), ("us", "미국 정부 포털"),
                   ("uk", "영국"), ("de", "독일"), ("ca", "캐나다"), ("au", "호주"), ("fi", "핀란드"), ("dk", "덴마크 통계청"), ("no", "노르웨이 통계청"), ("ee", "에스토니아 통계청"), ("lv", "라트비아 통계국"), ("pl", "폴란드 통계청"), ("nl", "네덜란드 통계청"), ("oecd", "OECD 정부 지출"), ("uis", "UNESCO 문화 지표"), ("us_bea", "미국 문화예술 위성계정"), ("sg", "싱가포르"), ("eval", "해외 검증·평가(NAO·DCMS·Green Book)"), ("population", "나라별 인구(세계은행)"), ("compare", "나라 비교표(한국 포함)")):
        mm = jload(f"data/intl/{c}/meta.json") or {}
        d = os.path.join(ROOT, "data", "intl", c)
        n = len([f for f in os.listdir(d) if f.endswith((".csv", ".csv.gz"))]) if os.path.isdir(d) else 0
        if n:
            parts.append(f"{nmk} {n:,}개")
    if parts:
        out["intl-stats"] = "해외 표 파일(CSV) — " + " · ".join(parts)
    wb = csv_rows("data/web_boards/index.csv")
    if wb:
        out["web-boards"] = f"공공 게시판 글 목록 {sum(int(r.get('건수') or 0) for r in wb if str(r.get('건수', '')).isdigit()):,}건(제목·날짜·주소) — " + " · ".join(
            f"{r.get('자료', '').split('(')[0]} {int(r.get('건수')):,}" for r in wb if str(r.get("건수", "")).isdigit() and int(r["건수"]) > 0)
    lo = jload("data/lofin/meta.json") or {}
    if lo:
        out["lofin"] = (f"공공시설 운영현황 {int(lo.get('공공시설 줄') or 0):,}곳(시설별 이용인원·운영비·손익, PC 브라우저) — 문화·체육 시군구 묶음, 도서관·박물관·미술관·문예회관 1명당 운영비 비교표 · " if lo.get("공공시설 줄") else "") + f"지방재정 표 — {lo.get('상태', '')}" + (f" · 분야별 {lo.get('분야별(시도) 줄', 0)}줄 · 공공시설 {lo.get('공공시설 줄', 0)}줄" if lo.get("상태") not in ("접속 안 됨",) else "(해외 IP 막힘, 국내 PC 경로 필요)")
    sl, sg = jload("data/schoollib/meta.json") or {}, jload("data/sgis/meta.json") or {}
    if sl or sg:
        out["area-stats"] = f"학교도서관 현황 표 {len(sl.get('줄 수') or {})}묶음 · 읍면동 인구 표 {len(sg.get('연도별 줄') or {})}년치"
    ld = localdata_results()
    if ld:
        ok = {k: v for k, v in ld.items() if str(v.get("상태", "")).startswith(("성공", "일부"))}
        out["localdata"] = f"인허가 업종 {len(ok)}/{len(ld)}종 — 사업장 {sum(int(v.get('건수') or 0) for v in ok.values()):,}곳(영업 중, 시군구 개수)"
    im = jload("data/isbn/meta.json") or {}
    if im:
        out["isbn-stats"] = f"ISBN 신간 월별 통계 {im.get('받은 달', 0)}달치({im.get('기간', '')}, 주제·형태·독자대상별 권수)"
    cm = csv_rows("data/council_minutes/items.csv")
    if cm:
        out["research"] = out.get("research", "") + f" · 지방의회 문화 안건 {len(cm):,}건"
    fs = csv_rows("data/facility_space/facilities.csv")
    if fs:
        out["unify"] = out.get("unify", "") + f" · 문화시설 공간 지표 {len(fs):,}곳"
    kp, kb = jload("data/kopis/meta.json"), jload("data/kobis/meta.json")
    if kp or kb:
        out["culture-stats"] = "KOPIS 공연 통계 표(지역·장르 월별) · KOBIS 지역별 주간 박스오피스 표"
    return out


def build(get_text=http_text, today=None):
    rows = []

    # 문화 파일데이터(file-bulk): culture-files _state.csv
    try:
        st = list(csv.DictReader(io.StringIO(get_text(RAW.format(repo="culture-files", path="data/_state.csv")))))
        ok = sum(1 for r in st if str(r.get("상태", "")).startswith("성공"))
        ext = sum(1 for r in st if r.get("상태") == "외부 링크" or r.get("비고") == "내려받기 단추 못 찾음")
        bad = sum(1 for r in st if r.get("상태") == "실패") - sum(1 for r in st if r.get("비고") == "내려받기 단추 못 찾음")
        try:   # 2026-12-26: 후보 수가 옛 값(9,100)이었고, 새 판이 나왔는지 다시 볼 것이 수천 건 남아도 보이지 않았다
            ix = json.loads(get_text(RAW.format(repo="culture-files", path="data/index.json")))
            cand, left = int(ix["후보"]), int(ix["남은 것"])
        except Exception:  # noqa: BLE001
            cand, left = FILE_BULK_TOTAL, None
        rows.append(item("file-bulk", len(st), cand, "건", f"받음 {ok} · 외부 링크 {ext} · 실패(원천 오류) {max(bad, 0)} · 후보 {cand:,}"
                         + (f" · 새 판이 있는지 다시 볼 것 {left:,}" if left is not None else "")))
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
        if d.get("남음") == 0 and int(d.get("누적") or 0) < int(m.get("통계표") or 0):   # 2026-12-07 사용자: 남은 표가 없으면 '완료'로 본다
            gap = int(m.get("통계표") or 0) - int(d.get("누적") or 0)
            rows[-1].update({"진행률": 100.0, "전체": int(d.get("누적") or 0),
                             "비고": rows[-1]["비고"] + f" · 완료(받을 수 있는 표 다 받음, 못 받은 {gap}표는 원천 오류·빈 표)"})

    m = jload("data/mcst/report_files.meta.json")
    if m:
        rows.append(item("mcst-reports", int(m.get("받음(누적)") or 0), int(m.get("보고서") or 0), "보고서", f"건너뜀 {len(m.get('건너뜀') or [])}"))

    m = jload("data/_check/kcisa.json")
    if m and isinstance(m.get("결과"), dict):
        res = m["결과"]
        ok = sum(1 for v in res.values() if has_rows(v))
        nokey = sum(1 for v in res.values() if str(v.get("상태", "")).startswith("맞는 키 없음"))
        rows.append(item("kcisa", ok, len(res), "API", f"키 {m.get('키수', '')}개" + (f" · 활용신청 필요 {nokey}종(문화데이터광장에서 신청하면 받음)" if nokey else "")))

    m = jload("data/research/meta.json")
    rp = jload("data/research/reports_progress.json") or {}
    pr = jload("data/research/prism.meta.json") or {}
    if rp or m:   # 2026-12-03: 진행률은 가장 오래 걸리는 프리즘 최종보고서 원문 기준(목록은 다 받음)
        have, tot = int(rp.get("받은 보고서") or 0), int(rp.get("전체 보고서") or pr.get("최종보고서 파일") or 0)
        gone = int(rp.get("받을 수 없음") or 0)   # 2026-12-07: 401·파일 아님 등 받을 수 없는 원문은 끝난 것으로 셈(아니면 90%에서 멈춰 보임)
        rows.append(item("research", have + gone, tot or have, "보고서",
                         f"프리즘 원문 {have:,}개 받음 · 받을 수 없음 {gone:,}(401·파일 아님·95MB 넘음, 30일 뒤 다시) · 남음 {int(rp.get('남은 보고서') or 0):,}(비공개 저장소)"
                         f" · 과제 목록 {int(pr.get('과제') or 0):,}건 다 받음 · 공공데이터포털 연구용역 표 {(m or {}).get('받은 자료', '')}/{(m or {}).get('찾은 자료', '')}"))

    g2 = jload("data/g2b_culture/meta.json")
    if g2:
        st2 = jload("data/g2b_culture/_state.json") or {}
        done2, left2 = len((st2 or {}).get("끝난") or {}), int(g2.get("남은 것") or 0)
        rows.append(item("g2b-culture", done2, done2 + left2, "묶음",
                         f"{g2.get('기간', '')} · " + " · ".join(f"{k} {v:,}" for k, v in (g2.get("건수") or {}).items()) + " · 하루 900번 호출"))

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
        fy = len(m.get("연도별") or {})   # 2026-12-03: 공공시설 운영현황은 PC 브라우저로 받음(원천에 있는 해 전부)
        rows.append(item("lofin", len(ys) + fy, span + fy, "연도",
                         f"공공시설 운영현황 {int(m.get('공공시설 줄') or 0):,}곳({', '.join(sorted(m.get('연도별') or {}))}년) · 도서관·독서 세부사업 예산·지출 {len(ys)}/{span}년 — PC 브라우저로 받음(해외 서버는 접속 안 됨)"))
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
        # 2026-12-03: e-Stat '일부'가 원천에 자료 없는 목록(該当データはありませんでした)만 건너뛴 것이면 끝난 것으로 본다
        if es and es.get("상태") == "일부" and es.get("건너뜀") and all("該当データ" in str(x) for x in es["건너뜀"]):
            es = dict(es, 상태="완료")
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
    if kp or kb:   # 2026-12-03: '일부'면 50%로만 보이던 것 → 받은 칸/받을 칸으로
        g1 = int((kb or {}).get("받은 (주,지역)") or 0); l1 = int((kb or {}).get("남은 (주,지역)") or 0)
        kres = (kp or {}).get("결과") or {}
        g2 = sum(int(v.get("달") or 0) - len(v.get("실패") or []) for v in kres.values()); t2 = sum(int(v.get("달") or 0) for v in kres.values())
        rows.append(item("culture-stats", g1 + g2, g1 + l1 + t2, "칸",
                         f"KOBIS 주×지역 {g1:,}/{g1 + l1:,} · KOPIS 지역·장르 월별 {g2}/{t2}달(최근 달 접속 끊김은 다음 실행에서 다시)"))

    wb = os.path.join(ROOT, "data", "web_boards", "index.csv") if "ROOT" in globals() else "data/web_boards/index.csv"
    try:
        bs = list(csv.DictReader(open(wb, encoding="utf-8-sig")))
        ok = [b for b in bs if b.get("상태") in ("완료", "일부")]
        rows.append(item("web-boards", len(ok), len(bs), "게시판", f"글 목록 {n(sum(int(b.get('건수') or 0) for b in bs))}건 · " + " · ".join(f"{b['id']} {b.get('건수')}" for b in bs)))
    except (OSError, ValueError):
        pass

    # 2026-12-03: 해외 서버를 막는 국내 누리집은 사용자 PC 브라우저로 목록만 받는다(3번 방법) — 워크플로가 아니라 손으로 받은 것
    bdirs = [d for d in sorted(os.listdir(os.path.join(ROOT, "data", "research"))) if os.path.isfile(os.path.join(ROOT, "data", "research", d, "meta.json"))] \
        if os.path.isdir(os.path.join(ROOT, "data", "research")) else []
    if bdirs:
        tot_b, names = 0, []
        for d in bdirs:
            mm = jload(f"data/research/{d}/meta.json") or {}
            tot_b += int(mm.get("건수") or 0)
            nm = str(mm.get("원천", d)).split(" ")[0]
            names.append("KDI 공공투자관리센터" if nm.startswith("http") or d == "pimac" else nm)
        rows.append({"워크플로": "browser", "진행률": 100, "셈법": "완료형", "받음": tot_b, "단위": "건",
                     "비고": f"{len(bdirs)}곳 보고서 목록(제목·연도·주소) — " + " · ".join(names) + " · 못 받음: 대전세종연구원(인증서 만료)"})

    # 2026-12-03 현황 조정: 표에는 있는데 진행률·받은 것이 비던 워크플로
    def sumrows(res):
        ok = {k: v for k, v in res.items() if has_rows(v)}
        return ok, sum(int(v.get("건수") or 0) for v in ok.values())

    m = jload("data/gg/_summary.json")
    if m and isinstance(m.get("결과"), dict):
        ok, tot = sumrows(m["결과"])
        # 2026-12-03: 원천이 '해당하는 데이터가 없습니다'(INFO-200)로 답하는 표는 받을 것에서 뺀다
        empty = [v.get("이름", k) for k, v in m["결과"].items() if k not in ok and "INFO-200" in str(v.get("비고", ""))]
        rows.append(item("gg", len(ok), len(m["결과"]) - len(empty), "API", f"경기데이터드림 {len(ok)}/{len(m['결과']) - len(empty)}종 · {tot:,}줄"
                         + (f" · 원천에 자료 없음(셈에서 뺌): {', '.join(empty)}" if empty else "")))
    kb = {}
    kd = os.path.join(ROOT, "data", "_check", "kcisa_big")
    for f in (os.listdir(kd) if os.path.isdir(kd) else []):
        if f.endswith(".json"):
            kb[f[:-5]] = jload(f"data/_check/kcisa_big/{f}") or {}
    if kb:
        ok, tot = sumrows(kb)
        full = sum(1 for v in kb.values() if str(v.get("상태", "")).startswith("성공"))
        rows.append(item("kcisa-big", full, len(kb), "API", f"큰 API {len(kb)}개 중 끝까지 {full} · {tot:,}줄"))
    ld = localdata_results()
    if ld:
        ok, tot = sumrows(ld)
        part = [v.get("업종") or k for k, v in ld.items() if str(v.get("상태", "")).startswith("일부")]
        rows.append(item("localdata", len(ok), 63, "업종", f"인허가 {len(ok)}/63종 · 사업장 {tot:,}곳" + (f" · 일부만 받음 {len(part)}종({', '.join(part[:3])})" if part else "")))
    im = jload("data/isbn/meta.json")
    if im:
        rows.append(item("isbn-stats", int(im.get("받은 달") or 0), int(im.get("받은 달") or 0) + int(im.get("남은 달") or 0), "달",
                         f"{im.get('기간', '')} · 실패한 달 {len(im.get('실패한 달') or [])}"))
    st = None
    try:
        st = json.loads(get_text(RAW.format(repo="culture-standard", path="data/_summary.json")))
        res = st.get("결과") or {}
        ok, tot = sumrows(res)
        gone = {k: v for k, v in res.items() if v.get("상태") == "원천 없음" or k in GONE_STANDARD}   # 2026-12-03: 원천이 0건·화면 없음은 받을 것에서 뺌
        held = sum(str(v.get("상태", "")).startswith("실패") for v in ok.values())   # 2026-12-27: 끊긴 날에도 앞서 받은 표는 센다
        rows.append(item("standard", len(ok), len(res) - len(gone), "표준데이터",
                         f"{tot:,}줄 · 수집일 {st.get('수집일', '')}" + (f" · 이번에 못 받아 앞 표를 둔 것 {held}종" if held else "") + (f" · 원천 없음(셈에서 뺌): {', '.join(str(v.get('자료', k)).replace('표준데이터', '') for k, v in gone.items())}" if gone else "")))
    except Exception:  # noqa: BLE001
        pass
    m = jload("data/_check/culture_api.json")
    if m and isinstance(m.get("결과"), dict):
        res = m["결과"]
        # 2026-12-03: 이번 실행이 실패해도 앞서 끝까지 받아 둔 자료(data/<id>/meta.json 상태 성공)는 받은 것으로 센다
        ok = [k for k, v in res.items() if "성공" in str(v) or (jload(f"data/{k}/meta.json") or {}).get("상태") == "성공"]
        bad = [k for k in res if k not in ok]
        rows.append(item("culture-api", len(ok), len(res), "API", f"총람·서울·KOPIS 등 {len(ok)}/{len(res)}종"
                         + (f" · 못 받음: {', '.join(bad)}" if bad else "")))
        if bad:
            rows[-1]["멈춤"] = "다음 실행 때 다시 — " + ", ".join(f"{k}: " + str((jload(f"data/{k}/meta.json") or {}).get("비고") or res[k])[-40:] for k in bad)

    try:
        rec = received(get_text)
    except Exception:  # noqa: BLE001
        rec = {}
    # 2026-12-03: 새로 표에 넣은 워크플로의 '받은 것'(무엇을 얼마나, 세분화 묶음별)
    extra = {}
    if m := jload("data/gg/_summary.json"):
        ok = [v for v in (m.get("결과") or {}).values() if str(v.get("상태", "")).startswith(("성공", "일부"))]
        extra["gg"] = f"경기도 공공 API 표 {len(ok)}종 {sum(int(v.get('건수') or 0) for v in ok):,}줄 — " + topics([v.get("이름", "") for v in ok])
    if kb:
        ok = [v for v in kb.values() if has_rows(v)]
        extra["kcisa-big"] = f"문화데이터광장 큰 목록 {len(ok)}종 {sum(int(v.get('건수') or 0) for v in ok):,}줄 — " + topics([v.get("자료", "") for v in ok])
    try:
        res = (st or {}).get("결과") or {}
        ok = [v for v in res.values() if has_rows(v)]
        extra["standard"] = f"전국 표준데이터 {len(ok)}종 {sum(int(v.get('건수') or 0) for v in ok):,}줄(culture-standard) — " + topics([v.get("자료", "") for v in ok])
    except AttributeError:
        pass
    if (ca := jload("data/_check/culture_api.json")) and isinstance(ca.get("결과"), dict):
        ok = {k: v for k, v in ca["결과"].items() if "성공" in str(v)}
        rows_n = sum(int(m_.group(1)) for v in ok.values() if (m_ := re.search(r"성공 (\d+)건", str(v))))
        extra["culture-api"] = f"문화 API 목록 {len(ok)}종 {rows_n:,}줄(문화기반시설 총람·서울 도서관·KOPIS 공연장·독립서점 등)"
    for k, v in extra.items():
        rec.setdefault(k, v)
    for r in rows:
        if r.get("워크플로") in rec:
            r["받은 것"] = rec[r["워크플로"]]
    known = [r["진행률"] for r in rows if isinstance(r.get("진행률"), (int, float))]
    return {"갱신": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
            "전체 진행률": round(sum(known) / len(known), 1) if known else None, "워크플로 수": len(rows),
            "셈법": "워크플로마다 받은 것/받을 것(모르면 마지막 상태로 100·50·0) — 전체는 평균", "워크플로": rows}


HIST = os.path.join(ROOT, "docs", "progress_hist.json")


def eta(p, hist, now):
    """2026-12-03 사용자 요청: 진행률 옆에 끝날 때 예상. 최근 48시간 진행률 기울기로 남은 시간을 셈."""
    pts = [(t, v) for t, v in hist if now - t <= 48 * 3600]
    for i in range(len(pts) - 1, 0, -1):   # 진행률이 줄어든 적(셈법 바뀜·다시 받기)이 있으면 그 뒤만 본다
        if pts[i][1] < pts[i - 1][1]:
            pts = pts[i:]
            break
    if p >= 100:
        return {}
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 1800:
        return {"예상": "속도 재는 중"}
    rate = (pts[-1][1] - pts[0][1]) / ((pts[-1][0] - pts[0][0]) / 3600)   # %/시간
    if rate <= 0.01:
        return {"예상": "최근 48시간 늘지 않음"}
    h = (100 - p) / rate
    end = dt.datetime.fromtimestamp(now + h * 3600, dt.timezone(dt.timedelta(hours=9)))
    left = f"약 {round(h)}시간" if h < 36 else f"약 {round(h / 24)}일"
    return {"예상": f"{end.month}월 {end.day}일쯤 끝({left})", "예상 끝": end.strftime("%Y-%m-%d %H:%M")}


def add_eta(p, now=None, path=HIST):
    now = now or dt.datetime.now(dt.timezone.utc).timestamp()
    try:
        hist = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        hist = {}
    for r in p["워크플로"]:
        v = r.get("진행률")
        if not isinstance(v, (int, float)):
            continue
        h = [x for x in hist.get(r["워크플로"], []) if now - x[0] <= 7 * 86400]
        if not h or h[-1][1] != v or now - h[-1][0] > 6 * 3600:
            h.append([round(now), v])
        hist[r["워크플로"]] = h[-200:]
        r.update(eta(v, h, now))
        if r.get("멈춤") and v < 100:   # 수집기가 더 받을 것이 없다고 한 경우
            r["예상"] = r.pop("멈춤")
            r.pop("예상 끝", None)
            r["멈춤 이유"] = r["예상"]
        elif v < 100 and "늘지 않음" in str(r.get("예상", "")):   # 2026-12-07: 48시간 그대로면 '멈춤'으로 따로 보이고 이유(비고)를 붙인다
            r["멈춤 이유"] = r.get("비고") or "이유 확인 중"
        if r["워크플로"] == "g2b-culture" and v < 100 and "늘지 않음" not in str(r.get("예상", "")) and "일쯤" in str(r.get("예상", "")):
            pass   # 2026-12-07: 하루 여러 번 도는 수집은 실행 한 번이 아니라 최근 48시간 속도로 센 값이 맞음(실행 한 번 111묶음 → 56일로 잘못 보였음)
        elif r["워크플로"] == "g2b-culture" and v < 100:   # 속도를 아직 못 재면 실행 한 번에 끝낸 묶음으로 셈
            g = jload("data/g2b_culture/meta.json") or {}
            per, left = int(g.get("이번에 끝낸 묶음") or 0), int(g.get("남은 것") or 0)
            if per > 0 and left:
                d = left / per
                end = dt.datetime.fromtimestamp(now + d * 86400, dt.timezone(dt.timedelta(hours=9)))
                r["예상"] = f"{end.month}월 {end.day}일쯤 끝(약 {max(1, round(d))}일, 하루 {per:,}묶음)"
                r["예상 끝"] = end.strftime("%Y-%m-%d %H:%M")
    json.dump(hist, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    return p


if __name__ == "__main__":
    p = add_eta(build())
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)
    print(f"전체 진행률 {p['전체 진행률']}% · 워크플로 {p['워크플로 수']}")
