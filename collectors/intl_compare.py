"""나라 비교표 — data/intl/ 에 나라마다 따로 쌓인 도서관·문화 통계를 한 틀로 잇는다 (2026-12-25).

망을 쓰지 않는다. 저장소 안의 결과 파일만 읽는다. 어느 파일의 어느 줄을 어떤 공통 항목으로 볼지, 견줄 때 무엇이 다른지는 모두
catalog/intl_compare.json 에 적고, 여기에는 읽는 법만 둔다. 추정·보간은 하지 않는다: 부분이 비면 그 해는 줄을 만들지 않는다.
한국 줄은 data/indicators/by_sigungu_<연도>.csv 의 분자를 전국에서 더하고, 주민등록 인구(data/population) 전국 합으로 나눈다.

결과(data/intl/compare/):
- by_country.csv  긴 표: 나라·연도·항목·값·단위·원래 항목 이름·원천·이용조건·견줌·주의
- per_capita.csv  1인당 값과 비율: 분자·분모를 함께 둔다. 원천에 인구가 없으면 원천이 스스로 낸 1인당 값을, 그것도 없으면
                  세계은행 총인구(data/intl/population)로 나눈 값을 둔다(어느 쪽인지 '셈'·'분모 뜻' 칸에). 인구가 아예 없으면 값을 비운다
- latest.csv      지표마다 나라별 가장 늦은 값과 한국 값을 나란히. 정의가 다르면('견줄 수 없음') 배수를 셈하지 않는다. 돈은 통화가 달라 셈하지 않는다
- meta.json       원천마다 수집일·이용조건·줄 수, 쓴 파일의 지문, 뺀 원천과 까닭
연도: 기간이 두 해에 걸치면 끝나는 해(호주 2024-25 → 2025, 일본 2023년도 이용 → 2024, 잉글랜드 2023-24 → 2024).
사용: python3 collectors/intl_compare.py
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import itertools
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intl_common as C  # noqa: E402

CONF = "catalog/intl_compare.json"
OUT = "data/intl/compare"
EMPTY = {"", "na", "n/a", "-", "..", ".", ":", "…", "－"}
# 다시 쓰기를 막는 이용조건(비영리·변경금지·허락 필요). 원천의 meta.json 이 이렇게 바뀌면 그 원천은 빠진다
BLOCK = re.compile(r"비영리|비상업|변경\s*금지|상업적?\s*이용\s*(금지|불가)|재배포\s*(금지|불가)|BY-NC|BY-ND|NonCommercial|NoDerivat|All rights reserved|제\s*[234]\s*유형", re.I)
LONG = ["나라", "나라코드", "연도", "기간", "항목id", "항목", "값", "단위", "원래 항목 이름", "견줌", "주의", "보고 기관 수", "원천id", "원천", "이용조건"]
RATE = ["나라", "나라코드", "연도", "지표id", "지표", "값", "단위", "분자", "분모", "분모 뜻", "셈", "견줌", "주의", "원천id", "이용조건"]
LAST = ["지표id", "지표", "단위", "나라", "나라코드", "연도", "값", "한국 연도", "한국 값", "한국의 몇 배", "견줌", "주의", "원천id", "이용조건"]
GRADE = ["기준", "견줄 수 있음", "주의", "견줄 수 없음"]


def num(v):
    """'1,409'·'$1,383.42m'·'28.8%' → 수. 값 없음 표시는 None. 그 밖에 수로 못 읽는 글은 오류(조용히 0 이나 빈칸으로 넘기지 않는다)."""
    s = str(v).strip()
    if s.lower() in EMPTY:
        return None
    m = re.fullmatch(r"[$€£]?(-?[\d,]*\.?\d+(?:[eE][-+]?\d+)?)(m|%)?", s)
    if not m:
        raise ValueError(f"수가 아님: {s[:40]}")
    return float(m.group(1).replace(",", "")) * (1e6 if m.group(2) == "m" else 1)


def fmt(x):
    if x is None:
        return ""
    x = round(x, 4)
    return str(int(x)) if x == int(x) else repr(x)


def year_of(s):
    """'2024'·'2024-25'·'2011年' → 끝나는 해."""
    s = str(s).strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})", s)
    if m:
        y = int(m.group(1)) + 1
        if y % 100 != int(m.group(2)):
            raise ValueError(f"연도가 아님: {s}")
        return y
    m = re.match(r"\d{4}(?!\d)", s)
    if not m:
        raise ValueError(f"연도가 아님: {s[:20]}")
    return int(m.group(0))


class Files:
    """파일을 한 번만 읽고, 읽은 파일의 지문을 남긴다."""

    def __init__(self, root):
        self.root, self.rows, self.sha = root, {}, {}

    def get(self, rel):
        if rel not in self.rows:
            p = os.path.join(self.root, rel)
            if not os.path.exists(p):
                raise FileNotFoundError(f"파일 없음: {rel}")
            with open(p, "rb") as f:
                raw = f.read()
            text = (gzip.decompress(raw) if rel.endswith(".gz") else raw).decode("utf-8-sig")
            self.rows[rel] = list(csv.reader(io.StringIO(text, newline="")))
            self.sha[rel] = "sha256:" + hashlib.sha256(raw).hexdigest()
        return self.rows[rel]

    def table(self, rel):
        r = self.get(rel)
        return r[0], r[1:]


def col(head, name):
    if name not in head:
        raise KeyError(f"칸 없음: {name}")
    return head.index(name)


# ---- 읽는 법: 모두 {(나라코드, 연도): {"값", "분모", "보고", "비율"}} 를 돌려준다 ----

def read_long(fs, s, code):
    """한 줄에 값 하나인 표. '고르기' 의 칸마다 값 목록을 적고, 여러 개면 더한다(하나라도 없으면 그 해는 뺀다)."""
    head, rows = fs.table(s["파일"])
    pick = [(col(head, k), v) for k, v in (s.get("고르기") or {}).items()]
    want = set(itertools.product(*[v for _, v in pick]))
    vi = col(head, s["값 칸"])
    yi = None if "연도 고정" in s else col(head, s["연도 칸"])
    ni = col(head, s["나라 칸"]) if s.get("나라 칸") else None
    ri = col(head, s["보고 칸"]) if s.get("보고 칸") else None
    parts, top = {}, {}
    for r in rows:
        if ri is not None:
            y, n = year_of(r[yi]), num(r[ri])
            top[y] = max(top.get(y, 0), n or 0)
        key = tuple(r[i].strip() for i, _ in pick)
        if key not in want:
            continue
        c = code
        if ni is not None:
            c = s.get("나라 바꿈", {}).get(r[ni].strip(), r[ni].strip())
            if c not in s["_나라"]:
                continue
        y = s["연도 고정"] if yi is None else year_of(r[yi])
        if y < s.get("부터", 0):   # 셈하는 범위가 바뀌어 한 해가 두 번 적힌 때(네덜란드 2001·2005년) 앞은 쓰지 않는다
            continue
        d = parts.setdefault((c, y), {})
        if key in d:
            raise ValueError(f"같은 줄이 두 번: {key} {y}")
        d[key] = (num(r[vi]), num(r[ri]) if ri is not None else None)
    out = {}
    for (c, y), d in parts.items():
        if set(d) != want or any(v is None for v, _ in d.values()):
            continue
        rep = [n for _, n in d.values() if n is not None]
        out[(c, y)] = {"값": sum(v for v, _ in d.values()), "보고": min(rep) if rep else None, "비율": min(rep) / top[y] if rep and top.get(y) else None}
    return out


def read_wide(fs, s, code):
    """해가 옆으로 늘어선 표에서 줄 하나."""
    head, rows = fs.table(s["파일"])
    i = col(head, s["줄 칸"])
    hit = [r for r in rows if r[i].strip() == s["줄 이름"]]
    if len(hit) != 1:
        raise ValueError(f"줄이 {len(hit)}개: {s['줄 이름']}")
    out = {}
    for h, v in zip(head, hit[0]):
        if re.fullmatch(r"\d{4}(-\d{2})?", h.strip()) and num(v) is not None:
            out[(code, year_of(h))] = {"값": num(v)}
    return out


def read_cells(fs, s, code):
    """엑셀을 그대로 옮긴 표에서 자리로 읽는다. 자리마다 '확인' 글이 맞아야 쓴다(표 꼴이 바뀌면 틀린 숫자 대신 오류)."""
    out, bad = {}, []
    for e in s["자리"]:
        try:
            r = fs.get(e["파일"])
            for i, j, t in e["확인"]:
                if re.sub(r"\s+", "", r[i][j]) != re.sub(r"\s+", "", t):
                    raise ValueError(f"{e['파일']} {i},{j} 가 '{t}' 이 아님")
            vals = [num(r[i][j]) for i, j in e["칸"]]
            den = num(r[e["분모 칸"][0]][e["분모 칸"][1]]) if e.get("분모 칸") else None
        except Exception as x:  # noqa: BLE001
            bad.append(str(x)[:120])
            continue
        if any(v is None for v in vals):
            continue
        out[(code, e["연도"])] = {"값": sum(vals), "분모": den}
    if not out:
        raise ValueError("; ".join(bad) or "값 없음")
    return dict(out, **({"_탈": bad} if bad else {}))


def read_inst(fs, s, code):
    """기관마다 한 줄씩인 표를 더한다. 분모는 그 항목에 답한 기관의 서비스 인구만 더한다. 보고 = 답한 기관 수."""
    head, rows = fs.table(s["파일"])
    out = {}
    if s.get("항목 칸"):
        ii, oi, vi, yi = (col(head, s[k]) for k in ("항목 칸", "기관 칸", "값 칸", "연도 칸"))
        drop = re.compile(s["뺄 기관"]) if s.get("뺄 기관") else None
        pop, val = {}, {}
        for r in rows:
            if drop and drop.search(r[oi]):
                continue
            for name, d in ((s["분모 항목"], pop), (s["항목 이름"], val)):
                if r[ii] == name and num(r[vi]) is not None:
                    k = (year_of(r[yi]), r[oi])
                    if k in d:
                        raise ValueError(f"같은 기관이 두 번: {k}")
                    d[k] = num(r[vi])
        for y in {y for y, _ in val}:
            ks = [k for k in val if k[0] == y]
            ps = [pop.get(k) for k in ks]
            out[(code, y)] = {"값": sum(val[k] for k in ks), "분모": None if None in ps else sum(ps), "보고": len(ks)}
        return out
    cols = []
    for want in s["칸 이름"] + [s["분모 칸 이름"]]:   # 온타리오: 칸 이름 앞의 번호(F1.0 등)로 찾는다. 하나만 맞아야 한다
        hit = [i for i, h in enumerate(head) if h.split(" ")[0].strip() == want]
        if len(hit) != 1:
            raise ValueError(f"칸이 {len(hit)}개: {want}")
        cols.append(hit[0])
    got = [[num(r[i]) for i in cols] for r in rows]
    got = [g for g in got if None not in g]
    out[(code, s["연도 고정"])] = {"값": sum(sum(g[:-1]) for g in got), "분모": sum(g[-1] for g in got), "보고": len(got)}
    return out


def korea_years(root):
    d = os.path.join(root, "data", "indicators")
    return sorted(int(m.group(1)) for f in (os.listdir(d) if os.path.isdir(d) else []) for m in [re.fullmatch(r"by_sigungu_(\d{4})\.csv", f)] if m)


def read_korea(fs, s, code):
    """시군구 지표표의 분자를 전국에서 더한다. 분자가 빈 시군구가 하나라도 있으면 그 해는 만들지 않는다."""
    out = {}
    for y in korea_years(fs.root):
        head, rows = fs.table(f"data/indicators/by_sigungu_{y}.csv")
        ki, ni = col(head, "지표id"), col(head, "분자")
        v = [num(r[ni]) for r in rows if r[ki] == s["지표"]]
        if v and None not in v:
            out[(code, y)] = {"값": sum(v)}
    return out


def read_korea_pop(fs, s, code):
    """그 해 12월 주민등록 인구의 전국 합. '수원시 장안구' 같은 일반구 줄은 시 줄과 겹치므로 뺀다."""
    out = {}
    for y in korea_years(fs.root):
        rel = f"data/population/by_sigungu_{y}12.csv"
        if not os.path.exists(os.path.join(fs.root, rel)):
            continue
        head, rows = fs.table(rel)
        si, pi = col(head, "시군구"), col(head, "총인구")
        v = [num(r[pi]) for r in rows if " " not in r[si].strip()]
        if v and None not in v:
            out[(code, y)] = {"값": sum(v)}
    return out


READ = {"긴 표": read_long, "넓은 표": read_wide, "자리": read_cells, "기관 표": read_inst, "한국": read_korea, "한국 인구": read_korea_pop}


def read(fs, src, line, conf):
    s = dict(src.get("기본") or {}, **line)
    s["_나라"] = conf["나라"]
    got = READ[s["읽기"]](fs, s, src["나라코드"])
    bad = got.pop("_탈", [])
    k = s.get("배수", 1)
    for v in got.values():
        v["값"] *= k
        if v.get("분모") is not None:
            v["분모"] *= s.get("분모 배수", 1)
    return {key: v for key, v in got.items() if key[1] >= conf["시작 연도"]}, bad


def worst(*g):
    return max(g, key=GRADE.index)


def check_terms(src, meta):
    """원천의 이용조건을 다시 본다. 다시 쓰기를 막거나, 사람이 확인해 둔 글이 사라졌으면 쓰지 않는다."""
    t = str(meta.get("이용조건") or "")
    if BLOCK.search(t):
        raise PermissionError(f"이용조건이 다시 쓰기를 막음: {t[:80]}")
    if src["이용조건 확인"] not in t:
        raise PermissionError(f"이용조건이 확인해 둔 것('{src['이용조건 확인']}')과 다름 — 사람이 다시 볼 것: {t[:80]}")
    return t


def read_common_pop(fs, conf, skipped):
    """원천에 인구가 없는 나라가 함께 쓰는 총인구 → {(나라코드, 연도): 인구}. 없거나 이용조건이 바뀌었으면 빈 채로 두고 까닭을 적는다."""
    q = conf.get("공통 인구")
    if not q:
        return {}
    try:
        with open(os.path.join(fs.root, q["meta"]), encoding="utf-8") as f:
            check_terms(q, json.load(f))
        head, rows = fs.table(q["파일"])
        ci, yi, pi = col(head, "나라코드"), col(head, "연도"), col(head, "인구")
        return {(r[ci], int(r[yi])): num(r[pi]) for r in rows}
    except Exception as e:  # noqa: BLE001
        skipped.append(f"공통 인구: {'아직 받지 않음(다음 수집 뒤 자동으로 들어감)' if isinstance(e, FileNotFoundError) else str(e)[:160]}")
        return {}


def build(conf, root):
    """→ (긴 표 줄, 1인당 줄, 원천별 상태, 건너뜀, 겹친 줄, 쓴 파일 지문)"""
    fs = Files(root)
    items, kr_items = conf["항목"], set()
    longs, rates, state, skipped, clash, seen = [], [], [], [], [], {}
    common = read_common_pop(fs, conf, skipped)
    for src in conf["원천"]:
        st = {"원천id": src["id"], "나라코드": src["나라코드"], "폴더": os.path.dirname(src["meta"]), "줄": 0, "상태": "완료"}
        state.append(st)
        try:
            mp = os.path.join(root, src["meta"])
            if not os.path.exists(mp):
                raise FileNotFoundError("아직 받지 않음(다음 수집 뒤 자동으로 들어감)" if src.get("기다림") else f"meta 없음: {src['meta']}")
            with open(mp, encoding="utf-8") as f:
                meta = json.load(f)
            st.update({"수집일": meta.get("수집일") or meta.get("만든 날") or "", "이용조건": check_terms(src, meta), "원천주소": meta.get("원천주소") or meta.get("원천") or ""})
        except Exception as e:  # noqa: BLE001
            st["상태"] = "못 씀"
            skipped.append(f"{src['id']}: {str(e)[:200]}")
            continue
        pops = {}
        if src.get("인구"):
            try:
                pops, _ = read(fs, src, src["인구"], conf)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{src['id']} 인구: {str(e)[:160]}")
        base = {"원천id": src["id"], "이용조건": src["이용조건"]}
        done = set()
        for ln in src["줄"]:
            it = items[ln["항목"]]
            try:
                got, bad = read(fs, src, ln, conf)
                if not got:
                    raise ValueError("값 없음")
                skipped += [f"{src['id']} {ln['항목']}: {b}" for b in bad]
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{src['id']} {ln['항목']}: {str(e)[:160]}")
                st["상태"] = "일부"
                continue
            for (c, y), v in sorted(got.items()):
                key = (c, ln["항목"], y)
                if key in seen:   # 앞에 적은 원천(새 판)이 이긴다
                    if abs(seen[key] - v["값"]) > 1e-6 * max(1, abs(seen[key])):
                        clash.append(f"{c} {ln['항목']} {y}: 쓴 값 {fmt(seen[key])}, {src['id']} 의 값 {fmt(v['값'])}")
                    continue
                seen[key] = v["값"]
                done.add((c, ln["항목"], y))
                grade, note = ln["견줌"], ln.get("주의", "")
                if v.get("비율") is not None and v["비율"] < conf["보고 기관 기준"]:
                    grade, few = "견줄 수 없음", f"보고 기관 {int(v['보고']):,}곳만 답함(그해 가장 많이 답한 항목의 {v['비율']:.0%})이라 합계가 작게 나옴"
                    note = f"{few}. {note}" if note else few
                if c == "KOR":
                    grade = GRADE[0]
                nat = conf["나라"][c]
                unit = src["통화"] if it["단위"] == "통화" else it["단위"]
                if src["나라코드"] == "KOR":
                    kr_items.add(ln["항목"])
                term = src.get("기간", {}).get(ln.get("기간 꼴", "기본"), "").format(y=y, p=y - 1)
                longs.append(dict(base, **{"나라": nat, "나라코드": c, "연도": y, "기간": term, "항목id": ln["항목"], "항목": it["이름"], "값": fmt(v["값"]), "단위": unit,
                                           "원래 항목 이름": ln["원래"], "견줌": grade, "주의": note, "보고 기관 수": fmt(v.get("보고")), "원천": src["원천"]}))
                st["줄"] += 1
                r = it.get("1인당")
                if not r:
                    continue
                own = v.get("분모")
                den = own if own is not None else None if ln.get("인구로 나누지 않음") else (pops.get((c, y)) or {}).get("값")
                why = src["인구"]["뜻"] if own is None and src.get("인구") else src.get("분모 뜻", "")
                rates.append(dict(base, **{"나라": nat, "나라코드": c, "연도": y, "지표id": ln["항목"] + "_pc", "지표": r["이름"], "값": fmt(v["값"] / den * r["배수"]) if den else "",
                                           "단위": r["단위"].replace("통화", unit), "분자": fmt(v["값"]), "분모": fmt(den), "분모 뜻": why if den else "",
                                           "셈": "분자÷인구" if den else "인구 자료 없음", "견줌": grade, "주의": note}))
        for ln in src.get("원천이 낸 1인당") or []:   # 저장소에 인구가 없는 나라는 원천이 스스로 낸 1인당 값을 옮긴다(되짚어 인구를 셈하지 않음)
            r = items[ln["항목"]]["1인당"]
            try:
                got, _ = read(fs, src, ln, conf)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{src['id']} {ln['항목']} 1인당: {str(e)[:160]}")
                st["상태"] = "일부"
                continue
            for (c, y), v in sorted(got.items()):
                k = ln["항목"] + "_pc"
                old = [x for x in rates if (x["나라코드"], x["지표id"], x["연도"]) == (c, k, y)]
                if any(x["값"] for x in old):
                    continue
                for x in old:
                    rates.remove(x)
                unit = r["단위"].replace("통화", src.get("통화", ""))
                rates.append(dict(base, **{"나라": conf["나라"][c], "나라코드": c, "연도": y, "지표id": k, "지표": r["이름"], "값": fmt(v["값"]), "단위": unit,
                                           "분자": old[0]["분자"] if old else "", "분모": "", "분모 뜻": "", "셈": f"원천이 낸 값({ln['원래']})", "견줌": ln["견줌"], "주의": ln.get("주의", "")}))
    no_common = {s["id"] for s in conf["원천"] if s.get("공통 인구 안 씀")}
    for x in rates:   # 여기까지 비어 있는 1인당 값만 공통 인구로 나눈다
        den = common.get((x["나라코드"], x["연도"]))
        if x["값"] == "" and den and x["원천id"] not in no_common:
            x.update({"값": fmt(float(x["분자"]) / den * items[x["지표id"][:-3]]["1인당"]["배수"]), "분모": fmt(den), "분모 뜻": conf["공통 인구"]["뜻"], "셈": "분자÷공통 인구"})
    by = {(x["나라코드"], x["연도"], x["항목id"]): x for x in longs}
    for q in conf["비율"]:   # 인구 없이도 견줄 수 있는 것
        for (c, y, i), a in list(by.items()):
            b = by.get((c, y, q["분모"]))
            if i != q["분자"] or not b or a["원천id"] != b["원천id"] or not float(b["값"]):
                continue
            na, nb = num(a["보고 기관 수"]), num(b["보고 기관 수"])
            if na and nb and min(na, nb) / max(na, nb) < conf["비율 보고 기준"]:   # 답한 기관이 서로 다르면 나누지 않는다(퀘벡 방문 156곳 ÷ 지점 191곳)
                continue
            g = worst(a["견줌"], b["견줌"])
            rates.append({"나라": a["나라"], "나라코드": c, "연도": y, "지표id": q["id"], "지표": q["이름"], "값": fmt(float(a["값"]) / float(b["값"]) * q["배수"]), "단위": q["단위"],
                          "분자": a["값"], "분모": b["값"], "분모 뜻": b["항목"], "셈": f"{a['항목']}÷{b['항목']}", "견줌": g,
                          "주의": " / ".join(dict.fromkeys(x for x in (a["주의"], b["주의"]) if x)), "원천id": a["원천id"], "이용조건": a["이용조건"]})
    return longs, rates, state, skipped, clash, fs.sha


def latest(conf, longs, rates):
    """지표마다 나라별 가장 늦은 값. 보고 기관이 적어 못 견주는 해는 건너뛰고 그 앞 해를 쓴다."""
    names = conf["나라"]
    order = list(names)
    rows = [dict(r, **{"돈": bool(re.search(r"[A-Z]{3}", r["단위"]))}) for r in rates if r["값"] != ""]
    for x in longs:   # 이미 비율이거나 1인당인 항목(OECD·UIS·Eurostat)
        if conf["항목"][x["항목id"]].get("그대로 견줌"):
            rows.append(dict(x, **{"지표id": x["항목id"], "지표": x["항목"], "돈": False}))
    by = {}
    for r in rows:
        by.setdefault(r["지표id"], {}).setdefault(r["나라코드"], []).append(r)
    ids = [i + "_pc" for i in conf["항목"] if i + "_pc" in by] + [q["id"] for q in conf["비율"] if q["id"] in by] + [i for i in conf["항목"] if i in by]
    out = []
    for i in ids:
        sub = (conf["항목"].get(i[:-3]) or {}).get("한국 대신") if i.endswith("_pc") else None
        kr = by[i].get("KOR") or (by.get(sub + "_pc", {}).get("KOR") if sub else None) or []
        kr = {int(r["연도"]): r for r in kr}
        for c in sorted(by[i], key=order.index):
            ok = [r for r in by[i][c] if not r["주의"].startswith("보고 기관 ")]
            if not ok:
                continue
            r = max(ok, key=lambda x: int(x["연도"]))
            y = int(r["연도"])
            k = kr.get(y) or (kr[min(kr, key=lambda t: (abs(t - y), -t))] if kr else None)
            row = {f: r.get(f, "") for f in LAST}
            if k and c != "KOR":
                row.update({"한국 연도": k["연도"], "한국 값": k["값"]})
                near = abs(int(k["연도"]) - y) <= conf["배수를 셈하는 해 차이"]
                if near and not r["돈"] and r["견줌"] != "견줄 수 없음" and float(k["값"]):
                    row["한국의 몇 배"] = f"{float(r['값']) / float(k['값']):.2f}"
                if sub and i not in by_ids(kr):
                    row["주의"] = f"{conf['항목'][i[:-3]]['한국 대신 까닭']}. {row['주의']}".strip()
            elif not k:
                row["견줌"] = "한국 값 없음"
            out.append(row)
    return out


def by_ids(kr):
    return {r["지표id"] for r in kr.values()}


def run(root=C.ROOT, conf=None, log=print, today=None):
    today = today or dt.date.today().isoformat()
    if conf is None:
        with open(os.path.join(root, CONF), encoding="utf-8") as f:
            conf = json.load(f)
    longs, rates, state, skipped, clash, used = build(conf, root)
    if not longs:
        log("compare: 쓸 수 있는 원천이 하나도 없음 — 앞 결과를 그대로 둠")
        return {"상태": "실패", "건너뜀": skipped}
    ci, ii = list(conf["나라"]).index, list(conf["항목"]).index
    ri = [i + "_pc" for i in conf["항목"]] + [q["id"] for q in conf["비율"]]
    longs.sort(key=lambda r: (ii(r["항목id"]), ci(r["나라코드"]), r["연도"]))
    rates.sort(key=lambda r: (ri.index(r["지표id"]), ci(r["나라코드"]), r["연도"]))
    last = latest(conf, longs, rates)
    out = os.path.join(root, OUT)
    os.makedirs(out, exist_ok=True)
    sha = {}
    for name, fields, rows in (("by_country.csv", LONG, longs), ("per_capita.csv", RATE, rates), ("latest.csv", LAST, last)):
        p = os.path.join(out, name)
        C.write_csv(p + ".part", fields, rows)
        os.replace(p + ".part", p)
        with open(p, "rb") as f:
            sha[name] = "sha256:" + hashlib.sha256(f.read()).hexdigest()
    mp = os.path.join(out, "meta.json")
    made = today
    if os.path.exists(mp):   # 내용이 같으면 만든 날을 앞당기지 않는다(달마다 돌아도 달라진 것이 없으면 커밋이 안 생기게)
        with open(mp, encoding="utf-8") as f:
            was = json.load(f)
        if was.get("지문") == sha:
            made = was.get("만든 날") or today
    ys = [r["연도"] for r in longs]
    days = [s["수집일"] for s in state if s.get("수집일")]
    meta = {"자료": "나라 비교표: 도서관·문화 통계를 공통 항목으로 이은 긴 표와 1인당 값(한국 포함)", "원천": "이 저장소 data/intl/ 의 나라별 통계와 data/indicators·data/population(원천별 표시는 '원천별' 칸)",
            "원천주소": "https://github.com/altarry-prog/gov-lib-data/tree/main/data/intl", "만든 날": made, "수집일": max(days) if days else made, "기준일": f"{min(ys)}~{max(ys)}년(나라·항목마다 다름)",
            "이용조건": "출처 표시 후 이용. 줄마다 '이용조건' 칸의 원천 조건을 따름(에스토니아 CC BY-SA 4.0, UNESCO UIS CC BY-SA 3.0 IGO 줄은 고쳐 낼 때 같은 조건)",
            "정의": CONF, "건수": len(longs), "1인당·비율 줄": len(rates), "그중 값 있는 줄": sum(r["값"] != "" for r in rates),
            "나라 수": len({r["나라코드"] for r in longs}), "항목 수": len({r["항목id"] for r in longs}), "공간 단위": "나라(캐나다 퀘벡주·온타리오주, 잉글랜드는 그 지역만)",
            "가공함": "공통 항목으로 이름을 맞추고 단위(천·백만)를 낱개로 풂. 숫자를 짐작해 메우지 않음. 더해서 만든 값은 '원래 항목 이름' 에 + 로 적음",
            "주의": "나라마다 세는 법이 달라 '견줌'·'주의' 칸을 먼저 볼 것. '견줄 수 없음' 은 배수를 셈하지 않음. 돈은 그 나라 통화 그대로(환율·구매력 자료가 저장소에 없어 바꾸지 않음). "
                    "2020~2022년은 코로나로 방문·대출이 크게 줄었던 해. 함께 움직인다는 것까지만 말하고 까닭으로 읽지 않는다",
            "원천별": state, "건너뜀": skipped, "두 판이 다른 값(새 판을 씀)": clash, "뺀 원천": conf["뺀 원천"], "쓴 파일": dict(sorted(used.items())), "지문": sha, "세분화": "해외 지도 INT",
            "상태": "일부" if skipped else "완료"}
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"compare: {meta['상태']} 줄 {len(longs)}, 1인당·비율 {meta['그중 값 있는 줄']}/{len(rates)}, 나라 {meta['나라 수']}, 항목 {meta['항목 수']}, 건너뜀 {len(skipped)}" + "".join(f"\n  - {s}" for s in skipped))
    return meta


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    if run()["상태"] == "실패":
        sys.exit(1)
