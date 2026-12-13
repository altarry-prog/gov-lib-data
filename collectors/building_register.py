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


def load_targets(root, standard):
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
    out = []
    for r in csv.DictReader(open(lp, encoding="utf-8-sig")):
        a = addr.get((r.get("시군구", ""), r.get("표준데이터 이름", ""))) or ""
        w = want.get((r.get("시군구", ""), r.get("이름", "")), ("", 0.0))[1]
        out.append({"연결id": r["연결id"], "시도": r.get("시도", ""), "시군구": r.get("시군구", ""), "이름": r.get("이름", ""), "주소": a, "통계 연면적": w})
    return out


def run(out=OUT, root=ROOT, standard=None, key=None, skey=None, ssecret=None, get=http_get, minutes=40, today=None, log=print, wait=3, targets=None):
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
    targets = targets if targets is not None else load_targets(root, standard)
    t0, fails, probe, no_addr, no_bld = time.time(), [], "", 0, 0
    shapes, samples, probe2 = {}, [], ""
    tok = ""
    try:
        d = json.loads(fetch(get, SGIS + "auth/authentication.json?" + urllib.parse.urlencode({"consumer_key": skey, "consumer_secret": ssecret}), secrets, wait=wait))
        tok = (d.get("result") or {}).get("accessToken", "")
    except Exception as e:  # noqa: BLE001
        fails.append(f"SGIS 인증: {e}")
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
        if time.time() - t0 > minutes * 60:
            fails.append("시간 다 됨")
            break
        if no_bld >= 30 and len(have) == 0:   # 하나도 못 붙이면 30건에서 멈춘다(원인 고친 뒤 다시, 호출 아끼기)
            fails.append("30건 연달아 못 붙여 멈춤")
            break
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
                no_bld += 1
                continue
            sg, bj, bun, ji = jb
            def ask(code):
                return fetch(get, BLD + "?" + urllib.parse.urlencode({"serviceKey": key, "sigunguCd": code, "bjdongCd": bj, "platGbCd": "0", "bun": bun,
                                                                      "ji": ji, "numOfRows": 100, "pageNo": 1, "_type": "json"}), secrets, wait=wait)
            txt = ask(sg)
            items = bld_items(txt)
            if not items and sg[:2] in OLD_SIDO:
                txt2 = ask(OLD_SIDO[sg[:2]] + sg[2:])
                if bld_items(txt2):
                    txt, items = txt2, bld_items(txt2)
                    shapes["예전 시도 코드로 찾음"] = shapes.get("예전 시도 코드로 찾음", 0) + 1
            if not items:
                for alt in sorted(next((g for g in ALT_SGG if sg in g), set()) - {sg}):
                    txt2 = ask(alt)
                    if bld_items(txt2):
                        txt, items = txt2, bld_items(txt2)
                        shapes["바뀐 시군구 코드로 찾음"] = shapes.get("바뀐 시군구 코드로 찾음", 0) + 1
                        break
            b, how = pick(items, t["이름"], float(t.get("통계 연면적") or 0))
            if not b:
                why = "건축물대장 빈 응답: " + hide(bld_head(txt), secrets)[:80]
                shapes[why] = shapes.get(why, 0) + 1
                no_bld += 1
                continue
            y = (b.get("useAprDay") or "")[:4]
            have[t["연결id"]] = {"연결id": t["연결id"], "시도": t["시도"], "시군구": t["시군구"], "이름": t["이름"], "사용승인연도": y,
                                 "경과연수": (today.year - int(y)) if y.isdigit() else "", "연면적㎡": b.get("totArea", ""),
                                 "주용도": b.get("mainPurpsCdNm", ""), "건물 고른 방법": how,
                                 "국가통계 연면적㎡": t.get("통계 연면적") or ""}
        except Exception as e:  # noqa: BLE001
            fails.append(f"{t['연결id']}: {hide(str(e), secrets + [tok])[:120]}")
        time.sleep(0.2 if wait else 0)
    rows = sorted(have.values(), key=lambda r: (r["시도"], r["시군구"], r["이름"]))
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    left = len([t for t in targets if t["연결id"] not in have])
    state = "주소 변환 확인 필요" if (not rows and probe) else ("성공" if not fails and left == no_addr + no_bld else "일부")
    meta.update({"다시 고른 것": redo, "대상": len(targets), "붙임": len(rows), "주소 없음": no_addr, "건물 못 찾음": no_bld, "실패": fails[:30], "상태": state,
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
    ap.add_argument("--minutes", type=int, default=40)
    a = ap.parse_args()
    run(standard=a.standard, minutes=a.minutes)
