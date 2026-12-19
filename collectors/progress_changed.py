"""진행률(docs/progress.json)이 '실제로' 바뀌었는지 본다(H36, 2026-12-19). progress 워크플로가 커밋 앞에 부른다.

2026-12-17~19 자동 커밋 178건 중 59건이 progress 였고, 거의 모두 '갱신' 시각·'예상 끝' 만 바뀐 것이었다(현황판 Pages 빌드도 그만큼 돎).
→ 시각 칸('갱신', '예상', '예상 끝')을 빼고 견주어 같으면 커밋하지 않는다. 다만 앞 커밋의 '갱신'이 6시간 넘게 지났으면
  현황판이 멈춘 것처럼 보이지 않게 커밋한다. 찍는 값: 1(커밋) / 0(건너뜀).
"""
import datetime as dt
import json
import subprocess
import sys

TIME_KEYS = {"갱신", "예상", "예상 끝"}
KST = dt.timezone(dt.timedelta(hours=9))


def strip(x):
    if isinstance(x, dict):
        return {k: strip(v) for k, v in x.items() if k not in TIME_KEYS}
    if isinstance(x, list):
        return [strip(v) for v in x]
    return x


def changed(old, new, now=None, hours=6):
    if old is None:
        return True
    if strip(old) != strip(new):
        return True
    try:
        last = dt.datetime.strptime(old.get("갱신", ""), "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    except ValueError:
        return True
    now = now or dt.datetime.now(KST)
    return (now - last).total_seconds() > hours * 3600


def head_json(path):
    try:
        return json.loads(subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True, text=True, check=True).stdout)
    except Exception:  # noqa: BLE001  처음이거나 못 읽으면 커밋
        return None


if __name__ == "__main__":
    p = sys.argv[1] if len(sys.argv) > 1 else "docs/progress.json"
    new = json.load(open(p, encoding="utf-8"))
    print(1 if changed(head_json(p), new) else 0)
