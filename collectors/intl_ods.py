"""해외 정부 공개자료 포털 — 프랑스 data.gouv.fr(udata), 미국 catalog.data.gov·영국 data.gov.uk·독일 GovData(CKAN), 그 밖 Opendatasoft·Socrata (세분화 해외 지도 FR, 2026-12-02).

원천 API(Opendatasoft Explore v2.1, 키 없음):
- 목록  {base}/api/explore/v2.1/catalog/datasets?limit=100&offset=
- 자료  {base}/api/explore/v2.1/catalog/datasets/{id}/exports/csv?delimiter=,
포털마다 자료 목록 전부(catalog.csv: id·제목·주제·줄 수·이용조건·갱신일)를 남기고, 줄 수가 한도 아래인 자료는 CSV 를 받아
data/intl/<나라>/<id>.csv.gz 로 둔다(전화·이메일·연락처·좌표·개인 이름 칸은 버림, 파일 하나 20MB 넘으면 목록만).
갱신일이 그대로면 다시 받지 않는다. 자료 하나가 실패해도 계속(meta 에 기록).
사용: python3 collectors/intl_ods.py [--only fr-culture] [--max 300]
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PORTALS = {
    # 2026-12-02 첫 실행: data.culture.gouv.fr 는 API 가 HTML 화면을 줌 → 프랑스 정부 포털 data.gouv.fr(udata) 의 문화부 자료로 바꿈
    "fr-culture": {"type": "udata", "base": "https://www.data.gouv.fr", "dir": "fr", "org": "ministere-de-la-culture",
                   "name": "프랑스 문화부 공개자료(data.gouv.fr 문화부 기관)",
                   "license": "프랑스 공개 라이선스(Licence Ouverte/Etalab) 등 — 자료마다 catalog.csv 이용조건 칸"},
    # 2026-12-02 첫 실행: data.imls.gov(Socrata) 목록 404 → 미국 정부 포털 catalog.data.gov(CKAN) 에서 문화 기관 자료
    "us-gov": {"type": "ckan", "base": "https://catalog.data.gov", "api": "/api/3/action/package_search", "dir": "us",
               "name": "미국 정부 공개자료(catalog.data.gov) 중 IMLS·NEA·NEH·의회도서관·스미스소니언 자료",
               "queries": ["public libraries survey", "museum data", "state library administrative", "arts participation", "national endowment for the arts",
                           "humanities", "library of congress", "smithsonian"],
               "orgs": r"Institute of Museum and Library Services|Endowment for the Arts|Endowment for the Humanities|Library of Congress|Smithsonian",
               "exclude": r"spend|procurement|contract|salar|staff|travel|FOIA|grant recipients? names?",
               "license": "미국 연방정부 저작물(공공 영역) 등 — 자료마다 catalog.csv 이용조건 칸"},
    "uk-gov": {"type": "ckan", "base": "https://www.data.gov.uk", "dir": "uk", "name": "영국 정부 공개자료(data.gov.uk) 중 문화·도서관·박물관·유산 기관 자료",
               "queries": ["public libraries", "museums", "arts council", "heritage", "culture media sport", "galleries", "archives", "taking part survey", "participation survey"],
               "orgs": r"Culture|Arts Council|Librar|Museum|Heritage|Gallery|Archives|National Lottery|Historic England",
               # 2026-12-02 첫 실행: 문화 기관의 행정 투명성 자료(고위직 출장·접대·특별보좌관 이름, 지출 내역, 조직도)까지 받아 이름 칸이 들어감 → 제목으로 뺌
               "exclude": r"spend|transaction|procurement|\bGPC\b|organogram|workforce|hospitality|expense|ministerial|special advis|salar|staff|meeting|business cost|complaint|energy|prompt payment|contract|COINS|baseline|equality|over £?500|over £?25|25k|financial|gifts|travel|senior",
               "license": "영국 Open Government Licence 등 — 자료마다 catalog.csv 이용조건 칸"},
    # 해외 ② 독일: 정부 포털 GovData(CKAN). 기관이 주·시라 제목 낱말로 거름
    "de-gov": {"type": "ckan", "base": "https://www.govdata.de", "api": "/ckan/api/3/action/package_search", "dir": "de",
               "name": "독일 정부 공개자료(GovData) 중 도서관·박물관·문화 자료",
               "queries": ["Bibliothek", "Bibliotheken Statistik", "Museum", "Museen Besucher", "Kultur", "Theater", "Denkmal", "Musikschule", "Volkshochschule"],
               "orgs": r".", "title": r"Bibliothek|Bücherei|Museum|Museen|Kultur|Theater|Denkmal|Musikschule|Volkshochschule|Archiv|Kino|Oper",
               "exclude": r"Personal|Gehalt|Haushalt.*Einzel|Vergabe|Sponsoring|Spende",
               "license": "독일 공개 라이선스(dl-de/by-2-0 등) — 자료마다 catalog.csv 이용조건 칸"},
    # 해외 ④ 캐나다·호주·핀란드: 정부 포털(CKAN). 행정 공개(출장·접대·계약·브리핑) 자료는 제목으로 뺌
    "ca-gov": {"type": "ckan", "base": "https://open.canada.ca", "api": "/data/api/3/action/package_search", "dir": "ca",
               "name": "캐나다 정부 공개자료(open.canada.ca) 중 도서관·박물관·문화유산·예술 자료",
               "queries": ["public libraries", "museums", "heritage", "arts", "culture statistics", "Library and Archives Canada", "Canada Council"],
               "orgs": r"Canadian Heritage|Library and Archives|Statistics Canada|Canada Council|Museum|Parks Canada|Heritage",
               "title": r"librar|museum|heritage|\barts?\b|cultur|archive|theatre|music|book|patrimoine|biblioth|musée|culture",
               "exclude": r"spend|transaction|procurement|contract|salar|staff|travel|hospitality|expense|organi[sz]ation chart|briefing|proactive disclosure|access to information|grants? and contributions",
               "license": "캐나다 Open Government Licence – Canada 등"},
    "au-gov": {"type": "ckan", "base": "https://data.gov.au", "api": "/data/api/3/action/package_search", "dir": "au",
               "name": "호주 정부 공개자료(data.gov.au) 중 도서관·박물관·예술·문화유산 자료",
               "queries": ["public libraries", "library statistics", "museums", "arts participation", "heritage", "cultural funding"],
               "orgs": r".", "title": r"librar|museum|heritage|\barts?\b|cultur|archive|theatre|music|gallery",
               "exclude": r"spend|transaction|procurement|contract|salar|staff|travel|hospitality|expense|organi[sz]ation chart|briefing|proactive disclosure|access to information|grants? and contributions",
               "license": "호주 Creative Commons Attribution 등 — 자료마다 이용조건 칸"},
    "fi-gov": {"type": "ckan", "base": "https://www.avoindata.fi", "api": "/data/api/3/action/package_search", "dir": "fi",
               "name": "핀란드 정부 공개자료(avoindata.fi) 중 도서관·박물관·문화 자료",
               "queries": ["kirjasto", "kirjastotilasto", "museo", "kulttuuri", "library statistics"],
               "orgs": r".", "title": r"kirjasto|museo|kulttuur|taide|teatteri|library|museum|culture",
               "exclude": r"spend|transaction|procurement|contract|salar|staff|travel|hospitality|expense|organi[sz]ation chart|briefing|proactive disclosure|access to information|grants? and contributions|palkka|matka|hankinta",
               "license": "핀란드 CC BY 4.0 등 — 자료마다 이용조건 칸"},
}
DROP = re.compile(r"(^|\b)(name|names|minister|adviser|advisor|official|forename|surname|full name)(\b|$)|t[ée]l[ée]phone|\btel\b|phone|fax|e-?mail|courriel|mail|contact|latitude|longitude|coordonn|geo_?point|geo_?shape|geolocalisation|"
                  r"\bnom\b.*(responsable|directeur|contact)|responsable|directeur|siret|adresse_?mail|"
                  # 2026-12-16: 독일 'Telefon'·'X_koordina', 호주 'Lat'·'Long' 칸이 빠져나감 — 좌표는 catalog/coord_public.json 에
                  # 든 공공시설만 남기는데 해외 자료는 거기 없으므로 모두 뺀다(시설 전화도 넣지 않음)
                  r"telefon|^\s*(lat|long|lng|lon|x|y)\s*$|koordina|coord|_?(lat|lon|lng)_?$", re.I)
MAX_ROWS = 200000
MAX_BYTES = 20 * 1024 * 1024


def http(url, timeout=120, tries=3, wait=5):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gov-lib-data intl"}), timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(str(last)[:150])


def meta_of(d):
    m = (d.get("metas") or {}).get("default") or {}
    theme = m.get("theme") or []
    return {"id": d.get("dataset_id", ""), "제목": m.get("title", ""), "주제": " / ".join(theme) if isinstance(theme, list) else str(theme),
            "줄 수": m.get("records_count") or 0, "이용조건": m.get("license", ""), "갱신일": m.get("modified", ""),
            "키워드": " / ".join(m.get("keyword") or []) if isinstance(m.get("keyword"), list) else str(m.get("keyword") or "")}


def catalog_socrata(base, get=http, wait=5):
    dom = urllib.parse.urlsplit(base).netloc
    out, off = [], 0
    while True:
        d = json.loads(get(f"https://api.us.socrata.com/api/catalog/v1?domains={dom}&only=dataset&limit=100&offset={off}", wait=wait))
        res = d.get("results") or []
        for x in res:
            r = x.get("resource") or {}
            cl = x.get("classification") or {}
            out.append({"id": r.get("id", ""), "제목": r.get("name", ""), "주제": " / ".join(cl.get("categories") or []),
                        "키워드": " / ".join(cl.get("tags") or []), "줄 수": 0, "이용조건": (x.get("metadata") or {}).get("license", ""),
                        "갱신일": r.get("data_updated_at") or r.get("updatedAt", ""),
                        "_url": f"{base}/api/views/{r.get('id', '')}/rows.csv?accessType=DOWNLOAD"})
        off += len(res)
        if not res or off >= int(d.get("resultSetSize") or 0) or off >= 3000:
            return out


def catalog_ckan(p, get=http, wait=5):
    orgs = re.compile(p.get("orgs", "."), re.I)
    excl = re.compile(p["exclude"], re.I) if p.get("exclude") else None
    titl = re.compile(p["title"], re.I) if p.get("title") else None
    seen = {}
    for q in p.get("queries", []):
        api = p.get("api", "/api/action/package_search")
        d = jload(get(f"{p['base']}{api}?q={urllib.parse.quote(q)}&rows=200", wait=wait), p["base"] + api)
        for pk in (d.get("result") or {}).get("results", []):
            org = (pk.get("organization") or {}).get("title", "")
            if not orgs.search(org) or pk.get("name") in seen or (excl and excl.search(pk.get("title", "") + " " + pk.get("name", ""))):
                continue
            if titl and not titl.search(pk.get("title", "")):
                continue
            csvs = [r for r in pk.get("resources") or [] if str(r.get("format", "")).lower() == "csv" and r.get("url")]
            seen[pk["name"]] = {"id": pk.get("name", ""), "제목": pk.get("title", ""), "주제": org,
                                "키워드": " / ".join(t.get("name", "") for t in pk.get("tags") or []), "줄 수": 0,
                                "이용조건": pk.get("license_title", ""), "갱신일": pk.get("metadata_modified", ""),
                                "_url": csvs[0]["url"] if csvs else ""}
        time.sleep(0.5)
    return list(seen.values())


def jload(b, url):
    """JSON 이 아니면(막힘 화면·이사 안내 등) 앞 글자를 오류에 담는다(2026-12-02 프랑스 첫 실행: 'Expecting value')."""
    try:
        return json.loads(b)
    except ValueError:
        head = re.sub(r"\s+", " ", b[:160].decode("utf-8", "replace"))
        raise RuntimeError(f"JSON 아님({url[:80]}): {head}")


def catalog_udata(p, get=http, wait=5):
    """data.gouv.fr(udata) API: /api/1/organizations/<org>/datasets/?page=&page_size=100"""
    out, page = [], 1
    while page <= 30:
        u = f"{p['base']}/api/1/organizations/{p['org']}/datasets/?page={page}&page_size=100"
        d = jload(get(u, wait=wait), u)
        for ds in d.get("data") or []:
            csvs = [r for r in ds.get("resources") or [] if str(r.get("format", "")).lower() == "csv" and r.get("url")]
            out.append({"id": ds.get("slug") or ds.get("id", ""), "제목": ds.get("title", ""), "주제": "",
                        "키워드": " / ".join(ds.get("tags") or []), "줄 수": 0, "이용조건": ds.get("license", ""),
                        "갱신일": ds.get("last_modified") or ds.get("last_update", ""), "_url": csvs[0]["url"] if csvs else ""})
        if not d.get("next_page"):
            break
        page += 1
    return out


def catalog(base, get=http, wait=5):
    out, off = [], 0
    while True:
        u = f"{base}/api/explore/v2.1/catalog/datasets?limit=100&offset={off}"
        d = jload(get(u, wait=wait), u)
        res = d.get("results") or []
        out += [meta_of(x) for x in res]
        off += len(res)
        if not res or off >= int(d.get("total_count") or 0) or off >= 5000:
            return out


def clean_csv(raw):
    text = raw.decode("utf-8-sig", "replace")
    r = csv.reader(io.StringIO(text.replace("\r\n", "\n").replace("\r", "\n")))   # 옛 맥 줄바꿈(\r)이 든 캐나다 자료가 "new-line character" 오류로 모두 실패했다(2026-12-25)
    try:
        header = next(r)
    except StopIteration:
        return [], []
    keep = [i for i, h in enumerate(header) if not DROP.search(h)]
    rows = [[row[i] if i < len(row) else "" for i in keep] for row in r]
    return [header[i] for i in keep], rows


def run(only=None, get=http, log=print, today=None, max_n=300, wait=5, root=ROOT):
    today = today or dt.date.today().isoformat()
    result = {}
    for pid, p in PORTALS.items():
        if only and pid not in only.split(","):
            continue
        out = os.path.join(root, "data", "intl", p["dir"])
        os.makedirs(out, exist_ok=True)
        cp = os.path.join(out, "catalog.csv")
        old = {r["id"]: r for r in csv.DictReader(open(cp, encoding="utf-8-sig"))} if os.path.exists(cp) else {}
        skipped, done = [], 0
        try:
            kind = p.get("type", "ods")
            cat = (catalog_socrata(p["base"], get=get, wait=wait) if kind == "socrata"
                   else catalog_ckan(p, get=get, wait=wait) if kind == "ckan"
                   else catalog_udata(p, get=get, wait=wait) if kind == "udata" else catalog(p["base"], get=get, wait=wait))
        except Exception as e:  # noqa: BLE001
            json.dump({"자료": p["name"], "상태": "접속 안 됨", "비고": str(e)[:200], "수집일": today},
                      open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            log(f"{pid}: 접속 안 됨 {e}")
            result[pid] = "접속 안 됨"
            continue
        for m in cat:
            prev = old.get(m["id"], {})
            f = os.path.join(out, f"{m['id']}.csv.gz")
            m["받음"] = prev.get("받음", "")
            if int(m["줄 수"] or 0) > MAX_ROWS:
                m["받음"] = "목록만(줄 많음)"
                continue
            if prev.get("갱신일") == m["갱신일"] and os.path.exists(f):
                continue
            if done >= max_n:
                continue
            url = m.pop("_url", None) if "_url" in m else f"{p['base']}/api/explore/v2.1/catalog/datasets/{urllib.parse.quote(m['id'])}/exports/csv?delimiter=%2C"
            if not url:
                m["받음"] = "목록만(CSV 없음)"
                continue
            try:
                raw = get(url, wait=wait)
                if len(raw) > 5 * MAX_BYTES:
                    m["받음"] = "목록만(파일 큼)"
                    continue
                cols, rows = clean_csv(raw)
                if not rows:
                    m["받음"] = "빈 자료"
                    continue
                buf = io.BytesIO()
                with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
                    s = io.StringIO()
                    w = csv.writer(s)
                    w.writerow(cols)
                    w.writerows(rows)
                    gz.write(s.getvalue().encode("utf-8-sig"))
                if buf.tell() > MAX_BYTES:
                    m["받음"] = "목록만(20MB 넘음)"
                    continue
                open(f, "wb").write(buf.getvalue())
                m["받음"] = today
                done += 1
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{m['id']}: {str(e)[:80]}")
                m["받음"] = "실패"
            time.sleep(0.5)
        keep = {f"{m['id']}.csv.gz" for m in cat}
        for fn in os.listdir(out):   # 목록에서 빠진 자료(거르기에 걸린 것)의 파일은 지운다
            if fn.endswith(".csv.gz") and fn not in keep:
                os.remove(os.path.join(out, fn))
        with open(cp, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["id", "제목", "주제", "키워드", "줄 수", "이용조건", "갱신일", "받음"], extrasaction="ignore")
            w.writeheader()
            w.writerows(cat)
        meta = {"자료": p["name"], "원천주소": p["base"], "수집일": today, "이용조건": p["license"], "목록": len(cat),
                "이번에 받음": done, "건너뜀": skipped[:30], "뺀 칸": "전화·팩스·이메일·연락처·좌표·책임자 이름",
                "세분화": "해외 지도(나라 약칭 + 국내 칸, 예: FR-B1-1)", "상태": "일부" if skipped else "완료"}
        json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log(f"{pid}: 목록 {len(cat)}, 받음 {done}, 건너뜀 {len(skipped)}")
        result[pid] = meta["상태"]
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--max", type=int, default=300)
    a = ap.parse_args()
    run(a.only, max_n=a.max)
