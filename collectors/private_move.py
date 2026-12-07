"""이용조건이 애매한 자료를 공개 저장소에서 빼기(H27, 2026-12-07 사용자 결정: 애매하면 비공개).

- list : 옮길 자료 폴더(data/...)를 한 줄에 하나씩 찍는다. 판정은 license_check 와 같다(meta 이용조건 → catalog/license_rules.json),
         catalog/private_move.json 의 '옮길 판정'(협의 필요)과 '더 옮길 자료'.
- prune <폴더> : 비공개 Release 에 올린 뒤 부른다. meta.json·'_' 로 시작하는 상태 파일만 남기고 지운 뒤 meta 에 옮긴 곳을 적는다.
올리기는 collectors/move_private.sh (culture-research Release 'from-public', 폴더마다 tar.gz 하나, 같은 이름은 덮어씀 → 저장소 크기가 늘지 않음).
"""
import datetime as dt
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import license_check as L  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DATA_EXT = (".csv", ".csv.gz", ".json", ".jsonl", ".gz", ".md", ".txt")


def conf(root=ROOT):
    try:
        return json.load(open(os.path.join(root, "catalog", "private_move.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def has_public(d):
    return any(os.path.isfile(os.path.join(d, f)) and not f.startswith("_") and f != "meta.json" and f.endswith(DATA_EXT) for f in os.listdir(d))


def targets(root=ROOT):
    c = conf(root)
    kinds, extra = set(c.get("옮길 판정") or []), set(c.get("더 옮길 자료") or [])
    rules = L.load_rules(os.path.join(root, "catalog", "license_rules.json"))
    out = []
    for p in sorted(glob.glob(os.path.join(root, "data", "**", "meta.json"), recursive=True)):
        d = os.path.dirname(p)
        rel = os.path.relpath(d, root).replace(os.sep, "/")
        if not has_public(d):
            continue
        try:
            m = json.load(open(p, encoding="utf-8"))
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


def prune(rel, root=ROOT, today=None, where="culture-research(비공개) Release from-public"):
    d = os.path.join(root, rel)
    gone = []
    for f in sorted(os.listdir(d)):
        p = os.path.join(d, f)
        if f == "meta.json" or f.startswith("_"):
            continue
        if os.path.isfile(p):
            os.remove(p)
            gone.append(f)
    mp = os.path.join(d, "meta.json")
    m = json.load(open(mp, encoding="utf-8"))
    m["비공개로 옮김"] = {"곳": where, "파일": rel.replace("/", "_") + ".tar.gz", "날짜": (today or dt.date.today()).isoformat(), "뺀 파일": gone,
                        "까닭": "이용조건이 애매해 공개 저장소에 두지 않음(2026-12-07 사용자 결정)"}
    json.dump(m, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return gone


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        print("\n".join(targets()))
    elif cmd == "prune":
        for r in sys.argv[2:]:
            print(r, "뺌:", ", ".join(prune(r)))
