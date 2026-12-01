"""근거 엔진의 바탕(값 + 근거표). gov-ax-lab scripts/query.py 의 Evidence·read_text·Unified·fmt 를 그대로 옮겼다(2026-12-01, H23).

모든 값은 ev() 로만 만든다. ev() 는 값과 함께 근거(저장소·파일·조건·계산식·원천·기준·이용조건)를 근거표에 남긴다.
"""
import csv
import io
import os
import urllib.request

UNIFIED = "data/unified/by_sigungu.csv"   # gov-lib-data 정리층(시군구코드·기준일로 맞춘 긴 표)


class Evidence:
    def __init__(self):
        self.rows = []
        self.sources = {}

    def source(self, sid, repo, path, origin, basis, license_, commit=""):
        self.sources[sid] = {"id": sid, "저장소": repo, "파일": path, "원천": origin, "기준": basis, "이용조건": license_, "커밋": commit}

    def ev(self, value, sid, cond, calc):
        n = len(self.rows) + 1
        s = self.sources[sid]
        self.rows.append({"번호": n, "값": value, "출처": sid, "저장소": s["저장소"], "파일": s["파일"], "조건": cond,
                          "계산": calc, "원천": s["원천"], "기준": s["기준"], "이용조건": s["이용조건"], "커밋": s["커밋"]})
        return value, n


def read_text(base, rel):
    if base.startswith("http"):
        with urllib.request.urlopen(base.rstrip("/") + "/" + rel, timeout=60) as r:
            return r.read().decode("utf-8-sig")
    with open(os.path.join(base, rel), encoding="utf-8-sig") as f:
        return f.read()


class Unified:
    """정리층을 읽어 줄 목록으로. 줄마다 원천·수집일·이용조건이 붙어 있다."""
    def __init__(self, base):
        self.rows = list(csv.DictReader(io.StringIO(read_text(base, UNIFIED))))


def fmt(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return f"{v:,}" if isinstance(v, int) else str(v)
