"""행정안전부 주민등록 인구(시군구, 성·연령별)를 전국 시도별로 받아 시군구 표로 남긴다.

원천: 행정안전부_행정동별(통반단위) 성/연령별 주민등록 인구수, 공공데이터포털 15108072 계열
      https://apis.data.go.kr/1741000/admmSexdAgePpltn/selectAdmmSexdAgePpltn  (lv=2: 시도 코드로 그 아래 시군구)
인증키는 환경변수 DATA_GO_KR_KEY 로만 쓰고 기록에는 가린다. 개인 정보는 없다(집계 인구).

  python3 collectors/population.py --dong [--ym 202212] [--minutes 20] [--force]
2026-12-26: 읍면동(행정동) 나이대 표 → data/population_dong/by_dong.csv. 같은 주소를 lv=3(읍면동)으로 시군구 코드마다 부른다.
- 부를 코드·견줄 값은 이미 받은 시군구 표(data/population/by_sigungu.csv)에서 읽는다. 일반구가 있는 시는 시 대신 구를 부른다.
- 명세(catalog/specs/15108072.json): lv 3=읍면동, 한 쪽 1~100줄, 2022.10 부터. 2026-12-08 부천 세 구 응답에서 읍면동 합 = 구 값임을 확인.
- 시군구마다 코드·이름·연월을 보고 총인구·남·여·나이대 22칸의 합이 시군구 값과 모두 같은지 맞댄다.
  한 곳이라도 못 받거나 다르면 표를 쓰지 않고 앞선 표를 둔 채 meta 의 '마지막 시도'에 까닭을 적는다(일부만 받은 표를 다 받은 것처럼 두지 않게).
"""
import argparse, concurrent.futures as cf, csv, datetime as dt, json, os, re, sys, time, urllib.parse, urllib.request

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


def get(params, timeout=90, tries=5):
    q = urllib.parse.urlencode(params)
    for i in range(tries):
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


# ── 읍면동 ──

DONG_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "population_dong")
AGES = {a: f"{a}~{a + 9}세" for a in range(0, 100, 10)} | {100: "100세 이상"}
DONG_COLS = ["시도", "시군구", "읍면동", "행정기관코드", "총인구", "남", "여", *AGES.values()]
RAW_SUMS = ["totNmprCnt", "maleNmprCnt", "femlNmprCnt"] + [f"{s}{a}AgeNmprCnt" for s in ("male", "feml") for a in AGES]
DONG_NAME = re.compile(r"[가-힣][가-힣0-9.,·ㆍ]*(읍|면|동|가|출장소)")


def squeeze(s):
    return re.sub(r"\s+", "", s or "")


DEAD = 12   # 이만큼 내리 답이 없으면 원천이 멈춘 것으로 보고 그날은 그만 묻는다


def dong_units(rows):
    """시군구 표 → 읍면동을 물을 줄. 일반구가 있는 시는 시 줄을 빼고 구 줄만(둘 다 물으면 같은 동이 두 번 온다)."""
    return [r for r in rows if num(r.get("총인구")) and not (r["시군구"] and any(
        o["시도"] == r["시도"] and o["시군구"].startswith(r["시군구"] + " ") for o in rows))]


def check_dongs(unit, rows, ym):
    """시군구 하나의 응답이 정말 읍면동이고 빠짐이 없는가. 틀린 까닭(괜찮으면 '')."""
    if not rows:
        return "받은 줄 0"
    top, seen = unit["행정기관코드"], set()
    for r in rows:
        code, name = str(r.get("admmCd") or ""), str(r.get("dongNm") or "").strip()
        if not re.fullmatch(r"\d{10}", code) or code[:5] != top[:5] or code[5:] == "00000":
            return f"읍면동 코드가 아님: {code} {name}"
        if not DONG_NAME.fullmatch(squeeze(name)) or r.get("tong") or r.get("ban"):
            return f"읍면동 줄이 아님: {code} {name} {r.get('tong') or ''}"
        if r.get("sggNm") and squeeze(r["sggNm"]) != squeeze(unit["시군구"] or r["sggNm"]):
            return f"다른 시군구 이름: {code} {r['sggNm']}"
        if str(r.get("statsYm") or ym) != ym:
            return f"다른 연월: {r['statsYm']}"
        if code in seen:
            return f"같은 코드가 두 번: {code} {name}"
        seen.add(code)
        if any(not re.fullmatch(r"\d+", str(r.get(k, "")).replace(",", "").strip()) for k in RAW_SUMS):
            return f"인구 칸이 비었거나 숫자가 아님: {code} {name}"
    for k in RAW_SUMS:
        got, want = sum(num(r[k]) for r in rows), num(unit.get(k))
        if got != want:
            return f"{k} 합이 시군구 값과 다름: {got}≠{want}"
    return ""


def tidy_dong(r, unit):
    out = {"시도": unit["시도"], "시군구": unit["시군구"] or unit["시도"], "읍면동": str(r["dongNm"]).strip(), "행정기관코드": r["admmCd"],
           "총인구": num(r["totNmprCnt"]), "남": num(r["maleNmprCnt"]), "여": num(r["femlNmprCnt"])}
    return {**out, **{nm: num(r[f"male{a}AgeNmprCnt"]) + num(r[f"feml{a}AgeNmprCnt"]) for a, nm in AGES.items()}}


def said(d):
    """응답 머리의 결과 글(0줄일 때 까닭을 남기려고)."""
    if isinstance(d, dict):
        if d.get("resultMsg"):
            return f"{d.get('resultCode', '')} {d['resultMsg']}".strip()
        return next((x for x in map(said, d.values()) if x), "")
    return ""


def fetch_dongs(unit, ym, key):
    """시군구 하나의 읍면동 줄. (줄, 틀린 까닭). 시군구가 없는 세종은 시군구 자리 코드로 안 오면 시도 코드로 한 번 더."""
    rows, bad = ask_dongs(unit, unit["행정기관코드"], ym, key)
    if not rows and not unit["시군구"]:
        rows, bad = ask_dongs(unit, unit["행정기관코드"][:2] + "00000000", ym, key)
    return rows, bad


def ask_dongs(unit, code, ym, key):
    rows, last = [], {}
    try:
        for page in range(1, 6):
            last = get({"serviceKey": key, "type": "json", "admmCd": code, "lv": "3", "regSeCd": "1",
                        "srchFrYm": ym, "srchToYm": ym, "numOfRows": "100", "pageNo": str(page)}, timeout=60, tries=2)
            part = rows_of(last)
            part = part if part and any("admmCd" in r for r in part) else []   # 오류 응답의 머리를 줄로 읽지 않게
            rows += part
            if len(part) < 100:
                break
        bad = check_dongs(unit, rows, ym)
        return rows, bad + (f" ({redact(said(last))[:120]})" if bad and not rows and said(last) else "")
    except Exception as e:  # noqa: BLE001  한 곳 실패로 멈추지 않음
        return [], redact(e)[:200]


def read_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_json(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def run_dong(ym=None, minutes=20, workers=4, force=False, root=None, src=None, today=None):
    """읍면동 표. ym 을 주면 그 달(시군구 표가 있는 달만)을 by_dong_<연월>.csv 로 따로. 성공이면 True."""
    root, src = root or DONG_ROOT, src or ROOT
    today, key, t0 = today or dt.date.today().isoformat(), os.environ.get("DATA_GO_KR_KEY"), time.monotonic()
    tail = f"_{ym}" if ym else ""
    table, mp = os.path.join(root, f"by_dong{tail}.csv"), os.path.join(root, f"meta{tail}.json")
    old = read_json(mp)
    have = old.get("상태") == "성공" and os.path.exists(table)
    want = ym or str(read_json(os.path.join(src, "meta.json")).get("기준연월") or "")
    if have and old.get("기준연월") == want and not force:
        print(f"읍면동 인구: {want} 은 이미 받음(지난 달 값은 바뀌지 않음). 다시 받으려면 --force")
        return True
    p = os.path.join(src, f"by_sigungu{tail}.csv")
    rows = []
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    units = dong_units(rows)
    errs, got = {}, {}
    pp = os.path.join(root, f"part{tail}.json")      # 다 못 받은 날의 맞은 시군구만. 다음 실행이 이어받고, 다 맞으면 지운다
    if not key:
        errs["전체"] = "인증키 없음: DATA_GO_KR_KEY"
    elif not re.fullmatch(r"\d{6}", want) or not units or {r.get("statsYm") for r in units} != {want}:
        errs["전체"] = f"맞대 볼 시군구 표가 없거나 연월이 다름: {os.path.basename(p)} 기준연월 {want or '없음'}"
    else:
        part, silent = read_json(pp), []
        if part.get("기준연월") == want and not force:
            for u in units:   # 그 사이 시군구 값이 바뀌었으면 버리고 다시 묻는다
                rr = (part.get("시군구") or {}).get(u["행정기관코드"])
                if rr and all(sum(x[c] for x in rr) == num(u.get(k)) for c, k in (("총인구", "totNmprCnt"), ("남", "maleNmprCnt"), ("여", "femlNmprCnt"))):
                    got[u["행정기관코드"]] = rr
        todo = [u for u in units if u["행정기관코드"] not in got]
        for turn in (1, 2):   # 못 받거나 안 맞은 곳만 한 번 더
            def one(u):
                before = errs.get(u["행정기관코드"], "").split("): ", 1)[-1]   # 못 물었으면 앞서 겪은 까닭을 남긴다
                if len(silent) >= DEAD:
                    return u, [], before or f"원천이 {DEAD}번 내리 답하지 않아 묻지 않음"
                if time.monotonic() - t0 > minutes * 60:
                    return u, [], before or "시간 예산이 다 되어 묻지 못함"
                rr, bad = fetch_dongs(u, want, key)
                silent.append(1) if bad and not rr else silent.clear()
                return u, rr, bad
            with cf.ThreadPoolExecutor(workers) as ex:
                for u, rr, bad in ex.map(one, todo):
                    c = u["행정기관코드"]
                    errs.pop(c, None)
                    if bad:
                        errs[c] = f"{u['시도']} {u['시군구']}({c}): {bad}"
                    else:
                        got[c] = [tidy_dong(r, u) for r in rr]
            todo = [u for u in units if u["행정기관코드"] in errs]
            if not todo:
                break
    out = sorted((r for rr in got.values() for r in rr), key=lambda r: r["행정기관코드"])
    if not errs and len({r["행정기관코드"] for r in out}) != len(out):
        errs["전체"] = "시군구 사이에 같은 읍면동 코드가 있음"
    if errs and got:
        write_json(pp, {"설명": "아직 다 못 받은 달의 맞은 시군구. 표가 아니라 이어받기용이라 쓰지 않는다", "기준연월": want, "시군구": dict(sorted(got.items()))})
    if errs:
        tried = {"날": today, "기준연월": want, "맞은 시군구": len(got), "물을 시군구": len(units), "못 맞춘 수": len(errs), "까닭": [redact(x) for x in list(errs.values())[:30]]}
        write_json(mp, {**(old or dong_meta(want, today, [], units)), "마지막 시도": tried})
        print("::warning::읍면동 인구를 다 맞추지 못해 표를 쓰지 않음(앞선 표를 그대로 둠): " + json.dumps(tried, ensure_ascii=False))
        return False
    os.makedirs(root, exist_ok=True)
    with open(table + ".tmp", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=DONG_COLS); w.writeheader(); w.writerows(out)
    os.replace(table + ".tmp", table)
    if os.path.exists(pp):
        os.remove(pp)
    write_json(mp, dong_meta(want, today, out, units))
    print(f"읍면동 인구: 성공 {want} · 시군구 {len(units)} · 읍면동 {len(out)} · 총인구 {sum(r['총인구'] for r in out)}(시군구 합과 같음)")
    return True


def dong_meta(ym, today, out, units):
    m = {"자료": "읍면동 주민등록 인구(나이대별)", "세분화 칸": "대상 인구·지역 기초", "원천": SRC, "원천 이름": "행정안전부_행정동별(통반단위) 성/연령별 주민등록 인구수", "호출주소": URL + " (lv=3, 시군구 코드마다)",
         "만든 방법": "collectors/population.py --dong. 시군구마다 읍면동 합이 시군구 값(data/population)과 총인구·남·여·나이대 모두 같은 때만 씀", "수집일": today if out else "", "기준연월": ym if out else "", "이용조건": LICENSE,
         "상태": "성공" if out else "대기", "건수": len(out)}
    if out:
        m["맞대 보기"] = {"시군구(일반구는 구마다)": len(units), "읍면동 총인구 합": sum(r["총인구"] for r in out), "시군구 총인구 합": sum(num(u["총인구"]) for u in units), "다른 곳": 0}
    else:
        m["비고"] = "아직 한 번도 받지 못함. population 워크플로의 '읍면동 나이대 인구' 단계가 처음 성공하면 by_dong.csv 가 생긴다"
    m["무엇"] = "행정안전부가 다달이 내는 주민등록 인구통계(그달 말일, 거주자·거주불명자·재외국민, 외국인 빼고). 이미 공표된 집계라 작은 수도 가리지 않는다. 개인 정보 없음"
    m["읽는 법"] = ["나이대는 열 살 단위뿐이다. 65세 이상·초등학생 나이 같은 다른 묶음은 이 표로 셀 수 없다", "사람이 살지 않는 면(강원 철원·고성의 다섯 면)은 원천이 빼서 줄이 없다",
                "출장소가 맡은 마을은 딸린 읍면과 줄이 따로다. 읍면 줄만 보면 크게 적다(순천 해룡면은 신대·상삼출장소를 더해야 맞음). 더한 값은 data/dong_profile 에 있다",
                "원천은 2022년 10월부터 값을 준다. 그 앞 해는 이 API 로 받을 수 없다", "인구주택총조사 인구(data/sgis, 외국인 포함)와 다르다"]
    return m


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ym")
    ap.add_argument("--year-ends", type=int, help="이 해부터 작년까지 연말(12월) 인구를 따로 받음")
    ap.add_argument("--dong", action="store_true", help="읍면동 나이대 표(data/population_dong). --ym 을 주면 그 달을 따로(시군구 표가 있는 달만)")
    ap.add_argument("--minutes", type=float, default=20, help="--dong 의 시간 예산")
    ap.add_argument("--force", action="store_true", help="--dong: 이미 받은 달도 다시")
    a = ap.parse_args()
    if a.dong:
        sys.exit(0 if run_dong(a.ym, a.minutes, force=a.force) else 1)
    if a.year_ends:
        year_ends(a.year_ends)
    else:
        run(a.ym)
