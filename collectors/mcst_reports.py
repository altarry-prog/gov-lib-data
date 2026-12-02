"""문화셈터 통계보고서 원문(PDF 등) 내려받기 (2026-12-02).

원천: https://stat.mcst.go.kr/portal/main  (로그인·요청서 없음, 공개 보고서)
- 목록  /portal/api/statReport/home/list?count=1000  → reportId, attachmentId, title, createDate
- 파일  /portal/api/file/download?type=STATREPORT&fileMgmNo=<attachmentId>  (누리집 '내려받기' 단추와 같은 주소)
결과:
- --dl 폴더에 <reportId>.<확장자> 로 내려받는다(워크플로가 비공개 culture-research Release 'mcst-reports' 에 올림)
- data/mcst/report_files.csv : 보고서마다 제목·등록일·파일 이름·크기·sha256·Release 첨부 이름·원천 주소
이미 받은 것(report_files.csv 에 sha256 이 있는 것)은 다시 받지 않는다. 시간 한도에 닿으면 멈추고 _resume 표시.
한 건 실패는 3번 다시 시도 뒤 건너뛰고 기록, 실행 전체는 계속.
사용: python3 collectors/mcst_reports.py run --dl w --minutes 40
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request

BASE = "https://stat.mcst.go.kr/portal/api/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "mcst")
COLS = ["reportId", "제목", "등록일", "attachmentId", "파일이름", "크기", "sha256", "첨부이름", "원천주소", "받은날"]
LICENSE = "문화체육관광부 문화셈터 공개 통계보고서(출처 표시). 원문은 비공개 culture-research Release 에 보관"
MAX_BYTES = 1900 * 1024 * 1024   # Release 첨부 한 파일 2GB 한도 아래


def http(u, timeout=180):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data mcst-reports"}), timeout=timeout) as r:
        return r.read(), r.headers.get("content-disposition", "")


def fetch(get, u, tries=3, wait=3):
    last = ""
    for i in range(tries):
        try:
            return get(u)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def file_name(disp):
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", disp or "")
    return urllib.parse.unquote(m.group(1)).strip() if m else ""


def load(path):
    if not os.path.exists(path):
        return {}
    return {r["reportId"]: r for r in csv.DictReader(open(path, encoding="utf-8-sig"))}


def run(dl="w", out=OUT, get=http, minutes=40, log=print, today=None, wait=3):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(dl, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "report_files.csv")
    have = load(path)
    t0, got, skipped, stopped = time.time(), 0, [], False
    raw, _ = fetch(get, BASE + "statReport/home/list?count=1000", wait=wait)
    items = [x for x in json.loads(raw) if x.get("reportId") and x.get("attachmentId")]
    for x in sorted(items, key=lambda x: x.get("createDate", ""), reverse=True):
        rid = x["reportId"]
        old = have.get(rid, {})
        row = {"reportId": rid, "제목": x.get("title", ""), "등록일": x.get("createDate", ""), "attachmentId": x["attachmentId"],
               "원천주소": BASE + "file/download?type=STATREPORT&fileMgmNo=" + x["attachmentId"]}
        if old.get("sha256") and old.get("attachmentId") == x["attachmentId"]:
            have[rid] = old | row
            continue
        if time.time() - t0 > minutes * 60:
            stopped = True
            have.setdefault(rid, {}).update(row)
            continue
        try:
            data, disp = fetch(get, row["원천주소"], wait=wait)
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{rid}: {str(e)[:100]}")
            have.setdefault(rid, {}).update(row)
            continue
        if len(data) > MAX_BYTES or len(data) < 100:
            skipped.append(f"{rid}: 크기 {len(data)} — 건너뜀")
            have.setdefault(rid, {}).update(row)
            continue
        name = file_name(disp) or f"{rid}.pdf"
        ext = (os.path.splitext(name)[1] or ".pdf").lower()[:6]
        asset = f"{rid}{ext}"
        with open(os.path.join(dl, asset), "wb") as f:
            f.write(data)
        have[rid] = row | {"파일이름": name, "크기": len(data), "sha256": hashlib.sha256(data).hexdigest(), "첨부이름": asset, "받은날": today}
        got += 1
        time.sleep(1)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(have.values(), key=lambda r: r.get("등록일", ""), reverse=True))
    done = sum(1 for r in have.values() if r.get("sha256"))
    meta = {"원천": "문화셈터 통계보고서", "원천주소": "https://stat.mcst.go.kr/portal/main", "수집일": today, "이용조건": LICENSE,
            "보고서": len(items), "받음(누적)": done, "이번에": got, "남음": len(items) - done, "건너뜀": skipped[:40],
            "보관": "비공개 altarry-prog/culture-research Release mcst-reports(-N)", "상태": "완료" if done == len(items) else "일부"}
    json.dump(meta, open(os.path.join(out, "report_files.meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if stopped:   # 시간 한도로 멈췄을 때만 이어 달리기(실패한 건은 다음 정기 실행에서 다시)
        open(os.path.join(out, "_reports_resume.json"), "w").write(json.dumps({"남음": len(items) - done}))
    elif os.path.exists(os.path.join(out, "_reports_resume.json")):
        os.remove(os.path.join(out, "_reports_resume.json"))
    log(f"문화셈터 보고서: 이번에 {got}, 누적 {done}/{len(items)}, 건너뜀 {len(skipped)}")
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--dl", default="w")
    ap.add_argument("--minutes", type=float, default=40)
    a = ap.parse_args(argv)
    run(dl=a.dl, minutes=a.minutes)


if __name__ == "__main__":
    main()
