#!/usr/bin/env python3
"""정보나루 '장서/대출데이터' 월별 CSV 를 시도 하나씩 모두 받는다(공공도서관, 로그인·키 없음, 저작자표시).

  python3 collectors/d4l_month.py --region 31 --month 2026-11 --dir 폴더 --minutes 270

원본은 이 공개 저장소에 두지 않는다. 폴더에 도서관마다 csv.gz, 목록 list.csv, 묶음 *.tar 를 만들고,
d4l_month.sh 가 비공개 lib-collection 의 Release(YYYY-MM)에 올린다. 이미 있는 파일은 다시 받지 않는다.
"""
import argparse
import concurrent.futures as cf
import csv
import gzip
import hashlib
import http.client
import http.cookiejar
import re
import tarfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

SITE = "https://www.data4library.kr"
HEAD = "번호,도서명,저자,출판사,발행년도,ISBN,세트 ISBN,부가기호,권,주제분류번호,도서권수,대출건수,등록일자"
REGIONS = {"11": "서울", "21": "부산", "22": "대구", "23": "인천", "24": "광주", "25": "대전", "26": "울산", "29": "세종", "31": "경기",
           "32": "강원", "33": "충북", "34": "충남", "35": "전북", "36": "전남", "37": "경북", "38": "경남", "39": "제주"}
PART = 1_800_000_000            # Release 파일 하나 2GB 한도
NET = (OSError, http.client.HTTPException)


class Site:
    def __init__(self, delay=0.7):
        self.delay, self.csrf = delay, ""
        self.login()

    def login(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = [("User-Agent", "gov-lib-data/1.0 (+library data collector)")]
        self.csrf = re.search(r'name="_csrf" value="([^"]+)', self.get("/openDataL").decode("utf-8")).group(1)

    def get(self, path, data=None, tries=4):
        for n in range(tries):
            try:
                body = urllib.parse.urlencode({"_csrf": self.csrf, **data}).encode() if data else None
                with self.op.open(SITE + path, body, timeout=300) as r:
                    out = r.read()
                time.sleep(self.delay)
                return out
            except NET as e:
                if n == tries - 1:
                    raise
                time.sleep(5 * (n + 1))
                if data and getattr(e, "code", 0) == 403:      # 오래 돌면 접속이 끊김 → 새로 접속
                    self.login()


def parse_libs(t):
    return {c: n.strip() for c, n in re.findall(r"detailView\('(\d+)'\);?\"[^>]*>\s*([^<]+?)\s*장서/대출\s", t)}


def parse_months(t):
    """공개(추가 인증 필요 없음, addAuthYn=N)인 파일만."""
    out = {}
    for m in re.finditer(r"장서 대출목록 \((\d{4})년 (\d{2})월\)(.*?)download_link(.*?)>", t, re.S):
        tag = m.group(4)
        u = re.search(r"data-url='(/comn/fileDownload\?cn=\d+)'", tag)
        if u and 'data-addAuthYn="N"' in tag and "장서 대출목록" not in m.group(3):
            out[f"{m.group(1)}-{m.group(2)}"] = u.group(1)
    return out


def libraries(site, region):
    out, p = {}, 1
    while True:
        got = parse_libs(site.get("/openDataL/search", {"region": region, "dtl_region": "A", "libType": "1", "srchLib": "", "srchText": "",
                                                        "pageNo": p, "pageSize": 20}).decode("utf-8"))
        new = {c: n for c, n in got.items() if c not in out}
        if not new:
            return out
        out.update(new)
        p += 1


def month_url(site, code, month):
    seen = set()
    for p in range(1, 20):
        got = parse_months(site.get("/openDataV", {"libcode": code, "pageNo": p}).decode("utf-8"))
        if month in got:
            return got[month]
        if not set(got) - seen or min(got) < month:
            return None
        seen |= set(got)
    return None


def collect(codes, month, out, end, make=Site, workers=4):
    """{내부번호: (상태, 크기)}. 한 곳이 실패해도 끝까지 간다."""
    local, res = threading.local(), {}

    def one(code):
        f = out / f"{code}.csv.gz"
        if f.exists():
            res[code] = ("받음", f.stat().st_size)
            return
        if time.time() > end:
            res[code] = ("시간 부족", 0)
            return
        try:
            if not hasattr(local, "s"):
                local.s = make()
            u = month_url(local.s, code, month)
            if not u:
                res[code] = ("그 달 자료 없음", 0)
                return
            b = local.s.get(u)
            if not b[:400].decode("utf-8-sig", "ignore").startswith(HEAD):
                res[code] = ("형식 다름", 0)
                return
            tmp = out / f"{code}.part"
            tmp.write_bytes(gzip.compress(b, 9))
            tmp.rename(f)
            res[code] = ("받음", f.stat().st_size)
            if len(res) % 20 == 0:
                print(len(res), "/", len(codes), flush=True)
        except Exception as e:                  # 어떤 오류든 그 도서관만 건너뛴다
            res[code] = (f"오류 {type(e).__name__}", 0)
    with cf.ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, sorted(codes)))
    return res


def pack(files, out, stem, limit=PART):
    """2GB 를 넘지 않게 나눠 묶는다(이미 압축된 파일이라 묶기만)."""
    groups, size = [[]], 0
    for f in sorted(files):
        n = f.stat().st_size + 2048
        if groups[-1] and size + n > limit:
            groups.append([])
            size = 0
        groups[-1].append(f)
        size += n
    made = []
    for i, g in enumerate([g for g in groups if g], 1):
        p = out / f"{stem}_{i}.tar"
        with tarfile.open(p, "w") as t:
            for f in g:
                t.add(f, f.name)
        made.append(p)
    return made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", required=True, choices=sorted(REGIONS))
    ap.add_argument("--month", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--minutes", type=int, default=270)
    a = ap.parse_args()
    if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", a.month):
        ap.error("--month 는 YYYY-MM")
    t0, out = time.time(), Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)
    libs = libraries(Site(), a.region)
    print(REGIONS[a.region], "도서관", len(libs), flush=True)
    res = collect(libs, a.month, out, t0 + a.minutes * 60)
    stem = f"{a.month}_{a.region}"
    with open(out / f"{stem}_list.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["시도", "내부번호", "도서관", "달", "상태", "크기", "sha256", "원천", "수집일"])
        for c, n in sorted(libs.items()):
            s, size = res[c]
            f = out / f"{c}.csv.gz"
            w.writerow([REGIONS[a.region], c, n, a.month, s, size, hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else "",
                        f"{SITE}/openDataL", time.strftime("%F")])
    made = pack(out.glob("*.csv.gz"), out, stem)
    n = {}
    for s, _ in res.values():
        n[s] = n.get(s, 0) + 1
    print(f"{REGIONS[a.region]} {a.month}: {n}, 묶음 {len(made)}개 {sum(p.stat().st_size for p in made) / 1e6:,.0f}MB, {(time.time() - t0) / 60:.0f}분")
    if not made:
        raise SystemExit("받은 도서관이 없음")


if __name__ == "__main__":
    main()
