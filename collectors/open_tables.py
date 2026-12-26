"""묶음(zip)·여러 시트 엑셀을 진짜 표로 풀어 공개용 정리본을 만든다(2026-12-23). file_bulk 이 새 파일과 이미 받아 둔 원본에 같이 쓴다. 외부 꾸러미 없음.

까닭: csv·shp 묶음 zip 은 엑셀로 잘못 보아 0줄이 됐고, 엑셀은 첫 시트만(표지일 때가 많음) 남아 있었다. 원본은 비공개 Release 에 그대로 있다.
- 읽기 : csv·txt·dbf(shp 속성표)·xlsx(모든 시트)를 줄로 읽어 임시 폴더에 적어 두고 두 번 본다(수백 MB 표도 메모리에 다 올리지 않게).
         엑셀은 시트 순서·날짜·합친 칸을 살린다(합친 칸의 글은 아래 줄에도 채운다. 숫자는 두 번 세지 않게 채우지 않는다).
- 제목 줄 : 위에 붙은 자료 제목·단위 줄은 건너뛰고, 두 줄짜리 제목은 '위_아래' 로 잇는다.
         묶음이 아닌 것도 속이 글자 표(확장자만 hwpx·pdf 인 csv)거나 줄마다 같은 꼴인 xml 이면 읽는다(2026-12-26).
- 놓는 법 : 칸이 같은 표끼리는 '파일' 칸을 붙여 한 표로 쌓는다. 가장 큰 표가 latest.csv.gz, 칸이 다른 나머지 표는 표/<번호>_<이름>.csv.gz.
         meta '표 목록' 에 표마다 이름·줄·칸·파일을 적고, 표지·빈 시트·숨긴 시트처럼 싣지 않은 것도 까닭과 함께 적는다. '건수' 는 latest.csv.gz 의 줄 수.
- 개인정보 : 표마다 culture_api.clean_rows 와 personal 규칙을 그대로 쓴다. 한 표라도 사람마다 한 줄이면 자료 전체를 공개하지 않는다.
"""
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402
import personal  # noqa: E402
import unpack as U  # noqa: E402

VER = 1                      # 푸는 법이 바뀌어 다시 풀어야 하면 올린다
SUB = "표"                   # 나머지 표를 두는 하위 폴더
MARK = "묶음 풀기"           # meta 에 남기는 표시: {판, 지문, 결과}
MAX_TABLES = 60              # 칸이 서로 다른 표가 이보다 많으면 큰 것부터 싣고 나머지는 목록에만
HEAD = 40                    # 제목 줄을 찾으려고 보는 앞줄 수
BATCH = 5000
csv.field_size_limit(10 ** 9)


# ---------- 엑셀 ----------
_ESC = re.compile(r"(_x005F)?_x(00[0-9A-F]{2})_")      # 엑셀이 줄바꿈 같은 글자를 적는 꼴(_x000D_)


def _tag(e):
    return e.tag.rsplit("}", 1)[-1]


def _attr(e, name):
    return next((v for k, v in e.attrib.items() if k.rsplit("}", 1)[-1] == name), None)


def _col(ref):
    n = 0
    for ch in ref:
        if not "A" <= ch <= "Z":
            break
        n = n * 26 + ord(ch) - 64
    return n - 1


_DATE_FMT = set(range(14, 23)) | set(range(27, 37)) | {45, 46, 47} | set(range(50, 59))


def _is_date_fmt(code):
    code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]|_.|\*.', "", code or "").lower()
    return bool(re.search(r"yy|m+[/\-. ]*d|d+[/\-. ]*m|h+:?m|mm:ss", code)) and "0" not in re.sub(r"ss\.0+", "", code) and "#" not in code


def _date(v, fmt1904):
    """엑셀 날짜 번호 → 글자. 날짜로 볼 수 없으면 그대로."""
    try:
        x = float(v)
    except ValueError:
        return v
    if not 0 <= x < 2958466:
        return v
    sec = round((x - int(x)) * 86400)
    if x < 1:
        return f"{sec // 3600 % 24:02d}:{sec % 3600 // 60:02d}"
    day = dt.datetime(1904, 1, 1) if fmt1904 else dt.datetime(1899, 12, 30)
    t = day + dt.timedelta(days=int(x), seconds=sec)
    return t.strftime("%Y-%m-%d") if not sec else t.strftime("%Y-%m-%d %H:%M")


def _num(v):
    if len(v) < 12 and "E" not in v and "e" not in v:
        return v
    try:
        x = float(v)
    except ValueError:
        return v
    if x == int(x) and abs(x) < 1e15:
        return str(int(x))
    return format(x, ".15g") if "." in v or "E" in v or "e" in v else v


_SCI = re.compile(r"-?\d\.\d+[eE][+-]\d+")


def _plain(v):
    """dbf 숫자 꼴('1.67000000000e+002', '50.85972678000')을 읽기 쉽게."""
    if _SCI.fullmatch(v):
        return _num(v)
    return v.rstrip("0").rstrip(".") if v[-1:] == "0" and re.fullmatch(r"-?\d+\.\d+", v) else v


def _shared(z):
    out = []
    if "xl/sharedStrings.xml" not in z.namelist():
        return out
    with z.open("xl/sharedStrings.xml") as f:
        for _, e in ET.iterparse(f):
            if _tag(e) == "rPh":        # 발음 표시는 글이 아니다
                e.clear()
            elif _tag(e) == "si":
                out.append("".join(t.text or "" for t in e.iter() if _tag(t) == "t").strip())
                e.clear()
    return out


def _styles(z):
    if "xl/styles.xml" not in z.namelist():
        return []
    root, codes, out = ET.fromstring(z.read("xl/styles.xml")), {}, []
    for e in root.iter():
        if _tag(e) == "numFmt":
            codes[e.get("numFmtId")] = e.get("formatCode")
    for e in root:
        if _tag(e) == "cellXfs":
            for x in e:
                i = x.get("numFmtId") or "0"
                out.append(_is_date_fmt(codes[i]) if i in codes else int(i) in _DATE_FMT)
    return out


def _sheet_list(z):
    """[(시트 이름, 파일, 숨김)] 을 화면 순서대로."""
    rels = {}
    for e in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
        t = e.get("Target") or ""
        rels[e.get("Id")] = t.lstrip("/") if t.startswith("/") else "xl/" + t
    out, f1904 = [], False
    for e in ET.fromstring(z.read("xl/workbook.xml")).iter():
        if _tag(e) == "workbookPr":
            f1904 = e.get("date1904") in ("1", "true")
        if _tag(e) == "sheet":
            out.append((e.get("name") or "", rels.get(next((v for k, v in e.attrib.items() if k.endswith("}id")), ""), ""),
                        e.get("state", "visible") != "visible"))
    names = set(z.namelist())
    return [s for s in out if s[1] in names and "worksheets/" in s[1]], f1904


def _merge_ref(ref):
    m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref or "")
    return (int(m[2]), int(m[4]), _col(m[1]), _col(m[3])) if m else None


def sheet_rows(z, path, shared, dates, f1904):
    """시트 하나 → (줄 목록, 합친 칸 [(윗줄, 아랫줄, 왼칸, 오른칸)] 을 줄 번호에 맞춘 것)."""
    rows, nums, merges, n = [], [], [], 0
    with z.open(path) as f:
        for _, e in ET.iterparse(f):
            t = _tag(e)
            if t == "row":
                n = int(e.get("r") or n + 1)
                cells, j = {}, -1
                for c in e:
                    if _tag(c) != "c":
                        continue
                    j = _col(c.get("r")) if c.get("r") else j + 1
                    kind, v = c.get("t"), None
                    for x in c:
                        if _tag(x) == "v":
                            v = x.text
                        elif _tag(x) == "is":
                            v = "".join(y.text or "" for y in x.iter() if _tag(y) == "t")
                    if v is None or not v.strip() or kind == "e":      # '#REF!' 같은 계산 오류는 값이 아니다
                        continue
                    if kind == "s":
                        v = shared[int(v)] if int(v) < len(shared) else ""
                    elif kind in (None, "n"):
                        s = int(c.get("s") or 0)
                        v = _date(v, f1904) if s < len(dates) and dates[s] else _num(v)
                    v = _ESC.sub(lambda m: "" if m[1] or m[2] == "000D" else chr(int(m[2], 16)), v).strip() if "_x00" in v else v.strip()
                    if v:
                        cells[j] = v
                e.clear()
                if cells:
                    rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
                    nums.append(n)
            elif t == "mergeCell":
                m = _merge_ref(e.get("ref"))
                if m:
                    merges.append(m)
    at = {r: i for i, r in enumerate(nums)}
    out = []
    for a, b, l, r in merges:
        if r - l > 300 or a not in at:
            continue
        ix = [at[k] for k in range(a, min(b, nums[-1]) + 1) if k in at]
        out.append((ix, l, r))
    return rows, out


_NUMBER = re.compile(r"[-+]?[\d,]*\.?\d+%?")


def fill_merged(rows, merges, head=False, only=None):
    """합친 칸의 글을 가려진 칸에도 채운다. 제목 줄(head)은 가로·세로 모두, 몸통은 세로만(지역 묶음 등).
    몸통의 숫자는 두 번 세지 않게 두고, 표 폭을 거의 다 합친 줄(제목·주석)도 둔다."""
    width = max((len(r) for r in rows), default=0)
    for ix, l, r in merges:
        v = rows[ix[0]][l] if l < len(rows[ix[0]]) else ""
        if not v or r - l + 1 >= max(3, width * 0.8) or (not head and (_NUMBER.fullmatch(v) or len(ix) < 2)):
            continue
        for i in ix:
            if only is not None and i not in only:
                continue
            row = rows[i]
            if len(row) <= r:
                row.extend([""] * (r + 1 - len(row)))
            for j in range(l, (r if head else l) + 1):
                row[j] = row[j] or v


def book_tables(b):
    """엑셀 파일 하나 → (시트 이름, 줄, 합친 칸, 숨김)을 하나씩. 한 시트가 깨지면 줄 자리에 오류를 넣는다."""
    with zipfile.ZipFile(io.BytesIO(b) if isinstance(b, (bytes, bytearray)) else b) as z:
        if sum(i.file_size for i in z.infolist()) > U.MAX_BYTES:
            raise ValueError("풀린 크기 한도 넘음")
        sheets, f1904 = _sheet_list(z)
        shared, dates = _shared(z), _styles(z)
        for name, path, hidden in sheets:
            if hidden:
                yield name, [], [], True
                continue
            try:
                rows, merges = sheet_rows(z, path, shared, dates, f1904)
            except (ET.ParseError, ValueError, KeyError, zipfile.BadZipFile, OSError) as e:
                yield name, e, [], False
                continue
            yield name, rows, merges, False


# ---------- 제목 줄 ----------
def _filled(r):
    return sum(1 for c in r if c.strip())


def _wordy(r):
    """숫자가 아닌 칸이 반을 넘는가(연도·월은 제목에 흔하므로 글로 본다)."""
    v = [c.strip() for c in r if c.strip()]
    return bool(v) and sum(not _NUMBER.fullmatch(c) or bool(re.fullmatch(r"(?:19|20)\d\d", c)) for c in v) * 2 > len(v)


_TITLEISH = re.compile(r"단위|기준|조사\s*기간|자료\s*[:：]|현황$|목록$|^\s*(?:\d+(?:-\d+)?\.|[□○■▪※<(])")


def _headish(top, raw, i, need):
    """i 번째 줄이 제목 줄로 보이는가. 합친 칸으로 묶인 윗제목('구분 | 2019 | 2020')은 가짓수가 적어도 되지만 자료 제목·단위 줄은 아니다."""
    r = [c.strip() for c in top[i] if c.strip()]
    kinds = set(r)
    if len(r) < need or _filled(raw[i]) < 2 or not (_wordy(top[i]) or i == 0):
        return False
    if len(kinds) >= need:
        return sum(len(c) for c in kinds) <= 60 * len(kinds)
    return len(kinds) >= 2 and max(map(len, kinds)) <= 40 and not any(_TITLEISH.search(c) for c in kinds)


def _span(top, h, merges):
    """제목이 h 줄부터 몇 줄인가(합친 칸을 따라 아래로 넓힌다)."""
    end = h
    for _ in range(3):
        inside = [m for m in merges if h <= m[0][0] <= end]
        low = max([m[0][-1] for m in inside if len(m[0]) <= 5] + [end])
        if low == end and end + 1 < len(top) and any(m[2] > m[1] and m[0][-1] == end for m in inside) and _wordy(top[end + 1]) \
                and sum(len(c) for c in top[end + 1]) <= 15 * _filled(top[end + 1]):
            low = end + 1                     # 가로로 묶은 칸 바로 아래의 작은 제목
        if low == end or low - h > 5:
            break
        end = low
    return end - h + 1


def head_of(rows, merges=()):
    """앞줄들에서 (제목 줄 번호, 제목 줄 수, 칸 이름). 표로 볼 수 없으면 None."""
    raw = rows[:HEAD]
    if not raw:
        return None
    top = [list(r) for r in raw]
    near = [([i for i in m[0] if i < len(top)], m[1], m[2]) for m in merges if m[0][0] < len(top)]
    fill_merged(top, near, head=True)
    counts = sorted(_filled(r) for r in top)
    usual = counts[int(len(counts) * 0.6)] if len(counts) > 2 else counts[-1]
    need = max(2, (usual + 1) // 2 if usual > 3 else 2)
    h = next((i for i in range(min(len(top), 15)) if _headish(top, raw, i, need)), None)
    if h is None:
        return None
    deep = _span(top, h, near) if near else 1
    if not near and h + 1 < len(top) and usual > 3:       # csv 로 바꾸며 풀린 두 줄 제목: 윗줄의 빈칸은 아랫줄이, 아랫줄의 빈칸은 윗줄이 채운다
        a, b = top[h], top[h + 1]
        n = max(len(a), len(b))
        a, b = a + [""] * (n - len(a)), b + [""] * (n - len(b))
        gaps = [j for j in range(n) if not a[j].strip()]
        holes = [j for j in range(n) if not b[j].strip()]
        if len(gaps) >= 2 and holes and _wordy(b) and all(b[j].strip() for j in gaps[:-1]) and all(a[j].strip() for j in holes):
            deep, last = 2, ""
            for j in range(n):
                last = a[j] = a[j].strip() or last
            top = top[:h] + [a, b] + top[h + 2:]
    n = max(len(r) for r in top[h:h + deep])
    cols, seen = [], {}
    for j in range(n):
        parts = []
        for r in top[h:h + deep]:
            v = re.sub(r"\s+", " ", r[j].lstrip("\ufeff")).strip() if j < len(r) else ""
            if v and v not in parts:
                parts.append(v)
        c = "_".join(parts) or f"칸{j + 1}"
        seen[c] = seen.get(c, 0) + 1
        cols.append(c if seen[c] == 1 else f"{c}_{seen[c]}")
    if max(len(p) for p in seen) > 200 or (len(cols) > 3 and len([p for p in seen if not re.fullmatch(r"칸\d+", p)]) < 2):
        return None
    real = [p for p in seen if not re.fullmatch(r"칸\d+", p)]
    if any(p.startswith("※") for p in real) or (len(cols) > 4 and len(real) < len(cols) * 0.6 and sorted(map(len, real))[len(real) // 2] > 15):
        return None                             # 칸을 합쳐 꾸민 안내문
    return h, deep, cols


# ---------- 줄로 풀어 임시 폴더에 ----------
def text_encoding(f):
    """파일 전체를 풀어 보고 고른다(앞부분에 한글이 없는 큰 표를 잘못 읽지 않게)."""
    import codecs
    head = f.read(4)
    f.seek(0)
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    bad = {}
    for enc in ("utf-8-sig", "cp949"):
        d, n = codecs.getincrementaldecoder(enc)("strict"), 0
        try:
            while True:
                x = f.read(1 << 20)
                d.decode(x, final=not x)
                n += len(x)
                if not x:
                    f.seek(0)
                    return enc
        except UnicodeDecodeError:
            bad[enc] = n
        f.seek(0)
    return "utf-8-sig" if bad["utf-8-sig"] > bad["cp949"] else "cp949"


def text_rows(f):
    enc = text_encoding(f)
    t = io.TextIOWrapper(f, encoding=enc, errors="replace", newline="")
    head = [x for x in (t.readline(1 << 20) for _ in range(20)) if x.strip()]
    delim = max(",\t|;", key=lambda d: sum(min(x.count(d), 200) for x in head)) if head else ","
    t.seek(0)
    for r in csv.reader((x.replace("\0", "") for x in t), delimiter=delim):
        yield [c.strip().strip("\ufeff") for c in r]


class Found:
    """찾은 표 하나. rows 는 임시 파일에 있다."""
    def __init__(self, name, where, note="", cols=None, path="", n=0, title=""):
        self.name, self.where, self.note, self.cols, self.path, self.n, self.title = name, where, note, cols or [], path, n, title
        self.digest = ""

    def rows(self):
        with open(self.path, encoding="utf-8", newline="") as f:
            yield from csv.reader(f)


def spool(tmp, name, where, rows, merges=()):
    """줄 → 제목 줄을 찾아 떼고 몸통을 임시 파일에. 표가 아니면 까닭만 적는다."""
    it = iter(rows)
    top = []
    for r in it:
        if any(c.strip() for c in r):
            top.append(r)
        if len(top) >= HEAD:
            break
    if not top:
        return Found(name, where, "빈 표")
    h = head_of(top, merges)
    if not h or len(top) <= h[0] + h[1]:
        return Found(name, where, "표가 아님(글·표지)" if len(top) > 1 else "제목 줄만 있음", n=0)
    at, deep, cols = h
    if merges:                                                    # 엑셀은 rows 가 목록이라 몸통의 합친 칸을 미리 채운다(top 의 줄도 같은 목록)
        fill_merged(rows, merges, only=set(range(at + deep, len(rows))))
    path, n, sha, broken = os.path.join(tmp, f"{len(os.listdir(tmp))}.csv"), 0, hashlib.sha256(), 0
    width, used = len(cols), [False] * len(cols)

    def body():
        yield from top[at + deep:]
        yield from it
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        for r in body():
            if len(r) > width and any(c for c in r[width:]):        # 제목 줄보다 칸이 많은 줄: 칸을 늘린다
                more = min(len(r), width + 50) - width
                cols += [f"칸{width + k + 1}" for k in range(more)]
                used += [False] * more
                width += more
            r = r[:width]
            if not any(r):
                continue
            for j, c in enumerate(r):
                if c:
                    used[j] = True
            w.writerow(r)
            broken += any("\ufffd" in c for c in r)
            sha.update("\x1f".join(r).rstrip("\x1f").encode("utf-8", "replace") + b"\n")
            n += 1
    if not n or sum(used) < 2:
        return Found(name, where, "제목 줄만 있음" if not n else "표가 아님(글·표지)")
    if broken > max(3, n * 0.2):
        return Found(name, where, "글자가 깨져 못 읽음")
    drop = [j for j in range(width) if not used[j] and re.fullmatch(r"칸\d+", cols[j])]       # 이름도 값도 없는 칸
    if drop:
        keep, p2 = [j for j in range(width) if j not in set(drop)], path + ".2"
        with open(path, encoding="utf-8", newline="") as a, open(p2, "w", encoding="utf-8", newline="") as b:
            w = csv.writer(b)
            for r in csv.reader(a):
                w.writerow([r[j] if j < len(r) else "" for j in keep])
        os.replace(p2, path)
        cols = [cols[j] for j in keep]
    t = Found(name, where, "", cols, path, n, re.sub(r"\s+", " ", " / ".join(dict.fromkeys(c.strip() for r in top[:at] for c in r if c.strip())))[:120])
    t.digest = sha.hexdigest()
    return t


def read_book(b, where, tmp):
    for sheet, rows, merges, hidden in book_tables(b):
        if hidden:
            yield Found(sheet, where, "숨긴 시트라 싣지 않음")
        elif isinstance(rows, Exception):
            yield Found(sheet, where, f"못 읽음: {type(rows).__name__}")
        else:
            yield spool(tmp, sheet, where, rows, merges)


TABLE_EXT = (".csv", ".txt", ".tsv", ".dbf", ".xlsx", ".xls", ".zip")


def read_zip(src, tmp, depth=1, budget=None, prefix=""):
    budget = budget if budget is not None else [U.MAX_BYTES]
    with zipfile.ZipFile(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > U.MAX_MEMBERS:
            raise ValueError(f"파일이 너무 많음({len(infos)})")
        names = {U.member_name(i): i for i in infos}
        for name, i in sorted(names.items(), key=lambda x: x[0]):
            base, ext = os.path.splitext(os.path.basename(name))
            ext = ext.lower()
            if ext not in TABLE_EXT or base.startswith(("~$", "._")):
                continue
            budget[0] -= i.file_size
            if budget[0] < 0:
                raise ValueError("풀린 크기 한도 넘음")
            where = prefix + base + ext
            try:
                with z.open(i) as f:
                    head = f.read(8)
                if head[:4] == b"PK\x03\x04" and ext != ".zip":       # 이름은 csv 인데 속은 엑셀인 것(저작권 등록부)
                    ext = ".xlsx"
                if head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                    yield Found(base, where, "옛 엑셀·한글 파일이라 못 엶")
                elif ext == ".zip":
                    if depth > 0:
                        yield from read_zip(z.read(i), tmp, depth - 1, budget, prefix)
                    else:
                        yield Found(base, where, "묶음이 너무 깊어 안 엶")
                elif ext == ".xlsx":
                    for t in read_book(z.read(i), where, tmp):
                        if re.fullmatch(r"(?:sheet|시트|data)\s*\d*", t.name, re.I):       # 뜻 없는 시트 이름이면 파일 이름을 앞세운다
                            t.name = base if t.name[-1:] in "1Aa트t" else f"{base}/{t.name}"
                        yield t
                else:
                    with z.open(i) as f:
                        if ext == ".dbf":
                            cpg = names.get(os.path.splitext(name)[0] + ".cpg")
                            cols, rows = U.read_dbf(f, z.read(cpg).decode("ascii", "ignore") if cpg else "")
                            t = spool(tmp, base, where, _chain([cols], ([_plain(c) for c in r] for r in rows)))
                        else:
                            t = spool(tmp, base, where, text_rows(f))
                            if ext == ".txt" and t.path and not _steady(t):
                                t = Found(base, where, "표가 아님(글·표지)")
                        yield t
            except Exception as e:  # noqa: BLE001 — 한 파일이 깨져도 나머지는 연다(시간 한도는 BaseException 이라 지나간다)
                if budget[0] < 0:
                    raise
                yield Found(base, where, f"못 읽음: {type(e).__name__} {str(e)[:60]}")


def holds_table(src):
    """zip 원본(경로·바이트·파일 객체)에 표가 될 만한 파일이 있나. 사진·3D·음원·문서뿐이면 False(통째로 받지 않으려고 이름만 본다)."""
    with zipfile.ZipFile(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src) as z:
        names = {U.member_name(i) for i in z.infolist() if not i.is_dir()}
    if "xl/workbook.xml" in names:
        return True
    if names & set(U.DOC):
        return False
    return any(os.path.splitext(n)[1].lower() in TABLE_EXT and not n.lower().endswith(".txt") and not os.path.basename(n).startswith(("~$", "._")) for n in names)


def xml_rows(b):
    """줄마다 같은 꼴인 xml(<root><row><칸>값</칸>…</row>…) → 제목 줄과 줄. 그런 꼴이 아니면 ValueError."""
    if b"<!ENTITY" in b[:1 << 16]:
        raise ValueError("엔티티가 든 xml 은 안 엶")
    try:
        top = ET.fromstring(b)
    except ET.ParseError:                                       # 글 속의 & 와 못 쓰는 글자만 고쳐 한 번 더
        t = b.decode(text_encoding(io.BytesIO(b)), "replace").lstrip("\ufeff")
        t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", re.sub(r"&(?!#?\w{1,10};)", "&amp;", re.sub(r"^<\?xml[^>]*\?>", "", t)))
        try:
            top = ET.fromstring(t)
        except ET.ParseError as e:
            raise ValueError(f"xml 을 못 읽음: {e}") from None
    while len(top) == 1 and len(top[0]) and len(top[0][0]):       # <root><list><row>…
        top = top[0]
    recs, tags = [], {}
    for e in top:
        r = {}
        for c in e:
            t, v = _tag(c), re.sub(r"\s+", " ", " ".join(c.itertext())).strip()
            r[t] = f"{r[t]} {v}".strip() if t in r else v
            tags.setdefault(t)
        if r:
            recs.append(r)
    if len(recs) < 2 or len(tags) < 2 or len(recs) * 2 < len(top) or sum(map(len, recs)) < len(recs) * len(tags) * 0.3:
        raise ValueError("줄마다 같은 꼴인 xml 이 아님")
    cols = list(tags)
    return [cols] + [[r.get(c, "") for c in cols] for r in recs]


def maybe_text(head):
    """앞부분(4KB쯤)만 보고: 글자 표나 xml 일 수 있나. 사진·음원·영상·PDF·json 이면 False."""
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return True
    return bool(head.strip()) and b"\0" not in head and head.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] not in (b"{", b"[") and head[:4] not in (b"%PDF", b"\x89PNG", b"OggS", b"RIFF") and head[:3] not in (b"\xff\xd8\xff", b"GIF", b"ID3")


def read_plain(b, tmp):
    """zip 이 아닌 원본(바이트) → [Found]. 글자 표나 줄 꼴 xml 이 아니면 ValueError."""
    head = b[:4096]
    if not maybe_text(head):
        raise ValueError("글자 표가 아님")
    if head.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] == b"<" or head[:4] in (b"\xff\xfe<\0", b"\xfe\xff\0<"):
        rows = xml_rows(b)
        t = spool(tmp, "표", "", rows)
        t.cols = t.cols if t.cols == rows[0] or not t.path else rows[0]
        return [t]
    t = spool(tmp, "표", "", text_rows(io.BytesIO(b)))
    if not t.path or len(t.cols) < 2 or not _steady(t) and t.n > 1:
        raise ValueError("글자 표가 아님")
    return [t]


def _chain(a, b):
    yield from a
    yield from b


def _steady(t):
    """txt 가 표인가: 줄마다 칸 수가 거의 같다."""
    n = ok = 0
    for r in t.rows():
        n += 1
        ok += len(r) == len(t.cols)
        if n >= 200:
            break
    return n >= 2 and ok >= n * 0.9


def read_all(src, tmp):
    """원본 파일(엑셀 또는 묶음) → [Found]."""
    if U.is_bundle(src):
        return list(read_zip(src, tmp))
    if not zipfile.is_zipfile(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src):
        if isinstance(src, (bytes, bytearray)):
            return read_plain(bytes(src), tmp)
        with open(src, "rb") as f:
            return read_plain(f.read(U.MAX_BYTES), tmp)
    with zipfile.ZipFile(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src) as z:
        if "xl/workbook.xml" not in z.namelist():
            raise ValueError("엑셀도 표 묶음도 아님(문서 파일)")
    return list(read_book(src, "", tmp))


# ---------- 놓는 법 ----------
def _sig(cols):
    return tuple(sorted(re.sub(r"\s+", "", c).lower() for c in cols))


class Group:
    """칸이 같은 표 묶음. 둘 이상이면 앞에 '파일' 칸을 붙여 쌓는다."""
    def __init__(self, tables):
        self.tables, self.n = tables, sum(t.n for t in tables)
        self.cols = list(tables[0].cols)
        self.stacked = len(tables) > 1
        self.label = next(c for c in ("파일", "파일 이름", "원본 파일") if c not in self.cols) if self.stacked else ""
        self.out_cols = ([self.label] if self.stacked else []) + self.cols
        names = [label_of(t) for t in tables]
        self.tags = {id(t): n if names.count(n) == 1 else f"{t.where}#{i + 1}" for i, (t, n) in enumerate(zip(tables, names))}
        self.name = _common([t.name for t in tables]) if self.stacked else tables[0].name

    def rows(self):
        for t in self.tables:
            order = None
            if t.cols != self.cols:
                at = {re.sub(r"\s+", "", c).lower(): j for j, c in enumerate(t.cols)}
                order = [at[re.sub(r"\s+", "", c).lower()] for c in self.cols]
            tag = self.tags[id(t)]
            for r in t.rows():
                r += [""] * (len(self.cols) - len(r))
                if order:
                    r = [r[j] for j in order]
                yield [tag] + r if self.stacked else r


def label_of(t):
    f = os.path.splitext(t.where)[0]
    return f"{f}/{t.name}" if f and f != t.name else t.name


def _common(names):
    a = os.path.commonprefix(names).strip(" _-([,.0123456789")
    return a if len(a) >= 2 else names[0]


def arrange(found):
    """표들을 묶음으로. 같은 내용은 하나만, 가장 큰 묶음(줄×칸)이 앞."""
    seen, by, skipped = {}, {}, []
    for t in sorted(found, key=lambda t: t.where.lower().endswith(".dbf")):     # 같은 내용이면 csv 를 남긴다(dbf 는 칸 이름이 잘림)
        if not t.path:
            skipped.append(t)
            continue
        if t.digest in seen:
            t.note = f"'{label_of(seen[t.digest])}' 와 내용이 같음"
            skipped.append(t)
            continue
        seen[t.digest] = t
        by.setdefault(_sig(t.cols), []).append(t)
    solid = [t for g in by.values() for t in g if not t.where.lower().endswith(".dbf")]
    for key, g in list(by.items()):           # shp 속성표가 같이 든 csv 와 같은 표면(줄 수·칸 수 같음) csv 만 싣는다
        for t in [t for t in g if t.where.lower().endswith(".dbf")]:
            twin = next((x for x in solid if x.n == t.n and len(x.cols) == len(t.cols)), None)
            if twin:
                t.note = f"'{label_of(twin)}' 와 같은 표(shp 속성표)"
                skipped.append(t)
                g.remove(t)
        if not g:
            by.pop(key)
    order = {id(t): i for i, t in enumerate(found)}
    groups = [Group(sorted(g, key=lambda t: order[id(t)])) for g in by.values()]
    groups.sort(key=lambda g: (-g.n * len(g.cols), order[id(g.tables[0])]))
    return groups, skipped


def _dicts(group):
    out = []
    for r in group.rows():
        out.append(dict(zip(group.out_cols, r)))
        if len(out) >= BATCH:
            yield out
            out = []
    if out:
        yield out


_POINT = re.compile(r"\s*(?:12[4-9]|13[0-2]|3[3-9])\.[0-9]{4,}\s*")
_DIAL = re.compile(r"\s*\(?(?:\+?82[-. )]*)?\(?0?\d{1,3}[-. )]+\d{3,4}[-. ]+\d{4}\s*")


def _odd_cols(g, cols):
    """칸 이름으로 알 수 없는 좌표·전화 칸('GPS X축', 외국어 표): 값이 거의 다 좌표나 전화 꼴이면 뺀다."""
    at = {c: j for j, c in enumerate(g.out_cols)}
    full, hit = dict.fromkeys(cols, 0), dict.fromkeys(cols, 0)
    for i, r in enumerate(g.rows()):
        if i >= 3000:
            break
        for c in cols:
            v = r[at[c]]
            if v:
                full[c] += 1
                hit[c] += bool(_POINT.fullmatch(v) or _DIAL.fullmatch(v))
    return {c for c in cols if hit[c] and hit[c] >= full[c] * 0.6}


_DICT = re.compile(r"^(?:컬럼|칼럼|항목|필드|변수|칸|속성)\s*_?명?(?:\(.*\))?$|^원본\s*_?(?:컬럼|칼럼)명$")
_SAMPLE = re.compile(r"예시|허용값|샘플|^값$|최빈")


def _dict_mask(cols, pk, rules_path):
    """데이터사전·코드북: 사람 이름·연락처 칸의 '예시'·'허용값' 에 진짜 값이 적혀 있으므로 그 줄의 예시를 비운다."""
    key = [c for c in cols if _DICT.search(c)]
    ex = [c for c in cols if _SAMPLE.search(c)]
    if not key or not ex:
        return lambda r: r
    r0 = personal.rules("file_bulk", pk, rules_path)
    own = {personal.norm(c) for k in ("뺄 칸", "이름만", "제목", "번호") for c in r0[k]}

    def fix(r):
        for v in (str(r.get(k) or "") for k in key):
            if v and (not ca.keep_col(v) or personal.is_person_col(v) or personal.needs_values(v) or personal.norm(v) in own):
                return {**r, **{c: "" for c in ex if c in r}}
        return r
    return fix


_AREA = {k.lower() for k in ca.SIDO_KEYS + ca.SGG_KEYS + ca.ADDR_KEYS}


def clean_group(g, pk, path, rules_path=None):
    """묶음 하나를 개인정보·좌표 규칙대로 걸러 path 에 쓴다. (남긴 칸, 뺀 칸, 좌표 남긴 줄, 시군구 개수, 공개 안 할 까닭)"""
    coord = ca.coord_rule("file_bulk", pk)
    if personal.rules("file_bulk", pk, rules_path)["이름은 명칭"]:      # 유산·시설 이름인 '이름' 칸(사람 이름 칸 규칙에 걸리지 않게 바꿔 적는다)
        g.out_cols = ["명칭" if personal.norm(c) == "이름" and "명칭" not in g.out_cols else c for c in g.out_cols]
    base = [c for c in g.out_cols if ca.keep_col(c)]
    why = personal.whole_reason("file_bulk", pk, base, rules_path) or ("" if personal.rules("file_bulk", pk, rules_path)["사람 표 아님"] else personal.log_reason(g.cols))
    if why:
        return [], [], 0, {}, why
    odd = _odd_cols(g, base) if not coord else set()
    base = [c for c in base if c not in odd]
    maybe = [c for c in base if personal.needs_values(c)]
    vals, counts, seen = {c: {} for c in maybe}, {}, set()
    where = [c for c in g.out_cols if c.lower() in _AREA]          # region_of 이 보는 칸만 넘긴다(큰 표를 빠르게)
    if not (where or maybe or coord):
        counts[ca.region_of({})] = g.n
    for rows in _dicts(g) if counts == {} else ():
        for r in rows:
            k = ca.region_of({c: r[c] for c in where})
            counts[k] = counts.get(k, 0) + 1
            for c in maybe:
                vals[c].setdefault(ca.scrub(r[c]), 1)
        if coord:
            clean, _ = ca.clean_rows(rows, coord)
            seen |= {k for r in clean for k in r}
    plan = personal.plan("file_bulk", pk, base, [{c: v} for c in maybe for v in vals[c]], rules_path, sample=next(iter(_dicts(g)), []))
    keep = [c for c in g.out_cols if (c in base or c in seen) and c not in plan["뺄"]]
    n_coord, mask = 0, _dict_mask(g.cols, pk, rules_path)
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, compresslevel=6) as z, io.TextIOWrapper(z, encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keep, extrasaction="ignore")
        w.writeheader()
        for rows in _dicts(g):
            clean, k = ca.clean_rows(rows, coord)
            n_coord += k
            w.writerows({k: personal.hide_labeled(v) for k, v in mask(r).items()} for r in personal.follow(plan, clean))
    return keep, [c for c in g.out_cols if c not in keep], n_coord, counts, ""


def safe_name(s):
    return re.sub(r"[^\w가-힣.-]+", "_", s).strip("_.")[:40] or "표"


def note_title(t):
    """표 위에 붙은 제목·단위 글(연락처·사람이 적힌 것은 싣지 않는다)."""
    return "" if re.search(r"담당|작성|문의|성명|연락|☎|이름", t) or ca.scrub(t) != t else t


def build(src, pk, d, rules_path=None):
    """원본 → 폴더 d 에 latest.csv.gz·표/*.csv.gz. 돌려주는 것: meta 에 넣을 것 dict(건수·남긴 칸·뺀 칸·표 목록·까닭·counts)."""
    with tempfile.TemporaryDirectory() as tmp:
        groups, skipped = arrange(read_all(src, tmp))
        listing, main = [], None
        for i, g in enumerate(groups):
            row = {"이름": g.name, "파일": "", "줄": g.n, "칸": []}
            if i >= MAX_TABLES:
                listing.append({**row, "까닭": f"칸이 다른 표가 {MAX_TABLES}개를 넘어 목록에만 적음"})
                continue
            rel = "latest.csv.gz" if i == 0 else f"{SUB}/{i:02d}_{safe_name(g.name)}.csv.gz"
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
            keep, gone, n_coord, counts, why = clean_group(g, pk, os.path.join(d, rel), rules_path)
            if why:
                return {"까닭": why, "건수": g.n, "표 목록": [], "counts": {}, "묶은 표": len(groups)}
            row.update({"파일": rel, "칸": keep})
            if gone:
                row["뺀 칸"] = gone
            if g.stacked:
                row["묶은 파일"] = {g.tags[id(t)]: t.n for t in g.tables}
            elif g.tables[0].where:
                row["곳"] = g.tables[0].where
            title = note_title(g.tables[0].title)
            if title:
                row["제목 글"] = title
            listing.append(row)
            if i == 0:
                main = (keep, gone, n_coord, g.n, counts)
        listing += [{"이름": t.name, **({"곳": t.where} if t.where else {}), "줄": t.n, "까닭": t.note} for t in skipped]
        if not main:
            return {"까닭": "", "건수": 0, "표 목록": listing, "counts": {}, "묶은 표": 0}
        keep, gone, n_coord, n, counts = main
        return {"까닭": "", "건수": n, "남긴 칸": keep, "뺀 칸": gone, "좌표 남긴 줄": n_coord, "표 목록": listing, "counts": counts, "묶은 표": len(groups)}
