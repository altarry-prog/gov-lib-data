"""북유럽·발트 통계청의 공공도서관 표(PxWeb 공개 API, 열쇠 없음) — 노르웨이 SSB, 에스토니아, 라트비아 (2026-12-25).

부천과 견주려고 받는다: 노르웨이는 시군마다 11년 치(방문·행사·참가자·사서 1명당 주민·1인당 예산·대출), 에스토니아는 지자체마다 2018년부터.
'왜 도서관에 더 자주 못 가나'(노르웨이 13508), '무엇 하러 가나'(에스토니아 KUT025)처럼 우리 조사에 드문 표도 함께 받는다.

원천 API(2026-12-25 문서와 응답을 열어 봄):
- 노르웨이 PxWebApi 2: GET {base}/tables/{표}/metadata?lang=en, GET {base}/tables/{표}/data?lang=en&outputFormat=json-stat2&valueCodes[차원]=*
  한 번에 80만 칸, 1분 30번. CC BY 4.0 (https://www.ssb.no/en/api/pxwebapiv2)
- 에스토니아 PxWeb API 1: GET {base}/{표}(변수), POST {base}/{표} {"query": […], "response": {"format": "json-stat2"}}
  CC BY-SA 4.0(표 화면 표시: 출처 표시, 고쳐 내면 같은 조건) (https://andmed.stat.ee/abi/API-manual.pdf)
- 라트비아 PxWebApi 2: 노르웨이와 같은 꼴. 한 번에 1만 칸, 10초 30번, CC0 (https://api.stat.gov.lv/api/v2/config 의 응답)
  예: https://api.stat.gov.lv/api/v2/tables/BIB010/metadata?lang=en (차원 LIBRARIES·INDICATOR·ContentsCode·TIME, 공공도서관은 LIB_PUB)
결과: data/intl/<no|ee|lv>/<표>.csv.gz(한 줄 = 값 하나), catalog.csv(표·제목·기간·갱신일·줄 수·값 없는 칸·주석·쓰임), meta.json.
표 하나가 실패해도 계속하고, 앞서 받은 표는 그대로 둔다. 노르웨이·라트비아는 갱신일이 같으면 다시 받지 않는다.
응답에 든 담당자 이름·전화·메일(extension.contact)은 저장하지 않는다.
사용: python3 collectors/intl_pxweb.py [--only no,ee,lv]
"""
import argparse
import datetime as dt
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intl_common as C  # noqa: E402

SOURCES = {
    "no": {
        "자료": "노르웨이 공공도서관·문화 이용 통계(통계청 SSB, 시군별·전국)", "원천": "노르웨이 통계청(Statistics Norway) StatBank PxWebApi 2",
        "원천주소": "https://www.ssb.no/en/statbank", "api": "v2", "base": "https://data.ssb.no/api/pxwebapi/v2", "max": 800000,
        "이용조건": "CC BY 4.0(SSB API 안내 쪽). 출처(Statistics Norway) 표시", "이용조건 주소": "https://www.ssb.no/en/diverse/lisens",
        "공간 단위": "시군·주·전국",
        "주의": "시군 이름 뒤의 (-2019) 같은 표시는 없어진 시군. 2020·2024년 시군 개편 앞뒤를 바로 잇지 않는다. 도서관 수(11758)는 2022년부터. "
                "금액은 노르웨이 크로네. 조사 표(13503·13508 등)는 전국 표본조사이고 여러 답을 고를 수 있어 더해도 100이 아님",
        "표": {
            "11758": "시군별 방문·행사·행사 참가자·도서관 수",
            "12059": "시군별 도서관 인력(1명당 주민 수), 1인당 자료·인건비",
            "13135": "시군별 문화 핵심 지표: 1인당 도서관 예산·방문·대출, 문화비 비중",
            "13503": "문화시설 이용률과 한 해 방문 횟수(성·나이, 1991~)",
            "13504": "문화시설 이용률(성·학력, 1991~)",
            "13507": "더 자주 이용하고 싶은 사람 비율(성·나이)",
            "13508": "더 자주 못 가는 까닭(시간·거리·비용·함께 갈 사람 등, 도서관 포함)",
            "14637": "이주 배경 주민의 도서관·문화시설 이용률",
            "14638": "이주 배경 주민이 더 자주 못 가는 까닭",
            "05300": "가장 가까운 도서관·서점·영화관까지 거리 구간별 주민 비율",
        }},
    "ee": {
        "자료": "에스토니아 공공·학교도서관 통계(통계청, 지자체별·주별)", "원천": "에스토니아 통계청(Statistics Estonia) 통계 데이터베이스 PxWeb API",
        "원천주소": "https://andmed.stat.ee/en/stat/sotsiaalelu__kultuur__raamatukogud", "api": "v1", "base": "https://andmed.stat.ee/api/v1/en/stat", "max": 100000,
        "이용조건": "CC BY-SA 4.0(표 화면 표시). 출처(Statistics Estonia) 표시, 고쳐 내놓을 때 같은 조건", "이용조건 주소": "https://creativecommons.org/licenses/by-sa/4.0/",
        "공간 단위": "지자체·주·전국",
        "주의": "이용자는 등록한 사람. 단위가 표마다 다름(천 명·천 점·명) — 항목 이름에 적힘. KU017 은 2017년 지방 개편 뒤 구역. KUT025 는 2015·2017·2020·2023년 표본조사",
        "표": {
            "KU01": "전국 공공도서관 흐름(관 수·장서·이용자·대출·방문·직원)",
            "KU014": "주별 공공도서관(1995~)",
            "KU015": "종류별 공공도서관 수(중앙·시·마을 도서관)",
            "KU0155": "주별 공공도서관 장서 구성",
            "KU0157": "주별 공공도서관 수입·지출(인건비·자료비, 2000~)",
            "KU017": "지자체별 공공도서관(2018~)",
            "KU03": "전국 학교도서관 흐름",
            "KU031": "주별 학교도서관",
            "KUT022": "문화시설별 이용 횟수(도서관 포함)",
            "KUT025": "도서관에 가는 목적(사는 곳·성·나이·학력·일자리별)",
        }},
    "lv": {
        "자료": "라트비아 도서관 통계(종류별 1999~, 공공도서관 지자체별 2023~)", "원천": "라트비아 중앙통계국(Official Statistics Portal) PxWebApi 2, 원자료 라트비아 국립도서관",
        "원천주소": "https://data.stat.gov.lv/pxweb/en/OSP_PUB/START__IZG__BI__BIB/BIB010", "api": "v2", "base": "https://api.stat.gov.lv/api/v2", "max": 10000,
        "이용조건": "CC0(API config 응답의 license). 출처(Central Statistical Bureau of Latvia) 표시", "이용조건 주소": "https://api.stat.gov.lv/api/v2/config",
        "공간 단위": "지자체·전국",
        "주의": "BIB010 은 모든 종류 도서관이 함께 있으므로 공공도서관은 LIB_PUB 줄만 본다. 이용자는 한 해 실제 이용자(2014년부터 외부 이용자 뺌). "
                "2025년 방문·온라인 방문은 자료 뽑기 장애로 손으로 모아 부정확할 수 있음(원천 주석)",
        "표": {
            "BIB010": "종류별 도서관 수·실제 이용자·대출(실물·전자)·방문·장서·직원·사서(1999~)",
            "BIB020": "지자체별 공공도서관 수·이용자·대출·방문·장서·직원(2023~)",
        }},
}
FIELDS = ["표", "제목", "쓰임", "기간", "갱신일", "줄 수", "값 없는 칸", "주석", "원천주소", "받은날"]


def period(js):
    """시간 차원의 첫 값~끝 값. role.time 이 없으면 이름으로 찾는다."""
    t = (js.get("role") or {}).get("time") or [d for d in js["id"] if d.lower() in ("tid", "aasta", "time", "year")]
    if not t:
        return "", ""
    v = sorted(c for c, _ in C.order(js["dimension"][t[0]]["category"]))
    names = dict(C.order(js["dimension"][t[0]]["category"]))
    return names[v[0]], names[v[-1]]


def ask(src, tid, get, wait):
    """(응답, 갱신일) 또는 이미 받은 판이면 (None, 갱신일). 칸 수가 한도를 넘으면 오류."""
    q = urllib.parse.quote
    if src["api"] == "v2":
        md = C.load(get(f"{src['base']}/tables/{tid}/metadata?lang=en", wait=wait), tid)
        want = {d: len(C.order(md["dimension"][d]["category"])) for d in md["id"]}
        up = md.get("updated", "")

        def fetch():
            sel = "".join(f"&valueCodes%5B{q(d)}%5D=*" for d in md["id"])
            return get(f"{src['base']}/tables/{tid}/data?lang=en&outputFormat=json-stat2{sel}", wait=wait)
    else:
        md = C.load(get(f"{src['base']}/{tid}", wait=wait), tid)
        want = {v["code"]: len(v["values"]) for v in md["variables"]}
        up = ""

        def fetch():
            body = {"query": [{"code": d, "selection": {"filter": "all", "values": ["*"]}} for d in want], "response": {"format": "json-stat2"}}
            return get(f"{src['base']}/{tid}", body=body, wait=wait)
    cells = 1
    for n in want.values():
        cells *= n
    if cells > src["max"]:
        raise RuntimeError(f"{cells}칸 — 한 번에 받는 한도 {src['max']} 넘음")
    return want, up, fetch


def run(only=None, get=C.http, log=print, today=None, wait=5, root=C.ROOT):
    today = today or dt.date.today().isoformat()
    result = {}
    for sid, src in SOURCES.items():
        if only and sid not in only.split(","):
            continue
        out = os.path.join(root, "data", "intl", sid)
        os.makedirs(out, exist_ok=True)
        cp = os.path.join(out, "catalog.csv")
        old = C.read_csv(cp, "표")
        cat, skipped, done = [], [], []
        for tid, use in src["표"].items():
            f = os.path.join(out, f"{tid}.csv.gz")
            prev = old.get(tid) if os.path.exists(f) else None
            try:
                want, up, fetch = ask(src, tid, get, wait)
                if prev and up and prev.get("갱신일") == up:
                    cat.append(prev)
                    continue
                js = C.load(fetch(), tid)
                got = dict(zip(js["id"], js["size"]))
                if got != want:   # 고른 것보다 적게 온 응답을 다 받은 것으로 적지 않는다
                    raise RuntimeError(f"덜 받음: {got} / {want}")
                head, rows, empty = C.jsonstat_rows(js)
                if not rows:
                    raise RuntimeError("값이 하나도 없음")
                n = C.write_gz(f, head, rows)
                a, b = period(js)
                notes = [js.get("note") or []] + [x for d in js["id"] for x in (js["dimension"][d]["category"].get("note") or {}).values()]
                flat = [y for x in notes for y in ([x] if isinstance(x, str) else x)]
                cat.append({"표": tid, "제목": js.get("label", ""), "쓰임": use, "기간": f"{a}~{b}" if a != b else a, "갱신일": up or js.get("updated", ""),
                            "줄 수": n, "값 없는 칸": " ".join(f"{k}:{v}" for k, v in sorted(empty.items())), "주석": C.plain(flat),
                            "원천주소": f"{src['base']}/tables/{tid}" if src["api"] == "v2" else f"{src['base']}/{tid}", "받은날": today})
                done.append(tid)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{tid}: {str(e)[:120]}")
                if prev:
                    cat.append(prev)
            time.sleep(min(wait, 2.5))   # 노르웨이 1분 30번 한도
        if cat:
            C.write_csv(cp, FIELDS, cat)
        ends = [r["기간"].split("~")[-1] for r in cat if r.get("기간")]
        meta = {"자료": src["자료"], "원천": src["원천"], "원천주소": src["원천주소"], "수집일": today,
                "기준일": f"표마다 다름(가장 늦은 값 {max(ends)}년)" if ends else "", "이용조건": src["이용조건"], "이용조건 주소": src["이용조건 주소"],
                "표": len(cat), "건수": sum(int(r["줄 수"]) for r in cat), "이번에": done, "건너뜀": skipped,
                "공간 단위": src["공간 단위"], "뺀 칸": "담당자 이름·전화·메일", "가공함": "json-stat2 를 한 줄에 값 하나로 폄. 숫자는 고치지 않음. 값 없는 칸은 줄로 두지 않고 catalog.csv 에 수만 적음",
                "주의": src["주의"], "세분화": f"해외 지도 {sid.upper()}"}
        C.save_meta(out, meta, len(cat))
        log(f"{sid}: {meta['상태']} 표 {len(cat)}/{len(src['표'])}, 이번에 {len(done)}, 건너뜀 {len(skipped)}" + "".join(f"\n  - {s}" for s in skipped))
        result[sid] = meta
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    run(ap.parse_args().only)
