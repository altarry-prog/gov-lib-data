"""압축 묶음 풀기(2026-12-23, H41): csv·txt·xlsx 묶음과 공간자료(shp) 속성표(dbf)를 표로 꺼낸다. 외부 꾸러미 없음.

까닭: 공공데이터포털 파일데이터 가운데 여러 파일을 zip 으로 묶은 것은 머리 글자가 xlsx 와 같아 '엑셀'로 보고 0줄이 됐다(원본은 비공개 Release 에 있음 → 다시 받지 않는다).
- is_bundle(b)  : zip 이고 엑셀·한글·워드 같은 문서 틀이 아니면 True
- tables(b)     : (이름, 칸, 줄 반복자)를 하나씩. 묶음 속 묶음은 한 겹 더 들어간다. 도형(shp) 좌표는 읽지 않는다
- run(...)      : catalog/unpack_private.json 의 자료를 비공개 Release 원본에서 받아 풀고, 자료마다 표(csv.gz)를 out 에 쓴다.
                  전화·메일·사람 이름 칸은 뺀다(culture_api.DROP). 공개 저장소에는 meta.json(표 이름·칸 이름·줄 수)만 남는다(private_move).
                  한 사람의 기록이 줄마다 든 표(회원 번호·대출 이력)는 줄을 남기지 않고 설정의 '집계'대로 센 수만 쓴다(비공개 쪽에도 안 둠).
한 자료·한 표가 깨져도 그것만 적고 끝까지 간다.
사용: python3 collectors/unpack.py run [--only 15111886]
"""
import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402
import research as R  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CONF = os.path.join(ROOT, "catalog", "unpack_private.json")
REPO = "altarry-prog/culture-research"
MAX_MEMBERS = 5000
MAX_BYTES = 3 * 1024 ** 3          # 풀린 크기 합 한도(압축 폭탄 막기)
DOC = ("xl/workbook.xml", "word/document.xml", "ppt/presentation.xml", "mimetype", "[Content_Types].xml")


def member_name(i):
    """옛 윈도우 zip 은 이름이 cp949 인데 표시가 없어 cp437 로 읽힌다."""
    if i.flag_bits & 0x800:
        return i.filename
    try:
        return i.filename.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return i.filename


def _zip(src):
    return zipfile.ZipFile(src if hasattr(src, "read") else io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src)


def is_bundle(src):
    try:
        with _zip(src) as z:
            names = set(z.namelist())
    except (zipfile.BadZipFile, OSError):
        return False
    return bool(names) and not any(d in names for d in DOC)


def _enc(head, hint=""):
    """글자 부호 고르기: 앞부분을 풀어 본다. 끝에서 글자가 잘릴 수 있어 마지막 몇 바이트는 봐준다."""
    hint = re.sub(r"[^A-Za-z0-9]", "", hint or "").lower()
    order = (["utf-8-sig"] if hint in ("utf8", "65001") else ["cp949"] if hint in ("949", "cp949", "euckr", "ansi949") else []) + ["utf-8-sig", "cp949"]
    for e in order:
        for cut in range(0, 4):
            try:
                head[:len(head) - cut].decode(e)
                return e
            except UnicodeDecodeError:
                continue
    return "cp949"


def read_dbf(f, hint=""):
    """dbf(속성표) → (칸, 줄 반복자). 지운 줄(*)은 뺀다."""
    head = f.read(32)
    if len(head) < 32:
        raise ValueError("dbf 머리가 짧음")
    n, hlen, rlen = struct.unpack("<IHH", head[4:12])
    desc = f.read(hlen - 32)
    fields, pos = [], 0
    while pos + 32 <= len(desc) and desc[pos] != 0x0D:
        d = desc[pos:pos + 32]
        fields.append((d[:11].split(b"\0")[0], d[16]))
        pos += 32
    if not fields or rlen < 2:
        raise ValueError("dbf 칸 없음")
    first = f.read(rlen * 200)
    enc = _enc_rows(first, rlen, fields, hint)
    cols, seen = [], {}
    for raw, _ in fields:
        c = raw.decode(enc.replace("-sig", ""), "replace").strip() or "칸"
        seen[c] = seen.get(c, 0) + 1
        cols.append(c if seen[c] == 1 else f"{c}_{seen[c]}")

    def rows():
        buf, left = first, n
        while left > 0:
            while len(buf) >= rlen and left > 0:
                rec, buf = buf[:rlen], buf[rlen:]
                left -= 1
                if rec[:1] == b"*":
                    continue
                out, p = [], 1
                for _, w in fields:
                    v = rec[p:p + w].decode(enc.replace("-sig", ""), "ignore").strip(" \0")
                    out.append("" if v and not v.strip("*") else v)   # 별표만 있는 칸은 값 없음(dbf 의 빈 숫자 표시)
                    p += w
                yield out
            more = f.read(rlen * 2000) if left > 0 else b""
            if not more:
                break
            buf += more
    return cols, rows()


def _enc_rows(first, rlen, fields, hint):
    """칸마다 따로 풀어 본다(칸 폭에 맞춰 글자가 잘리는 일이 많아 이어 붙여 보면 틀리기 쉽다)."""
    want = _enc(b"", hint)
    score = {}
    for e in ("utf-8", "cp949"):
        bad = 0
        for s in range(0, len(first) - rlen + 1, rlen):
            p = s + 1
            for _, w in fields:
                v = first[p:p + w].rstrip(b" \0")
                p += w
                try:
                    v.decode(e)
                except UnicodeDecodeError as x:
                    bad += 0 if x.start >= len(v) - 3 else 1
        for raw, _ in fields:
            try:
                raw.decode(e)
            except UnicodeDecodeError as x:
                bad += 0 if x.start >= len(raw) - 3 else 1
        score[e] = bad
    if score["utf-8"] == score["cp949"]:
        return want
    return min(score, key=score.get)


def read_text(f):
    head = f.read(65536)
    enc = _enc(head)
    f.seek(0)
    t = io.TextIOWrapper(f, encoding=enc, errors="replace", newline="")
    line = t.readline()
    delim = max(",\t|;", key=line.count) if any(line.count(d) for d in ",\t|;") else ","
    t.seek(0)
    it = csv.reader(t, delimiter=delim)
    cols = [c.strip().lstrip("\ufeff") or f"칸{j + 1}" for j, c in enumerate(next(it, []))]
    return cols, (r for r in it if any(c.strip() for c in r))


def tables(src, depth=1, prefix="", budget=None, errors=None):
    """묶음 속 표를 (이름, 칸, 줄 반복자)로 하나씩. 반복자는 다음 표로 넘어가기 전에 다 읽어야 한다."""
    budget = budget if budget is not None else [MAX_BYTES]
    errors = errors if errors is not None else []
    with _zip(src) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_MEMBERS:
            raise ValueError(f"파일이 너무 많음({len(infos)})")
        names = {member_name(i): i for i in infos}
        for name, i in names.items():
            base, ext = os.path.splitext(os.path.basename(name))
            ext = ext.lower()
            if ext not in (".csv", ".txt", ".dbf", ".xlsx", ".zip"):
                continue
            budget[0] -= i.file_size
            if budget[0] < 0:
                raise ValueError("풀린 크기 한도 넘음")
            full = prefix + base
            try:
                if ext == ".zip":
                    if depth > 0:
                        yield from tables(z.read(i), depth - 1, prefix, budget, errors)
                    else:
                        errors.append(f"{full}: 묶음이 너무 깊어 안 엶")
                    continue
                with z.open(i) as f:
                    if ext == ".dbf":
                        cpg = names.get(os.path.splitext(name)[0] + ".cpg")
                        cols, rows = read_dbf(f, z.read(cpg).decode("ascii", "ignore") if cpg else "")
                    elif ext == ".xlsx":
                        t = R.read_xlsx(f.read())
                        cols, rows = ([c.strip() or f"칸{j + 1}" for j, c in enumerate(t[0])], iter(t[1:])) if t else ([], iter(()))
                    else:
                        cols, rows = read_text(f)
                    yield full, cols, rows
            except (ValueError, OSError, zipfile.BadZipFile, struct.error, RuntimeError, NotImplementedError, KeyError, csv.Error) as e:
                if budget[0] < 0:
                    raise
                errors.append(f"{full}{ext}: {str(e)[:100]}")


def drop_cols(cols):
    """빼야 하는 칸(전화·메일·사람 이름 등) 번호. 규칙은 다른 수집기와 같은 culture_api.clean_row."""
    probe = ca.clean_row({c: "가" for c in cols})
    return [j for j, c in enumerate(cols) if c not in probe]


PERSON_ROW = re.compile(r"^(아이디|회원.*|이용자.*|대출자.*|user_?id|member.*|mbr.*)$", re.I)


def quick_scrub(v):
    return v if len(v) < 9 and "@" not in v else ca.scrub(v)   # 짧은 값은 전화·메일일 수 없다(수백만 칸이라 빠르게)


def bucket(how, v):
    if how == "달":
        return v[:7]
    if how == "10살":
        return f"{int(v) // 10 * 10}대" if v.isdigit() and int(v) < 110 else "모름"
    return v


def summarize(cols, rows, conf):
    """사람마다의 줄 → 설정한 칸으로 묶어 센 수. (칸, [줄], 원본 줄 수). 센 수 말고는 아무것도 남기지 않는다."""
    want = conf["칸"]                  # {칸 이름: "그대로"|"달"|"10살"}
    miss = [c for c in want if c not in cols]
    if miss:
        raise ValueError(f"집계할 칸 없음: {miss}")
    at, cnt, n = [(cols.index(c), h) for c, h in want.items()], {}, 0
    for r in rows:
        n += 1
        k = tuple(bucket(h, r[j].strip()) if j < len(r) else "" for j, h in at)
        cnt[k] = cnt.get(k, 0) + 1
    return list(want) + ["건수"], [list(k) + [v] for k, v in sorted(cnt.items())], n


def write_tables(src, folder, scrub=quick_scrub, agg=None):
    """묶음 하나 → folder/<표 이름>.csv.gz. [{표, 칸, 줄, 뺀 칸}], 오류 목록."""
    os.makedirs(folder, exist_ok=True)
    out, errors, used = [], [], set()
    for name, cols, rows in tables(src, errors=errors):
        safe = re.sub(r"[^\w가-힣.-]+", "_", name).strip("_") or "표"
        k = 2
        while safe in used:
            safe, k = f"{re.sub(r'_[0-9]+$', '', safe)}_{k}", k + 1
        used.add(safe)
        gone = set(drop_cols(cols))
        keep = [j for j in range(len(cols)) if j not in gone]
        path, n, extra = os.path.join(folder, safe + ".csv.gz"), 0, {}
        try:
            if agg and all(c in cols for c in agg["칸"]):
                cols, rows, was = summarize(cols, rows, agg)
                gone, keep, extra = set(), list(range(len(cols))), {"집계": f"원본 {was}줄을 센 수만 남김"}
            elif any(PERSON_ROW.match(c) for c in cols):      # 설정에 집계가 없으면 아예 안 쓴다
                errors.append(f"{name}: 사람마다의 기록으로 보여 쓰지 않음(집계 설정 필요)")
                continue
            with gzip.open(path, "wt", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow([cols[j] for j in keep])
                for r in rows:
                    w.writerow([scrub(str(r[j])) if j < len(r) else "" for j in keep])
                    n += 1
        except (ValueError, OSError, zipfile.BadZipFile, csv.Error, EOFError) as e:
            errors.append(f"{name}: {n}줄 뒤 {str(e)[:80]}")
        out.append({"표": safe, "줄": n, "칸": [cols[j] for j in keep], "뺀 칸": [cols[j] for j in sorted(gone)], **extra})
    return out, errors


def gh_get(tag, name, dest, repo=REPO):
    subprocess.run(["gh", "release", "download", tag, "-R", repo, "-p", name, "-D", dest, "--clobber"], check=True, capture_output=True, timeout=900)
    return os.path.join(dest, name)


def run(conf=CONF, root=ROOT, get=gh_get, today=None, only=None, log=print, tries=3):
    today = (today or dt.date.today()).isoformat()
    c = json.load(open(conf, encoding="utf-8"))
    for g in c["묶음"]:
        out = os.path.join(root, g["폴더"])
        os.makedirs(out, exist_ok=True)
        done, errs = [], []
        for it in g["자료"]:
            if only and it["pk"] != only:
                continue
            row = {"pk": it["pk"], "자료": it["자료"], "원천": f"https://www.data.go.kr/data/{it['pk']}/fileData.do", "표": [], "줄": 0, "상태": "실패"}
            try:
                with tempfile.TemporaryDirectory() as t:
                    for i in range(tries):
                        try:
                            p = get(it["Release"], it["파일"], t)
                            break
                        except (OSError, subprocess.SubprocessError):
                            if i == tries - 1:
                                raise
                    if not is_bundle(p):
                        raise ValueError("압축 묶음이 아님")
                    row["표"], bad = write_tables(p, os.path.join(out, it["pk"]), agg=it.get("집계"))
                row["줄"] = sum(x["줄"] for x in row["표"])
                row["상태"] = "성공" if row["표"] and not bad else "일부" if row["표"] else "실패"
                errs += [f"{it['pk']} {b}" for b in bad]
            except Exception as e:  # noqa: BLE001  한 자료 실패로 멈추지 않음
                errs.append(f"{it['pk']}: {type(e).__name__} {str(e)[:120]}")
            done.append(row)
            log(f"{row['상태']} {it['pk']} 표 {len(row['표'])} 줄 {row['줄']}")
        ok = sum(r["상태"] == "성공" for r in done)
        meta = {"자료": g["이름"], "원천": "공공데이터포털 파일데이터(자료마다 주소는 '자료 목록')", "수집일": today, "기준일": g.get("기준일", "자료마다 다름"),
                "이용조건": g.get("이용조건", "미확인"), "상태": "성공" if done and ok == len(done) else "일부" if any(r["표"] for r in done) else "실패",
                "건수": sum(r["줄"] for r in done), "자료 목록": done, "오류": errs[:50],
                "만든 방법": "이미 받아 둔 원본(비공개 Release)의 압축을 풀어 표로 바꿈. 도형(shp) 좌표는 안 읽음. 전화·메일·사람 이름 칸은 뺌"}
        with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        log(json.dumps({k: meta[k] for k in ("자료", "상태", "건수", "오류")}, ensure_ascii=False))
    return True


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--only")
    a = ap.parse_args()
    run(only=a.only)
