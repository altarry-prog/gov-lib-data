"""전국 공공도서관 주제(KDC)·독자대상별 장서·대출 집계 (H31 1순위, 장서진단의 전국 비교 기준, 2026-12-08).

원천: 정보나루 「도서관별 장서/대출 데이터」 월별 CSV(https://www.data4library.kr/openDataL, 로그인·키 없음, 공개 파일만).
- 도서관마다 가장 최근 달 파일 하나를 받아 **집계만** 남긴다. 원본 CSV는 저장하지 않는다(한 관 약 10MB).
- 이용조건이 저장소 규칙상 애매(정보나루 집계)하므로 결과 폴더는 비공개 culture-research 로 옮긴다(catalog/private_move.json).
결과: data/d4l_kdc/
- by_lib_kdc.csv : 도서관·기준월·주제(KDC 대분류)·독자대상별 종수·권수·대출건수·무대출 권수·노후(발행 10년 넘음) 권수·최근 1년 등록 권수
- by_lib.csv     : 도서관별 합계와 비율(무대출 비율, 노후 비율, 권당 대출)
- meta.json, _state.json(이어받기: 도서관 코드 → 받은 달)
한 관 실패는 건너뛰고 기록, 시간 예산이 다 되면 받은 데까지 저장한다(다음 실행이 이어 받음).
"""
import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import http.client
import http.cookiejar
import io
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

SITE = "https://www.data4library.kr"
HEAD = "번호,도서명,저자,출판사,발행년도,ISBN,세트 ISBN,부가기호,권,주제분류번호,도서권수,대출건수,등록일자"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "d4l_kdc")
KDC = {"0": "총류", "1": "철학", "2": "종교", "3": "사회과학", "4": "자연과학", "5": "기술과학", "6": "예술", "7": "언어", "8": "문학", "9": "역사"}
# 부가기호 첫 자리(독자대상): 한국문헌번호 부가기호 규칙
READER = {"0": "일반", "1": "일반", "2": "일반", "3": "일반", "4": "청소년", "5": "학습참고", "6": "학습참고", "7": "아동", "8": "일반", "9": "일반"}
FIELDS = ["도서관", "지역", "정보나루코드", "기준월", "주제", "독자대상", "종수", "권수", "대출건수", "무대출권수", "노후권수", "최근1년등록권수"]


class Site:
    def __init__(self, get=None, delay=0.5):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = [("User-Agent", "gov-lib-data/1.0 (+public library statistics)")]
        self.delay, self._get = delay, get
        page = self.get("/openDataL").decode("utf-8")
        m = re.search(r'name="_csrf" value="([^"]+)', page)
        self.csrf = m.group(1) if m else ""
        self.regions = {c: n.strip() for c, n in re.findall(r'<option value="(\d{2})"[^>]*>([^<]+)', page)}

    def get(self, path, data=None, tries=4):
        if self._get:
            return self._get(path, data)
        body = urllib.parse.urlencode(data).encode() if data else None
        for n in range(tries):
            try:
                with self.op.open(SITE + path, body, timeout=300) as r:
                    out = r.read()
                time.sleep(self.delay)
                return out
            except (OSError, http.client.HTTPException):
                if n == tries - 1:
                    raise
                time.sleep(5 * (n + 1))

    def libs(self, region):
        """그 지역 공공도서관 {이름: 코드}"""
        out, p = {}, 1
        while p < 200:
            t = self.get("/openDataL/search", {"_csrf": self.csrf, "region": region, "dtl_region": "A", "libType": "1", "srchLib": "",
                                               "srchText": "", "pageNo": p, "pageSize": 20}).decode("utf-8")
            new = {k: v for k, v in parse_libs(t).items() if k not in out}
            if not new:
                break
            out.update(new)
            p += 1
        return out

    def latest(self, libcode):
        """가장 최근 공개 달 (YYYY-MM, 경로) 또는 None"""
        got = parse_months(self.get("/openDataV", {"_csrf": self.csrf, "libcode": libcode, "pageNo": 1}).decode("utf-8"))
        if not got:
            return None
        m = max(got)
        return m, got[m]


def parse_libs(t):
    return {n.strip(): c for c, n in re.findall(r"detailView\('(\d+)'\);?\"[^>]*>\s*([^<]+?)\s*장서/대출\s", t)}


def parse_months(t):
    out = {}
    for m in re.finditer(r"장서 대출목록 \((\d{4})년 (\d{2})월\)(.*?)download_link(.*?)>", t, re.S):
        tag = m.group(4)
        u = re.search(r"data-url='(/comn/fileDownload\?cn=\d+)'", tag)
        if u and 'data-addAuthYn="N"' in tag and "장서 대출목록" not in m.group(3):
            out[f"{m.group(1)}-{m.group(2)}"] = u.group(1)
    return out


def num(x):
    try:
        return int(float(str(x).strip() or 0))
    except ValueError:
        return 0


def aggregate(raw, month):
    """CSV 바이트 → {(주제, 독자대상): [종수, 권수, 대출, 무대출권수, 노후권수, 최근1년등록권수]}"""
    text = raw.decode("utf-8-sig", "ignore")
    if not text.startswith(HEAD):
        raise ValueError("CSV 머리줄이 다름")
    y, mo = int(month[:4]), int(month[5:7])
    old_year = y - 10
    recent = f"{y - 1:04d}-{mo:02d}"
    agg = {}
    rd = csv.reader(io.StringIO(text))
    next(rd)
    for r in rd:
        if len(r) < 13:
            continue
        kdc = (r[9].strip()[:1] or "?")
        subj = KDC.get(kdc, "미분류")
        reader = READER.get((r[7].strip()[:1] or "?"), "미상")
        cnt, loan = num(r[10]) or 1, num(r[11])
        pub = num(r[4])
        a = agg.setdefault((subj, reader), [0, 0, 0, 0, 0, 0])
        a[0] += 1
        a[1] += cnt
        a[2] += loan
        if loan == 0:
            a[3] += cnt
        if 0 < pub <= old_year:
            a[4] += cnt
        if r[12].strip()[:7] >= recent:
            a[5] += cnt
    return agg


def run(out=OUT, minutes=140, workers=4, site=None, today=None, log=print, regions=None):
    today = today or dt.date.today()
    os.makedirs(out, exist_ok=True)
    sp = os.path.join(out, "_state.json")
    state = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {"도서관": {}, "받음": {}, "실패": {}}
    lp = os.path.join(out, "by_lib_kdc.csv")
    rows = {}
    if os.path.exists(lp):
        for r in csv.DictReader(open(lp, encoding="utf-8-sig")):
            rows.setdefault(r["정보나루코드"], []).append(r)
    s = site or Site()
    t0 = time.time()
    # 1) 도서관 목록(지역별). 한 달에 한 번만 다시 본다
    if state.get("목록 날짜", "")[:7] != today.isoformat()[:7] or not state["도서관"]:
        libs = {}
        for code, name in sorted(s.regions.items()):
            if regions and name not in regions:
                continue
            try:
                for ln, lc in s.libs(code).items():
                    libs[lc] = {"이름": ln, "지역": name}
            except Exception as e:  # noqa: BLE001
                state["실패"][f"목록 {name}"] = str(e)[:120]
        if libs:
            state["도서관"], state["목록 날짜"] = libs, today.isoformat()
    lock = threading.Lock()
    stop = {"v": False}

    def one(lc):
        if stop["v"] or time.time() - t0 > minutes * 60:
            stop["v"] = True
            return
        info = state["도서관"][lc]
        try:
            got = s.latest(lc)
            if not got:
                with lock:
                    state["실패"][lc] = "공개 파일 없음"
                return
            month, path = got
            if state["받음"].get(lc) == month:
                return
            agg = aggregate(s.get(path), month)
            new = [{"도서관": info["이름"], "지역": info["지역"], "정보나루코드": lc, "기준월": month, "주제": k[0], "독자대상": k[1],
                    "종수": v[0], "권수": v[1], "대출건수": v[2], "무대출권수": v[3], "노후권수": v[4], "최근1년등록권수": v[5]}
                   for k, v in sorted(agg.items())]
            with lock:
                rows[lc] = new
                state["받음"][lc] = month
                state["실패"].pop(lc, None)
            log(f"{info['지역']} {info['이름']} {month} {sum(v[1] for v in agg.values())}권")
        except Exception as e:  # noqa: BLE001  한 관 실패는 건너뛴다
            with lock:
                state["실패"][lc] = f"{dt.date.today()}: {str(e)[:120]}"

    # 아직 안 받은 관 먼저, 실패한 관은 맨 뒤
    todo = sorted(state["도서관"], key=lambda c: (c in state["받음"], c in state["실패"], c))
    with cf.ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    # 저장
    allrows = [r for lc in sorted(rows) for r in rows[lc]]
    with open(lp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(allrows)
    summ = {}
    for r in allrows:
        a = summ.setdefault(r["정보나루코드"], {"도서관": r["도서관"], "지역": r["지역"], "정보나루코드": r["정보나루코드"], "기준월": r["기준월"],
                                               "권수": 0, "대출건수": 0, "무대출권수": 0, "노후권수": 0, "최근1년등록권수": 0})
        for k in ("권수", "대출건수", "무대출권수", "노후권수", "최근1년등록권수"):
            a[k] += int(r[k])
    with open(os.path.join(out, "by_lib.csv"), "w", encoding="utf-8-sig", newline="") as f:
        cols = ["도서관", "지역", "정보나루코드", "기준월", "권수", "대출건수", "무대출권수", "노후권수", "최근1년등록권수", "무대출비율", "노후비율", "권당대출"]
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for a in summ.values():
            b = a["권수"] or 1
            w.writerow(dict(a, 무대출비율=round(a["무대출권수"] / b, 4), 노후비율=round(a["노후권수"] / b, 4), 권당대출=round(a["대출건수"] / b, 3)))
    json.dump(state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    total, done = len(state["도서관"]), len(state["받음"])
    meta = {"자료": "전국 공공도서관 주제(KDC)·독자대상별 장서·대출 집계", "원천": "정보나루 도서관별 장서/대출 데이터(https://www.data4library.kr/openDataL)",
            "수집일": today.isoformat(), "이용조건": "정보나루 공개 파일. 원본은 저장하지 않고 집계만 남김. 저장소 규칙상 비공개로 둠",
            "대상 도서관": total, "받은 도서관": done, "남은 도서관": total - done, "실패": len(state["실패"]),
            "상태": "성공" if done and done >= total - len(state["실패"]) and not stop["v"] else "일부",
            "정의": {"대출건수": "원천 파일의 누적 대출 횟수(그 책이 들어온 뒤 전체)", "무대출권수": "누적 대출 0회인 책의 권수", "노후권수": "발행년도가 기준월 해보다 10년 넘게 이른 책의 권수", "최근1년등록권수": "등록일자가 기준월 1년 안", "독자대상": "ISBN 부가기호 첫 자리"}}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(json.dumps({k: meta[k] for k in ("대상 도서관", "받은 도서관", "남은 도서관", "실패", "상태")}, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=140)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    run(minutes=a.minutes, workers=a.workers)
