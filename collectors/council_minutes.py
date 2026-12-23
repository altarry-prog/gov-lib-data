"""지방의회 회의록에서 문화 안건 찾기 (세분화 지도 '계획·정책' 칸, 2026-12-02).

원천: 공공데이터포털 목록개방현황에서 목록명에 '회의록'(또는 의회 안건·의안)이 든 파일데이터(지방의회들이 올린 회의록·안건 표).
- 파일(CSV·XLSX)을 받아 줄마다 의회(제공기관)·회의일·회의명(위원회)·안건명만 읽는다.
- 안건명(없으면 본문)에 문화 낱말이 들면 남기고, 세분화 영역 꼬리표를 붙인다. 본문은 저장하지 않고 낱말이 몇 번 나왔는지만 센다.
- 의원·발언자·참석의원 이름 칸은 읽지 않는다(공개 저장소, 개인 이름 금지).
결과(data/council_minutes/): items.csv(문화 안건), sources.csv(찾은 회의록 자료와 상태), meta.json, by_sigungu.csv(의회별 문화 안건 수)
2026-12-23: 이번에 못 받은 원천은 앞 판의 줄을 그대로 두고 '앞서 받음(날짜)'으로 적는다(research.keep_prev). 실패한 것은 맨 끝에 한 번 더 묻는다.
사용: python3 collectors/council_minutes.py run [--limit N]
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import api_catalog as ac  # noqa: E402
import research as rs  # noqa: E402

OUT = os.path.join("data", "council_minutes")
NAME = re.compile(r"회의록|의회.*(안건|의안|처리\s*현황)|안건\s*(목록|현황)")
DATE = re.compile(r"회의\s*(날짜|일자|일)|개최일|날짜|일자|date", re.I)
MEET = re.compile(r"위원회|회의명|회의\s*구분|회의종류|conference|cl_type", re.I)
ITEM = re.compile(r"안건|의안|item", re.I)
BODY = re.compile(r"본문|발언\s*내용|remark|내용", re.I)
PERSON = re.compile(r"의원|발언자|성명|이름|name|참석|출석|제안자|대표", re.I)
AREAS = [
    ("도서관·독서", r"도서관|독서|작은도서관|책\s*읽"),
    ("박물관·미술관", r"박물관|미술관|기념관|전시관"),
    ("공연장·문예회관", r"공연장|문예회관|아트센터|아트홀|예술의전당|극장"),
    ("지방문화원·생활문화시설", r"문화원|문화의집|생활문화센터|복합문화|문화센터|문화시설"),
    ("문화예술", r"문화예술|예술|공연|음악|미술|연극|무용|국악|문학"),
    ("출판·콘텐츠·영화", r"출판|서점|콘텐츠|영화|웹툰|게임|만화|영상"),
    ("국가유산", r"문화재|국가유산|유적|향교|무형유산"),
    ("관광·축제", r"관광|축제"),
    ("체육", r"체육|스포츠|체육관|수영장|운동장"),
    ("지역문화·문화재단", r"지역문화|문화도시|문화재단|문화관광재단"),
    ("문화복지·예술교육·평생학습", r"문화누리|문화복지|예술교육|평생학습|평생교육|인문"),
]
AREA_RE = [(n, re.compile(p)) for n, p in AREAS]
NOT_CULTURE = rs.NOT_CULTURE


def area_of(t):
    t = t or ""
    if NOT_CULTURE.search(t) and not re.search(r"도서관|박물관|미술관|체육", t):
        return ""
    for n, r in AREA_RE:
        if r.search(t):
            return n
    return ""


def ymd(v):
    m = re.search(r"(19|20)(\d\d)[.\-/년\s]*(\d{1,2})[.\-/월\s]*(\d{1,2})", v or "")
    return f"{m.group(1)}{m.group(2)}-{int(m.group(3)):02d}-{int(m.group(4)):02d}" if m else (rs.year_of(v) or "")


def header_row(rows):
    for i, r in enumerate(rows[:10]):
        if any(ITEM.search(c or "") or BODY.search(c or "") for c in r):
            return i
    return 0


def normalize(table, org, pk):
    if not table:
        return [], {"칸": []}
    h = header_row(table)
    cols = [(c or "").strip() for c in table[h]]
    ii = rs.pick(cols, ITEM, PERSON)
    ib = rs.pick(cols, BODY, PERSON)
    if ii is None and ib is None:
        return [], {"안건칸": None, "칸": cols[:12]}
    idt = rs.pick(cols, DATE, PERSON)
    im = rs.pick(cols, MEET, PERSON)
    out, seen = [], set()
    for r in table[h + 1:]:
        g = lambda i: (r[i].strip() if i is not None and i < len(r) and r[i] else "")
        item, body = g(ii), g(ib)
        area = area_of(item) or area_of(body)
        if not area:
            continue
        key = (g(idt), g(im), item[:80])
        if key in seen:   # 발언마다 줄이 나뉜 자료는 같은 안건이 여러 번 나옴
            continue
        seen.add(key)
        hits = sum(len(rx.findall(item + " " + body)) for _, rx in AREA_RE)
        out.append({"원천pk": pk, "의회": org, "회의일": ymd(g(idt)), "회의명": g(im)[:60], "안건명": item[:200],
                    "세분화 영역": area, "문화 낱말 수": hits})
    return out, {"안건칸": cols[ii] if ii is not None else None, "본문칸": cols[ib] if ib is not None else None,
                 "날짜칸": cols[idt] if idt is not None else None, "회의칸": cols[im] if im is not None else None}


def write(path, rows, fields):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def run(root=".", key=None, get=rs.http_get, post=rs.http_post, today=None, limit=None, delay=0.5, log=print, rows=None):
    today = today or datetime.date.today().isoformat()
    if rows is None:
        rows, total, _ = ac.fetch_rows(key, get=get, log=lambda *a: None)
    else:
        total = len(rows)
    found = [r for r in rows if NAME.search(ac.g(r, "목록명"))]
    log(f"회의록 후보 {len(found)} / 전체 {total}")
    prev = rs.load_prev(os.path.join(root, OUT), "items.csv")
    srcs, items, again = [], [], []

    def one(st, org, url, pk):
        """원천 하나 받기. 상태는 st 에 적고 줄을 돌려준다. 어떤 오류에도 멈추지 않는다."""
        try:
            b, how = rs.fetch_file(url, get=get, post=post, log=log)
            if b is None:
                st.update({"상태": "외부 링크" if how == rs.EXTERNAL else "실패", "비고": how})
                return []
            k = rs.kind_of(b)
            table = rs.read_xlsx(b) if k == "xlsx" else rs.read_csv(b) if k == "csv" else []
            got, used = normalize(table, org, pk)
            for g_ in got:
                g_["원천"] = url
            ok = used.get("안건칸") or used.get("본문칸")
            st.update({"문화 안건": len(got), "상태": "성공" if ok else "칸 못 찾음", "비고": json.dumps(used, ensure_ascii=False)[:200],
                       "받은 날": today if ok else ""})
            return got
        except Exception as e:  # noqa: BLE001
            st.update({"상태": "실패", "비고": str(e)[:120]})
            return []

    for r in found[:limit]:
        name, org, url, typ = ac.g(r, "목록명"), ac.g(r, "기관명", "제공기관"), ac.g(r, "목록 URL", "목록URL"), ac.g(r, "목록유형")
        pk = (re.search(r"/data/(\d+)/", url) or [None, ""])[1]
        ext = ac.g(r, "데이터 확장자").lower()
        st = {"원천pk": pk, "의회": org, "목록명": name, "유형": typ, "확장자": ext, "수정일": ac.g(r, "목록 수정일"), "원천": url,
              "문화 안건": 0, "상태": "", "비고": "", "받은 날": ""}
        if typ != "FILE":
            st["상태"] = "오픈API(활용신청 필요)"
        elif ext not in ("csv", "xlsx", "xls"):
            st["상태"] = "표가 아닌 파일"
        else:
            items += one(st, org, url, pk)
            if st["상태"] == "실패":
                again.append((st, org, url, pk))
            time.sleep(delay)
        srcs.append(st)
        log(f"{st['상태']:<8} {st['문화 안건']:>5}  {org} | {name[:40]}")
    t0 = time.time()
    for st, org, url, pk in again:   # 포털이 연결을 끊는 일이 잦아 맨 끝에 한 번 더(시간 예산 안에서)
        if time.time() - t0 > rs.AGAIN_SEC:
            log("다시 묻기 시간 예산 다 씀")
            break
        items += one(st, org, url, pk)
        log(f"다시 {st['상태']:<8} {st['문화 안건']:>5}  {org}")
        time.sleep(delay)
    kept = rs.keep_prev(srcs, items, prev, "문화 안건", log)
    out = os.path.join(root, OUT)
    os.makedirs(out, exist_ok=True)
    write(os.path.join(out, "sources.csv"), srcs, ["원천pk", "의회", "목록명", "유형", "확장자", "수정일", "원천", "문화 안건", "상태", "비고", "받은 날"])
    write(os.path.join(out, "items.csv"), items, ["원천pk", "의회", "회의일", "회의명", "안건명", "세분화 영역", "문화 낱말 수", "원천"])
    cnt = {}
    for it in items:
        cnt[(it["의회"], it["세분화 영역"])] = cnt.get((it["의회"], it["세분화 영역"]), 0) + 1
    with open(os.path.join(out, "by_council.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["의회", "세분화 영역", "문화 안건 수"])
        for (c, a), n in sorted(cnt.items()):
            w.writerow([c, a, n])
    meta = {"자료": "지방의회 회의록·안건 중 문화 안건(안건명·회의일·위원회, 영역 꼬리표)", "세분화 칸": "모든 영역 3(계획·정책)",
            "원천": ac.SRC, "찾는 법": "목록개방현황 목록명에 " + NAME.pattern, "수집일": today,
            "이용조건": "각 원천 자료 화면의 이용허락범위(공공데이터포털)", "찾은 자료": len(srcs),
            "받은 자료": sum(s["상태"] == "성공" for s in srcs), "앞서 받은 자료": kept, "문화 안건": len(items),
            "뺀 칸": "의원·발언자·참석의원·제안자 이름, 회의록 본문(낱말 수만 셈)",
            "상태": "일부" if any(s["상태"] == "실패" or rs.is_kept(s) for s in srcs) else ("성공" if srcs else "자료 없음")}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("찾은 자료", "받은 자료", "앞서 받은 자료", "문화 안건", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    run(key=os.environ.get("DATA_GO_KR_KEY"), limit=a.limit)
