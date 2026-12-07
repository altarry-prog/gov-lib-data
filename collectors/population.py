"""행정안전부 주민등록 인구(시군구, 성·연령별)를 전국 시도별로 받아 시군구 표로 남긴다.

원천: 행정안전부_행정동별(통반단위) 성/연령별 주민등록 인구수, 공공데이터포털 15108072 계열
      https://apis.data.go.kr/1741000/admmSexdAgePpltn/selectAdmmSexdAgePpltn  (lv=2: 시도 코드로 그 아래 시군구)
인증키는 환경변수 DATA_GO_KR_KEY 로만 쓰고 기록에는 가린다. 개인 정보는 없다(집계 인구).
"""
import argparse, csv, datetime as dt, json, os, sys, time, urllib.parse, urllib.request

URL = "https://apis.data.go.kr/1741000/admmSexdAgePpltn/selectAdmmSexdAgePpltn"
SRC = "https://www.data.go.kr/data/15108072/openapi.do"
LICENSE = "공공데이터포털 이용허락범위 제한 없음(출처 표시). 원천: 행정안전부 주민등록 인구통계"
SIDO = {"1100000000": "서울특별시", "2600000000": "부산광역시", "2700000000": "대구광역시", "2800000000": "인천광역시",
        "2900000000": "광주광역시", "3000000000": "대전광역시", "3100000000": "울산광역시", "3600000000": "세종특별자치시",
        "4100000000": "경기도", "4300000000": "충청북도", "4400000000": "충청남도", "4600000000": "전라남도",
        "4700000000": "경상북도", "4800000000": "경상남도", "5000000000": "제주특별자치도", "5100000000": "강원특별자치도",
        "5200000000": "전북특별자치도"}
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "population")


MERGED = {"2900000000": "1200000000", "4600000000": "1200000000"}   # 옛 시도 코드 → 통합 시도 코드


def redact(s):
    k = os.environ.get("DATA_GO_KR_KEY", "")
    s = str(s)
    for v in {k, urllib.parse.quote(k, safe=""), urllib.parse.quote_plus(k)} - {""}:
        s = s.replace(v, "***")
    return s


def get(params, timeout=90):
    q = urllib.parse.urlencode(params)
    for i in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL + "?" + q, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(redact(last))


def rows_of(d):
    """응답 모양이 조금씩 달라도 항목 목록을 찾는다."""
    if isinstance(d, list):
        return [x for x in d if isinstance(x, dict)]
    if isinstance(d, dict):
        for k in ("item", "items", "row", "rows", "data"):
            if k in d:
                v = d[k]
                if isinstance(v, dict) and ("item" in v):
                    v = v["item"]
                if isinstance(v, dict):
                    v = [v]
                if isinstance(v, list) and v and isinstance(v[0], dict) and not set(v[0]) & {"item", "items"}:
                    return v
                r = rows_of(v)
                if r:
                    return r
        for v in d.values():
            r = rows_of(v)
            if r:
                return r
    return []


def num(v):
    try:
        return int(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0


def tidy(raw, sido):
    """원천 칸을 그대로 두되, 표준 칸(시도·시군구·코드·총인구)을 앞에 붙인다."""
    nm = next((raw[k] for k in ("sggNm", "signguNm", "sigunguNm", "admmNm", "dongNm") if raw.get(k)), "")
    code = next((raw[k] for k in ("admmCd", "admCd", "sggCd") if raw.get(k)), "")
    tot = next((num(raw[k]) for k in ("totNmprCnt", "totPpltnCnt", "tot", "totPopltnCnt") if k in raw), None)
    if tot is None:  # 남녀 합으로
        m = next((num(raw[k]) for k in raw if k.lower().startswith("male") and "cnt" in k.lower() and not any(c.isdigit() for c in k)), 0)
        f = next((num(raw[k]) for k in raw if k.lower().startswith("feml") and "cnt" in k.lower() and not any(c.isdigit() for c in k)), 0)
        tot = m + f
    return {"시도": sido, "시군구": nm, "행정기관코드": code, "총인구": tot, **raw}


def run(ym=None, name="by_sigungu.csv", meta_name="meta.json"):
    key = os.environ.get("DATA_GO_KR_KEY")
    today = dt.date.today()
    ym = ym or (today.replace(day=1) - dt.timedelta(days=40)).strftime("%Y%m")   # 두 달 전(공표 여유)
    out, errs = [], []
    sidos = dict(SIDO)
    if key:   # 시도 목록을 원천에서 먼저 받는다(2026-07 전남광주통합특별시처럼 코드가 바뀌어도 따라가게)
        try:
            top = rows_of(get({"serviceKey": key, "type": "json", "lv": "1", "regSeCd": "1", "srchFrYm": ym, "srchToYm": ym,
                               "numOfRows": "100", "pageNo": "1"}))
            got = {r.get("admmCd"): r.get("ctpvNm") for r in top if r.get("admmCd") and r.get("ctpvNm")}
            if len(got) >= 15:
                sidos = got
        except Exception as e:  # noqa: BLE001
            errs.append(f"시도 목록: {redact(e)[:150]} (고정 목록 사용)")
    for code, sido in sidos.items():
        if not key:
            errs.append("인증키 없음: DATA_GO_KR_KEY"); break
        try:
            for page in range(1, 6):
                d = get({"serviceKey": key, "type": "json", "admmCd": code, "lv": "2", "regSeCd": "1",
                         "srchFrYm": ym, "srchToYm": ym, "numOfRows": "100", "pageNo": str(page)})
                got = rows_of(d)
                out += [tidy(r, sido) for r in got]
                if len(got) < 100:
                    break
        except Exception as e:  # noqa: BLE001
            errs.append(f"{sido}: {redact(e)[:200]}")
        if not any(r["시도"] == sido for r in out):
            errs.append(f"{sido}({code}): 받은 줄 0")
        time.sleep(0.3)
    # 2026-12-03: 전남광주통합특별시(2026-07)는 시군구 코드가 12xxx(학교알리미 시군구 목록 catalog/schoolinfo_sgg.json 으로 확인)
    # → 옛 광주(29)·전남(46)이 0줄이면 통합 시도 코드 1200000000 으로 한 번 더 부른다
    if key and any(c in sidos and not any(r["시도"] == sidos[c] for r in out) for c in MERGED):
        for new_code, new_name in {v: "전남광주통합특별시" for v in MERGED.values()}.items():
            try:
                got = []
                for page in range(1, 6):
                    part = rows_of(get({"serviceKey": key, "type": "json", "admmCd": new_code, "lv": "2", "regSeCd": "1",
                                        "srchFrYm": ym, "srchToYm": ym, "numOfRows": "100", "pageNo": str(page)}))
                    got += part
                    if len(part) < 100:
                        break
                if got:
                    out += [tidy(r, r.get("ctpvNm") or new_name) for r in got]
                    errs = [e for e in errs if not any(e.startswith(sidos[c]) for c in MERGED if c in sidos)]
                    errs.append(f"전국 조회로 채움: {new_name}({new_code}) {len(got)}곳")
                else:
                    errs.append(f"{new_name}({new_code}): 받은 줄 0")
            except Exception as e:  # noqa: BLE001
                errs.append(f"{new_name}({new_code}): {redact(e)[:150]}")
    merged_ok = any(str(r["시도"]).startswith("전남광주") for r in out)
    missing = [s for s in sidos.values() if not any(r["시도"] == s for r in out) and not (merged_ok and s in ("광주광역시", "전라남도"))]
    if key and missing:
        # 2026-12-03: 전남광주통합특별시(2026-07)처럼 시도 코드가 바뀌면 옛 코드로는 0줄 → 시도 없이 전국 시군구를 한 번 받아
        # 빠진 시도(또는 새 시도 이름)의 줄만 채운다
        have = {r["행정기관코드"] for r in out}
        try:
            for page in range(1, 8):
                got = rows_of(get({"serviceKey": key, "type": "json", "lv": "2", "regSeCd": "1",
                                   "srchFrYm": ym, "srchToYm": ym, "numOfRows": "100", "pageNo": str(page)}))
                for r in got:
                    t = tidy(r, r.get("ctpvNm") or "")
                    if t["행정기관코드"] and t["행정기관코드"] not in have and (t["시도"] in missing or t["시도"] not in sidos.values()):
                        out.append(t)
                        have.add(t["행정기관코드"])
                if len(got) < 100:
                    break
            filled = sorted({r["시도"] for r in out} - set(sidos.values()) | {s for s in missing if any(r["시도"] == s for r in out)})
            if filled:
                errs = [e for e in errs if not any(e.startswith(m) for m in missing)] + [f"전국 조회로 채움: {', '.join(filled)}"]
        except Exception as e:  # noqa: BLE001
            errs.append(f"전국 조회: {redact(e)[:150]}")
    os.makedirs(ROOT, exist_ok=True)
    if out:
        cols = list(dict.fromkeys(k for r in out for k in r))
        with open(os.path.join(ROOT, name), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(out)
    meta = {"자료": "시군구 주민등록 인구(성·연령별)", "수집일": today.isoformat(), "기준연월": ym,
            "상태": "성공" if out and not [e for e in errs if not e.startswith("전국 조회로 채움")] else ("일부" if out else "실패"), "시군구수": len(out),
            "원천": SRC, "호출주소": URL, "오류": errs, "저장방식": "시군구별 집계(개인 정보 없음)", "이용조건": LICENSE}
    with open(os.path.join(ROOT, meta_name), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: meta[k] for k in ("상태", "시군구수", "기준연월", "오류")}, ensure_ascii=False))
    return meta


def year_ends(first=2015, today=None, root=None):
    """2026-12-07 H28 요청: 해마다 연말(12월) 인구 → by_sigungu_<연도>12.csv. 이미 있는 해는 건너뜀(연말 값은 바뀌지 않음)."""
    today = today or dt.date.today()
    root = root or ROOT
    done = []
    for y in range(first, today.year):
        nm = f"by_sigungu_{y}12.csv"
        if os.path.exists(os.path.join(root, nm)):
            continue
        try:
            m = run(f"{y}12", name=nm, meta_name=f"meta_{y}12.json")
            done.append(f"{y}12 {m.get('상태')} {m.get('시군구수')}")
        except Exception as e:  # noqa: BLE001  한 해 실패로 멈추지 않음
            done.append(f"{y}12 실패 {redact(e)[:80]}")
    print("연말 인구:", done)
    return done


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ym")
    ap.add_argument("--year-ends", type=int, help="이 해부터 작년까지 연말(12월) 인구를 따로 받음")
    a = ap.parse_args()
    if a.year_ends:
        year_ends(a.year_ends)
    else:
        run(a.ym)
