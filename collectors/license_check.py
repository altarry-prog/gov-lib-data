"""이용조건(공공누리 유형) 점검표 — H27(2026-12-07).

공개 저장소에 둔 정리본·집계가 원천의 이용조건을 어기지 않는지 보려고, 자료마다 이용조건과 공공누리 유형을 한 표로 모은다.
- 공공데이터포털 자료(원천 주소가 data.go.kr/data/<번호>/...)는 상세 화면의 이용허락범위(JSON-LD "license")를 읽는다.
- 그 밖의 원천은 meta.json 의 '이용조건' 문구에서 유형을 읽고, 없으면 '확인 필요'.
결과: catalog/license_check.csv(자료 하나 한 줄), catalog/license_check.md(유형별 건수와 조치할 것), catalog/license_portal.json(포털 번호 → 이용허락범위, 다음 실행 때 다시 안 읽게).
망 오류는 그 자료만 '읽기 실패'로 두고 끝까지 간다.
"""
import argparse
import csv
import glob
import json
import os
import re
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PORTAL = re.compile(r"data\.go\.kr/data/(\d{6,9})/(openapi|fileData)\.do")
LD = re.compile(r'"license"\s*:\s*\{\s*"name"\s*:\s*"([^"]+)"')
FIELDS = ["저장소", "자료id", "자료", "원천", "포털 번호", "이용조건", "유형", "공개 정리본", "조치", "판단 근거", "출처 표시 문구"]
FREE = ("제한 없음", "0", "1", "2", "출처 표시", "보호 안 됨", "목록만", "파생")


def load_rules(path=None):
    path = path or os.path.join(ROOT, "catalog", "license_rules.json")
    try:
        return [dict(r, _re=re.compile(r["자료id"])) for r in json.load(open(path, encoding="utf-8-sig")).get("규칙", [])]
    except (OSError, ValueError, KeyError):
        return []


def by_rule(rel, rules):
    for r in rules:
        if r["_re"].search(rel):
            return r
    return None


def credit(kind, name, src, org="", src_lic=""):
    """공공누리 1·2유형 등 출처 표시 문구(공공누리 표준 문구를 따름)."""
    if kind not in ("1", "2", "0", "제한 없음", "출처 표시"):
        return ""
    if not org:
        m = re.search(r"출처[:：]?\s*([^,)·(]+)", src_lic) if src_lic else None
        org = m.group(1).strip() if m else (name.split("_")[0] if "_" in name else "원천 기관")
    what = f"'{name}'" if name else "자료"
    if kind in ("1", "2"):
        tail = " (상업적 이용 금지)" if kind == "2" else ""
        return f"이 자료는 {org}에서 공공누리 제{kind}유형으로 개방한 {what}을(를) 이용하였으며, {src or '원천 누리집'}에서 무료로 내려받을 수 있습니다.{tail}"
    return f"출처: {org}, {what} ({src or '원천 누리집'})"


def kind_of(lic):
    """이용조건 문구 → '0'·'1'·'2'·'3'·'4'·'제한 없음'·'확인 필요'."""
    s = re.sub(r"\s+", " ", str(lic or ""))
    m = re.search(r"제\s*([0-4])\s*유형|공공누리\s*제?\s*([0-4])\s*유형?", s)
    if m:
        return m.group(1) or m.group(2)
    if "제한 없음" in s:
        return "제한 없음"
    if "변경금지" in s or "변경 금지" in s:
        return "3" if "상업" not in s else "4"
    return "확인 필요"


def action(kind, public):
    if kind == "협의 필요" and public:
        return "원천과 협의하거나 공개 정리본 빼기(사용자 결정)"
    if kind in ("출처 표시", "파생"):
        return "출처 표시 문구"
    if kind in ("3", "4", "확인 필요") and public:
        return "공개 정리본·집계 빼기" if kind != "확인 필요" else "이용조건 확인 뒤 판단"
    if kind in ("1", "2"):
        return "출처 표시 문구"
    return ""


def http_text(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 gov-lib-data license check"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def portal_license(pk, kind, get=http_text, tries=3, wait=5):
    for i in range(tries):
        try:
            m = LD.search(get(f"https://www.data.go.kr/data/{pk}/{kind}.do"))
            return m.group(1) if m else "읽기 실패(이용허락범위 없음)"
        except Exception:  # noqa: BLE001  한 건 실패로 멈추지 않음
            if i < tries - 1:
                time.sleep(wait * (i + 1))
    return "읽기 실패"


def metas(repo, base):
    for p in sorted(glob.glob(os.path.join(base, "data", "**", "meta.json"), recursive=True)):
        try:
            m = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(m, dict):
            continue
        d = os.path.dirname(p)
        public = any(os.path.exists(os.path.join(d, x)) for x in ("latest.csv.gz", "by_sigungu.csv", "list.csv"))
        yield repo, os.path.relpath(d, base), m, public


def run(sources, out_dir=None, get=http_text, minutes=40, delay=0.5, log=print, wait=5):
    out_dir = out_dir or os.path.join(ROOT, "catalog")
    cache_p = os.path.join(out_dir, "license_portal.json")
    try:
        cache = json.load(open(cache_p, encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    t0, rows, asked = time.time(), [], 0
    rules = load_rules(os.path.join(out_dir, "license_rules.json") if os.path.exists(os.path.join(out_dir, "license_rules.json")) else None)
    for repo, base in sources:
        for repo_, rel, m, public in metas(repo, base):
            text = json.dumps(m, ensure_ascii=False)
            hit = PORTAL.search(text)
            lic = m.get("이용조건") or m.get("license") or ""
            pk = hit.group(1) if hit else ""
            if pk and kind_of(lic) not in ("0", "1", "2", "3", "4", "제한 없음"):
                if pk not in cache or cache[pk].startswith("읽기 실패"):
                    if time.time() - t0 < minutes * 60:
                        cache[pk] = portal_license(pk, hit.group(2), get=get, wait=wait)
                        asked += 1
                        time.sleep(delay)
                if cache.get(pk) and not cache[pk].startswith("읽기 실패"):
                    lic = cache[pk]
            k = kind_of(lic)
            why = ""
            if k == "확인 필요":
                r = by_rule(rel, rules)
                if r:
                    k, why = r["판정"], (r["근거"] + (f" ({r['근거 주소']})" if r.get("근거 주소") else ""))
            name = str(m.get("자료") or m.get("name") or "")[:80]
            rows.append({"판단 근거": why, "출처 표시 문구": credit(k, name, str(m.get("원천") or "")[:160], src_lic=str(lic)),
                         "저장소": repo_, "자료id": rel, "자료": str(m.get("자료") or m.get("name") or "")[:80], "원천": str(m.get("원천") or "")[:160],
                         "포털 번호": pk, "이용조건": re.sub(r"\s+", " ", str(lic))[:120], "유형": k, "공개 정리본": "있음" if public else "없음",
                         "조치": action(k, public)})
    os.makedirs(out_dir, exist_ok=True)
    json.dump(cache, open(cache_p, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)
    with open(os.path.join(out_dir, "license_check.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    summary = {}
    for r in rows:
        summary.setdefault(r["저장소"], {}).setdefault(r["유형"], [0, 0])
        summary[r["저장소"]][r["유형"]][0] += 1
        summary[r["저장소"]][r["유형"]][1] += r["공개 정리본"] == "있음"
    order = ["제한 없음", "0", "1", "2", "출처 표시", "보호 안 됨", "목록만", "파생", "3", "4", "협의 필요", "확인 필요"]
    lines = ["# 이용조건(공공누리 유형) 점검표", "", f"만든 날: {time.strftime('%Y-%m-%d')} · 자료 {len(rows)}개 · 이번에 포털에서 읽은 것 {asked}개 · 자세히 license_check.csv", "",
             "| 저장소 | 유형 | 자료 수 | 그중 공개 정리본·집계 있음 |", "|---|---|---|---|"]
    for repo in summary:
        for k in sorted(summary[repo], key=lambda x: order.index(x) if x in order else 99):
            n, pub = summary[repo][k]
            lines.append(f"| {repo} | {'공공누리 ' + k + '유형' if k in ('0', '1', '2', '3', '4') else k} | {n} | {pub} |")
    lines += ["", "- 3·4유형(변경금지): 정리본·시군구 집계를 공개하지 않는다. 원본은 받은 그대로 Release 에만.",
              "- 확인 필요: 원천 누리집 약관을 읽어 meta.json 이용조건에 유형을 적을 때까지 새 정리본을 늘리지 않는다.",
              "- 1·2유형: 공공누리 표준 출처 문구를 붙인다(license_check.csv '출처 표시 문구' 칸).",
              "- 출처 표시·보호 안 됨·목록만·파생: catalog/license_rules.json 판단표로 정한 것(근거는 '판단 근거' 칸).",
              "- 협의 필요: 문화공공데이터광장 자료. 공공누리 표시가 없어 원천과 협의하거나 공개 정리본을 뺄지 사용자가 정한다."]
    open(os.path.join(out_dir, "license_check.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    log(f"이용조건 점검: 자료 {len(rows)} · 포털에서 읽음 {asked}")
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--other", action="append", default=[], help="저장소이름=경로 (culture-files=../culture-files)")
    ap.add_argument("--minutes", type=int, default=40)
    a = ap.parse_args()
    run([("gov-lib-data", ROOT)] + [tuple(x.split("=", 1)) for x in a.other], minutes=a.minutes)
