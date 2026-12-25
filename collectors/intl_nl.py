"""네덜란드 통계청(CBS) StatLine — 도서관까지 거리(시군·동네별)와 공공도서관 통계 (2026-12-25).

우리나라에는 로그인 없이 받는 '도서관까지 거리' 표가 없다. 네덜란드는 시군(gemeente)과 동네(wijk)마다 가장 가까운 도서관까지 도로 거리를
해마다 내므로, 부천 생활권 접근성을 따질 때 견줄 기준이 된다. 같은 표의 박물관·공연장·영화관·수영장·큰 가게·학교 거리도 함께 둔다.

원천 API(열쇠 없음, OData 3): https://opendata.cbs.nl/ODataApi/odata/<표>/<TableInfos|DataProperties|Perioden|TypedDataSet> (한 번에 1만 줄),
많은 줄은 https://opendata.cbs.nl/ODataFeed/odata/<표>/… 를 odata.nextLink 로 이어 받는다.
- 70763ned 공공도서관(1999~): 관 수·장서·대출·회원·직원·자원봉사자·수입·지출
- 82469NED 공공도서관 긴 흐름(1900~): 기관·분관·회원·장서·대출
- 86270NED 시설까지 거리 2025(잠정): 이 표는 해마다 번호가 바뀐다. 새 해 표가 나오면 NEAR 에 더한다.
이용조건: CC BY 4.0(CBS 저작권 안내, 86270NED 는 data.overheid.nl 에도 CC-BY 4.0).
결과: data/intl/nl/70763ned.csv.gz·82469NED.csv.gz(한 줄 = 값 하나), nabijheid-2025.csv.gz(한 줄 = 지역 하나), catalog.csv, meta.json
사용: python3 collectors/intl_nl.py
"""
import argparse
import datetime as dt
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intl_common as C  # noqa: E402

API = "https://opendata.cbs.nl/ODataApi/odata"
FEED = "https://opendata.cbs.nl/ODataFeed/odata"
YEARLY = {"70763ned": "공공도서관 수·장서·대출·회원·직원·자원봉사자·수입·지출(1999~)", "82469NED": "공공도서관 기관·분관·회원·장서·대출 긴 흐름(1900~)"}
NEAR = {"86270NED": 2025}
# 칸 열쇠는 해마다 뒤 번호가 바뀌므로 앞부분으로 고른다
PLACES = [("Bibliotheek", "도서관"), ("Museum", "박물관"), ("PodiumkunstenTotaal", "공연장"), ("Bioscoop", "영화관"),
          ("Binnenzwembad", "실내수영장"), ("GroteSupermarkt", "큰 슈퍼마켓"), ("TreinstationsTotaal", "기차역")]
REGIONS = [("NL", "전국"), ("GM", "시군(gemeente)"), ("WK", "동네(wijk)")]
STATUS = {"Definitief": "확정", "Voorlopig": "잠정", "NaderVoorlopig": "잠정(고침)"}
FIELDS = ["표", "제목", "쓰임", "기간", "갱신일", "줄 수", "원천주소", "받은날"]


def values(get, url, wait):
    """odata 'value' 줄 모두. odata.nextLink 가 있으면 이어 받는다."""
    rows, seen = [], set()
    while url and url not in seen:
        seen.add(url)
        d = C.load(get(url, wait=wait), url)
        if "value" not in d:
            raise RuntimeError(f"value 없음({url[-60:]})")
        rows += d["value"]
        url = d.get("odata.nextLink") or ""
        if url and not url.startswith("http"):
            url = f"{FEED}/{url.lstrip('/')}"
        if url and not url.startswith("https://opendata.cbs.nl/"):   # 다른 곳으로 이어지는 주소는 따르지 않는다
            raise RuntimeError("이어받기 주소가 원천 밖")
    return rows


def topics(props):
    """DataProperties → [(열쇠, '대분류 > 항목', 단위)]. 제목이 같은 항목(Totaal 등)이 많아 묶음 이름을 함께 둔다."""
    by = {str(p.get("ID")): p for p in props}
    out = []
    for p in props:
        if p.get("Type") != "Topic":
            continue
        path, cur = [str(p.get("Title", "")).strip()], p
        while cur.get("ParentID") not in (None, "") and str(cur["ParentID"]) in by and len(path) < 8:
            cur = by[str(cur["ParentID"])]
            path.insert(0, str(cur.get("Title", "")).strip())
        out.append((p["Key"], " > ".join(path), str(p.get("Unit") or "").strip()))
    return out


def yearly(tid, get, wait):
    top = topics(values(get, f"{API}/{tid}/DataProperties", wait))
    per = {p["Key"].strip(): p for p in values(get, f"{API}/{tid}/Perioden", wait)}
    data = values(get, f"{API}/{tid}/TypedDataSet", wait)
    if len(data) != len(per):
        raise RuntimeError(f"덜 받음: 해 {len(data)} / {len(per)}")
    rows = []
    for r in data:
        k = r["Perioden"].strip()
        for key, name, unit in top:
            if r.get(key) is not None:
                s = str(per.get(k, {}).get("Status") or "").strip()
                rows.append([k[:4], STATUS.get(s, s), key, name, unit, r[key]])
    ys = sorted({r[0] for r in rows})
    return ["연도", "확정 여부", "항목코드", "항목", "단위", "값"], rows, f"{ys[0]}~{ys[-1]}"


def near(tid, get, wait):
    """→ 머리, 줄, 못 받은 지역 종류. 지역 목록(WijkenEnBuurten)과 줄 수를 맞대어 덜 받은 것을 가려낸다."""
    props = values(get, f"{API}/{tid}/DataProperties", wait)
    cols = []
    for word, ko in PLACES:
        hit = [p for p in props if re.fullmatch(rf"AfstandTot{word}_\d+", str(p.get("Key") or ""))]
        if hit:
            cols.append((hit[0]["Key"], f"{ko}까지 평균 거리(km)", hit[0]))
    if not cols or not cols[0][0].startswith("AfstandTotBibliotheek"):
        raise RuntimeError("도서관 거리 칸을 못 찾음")
    q = urllib.parse.quote
    sel = q("WijkenEnBuurten,Gemeentenaam_1," + ",".join(c[0] for c in cols), safe=",")
    rows, bad = [], []
    for pre, ko in REGIONS:
        try:
            flt = q(f"substringof('{pre}',WijkenEnBuurten)", safe="(),")
            data = values(get, f"{FEED}/{tid}/TypedDataSet?$format=json&$filter={flt}&$select={sel}", wait)
            nf = q(f"substringof('{pre}',Key)", safe="(),")
            names = {x["Key"].strip(): str(x.get("Title") or "").strip() for x in
                     values(get, f"{FEED}/{tid}/WijkenEnBuurten?$format=json&$filter={nf}&$select=Key,Title", wait)}
            data = [r for r in data if r["WijkenEnBuurten"].startswith(pre)]
            names = {k: v for k, v in names.items() if k.startswith(pre)}
            if not data:
                raise RuntimeError("줄 없음")
            for r in data:
                k = r["WijkenEnBuurten"].strip()
                rows.append([k, names.get(k, ""), r.get("Gemeentenaam_1", "").strip(), ko] + ["" if r.get(c[0]) is None else r[c[0]] for c in cols])
            if len(data) != len(names) and pre != "NL":   # 전국은 한 줄이면 된다(지역 목록에는 전국 밑의 큰 지방 이름까지 6개가 있는데 이 표에는 값이 없음)
                bad.append(f"{ko}: 줄 {len(data)} / 지역 목록 {len(names)}")
        except Exception as e:  # noqa: BLE001
            bad.append(f"{ko}: {str(e)[:100]}")
    if not rows:
        raise RuntimeError("; ".join(bad))
    how = C.plain(cols[0][2].get("Description") or "", 900)
    return ["지역코드", "지역", "시군", "지역 종류"] + [c[1] for c in cols], rows, bad, how


def run(get=C.http, log=print, today=None, wait=5, root=C.ROOT):
    today = today or dt.date.today().isoformat()
    out = os.path.join(root, "data", "intl", "nl")
    os.makedirs(out, exist_ok=True)
    cp = os.path.join(out, "catalog.csv")
    old = C.read_csv(cp, "표")
    cat, skipped, done, how = [], [], [], ""
    for tid in [*YEARLY, *NEAR]:
        fn = f"{tid}.csv.gz" if tid in YEARLY else f"nabijheid-{NEAR[tid]}.csv.gz"
        f = os.path.join(out, fn)
        prev = old.get(tid) if os.path.exists(f) else None
        try:
            info = (values(get, f"{API}/{tid}/TableInfos", wait) or [{}])[0]
            if tid in YEARLY:
                head, rows, span = yearly(tid, get, wait)
                use = YEARLY[tid]
            else:
                head, rows, bad, how = near(tid, get, wait)
                skipped += [f"{tid} {b}" for b in bad]
                if bad and prev and len(rows) < int(prev["줄 수"]):   # 덜 받은 표가 앞서 받은 온전한 표를 덮지 않게
                    cat.append(prev)
                    continue
                span, use = str(NEAR[tid]), "시군·동네별 도서관 등 시설까지 평균 도로 거리"
            C.write_gz(f, head, rows)
            cat.append({"표": tid, "제목": str(info.get("Title", "")).strip(), "쓰임": use, "기간": span, "갱신일": info.get("Modified", ""),
                        "줄 수": len(rows), "원천주소": f"{API}/{tid}", "받은날": today})
            done.append(tid)
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{tid}: {str(e)[:120]}")
            if prev:
                cat.append(prev)
        time.sleep(min(wait, 1))
    if cat:
        C.write_csv(cp, FIELDS, cat)
    ends = [r["기간"].split("~")[-1] for r in cat]
    meta = {"자료": "네덜란드 도서관까지 거리(시군·동네별)와 공공도서관 통계(1900~2025)", "원천": "네덜란드 통계청(CBS) StatLine 열린 자료 API", "원천주소": "https://opendata.cbs.nl",
            "수집일": today, "기준일": f"표마다 다름(가장 늦은 값 {max(ends)}년, 2025년 값은 잠정)" if ends else "",
            "이용조건": "CC BY 4.0(CBS 누리집 저작권 안내). 출처(CBS)와 가공 표시", "이용조건 주소": "https://www.cbs.nl/nl-nl/over-ons/website/copyright",
            "표": len(cat), "건수": sum(int(r["줄 수"]) for r in cat), "이번에": done, "건너뜀": skipped, "공간 단위": "동네·시군·전국",
            "가공함": "거리 표는 도서관·박물관 등 몇 칸만 골라 칸 이름을 한국어로 바꿈. 해마다 표는 한 줄에 값 하나로 폄. 숫자는 고치지 않음",
            "도서관 거리 뜻(원문)": how, "주의": "거리는 모든 주민의 평균 도로 거리(km). 무인 도서관·이동도서관 등은 빠짐(원문 뜻 참고). 동네(wijk)는 우리 행정동과 크기가 다름. "
            "공공도서관 표의 장서·대출은 천 점, 돈은 백만 유로", "세분화": "해외 지도 NL"}
    if not how and os.path.exists(os.path.join(out, "meta.json")):   # 거리 표를 못 받은 날에도 뜻은 남긴다
        with open(os.path.join(out, "meta.json"), encoding="utf-8") as fh:
            meta["도서관 거리 뜻(원문)"] = C.load(fh.read()).get("도서관 거리 뜻(원문)", "")
    C.save_meta(out, meta, len(cat))
    log(f"nl: {meta['상태']} 표 {len(cat)}/{len(YEARLY) + len(NEAR)}, 이번에 {len(done)}, 건너뜀 {len(skipped)}" + "".join(f"\n  - {s}" for s in skipped))
    return meta


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    run()
