"""이용조건이 애매한 자료를 공개 저장소에서 빼기(H27, 2026-12-07 사용자 결정: 애매하면 비공개).

- list : 옮길 자료 폴더(data/...)를 한 줄에 하나씩 찍는다. 판정은 license_check 와 같다(meta 이용조건 → catalog/license_rules.json),
         catalog/private_move.json 의 '옮길 판정'(협의 필요)과 '더 옮길 자료'.
- prune <폴더> : 비공개 Release 에 올린 뒤 부른다. meta.json·'_' 로 시작하는 상태 파일만 남기고 지운 뒤 meta 에 옮긴 곳을 적는다.
- parts <폴더> : 나눠 묶는 자료(catalog/private_move.json '나눠 묶을 자료')의 원본 조각 이름을 한 줄에 하나씩.
- split <폴더> <푼 곳> <목록 둘 곳> : 푼 파일을 묶음마다 나눠 tar 에 줄 목록 파일로 적고 묶음 이름을 찍는다(원본 조각 먼저, 본 묶음은 맨 끝).
올리기는 collectors/move_private.sh (culture-research Release 'from-public', 폴더마다 tar.gz 하나, 같은 이름은 덮어씀 → 저장소 크기가 늘지 않음).
"""
import datetime as dt
import glob
import json
import os
import shutil
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import license_check as L  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DATA_EXT = (".csv", ".csv.gz", ".json", ".jsonl", ".gz", ".md", ".txt")


def conf(root=ROOT):
    try:
        return json.load(open(os.path.join(root, "catalog", "private_move.json"), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def keep_files(rel, root=ROOT):
    """공개 쪽에 남길 작은 색인 파일(용량 때문에 옮기는 자료, 2026-12-07). 예: data/kosis 의 tables.csv(표 목록)."""
    return set((conf(root).get("남길 파일") or {}).get(rel) or [])


def has_public(d, keep=()):
    for f in os.listdir(d):
        p = os.path.join(d, f)
        if f.startswith("_") or f == "meta.json" or f in keep:
            continue
        if os.path.isfile(p) and f.endswith(DATA_EXT):
            return True
        if os.path.isdir(p) and any(n.endswith(DATA_EXT) for _, _, ns in os.walk(p) for n in ns):   # 하위 폴더(예: kosis/tables/)
            return True
    return False


def targets(root=ROOT, big=False):
    """big=True 일 때만 '용량으로 옮길 자료'도 넣는다(그 자료를 받는 워크플로가 폴더를 이름으로 줄 때). 다른 워크플로가 1GB 넘는 묶음을 매번 올리지 않게."""
    c = conf(root)
    kinds, extra = set(c.get("옮길 판정") or []), set(c.get("더 옮길 자료") or []) | (set(c.get("용량으로 옮길 자료") or []) if big else set())
    rules = L.load_rules(os.path.join(root, "catalog", "license_rules.json"))
    out = []
    for p in sorted(glob.glob(os.path.join(root, "data", "**", "meta.json"), recursive=True)):
        d = os.path.dirname(p)
        rel = os.path.relpath(d, root).replace(os.sep, "/")
        if not has_public(d, keep_files(rel, root)):
            continue
        try:
            m = json.load(open(p, encoding="utf-8-sig"))   # 2026-12-23: 앞에 BOM 이 붙은 meta 를 못 읽어 옮길 자료를 놓치지 않게(unify.read_meta 와 같게)
        except (OSError, ValueError):
            continue
        if not isinstance(m, dict) or m.get("비공개로 옮김", {}).get("그대로 둠"):
            continue
        k = L.kind_of(m.get("이용조건") or m.get("license") or "")
        if k == "확인 필요":
            r = L.by_rule(rel, rules)
            k = r["판정"] if r else k
        if k in kinds or rel in extra:
            out.append(rel)
    return out


def bundle(rel):
    return rel.replace("/", "_")


def parts(rel, root=ROOT):
    """나눠 묶는 자료의 원본 조각 묶음 이름. 2026-12-25: data/clip 하나가 2.06GB 라 GitHub Release 파일 하나 한도(2GiB)에 91MB 남음."""
    c = (conf(root).get("나눠 묶을 자료") or {}).get(rel)
    return [f"{bundle(rel)}.raw{i}.tar.gz" for i in range(int(c["조각"]))] if c else []


def split(rel, base, lists, root=ROOT):
    """base/<rel> 의 파일을 묶음마다 나눈다. 원본(정한 폴더에서 글자 파일이 아닌 것)은 파일 이름으로 조각을 정해 다음 달에도 같은 조각에 들어간다.
    나머지(글자·목록)는 본 묶음. [(묶음 이름, 목록 파일)] 을 본 묶음이 맨 끝에 오게 돌려준다."""
    c, names, main = conf(root)["나눠 묶을 자료"][rel], parts(rel, root), f"{bundle(rel)}.tar.gz"
    groups = {n: [] for n in names + [main]}
    raw = f"{rel}/{c['폴더']}/"
    for dp, _, fs in os.walk(os.path.join(base, rel)):
        for f in fs:
            p = os.path.relpath(os.path.join(dp, f), base).replace(os.sep, "/")
            stem = f.split(".")[0]
            k = int(stem) if stem.isascii() and stem.isdigit() else zlib.crc32(f.encode())
            groups[names[k % len(names)] if p.startswith(raw) and not f.endswith(".txt") else main].append(p)
    out = []
    for i, (n, ps) in enumerate(groups.items()):
        path = os.path.join(lists, f"{i}.lst")
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(p + "\n" for p in sorted(ps))
        out.append((n, path))
    return out


def prune(rel, root=ROOT, today=None, where="culture-research(비공개) Release from-public"):
    d = os.path.join(root, rel)
    keep = keep_files(rel, root)
    gone = []
    for f in sorted(os.listdir(d)):
        p = os.path.join(d, f)
        if f == "meta.json" or f.startswith("_") or f in keep:
            continue
        if os.path.isfile(p):
            os.remove(p)
            gone.append(f)
        elif os.path.isdir(p):   # 하위 폴더째(예: kosis/tables/ 8천여 표)
            n = sum(len(ns) for _, _, ns in os.walk(p))
            shutil.rmtree(p)
            gone.append(f"{f}/ ({n}개)")
    mp = os.path.join(d, "meta.json")
    m = json.load(open(mp, encoding="utf-8-sig"))
    big = rel in (conf(root).get("용량으로 옮길 자료") or [])
    who = (conf(root).get("개인정보로 옮길 자료") or {}).get(rel)   # 2026-12-23 사용자 결정: 개인정보는 비공개 자료에만
    why = (conf(root).get("다른 까닭으로 옮길 자료") or {}).get(rel)
    m["비공개로 옮김"] = {"곳": where, "파일": bundle(rel) + ".tar.gz", **({"원본 조각": parts(rel, root)} if parts(rel, root) else {}), "날짜": (today or dt.date.today()).isoformat(), "뺀 파일": gone,
                        "남긴 파일": sorted(keep),
                        "까닭": ("용량 아끼기 — 공개 데이터 저장소는 작은 색인·집계만 두고 원본·큰 표는 비공개 Release 로(2026-12-07 사용자 결정)" if big
                               else why if why
                               else f"개인정보는 공개 저장소에 두지 않음(2026-12-23 사용자 결정): {who}" if who
                               else "이용조건이 애매해 공개 저장소에 두지 않음(2026-12-07 사용자 결정)")}
    json.dump(m, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return gone


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        print("\n".join(targets(big="--big" in sys.argv)))
    elif cmd == "parts":
        print("\n".join(parts(sys.argv[2])))
    elif cmd == "split":
        for n, path in split(*sys.argv[2:5]):
            print(n, path)
    elif cmd == "prune":
        for r in sys.argv[2:]:
            print(r, "뺌:", ", ".join(prune(r)))
