"""국가도서관통계(공공·작은·장애인) 남은 (연도,시군구) 합과 이번에 새로 받은 합을 찍는다(culture-stats 이어 달리기용).

2026-12-17: 이어 달리기가 공공(libsta) 남은 것만 봐서 작은도서관(libsta_small) 남은 468 이 있어도 다음 실행을 부르지 않았다.
"""
import json, os, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FOLDERS = ("libsta", "libsta_small", "libsta_disabled")


def left_and_new(root=ROOT):
    left = new = 0
    for f in FOLDERS:
        try:
            with open(os.path.join(root, "data", f, "meta.json"), encoding="utf-8") as fh:
                m = json.load(fh)
        except (OSError, ValueError):
            continue
        n = m.get("남은 (연도,시군구)")
        if n is None:   # 옛 meta
            n = int(m.get("전체 (연도,시군구)") or 0) - int(m.get("받은 (연도,시군구)") or 0) - int(m.get("자료 없음") or 0)
        left += max(0, int(n))
        new += int(m.get("이번에 새로 받음") or 0)
    return left, new


if __name__ == "__main__":
    a, b = left_and_new(sys.argv[1] if len(sys.argv) > 1 else ROOT)
    print(a, b)
