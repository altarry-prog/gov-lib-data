"""도서관·독서·문화·AI 관련 법령 원문과 개정 이력(국가법령정보센터 DRF).

원천: 국가법령정보 공동활용 OPEN API(https://open.law.go.kr) — 키 LAW_OC(환경변수, 기록에서 가림).
- 찾기  lawSearch.do?target=law&type=JSON&query=<이름>&nw=1(현행)·3(시행예정)·2(연혁)
- 원문  lawService.do?target=law&type=JSON&MST=<법령일련번호>
결과(data/law/): index.csv(현행·시행예정 판), history.csv(연혁: 공포일·공포번호·시행일·제개정구분),
<법령명>/<시행일자>_<MST>.md(조문·부칙 원문), meta.json.
법령은 저작권 보호 대상이 아니다(저작권법 제7조). 2026-12-01 H24: 검증 때 법적 근거를 저장소 안에서 대조하려고 만듦.
망 오류는 3번 다시 시도하고, 그래도 안 되면 그 법령만 건너뛰고 기록한다. 건너뛴 법령은 앞서 받은 줄을 그대로 둔다.
2026-12-28: 원천이 통째로 안 닿은 날 법령마다 3분씩 기다리다 작업 시간 한도(30분)에 걸려, 앞 단계에서 받은 자치법규까지 잃었다
→ 시간 예산(BUDGET)을 두고, 잇달아 DOWN 번 안 닿으면 더 묻지 않는다.
사용: python3 collectors/law_texts.py run
"""
import csv
import datetime as dt
import json
import os
import re
import time
import urllib.parse
import urllib.request

BASE = "https://www.law.go.kr/DRF/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "law")
LAWS = ["도서관법", "도서관법 시행령", "도서관법 시행규칙", "독서문화진흥법", "독서문화진흥법 시행령", "독서문화진흥법 시행규칙",
        "작은도서관 진흥법", "작은도서관 진흥법 시행령",
        "인공지능 발전과 신뢰 기반 조성 등에 관한 기본법", "인공지능 발전과 신뢰 기반 조성 등에 관한 기본법 시행령",
        "지능정보화 기본법", "지능정보화 기본법 시행령", "지역문화진흥법", "지역문화진흥법 시행령", "문화기본법",
        "문화예술진흥법", "문화예술진흥법 시행령", "출판문화산업 진흥법", "평생교육법", "장애인차별금지 및 권리구제 등에 관한 법률",
        # 2026-12-03 세분화 표 빈 칸(무용·연극 계획, 지방문화원, 게임·만화, 기록물, 국어) 근거 법령
        "공연법", "공연법 시행령", "지방문화원진흥법", "지방문화원진흥법 시행령", "국어기본법", "국어기본법 시행령",
        "공공기록물 관리에 관한 법률", "게임산업진흥에 관한 법률", "만화진흥에 관한 법률", "영화 및 비디오물의 진흥에 관한 법률",
        "문화유산의 보존 및 활용에 관한 법률", "무형유산의 보전 및 진흥에 관한 법률", "박물관 및 미술관 진흥법", "박물관 및 미술관 진흥법 시행령",
        "문화예술교육 지원법", "국민체육진흥법", "관광진흥법", "콘텐츠산업 진흥법", "문학진흥법", "미술진흥법", "국악진흥법",
        "공예문화산업 진흥법", "대중문화예술산업발전법", "문화예술후원 활성화에 관한 법률"]
BUDGET = 600   # 초. 평소 6분(2026-12-21). 넘으면 남은 법령은 앞서 받은 줄을 두고 끝낸다
DOWN = 3   # 잇달아 이만큼 법령을 못 물으면 원천이 안 닿는 날로 본다
LICENSE = "법령은 저작권법 제7조에 따라 보호받지 않는 저작물. 출처: 법제처 국가법령정보센터"


def http_get(u, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def call(get, path, key, **q):
    u = BASE + path + "?" + urllib.parse.urlencode({"OC": key, "type": "JSON", **q})
    last = ""
    for i in range(3):
        try:
            return json.loads(get(u))
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(2 * (i + 1))
    raise RuntimeError(last or "응답 없음")


def as_list(x):
    return x if isinstance(x, list) else ([x] if isinstance(x, dict) else [])


def search(get, key, name, nw):
    d = call(get, "lawSearch.do", key, target="law", query=name, nw=nw, display=100)
    items = as_list(((d or {}).get("LawSearch") or {}).get("law"))
    return [x for x in items if (x.get("법령명한글") or "").replace(" ", "") == name.replace(" ", "")]


def text_of(x):
    if isinstance(x, str):
        return x.strip()
    if isinstance(x, list):
        return "\n".join(t for t in (text_of(i) for i in x) if t)
    if isinstance(x, dict):
        out = []
        for k in ("조문내용", "항내용", "호내용", "목내용", "부칙내용"):
            if k in x:
                out.append(text_of(x[k]))
        for k in ("항", "호", "목"):
            if k in x:
                out.append(text_of(x[k]))
        return "\n".join(t for t in out if t)
    return ""


def render(d, row):
    law = (d or {}).get("법령") or {}
    lines = [f"# {row['법령명']}", "", f"- 법령ID {row['법령ID']} · 법령일련번호(MST) {row['MST']}",
             f"- 공포 {row['공포일자']} 제{row['공포번호']}호 · 시행 {row['시행일자']} · {row['제개정구분']}",
             f"- 원천: {row['원천주소']}", f"- 이용조건: {LICENSE}",
             f"- 별표 {len(as_list(((law.get('별표') or {}).get('별표단위'))))}개", ""]
    for j in as_list((law.get("조문") or {}).get("조문단위")):
        t = text_of(j)
        if t:
            lines += [t, ""]
    for b in as_list((law.get("부칙") or {}).get("부칙단위")):
        t = text_of(b)
        if t:
            lines += ["## 부칙", t, ""]
    # 2026-12-12: 별표(등록요건·사서 배치기준·시설 기준 등)도 적는다. 해커톤 후보 가(법정 기준 이행)가 별표 2 원문을 씀
    for b in as_list((law.get("별표") or {}).get("별표단위")):
        if not isinstance(b, dict):
            continue
        head = " ".join(x for x in (str(b.get("별표번호") or "").lstrip("0"), b.get("별표제목") or "") if x).strip()
        body = text_of(b.get("별표내용"))
        if head or body:
            lines += [f"## 별표 {head}".rstrip(), body, ""]
    why = law.get("제개정이유") or law.get("개정문")
    if why:
        lines += ["## 제개정이유·개정문", text_of(why if not isinstance(why, dict) else list(why.values())), ""]
    return "\n".join(lines)


def row_of(x, status):
    mst = str(x.get("법령일련번호") or "")
    return {"법령명": x.get("법령명한글", ""), "법령ID": str(x.get("법령ID") or ""), "MST": mst, "공포일자": x.get("공포일자", ""),
            "공포번호": str(x.get("공포번호") or ""), "시행일자": x.get("시행일자", ""), "제개정구분": x.get("제개정구분명", ""),
            "소관부처": x.get("소관부처명", ""), "구분": status,
            "원천주소": f"https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq={mst}" if mst else "https://www.law.go.kr"}


def safe(s):
    return re.sub(r"[^0-9A-Za-z가-힣·()_ -]+", "_", s).strip()[:80]


def before(out):
    """앞서 받은 연혁을 법령 이름(띄어쓰기 뺌)별로. 이번에 못 물은 법령의 줄을 잃지 않으려고 쓴다."""
    p, old = os.path.join(out, "history.csv"), {}
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                old.setdefault(r["법령명"].replace(" ", ""), []).append(r)
    return old


def run(out=OUT, key=None, get=http_get, laws=LAWS, log=print, today=None, clock=time.monotonic):
    key = key or os.environ.get("LAW_OC", "")
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    if not key:
        log("LAW_OC 없음")
        return {"상태": "키 없음"}
    index, hist, skipped, kept = [], [], [], []
    prior, t0, fails, stop = before(out), clock(), 0, ""
    for name in laws:
        if not stop and fails >= DOWN:
            stop = f"원천이 잇달아 {DOWN}번 안 닿음"
        if not stop and clock() - t0 > BUDGET:
            stop = "시간 예산을 다 씀"
        cur, fut, old = [], [], prior.get(name.replace(" ", ""), [])
        try:
            if stop:
                raise RuntimeError(f"{stop} → 이번에는 묻지 않음")
            cur = [row_of(x, "현행") for x in search(get, key, name, 1)]
            fut = [row_of(x, "시행예정") for x in search(get, key, name, 3)]
            old = [row_of(x, "연혁") for x in search(get, key, name, 2)]
            fails = 0
        except Exception as e:  # noqa: BLE001
            fails += 1
            skipped.append(f"{name}: {str(e)[:120]}")
            log(f"  건너뜀 {name}({'앞서 받은 줄 유지' if old else '앞서 받은 것 없음'})")
            if not old:
                continue
            kept.append(name)
            cur, fut = [], []
        allv = {r["MST"]: r for r in old + cur + fut if r["MST"]}.values()
        if not allv:
            skipped.append(f"{name}: 같은 이름 법령 없음")
        # 2026-12-01: API 의 nw 구분과 실제가 어긋나(12-03 시행분이 '연혁'으로 옴) 시행일로 다시 나눈다
        td = today.replace("-", "")
        allv = sorted(allv, key=lambda r: (r["시행일자"], r["MST"]))
        past = [r for r in allv if r["시행일자"] and r["시행일자"] <= td]
        cur_mst = past[-1]["MST"] if past else ""
        for r in allv:
            r["구분"] = "시행예정" if r["시행일자"] > td else ("현행" if r["MST"] == cur_mst else "연혁")
        hist += list(allv)
        for r in [r for r in allv if r["구분"] in ("현행", "시행예정")]:
            p = os.path.join(out, safe(r["법령명"]), f"{r['시행일자']}_{r['MST']}.md")
            # 별표를 적기 전(12-12 이전)에 받은 원문은 한 번 다시 받는다("- 별표 N개" 줄이 없으면)
            stale = os.path.exists(p) and "\n- 별표 " not in open(p, encoding="utf-8").read()
            if (stale or not os.path.exists(p)) and name not in kept:   # 못 물은 법령은 원문도 묻지 않는다
                try:
                    d = call(get, "lawService.do", key, target="law", MST=r["MST"])
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    open(p, "w", encoding="utf-8").write(render(d, r))
                except Exception as e:  # noqa: BLE001
                    skipped.append(f"{name} {r['MST']} 원문: {str(e)[:120]}")
            if not os.path.exists(p):
                continue
            r["원문파일"] = os.path.relpath(p, out)
            index.append(r)
        time.sleep(0.3)
    cols = ["법령명", "구분", "시행일자", "공포일자", "공포번호", "제개정구분", "소관부처", "법령ID", "MST", "원천주소"]
    seen, hrows = set(), []
    for r in sorted(hist, key=lambda r: (r["법령명"], r["시행일자"], r["MST"])):
        if (r["법령명"], r["MST"]) not in seen:
            seen.add((r["법령명"], r["MST"]))
            hrows.append(r)
    for fn, rows, c in (("index.csv", index, cols + ["원문파일"]), ("history.csv", hrows, cols)):
        with open(os.path.join(out, fn), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=c, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    meta = {"원천": "법제처 국가법령정보센터 OPEN API", "원천주소": "https://open.law.go.kr", "호출": [BASE + "lawSearch.do", BASE + "lawService.do"],
            "수집일": today, "이용조건": LICENSE, "대상법령": laws, "원문": len(index), "연혁": len(hrows), "건너뜀": skipped, "앞서 받은 것 유지": kept,
            "상태": "일부" if skipped else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"법령 원문 {len(index)}건, 연혁 {len(hrows)}건, 건너뜀 {len(skipped)}, 앞서 받은 것 유지 {len(kept)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
