"""해외 통계 수집기가 함께 쓰는 것 — 망 요청 다시 시도, json-stat2 펴기, 결과·meta 저장 (2026-12-25).

쓰는 곳: intl_pxweb.py(노르웨이·에스토니아·라트비아), intl_nl.py(네덜란드), intl_oecd.py(OECD), intl_bdl.py(폴란드), intl_population.py(나라별 인구), intl_compare.py(나라 비교표).
- 못 받았을 때 앞서 받은 좋은 meta 를 빈 meta 로 덮지 않는다(2026-12-22 lofin 에서 배움).
- gz 는 시각을 0 으로 적어, 내용이 같으면 파일도 같다(달마다 다시 받아도 저장소가 안 늚).
"""
import csv
import gzip
import io
import json
import os
import re
import time
import urllib.error
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
MAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def http(url, body=None, timeout=120, tries=4, wait=5):
    """GET, body 가 있으면 JSON POST. 4xx 는 다시 해도 같으므로 바로 그만둔다(429 만 쉬었다가 다시)."""
    last = None
    for i in range(tries):
        try:
            data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
            head = {"User-Agent": "gov-lib-data intl", "Accept": "application/json"}
            if data:
                head["Content-Type"] = "application/json; charset=utf-8"
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=head), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if 400 <= e.code < 500 and e.code != 429:
                break
            time.sleep(wait * (i + 1) * (6 if e.code == 429 else 1))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise RuntimeError(str(last)[:150])


def load(raw, what=""):
    try:
        return json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
    except ValueError:
        head = re.sub(r"\s+", " ", (raw[:120].decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)[:120]))
        raise RuntimeError(f"JSON 아님({what[:60]}): {head}") from None


def order(cat):
    """json-stat2 category → [(코드, 이름)] 자리 차례. index 는 {코드: 자리} 또는 [코드…]. 값이 하나면 index 가 없을 수 있다."""
    idx, lab = cat.get("index"), cat.get("label") or {}
    if idx is None:
        idx = list(lab)
    codes = sorted(idx, key=lambda k: idx[k]) if isinstance(idx, dict) else list(idx)
    return [(c, str(lab.get(c, c)).strip()) for c in codes]


def jsonstat_rows(js):
    """json-stat2 → (칸 이름, 줄, 빈 칸 표시별 수). 값이 없는 칸은 줄로 만들지 않고 표시('.', '..', ':')마다 수만 센다.
    코드와 이름이 다른 차원은 '<이름> 코드' 칸을 함께 둔다. 단위는 metric 차원의 unit 에서 읽는다. 담당자(extension.contact)는 읽지 않는다."""
    ids, size = js["id"], js["size"]
    dims = []
    for d in ids:
        o = js["dimension"][d]
        cats = order(o["category"])
        name = o.get("label") or d
        if any(name == x["이름"] for x in dims):   # 라트비아 표는 두 차원의 이름이 모두 Indicator 라 칸 이름이 겹친다
            name = f"{name}({d})"
        dims.append({"id": d, "이름": name, "값": cats, "코드칸": any(c != n for c, n in cats),
                     "단위": {k: (v or {}).get("base", "") for k, v in (o["category"].get("unit") or {}).items()}})
    n = 1
    for a, b in zip(size, dims):
        if a != len(b["값"]):
            raise RuntimeError(f"차원 {b['id']} 크기 {a} 인데 값 이름 {len(b['값'])}개")
        n *= a
    val = js.get("value")
    if isinstance(val, list) and len(val) != n:
        raise RuntimeError(f"덜 받음: 값 {len(val)} / {n}칸")
    val = {i: v for i, v in enumerate(val)} if isinstance(val, list) else {int(k): v for k, v in (val or {}).items()}
    st = js.get("status") or {}
    st = {i: s for i, s in enumerate(st)} if isinstance(st, list) else {int(k): v for k, v in st.items()} if isinstance(st, dict) else {}
    has_unit = any(d["단위"] for d in dims)
    head = []
    for d in dims:
        head += ([f"{d['이름']} 코드"] if d["코드칸"] else []) + [d["이름"]]
    head += (["단위"] if has_unit else []) + ["값", "표시"]
    rows, empty = [], {}
    for i in range(n):
        v = val.get(i)
        if v is None:
            k = st.get(i) or "표시 없음"
            empty[k] = empty.get(k, 0) + 1
            continue
        rest, pos = i, []
        for s in reversed(size):
            pos.append(rest % s)
            rest //= s
        row, unit = [], ""
        for d, p in zip(dims, reversed(pos)):
            c, name = d["값"][p]
            row += ([c] if d["코드칸"] else []) + [name]
            unit = d["단위"].get(c, unit)
        rows.append(row + ([unit] if has_unit else []) + [v, st.get(i) or ""])
    return head, rows, empty


def plain(notes, limit=600):
    """주석 → 태그·주소·메일을 뺀 짧은 글(뜻을 알아야 숫자를 바로 읽는 단서. 예: 2022년부터 있음)."""
    if isinstance(notes, str):
        notes = [notes]
    t = " / ".join(re.sub(r"<[^>]+>", " ", str(x)) for x in notes or [])
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = MAIL.sub("", re.sub(r"https?://\S+", "", t))
    return re.sub(r"\s+", " ", t).strip()[:limit]


def write_gz(path, head, rows):
    s = io.StringIO()
    w = csv.writer(s, lineterminator="\n")
    w.writerow(head)
    w.writerows(rows)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=buf, mode="wb", mtime=0) as gz:
        gz.write(s.getvalue().encode("utf-8-sig"))
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(buf.getvalue())
    os.replace(tmp, path)
    return len(rows)


def read_csv(path, key):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {r[key]: r for r in csv.DictReader(f)}


def write_csv(path, fields, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def save_meta(out, meta, have):
    """have = 지금 폴더에 쓸 수 있는 표 수. 하나도 없으면 '접속 안 됨', 못 받은 것이 있으면 '일부', 아니면 '완료'."""
    mp = os.path.join(out, "meta.json")
    if have and meta.get("건너뜀") and meta.get("이번에") == [] and os.path.exists(mp):   # 새로 받은 것이 없는 날은 수집일을 앞당기지 않는다
        with open(mp, encoding="utf-8") as f:
            was = json.load(f).get("수집일")
        meta["마지막 실패"], meta["수집일"] = meta["수집일"], was or meta["수집일"]
    meta["상태"] = "접속 안 됨" if not have else "일부" if meta.get("건너뜀") else "완료"
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return meta
