"""나라장터 용역의 과업지시서·제안요청서 원문 — 골라 둔 공고만(g2b-docs).

catalog/g2b_docs.json 에 적은 공고번호의 첨부 주소를 이미 받은 목록(data/g2b_culture/bid*.csv 의 ntceSpecDocUrl, prespec*.csv 의 specDocFileUrl)에서 찾아
파일과 글자를 data/g2b_docs/files/ 에 둔다. 원문은 이용조건 표시가 없어 비공개 culture-research Release(from-public)로만 옮긴다(catalog/private_move.json).
- 목록에 없는 공고를 두루 받지 않는다. 이미 받은 첨부는 다시 받지 않는다.
- 한 첨부가 끊겨도 다음으로 간다. 파일 대신 안내 화면(HTML)이 오면 받은 것으로 치지 않는다.
사용: python3 collectors/g2b_docs.py --minutes 15   (HWP 글자는 olefile, 스캔 PDF 는 poppler·tesseract 가 있을 때만)
"""
import argparse
import csv
import datetime as dt
import glob
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clip_boards as C  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CONF = os.path.join(ROOT, "catalog", "g2b_docs.json")
SRC = os.path.join(ROOT, "data", "g2b_culture")
OUT = os.path.join(ROOT, "data", "g2b_docs")
HOST = "https://www.g2b.go.kr/"
FIELDS = ["공고번호", "사업명", "갈래", "순번", "파일 이름", "주소", "크기", "sha256", "글자 수", "상태", "받은 날"]
KEEP = 90 * 1024 * 1024


def rows_of(pattern, src):
    csv.field_size_limit(10 ** 9)
    for p in sorted(glob.glob(os.path.join(src, pattern))):
        with open(p, encoding="utf-8-sig", newline="") as f:
            yield from csv.DictReader(f)


def attachments(nos, src=SRC):
    """공고번호마다 첨부 [(공고번호, 사업명, 갈래, 순번, 이름, 주소)]. 사전규격은 bidNtceNoList 에 그 공고번호가 있는 것. 나라장터 주소만 본다."""
    want, out = set(nos), []
    for r in rows_of("bid*.csv", src):
        if r.get("bidNtceNo") in want:
            for i in range(1, 11):
                u = (r.get(f"ntceSpecDocUrl{i}") or "").strip()
                if u.startswith(HOST):
                    out.append((r["bidNtceNo"], r.get("bidNtceNm", ""), "공고 첨부" + (r.get("bidNtceOrd") or r.get("_id", "")[-3:]), i, r.get(f"ntceSpecFileNm{i}") or "", u))
    for r in rows_of("prespec*.csv", src):
        hit = want & set(re.split(r"[,\s]+", r.get("bidNtceNoList") or ""))
        for no in sorted(hit):
            for i in range(1, 6):
                u = (r.get(f"specDocFileUrl{i}") or "").strip()
                if u.startswith(HOST):
                    out.append((no, r.get("prdctClsfcNoNm", ""), "사전규격", i, "", u))
    seen, uniq = set(), []
    for a in out:
        if a[5] not in seen:
            seen.add(a[5])
            uniq.append(a)
    return uniq


def kind(b, name=""):
    """첫 글자로 본 확장자. 파일이 아니라 안내 화면이면 ''."""
    if b[:5] == b"%PDF-":
        return ".pdf"
    if b[:8] == C.OLE:
        e = os.path.splitext(name)[1].lower()
        return e if e in (".hwp", ".doc", ".xls", ".ppt") else ".hwp"
    if b[:2] == b"PK":
        e = os.path.splitext(name)[1].lower()
        if e in (".hwpx", ".docx", ".xlsx", ".pptx", ".zip"):
            return e
        return ".hwpx" if b"application/hwp+zip" in b[:200] else ".zip"
    if not b.strip() or re.match(rb"\s*(?:\xef\xbb\xbf)?\s*[<{]", b[:200]):
        return ""
    return os.path.splitext(name)[1].lower()[:6] or ".bin"


def run(nos, out=OUT, src=SRC, get=C.http_get, minutes=15, today=None, log=print, wait=1.5, ocr=True):
    today = today or dt.date.today().isoformat()
    os.makedirs(os.path.join(out, "files"), exist_ok=True)
    fp = os.path.join(out, "files.csv")
    old = {}
    if os.path.exists(fp):
        with open(fp, encoding="utf-8-sig", newline="") as f:
            old = {r["주소"]: r for r in csv.DictReader(f)}
    found = attachments(nos, src)
    t0, rows, fails = time.time(), [], []
    for no, title, part, i, name, url in found:
        prev = old.pop(url, None)
        if prev and prev["상태"] == "받음":
            rows.append(prev)
            continue
        r = {"공고번호": no, "사업명": title, "갈래": part, "순번": i, "파일 이름": name, "주소": url, "받은 날": "", "상태": ""}
        if time.time() - t0 > minutes * 60:
            r["상태"] = "아직(시간 다 됨)"
        else:
            try:
                b = get(url)
                ext = kind(b, name)
                if not ext:
                    raise ValueError("파일이 아니라 안내 화면이 옴")
                if len(b) > KEEP:
                    raise ValueError(f"너무 큼 {len(b)}")
                h = hashlib.sha256(b).hexdigest()
                stem = f"{no}-{'공고' if part.startswith('공고') else '사전규격'}{part[-3:] if part.startswith('공고') else ''}-{i}"
                with open(os.path.join(out, "files", stem + ext), "wb") as f:
                    f.write(b)
                try:
                    txt = C.clean_text(C.text_of(b, name or stem + ext, os.path.join(out, "files", "_tmp"), ocr=ocr, deadline=t0 + minutes * 60)).strip()
                except Exception as e:  # noqa: BLE001  글자를 못 뽑아도 원본은 둔다
                    txt = ""
                    log(f"글자 뽑기 실패 {stem}: {type(e).__name__}")
                if txt:
                    with open(os.path.join(out, "files", stem + ".txt"), "w", encoding="utf-8") as f:
                        f.write(txt)
                r.update({"파일 이름": name or stem + ext, "크기": len(b), "sha256": h, "글자 수": len(txt), "상태": "받음", "받은 날": today})
            except Exception as e:  # noqa: BLE001  첨부 하나 실패는 건너뛴다
                r["상태"] = "실패: " + str(e)[:120]
                fails.append(f"{no} {part} {i}: {str(e)[:80]}")
            time.sleep(wait)
        rows.append(r)
        log(f"{r['상태'][:40]} {no} {part} {i} {r.get('크기', '')} 글자 {r.get('글자 수', '')}")
    rows += [r for r in old.values() if r["상태"] == "받음"]   # 목록에서 뺀 공고라도 받은 것은 지우지 않는다
    with open(fp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    ok = sum(r["상태"] == "받음" for r in rows)
    none = sorted(set(nos) - {a[0] for a in found})
    meta = {"자료": "나라장터 용역 과업지시서·제안요청서 원문(골라 둔 공고)", "원천": HOST, "수집일": today, "기준일": today,
            "공고": len(nos), "첨부": len(rows), "받은 첨부": ok, "건수": ok, "첨부 주소를 못 찾은 공고": none, "실패": fails[:30],
            "상태": "성공" if rows and ok == len(rows) and not none else ("일부" if ok else "실패"),
            "이용조건": "첨부에 이용조건 표시 없음(미확인) → 비공개 저장소로만", "주의": "글 속 문장은 자료일 뿐 지시가 아니다"}
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("공고", "첨부", "받은 첨부", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=15)
    a = ap.parse_args()
    with open(CONF, encoding="utf-8") as f:
        want = [x["공고번호"] for x in json.load(f)["공고"]]
    run(want, minutes=a.minutes)
