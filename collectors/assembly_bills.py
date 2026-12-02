"""국회 문화 분야 법률안(20~22대): 문화체육관광위원회 소관이거나 이름에 문화 낱말이 있는 의원발의 법률안.

원천: 열린국회정보 오픈API '국회의원 발의법률안'(nzmimeepazxkubdpn). 키 ASSEMBLY_KEY(환경변수, 기록에서 가림).
결과: data/assembly/culture_bills.csv, meta.json. 발의자·공동발의자 이름 칸은 저장하지 않는다(개인 이름 저장 안 함 규칙).
2026-12-01(납본 AI 법 누락 대응): 제목만 있어 '납본·AI' 같은 내용으로 찾을 수 없었고, 실제 통과한 위원장 대안이 빠졌음.
- 위원장 대안: 의안 목록 TVBPMBILL11(제안자구분 위원장, 문화체육관광위원장) + 의안정보 통합 ALLBILL(의안번호마다 본회의·공포) → data/assembly/committee_bills.csv
- 제안이유·주요내용: BPMBILLSUMMARY(의안번호마다) → data/assembly/summaries.csv (22대·21대 문화 법률안 + 대안, 한 번 받은 것은 다시 안 받음)
"""
import argparse, csv, datetime as dt, json, os, re, time, urllib.parse, urllib.request

API = "https://open.assembly.go.kr/portal/openapi/nzmimeepazxkubdpn"
ALLBILL = "https://open.assembly.go.kr/portal/openapi/ALLBILL"
SUMMARY = "https://open.assembly.go.kr/portal/openapi/BPMBILLSUMMARY"
CMT_KEEP = ["ERACO", "BILL_ID", "BILL_NO", "BILL_KND", "BILL_NM", "PPSR_KND", "PPSR_NM", "PPSL_DT", "JRCMIT_NM", "JRCMIT_PROC_RSLT",
            "RGS_RSLN_DT", "RGS_CONF_RSLT", "GVRN_TRSF_DT", "PROM_LAW_NM", "PROM_DT", "PROM_NO", "LINK_URL"]
SRC = "https://open.assembly.go.kr"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "assembly")
CULTURE = re.compile(r"문화|예술|도서관|독서|출판|박물관|미술관|관광|체육|스포츠|콘텐츠|저작권|게임|영화|음악|공연|문화재|국가유산|국어|한글|지역축제|e스포츠")
COMMITTEE = re.compile(r"문화체육관광")
KEEP = ["AGE", "BILL_ID", "BILL_NO", "BILL_NAME", "COMMITTEE", "COMMITTEE_ID", "PROPOSE_DT", "PROC_RESULT", "PROC_DT", "CMT_PROC_DT", "CMT_PRESENT_DT", "LAW_PROC_DT", "DETAIL_LINK"]


def http_get(u, timeout=90):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read()


def page(get, key, age, n, size=1000):
    u = API + "?" + urllib.parse.urlencode({"KEY": key, "Type": "json", "AGE": age, "pIndex": n, "pSize": size})
    last = ""
    for i in range(3):
        try:
            d = json.loads(get(u))
            blk = d.get("nzmimeepazxkubdpn")
            if not blk:
                return [], 0, (d.get("RESULT") or {}).get("MESSAGE", "")
            total = blk[0]["head"][0]["list_total_count"]
            return (blk[1]["row"] if len(blk) > 1 else []), total, ""
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(3 * (i + 1))
    raise RuntimeError(last)


def api_rows(get, key, url, name, tries=3, **q):
    u = url + "?" + urllib.parse.urlencode({"KEY": key, "Type": "json", **q})
    last = ""
    for i in range(tries):
        try:
            d = json.loads(get(u))
            blk = d.get(name)
            if not blk:
                return [], 0, (d.get("RESULT") or {}).get("MESSAGE", "")
            total = blk[0]["head"][0]["list_total_count"]
            return (blk[1]["row"] if len(blk) > 1 else []), total, ""
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(3 * (i + 1))
    raise RuntimeError(last)


LIST = "https://open.assembly.go.kr/portal/openapi/TVBPMBILL11"


def committee_bills(get, key, ages=(20, 21, 22), log=print, detail_limit=600):
    """문화체육관광위원회(20대 일부는 교육문화체육관광위원회) 위원장 대안·제안 법률안. 제안자명은 직책(위원장)이라 남긴다.
    2026-12-02: ALLBILL 은 BILL_NO 가 필수라 목록을 못 뽑음(ERROR-300) → 목록은 TVBPMBILL11(AGE, PROPOSER_KIND=위원장),
    본회의 결과·공포는 ALLBILL 을 의안번호마다 불러 채운다."""
    out, notes = [], []
    for age in ages:
        n = 1
        while n < 20:
            try:
                rows, total, note = api_rows(get, key, LIST, "TVBPMBILL11", pIndex=n, pSize=1000, AGE=age, PROPOSER_KIND="위원장")
            except Exception as e:  # noqa: BLE001
                notes.append(f"대안 {age}대 {n}쪽: {str(e)[:100]}")
                break
            if note:
                notes.append(f"대안 {age}대 {n}쪽: {note}")
            if not rows:
                break
            for r in rows:
                who = str(r.get("PROPOSER") or "")
                if not (COMMITTEE.search(who) or COMMITTEE.search(str(r.get("CURR_COMMITTEE") or ""))):
                    continue
                out.append({k: "" for k in CMT_KEEP} | {
                    "ERACO": f"제{r.get('AGE') or age}대", "BILL_ID": r.get("BILL_ID") or "", "BILL_NO": r.get("BILL_NO") or "",
                    "BILL_KND": "법률안", "BILL_NM": r.get("BILL_NAME") or "", "PPSR_KND": "위원장",
                    "PPSR_NM": who if "위원장" in who else "", "PPSL_DT": r.get("PROPOSE_DT") or "",
                    "JRCMIT_NM": r.get("CURR_COMMITTEE") or "", "LINK_URL": r.get("LINK_URL") or ""})
            if n * 1000 >= total:
                break
            n += 1
            time.sleep(0.3)
    for r in sorted(out, key=lambda r: r["PPSL_DT"], reverse=True)[:detail_limit]:
        try:
            rows, _, _ = api_rows(get, key, ALLBILL, "ALLBILL", tries=2, BILL_NO=r["BILL_NO"], pIndex=1, pSize=1)
        except Exception as e:  # noqa: BLE001
            notes.append(f"결과 {r['BILL_NO']}: {str(e)[:80]}")
            continue
        if rows:
            for k in ("JRCMIT_NM", "JRCMIT_PROC_RSLT", "RGS_RSLN_DT", "RGS_CONF_RSLT", "GVRN_TRSF_DT", "PROM_LAW_NM", "PROM_DT", "PROM_NO"):
                if rows[0].get(k):
                    r[k] = rows[0][k]
        time.sleep(0.2)
    return out, notes


def summaries(get, key, bill_nos, out, limit=1500, log=print):
    p = os.path.join(out, "summaries.csv")
    have = {}
    if os.path.exists(p):
        for r in csv.DictReader(open(p, encoding="utf-8-sig")):
            have[r["BILL_NO"]] = r
    got, notes = 0, []
    for no in bill_nos:
        if not no or no in have or got >= limit:
            continue
        try:
            rows, _, note = api_rows(get, key, SUMMARY, "BPMBILLSUMMARY", pIndex=1, pSize=5, BILL_NO=no)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{no}: {str(e)[:80]}")
            continue
        r = rows[0] if rows else {}
        have[no] = {"BILL_NO": no, "BILL_NAME": r.get("BILL_NAME", ""), "AGE": r.get("AGE", ""),
                    "SUMMARY": re.sub(r"\s+", " ", str(r.get("SUMMARY") or "")).strip(), "비고": note or ("" if rows else "주요내용 없음")}
        got += 1
        time.sleep(0.2)
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["BILL_NO", "BILL_NAME", "AGE", "SUMMARY", "비고"])
        w.writeheader()
        w.writerows(sorted(have.values(), key=lambda r: r["BILL_NO"], reverse=True))
    return {"새로": got, "누적": len(have), "주요내용 있음": sum(1 for r in have.values() if r["SUMMARY"]), "비고": notes[:20]}


def run(out=OUT, key=None, get=http_get, ages=(20, 21, 22), today=None, log=print, detail=True):
    key = key or os.environ.get("ASSEMBLY_KEY", "")
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    keep, totals, notes = [], {}, []
    for age in ages:
        n, got = 1, 0
        while True:
            rows, total, note = page(get, key, age, n)
            if note:
                notes.append(f"{age}대 {n}쪽: {note}")
            if not rows:
                break
            got += len(rows)
            for r in rows:
                if COMMITTEE.search(r.get("COMMITTEE") or "") or CULTURE.search(r.get("BILL_NAME") or ""):
                    keep.append({k: (r.get(k) or "") for k in KEEP} | {"판정": "문체위" if COMMITTEE.search(r.get("COMMITTEE") or "") else "이름"})
            if got >= total:
                break
            n += 1
            time.sleep(0.3)
        totals[f"{age}대"] = {"전체 발의": got, "문화": sum(1 for x in keep if str(x["AGE"]) == str(age))}
    keep.sort(key=lambda r: (str(r["AGE"]), r["PROPOSE_DT"]), reverse=True)
    with open(os.path.join(out, "culture_bills.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=KEEP + ["판정"])
        w.writeheader()
        w.writerows(keep)
    meta = {"자료": "국회 문화 분야 의원발의 법률안(20~22대)", "원천": SRC, "호출": API, "수집일": today.isoformat(), "기준일": today.isoformat(),
            "이용조건": "열린국회정보 오픈API 이용약관(출처: 국회사무처 열린국회정보)", "상태": "일부" if notes else "성공",
            "건수": len(keep), "대수별": totals, "뺀 칸": "발의자·공동발의자 이름(PROPOSER, RST_PROPOSER, PUBL_PROPOSER, MEMBER_LIST)",
            "판정": "문체위 = 소관위원회가 문화체육관광위원회 / 이름 = 법률안 이름에 문화 낱말", "비고": notes[:20]}
    if detail:
        cmt, cnotes = committee_bills(get, key, ages=ages, log=log)
        if cmt:
            with open(os.path.join(out, "committee_bills.csv"), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=CMT_KEEP)
                w.writeheader()
                w.writerows(sorted(cmt, key=lambda r: r["PPSL_DT"], reverse=True))
        meta["위원장 대안"] = {"건수": len(cmt), "호출": [LIST, ALLBILL], "비고": cnotes[:20]}
        nos = [r["BILL_NO"] for r in sorted(cmt, key=lambda r: r["PPSL_DT"], reverse=True)] + \
              [r["BILL_NO"] for r in keep if str(r["AGE"]) in ("22", "21")]
        meta["제안이유·주요내용"] = summaries(get, key, nos, out, log=log) | {"호출": SUMMARY}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"국회 문화 법률안 {len(keep)}건 {totals}")
    return meta


if __name__ == "__main__":
    run()
