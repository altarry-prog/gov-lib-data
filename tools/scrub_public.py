"""이미 올라간 공개 자료(data/**/*.csv·*.json)의 글 속 메일·전화를 culture_api.scrub 으로 지운다(한 번 돌리는 정리용).
사용: python3 tools/scrub_public.py data   → 바뀐 파일 수와 지운 개수를 보여 줌
"""
import csv
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "collectors"))
import culture_api as ca  # noqa: E402

csv.field_size_limit(10**9)


def walk_json(o):
    if isinstance(o, dict):
        return {k: walk_json(v) for k, v in o.items()}
    if isinstance(o, list):
        return [walk_json(v) for v in o]
    return ca.scrub(o)


def main(root):
    changed = 0
    for d, _, files in os.walk(root):
        for fn in files:
            p = os.path.join(d, fn)
            if fn.endswith(".csv"):
                with open(p, encoding="utf-8-sig", newline="") as f:
                    rows = list(csv.reader(f))
                new = [[ca.scrub(c) for c in r] for r in rows]
                if new != rows:
                    with open(p, "w", encoding="utf-8-sig", newline="") as f:
                        csv.writer(f).writerows(new)
                    changed += 1
            elif fn.endswith(".csv.gz"):
                with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
                    rows = list(csv.reader(f))
                if not rows:
                    continue
                head = rows[0]
                keep = [i for i, h in enumerate(head) if ca.KEEP.search(h) or not ca.DROP.search(h)]   # 사람 이름 칸(소유자·보유자 등)도 뺀다
                new = [[ca.scrub(r[i]) if i < len(r) else "" for i in keep] for r in rows]
                if new != rows:
                    with gzip.open(p, "wt", encoding="utf-8-sig", newline="") as f:
                        csv.writer(f).writerows(new)
                    changed += 1
            elif fn.endswith(".json") and not fn.startswith("_"):
                try:
                    with open(p, encoding="utf-8") as f:
                        o = json.load(f)
                except Exception:  # noqa: BLE001
                    continue
                n = walk_json(o)
                if n != o:
                    with open(p, "w", encoding="utf-8") as f:
                        json.dump(n, f, ensure_ascii=False, indent=1)
                    changed += 1
    print("바뀐 파일", changed)


if __name__ == "__main__":
    main(sys.argv[1])
