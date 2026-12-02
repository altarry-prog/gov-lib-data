"""국가도서관통계시스템 통계 자료실: 공공도서관 통계조사 결과표(2007~) 와 결과보고서 목록 (H24-2).

원천: https://www.libsta.go.kr/libsta/board/statref  (로그인 없음)
- 목록  /libsta/board/statref/list.do?pageNo=&display=  (JSON: BRD_SEQ, TITLE, FST_REG_DE, ATCH_FILE_ID)
- 글    /libsta/board/statref/detail/<BRD_SEQ>  (첨부 링크 /libsta/filemanager/<ATCH_FILE_ID>/<순번>)
결과(data/libsta_ref/):
- index.csv  : 통계·평가·기타 자료실 글 전부(게시판·번호·등록일·제목·첨부 이름·주소) — 결과보고서, 공공도서관 운영평가 결과보고서·지침, 작은도서관 실태조사 포함
- tables/<연도>_<시트>.csv.gz : '결과표' 글의 엑셀을 시트마다 CSV 로(병합된 머리줄을 '_'로 이어 한 줄로). 전화·팩스 칸은 버림
- national.csv : 연도별 도서관 수(도서관코드 기준)와 받은 시트·칸 수 — 항목별 합계는 해마다 칸 구성이 달라 정리층에서 따로 맞춘다
API(2022~)로는 못 보는 2007~2021년을 채우려는 것. 원본 엑셀은 저장하지 않는다(다시 받을 수 있음).
망 오류는 3번 다시 시도, 안 되면 그 글·파일만 건너뛰고 기록.
사용: python3 collectors/libsta_ref.py run
"""
import csv
import datetime as dt
import gzip
import html
import io
import json
import os
import re
import time
import urllib.request

BASE = "https://www.libsta.go.kr"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "libsta_ref")
DROP = re.compile(r"전화|팩스|FAX|담당자|이메일|e-?mail", re.I)
LICENSE = "국가도서관통계시스템 공개 통계(출처: 국립중앙도서관 국가도서관통계시스템)"


def http(u, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data libsta"}), timeout=timeout) as r:
        return r.read()


def fetch(get, u, tries=3, wait=2):
    last = ""
    for i in range(tries):
        try:
            return get(u)
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(wait * (i + 1))
    raise RuntimeError(last or "응답 없음")


BOARDS = {"statref": "통계 자료실", "evalref": "평가 자료실", "etcref": "기타 자료실"}   # 2026-12-02: 운영평가 결과보고서·지침, 기타 현황표도 목록에


def posts(get, wait=2, board="statref"):
    out, page = [], 1
    while page < 30:
        d = json.loads(fetch(get, f"{BASE}/libsta/board/{board}/list.do?search_txt=&search_option=&pageNo={page}&display=50", wait=wait))
        rows = d.get("board_list") or []
        if not rows:
            break
        out += rows
        if len(out) >= int(d.get("total_cnt") or 0):
            break
        page += 1
    return out


def files_of(detail_html):
    return [(BASE + u, html.unescape(n).strip()) for u, n in
            re.findall(r'href="(/libsta/filemanager/FILE_ID_\d+/\d+)"[^>]*>([^<]+)<', detail_html)]


def year_of(name, title):
    """실적(기준) 연도. 2021년 조사부터 파일 이름 앞 연도는 조사 연도라 "('20년 실적)" 쪽을 쓴다."""
    m = re.search(r"['_’‘](\d\d)년\s*_?실적", name)
    if m:
        return "20" + m.group(1)
    m = re.search(r"(20\d\d)", name) or re.search(r"(20\d\d)", title)
    return m.group(1) if m else ""


def flatten_sheet(ws):
    """병합된 머리줄을 채워 한 줄 칸 이름으로. 첫 칸이 숫자인 줄부터 자료."""
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    k = 0
    while k < len(rows) and not re.fullmatch(r"\d+(\.0)?", str(rows[k][0] if rows[k] else "").strip()):
        k += 1
    if k == 0 or k >= len(rows):
        return [], []
    n = max(len(r) for r in rows[:k + 1])
    hdr = [r + [None] * (n - len(r)) for r in rows[:k]]
    for mr in getattr(ws, "merged_cells", None).ranges if getattr(ws, "merged_cells", None) else []:
        if mr.min_row > k:
            continue
        v = hdr[mr.min_row - 1][mr.min_col - 1]
        for rr in range(mr.min_row, min(mr.max_row, k) + 1):
            for cc in range(mr.min_col, min(mr.max_col, n) + 1):
                hdr[rr - 1][cc - 1] = v
    cols = []
    for i in range(n):
        parts = []
        for r in hdr:
            v = str(r[i]).replace("\n", " ").strip() if r[i] not in (None, "") else ""
            if v and (not parts or parts[-1] != v):
                parts.append(v)
        name = "_".join(parts) or f"칸{i + 1}"
        while name in cols:
            name += "'"
        cols.append(name)
    data = [r + [None] * (n - len(r)) for r in rows[k:] if any(x not in (None, "") for x in r)]
    return cols, data


def read_book(raw, name):
    if name.lower().endswith(".xls"):
        import xlrd  # noqa: PLC0415  (워크플로에서 pip 로 설치)
        bk = xlrd.open_workbook(file_contents=raw, formatting_info=True)
        out = []
        for sh in bk.sheets():
            class W:   # openpyxl 과 같은 모양으로
                pass
            w = W()
            w.title = sh.name
            w.iter_rows = lambda values_only=True, sh=sh: (sh.row_values(i) for i in range(sh.nrows))
            class MR:
                def __init__(s, a, b, c, d):
                    s.min_row, s.max_row, s.min_col, s.max_col = a + 1, b, c + 1, d
            w.merged_cells = type("M", (), {"ranges": [MR(*m) for m in sh.merged_cells]})()
            out.append(w)
        return out
    import openpyxl  # noqa: PLC0415
    return openpyxl.load_workbook(io.BytesIO(raw), data_only=True).worksheets


def num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def run(out=OUT, get=http, log=print, today=None, wait=2):
    today = (today or dt.date.today()).isoformat()
    os.makedirs(os.path.join(out, "tables"), exist_ok=True)
    written = set()
    skipped, index, national = [], [], {}
    ps = []
    for board in BOARDS:
        try:
            ps += [dict(x, _board=board) for x in posts(get, wait=wait, board=board)]
        except Exception as e:  # noqa: BLE001
            skipped.append(f"목록 {board}: {str(e)[:120]}")
    for p in ps:
        board = p["_board"]
        seq, title = p.get("BRD_SEQ"), html.unescape(str(p.get("TITLE") or ""))
        try:
            fl = files_of(fetch(get, f"{BASE}/libsta/board/{board}/detail/{seq}", wait=wait).decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            skipped.append(f"글 {board} {seq}: {str(e)[:100]}")
            fl = []
        index.append({"게시판": BOARDS[board], "글번호": seq, "등록일": p.get("FST_REG_DE", ""), "제목": title,
                      "첨부": " | ".join(n for _, n in fl), "첨부주소": " ".join(u for u, _ in fl),
                      "원천주소": f"{BASE}/libsta/board/{board}"})
        if board != "statref" or "결과표" not in title:
            continue
        for u, name in fl:
            if not re.search(r"\.xlsx?$", name, re.I):
                continue
            y = year_of(name, title)
            if not y:
                continue
            try:
                sheets = read_book(fetch(get, u, wait=wait), name)
            except Exception as e:  # noqa: BLE001
                skipped.append(f"{name}: {str(e)[:100]}")
                continue
            tot = national.setdefault(y, {"연도(실적)": y, "도서관 수": 0, "파일": name})
            seen_codes = set()
            for ws in sheets:
                cols, data = flatten_sheet(ws)
                if not cols:
                    continue
                keep = [i for i, c in enumerate(cols) if not DROP.search(c) and any(r[i] not in (None, "") for r in data)]   # 빈 칸 버림
                safe = re.sub(r"[^0-9A-Za-z가-힣_()-]+", "_", ws.title)[:40]
                fn = f"{y}_{safe}.csv.gz"
                written.add(fn)
                with gzip.open(os.path.join(out, "tables", fn), "wt", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow([cols[i] for i in keep])
                    for r in data:
                        w.writerow(["" if r[i] is None else r[i] for i in keep])
                # 도서관 수: 도서관코드 칸이 없으면(2014~2018) 도서관명 칸으로 센다
                key_i = next((i for i, c in enumerate(cols) if "도서관코드" in c), None)
                by_row = key_i is None   # 이름은 지역마다 겹치므로(중앙도서관 등) 줄 수로 센다
                if by_row:
                    key_i = next((i for i, c in enumerate(cols) if c.split("_")[-1] in ("도서관명", "도서관 명")), None)
                if key_i is not None and ws is sheets[0]:
                    vals = [r[key_i] for r in data if r[key_i] not in (None, "")]
                    seen_codes |= {f"{n}:{v}" for n, v in enumerate(vals)} if by_row else {str(v) for v in vals}
                tot["시트"] = tot.get("시트", 0) + 1
                tot["칸"] = tot.get("칸", 0) + len(keep)
            tot["도서관 수"] = max(tot["도서관 수"], len(seen_codes))
            time.sleep(0.5)
    if national and not skipped:   # 다 받았을 때만 이번에 안 쓴 옛 파일(연도 이름 바뀐 것) 지움
        for fn in os.listdir(os.path.join(out, "tables")):
            if fn not in written:
                os.remove(os.path.join(out, "tables", fn))
    with open(os.path.join(out, "index.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["게시판", "글번호", "등록일", "제목", "첨부", "첨부주소", "원천주소"])
        w.writeheader()
        w.writerows(index)
    if national:
        cols = ["연도(실적)", "도서관 수", "시트", "칸", "파일"]
        with open(os.path.join(out, "national.csv"), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(sorted(national.values(), key=lambda r: r["연도(실적)"]))
    meta = {"원천": "국가도서관통계시스템 통계·평가·기타 자료실", "원천주소": [f"{BASE}/libsta/board/{b}" for b in BOARDS], "수집일": today, "이용조건": LICENSE,
            "글": len(index), "게시판별 글": {v: sum(1 for r in index if r["게시판"] == v) for v in BOARDS.values()}, "결과표 연도": sorted(national), "건너뜀": skipped[:40], "뺀 칸": "전화·팩스·담당자·이메일",
            "주의": "결과표는 도서관별 원표. 해마다 칸 이름·구성이 달라 연도 간 비교는 칸을 맞춘 뒤에 한다",
            "상태": "일부" if skipped else "완료"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"libsta 자료실: 글 {len(index)}, 결과표 연도 {sorted(national)}, 건너뜀 {len(skipped)}")
    return meta


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        run()
