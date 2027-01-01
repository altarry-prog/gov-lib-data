"""시군구 프로필(2026-12-25): 도서관 기획자가 우리 시와 이웃·비슷한 시를 바로 견주는 표.

  python3 collectors/region_profile.py --need            # KOSIS 원본을 새로 받아야 하면 0, 아니면 1 로 끝남
  python3 collectors/region_profile.py --tar <묶음>       # 1) KOSIS 표를 한 틀로 편다(비공개 Release 의 data_kosis.tar.gz 를 그대로 읽음)
  python3 collectors/region_profile.py [--standard ../culture-standard]   # 2) 시군구 한 줄 프로필, 3) 닮은 시군구

정의는 catalog/region_profile.json 하나에서 정한다(칸 이름·뜻·위아래 값·주의). 망 요청은 하지 않는다.
결과(data/region_profile/):
- by_sigungu.csv        : KOSIS e-지방지표와 고른 총조사 표의 시군구 값, 표마다 가장 가까운 해(긴 표. unify 가 시군구 한 표에 이어 붙임)
- by_sigungu_before.csv : 같은 모양, 5년 전 값
- profile.csv           : 시군구 한 줄, 칸 70여 개. '구분'이 일반구인 줄은 시 줄 안에 든 구라 함께 더하지 않는다
- columns.csv           : profile.csv 칸마다 뜻·단위·셈·분모·기준일·원천·덮는 시군구 수·가운데값·주의
- peers.csv             : 시군구마다 가장 닮은 열 곳(모든 시군구에서, 같은 종류끼리)
- meta.json
빈칸은 0 이 아니라 값이 없는 것이다. 표 하나가 깨지면 그 표만 앞선 값을 그대로 두고 나머지를 계속한다.
"""
import argparse
import csv
import datetime as dt
import glob
import gzip
import hashlib
import io
import json
import math
import os
import re
import statistics
import sys
import tarfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402  표준데이터 줄의 지역 읽기
import indicators as I  # noqa: E402  인천 묶음 이름
import kosis_culture as K  # noqa: E402  e-지방지표 표 이름 알아보기
import unify as U  # noqa: E402  시군구 코드·이름 맞추기

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
VERSION = 1   # 표를 펴는 방법을 바꾸면 올린다(원본을 다시 받아 편다)
LONG = ["시도", "시군구", "시군구코드", "구분", "지표", "항목", "단위", "값", "기준일", "표ID", "원천", "비고"]
SIDO = set(U.SIDO_ALIAS.values()) | set(U.MERGED)
RENAMED = {("인천광역시", "남구"): "미추홀구", ("경기도", "여주군"): "여주시", ("충청남도", "당진군"): "당진시",
           ("부산광역시", "진구"): "부산진구", ("경상남도", "통합창원시"): "창원시", ("충청북도", "통합청주시"): "청주시"}   # 이름만 바뀐 곳·표에 따라 달리 적는 곳
NOT_PLACE = {"전국", "합계", "계", "소계", "동부", "읍부", "면부"}


# 표준데이터에서 같은 줄로 볼 칸(2026-12-28). 첫 묶음은 모두 같아야 하고, 둘째 묶음(주소)은 하나라도 같으면 된다. 주소가 없는 줄은 같다고 보지 않는다
SAME = {"lifelong-facility": (("FLCT_NM",), ("LCTN_ROAD_NM_ADDR", "LCTN_LOTNO_ADDR")), "city-park": ((), ("RDNMADR", "LNMADR")),   # 공원은 이름을 줄여 다시 올린 곳이 많아(신촌공원 → 신촌) 번지가 같으면 같은 공원으로 본다
        "heat-shelter": (("SHLTR_NM",), ("RDNMADR", "LNMADR")), "festival": (("FSTVL_NM", "FSTVL_START_DATE"), ()),
        "lifelong-lecture": (("LCTRE_NM", "EDC_START_DAY", "EDC_START_TIME", "OPER_DAY", "EDC_PLACE"), ())}


def old_name(sido, sgg):
    """합쳐지거나 옮겨 가기 전의 이름인가(광주광역시·전라남도, 경상북도 군위군). 새 이름으로 다시 올리고 옛 줄을 지우지 않은 자료가 있다."""
    return U.norm_sido(sido) in U.MERGED or (U.norm_sido(sido), sgg) == ("경상북도", "군위군")


def squash(s):
    return re.sub(r"[\s()·\-,.\[\]]", "", s or "")


def same_keys(r, did):
    """줄 하나를 알아보는 열쇠들. 하나라도 같으면 같은 줄이다."""
    must, addr = SAME[did]
    if must and not squash(r.get(must[0])):
        return []
    base = tuple(squash(r.get(c)) for c in must)
    if not addr:
        return [base]
    out = []
    for c in addr:   # 시도·시군구를 떼고 괄호 앞까지
        a = squash(" ".join((r.get(c) or "").split()[2:]).split("(")[0])
        if a and (must or re.search(r"\d", a)):   # 주소만으로 볼 때는 번지까지 있어야 한다
            out.append(base + (c, a))
    return out


def moved_place(sido, sgg):
    """이름이 바뀌어 두 번 올린 자료가 있을 수 있는 곳(광주·전남 전체와 군위군)."""
    return U.norm_sido(sido) in set(U.MERGED) | set(U.MERGED.values()) or sgg == "군위군"


def twice(rows, did, codes):
    """{시군구코드: 겹쳐 실린 줄 수}. 옛 이름·새 이름, 올린 기관(광주광역시와 전남광주통합특별시가 같은 목록을 따로 올림)이 다른 묶음끼리만 견주고,
    한 묶음 안에서 되풀이되는 줄은 그대로 센다. 이름이 바뀐 곳(광주·전남, 군위군) 밖은 보지 않는다."""
    sets = {}
    for r in rows:
        sd, sg = ca.region_of(r)
        sd = U.norm_sido(sd)
        sg = U.norm_sgg(sd, sg)
        c = codes.code(sd, sg) if moved_place(sd, sg) else ""
        if c:
            sets.setdefault(c, {}).setdefault((old_name(sd, sg), squash(r.get("INSTT_NM"))), []).append(r)
    out = {}
    for c, groups in sets.items():
        at, n, cut = {}, 0, 0   # 지금까지 센 줄의 열쇠 → 번호
        for g in sorted(groups, key=lambda g: (g[0], g[1])):   # 새 이름으로 올린 것부터
            used, new = set(), []
            for r in groups[g]:
                keys = same_keys(r, did)
                i = next((i for k in keys for i in at.get(k, ()) if i not in used), None)
                if i is None:
                    i, n = n, n + 1
                else:
                    cut += 1
                used.add(i)
                new += [(k, i) for k in keys]
            for k, i in new:
                if i not in at.setdefault(k, []):
                    at[k].append(i)
        if cut:
            out[c] = cut
    return out


def num(x):
    """KOSIS 는 없음 '-', 가림 'X'·'*', 미상 '…' 을 쓴다. 숫자가 아니면 없는 값(0 이 아님)."""
    try:
        v = float(str(x).replace(",", "").strip())
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def read_csv(p):
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_json(p):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_json(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def digest(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def kind(name):
    if name == "세종특별자치시":
        return "세종"
    if " " in name:
        return "일반구"
    if name in ("제주시", "서귀포시"):
        return "행정시"
    return {"시": "시", "군": "군"}.get(name[-1:], "자치구")


# ── 1) KOSIS 표를 한 틀로 ──

def regions(names, codes):
    """{지역 분류값: 이름} → {분류값: (시도, 시군구, 시군구코드)}. 시도·동부·읍부 같은 줄은 뺀다.
    KOSIS 분류값은 '시도 두 자리 + 시군구'이고 일반구는 시 번호에 이어 붙는다(31050 부천시 → 31051 또는 3105011 원미구)."""
    sido = {c: U.norm_sido(n) for c, n in names.items() if U.norm_sido(n) in SIDO}
    out, city = {}, {c for c, n in names.items() if n.strip().endswith("시") and c not in sido}
    sejong = max((c for c, s in sido.items() if s == "세종특별자치시"), key=len, default=None)   # 세종은 시도 줄이 곧 시군구. '29' 와 '29010 세종시' 가 함께 있으면 하나만
    if sejong is not None:
        out[sejong] = ("세종특별자치시", "세종특별자치시", codes.code("세종특별자치시", "세종특별자치시"))
    for c, n in names.items():
        n = re.sub(r"\s+", " ", n.strip())
        if c in sido or n in NOT_PLACE:
            continue
        glued = re.fullmatch(r"(\S+?시)(\S+구)", n)   # '수원시장안구'처럼 붙여 적은 표(등록장애인)
        if glued and " ".join(glued.groups()) in codes.unique:
            n = " ".join(glued.groups())
        first, _, rest = n.partition(" ")
        if rest and U.norm_sido(first) in SIDO:   # '부산광역시 중구'
            sd, n = U.norm_sido(first), rest
        else:
            up = max((s for s in sido if c.startswith(s)), key=len, default=None)
            sd = sido[up] if up is not None else next((k[0] for k in codes.by if k[1] == n and n in codes.unique), "")
        if not sd:
            continue
        if n.endswith("구") and " " not in n:
            up = max((p for p in city if p != c and (c.startswith(p) or (len(c) == len(p) and c[:-1] == p[:-1] and p.endswith("0")))), key=len, default=None)
            if up is not None:
                n = f"{names[up].strip()} {n}"
        now = RENAMED.get((sd, n), n)
        out[c] = (sd, now, codes.code(sd, U.LEGACY.get((sd, now), now)))
    return out


def region_col(rows, codes):
    """어느 분류 칸(C1·C2…)이 지역인가: 코드 붙는 시군구가 가장 많은 칸."""
    best = (0, "", {})
    for c in ("C1", "C2", "C3", "C4"):
        if c not in rows[0]:
            continue
        got = regions({r[c]: r[c + "_NM"] for r in rows if r.get(c)}, codes)
        n = sum(1 for v in got.values() if v[2] and v[1] != "세종특별자치시")
        if n > best[0]:
            best = (n, c, got)
    return best


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"＜br＞|<br\s*/?>", " ", s or "", flags=re.I)).strip()


def unfold(rows, table, conf, codes, gap=5):
    """표 하나 → (가장 가까운 해 줄, gap 년 전 줄, 셈). 시군구가 없는 표는 빈 목록."""
    n, rc, place = region_col(rows, codes) if rows else (0, "", {})
    if n < 5:
        return [], [], {"상태": "시군구 없음"}
    pick = {k: re.compile(v) for k, v in (conf.get("고르기") or {}).items()}
    dims = [c for c in ("C1", "C2", "C3", "C4") if c != rc and c in rows[0] and c + "_NM" != conf.get("비고 칸")]
    name = conf.get("이름") or clean(re.split(r"\(", table["표이름"])[0])
    keep, hidden, unknown = [], 0, set()
    for r in rows:
        if r.get(rc) not in place or any(not p.fullmatch((r.get(k) or "").strip()) for k, p in pick.items()):
            continue
        v = num(r.get("DT"))
        if v is None:
            hidden += 1
            continue
        keep.append((r, v))
    many = {c for c in dims if len({r[c] for r, _ in keep}) > 1}
    by_item = {}
    for r, v in keep:
        item = f"{name}: " + " · ".join([clean(r["ITM_NM"])] + [clean(r[c + "_NM"]) for c in dims if c in many])
        by_item.setdefault(item, {}).setdefault(r["PRD_DE"], []).append((r, v))
    now, before = [], []
    for item, years in by_item.items():
        most = max(len(x) for x in years.values())
        last = max(y for y, x in years.items() if len(x) * 2 >= most)   # 몇 곳만 먼저 나온 해는 아직 쓰지 않는다
        past = str(int(last) - gap) if len(last) == 4 else ""
        for year, out in ((last, now), (past, before)):
            seen = {}
            for r, v in years.get(year, []):
                sd, sg, code = place[r[rc]]
                if not code:
                    unknown.add(f"{sd} {sg}")
                note = [conf["비고"]] if conf.get("비고") else []
                if conf.get("비고 칸"):
                    note.append(r.get(conf["비고 칸"], ""))
                if (sd, sg) in U.LEGACY:
                    note.append("2026 개편 앞의 구")
                row = {"시도": sd, "시군구": sg, "시군구코드": code, "구분": kind(sg), "지표": name, "항목": item, "단위": clean(r.get("UNIT_NM")),
                       "값": r["DT"].strip(), "기준일": year, "표ID": table["표ID"], "원천": f"KOSIS {table.get('기관', '')} 「{table.get('통계명', '')}」", "비고": " · ".join(note)}
                k = (sd, sg)
                if k in seen:   # 같은 칸이 단위만 달리 두 번 오는 표가 있다(값이 다르면 앞의 것을 두고 적는다)
                    if num(seen[k]["값"]) != v:
                        raise ValueError(f"한 곳에 값이 둘: {item} {year} {sd} {sg}")
                    seen[k]["단위"] = seen[k]["단위"] or row["단위"]
                    continue
                seen[k] = row
                out.append(row)
    if not now:
        raise ValueError("고른 줄이 없음")
    st = {"상태": "성공", "표이름": table["표이름"], "기준일": max(r["기준일"] for r in now), "줄": len(now), "5년 전 줄": len(before), "시군구 수": len({r["시군구코드"] for r in now if r["구분"] != "일반구"}),
          "없거나 가린 값": hidden}
    if unknown:
        st["코드 못 붙인 곳"] = sorted(unknown)
    return now, before, st


def wanted(root, conf):
    extra = (conf.get("KOSIS") or {}).get("표") or {}
    hope = [w["지표"] for w in (conf.get("기다리는 칸") or {}).get("칸") or []]   # 통계명에 원래 조사 이름이 적힌 e-지방지표(INH_…)도 편다(2027-01-01)
    return {f"{t['기관코드']}_{t['표ID']}": t for t in read_csv(os.path.join(root, "data", "kosis", "tables.csv"))
            if t["표ID"].startswith("DT_1YL") or t.get("통계명") == K.REGION_STAT or t["표ID"] in extra
            or (t["기관코드"] == K.REGION_ORG and any(K.is_region(h, t.get("표이름"), t.get("통계명")) for h in hope))}


def fingerprint(root, conf):
    """우리가 쓰는 표의 받은 날·줄 수와 고르는 규칙. 이것이 그대로면 93MB 묶음을 다시 받지 않는다."""
    want = wanted(root, conf)
    st = sorted((r["기관코드"], r["표ID"], r["받은날"], r["줄"]) for r in read_csv(os.path.join(root, "data", "kosis", "_state.csv"))
                if f"{r['기관코드']}_{r['표ID']}" in want and r["상태"] == "성공")
    return hashlib.sha256(json.dumps([VERSION, conf.get("KOSIS"), st], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def out_dir(root):
    return os.path.join(root, "data", "region_profile")


def need(root, conf):
    d = out_dir(root)
    return not os.path.exists(os.path.join(d, "by_sigungu.csv")) or (read_json(os.path.join(d, "meta.json")).get("KOSIS") or {}).get("지문") != fingerprint(root, conf)


def tar_tables(path, want):
    """묶음을 풀지 않고 필요한 표만 하나씩 읽는다: (이름, 줄들 또는 오류)."""
    with tarfile.open(path, "r|gz") as t:
        for m in t:
            k = os.path.basename(m.name)[:-4]
            if not m.isfile() or not m.name.endswith(".csv") or k not in want or os.path.basename(os.path.dirname(m.name)) != "tables":
                continue
            raw = t.extractfile(m).read()
            try:
                yield k, list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
            except (UnicodeDecodeError, csv.Error) as e:
                yield k, e


def run_kosis(tar, root=ROOT, conf=None, today=None, log=print):
    conf = conf or read_json(os.path.join(root, "catalog", "region_profile.json"))
    d = out_dir(root)
    os.makedirs(d, exist_ok=True)
    codes = U.Codes(U.build_codes(root))
    k = conf.get("KOSIS") or {}
    want, gap = wanted(root, conf), k.get("과거 간격(년)", 5)
    got, state, whole = {}, {}, True
    try:
        for key, rows in tar_tables(tar, want):
            t = want[key]
            try:
                if isinstance(rows, Exception):
                    raise rows
                if not rows:
                    raise ValueError("빈 표")
                now, before, st = unfold(rows, t, (k.get("표") or {}).get(t["표ID"], {}), codes, gap)
                got[t["표ID"]] = (now, before)
            except Exception as e:  # noqa: BLE001  표 하나가 깨져도 나머지는 계속
                st = {"상태": "실패", "까닭": f"{type(e).__name__}: {e}"[:160]}
                log(f"::warning::{key} 펴지 못함: {st['까닭']}")
            state[t["표ID"]] = dict(st)
    except (OSError, EOFError, tarfile.TarError) as e:   # 묶음이 없거나 가운데서 끊김(망 오류)
        whole = False
        log(f"::warning::KOSIS 묶음을 끝까지 못 읽음: {type(e).__name__} {e}")
    meta = read_json(os.path.join(d, "meta.json"))
    ok = {r["표ID"] for r in read_csv(os.path.join(root, "data", "kosis", "_state.csv")) if r["상태"] == "성공"}
    for t in want.values():
        if t["표ID"] not in state and t["표ID"] in ok:
            state[t["표ID"]] = {"상태": "실패", "까닭": "묶음에서 못 읽음"}
    old = {n: read_csv(os.path.join(d, n)) for n in ("by_sigungu.csv", "by_sigungu_before.csv")}
    was = (meta.get("KOSIS") or {}).get("표") or {}
    have = {r["표ID"] for r in old["by_sigungu.csv"]} | {t for t, s in was.items() if s.get("상태") == "시군구 없음"}
    bad = sorted(t for t, s in state.items() if s["상태"] == "실패")
    for t in set(bad) & have:   # 앞서 편 값이 남아 있는 표
        state[t] = {**was.get(t, {}), "상태": "앞선 값" if was.get(t, {}).get("상태") != "시군구 없음" else "시군구 없음", "이번에 못 편 까닭": state[t]["까닭"]}
    for i, n in enumerate(old):   # 못 편 표는 앞선 값을 그대로 둔다. 묶음을 끝까지 못 읽었으면 안 나온 표도
        rows = [r for v in got.values() for r in v[i]]
        rows += [r for r in old[n] if r["표ID"] not in got and (not whole or r["표ID"] in bad)]
        if rows or not old[n]:
            rows.sort(key=lambda r: (r["표ID"], r["항목"], r["시군구코드"], r["시도"], r["시군구"]))
            U.write_csv(os.path.join(d, n), rows, LONG)
    meta["KOSIS"] = {"편 날": today or dt.date.today().isoformat(), "지문": fingerprint(root, conf) if whole and not bad else "", "표": state,
                     "아직 안 받은 표": sorted(t["표이름"] for t in want.values() if t["표ID"] not in ok)}
    write_json(os.path.join(d, "meta.json"), meta)
    log(f"KOSIS 시군구 표 {sum(1 for v in got.values() if v[0])}개 폄, 못 폄 {len(bad)}")
    return meta["KOSIS"]


# ── 2) 시군구 한 줄 프로필 ──

def units(code_rows):
    """줄이 될 지역: {코드: {시도, 시군구, 구분, 든 코드}}. 인천 제물포·영종, 서해·검단은 지난 해 통계가 옛 구로만 있어 indicators.py 와 같은 묶음 한 줄."""
    out, group, first = {}, {}, {}
    for r in code_rows:
        sd, sg, code = r["시도"], r["시군구"], r["시군구코드"]
        g = I.POP_GROUP.get((I.sido(sd), sg))
        if g:
            lead = first.setdefault(g, code)
            group[code] = lead
            if lead in out:
                out[lead]["든 코드"] += "·" + code
                continue
            sg = g[1]
        out[code] = {"시도": sd, "시군구": sg, "시군구코드": code, "구분": "자치구" if g else kind(sg), "든 코드": code}
    return out, group


class Data:
    """칸 정의의 '갈래|자료|항목' 글을 {코드: 값} 으로 읽는다. 값과 함께 기준(언제)과 원천을 돌려준다."""

    def __init__(self, root, codes, us, group, standard=""):
        self.root, self.codes, self.units, self.group, self.memo = root, codes, us, group, {}
        self.standard, self.once = standard, {}   # 원표가 있는 곳(culture-standard), 두 번 실린 줄을 뺀 기록
        self.named = {(I.sido(u["시도"]), u["시군구"]): c for c, u in us.items()}
        self.long = {n: {} for n in ("", " 5년전")}
        for n, f in (("", "by_sigungu.csv"), (" 5년전", "by_sigungu_before.csv")):
            for r in read_csv(os.path.join(out_dir(root), f)):
                self.long[n].setdefault(r["표ID"], []).append(r)
        self.wide = None
        self.members = {}   # 묶음 줄 코드 → 그 묶음을 다 채우는 구 이름들(옛 구들, 새 구들)
        for table in (I.LIB_GROUP, I.POP_GROUP):
            for g in set(table.values()):
                if g in self.named:
                    self.members.setdefault(self.named[g], []).append({k[1] for k, v in table.items() if v == g})

    def unit(self, sido, sgg):
        sido, sgg = U.norm_sido(sido), re.sub(r"\s+", " ", (sgg or "").strip())
        if sido == "세종특별자치시":
            sgg = sido
        if not sgg:
            return ""
        c = self.named.get((I.sido(sido), sgg)) or self.codes.code(sido, U.LEGACY.get((sido, sgg), sgg))
        return self.group.get(c, c)

    def parent(self, code):
        u = self.units.get(code)
        return self.codes.by.get((u["시도"], u["시군구"].split(" ")[0]), "") if u and u["구분"] == "일반구" else ""

    def rollup(self, pairs):
        """(코드, 값) 줄을 더한다. 일반구 줄은 시에도 더하고, 시 줄이 따로 있는 시의 구 값은 일부뿐이라 비운다."""
        out, own = {}, {c for c, _ in pairs}
        for c, v in pairs:
            up = self.parent(c)
            if up:
                out[up] = out.get(up, 0) + v
            if not up or up not in own:
                out[c] = out.get(c, 0) + v
        return out

    def get(self, spec):
        if spec not in self.memo:
            kind_, _, rest = spec.partition("|")
            self.memo[spec] = getattr(self, "_" + re.sub(r"\W", "", kind_.replace(" 5년전", "").replace(" 한해전", "")))(rest, spec)
        return self.memo[spec]

    def _인구(self, rest, spec):
        when, what = rest.split("|")
        p = os.path.join(self.root, "data", "population", "by_sigungu.csv" if when == "현재" else f"by_sigungu_{when}.csv")
        out, ym = {}, when
        for r in read_csv(p):
            c = self.unit(r["시도"], r["시군구"])
            if what == "총인구":
                v = num(r.get("총인구"))
            else:
                a, b = map(int, what.split("-"))
                v = [num(r.get(f"{s}{x}AgeNmprCnt")) for s in ("male", "feml") for x in range(a, b + 1, 10)]
                v = None if None in v else sum(v)
            if c and v is not None:
                out[c] = out.get(c, 0) + v
            ym = r.get("statsYm") or ym
        return out, f"{ym[:4]}-{ym[4:6]}", ("주민등록 인구(행정안전부)", "https://www.data.go.kr/data/15108072/openapi.do")

    def _지표(self, rest, spec):
        d = os.path.join(self.root, "data", "indicators")
        p = os.path.join(d, "by_sigungu.csv")
        if "한해전" in spec:
            years = sorted(re.findall(r"by_sigungu_(\d{4})\.csv", " ".join(os.listdir(d)))) if os.path.isdir(d) else []
            p = os.path.join(d, f"by_sigungu_{years[-2]}.csv") if len(years) > 1 else ""
        out, basis = {}, ""
        for r in read_csv(p):
            c, v = self.unit(r["시도"], r["시군구"]), num(r["값"])
            if r["지표id"] == rest and c and v is not None:
                out[c], basis = v, r["기준"]
        return out, basis, ("국가도서관통계(국립중앙도서관) → data/indicators", "https://www.libsta.go.kr")

    def _KOSIS(self, rest, spec, rate=False):
        table, pat = rest.split("|", 1)
        rx = re.compile(pat)
        rows = [r for r in self.long[" 5년전" if "5년전" in spec else ""].get(table, []) if rx.fullmatch(r["항목"])]
        n, by = len({r["항목"] for r in rows}), {}
        for r in rows:
            c = self.group.get(r["시군구코드"], r["시군구코드"])
            if c:
                by.setdefault((c, r["시군구"]), []).append(num(r["값"]))
        parts = {}
        for (c, sg), v in by.items():
            if len(v) == n:   # 고른 항목 가운데 하나라도 없거나 가려졌으면 더하지 않는다
                parts.setdefault(c, {})[sg] = sum(v)
        out = {}
        for c, v in parts.items():   # 인천 묶음은 든 구가 다 있을 때만 더하고, 비율은 더하지 않는다
            if (len(v) == 1 or not rate) and (c not in self.members or set(v) in self.members[c]):
                out[c] = sum(v.values())
        for c in self.units if not rate else ():   # 시 줄 없이 일반구만 낸 표(등록장애인)는 구가 다 있을 때 더해 시 값을 만든다
            gu = [x for x in self.units if self.parent(x) == c]
            if gu and c not in out and all(x in out for x in gu):
                out[c] = sum(out[x] for x in gu)
        src = rows[0]["원천"] if rows else "KOSIS"
        return out, " · ".join(sorted({r["기준일"] for r in rows})), (f"{src} {table}", "https://kosis.kr/statHtml/statHtml.do?orgId=" + self.org(table) + "&tblId=" + table)

    def _KOSIS율(self, rest, spec):
        return self._KOSIS(rest, spec, True)

    def org(self, table):
        if not hasattr(self, "orgs"):
            self.orgs = {t["표ID"]: t["기관코드"] for t in read_csv(os.path.join(self.root, "data", "kosis", "tables.csv"))}
        return self.orgs.get(table, "101")

    def _folder(self, name):
        m = read_json(os.path.join(self.root, "data", name, "meta.json"))
        s = str(m.get("원천주소") or m.get("원천") or "")
        a = re.search(r"https?://\S+", s)
        return m, (f"{m.get('자료') or name} → data/{name}", a.group(0).rstrip(")") if a else "")

    def _폴더(self, rest, spec):
        """이 저장소 data/<폴더>/by_sigungu.csv 의 한 항목('*' 는 모두 더함)."""
        name, item = rest.split("|", 1)
        pairs, basis = [], set()
        for r in read_csv(os.path.join(self.root, "data", name, "by_sigungu.csv")):
            if item != "*" and r.get("항목") != item:
                continue
            c = r.get("시군구코드") or self.unit(r["시도"], r["시군구"])
            c, v = self.group.get(c, c), num(r["값"])
            if c and v is not None:
                pairs.append((c, v))
                basis.add(r.get("기준일") or "")
        m, src = self._folder(name)
        return self.rollup(pairs), " · ".join(sorted(basis - {""})) or f"수집 {m.get('수집일', '')}", src

    def _한표(self, rest, spec):
        """시군구 한 표(data/unified)의 다른 저장소 자료. 일반구는 이미 시로 묶여 있다."""
        repo, rid, item = rest.split("|")
        if self.wide is None:
            self.wide = {}
            for r in read_csv(os.path.join(self.root, "data", "unified", "by_sigungu.csv")):
                if r["저장소"] != "gov-lib-data" and r["시군구코드"]:
                    self.wide.setdefault((r["저장소"], r["자료id"]), []).append(r)
        out, basis, src, names = {}, set(), (f"{repo} {rid}", ""), {}
        for r in self.wide.get((repo, rid), []):
            v = num(r["값"])
            if v is None or item not in ("*", r["항목"]):
                continue
            c = self.group.get(r["시군구코드"], r["시군구코드"])
            out[c] = out.get(c, 0) + v
            if repo == "culture-standard":
                names.setdefault(r["시군구코드"], {}).setdefault(old_name(r["시도"], r["시군구"]), []).append(v)
            basis.add(r["기준일"] or f"수집 {r['수집일']}")
            src = (f"{r['자료']} → {repo} data/{rid}", r["원천"])
        if repo == "culture-standard" and rid in SAME:
            self._한번만(rid, out, {c: {k: sum(v) for k, v in x.items()} for c, x in names.items() if len(x) == 2})
        return out, " · ".join(sorted(basis)), src

    def _한번만(self, did, out, two):
        """이름이 바뀐 곳에서 겹쳐 실린 줄을 한 번만 센다(2026-12-28: 광주·전남 평생교육시설 23곳이 모두 두 배였음). 원표를 못 읽으면 옛 이름과 새 이름 가운데 큰 쪽을 쓴다."""
        try:
            with gzip.open(os.path.join(self.standard, "data", did, "latest.csv.gz"), "rt", encoding="utf-8-sig", newline="") as f:
                cut, how = twice(csv.DictReader(f), did, self.codes), "원표에서 같은 줄을 뺌"
        except (OSError, EOFError, KeyError, UnicodeDecodeError, csv.Error, zlib.error):
            cut, how = {c: min(x.values()) for c, x in two.items()}, "원표를 못 읽어 옛 이름과 새 이름 가운데 큰 쪽(어림)"
        done = {}
        for c, n in cut.items():
            g = self.group.get(c, c)
            if out.get(g, 0) > n:
                out[g] -= n
                done[c] = n
        self.once[did] = {"방법": how, "뺀 시군구": len(done), "뺀 줄": int(sum(done.values()))}

    def _학교(self, rest, spec):
        """학교알리미 학교도서관 공시(초·중·고). 학교마다 한 줄이라 시군구로 더한다."""
        base = os.path.join(self.root, "data", "schoollib")
        year = max((y for y in os.listdir(base) if y.isdigit()), default="") if os.path.isdir(base) else ""
        which = "이용현황" if "대출" in rest else "자료보유"
        pairs, each = [], {}
        for lv in ("초등", "중학교", "고등학교"):
            for r in read_csv(os.path.join(base, year, f"{lv}_{which}.csv")):
                c = self.group.get(r["시군구코드_조회"], r["시군구코드_조회"])
                if c not in self.units:
                    continue
                if which == "이용현황":
                    a, b = num(r["LBRRY_LN_DTA_FGR"]), num(r["LYR_ALL_STDNT_FGR"])
                    if a is not None and b:
                        for x in {c, self.parent(c)} - {""}:
                            each.setdefault(x, []).append(a / b)
                    continue
                st, bk = num(r["PBAN_YR_ALL_STDNT_FGR"]), num(r["SUMCNT"])
                v = st if rest == "학생 수" else bk
                if st and v is not None:
                    pairs.append((c, v))
        out = {c: statistics.median(v) for c, v in each.items()} if each else self.rollup(pairs)
        return out, f"{year}년 공시", ("학교알리미 학교도서관 현황(교육부·한국교육학술정보원) → data/schoollib", "https://www.schoolinfo.go.kr/ng/go/pnnggo_a01_l0.do")

    def _프로그램(self, rest, spec):
        rows = read_csv(os.path.join(self.root, "data", "lib_tables", "programs_by_sigungu.csv"))
        year = max((r["연도"] for r in rows), default="")
        out = {}
        for r in rows:
            v = num(r.get(rest))
            if r["연도"] != year or v is None or (rest != "프로그램 수" and (num(r["대상 적힌 수"]) or 0) <= 20):
                continue
            c = self.group.get(r["시군구코드"], r["시군구코드"])
            out[c] = out.get(c, 0) + v
        return out, f"{year}년", ("공공데이터포털 도서관 프로그램 자료 → data/lib_tables", "https://www.data.go.kr")

    def _인허가(self, rest, spec):
        """행정안전부 인허가 목록에서 영업 상태인 줄만. (by_sigungu.csv 는 문 닫은 곳까지 센 수라 쓰지 않는다)"""
        pairs = []
        for r in read_csv(os.path.join(self.root, "data", rest, "list.csv")):
            if not (r.get("SALS_STTS_NM") or "").startswith("영업"):
                continue
            t = (r.get("ROAD_NM_ADDR") or r.get("LOTNO_ADDR") or "").split()
            if len(t) < 2:
                continue
            c = (self.unit(t[0], f"{t[1]} {t[2]}") if len(t) > 2 and t[1].endswith("시") and t[2].endswith("구") else "") or self.unit(t[0], t[1])
            if c:
                pairs.append((c, 1))
        m, src = self._folder(rest)
        return self.rollup(pairs), f"수집 {m.get('수집일', '')}", src


def cell(v, digits):
    if v is None:
        return ""
    r = round(v, digits)
    return str(int(r)) if digits == 0 or r == int(r) else str(r)


def column(spec, data):
    """칸 하나 → ({코드: 값}, 기준, 원천들, 셈 글, '있는 값'과 다시 셈한 값이 어긋난 곳 수)."""
    vals, basis, srcs, differ = {}, [], [], 0

    def take(s):
        v, b, src = data.get(s)
        if b and b not in basis:
            basis.append(b)
        if v and src not in srcs:
            srcs.append(src)
        return v
    have = take(spec["있는 값"]) if spec.get("있는 값") else {}
    top = take(spec["위"]) if spec.get("위") else {}
    low = take(spec["아래"]) if spec.get("아래") else None
    mult = spec.get("배수", 1)
    for c in data.units:
        v = have.get(c)
        w = top.get(c)
        if w is not None and low is not None:
            w = w / low[c] * mult if low.get(c) else None
            if w is not None and spec.get("셈") == "증감률":
                w -= mult
        if v is None:
            v = w
        elif w is not None and abs(v - w) > 0.51 * 10 ** -spec["자리"]:   # 이미 낸 값을 그대로 쓰고 어긋난 수만 적는다
            differ += 1
        if v is not None:
            vals[c] = v
    return vals, " / ".join(basis), srcs, differ


def waiting(conf, data):
    """받기로 한 e-지방지표가 들어왔으면 칸으로 만든다. 항목이 하나로 안 정해지면 만들지 않는다."""
    ready, wait = [], []
    for w in (conf.get("기다리는 칸") or {}).get("칸") or []:
        same = lambda s: re.sub(r"\s", "", s) == re.sub(r"\s", "", w["지표"])  # noqa: E731
        items = sorted({(t, r["항목"], r["단위"]) for t, rows in data.long[""].items() for r in rows if same(r["지표"])})
        rate = [x for x in items if "÷" in x[1]]
        pick = rate if len(rate) == 1 else items
        if len(pick) != 1:
            wait.append(w["이름"] + ("(항목을 못 고름)" if items else ""))
            continue
        t, item, unit = pick[0]
        ready.append({"이름": w["이름"], "분류": w["분류"], "단위": unit, "뜻": f"KOSIS e-지방지표 「{item}」", "있는 값": f"{'KOSIS율' if '÷' in item or unit == '%' else 'KOSIS'}|{t}|{re.escape(item)}",
                      "자리": 2, "견주기": "된다"})
    return ready, wait


KEYS = ["시도", "시군구", "시군구코드", "구분", "든 코드"]
COLS = ["칸", "분류", "단위", "뜻", "셈", "분모", "기준일", "원천", "원천 주소", "견주기", "덮는 시군구 수", "값 있는 일반구 수", "아래 25%", "가운데값", "위 25%", "주의"]


def formula(s, data):
    """(셈 글, 분모와 그 기준). 인구로 나눈 값은 어느 때 인구인지 꼭 적는다."""
    have, top, low = s.get("있는 값", ""), s.get("위", ""), s.get("아래", "")
    if have.startswith("지표"):
        how = "근거 숫자 표(data/indicators) 값"
        m = re.search(r"주민등록 인구 (\d{4})(\d{2})", data.get(have)[1])
        base = f"주민등록 총인구({m.group(1)}-{m.group(2)})" if m else ""
        return how + (", 없는 곳은 우리가 셈함" if low else ""), base
    if low:
        kind_, name = low.split("|")[0], low.split("|")[-1].replace("\\", "")
        name = ("주민등록 " if kind_ == "인구" else "") + (re.sub(r"_계$| \([AB]\)$|^외국인 · ", "", name.split(": ")[-1]) if kind_.startswith("KOSIS") else name)
        name = re.sub(r"(\d+)-100$", r"\1세 이상", re.sub(r"\b(\d+-\d\d?)$", r"\1세", name))
        return "원천이 낸 값, 없는 곳은 우리가 셈함" if have else "우리가 셈함", f"{name}({data.get(low)[1]})"
    return ("원천이 낸 값" if (have or top).startswith("KOSIS") else "원천이 낸 값" if top.startswith("인구") else "우리가 셈함" if "가운데값" in top else "우리가 세거나 더한 수"), ""


def build(root, conf, log=print, standard=""):
    code_rows = U.build_codes(root)
    us, group = units(code_rows)
    data = Data(root, U.Codes(code_rows), us, group, standard)
    specs = list(conf["칸"])
    ready, wait = waiting(conf, data)
    specs += ready
    rows = {c: {k: u[k] for k in KEYS} for c, u in us.items()}
    desc, empty, differ, raw = [], [], {}, {}
    for s in specs:
        name = f"{s['이름']}({s['단위']})"
        try:
            vals, basis, srcs, d = column(s, data)
        except Exception as e:  # noqa: BLE001  원천 하나가 깨져도 다른 칸은 낸다
            log(f"::warning::칸 '{s['이름']}' 못 채움: {type(e).__name__} {e}")
            vals, basis, srcs, d = {}, "", [], 0
        raw[s["이름"]] = vals
        if d:
            differ[s["이름"]] = d
        if not vals:
            empty.append(s["이름"])
        for c, r in rows.items():
            r[name] = cell(vals.get(c), s["자리"])
        main = sorted(v for c, v in vals.items() if us[c]["구분"] != "일반구")
        q = statistics.quantiles(main, n=4, method="inclusive") if len(main) > 3 else [None] * 3
        how, base = formula(s, data)
        desc.append({"칸": name, "분류": s["분류"], "단위": s["단위"], "뜻": s["뜻"], "셈": how, "분모": base, "기준일": basis, "원천": " / ".join(x[0] for x in srcs),
                     "원천 주소": " / ".join(dict.fromkeys(x[1] for x in srcs if x[1])), "견주기": s["견주기"], "덮는 시군구 수": len(main),
                     "값 있는 일반구 수": len(vals) - len(main), "아래 25%": cell(q[0], s["자리"]), "가운데값": cell(q[1], s["자리"]), "위 25%": cell(q[2], s["자리"]), "주의": s.get("주의", "")})
    return us, list(rows.values()), desc, raw, {"빈 칸": empty, "기다리는 칸": wait, "낸 값과 다시 셈한 값이 다른 시군구 수(낸 값을 씀)": differ,
                                                "이름이 바뀐 곳에서 겹쳐 실린 줄": data.once}


# ── 3) 닮은 시군구 ──

def peers(us, raw, conf):
    """다섯 칸을 표준화한 거리. 한 칸이 빈 곳은 나머지 칸으로 견준다(견준 칸 수를 함께 적음)."""
    p = conf["닮은 시군구"]
    main = [c for c, u in us.items() if u["구분"] != "일반구"]
    z = {}
    for k in p["칸"]:
        v = {c: raw[k][c] for c in main if raw.get(k, {}).get(c) is not None}
        if len(v) < 3:
            continue
        if k in p.get("로그", []):
            v = {c: math.log10(x) for c, x in v.items() if x > 0}
        cut = p.get("누르기(위아래 %)", {}).get(k)
        if cut:   # 신도시 한두 곳의 아주 큰 값이 거리를 다 차지하지 않게
            s = sorted(v.values())
            lo, hi = s[int(len(s) * cut / 100)], s[-1 - int(len(s) * cut / 100)]
            v = {c: min(max(x, lo), hi) for c, x in v.items()}
        m, sd = statistics.mean(v.values()), statistics.pstdev(v.values())
        for c, x in v.items():
            z.setdefault(c, {})[k] = (x - m) / sd if sd else 0.0
    least = p.get("적어도 있는 칸", 4)
    out = []
    for a in main:
        near = []
        for b in main:
            both = [k for k in z.get(a, {}) if k in z.get(b, {})]
            if a != b and len(both) >= least:
                near.append((math.sqrt(sum((z[a][k] - z[b][k]) ** 2 for k in both) / len(both)), b, len(both)))
        near.sort()
        for scope, xs in (("모든 시군구", near), ("같은 종류", [x for x in near if us[x[1]]["구분"] == us[a]["구분"]])):
            for i, (d, b, n) in enumerate(xs[:p.get("곳", 10)], 1):
                r = {"시도": us[a]["시도"], "시군구": us[a]["시군구"], "시군구코드": a, "범위": scope, "차례": i, "닮은 시도": us[b]["시도"], "닮은 시군구": us[b]["시군구"], "닮은 코드": b,
                     "거리": f"{d:.3f}", "견준 칸 수": n}
                r.update({f"닮은 곳 {k}": cell(raw[k].get(b), 0 if k == "총인구" else 2) for k in p["칸"]})
                out.append(r)
    return out


def run(root=ROOT, conf=None, today=None, log=print, standard=""):
    conf = conf or read_json(os.path.join(root, "catalog", "region_profile.json"))
    d = out_dir(root)
    us, rows, desc, raw, note = build(root, conf, log, standard)
    if not us or len(note["빈 칸"]) * 2 > len(desc):   # 밑자료가 통째로 없는 날에는 앞선 표를 지키고 끝낸다
        log(f"::warning::채운 칸이 너무 적어 쓰지 않음(빈 칸 {len(note['빈 칸'])}/{len(desc)})")
        return {}
    os.makedirs(d, exist_ok=True)
    U.write_csv(os.path.join(d, "profile.csv"), rows, KEYS + [x["칸"] for x in desc])
    U.write_csv(os.path.join(d, "columns.csv"), desc, COLS)
    near = peers(us, raw, conf)
    if near:
        U.write_csv(os.path.join(d, "peers.csv"), near, list(near[0]))
    old = read_json(os.path.join(d, "meta.json"))
    k = old.get("KOSIS") or {}
    bad = sorted(t for t, s in (k.get("표") or {}).items() if s.get("상태") == "실패")
    main = [r for r in rows if r["구분"] != "일반구"]
    files = {n: {"줄": len(read_csv(os.path.join(d, n))), "지문": digest(os.path.join(d, n))}
             for n in ("by_sigungu.csv", "by_sigungu_before.csv", "profile.csv", "columns.csv", "peers.csv") if os.path.exists(os.path.join(d, n))}
    meta = {
        "자료": "시군구 프로필(KOSIS 지방지표·닮은 시군구)", "세분화 칸": "대상 인구·지역 기초",
        "원천": "https://kosis.kr/openapi/",   # by_sigungu.csv(시군구 한 표에 이어지는 것)의 원천·이용조건. 줄이 만 개라 짧게 적는다
        "프로필 원천": "KOSIS e-지방지표·인구주택총조사·장래인구추계·지방자치단체외국인주민현황, 국가도서관통계, 주민등록 인구, 이 저장소와 culture-files·culture-standard 의 시군구 집계(칸마다 columns.csv 의 원천)",
        "정의": "catalog/region_profile.json", "만든 방법": "collectors/region_profile.py",
        "수집일": today or dt.date.today().isoformat(), "기준일": "칸·줄마다 다름(기준일 칸)",
        "이용조건": "출처 표시(KOSIS 공유서비스, 작성기관 표시)", "프로필 이용조건": "출처 표시(칸마다 columns.csv 의 원천). KOSIS 밖은 이용조건이 제한 없음·출처 표시인 자료와 이미 공개로 둔 근거 숫자 표(data/indicators)만 썼다. 가공한 표임을 함께 적는다",
        "상태": "일부" if bad or note["빈 칸"] else "성공", "건수": files["by_sigungu.csv"]["줄"] if "by_sigungu.csv" in files else 0,
        "시군구 수": len(main), "일반구 줄": len(rows) - len(main), "프로필 칸 수": len(desc), "파일": files, **note,
        "읽는 법": [
            "빈칸은 0이 아니라 값이 없는 것이다. columns.csv 의 '견주기'가 '낸 곳만'인 칸은 자료를 올린 곳만 잡혀 많고 적음을 견주지 않는다",
            "profile.csv 의 '구분'이 일반구인 줄은 시 줄 안에 든 구다(부천시 원미구 등). 더하거나 순위를 매길 때 뺀다. 값이 시 단위로만 나오는 칸은 구 줄이 비어 있다",
            "인천은 2026년 개편 앞의 통계가 옛 구로만 있어 제물포구·영종구를 '중구·동구' 한 줄로, 서해구·검단구를 '서구' 한 줄로 묶었다. 든 코드 칸에 지금 코드를 모두 적었다",
            "by_sigungu.csv 의 시군구 이름은 원천이 적은 이름이고, 옛 인천 구의 코드는 unify 와 같이 큰 쪽(제물포구·서해구)에 붙였다",
            "표준데이터를 센 칸은 이름이 바뀐 광주·전남과 군위군에서 옛 이름·새 이름이나 두 기관으로 겹쳐 올린 줄을 한 번만 센다(뺀 수와 방법은 '이름이 바뀐 곳에서 겹쳐 실린 줄')",
            "peers.csv 의 거리는 다섯 칸(인구, 70세 이상, 0~19세, 재정자립도, 3년 증감률)만 본 것이다. 도서관 형편이 닮았다는 뜻이 아니라 견주기 좋은 배경이라는 뜻이다",
            "기준 해가 칸마다 다르다. 두 칸을 나누거나 빼기 전에 columns.csv 의 기준일을 본다. 함께 움직인다고 까닭은 아니다"],
        "KOSIS": k}
    write_json(os.path.join(d, "meta.json"), meta)
    log(f"시군구 프로필: 시군구 {len(main)} · 일반구 {len(rows) - len(main)} · 칸 {len(desc)} · 닮은 곳 {len(near)}줄 · 빈 칸 {len(note['빈 칸'])}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--need", action="store_true", help="KOSIS 원본을 새로 받아야 하면 0 으로 끝남")
    ap.add_argument("--tar", help="data_kosis.tar.gz 길(이 표만 펴고 끝남)")
    ap.add_argument("--standard", default=os.path.join(ROOT, "..", "culture-standard"), help="표준데이터 원표가 있는 폴더(두 번 실린 줄을 가림)")
    a = ap.parse_args()
    CONF = read_json(os.path.join(ROOT, "catalog", "region_profile.json"))
    if a.need:
        sys.exit(0 if need(ROOT, CONF) else 1)
    run_kosis(a.tar, conf=CONF) if a.tar else run(conf=CONF, standard=a.standard)
