"""미국 경제분석국(BEA)·국립예술기금(NEA) 문화예술 생산 위성계정(ACPSA) — 주별·전국 (세분화 해외 지도 US, 2026-12-02).

원천(키 없음): https://apps.bea.gov/regional/zip/SAACPSA.zip (주별 2001~, 부가가치·고용·보수·입지계수 CSV),
              https://apps.bea.gov/regional/zip/acpsanational.zip (전국 연도별 엑셀, 원본 그대로 보관)
결과: data/intl/us_bea/<표>.csv.gz(주별 ALL_AREAS 표 7종), national/<연도>.xlsx, meta.json
이용조건: 미국 연방정부 저작물(공공 영역), 출처 BEA·NEA 표시.
사용: python3 collectors/intl_bea.py
"""
import datetime as dt
import gzip
import io
import json
import os
import time
import urllib.request
import zipfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STATE = "https://apps.bea.gov/regional/zip/SAACPSA.zip"
NATION = "https://apps.bea.gov/regional/zip/acpsanational.zip"


def http(url, timeout=180, tries=3, wait=5):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gov-lib-data intl"}), timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(str(last)[:150])


def run(get=http, log=print, today=None, wait=5, root=ROOT):
    today = today or dt.date.today().isoformat()
    out = os.path.join(root, "data", "intl", "us_bea")
    os.makedirs(os.path.join(out, "national"), exist_ok=True)
    got, skipped = [], []
    try:
        z = zipfile.ZipFile(io.BytesIO(get(STATE, wait=wait)))
        for n in z.namelist():
            if "ALL_AREAS" in n and n.endswith(".csv"):
                name = n.split("__")[0]
                with gzip.open(os.path.join(out, f"{name}.csv.gz"), "wb") as f:
                    f.write(z.read(n))
                got.append(name)
    except Exception as e:  # noqa: BLE001
        skipped.append(f"주별: {str(e)[:100]}")
    try:
        z = zipfile.ZipFile(io.BytesIO(get(NATION, wait=wait)))
        for n in z.namelist():
            if n.lower().endswith(".xlsx"):
                open(os.path.join(out, "national", os.path.basename(n)), "wb").write(z.read(n))
                got.append(os.path.basename(n))
    except Exception as e:  # noqa: BLE001
        skipped.append(f"전국: {str(e)[:100]}")
    meta = {"자료": "미국 문화예술 생산 위성계정(ACPSA, BEA·NEA) — 주별 부가가치·고용·보수·입지계수, 전국 연도별 표",
            "원천주소": "https://www.bea.gov/data/special-topics/arts-and-culture", "수집일": today,
            "이용조건": "미국 연방정부 저작물(공공 영역), 출처 BEA·NEA 표시", "파일": len(got), "목록": got, "건너뜀": skipped,
            "세분화": "해외 지도 US-H4(재정·고용)·US-A7", "상태": "실패" if not got else ("일부" if skipped else "완료")}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"bea: 파일 {len(got)}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    run()
