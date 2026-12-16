"""문화셈터 MDSS 조사 원자료 파일을 누리집의 정식 요청서를 거쳐 받는다(사용자 결정 2026-12-01: 227개 모두 정식 요청).

누리집 MDSS 화면과 같은 순서로 한 파일씩:
1) 요청서 제출  POST /portal/api/mdss/savePostRequest  (소속·사용목적·파일 형식 등, 누리집 '요청서 작성' 창과 같은 칸)
2) 내려받기     GET  /portal/api/file/download?type=MDSS&anlClsId=&fileMgmNo=&creTme=&reqFileType=
3) 내려받기 기록 GET  /portal/api/insertExcelDownLog?downMenu=MDSS&downCntn=<파일 이름>
- 파일 형식은 CSV(07)로 요청하고, 안 되면 텍스트(02)로 한 번 더 요청한다.
- 응답자 단위 원자료이므로 결과는 비공개 저장소(culture-research)에만 둔다. 공개 저장소에는 두지 않는다.
- 파일마다 쉬었다가(기본 3초) 받는다. 망 오류는 3번 다시 시도하고, 그래도 안 되면 그 파일만 건너뛰고 기록한다.
- 받은 파일은 index.csv 에 적고 다시 받지 않는다. 시간이 다 되면 _resume.json 을 남겨 다음 실행이 잇는다.
- gzip 해도 95MB 넘는 파일은 저장소에 두지 않고 '큼'으로 적는다.
- 2026-12-16 문화셈터 운영사 회신: 서비스 목록(catalog/mdss_allow.json)에 없는 데이터는 지워 달라 →
  목록의 (조사, 구분, 연도)만 받고, 앞서 받은 것 중 목록 밖은 파일·index 줄을 지운다(prune). 지운 이름은 meta '목록 밖이라 지움'.

사용: python3 collectors/mcst_mdss_files.py run --out <culture-research>/mdss [--minutes 40] [--max-id 600]
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import os
import re
import time
import urllib.parse
import urllib.request
import uuid

BASE = "https://stat.mcst.go.kr"
ORG = "부천시립상동도서관"
PURPOSE = "문화정책(도서관·문화예술·관광·체육 등) 수립을 위한 실태 분석, 행정 내부 활용"
DATA_TYPES = ("02", "06", "07")   # 누리집이 요청서를 띄우는 원자료 파일 종류
MAX_BYTES = 95 * 1024 * 1024
UPLOAD = re.compile(r"_\d{10,}\.upload$|\.upload$")
COLS = ["번호", "연도", "조사", "원본파일", "저장파일", "요청형식", "바이트", "받은날", "상태"]
UA = {"User-Agent": "gov-lib-data (MDSS formal request)"}
ALLOW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "mdss_allow.json")


def http(method, u, body=None, headers=None, timeout=300):
    h = dict(UA)
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(u, data=body, headers=h, method=method), timeout=timeout) as r:
        return r.status, dict(r.headers), r.read()


def multipart(fields):
    b = "----govlib" + uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n")
    out.append(f"--{b}--\r\n")
    return "".join(out).encode("utf-8"), {"Content-Type": f"multipart/form-data; boundary={b}"}


def retry(fn, tries=3, wait=2):
    last = ""
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def real_name(n):
    return UPLOAD.sub("", (n or "").strip())


def survey_name(fname):
    n = re.sub(r"^(항목정의서|원시자료|데이터)_", "", fname)
    n = re.split(r"_(?:\d{4}|항목정의서|데이터)", n)[0]
    return re.sub(r"\.(txt|xlsx?|zip|csv)$", "", n)


def load_allow(path=ALLOW):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def classify(name, allow):
    """파일 이름 → (조사, 구분) — 운영사 목록의 이름으로. 못 맞추면 (None, None)."""
    n = re.sub(r"\s+", "", name or "")
    for old, new in (allow.get("옛 이름") or {}).items():
        n = n.replace(old.replace(" ", ""), new.replace(" ", ""))
    if "문화예술교육조사" in n and "국민문화예술교육조사" not in n:
        n = n.replace("문화예술교육조사", "국민문화예술교육조사")
    items = [(a.replace(" ", ""), b.replace(" ", "")) for a, b, _ in allow["목록"]]
    surveys = sorted({a for a, _ in items}, key=len, reverse=True)
    sv = next((x for x in surveys if x in n), None)
    if not sv:
        return None, None
    subs = sorted({b for a, b in items if a == sv}, key=len, reverse=True)
    if sv == "콘텐츠산업조사":
        if re.search(r"PC방|컴퓨터게임방", n):
            return sv, "게임-PC방"
        if "전자게임장" in n:
            return sv, "게임-전자게임장운영업"
        if "제작및배급" in n:
            return sv, "게임-제작및배급업체"
        return sv, "전체"
    for b in subs:
        if b != "전체" and b in n:
            return sv, b
    return (sv, "전체") if "전체" in subs else (sv, None)


def allowed(name, yr, allow):
    """운영사 서비스 목록에 있는 (조사, 구분, 연도)인가."""
    n = re.sub(r"\s+", "", name or "")
    if any(x.replace(" ", "") in n for x in allow.get("늘 뺌") or []):
        return False
    sv, sub = classify(name, allow)
    if not sv or not sub:
        return False
    try:
        y = int(str(yr)[:4])
    except ValueError:
        return False
    return (sv, sub, y) in {(a.replace(" ", ""), b.replace(" ", ""), int(c)) for a, b, c in allow["목록"]}


def prune(out, rows, allow, log=print):
    """앞서 받은 것 중 목록 밖: 파일을 지우고 index 줄을 뺀다. (남은 줄, 지운 이름 목록)."""
    keep, gone = [], []
    for r in rows:
        if allowed(r.get("원본파일") or r.get("조사"), r.get("연도"), allow):
            keep.append(r)
            continue
        fp = os.path.join(out, r.get("저장파일") or "")
        if r.get("저장파일") and os.path.isfile(fp):
            os.remove(fp)
        gone.append(f"{r.get('번호')} {r.get('연도')} {r.get('원본파일')}")
        log(f"  목록 밖이라 지움 {r.get('번호')} {r.get('연도')} {r.get('원본파일')}")
    return keep, gone


def file_list(req, i, wait=2):
    st, _, raw = retry(lambda: req("GET", f"{BASE}/portal/api/mdss/selectMdssFileList?anlClsId={i}"), wait=wait)
    return (json.loads(raw).get("data") or []) if st == 200 else []


def safe(s):
    return re.sub(r"[^0-9A-Za-z가-힣()._-]+", "_", s)[:120]


def fetch_one(req, i, f, out, wait=2, pause=3):
    name = real_name(f.get("fileNm"))
    yr = f.get("creTme") or ""
    title = survey_name(name)
    fields = {"anlClsId": str(i), "startCreTme": yr, "endCreTme": yr, "creTme": yr, "rqstDivCd": "1",
              "usePurpose": PURPOSE, "rqstGb": "01", "anlClsNm": title, "orgNm": ORG, "ettCmlptFlg": "Y",
              "fileType": f.get("fileType") or "", "rstFileNm4": name, "rstFilePathNm4": f.get("filePathNm") or "",
              "rstFileSize4": f.get("fileSize") or ""}
    body, h = multipart(fields)
    retry(lambda: req("POST", f"{BASE}/portal/api/mdss/savePostRequest", body, h), wait=wait)
    last = ""
    for rtype in ("07", "02"):
        q = urllib.parse.urlencode({"type": "MDSS", "anlClsId": i, "fileMgmNo": f.get("fileSeqNo") or "",
                                    "creTme": yr, "reqFileType": rtype})
        try:
            st, hd, raw = retry(lambda: req("GET", f"{BASE}/portal/api/file/download?{q}"), wait=wait)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            continue
        ct = (hd.get("Content-Type") or hd.get("content-type") or "").lower()
        if st != 200 or not raw or ("json" in ct and len(raw) < 2000):
            last = f"응답 {st} {ct} {raw[:80]!r}"
            continue
        cd = hd.get("Content-Disposition") or hd.get("content-disposition") or ""
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
        ext = os.path.splitext(urllib.parse.unquote(m.group(1)) if m else name)[1].lower() or (".csv" if rtype == "07" else ".txt")
        gz = gzip.compress(raw)
        fn = f"{i}_{safe(yr)}_{safe(f.get('fileSeqNo') or '1')}{ext}.gz"
        row = {"번호": str(i), "연도": yr, "조사": title, "원본파일": name, "요청형식": "CSV" if rtype == "07" else "텍스트",
               "바이트": str(len(raw)), "받은날": dt.date.today().isoformat()}
        if len(gz) > MAX_BYTES:
            row.update({"저장파일": "", "상태": "큼(저장 안 함)"})
        else:
            os.makedirs(os.path.join(out, "files"), exist_ok=True)
            open(os.path.join(out, "files", fn), "wb").write(gz)
            row.update({"저장파일": f"files/{fn}", "상태": "받음"})
        try:
            req("GET", f"{BASE}/portal/api/insertExcelDownLog?" + urllib.parse.urlencode({"downMenu": "MDSS", "downCntn": name}))
        except Exception:  # noqa: BLE001
            pass
        time.sleep(pause)
        return row
    raise RuntimeError(last or "내려받기 실패")


def run(out, req=http, minutes=40, max_id=600, log=print, wait=2, pause=3, today=None, allow=None):
    today = (today or dt.date.today()).isoformat()
    allow = allow or load_allow()
    os.makedirs(out, exist_ok=True)
    ip = os.path.join(out, "index.csv")
    rows = list(csv.DictReader(open(ip, encoding="utf-8-sig"))) if os.path.exists(ip) else []
    rows, gone = prune(out, rows, allow, log=log)
    done = {(r["번호"], r["연도"], r["원본파일"]) for r in rows if r.get("상태") in ("받음", "큼(저장 안 함)")}
    fp = os.path.join(out, "_failed.json")
    failed = json.load(open(fp, encoding="utf-8")) if os.path.exists(fp) else {}
    t0, got, fails, left = time.time(), 0, 0, 0
    # 파일 목록은 _list.json 에 쌓아 두고, 다음 실행은 못 본 번호부터 잇는다(목록 도는 데 시간이 많이 듦).
    lp = os.path.join(out, "_list.json")
    cache = json.load(open(lp, encoding="utf-8")) if os.path.exists(lp) else {}
    if cache.get("날짜") and (dt.date.fromisoformat(today) - dt.date.fromisoformat(cache["날짜"])).days >= 30:
        cache = {}
    cache.setdefault("날짜", today)
    seen = cache.setdefault("번호", {})
    for i in range(1, max_id + 1):
        if str(i) in seen:
            continue
        if time.time() - t0 > minutes * 60 / 3:
            left += 1
            continue
        try:
            seen[str(i)] = [f for f in file_list(req, i, wait=wait) if (f.get("fileType") or "") in DATA_TYPES]
        except Exception as e:  # noqa: BLE001
            log(f"  목록 건너뜀 {i}: {str(e)[:80]}")
    json.dump(cache, open(lp, "w", encoding="utf-8"), ensure_ascii=False)
    # 운영사 서비스 목록 밖은 받지 않는다(2026-12-16)
    todo = [(int(i), f) for i, fs in seen.items() for f in fs if allowed(real_name(f.get("fileNm")), f.get("creTme"), allow)]
    prio = re.compile(r"독서|도서관|문화예술활동|문화향수|여가|문화예술교육|지역문화|예술인|공연")
    todo.sort(key=lambda x: (0 if prio.search(real_name(x[1].get("fileNm"))) else 1, -int(x[1].get("creTme") or 0), x[0]))
    recent = {k for k, v in failed.items() if (dt.date.fromisoformat(today) - dt.date.fromisoformat(v["날짜"])).days < 3}
    todo.sort(key=lambda x: f"{x[0]}|{x[1].get('creTme')}" in recent)   # 최근 실패는 맨 뒤(안정 정렬이라 우선순위 유지)
    for i, f in todo:
        key = (str(i), f.get("creTme") or "", real_name(f.get("fileNm")))
        fk = "|".join(key[:2]) + "|" + key[2]
        if key in done:
            continue
        if f"{i}|{f.get('creTme')}" in recent or fk in recent:
            continue
        if time.time() - t0 > minutes * 60:
            left += 1
            continue
        try:
            row = fetch_one(req, i, f, out, wait=wait, pause=pause)
            rows = [r for r in rows if (r["번호"], r["연도"], r["원본파일"]) != key] + [row]
            done.add(key)
            failed.pop(fk, None)
            got += 1
            log(f"  받음 {i} {row['연도']} {row['조사']} ({row['바이트']}B)")
        except Exception as e:  # noqa: BLE001
            failed[fk] = {"날짜": today, "오류": str(e)[:200]}
            fails += 1
            log(f"  건너뜀 {i} {f.get('creTme')}: {str(e)[:80]}")
    rows.sort(key=lambda r: (int(r["번호"]), r["연도"]))
    with open(ip, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    json.dump(failed, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    rp = os.path.join(out, "_resume.json")
    if left:
        json.dump({"남음": left, "날짜": today}, open(rp, "w", encoding="utf-8"), ensure_ascii=False)
    elif os.path.exists(rp):
        os.remove(rp)
    meta = {"원천": "문화체육관광부 문화셈터 MDSS", "원천주소": BASE + "/portal/main", "수집일": today,
            "받는방법": "누리집 요청서(소속·사용목적) 제출 후 내려받기", "소속": ORG, "사용목적": PURPOSE,
            "이용조건": "문화셈터 MDSS 이용 조건을 따름. 응답자 단위 원자료이므로 비공개 저장소에만 둠",
            "받음": got, "실패": fails, "남음": left, "누적": sum(1 for r in rows if r.get("상태") == "받음"),
            "받는 범위": "문화셈터 운영사 마이크로데이터 서비스 목록(catalog/mdss_allow.json, 2026-12-16 회신)",
            "목록 밖이라 지움": gone,
            "상태": "일부" if left or failed else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"MDSS 원자료: 이번 {got}개, 실패 {fails}, 남음 {left}, 누적 {meta['누적']}")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--max-id", type=int, default=600)
    a = ap.parse_args()
    run(a.out, minutes=a.minutes, max_id=a.max_id)


if __name__ == "__main__":
    main()
