"""미국 IMLS 공공도서관 조사(Public Libraries Survey, FY1992~) — 주별·전국 합계 (2026-12-02).

원천: https://www.imls.gov/research-evaluation/surveys/public-libraries-survey-pls
  공개 이용 자료(public-use data files) — IMLS 안내: 이용 허락 없이 자유 이용(라이선스 불필요).
- 그 화면의 CSV 묶음(zip) 링크를 모두 찾아, 묶음 속 기관(Administrative Entity) 파일을 읽어
  주(STABR)마다 핵심 지표를 더한다(음수 -1·-3·-9 는 '없음/해당 없음'이라 빼고 더함).
결과(data/intl/imls/):
- state_<FY>.csv : 주, 항목, 값, 보고 기관 수   / national.csv : 연도 × 항목 전국 합계(장기 추세)
- ae_latest.csv.gz : 가장 최근 연도 기관별 표(주소·전화·좌표·우편번호 칸 뺌)
원본 zip 은 다시 받을 수 있어 저장하지 않는다. 지난 연도는 한 번 정리하면 다시 안 받는다.
사용: python3 collectors/intl_imls.py run
"""
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import time
import urllib.request
import zipfile

PAGE = "https://www.imls.gov/research-evaluation/surveys/public-libraries-survey-pls"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "intl", "imls")
MEASURES = ["POPU_LSA", "CENTLIB", "BRANLIB", "BKMOB", "LIBRARIA", "MASTER", "OTHPAID", "TOTSTAFF",
            "LOCGVT", "STGVT", "FEDGVT", "OTHINCM", "TOTINCM", "SALARIES", "BENEFIT", "STAFFEXP",
            "PRMATEXP", "ELMATEXP", "TOTEXPCO", "TOTOPEXP", "CAPITAL", "BKVOL", "EBOOK", "AUDIO_PH", "AUDIO_DL",
            "VIDEO_PH", "VIDEO_DL", "TOTPHYS", "ELECCOLL", "HRS_OPEN", "VISITS", "REFERENC", "REGBOR",
            "TOTCIR", "KIDCIRCL", "ELMATCIR", "PHYSCIR", "LOANTO", "LOANFM", "TOTPRO", "K0_5PRO", "K6_11PRO",
            "YAPRO", "ADULTPRO", "TOTATTEN", "K0_5ATTEN", "K6_11ATTEN", "YAATTEN", "ADULTATTEN", "KIDPRO", "KIDATTEN",
            "GPTERMS", "PITUSR", "WIFISESS", "WEBVISIT"]
DROP = re.compile(r"^(ADDRES|ADDRESS|CITY|ZIP|PHONE|LONGITUD|LATITUDE|CENTRACT|CENBLOCK|GEOMTYPE|GEOSCORE|GEOSTATUS|F_)", re.I)
LICENSE = "IMLS Public Libraries Survey 공개 이용 자료(public-use, 라이선스 불필요). 출처: Institute of Museum and Library Services"


def http(u, timeout=180):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 gov-lib-data"}), timeout=timeout) as r:
        return r.read()


def fetch(get, u, tries=3, wait=3):
    last = ""
    for i in range(tries):
        try:
            return get(u)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


def fy_of(url):
    m = re.search(r"fy_?(\d{4})", url, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"pupld(?:f)?(\d{2})", url, re.I)
    if m:
        y = int(m.group(1))
        return 1900 + y if y >= 90 else 2000 + y
    return None


def zip_links(html):
    urls = re.findall(r'href="([^"]+?\.zip)"', html)
    out = {}
    for u in urls:
        if "csv" not in u.lower():
            continue
        if u.startswith("/"):
            u = "https://www.imls.gov" + u
        y = fy_of(u)
        if y:
            out.setdefault(y, u)
    return out


def ae_rows(raw):
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = [n for n in z.namelist() if n.lower().endswith(".csv")]
    # 기관 파일: 이름에 _ae_ 또는 pupld (옛 이름), 없으면 가장 큰 파일 중 outlet·sum 이 아닌 것
    pick = [n for n in names if re.search(r"_ae_|pupld", n, re.I)] or \
           sorted([n for n in names if not re.search(r"outlet|puout|sum|state", n, re.I)], key=lambda n: -z.getinfo(n).file_size)
    if not pick:
        return [], ""
    text = io.TextIOWrapper(z.open(pick[0]), encoding="latin-1", newline="")
    return list(csv.DictReader(text)), pick[0]


def num(v):
    try:
        x = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return None if x < 0 else x


def aggregate(rows):
    st = {}
    for r in rows:
        s = (r.get("STABR") or r.get("stabr") or "").strip()
        if not s:
            continue
        d = st.setdefault(s, {})
        for m in MEASURES:
            if m in r:
                x = num(r[m])
                if x is not None:
                    v, n = d.get(m, (0.0, 0))
                    d[m] = (v + x, n + 1)
    return st


def run(out=OUT, get=http, log=print, today=None, wait=3):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(out, exist_ok=True)
    links = zip_links(fetch(get, PAGE, wait=wait).decode("utf-8", "replace"))
    natp = os.path.join(out, "national.csv")
    nat = {}
    if os.path.exists(natp):
        for r in csv.DictReader(open(natp, encoding="utf-8-sig")):
            nat[(int(r["연도"]), r["항목"])] = r
    skipped, done = [], []
    latest = max(links) if links else None
    for y in sorted(links):
        p = os.path.join(out, f"state_{y}.csv")
        if os.path.exists(p) and y != latest:
            continue
        try:
            rows, fname = ae_rows(fetch(get, links[y], wait=wait))
        except Exception as e:  # noqa: BLE001
            skipped.append(f"FY{y}: {str(e)[:100]}")
            continue
        if not rows:
            skipped.append(f"FY{y}: 기관 파일 못 찾음")
            continue
        st = aggregate(rows)
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["연도", "주", "항목", "값", "보고 기관 수"])
            for s in sorted(st):
                for m, (v, n) in st[s].items():
                    w.writerow([y, s, m, round(v, 2), n])
        tot = {}
        for s in st.values():
            for m, (v, n) in s.items():
                a, b = tot.get(m, (0.0, 0))
                tot[m] = (a + v, b + n)
        for m, (v, n) in tot.items():
            nat[(y, m)] = {"연도": y, "항목": m, "값": round(v, 2), "보고 기관 수": n, "원천 파일": fname}
        if y == latest:
            cols = [c for c in rows[0] if not DROP.search(c)]
            with gzip.open(os.path.join(out, "ae_latest.csv.gz"), "wt", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)
        done.append(y)
        time.sleep(1)
    with open(natp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["연도", "항목", "값", "보고 기관 수", "원천 파일"], extrasaction="ignore")
        w.writeheader()
        w.writerows([nat[k] for k in sorted(nat)])
    meta = {"원천": "IMLS Public Libraries Survey", "원천주소": PAGE, "수집일": today, "이용조건": LICENSE,
            "연도": f"FY{min(links)}~FY{max(links)}" if links else "", "이번에 정리": done, "최근 기관표": f"FY{latest}",
            "더한 항목": MEASURES, "뺀 칸": "주소·전화·좌표·우편번호·인구조사 구역·자료 상태 표시(F_)",
            "주의": "음수(-1·-3·-9)는 없음/해당 없음이라 빼고 더함. 해마다 항목 이름이 조금씩 바뀌어 없는 해는 비어 있음. 미국 회계연도 기준",
            "건너뜀": skipped[:40], "상태": "일부" if skipped else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"IMLS PLS: 정리 {done}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
