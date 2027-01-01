"""공공도서관 건축물대장(준공연도·연면적·주용도) 붙이기 (H25 보강, 2026-12-07).

원천
- 건축물대장: 공공데이터포털 15134735 「국토교통부_건축HUB_건축물대장정보 서비스」 표제부(getBrTitleInfo), 이용허락범위 제한 없음, 키 DATA_GO_KR_KEY.
  부르려면 시군구코드(5)·법정동코드(5)·번·지가 있어야 한다.
- 주소 → 법정동코드·번지: SGIS 주소 좌표 변환(addr/geocode.json, 키 SGIS_KEY·SGIS_SECRET).
  응답에서 법정동코드·본번·부번 칸 이름은 **미확인**이라 여러 이름을 차례로 본다. 하나도 없으면 상태 '주소 변환 확인 필요'와
  첫 응답의 칸 이름(값·좌표 없이)을 meta 에 남겨 다음에 고친다. 좌표는 메모리에서만 쓰고 저장하지 않는다.
- 대상: data/facility_link/library_link.csv 의 공공도서관(연결id), 주소는 전국도서관표준데이터(culture-standard data/lbrry) 의 도로명주소.
결과: data/building/library_building.csv(연결id·시도·시군구·이름·사용승인연도·경과연수·연면적㎡·주용도·건물 고른 방법), meta.json
- 주소는 저장하지 않는다(연결id로 다른 표와 잇는다). 이미 받은 연결id는 다시 부르지 않는다(이어받기).
- 2027-01-01(전국 570관이 늘 못 붙던 까닭 셋을 고침):
  ① 표준데이터와 이름이 안 맞아 주소가 없던 관은 국가도서관통계 결과표의 주소를 쓴다(--stat).
  ② 지번으로 물어 빈 답이 오면(주소 → 좌표 → 옆 땅 지번이 잡힘) 그 법정동의 표제부를 넘겨 가며 도로명과 건물번호가 같은 건물을 찾는다.
  ③ 못 찾은 관은 _tried.json 에 날짜를 적어 90일 동안 미룬다. 전에는 달마다 같은 관을 다시 묻다 시간이 다 돼 뒤쪽 관에 닿지 못했다.
- 망 오류는 그 건만 건너뛰고 기록한 뒤 계속한다. 시간 예산이 다 되면 받은 것까지 저장한다.
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os
import math
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "building")
SGIS = "https://sgisapi.mods.go.kr/OpenAPI3/"
BLD = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
FIELDS = ["연결id", "시도", "시군구", "이름", "사용승인연도", "경과연수", "연면적㎡", "주용도", "건물 고른 방법", "국가통계 연면적㎡"]
LEG = ("leg_cd", "legal_cd", "bjd_cd", "ldong_cd")
MAIN = ("jibun_main_no", "jibun_main", "bonbun", "bun", "lnbr_mnnm")
SUB = ("jibun_sub_no", "jibun_sub", "bubun", "ji", "lnbr_slno")
ROAD = re.compile(r"([가-힣A-Za-z0-9·.]+(?:대로|로|길))\s*(지하\s*)?(\d+)(?:-(\d+))?(?![\d가-힣])")
RETRY = 90     # 못 찾은 관을 다시 묻기까지(일)
PAGES = 60     # 법정동 하나에서 넘겨 볼 쪽(한 쪽 100동)
SCAN = 3000    # 한 실행에서 법정동을 넘겨 보는 물음의 한도(하루 호출 한도 1만 번 안에서, 나머지는 다음 실행)
AUTH_TRIES = 3   # SGIS 인증을 다시 해 보는 번(한 번이 물음 세 번)
UNREACHED = 4    # SGIS 에 안 닿은 실행이 이만큼 이어지면 다음 실행을 부르지 않는다(그 전에는 다른 실행기에서 다시)
LIMITED = re.compile(r"^22\b|LIMITED_NUMBER|LIMITED NUMBER")
DROP = re.compile(r"\(.*?\)|[\s·\-_.,]|도서관|시립|구립|군립|도립|공공|어린이|분관|본관")


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def hide(s, secrets):
    for v in secrets:
        for e in {v, urllib.parse.quote(v, safe=""), urllib.parse.quote_plus(v)} - {""}:
            s = s.replace(e, "***")
    return s


def fetch(get, u, secrets, tries=3, wait=3):
    last = None
    for i in range(tries):
        try:
            return get(u)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(hide(str(last), secrets)[:150])


def full(get):
    """건축물대장이 200 으로 빈 글을 줄 때가 있다(2027-01-01 한 실행 63관 중 36관) → 망 오류처럼 다시 묻는다."""
    def g(u):
        text = get(u)
        if not text.strip():
            raise OSError("빈 답")
        return text
    return g


def first(d, names):
    for n in names:
        v = d.get(n)
        if v is not None and str(v).strip() and str(v).strip().lower() not in ("none", "null"):
            return str(v).strip()
    return ""


def jibun_from_text(addr):
    """지번 주소 글자에서 본번·부번(끝의 '123-4' 또는 '산 12')."""
    m = re.search(r"(산\s*)?(\d+)(?:-(\d+))?\s*$", (addr or "").strip())
    return (m.group(2), m.group(3) or "0", bool(m.group(1))) if m else None


def jibun_of(rd):
    """geocode 결과 한 줄 → (시군구코드5, 법정동코드5, 번4, 지4) 또는 None."""
    leg = re.sub(r"\D", "", first(rd, LEG))
    bun = re.sub(r"\D", "", first(rd, MAIN))
    if len(leg) < 10 or not bun:
        return None
    ji = re.sub(r"\D", "", first(rd, SUB)) or "0"
    return leg[:5], leg[5:10], bun.zfill(4)[-4:], ji.zfill(4)[-4:]


# 2026-12-12: 구를 새로 두거나 없앤 시는 시군구 코드가 바뀌어 건축물대장과 주소 변환 쪽 코드가 어긋날 수 있다(부천 0관 붙음).
# 부천: 2016 구 폐지(41190) → 2024-01 원미·소사·오정구 부활(41192·41194·41196). 화성: 2026-02 4개 구 신설(41590 → 4159x). 군위: 2023-07 경북→대구(47720 → 27720)
ALT_SGG = [{"41190", "41192", "41194", "41196"}, {"41590", "41591", "41593", "41595", "41597"}, {"47720", "27720"}]
OLD_SIDO = {"51": "42", "52": "45"}   # 강원·전북 특별자치도 새 코드 → 예전 코드(건축물대장이 예전 코드로 남았을 수 있음, 미확인)


def bld_head(text):
    """응답 머리의 결과 코드·문구(오류 원인 찾기). 키·값은 안 담긴다."""
    try:
        h = (json.loads(text).get("response") or {}).get("header") or {}
        return f"{h.get('resultCode', '')} {h.get('resultMsg', '')}".strip()
    except ValueError:
        m = re.search(r"<(?:resultCode|returnReasonCode)>([^<]*)<.*?<(?:resultMsg|returnAuthMsg)>([^<]*)<", text, re.S)
        return f"{m.group(1)} {m.group(2)}" if m else "JSON 아님: " + re.sub(r"\s+", " ", text)[:60]


def bld_items(text):
    try:
        d = json.loads(text)
    except ValueError:
        return []
    body = ((d.get("response") or {}).get("body") or {})
    it = (body.get("items") or {})
    it = it.get("item", []) if isinstance(it, dict) else []
    return [it] if isinstance(it, dict) else it


def bld_total(text):
    try:
        return int(((json.loads(text).get("response") or {}).get("body") or {}).get("totalCount") or 0)
    except (ValueError, TypeError):
        return 0


def area(x):
    try:
        return float(x.get("totArea") or 0)
    except (ValueError, AttributeError):
        return 0.0


def pick(items, name, want=0.0):
    """표제부 여러 동 중 도서관 건물을 고른다: 이름에 도서관 → 주용도 문화·교육연구 → 가장 넓은 것.
    2026-12-12: 국가도서관통계 연면적(want)이 있으면, 고른 동이 그 30%~300% 밖일 때 연면적이 가장 가까운 동으로 바꾼다
    (오류검증: 대장 연면적이 통계의 30% 미만인 13관, 다른 건물을 집은 것으로 보임)."""
    if not items:
        return None, ""
    k = DROP.sub("", name)
    by = [x for x in items if "도서관" in (x.get("bldNm") or "") or (k and k in DROP.sub("", x.get("bldNm") or ""))]
    if by:
        b, how = max(by, key=area), "건물 이름"
    else:
        by = [x for x in items if re.search(r"문화|교육연구", x.get("mainPurpsCdNm") or "")]
        b, how = (max(by, key=area), "주용도") if by else (max(items, key=area), "가장 넓은 동")
    if want and want > 0:
        ok = lambda x: area(x) > 0 and 0.3 <= area(x) / want <= 3   # noqa: E731
        if not ok(b):
            near = [x for x in items if area(x) > 0]
            if near:
                c = min(near, key=lambda x: abs(math.log(area(x) / want)))
                if ok(c):
                    return c, "국가통계 연면적에 가까운 동"
            return b, how + "(면적 안 맞음, 확인)"
    return b, how


def road_of(addr):
    """도로명 주소 → (도로 이름, 본번, 부번) 또는 None. '경기도 부천시 길주로 1 (상동)' → ('길주로', '1', '0')"""
    m = ROAD.search(re.sub(r"\(.*?\)", " ", addr or ""))
    return (m.group(1), str(int(m.group(3))), str(int(m.group(4) or 0))) if m else None


def stat_addresses(folder):
    """국가도서관통계 가장 새 결과표의 (시군구, 이름) → 주소. 메모리에서만 쓴다."""
    fs = sorted(f for f in (os.listdir(folder) if folder and os.path.isdir(folder) else []) if re.fullmatch(r"\d{4}_원자료_분석용\.csv\.gz", f))
    if not fs:
        return {}
    with gzip.open(os.path.join(folder, fs[-1]), "rt", encoding="utf-8-sig", newline="") as f:
        return {((r.get("시군구") or "").strip(), (r.get("도서관명") or "").strip()): (r.get("주소") or "").strip() for r in csv.DictReader(f)}


def load_targets(root, standard, stat=""):
    lp = os.path.join(root, "data", "facility_link", "library_link.csv")
    if not os.path.exists(lp):
        return []
    addr = {}
    sp = os.path.join(standard, "data", "lbrry", "latest.csv.gz") if standard else ""
    if sp and os.path.exists(sp):
        for r in csv.DictReader(io.StringIO(gzip.open(sp, "rt", encoding="utf-8-sig").read())):
            addr[(r.get("SIGNGU_NM", ""), r.get("LBRRY_NM", ""))] = r.get("RDNMADR", "")
    want = {}   # 2026-12-12: 국가도서관통계 최근 연면적(시군구·이름) — 건물 고를 때 견줌
    fp = os.path.join(root, "data", "library_facility", "facilities.csv")
    if os.path.exists(fp):
        for r in csv.DictReader(open(fp, encoding="utf-8-sig")):
            try:
                want[(r.get("시군구", ""), r.get("도서관명", ""))] = (r.get("실적연도", ""), float(r.get("연면적(㎡)") or 0))
            except ValueError:
                pass
    out, told = [], stat_addresses(stat)
    for r in csv.DictReader(open(lp, encoding="utf-8-sig")):
        a = addr.get((r.get("시군구", ""), r.get("표준데이터 이름", ""))) or told.get((r.get("시군구", ""), r.get("이름", ""))) or ""
        w = want.get((r.get("시군구", ""), r.get("이름", "")), ("", 0.0))[1]
        out.append({"연결id": r["연결id"], "시도": r.get("시도", ""), "시군구": r.get("시군구", ""), "이름": r.get("이름", ""), "주소": a, "통계 연면적": w})
    return out


def by_road_name(ask_page, codes, bj, road, towns, pages, scan):
    """법정동의 표제부를 넘겨 가며 도로명과 건물번호가 같은 건물을 모은다. 돌려주는 것: (건물들, '' | '남김' | '한도' | '오류 …').
    넘겨 본 법정동은 도로명 → 건물로 기억해 같은 동의 다른 도서관에 다시 쓴다. 망 오류는 부른 쪽이 그 관만 건너뛴다."""
    for code in codes:
        town = towns.setdefault((code, bj), {"쪽": 0, "줄": 0, "끝": False, "건물": {}})
        more = 0 if road in town["건물"] else 1   # 찾은 쪽의 다음 쪽까지 본다(한 터의 여러 동이 두 쪽에 걸칠 수 있음)
        while not town["끝"] and more >= 0:
            found = road in town["건물"]   # 이미 찾았으면 다음 쪽은 덤이라, 못 받아도 찾은 것을 쓴다
            if pages[0] >= scan:
                if found:
                    break
                return [], "남김"
            pages[0] += 1
            try:
                txt = ask_page(code, bj, town["쪽"] + 1)
            except RuntimeError:
                if found:
                    break
                raise
            if LIMITED.search(bld_head(txt)):
                return [], "한도"
            got, head = bld_items(txt), bld_head(txt)
            if not got and head and not head.startswith("00"):   # 키·서버 오류는 '건물 없음'이 아니다
                return [], "오류 " + head
            town["쪽"] += 1
            for x in got:
                k = road_of(x.get("newPlatPlc"))
                if k:
                    town["건물"].setdefault(k, []).append({n: x.get(n) for n in ("bldNm", "mainPurpsCdNm", "totArea", "useAprDay")})
            town["줄"] += len(got)
            town["끝"] = not got or town["줄"] >= bld_total(txt) or town["쪽"] >= PAGES
            if road in town["건물"]:
                more -= 1
        if road in town["건물"]:
            return town["건물"][road], ""
    return [], ""


def run(out=OUT, root=ROOT, standard=None, key=None, skey=None, ssecret=None, get=http_get, minutes=40, today=None, log=print, wait=3, targets=None, stat="", scan=SCAN):
    key = key or os.environ.get("DATA_GO_KR_KEY", "")
    skey = skey or os.environ.get("SGIS_KEY", "")
    ssecret = ssecret or os.environ.get("SGIS_SECRET", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    secrets = [s for s in (key, skey, ssecret) if s]
    meta = {"자료": "공공도서관 건축물대장(표제부) 준공연도·연면적", "원천": "https://www.data.go.kr/data/15134735/openapi.do",
            "주소 변환": "SGIS 주소 좌표 변환(좌표는 저장 안 함)", "수집일": today.isoformat(),
            "이용조건": "공공데이터포털 이용허락범위 제한 없음(출처: 국토교통부 건축HUB)", "뺀 칸": "주소·좌표·대지위치"}
    if not (key and skey and ssecret):
        meta["상태"] = "키 없음"
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return meta
    path = os.path.join(out, "library_building.csv")
    have = {r["연결id"]: r for r in csv.DictReader(open(path, encoding="utf-8-sig"))} if os.path.exists(path) else {}
    targets = targets if targets is not None else load_targets(root, standard, stat)
    tp = os.path.join(out, "_tried.json")
    try:
        with open(tp, encoding="utf-8") as f:
            tried = json.load(f)
    except (OSError, ValueError):
        tried = {}
    recent = (today - dt.timedelta(days=RETRY)).isoformat()
    targets = sorted(targets, key=lambda t: [tried.get(t["연결id"], {}).get(k, "") for k in ("날짜", "오류 날")])
    # ↑ 안 물어본 관이 먼저, 그다음 오류로 못 물은 관, 그다음 오래된 것부터. 2027-01-01: 오류 난 관이 실행마다 다시 맨 앞에 서서(7 → 18 → 29 → 36관) 뒤쪽에 닿지 못했다
    asked, resting, moved, pages, towns, limited = 0, 0, 0, [0], {}, False
    t0, fails, probe, no_addr, no_bld = time.time(), [], "", 0, 0
    shapes, samples, probe2, later = {}, [], "", 0

    def ask_page(code, bj, page):
        return fetch(full(get), BLD + "?" + urllib.parse.urlencode({"serviceKey": key, "sigunguCd": code, "bjdongCd": bj, "numOfRows": 100, "pageNo": page, "_type": "json"}), secrets, wait=wait)
    try:
        with open(os.path.join(out, "meta.json"), encoding="utf-8") as f:
            last_unreached = int(json.load(f).get("이어서 안 닿은 번") or 0)
    except (OSError, ValueError):
        last_unreached = 0
    tok, unreached = "", 0
    for i in range(AUTH_TRIES):   # 2027-01-01: 인증 한 번 시간 초과로 499곳을 남긴 채 이어 달리기가 끊겼다 → 2·4분 쉬었다 다시
        try:
            d = json.loads(fetch(get, SGIS + "auth/authentication.json?" + urllib.parse.urlencode({"consumer_key": skey, "consumer_secret": ssecret}), secrets, wait=wait))
            tok = (d.get("result") or {}).get("accessToken", "")
            if not tok:   # 답은 왔는데 열쇠가 없음(키 문제) → 다시 물어도 같다
                fails.append(f"SGIS 인증 실패: {d.get('errCd')} {hide(str(d.get('errMsg')), secrets)[:80]}")
            break
        except Exception as e:  # noqa: BLE001
            if i == AUTH_TRIES - 1:
                fails.append(f"SGIS 인증: {e}")
                unreached = last_unreached + 1
                log("::warning::SGIS 에 이 실행기에서는 안 닿음(건축물대장 앞 판 그대로)")
            else:
                time.sleep(40 * wait * (i + 1))
    # 2026-12-12: 이미 붙인 것 중 통계 연면적의 30% 미만·300% 넘는 것(확인 표시 없는 것)은 한 번 다시 고른다
    redo = 0
    for t in targets:
        h, w = have.get(t["연결id"]), float(t.get("통계 연면적") or 0)
        if h and w > 0 and "확인" not in h.get("건물 고른 방법", "") and "가까운" not in h.get("건물 고른 방법", ""):
            try:
                r = float(h.get("연면적㎡") or 0) / w
            except ValueError:
                r = 0
            if not 0.3 <= r <= 3:
                have.pop(t["연결id"])
                redo += 1
    for t in targets:
        if not tok:
            break
        if t["연결id"] in have:
            continue
        if not t["주소"]:
            no_addr += 1
            continue
        if tried.get(t["연결id"], {}).get("날짜", "") > recent:
            resting += 1
            continue
        if time.time() - t0 > minutes * 60:
            fails.append("시간 다 됨")
            break
        if no_bld >= 30 and len(have) == 0:   # 하나도 못 붙이면 30건에서 멈춘다(원인 고친 뒤 다시, 호출 아끼기)
            fails.append("30건 연달아 못 붙여 멈춤")
            break
        asked += 1

        def miss(why, t=t):
            nonlocal moved
            moved += 1
            tried[t["연결id"]] = {"날짜": today.isoformat(), "까닭": why}

        def later_on(t=t):   # 오류로 답을 못 들음: 못 찾은 것이 아니라 차례만 뒤로
            tried[t["연결id"]] = {**tried.get(t["연결id"], {}), "오류 날": today.isoformat()}
        try:
            g = json.loads(fetch(get, SGIS + "addr/geocode.json?" + urllib.parse.urlencode({"accessToken": tok, "address": t["주소"]}), secrets + [tok], wait=wait))
            rds = (g.get("result") or {}).get("resultdata") or []
            jb = jibun_of(rds[0]) if rds else None
            if not jb and rds and len(re.sub(r"\D", "", first(rds[0], LEG))) >= 10 and first(rds[0], ("x",)) and first(rds[0], ("y",)):
                # 2026-12-07: 도로명주소로 찾으면 jibun_main_no 가 비어(null) 온다 → 좌표로 지번 주소를 다시 묻는다(좌표는 메모리에서만)
                rg = json.loads(fetch(get, SGIS + "addr/rgeocode.json?" + urllib.parse.urlencode({"accessToken": tok, "x_coor": rds[0]["x"], "y_coor": rds[0]["y"], "addr_type": "21"}),
                                      secrets + [tok], wait=wait))
                rr = (rg.get("result") or [{}])
                rr = rr[0] if isinstance(rr, list) and rr else (rr if isinstance(rr, dict) else {})
                jt = jibun_from_text(first(rr, ("full_addr", "jibun_addr", "addr")))
                if jt and not jt[2]:
                    leg = re.sub(r"\D", "", first(rds[0], LEG))
                    jb = (leg[:5], leg[5:10], jt[0].zfill(4)[-4:], jt[1].zfill(4)[-4:])
                    shapes["좌표로 지번 찾음"] = shapes.get("좌표로 지번 찾음", 0) + 1
                elif not probe2:
                    probe2 = "역지오코딩 칸: " + ", ".join(sorted(rr.keys())) if rr else "역지오코딩 빈 응답: " + hide(json.dumps({k: v for k, v in rg.items() if k != "result"}, ensure_ascii=False), secrets + [tok])[:120]
            if not jb:
                if rds and not probe:
                    probe = ", ".join(sorted(rds[0].keys()))
                if rds:   # 왜 못 바꿨는지 모양만 남긴다(지역 코드 길이·지번 유무, 좌표·주소는 안 남김)
                    r0 = rds[0]
                    why = f"leg_cd {len(re.sub(r'[^0-9]', '', str(r0.get('leg_cd', ''))))}자리, 본번 {'있음' if first(r0, MAIN) else '없음'}"
                    shapes[why] = shapes.get(why, 0) + 1
                    if len(samples) < 3:
                        samples.append({k: str(r0.get(k, "")) for k in ("sido_cd", "sgg_cd", "adm_cd", "leg_cd", "ri_cd", "addr_type")})
                else:
                    shapes["결과 없음"] = shapes.get("결과 없음", 0) + 1
                leg, road = re.sub(r"\D", "", first(rds[0], LEG)) if rds else "", road_of(t["주소"])
                if len(leg) < 10 or not road:
                    miss("주소를 지번으로 못 바꿈")
                    no_bld += 1
                    continue
                jb = (leg[:5], leg[5:10], "", "")   # 지번은 모르지만 법정동은 안다 → 도로명으로 찾는다
            sg, bj, bun, ji = jb
            def ask(code):
                return fetch(full(get), BLD + "?" + urllib.parse.urlencode({"serviceKey": key, "sigunguCd": code, "bjdongCd": bj, "platGbCd": "0", "bun": bun,
                                                                      "ji": ji, "numOfRows": 100, "pageNo": 1, "_type": "json"}), secrets, wait=wait)
            txt = ask(sg) if bun else ""
            if LIMITED.search(bld_head(txt) if txt else ""):
                fails.append("건축물대장 하루 호출 한도")
                limited = True
                break
            items = bld_items(txt)
            if bun and not items and sg[:2] in OLD_SIDO:
                txt2 = ask(OLD_SIDO[sg[:2]] + sg[2:])
                if bld_items(txt2):
                    txt, items = txt2, bld_items(txt2)
                    shapes["예전 시도 코드로 찾음"] = shapes.get("예전 시도 코드로 찾음", 0) + 1
            if bun and not items:
                for alt in sorted(next((g for g in ALT_SGG if sg in g), set()) - {sg}):
                    txt2 = ask(alt)
                    if bld_items(txt2):
                        txt, items = txt2, bld_items(txt2)
                        shapes["바뀐 시군구 코드로 찾음"] = shapes.get("바뀐 시군구 코드로 찾음", 0) + 1
                        break
            by_road = False
            if not items and road_of(t["주소"]):
                items, end = by_road_name(ask_page, sorted({sg} | next((g for g in ALT_SGG if sg in g), set()), key=lambda c: c != sg), bj, road_of(t["주소"]), towns, pages, scan)
                if end == "한도":
                    fails.append("건축물대장 하루 호출 한도")
                    limited = True
                    break
                if end == "남김":   # 이번 실행 몫을 다 씀 → 못 찾은 것으로 적지 않고 다음에
                    shapes["도로명 찾기 다음 실행으로"] = shapes.get("도로명 찾기 다음 실행으로", 0) + 1
                    later += 1
                    continue
                if end:   # 키·서버 오류: 못 찾은 것으로 적지 않아 다음에 다시 묻는다
                    why = "건축물대장 빈 응답: " + hide(end, secrets)[:80]
                    shapes[why] = shapes.get(why, 0) + 1
                    no_bld += 1
                    later_on()
                    continue
                by_road = bool(items)
                if by_road:
                    shapes["도로명으로 찾음"] = shapes.get("도로명으로 찾음", 0) + 1
            b, how = pick(items, t["이름"], float(t.get("통계 연면적") or 0))
            how += "(도로명으로 찾음)" if by_road else ""
            if not b:
                why = "건축물대장 빈 응답: " + (hide(bld_head(txt), secrets)[:80] if txt else "지번 모름")
                shapes[why] = shapes.get(why, 0) + 1
                miss("건축물대장에서 못 찾음")
                no_bld += 1
                continue
            tried.pop(t["연결id"], None)
            moved += 1
            y = (b.get("useAprDay") or "")[:4]
            have[t["연결id"]] = {"연결id": t["연결id"], "시도": t["시도"], "시군구": t["시군구"], "이름": t["이름"], "사용승인연도": y,
                                 "경과연수": (today.year - int(y)) if y.isdigit() else "", "연면적㎡": b.get("totArea", ""),
                                 "주용도": b.get("mainPurpsCdNm", ""), "건물 고른 방법": how,
                                 "국가통계 연면적㎡": t.get("통계 연면적") or ""}
        except Exception as e:  # noqa: BLE001
            fails.append(f"{t['연결id']}: {hide(str(e), secrets + [tok])[:120]}")
            later_on()
        time.sleep(0.2 if wait else 0)
    rows = sorted(have.values(), key=lambda r: (r["시도"], r["시군구"], r["이름"]))
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    with open(tp, "w", encoding="utf-8") as f:
        json.dump(dict(sorted((k, v) for k, v in tried.items() if k not in have)), f, ensure_ascii=False, indent=0)
    left = len([t for t in targets if t["연결id"] not in have])
    todo = len([t for t in targets if t["연결id"] not in have and t["주소"] and not tried.get(t["연결id"], {}).get("날짜")])
    state = "주소 변환 확인 필요" if (not rows and probe) else ("성공" if not fails and not later and left == no_addr + no_bld + resting else "일부")
    meta.update({"이번에 물은 관": asked, "아직 안 물은 관": todo, "못 찾아 쉬는 관": resting, "법정동 넘겨 본 쪽": pages[0], "이어서 할까": bool(todo and not limited and (moved or 0 < unreached < UNREACHED)), "이어서 안 닿은 번": unreached, "다시 고른 것": redo, "대상": len(targets), "붙임": len(rows), "주소 없음": no_addr, "건물 못 찾음": no_bld, "실패": fails[:30], "상태": state,
                 "주의": "도로명주소→지번으로 찾은 것이라 한 대지에 여러 동이면 '건물 고른 방법'을 본다. 복합건물·임차 도서관은 건물 전체 연면적일 수 있다."})
    if probe:
        meta["주소 변환 응답 칸"] = probe
    if probe2:
        meta["역지오코딩 확인"] = probe2
    if shapes:
        meta["못 바꾼 모양"] = shapes
        meta["못 바꾼 예(지역 코드만)"] = samples
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"건축물대장: 대상 {len(targets)}, 붙임 {len(rows)}, 실패 {len(fails)}, 상태 {state}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--standard", default="")
    ap.add_argument("--stat", default="", help="국가도서관통계 결과표 폴더(비공개, 저장소 밖). 주소를 여기서 메모리로만 읽는다")
    ap.add_argument("--minutes", type=int, default=40)
    a = ap.parse_args()
    run(standard=a.standard, minutes=a.minutes, stat=a.stat)
