"""정책연구관리시스템(프리즘, www.prism.go.kr) 문화 분야 정책연구 목록·보고서 원문.

프리즘 누리집이 쓰는 공개 검색(키 없음)으로 문화 분야 낱말을 찾아, 과제 목록(공개)과 최종보고서 원문(비공개 저장소용)을 받는다.
- list    : data/research/prism.csv, prism.meta.json  (과제명·기관·기간·상태·분야·키워드·원천 주소. 사람 이름은 두지 않음)
- reports : --out 폴더에 최종보고서 원문(files/), 본문 텍스트(text/, 전화·이메일 가림), index.csv. --have 의 index.csv 에 있는 것은 건너뜀
"""
import argparse
import csv
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import research as R  # noqa: E402  문화 분야 낱말을 같이 쓴다

PRTL = "https://api.prism.go.kr/prism-be-prtl"
ASMT = "https://api.prism.go.kr/prism-be-asmt"
HOME = "https://www.prism.go.kr/homepage/asmt/"
UA = {"User-Agent": "Mozilla/5.0 (gov-lib-data collector; +https://github.com/altarry-prog/gov-lib-data)",
      "Content-Type": "application/json", "Origin": "https://www.prism.go.kr", "Referer": "https://www.prism.go.kr/"}
QUERIES = ["도서관", "독서", "문화", "예술", "문화예술", "공연", "전시", "박물관", "미술관", "관광", "축제", "문화재", "국가유산",
           "콘텐츠", "영화", "출판", "체육", "스포츠", "평생학습", "인문", "생활문화", "문화도시", "지역문화", "문화시설"]
FINAL = "D0150004"   # 최종(결과)보고서
OUT = "data/research"
TAG = re.compile(r"<!H[SE]>|<[^>]+>")


def post(url, body, raw=False, timeout=120):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read()
    return b if raw else json.loads(b.decode("utf-8", "replace"))


def clean(s):
    return re.sub(r"\s+", " ", TAG.sub("", s or "")).strip()


def ymd(s):
    s = re.sub(r"\D", "", s or "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 else s


def search(query, collection, post=post, per=100, max_pages=100, delay=0.3, log=None, failed=None):
    """쪽을 넘기며 모은다. 새 결과가 안 나오면(같은 쪽 반복) 멈춘다.
    첫 쪽부터 못 받으면 failed(목록)에 query 를 넣는다 — 프리즘이 통째로 응답하지 않는지 run_list 가 판단한다."""
    out, seen, start, part = [], set(), 0, {}
    for _ in range(max_pages):
        r = None
        for i in range(4):   # 응답이 중간에 끊겨도(IncompleteRead 등) 다시 시도(2026-11-30: 한 번 끊겨 실행 전체가 멈춤)
            try:
                r = post(PRTL + "/search/totalSearch.do", {"query": query, "collection": collection, "startCount": start, "listCount": per})
                break
            except Exception as e:  # noqa: BLE001
                if log:
                    log(f"  다시 시도 {i + 1}: {query} {start} — {str(e)[:80]}")
                time.sleep(5 * (i + 1))
        if r is None:
            if log:
                log(f"  건너뜀: {collection} '{query}' {start}쪽(4번 실패) — 다음 실행에서 다시")
            if failed is not None and start == 0:
                failed.append(query)
            break
        part = (r.get(collection) or {})
        got = part.get("searchResultList") or []
        new = [x for x in got if x.get("DOCID") not in seen]
        seen.update(x.get("DOCID") for x in got)
        out += new
        start += per
        if not new or start >= int(part.get("totalCount") or 0):
            break
        time.sleep(delay)
    if log:
        log(f"  {collection} '{query}': {len(out)} (전체 {part.get('totalCount')})")
    return out


DOWN_AFTER = 2   # 첫 쪽부터 못 받는 낱말이 연달아 이만큼이면 프리즘이 응답하지 않는 것으로 본다


def run_list(root=".", post=post, today=None, queries=QUERIES, log=print, delay=0.3, budget_min=45):
    """2026-12-05: 프리즘이 통째로 응답하지 않아(시간 초과) 낱말마다 9분씩 다시 시도하다 실행 3시간 한도로 취소됐고,
    앞 단계에서 받은 목록까지 올리지 못했다. 낱말이 연달아 DOWN_AFTER 번 첫 쪽부터 실패하면 이번 목록은 건너뛰고
    (있던 prism.csv·prism_files.csv 는 그대로 둔다) None 을 돌려준다. 과제를 하나도 못 받았을 때도 덮어쓰지 않는다."""
    today = today or datetime.date.today().isoformat()
    tasks, reports = {}, {}
    run = 0
    for q in queries:
        failed = []
        t = search(q, "task_inform", post=post, delay=delay, log=log, failed=failed)
        run = run + 1 if failed else 0
        if run >= DOWN_AFTER:
            log(f"프리즘 응답 없음: 낱말 {run}개 연달아 실패 — 이번 목록은 건너뜀(있던 목록 그대로, 다음 실행에서 다시)")
            return None
        for x in t:
            tasks.setdefault(x["ASMT_ID"], x)
        log(f"{q}: 과제 {len(t)} → 누적 과제 {len(tasks)}")
    if not tasks:
        log("프리즘 과제 0건 — 있던 목록을 덮어쓰지 않음")
        return None
    culture = [aid for aid, x in tasks.items() if R.culture_axes(clean(x.get("ASMT_NM")) + " " + clean(x.get("KYWD_CN")))]
    # 이미 찾아 본 과제는 다시 찾지 않는다(prism_looked.txt). 한 번 실행에 budget_min 분까지만.
    lp = os.path.join(root, OUT, "prism_looked.txt")  # 과제명으로 찾아 본 과제
    looked = set(open(lp, encoding="utf-8").read().split()) if os.path.exists(lp) else set()
    fp = os.path.join(root, OUT, "prism_files.csv")
    if os.path.exists(fp):
        for r in csv.DictReader(open(fp, encoding="utf-8-sig")):
            reports.setdefault(r["과제번호"], []).append({"FILE_TYPE_CD": r["fileTypeCd"], "FILE_SN": r["fileSn"], "FILE_WKKY": r["fileWkky"],
                                                       "PDF_TRSF_TRGT_YN": r["pdfTrsfYn"], "FILE_NM": r["파일명"], "FILE_SZ": r["크기"]})
    todo = [a for a in culture if a not in looked]
    log(f"문화 분야 과제 {len(culture)} — 보고서 찾을 과제 {len(todo)} (이미 {len(looked & set(culture))})")
    t0 = time.time()
    for i, aid in enumerate(todo):
        if time.time() - t0 > budget_min * 60:
            log(f"시간 다 씀: {i}/{len(todo)} 까지 찾음, 나머지는 다음 실행")
            break
        try:
            title = clean(tasks[aid].get("ASMT_NM"))[:40]
            rp = search(title, "report", post=post, per=30, max_pages=1, delay=0)
        except Exception as e:  # noqa: BLE001
            log(f"파일 찾기 실패 {aid}: {str(e)[:60]}")
            continue
        reports[aid] = [x for x in rp if x.get("ASMT_ID") == aid and x.get("FILE_TYPE_CD") == FINAL]
        looked.add(aid)
        if i % 200 == 0:
            log(f"  {i}/{len(todo)}")
        time.sleep(delay)
    os.makedirs(os.path.join(root, OUT), exist_ok=True)
    with open(lp, "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(looked)))
    rows = []
    for aid, x in tasks.items():
        title, kw = clean(x.get("ASMT_NM")), clean(x.get("KYWD_CN"))
        axes = R.culture_axes(title + " " + kw)
        if not axes:
            continue
        reps = reports.get(aid, [])
        rows.append({"과제번호": aid, "발주기관": clean(x.get("INST_NM")), "과제명": title, "연구시작": ymd(x.get("RSCH_BGNG_YMD")),
                     "연구종료": ymd(x.get("RSCH_END_YMD")), "발행연도": x.get("PBLCN_YR", ""), "진행상태": clean(x.get("PRGRS_STTS_NM")),
                     "연구분야": clean(x.get("CLSF_SYS_NM")), "키워드": kw, "분야": " / ".join(axes),
                     "최종보고서": len(reps), "보고서 크기": sum(int(r.get("FILE_SZ") or 0) for r in reps), "원천": HOME + aid})
    rows.sort(key=lambda r: (r["연구종료"], r["과제번호"]), reverse=True)
    os.makedirs(os.path.join(root, OUT), exist_ok=True)
    R.write(os.path.join(root, OUT, "prism.csv"), rows)
    files = [{"과제번호": aid, "fileTypeCd": r["FILE_TYPE_CD"], "fileSn": r["FILE_SN"], "fileWkky": r.get("FILE_WKKY", ""),
              "pdfTrsfYn": r.get("PDF_TRSF_TRGT_YN", "N"), "파일명": clean(r.get("FILE_NM")), "크기": r.get("FILE_SZ", "")}
             for aid, rs in reports.items() if any(x["과제번호"] == aid for x in rows) for r in rs]
    R.write(os.path.join(root, OUT, "prism_files.csv"), files)
    meta = {"자료": "정책연구관리시스템(프리즘) 문화 분야 정책연구 과제 목록", "원천": "https://www.prism.go.kr", "원천 API": PRTL + "/search/totalSearch.do",
            "찾는 낱말": queries, "수집일": today, "기준일": "프리즘 등록일(과제마다)", "이용조건": "프리즘 공개 과제 정보. 보고서 원문은 과제마다 공공누리 조건이 달라 공개 저장소에 두지 않음(비공개 culture-research)",
            "과제": len(rows), "최종보고서 있는 과제": sum(1 for r in rows if r["최종보고서"]), "최종보고서 파일": len(files),
            "최종보고서 크기(MB)": round(sum(int(f["크기"] or 0) for f in files) / 1e6, 1), "보고서 찾아 본 과제": len(looked & {r["과제번호"] for r in rows}), "뺀 칸": "책임연구원·담당공무원 이름(검색 결과의 본문 발췌 FILE_CONTENT 포함)", "상태": "성공" if looked >= {r["과제번호"] for r in rows} else "일부(보고서 찾기 이어서)"}
    with open(os.path.join(root, OUT, "prism.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("과제", "최종보고서 있는 과제", "최종보고서 파일", "최종보고서 크기(MB)")}, ensure_ascii=False))
    return meta


MASK = [(re.compile(r"\b0\d{1,2}[-.)\s]\d{3,4}[-.\s]\d{4}\b"), "[전화]"), (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[메일]")]


def to_text(path):
    if shutil.which("pdftotext") and path.lower().endswith(".pdf"):
        try:
            return subprocess.run(["pdftotext", "-layout", "-q", path, "-"], capture_output=True, timeout=180).stdout.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return ""
    return ""


def mask(t):
    for p, r in MASK:
        t = p.sub(r, t)
    return t


SKIP = "prism_report_skip.json"   # 받을 수 없는 원문(401·404·파일 아님·95MB 넘음) → 며칠 동안 다시 시도하지 않음
SKIP_DAYS = 30
MAX_MB = 1900   # 2026-12-07: 원문은 저장소가 아니라 Release 첨부(파일 하나 2GiB 한도)로 올리므로 95MB 제한을 풂(136건이 여기 걸렸음)
GONE = (401, 403, 404, 410)       # 서버가 '이 파일은 줄 수 없다'고 답함 = 프리즘이 죽은 것이 아님


def load_skip(root, today):
    """2026-12-06: 받을 수 없는 원문 약 240건(401 Unauthorized 119, 파일 아님 80, 95MB 넘음 45)을 기억하지 않아
    실행마다 맨 앞 300건 자리를 그 실패들이 다시 차지했다 → 실행당 새 보고서가 54건뿐. 이제 기록해 두고 SKIP_DAYS 동안 건너뛴다."""
    p = os.path.join(root, OUT, SKIP)
    skip = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    t = datetime.date.fromisoformat(today)
    # 2026-12-07: 판 2 부터 원본(PDF 바꾸기 없이)도 시도하고 95MB 넘는 것도 받음 → 그 전에 적힌 것(판 없음)은 한 번 다시 시도
    live = {k: v for k, v in skip.items() if v.get("판") == 2 and (t - datetime.date.fromisoformat(v.get("날짜", today))).days < SKIP_DAYS}
    return p, skip, live


def run_reports(root=".", out="reports", have=None, max_n=600, post=post, today=None, log=print, delay=1.0, minutes=None, clock=time.time, max_gb=8):
    today = today or datetime.date.today().isoformat()
    files = list(csv.DictReader(open(os.path.join(root, OUT, "prism_files.csv"), encoding="utf-8-sig")))
    tasks = {r["과제번호"]: r for r in csv.DictReader(open(os.path.join(root, OUT, "prism.csv"), encoding="utf-8-sig"))}
    done = set()
    if have and os.path.exists(have):
        done = {r["파일키"] for r in csv.DictReader(open(have, encoding="utf-8-sig"))}
    os.makedirs(os.path.join(out, "files"), exist_ok=True)
    os.makedirs(os.path.join(out, "text"), exist_ok=True)
    sp, skip, live = load_skip(root, today)
    idx, run, t0, seen, todo = [], 0, clock(), set(), []
    for f in files:   # 같은 파일키가 두 번 있으면 한 번만(12-06 두 번 받음 2건)
        k = f"{f['과제번호']}_{f['fileSn']}"
        if k in done or k in live or k in seen:
            continue
        seen.add(k)
        todo.append(f)
    todo = todo[:max_n]
    log(f"받을 보고서 {len(todo)} (이미 {len(done)}, 받을 수 없어 건너뜀 {len(live)}, 전체 {len(files)})")

    def gone(key, why):
        skip[key] = {"날짜": today, "까닭": why, "판": 2}
        log(f"건너뜀 {key}: {why} — {SKIP_DAYS}일 뒤 다시")

    for f in todo:
        if sum(int(r["크기"]) for r in idx) > max_gb * 1024 ** 3:   # 러너 디스크(약 14GB)를 넘지 않게 한 실행에 8GB까지
            log(f"이번 실행 {max_gb}GB 다 씀 — 나머지는 다음 실행에서")
            break
        if minutes and clock() - t0 > minutes * 60:
            log(f"시간 {minutes}분 다 씀 — 나머지는 다음 실행에서")
            break
        key = f"{f['과제번호']}_{f['fileSn']}"
        ext = os.path.splitext(f["파일명"])[1].lower() or ".pdf"
        name = re.sub(r"[^0-9A-Za-z_\-]", "_", key) + ext
        def dl(pdf):
            return post(ASMT + "/v1/progress/download-file", {"asmtId": f["과제번호"], "fileTypeCd": f["fileTypeCd"], "fileSn": f["fileSn"],
                                                              "fileWkky": f["fileWkky"], "pdfTrsfYn": pdf}, raw=True, timeout=900)

        def not_file(x):
            return len(x) < 200 or x[:200].lstrip().lower().startswith((b"<!doctype", b"<html", b"{"))

        try:
            try:
                b = dl(f["pdfTrsfYn"])
                bad = not_file(b)
            except Exception as e:  # noqa: BLE001
                if getattr(e, "code", None) not in GONE:
                    raise
                b, bad = None, e
            # 2026-12-07: 401 210건 중 209건이 'PDF로 바꿔 받기(pdfTrsfYn=Y)'였고 대부분 hwp·zip·egg·pptx — 바꿀 수 없는 파일.
            # PDF 바꾸기에서 막히면 원본 그대로(N) 한 번 더 받는다.
            if bad and f["pdfTrsfYn"] == "Y":
                try:
                    b2 = dl("N")
                    if not not_file(b2):
                        b, bad = b2, False
                        name = os.path.splitext(name)[0] + (os.path.splitext(f["파일명"])[1].lower() or ".bin")
                except Exception as e2:  # noqa: BLE001
                    if getattr(e2, "code", None) not in GONE:
                        raise
            if isinstance(bad, Exception):
                raise bad
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            if code in GONE:   # 이 파일만 못 줌(서버는 답함) → 기록하고 다음 파일. 연달아 실패로 세지 않는다
                gone(key, f"HTTP {code}")
                run = 0
                continue
            log(f"실패 {key}: {str(e)[:80]}")
            run += 1
            if run >= DOWN_AFTER * 3:   # 연달아 6번 못 받으면 프리즘이 응답하지 않는 것으로 보고 멈춤(받은 것은 그대로 올림)
                log(f"프리즘 응답 없음: 연달아 {run}번 실패 — 나머지는 다음 실행에서")
                break
            continue
        run = 0
        if bad:
            gone(key, "파일 아님")
            continue
        if len(b) > MAX_MB * 1024 * 1024:
            gone(key, f"{MAX_MB}MB 넘음")
            continue
        p = os.path.join(out, "files", name)
        with open(p, "wb") as fh:
            fh.write(b)
        txt = mask(to_text(p))
        if txt.strip():
            t = tasks.get(f["과제번호"], {})
            with open(os.path.join(out, "text", re.sub(r"\.[^.]+$", ".md", name)), "w", encoding="utf-8") as fh:
                fh.write(f"# {t.get('과제명', '')}\n\n- 발주기관: {t.get('발주기관', '')}\n- 원천: {t.get('원천', '')}\n- 원문 파일: {name}\n- 수집일: {today}\n\n{txt}")
        t = tasks.get(f["과제번호"], {})
        idx.append({"파일키": key, "과제번호": f["과제번호"], "발주기관": t.get("발주기관", ""), "과제명": t.get("과제명", ""), "연구종료": t.get("연구종료", ""),
                    "분야": t.get("분야", ""), "원문 파일": name, "원래 이름": f["파일명"], "크기": len(b), "sha256": hashlib.sha256(b).hexdigest(),
                    "본문 텍스트": "있음" if txt.strip() else "없음(PDF 아님 또는 글자 없음)", "수집일": today, "원천": t.get("원천", ""),
                    "이용조건": "프리즘 공개 보고서(과제별 공공누리 조건 확인 필요). 비공개 보관"})
        skip.pop(key, None)   # 예전에 못 받았던 것을 이번에 받음
        log(f"받음 {key} {len(b)//1024}KB")
        time.sleep(delay)
    R.write(os.path.join(out, "new_index.csv"), idx, ["파일키", "과제번호", "발주기관", "과제명", "연구종료", "분야", "원문 파일", "원래 이름", "크기", "sha256",
                                                       "본문 텍스트", "수집일", "원천", "이용조건"])
    os.makedirs(os.path.dirname(sp), exist_ok=True)
    with open(sp, "w", encoding="utf-8") as fh:
        json.dump(dict(sorted(skip.items())), fh, ensure_ascii=False, indent=0)
    log(f"받은 보고서 {len(idx)}")
    return idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "reports"])
    ap.add_argument("--out", default="reports")
    ap.add_argument("--have", default=None)
    ap.add_argument("--max", type=int, default=600)
    ap.add_argument("--minutes", type=float, default=None)
    a = ap.parse_args()
    if a.cmd == "list":
        if run_list() is None:
            print("::warning::프리즘 목록 건너뜀(응답 없음) — 있던 목록으로 다음 단계 진행")
    else:
        run_reports(out=a.out, have=a.have, max_n=a.max, minutes=a.minutes)


if __name__ == "__main__":
    main()
