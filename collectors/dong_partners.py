"""읍면동 협력 기관(2026-12-26): 행정동마다 도서관이 찾아가거나 함께할 기관이 몇 곳인가(data/dong_partners). 줄의 열쇠는 읍면동 프로필과 같은 행정기관코드.

  python3 collectors/dong_partners.py --geo <행정동 경계 geojson> --standard ../culture-standard --files ../culture-files [--points <비공개 자리 폴더>] [--gg <비공개 경기 목록 폴더>]

갈래(어느 자료의 어느 줄을 세는가)는 catalog/dong_partners.json, 경계와 이름이 바뀐 동은 catalog/dong_profile.json 에서 읽는다. 망 요청은 하지 않는다.
한 곳을 동에 놓는 차례
  ① 자료에 붙은 행정기관코드(collectors/standard.py 가 좌표를 버리기 전에 붙인 것)
  ② 주소의 읍·면 이름
  ③ 주소로 찾은 자리(collectors/library_points.py 가 SGIS 에 물어 비공개에 둔 것. --points)
원천 자료가 스스로 적은 행정동코드 칸은 쓰지 않는다: 치매안심센터 자료(15138421)는 법정동의 첫 동을 적어 틀린 곳이 많다(정의의 「쓰지 않는 칸」).
경기데이터드림 목록(저장소 "gg", collectors/gg_places.py. 비공개에서 되돌려 --gg 로 읽음)은 경기도만 안다. 다른 갈래의 '메울 목록'이면, 본디 자료로 못 센 경기 시군만 그 목록으로 센다.
빈칸은 0 이 아니라 모르는 값이고 까닭을 '빈칸 까닭' 칸에 적는다. 기관 이름·주소·좌표는 공개 쪽 결과에 적지 않는다. 셈만 둔다.
"""
import argparse
import datetime as dt
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dong_profile as D  # noqa: E402  이름·주소·경계
import unify as U  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join("data", "dong_partners")
CONF = os.path.join("catalog", "dong_partners.json")
NOTE = "자리 주의"


def full_address(a):
    """'경기 부천시 …' → '경기도 부천시 …'. 시도를 줄여 적은 자료도 같은 열쇠가 되게."""
    w = re.sub(r"\s+", " ", (a or "").strip()).split(" ")
    return " ".join([U.norm_sido(w[0]) or w[0]] + w[1:]) if w[0] else ""


def table(kind, standard, files, gg=None):
    if kind["저장소"] == "gg":
        return os.path.join(gg or "", kind["폴더"] + ".csv.gz")
    return os.path.join({"standard": standard, "files": files}[kind["저장소"]], "data", kind["폴더"], "latest.csv.gz")


def about(kind, root, standard, files):
    """원천 표의 meta(기준일·수집일). 경기 목록은 공개 쪽 meta 에 표마다 적혀 있다."""
    if kind["저장소"] == "gg":
        return (D.read_json(os.path.join(root, "data", "gg_places", "meta.json")).get("표") or {}).get(kind["폴더"]) or {}
    return D.read_json(os.path.join(os.path.dirname(table(kind, standard, files)), "meta.json"))


def places_of(kind, standard, files, gg=None):
    """갈래 하나의 기관 목록 [{'주소', '코드'}]. 자료가 아직 없으면 None. 같은 곳이 여러 줄이면 하나로."""
    rows = D.read_csv(table(kind, standard, files, gg))
    if not rows:
        return None
    lack = [c for c in [kind["이름 칸"], *kind["주소 칸"], *[x["칸"] for x in kind.get("고르기", [])]] if c not in rows[0]]
    if lack:
        raise ValueError(f"{kind['이름']}: 자료 {kind['폴더']} 에 칸이 없음 {lack}")
    got = {}
    for r in rows:
        if any(bool(re.search(x["맞음"], r[x["칸"]] or "")) == bool(x.get("빼기")) for x in kind.get("고르기", [])):
            continue
        a = next((full_address(r[c]) for c in kind["주소 칸"] if (r[c] or "").strip()), "")
        n = re.sub(r"\s", "", r[kind["이름 칸"]] or "")
        k = D.address(a)[:2] + (n,) + (() if kind.get("한 곳에 여러 줄") else (D.addr_key(a) or a,))
        t = got.setdefault(k, {})
        p = (a, (r.get("행정기관코드") or "").strip())
        t[p] = t.get(p, 0) + 1
    out = []
    for t in got.values():
        (a, code), n = max(sorted(t.items()), key=lambda x: x[1])
        sure = n * 2 > sum(t.values())   # 한 기관이 주소를 여럿 적었고 어느 하나가 절반을 넘지 못하면 어디인지 모른다
        out.append({"주소": a, "코드": code if sure else "", "모름": not sure})
    return out


def ask_addresses(conf, standard, files):
    """주소로 자리를 찾을 갈래의 주소들(collectors/library_points.py 가 도서관 다음에 묻는다)."""
    out = []
    for k in conf["갈래"]:
        if k.get("주소로 찾기"):
            try:
                out += [a for x in places_of(k, standard, files) or [] if not x["모름"] and not D.address(x["주소"])[2] for a in [D.road_address(x["주소"])] if a]
            except (OSError, EOFError, ValueError, KeyError):   # 협력 기관 자료가 이상해도 도서관 자리는 찾는다
                continue
    return out


def official(root, stat):
    """시군구 통계 → {(시도, 시 단위): 수}. '칸'이면 시군구 프로필의 칸, '항목'이면 그 밑자료(by_sigungu.csv)의 항목."""
    out, item = {}, stat.get("항목")
    for r in D.read_csv(os.path.join(root, "data", "region_profile", "by_sigungu.csv" if item else "profile.csv")):
        if item and r["항목"] != item:
            continue
        v = D.num(r.get("값" if item else stat["칸"]))
        if r["구분"] != "일반구" and v is not None:
            k = D.city(r["시도"], r["시군구"])
            out[k] = out.get(k, 0) + v
    return out


def count(kind, items, dongs, spot, town, new, stat, least):
    """갈래 하나를 센다 → (읍면동마다 수 또는 None, 까닭, 주의, 시 단위 수, 셈)."""
    by_code = {d["행정기관코드"]: i for i, d in enumerate(dongs)}
    cities, urban = {d["시"] for d in dongs}, {d["시"] for d in dongs if d["구분"] == "동"}
    per, total, rest, got = {}, {}, {}, {}
    how = {"자료의 행정기관코드": 0, "주소의 읍·면": 0, "주소로 찾은 자리": 0, "못 놓음": 0, "시군구를 모르는 주소": 0}
    for x in items:
        a = D.address(x["주소"])
        i = by_code.get(x["코드"])
        c = dongs[i]["시"] if i is not None else a[:2]
        if c not in cities:
            how["시군구를 모르는 주소"] += 1
            continue
        total[c] = total.get(c, 0) + 1
        if i is not None:
            how["자료의 행정기관코드"] += 1
            per[i] = per.get(i, 0) + 1
            if dongs[i]["구분"] == "동":
                rest[c], got[c] = rest.get(c, 0) + 1, got.get(c, 0) + 1
            continue
        t = D.dong_name(a[2])
        i = town.get(c + (new.get(c + (t,), t),)) if t and not x["모름"] else None
        if i is not None:
            how["주소의 읍·면"] += 1
            per[i] = per.get(i, 0) + 1
            continue
        rest[c] = rest.get(c, 0) + 1
        s = None if x["모름"] else spot.get(D.addr_key(x["주소"]))
        if s and dongs[s[2]]["시"] == c:
            how["주소로 찾은 자리"] += 1
            got[c] = got.get(c, 0) + 1
            per[s[2]] = per.get(s[2], 0) + 1
        else:
            how["못 놓음"] += 1
    scope, val, why, warn = kind["목록 범위"], [], [], []
    known = lambda c: not isinstance(scope, list) or c[:len(scope)] == tuple(scope)  # noqa: E731  [시도] 나 [시도, 시군구]
    part = scope == "올린 시군구만" or isinstance(scope, list) and len(scope) == 1   # 줄이 없는 시군구는 0 이 아니라 모름
    lo, hi = (kind.get("시군구 통계") or {}).get("견줌", (0, 0))
    for i, d in enumerate(dongs):
        c = d["시"]
        n, r, g, v, w, m = total.get(c, 0), rest.get(c, 0), got.get(c, 0), None, "", ""
        if not known(c):
            w = f"{' '.join(scope)} 자료만 있음"
        elif part and not n:
            w = "이 시군구의 줄이 자료에 없음"
        elif stat is not None and not stat.get(c):
            w = "맞대 볼 시군구 통계가 없음"
        elif stat is not None and not lo <= n / stat[c] <= hi:
            w = f"목록 {n}곳이 시군구 통계 {stat[c]:.0f}곳과 크게 다름"
        elif r and g / r < least and (d["구분"] == "동" or c not in urban):   # 주소에 읍·면이 없는 줄은 동에 있는 곳으로 본다. 동이 없는 군이면 어느 읍·면인지 모른다
            w = f"시군구 {n}곳 가운데 {r - g}곳의 자리를 모름"
        else:
            v = per.get(i, 0)
            if g < r and (d["구분"] == "동" or c not in urban):
                m = f"시군구 {n}곳 가운데 {r - g}곳의 자리를 몰라 실제로는 더 있을 수 있음"
        val.append(v)
        why.append(w)
        warn.append(m)
    whole = {c: n for c, n in total.items() if known(c)}
    if scope == "전국":
        whole = {c: total.get(c, 0) for c in cities}
    return val, why, warn, whole, {"목록": len(items), "시군구 수": len(total), **how}


def fill(got, more, dongs):
    """본디 목록으로 못 센 시군구를 다른 목록으로 메운다. 두 목록을 한 시군구 안에서 섞지 않으려고 시군구째로, 다른 목록이 다 셀 수 있는 곳만."""
    (val, why, warn, whole, n), (v2, _, w2, whole2, n2) = got, more
    hole, bad = ({d["시"] for d, x in zip(dongs, v) if x is None} for v in (val, v2))
    use = hole - bad
    for i, d in enumerate(dongs):
        if d["시"] in use:
            val[i], why[i], warn[i] = v2[i], "", w2[i]
    whole.update({c: whole2.get(c, 0) for c in use})
    return val, why, warn, whole, {**n, "메운 시군구": sorted(" ".join(c) for c in use), "메운 목록": n2}


def build(root, geo, standard, files, conf, dong_conf, points=None, gg=None):
    dongs = D.load_dongs(geo, D.read_csv(os.path.join(root, "data", "codes", "sigungu.csv")), dong_conf)
    spot = D.load_points(points, D.Places(dongs))[0] if points else {}
    town = {d["시"] + (d["이름"],): i for i, d in enumerate(dongs) if d["구분"] != "동"}
    new = {(a, b, D.dong_name(x)): D.dong_name(y) for a, b, x, y in dong_conf["이름만 바뀐 동"]["목록"]}
    done, wait = [], []

    def one(k, items):
        stat = official(root, k["시군구 통계"]) if k.get("시군구 통계") else None
        return count(k, items, dongs, spot, town, new, stat, conf["적어도 덮는 비율"])
    for k in conf["갈래"]:
        items = places_of(k, standard, files, gg)
        k2 = {**k, "고르기": [], "시군구 통계": None, **k["메울 목록"]} if k.get("메울 목록") else None
        more = places_of(k2, standard, files, gg) if k2 else None
        if items is None and more is None:
            wait.append({"칸": f"{k['이름']} 수({k['단위']})", "까닭": f"원천 {k['번호']} 을 아직 받지 못함", "채우려면": f"{ {'standard': 'standard', 'files': 'file-bulk', 'gg': 'gg(only 에 places)'}[k['저장소']]} 수집이 받으면 저절로 생긴다"})
            continue
        got, m = one(k, items or []), about(k, root, standard, files)
        if more is not None:
            got = fill(got, one(k2, more), dongs)
            if got[4]["메운 시군구"]:   # 어느 시군구를 무엇으로 셌는지 칸 설명에 남긴다
                m2 = about(k2, root, standard, files)
                m = {"기준일": f"{when(m)}. 메운 목록 {when(m2)}"}
                k = {**k, "원천": f"{k['원천']}, {k2['원천']}", "주의": f"{k['주의']}. 이 자료로 못 센 {', '.join(got[4]['메운 시군구'])} 은(는) {k2['원천']} 로 셈({k2['주의']})"}
        done.append((k, got, m))
    if not done:
        raise ValueError("셀 자료가 하나도 없음")
    return dongs, done, wait, len(spot)


def when(m):
    return m.get("기준일") or (f"수집 {m['수집일']}(기관마다 기준일이 다름)" if m.get("수집일") else "없음")


def run(geo, standard, files, root=ROOT, conf=None, dong_conf=None, today=None, log=print, points=None, gg=None):
    conf = conf or D.read_json(os.path.join(root, CONF))
    dong_conf = dong_conf or D.read_json(os.path.join(root, "catalog", "dong_profile.json"))
    d = os.path.join(root, OUT)
    old = D.read_json(os.path.join(d, "meta.json"))

    def stop(why):
        log(f"::warning::읍면동 협력 기관을 쓰지 않음(앞선 표를 그대로 둠): {why}")
        return {}

    if not geo or not os.path.exists(geo) or D.sha(geo) != dong_conf["경계"]["sha256"]:
        return stop("행정동 경계 파일이 없거나 정의의 sha256 과 다름")
    if old.get("찾은 자리") and not (points and os.path.exists(os.path.join(points, "addresses.csv.gz"))):   # 하루는 셌다가 하루는 빈칸으로 뒤집히지 않게
        return stop("주소로 찾은 자리(비공개)를 되돌리지 못함")
    lists = sorted({x["폴더"] for k in conf["갈래"] for x in (k, k.get("메울 목록") or {}) if x.get("저장소") == "gg" and os.path.exists(table(x, standard, files, gg))})
    if set(old.get("경기 목록") or []) - set(lists):
        return stop("경기도 기관 목록(비공개)을 되돌리지 못함")
    try:
        dongs, done, wait, n_spot = build(root, geo, standard, files, conf, dong_conf, points, gg)
    except (OSError, EOFError, ValueError, KeyError) as e:
        return stop(f"{type(e).__name__} {e}")
    rows = [{k: x[k] for k in D.KEYS} for x in dongs]
    whys, warns, cols, whole, desc, tally = [[] for _ in rows], [[] for _ in rows], [], [], [], {}
    for k, (val, why, warn, total, n), m in done:
        a, b = f"{k['이름']} 수({k['단위']})", f"시군구 {k['이름']} 수({k['단위']})"
        cols.append(a)
        whole.append(b)
        for i, r in enumerate(rows):
            r[a] = "" if val[i] is None else str(val[i])
            r[b] = str(total.get(dongs[i]["시"], ""))
            if why[i]:
                whys[i].append(f"{k['이름']}: {why[i]}")
            if warn[i]:
                warns[i].append(f"{k['이름']}: {warn[i]}")
        tally[k["이름"]] = {**n, **{x: k[x] for x in ("전국 통계", "경기 통계") if k.get(x)}}
        for c, 뜻, 셈 in ((a, k["뜻"], "기관 목록을 행정동에 놓아 셈"), (b, f"그 읍면동이 든 시군구 전체의 {k['이름']} 수(일반구는 시로 합침)", "기관 목록을 주소의 시군구로 셈")):
            v = [r[c] for r in rows]
            have = [float(x) for x in v if x != ""]
            desc.append({"칸": c, "분류": k["분류"], "단위": k["단위"], "뜻": 뜻, "셈": 셈, "기준일": when(m), "원천": k["원천"], "원천 주소": k["원천 주소"],
                         "이용조건": k["이용조건"], "값 있는 곳 수": len(have), "빈칸 수": len(v) - len(have), "0인 곳 수": sum(x == 0 for x in have), "가운데값": D.cell(statistics.median(have), 1) if have else "",
                         "부천 값 있는 곳 수": sum(1 for r in rows if r[c] != "" and r["시군구"].startswith("부천시")), "주의": k["주의"]})
    for i, r in enumerate(rows):
        r[NOTE], r[D.WHY] = "; ".join(warns[i]), "; ".join(whys[i])
    desc.sort(key=lambda x: (cols + whole).index(x["칸"]))   # 표의 칸 차례대로
    os.makedirs(d, exist_ok=True)
    U.write_csv(os.path.join(d, "partners.csv"), rows, D.KEYS + cols + whole + [NOTE, D.WHY])
    U.write_csv(os.path.join(d, "columns.csv"), desc, D.COLS)
    out = {n: {"줄": k, "지문": D.sha(os.path.join(d, n))[:16]} for n, k in (("partners.csv", len(rows)), ("columns.csv", len(desc)))}
    made = today or dt.date.today().isoformat()
    if {k: v["지문"] for k, v in (old.get("파일") or {}).items()} == {k: v["지문"] for k, v in out.items()} and not today:
        made = old.get("수집일") or made   # 표가 그대로면 날짜도 그대로
    b = dong_conf["경계"]
    meta = {
        "자료": "읍면동 협력 기관 수(찾아가는 도서관이 함께할 곳)", "세분화 칸": "지역 기초",
        "원천": done[0][0]["원천 주소"], "원천 모두": ", ".join(k["원천"] for k, _, _ in done) + ", 통계청 SGIS 행정동 경계(칸마다 columns.csv)",
        "정의": CONF.replace(os.sep, "/"), "만든 방법": "collectors/dong_partners.py. 기관 목록을 자료의 행정기관코드 → 주소의 읍·면 이름 → 주소로 찾은 자리 차례로 지금 행정동에 놓아 셈",
        "수집일": made, "기준일": f"경계 {b['기준일']}, 기관 목록은 칸마다 columns.csv",
        "이용조건": "출처 표시. 원천은 모두 이용허락범위 제한 없음·공공누리 제1유형(어린이집은 경기데이터드림 약관의 출처표시)이고, 경계 가공물은 CC BY 4.0. 가공한 표임을 함께 적는다",
        "경계": {k: b[k] for k in ("판", "기준일", "주소", "sha256", "원천", "이용조건", "출처 표기")},
        "상태": "일부" if wait or any(n["못 놓음"] for n in tally.values()) else "성공", "건수": len(rows), "시군구 수": len({r["시군구코드"] for r in rows}), "파일": out,
        "찾은 자리": n_spot, "경기 목록": lists, "갈래마다": tally, "기다리는 칸": wait + conf["기다리는 칸"],
        "읽는 법": ["빈칸은 0이 아니라 모르는 값이다. 까닭은 '빈칸 까닭' 칸에, 덜 셌을 수 있는 곳은 '자리 주의' 칸에 있다",
                 "'시군구 … 수'는 동에 놓지 못한 곳까지 든 시군구 전체의 수다. 인천 원도심·서구처럼 2026년에 구를 다시 나눈 곳은 옛 중구·동구·서구를 한 묶음으로 센다",
                 "기관 이름·주소·자리는 싣지 않는다. 어느 기관인지는 원천 주소에서 본다",
                 "동에 기관이 있다는 뜻이지 도서관과 협력하고 있다는 뜻이 아니다"]}
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"읍면동 협력 기관: {len(rows)}줄 · 갈래 {len(done)} · 기다리는 칸 {len(meta['기다리는 칸'])}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--geo", required=True, help="행정동 경계 geojson(catalog/dong_profile.json 의 주소에서 받은 것)")
    ap.add_argument("--standard", default=os.path.join(ROOT, "..", "culture-standard"))
    ap.add_argument("--files", default=os.path.join(ROOT, "..", "culture-files"))
    ap.add_argument("--points", default="", help="비공개에서 되돌린 자리 폴더(data/library_points)")
    ap.add_argument("--gg", default="", help="비공개에서 되돌린 경기도 기관 목록 폴더(data/gg_places)")
    a = ap.parse_args()
    run(a.geo, a.standard, a.files, points=a.points, gg=a.gg)
