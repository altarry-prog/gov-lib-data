"""장서개발정책·지침·자료 수집 및 관리 규정 모으기(2026-12-09, 장서평가 도구 참고용).

세 갈래
1) 자치법규 조문: 이미 받은 도서관 자치법규 본문(data/ordinance/text, 1,205건)에서 자료의 수집·선정·구입·기증·교환·이관·폐기·제적·
   장서 조문만 뽑는다 → data/collection_policy/ordinance_articles.csv(법령은 저작권법 제7조 보호받지 않는 저작물, 공개)
2) 자치법규 미러(legalize-kr/ordinance-kr)를 다시 훑어 이름에 장서·자료 수집·자료관리·폐기·제적이 든 법규를 종류 가리지 않고 찾는다
   (조례·규칙 밖의 훈령·예규가 있으면 함께) → 본문을 받아 1)과 같이 조문을 뽑고 목록에 더한다.
3) 원문 문서: catalog/collection_policy.json 의 장서개발정책·지침·계획·연구 → data/collection_policy_docs/ 에 원본과 글자 추출본.
   저작권이 기관·저자에게 있으므로 이 폴더는 비공개 culture-research 로 옮긴다. 공개 쪽엔 목록(index.csv: 제목·기관·주소·크기·sha256)만.
한 건 실패는 건너뛰고 기록한다.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ordinance_lib as O  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "collection_policy")
DOCS = os.path.join(ROOT, "data", "collection_policy_docs")
ART = re.compile(r"자료(?:의)?\s?(?:수집|선정|선택|구입|기증|수증|교환|이관|폐기|제적|관리|보존|등록)|장서|도서관자료의|불용|폐기|제적")
BODY = re.compile(r"폐기|제적|장서|자료(?:의)?\s?선정|자료(?:의)?\s?수집\s?(?:기준|방법|범위|계획)|기증(?:받은|된)?\s?자료")   # '기능'·'업무' 조문의 나열만으로는 잡지 않게
NAME = re.compile(r"장서|자료(?:의)?\s?(?:수집|관리|선정)|자료\s?관리|폐기|제적|수서")
NOT_BOOK = re.compile(r"폐기\s?물|폐기\s?농산물|농기계|농업기계")   # 2027-01-02: '폐기'가 폐기물(쓰레기)·농기계 조례까지 잡아 18,073줄 가운데 16,536줄이 장서와 관계없었다
UA = {"User-Agent": "Mozilla/5.0 (gov-lib-data; public library policy research)"}


def articles(md):
    """법규 본문(md) → [(조번호, 조제목, 본문)] 중 장서 관련만"""
    out = []
    parts = re.split(r"\n#{2,6}\s*(제\d+조(?:의\d+)?)\s*(?:\(([^)]*)\))?\s*\n", "\n" + md)
    for i in range(1, len(parts) - 2, 3):
        no, title, body = parts[i], (parts[i + 1] or "").strip(), parts[i + 2].strip()
        body = re.split(r"\n#{1,6}\s", body)[0].strip()
        if ART.search(title) or BODY.search(body):
            out.append((no, title, re.sub(r"\s+", " ", body)[:3000]))
    return out


def from_texts(text_dir, rows, seen):
    for base, _d, fs in os.walk(text_dir):
        for f in sorted(fs):
            if not f.endswith(".md"):
                continue
            md = open(os.path.join(base, f), encoding="utf-8").read()
            fm = O.parse_frontmatter(md)
            name = fm.get("자치법규명") or f[:-3]
            seen.add(name)
            for no, title, body in articles(md):
                rows.append({"지자체": fm.get("지자체기관명", ""), "종류": fm.get("자치법규종류", ""), "자치법규명": name, "조": no, "조제목": title,
                             "본문": body, "시행일자": fm.get("시행일자", ""), "원천주소": O.law_url(fm, name)})


def from_mirror(rows, seen, get=O.http_get, log=print, limit_regions=None, minutes=20, clock=time.monotonic):
    """미러를 훑어 이름에 장서·자료관리 말이 든 법규(종류 무관)를 더한다. 새로 찾은 법규 목록을 돌려준다.
    훑기는 minutes 분까지만 한다(시간 한도에 걸려 받은 것을 다 잃지 않게). 다 못 훑으면 남은 지역 수를 기록한다."""
    found, kinds = [], set()
    end = clock() + minutes * 60
    regions = [t for t in O.tree(O.BRANCH, get) if t[1] == "tree" and not t[0].startswith(".")]
    todo = regions[:limit_regions] if limit_regions else regions
    for n, (rname, _, rsha) in enumerate(todo):
        if clock() > end:
            log(f"  시간 예산 {minutes}분 다 됨: 지역 {len(todo) - n}곳 남김(다음 실행에)")
            break
        try:
            for bname, btype, bsha in O.tree(rsha, get):
                if btype != "tree":
                    continue
                for kname, ktype, ksha in O.tree(bsha, get):
                    if ktype != "tree":
                        continue
                    kinds.add(kname)
                    for lname, ltype, lsha in O.tree(ksha, get):
                        if ltype == "tree" and NAME.search(lname) and not NOT_BOOK.search(lname) and lname not in seen:
                            found.append((rname, bname, kname, lname, lsha))
        except Exception as e:  # noqa: BLE001
            log(f"  {rname} 건너뜀: {str(e)[:80]}")
    for rname, bname, kname, lname, lsha in found:
        if clock() > end + 300:
            log("  시간 예산 넘음: 남은 법규 본문은 다음 실행에")
            break
        try:
            files = [t for t in O.tree(lsha, get) if t[1] == "blob" and t[0].endswith(".md")]
            if not files:
                continue
            md = get(O.RAW + urllib.parse.quote(f"{rname}/{bname}/{kname}/{lname}/{files[0][0]}"), accept="text/plain")
            fm = O.parse_frontmatter(md)
            seen.add(lname)
            for no, title, body in articles(md):
                rows.append({"지자체": fm.get("지자체기관명", f"{rname} {bname}"), "종류": kname, "자치법규명": lname, "조": no, "조제목": title,
                             "본문": body, "시행일자": fm.get("시행일자", ""), "원천주소": O.law_url(fm, lname)})
        except Exception as e:  # noqa: BLE001
            log(f"  {lname} 건너뜀: {str(e)[:80]}")
    return found, sorted(kinds)


def fetch(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(urllib.parse.quote(url, safe=":/?=&%#~+"), headers=UA)
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read(), r.headers.get("Content-Type", "")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(str(last)[:150])


def to_text(path, kind):
    try:
        if kind == "pdf":
            return subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, timeout=180).stdout.decode("utf-8", "ignore")
        raw = open(path, "rb").read().decode("utf-8", "ignore")
        raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
        return re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", raw))
    except Exception:  # noqa: BLE001
        return ""


def load_index(path):
    """앞 실행의 목록 → {원천주소: 줄}. 받은 것만."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return {r["원천주소"]: r for r in csv.DictReader(f) if r["상태"].startswith("받음") and r.get("sha256")}
    except (OSError, KeyError):
        return {}


def docs(conf, docs_dir, get=fetch, log=print, before=None, minutes=12, clock=time.monotonic):
    """before: 앞 실행에서 받은 줄(load_index). PDF·HWP 는 바뀌지 않는 원문이라 다시 받지 않고, 누리집 화면은 다시 받되 못 받으면 앞 것을 둔다.
    원본은 비공개 묶음에 그대로 있다(move_private.sh 가 앞 묶음 위에 겹쳐 묶는다). 2027-01-02: 부산시·oak 가 안 닿고 몇 곳이 느려
    45분 한도에 끊기며 조문만 새것이 되고 목록·meta 는 옛것으로 남았다 → 받기는 minutes 분까지만."""
    os.makedirs(docs_dir, exist_ok=True)
    before, end = before or {}, clock() + minutes * 60
    idx = []
    for i, d in enumerate(conf.get("문서", []), 1):
        row = {"번호": i, "기관": d["기관"], "제목": d["제목"], "종류": d["종류"], "연도": d.get("연도") or "", "원천주소": d["url"],
               "형식": "", "크기": 0, "sha256": "", "글자수": 0, "상태": ""}
        if d.get("제외"):   # 2026-12-14: 사용자가 뺀 문서(번호는 그대로 둬 파일 이름이 밀리지 않게)
            row["상태"] = "제외: " + d["제외"][:80]
            idx.append(row)
            continue
        if d.get("손으로"):   # 봇 확인 화면 등으로 못 받아 사람이 내려받아 둔 문서 — 다시 받지 않는다
            row["상태"] = "받음(손으로): " + d["손으로"][:80]
            idx.append(row)
            continue
        old = before.get(d["url"])
        if old:
            old = {**row, **{k: old[k] for k in ("형식", "크기", "sha256", "글자수")}}
            if old["형식"] in ("pdf", "hwp"):
                idx.append({**old, "상태": "받음(앞서 받은 것)"})
                continue
        try:
            if clock() > end:
                raise RuntimeError("시간 예산 다 됨(다음 실행에)")
            body, ctype = get(d["url"])
            kind = "pdf" if body[:5] == b"%PDF-" else ("hwp" if body[:4] == b"\xd0\xcf\x11\xe0" else "html")
            if kind == "html" and len(body) < 3000 and re.search(rb"JavaScript|Loading", body):
                raise RuntimeError("자바스크립트 확인 화면(봇 차단)")
            fn = os.path.join(docs_dir, f"{i:03d}.{kind}")
            open(fn, "wb").write(body)
            txt = to_text(fn, kind)
            if txt.strip():
                open(os.path.join(docs_dir, f"{i:03d}.txt"), "w", encoding="utf-8").write(txt)
            row.update({"형식": kind, "크기": len(body), "sha256": hashlib.sha256(body).hexdigest(), "글자수": len(txt.strip()), "상태": "받음"})
        except Exception as e:  # noqa: BLE001  한 건 실패는 건너뛴다
            row = {**old, "상태": "받음(앞서 받은 것, 이번엔 못 받음: " + str(e)[:80] + ")"} if old else {**row, "상태": "실패: " + str(e)[:100]}
        idx.append(row)
        log(f"  {row['상태'][:20]} {d['제목'][:40]}")
    return idx


def run(out=OUT, docs_dir=DOCS, root=ROOT, mirror=True, get_doc=fetch, get_mirror=O.http_get, today=None, log=print, limit_regions=None):
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    rows, seen = [], set()
    from_texts(os.path.join(root, "data", "ordinance", "text"), rows, seen)
    n_local = len({r["자치법규명"] for r in rows})
    found, kinds = ([], [])
    if mirror:
        try:
            found, kinds = from_mirror(rows, seen, get_mirror, log, limit_regions)
        except Exception as e:  # noqa: BLE001
            log("미러 건너뜀: " + str(e)[:100])
    with open(os.path.join(out, "ordinance_articles.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["지자체", "종류", "자치법규명", "조", "조제목", "본문", "시행일자", "원천주소"])
        w.writeheader()
        w.writerows(rows)
    conf = json.load(open(os.path.join(root, "catalog", "collection_policy.json"), encoding="utf-8"))
    idx = docs(conf, docs_dir, get_doc, log, load_index(os.path.join(out, "index.csv")))
    with open(os.path.join(out, "index.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(idx[0].keys()) if idx else ["번호"])
        w.writeheader()
        w.writerows(idx)
    ok = sum(1 for r in idx if r["상태"].startswith("받음"))
    skip = sum(1 for r in idx if r["상태"].startswith("제외"))
    meta = {"자료": "장서개발정책·지침·자료 수집 및 관리 규정 모음", "수집일": today.isoformat(),
            "원천": {"자치법규": "국가법령정보센터 https://www.law.go.kr (변환본 https://github.com/legalize-kr/ordinance-kr)", "문서": "catalog/collection_policy.json 의 원천주소"},
            "이용조건": {"ordinance_articles.csv": "법령·자치법규 — 저작권법 제7조 보호받지 않는 저작물",
                         "문서 원본": "각 기관·저자 저작물. 원본과 글자 추출본은 비공개 culture-research(data/collection_policy_docs)로만, 공개 쪽엔 목록만"},
            "장서 조문": len(rows), "조문이 나온 법규": len({r["자치법규명"] for r in rows}), "미러에서 뺀 이름": "폐기물·폐기농산물·농기계(2027-01-02부터, 장서와 관계없음)", "기존 본문에서": n_local,
            "미러에서 새로 찾은 법규": len(found), "미러 종류": kinds, "문서": len(idx), "받은 문서": ok,
            "상태": "성공" if ok + skip == len(idx) else "일부"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"자료": "장서개발정책·지침 원문(비공개)", "수집일": today.isoformat(), "문서": len(idx), "받은 문서": ok,
               "이용조건": "각 기관·저자 저작물, 참고용 비공개 보관"}, open(os.path.join(docs_dir, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("장서 조문", "조문이 나온 법규", "미러에서 새로 찾은 법규", "미러 종류", "문서", "받은 문서")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-mirror", action="store_true")
    run(mirror=not ap.parse_args().no_mirror)
