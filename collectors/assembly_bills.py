"""국회 문화 분야 법률안(20~22대): 문화체육관광위원회 소관이거나 이름에 문화 낱말이 있는 의원발의 법률안.

원천: 열린국회정보 오픈API '국회의원 발의법률안'(nzmimeepazxkubdpn). 키 ASSEMBLY_KEY(환경변수, 기록에서 가림).
결과: data/assembly/culture_bills.csv, meta.json. 발의자·공동발의자 이름 칸은 저장하지 않는다(개인 이름 저장 안 함 규칙).
"""
import argparse, csv, datetime as dt, json, os, re, time, urllib.parse, urllib.request

API = "https://open.assembly.go.kr/portal/openapi/nzmimeepazxkubdpn"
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


def run(out=OUT, key=None, get=http_get, ages=(20, 21, 22), today=None, log=print):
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
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"국회 문화 법률안 {len(keep)}건 {totals}")
    return meta


if __name__ == "__main__":
    run()
