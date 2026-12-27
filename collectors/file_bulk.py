"""문화 분야 파일데이터 일괄 수집(file-bulk).

공공데이터포털 목록개방현황(15062804)의 파일데이터(목록유형 FILE) 가운데 문화 분야를 골라,
화면의 다운로드 순서(키 없음, research.fetch_file)로 받아 분야 저장소(예: altarry-prog/culture-files)에 쌓는다.

- 고르기: 목록명·키워드·분류체계에 문화 낱말(research.CULTURE)이 있고, 빼는 낱말(DROP)이 없는 것. 정책연구용역 목록은 research 가 따로 맡으므로 뺀다.
- 묶음·여러 시트(2026-12-23): zip 으로 묶인 csv·shp·엑셀과 시트가 여럿인 엑셀은 collectors/open_tables.py 로 모두 푼다. 가장 큰 표가 latest.csv.gz, 칸이 다른 표는 표/, 목록은 meta '표 목록'.
         전에 0줄·첫 시트만 남은 것은 비공개 Release 원본으로 다시 푼다(reopen, 다시 받지 않음). 푼 자료는 meta '묶음 풀기' 로 표시해 원본이 바뀔 때까지 다시 하지 않는다.
- 받기 : CSV·XLSX 는 정리본(latest.csv.gz, 전화·대표자 칸 빼고, 좌표는 catalog/coord_public.json 의 공공시설 줄만), 시군구 개수(by_sigungu.csv), meta.json.
         2026-12-26: 표인지는 목록의 확장자가 아니라 속을 보고 정한다. 확장자가 shp·zip·xls·hwpx 로 적힌 표 90여 종이 원본만 남아 있었다. 전에 남은 것은 reopen 이 한 번씩 본다.
         속에 표가 없는 것(PDF·HWP·사진·3D 등)은 원본만 Release 묶음에 넣고 meta.json 만 둔다.
- 개인정보(2026-12-23 사용자 결정): 사람마다 한 줄인 자료는 정리본을 공개하지 않고, 사람을 가리키는 칸은 뺀다(collectors/personal.py, catalog/personal_private.json).
         규칙이 바뀌면 이미 올라간 정리본도 실행할 때마다 맞춘다(personal_sweep). 온전한 원본은 늘 비공개 Release 에 있다.
- 이어받기: <out>/_state.csv 에 (pk, 원천 수정일, 지문) 을 적어, 원천이 그대로면 다시 받지 않는다. 한 번에 --max 건, --minutes 분까지.
- 원본 파일은 <raw> 폴더에 모아 두고 워크플로가 Release 첨부로 올린다(저장소 크기에 안 들어감).
"""
import argparse
import csv
import datetime
import gzip
import shutil
import signal
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile

sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac  # noqa: E402
import culture_api as ca  # noqa: E402
import open_tables as O  # noqa: E402
import personal  # noqa: E402
import research as R  # noqa: E402
import spec_fetch as sf  # noqa: E402

DROP = re.compile(r"주차|가로등|보안등|CCTV|자동차|소방|제설|하수|폐기물|의료|약국|음식점|식품|담배|숙박업|미용|세탁|부동산|"
                  r"교통|버스|택시|어린이보호구역|횡단보도|과속|공무원|직원|인사|급여|채용|계약|입찰|민원|세금|과세|체납|"
                  r"게시판|게시글|댓글|회원|명단|뉴스빅데이터|장례|장사시설|과학")
MEDIA = re.compile(r"\b(jpe?g|png|gif|tiff?|bmp|mp4|avi|mov|wmv|mkv|mp3|wav|obj|fbx|stl|glb|gltf|3ds|max)\b", re.I)
CLASS2 = re.compile(r"^\s*문화(체육)?관광")
LICENSE = re.compile(r"이용허락범위(?:</[^>]+>|<[^>]+>|\s)*([^<]{2,60})")


def pick(rows):
    out = []
    for r in rows:
        if ac.g(r, "목록유형").upper() != "FILE":
            continue
        name = ac.g(r, "목록명")
        head = " ".join((name, ac.g(r, "키워드"), ac.g(r, "분류체계")))
        if R.NAME.search(name) or DROP.search(name):
            continue
        axes = R.culture_axes(name)          # 1순위: 목록명에 문화 낱말
        tier = 1
        if not axes:                         # 2순위(2026-11-30 총조사): 분류체계가 문화관광인 것. 빼는 낱말은 그대로 적용
            if not CLASS2.search(ac.g(r, "분류체계")):
                continue
            tier = 2
            if MEDIA.search(ac.g(r, "데이터 확장자")):   # 2순위에서 사진·영상·3D 모델은 뺌(정책 근거가 아니고 용량만 큼)
                continue
        try:
            used = int(float(ac.g(r, "다운로드_활용신청건수") or 0))
        except ValueError:
            used = 0
        out.append({"pk": (re.search(r"/data/(\d+)/", ac.g(r, "목록 URL")) or [None, ""])[1], "목록명": name, "기관": ac.g(r, "기관명"),
                    "분류체계": ac.g(r, "분류체계"), "분야": " / ".join(axes) or "문화관광(분류)", "확장자": ac.g(r, "데이터 확장자").lower(),
                    "수정일": ac.g(r, "목록 수정일"), "내려받기수": used, "원천": ac.g(r, "목록 URL"), "순위": tier})
    def near(x):   # 2026-11-30: 부천 문화 브리핑에 먼저 쓰려고 부천 → 경기 → 전국 순서로 받는다(순위·내려받기 순서는 그 안에서 그대로)
        t = x["기관"] + " " + x["목록명"]   # 2026-12-01: 전국 단위 정책 핵심 자료(문화누리카드 실적 등)는 부천 다음으로
        return 0 if "부천" in t else (0.5 if POLICY_FIRST.search(t) else (1 if ("경기" in t or "경기도" in x["기관"]) else 2))
    out.sort(key=lambda x: (near(x), x["순위"], -x["내려받기수"]))
    return [x for x in out if x["pk"]]


def turn(c, state):
    """받는 차례(작을수록 먼저). 같은 값끼리는 pick 이 세운 순서(부천 → 정책 핵심 → 경기 → 전국)를 지킨다."""
    if c["pk"] not in state:
        return -1 if c.get("손 목록") else 0   # 2026-12-26: 손으로 고른 자료가 한 번도 안 본 수천 종 맨 뒤에 붙어 하루가 지나도 안 받아졌다
    t = c["기관"] + " " + c["목록명"]
    return 1 if "부천" in t or POLICY_FIRST.search(t) else 2 if re.search(r"도서관|독서", t + c["분야"]) else 3


EXTRA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "file_extra.json")


def add_extra(cand, path=EXTRA):
    """2026-12-14: 목록개방현황에 아직 없는 자료를 손으로 적은 목록에서 더한다(이미 있으면 그대로)."""
    try:
        extra = json.load(open(path, encoding="utf-8")).get("목록", [])
    except (OSError, ValueError):
        return cand
    have = {c["pk"]: c for c in cand}
    for e in extra:
        if e.get("pk") in have:
            have[e["pk"]]["손 목록"] = True
        if e.get("pk") and e["pk"] not in have:
            cand.append({"pk": e["pk"], "목록명": e.get("목록명", ""), "기관": e.get("기관", ""), "분류체계": e.get("분류체계", ""),
                         "분야": "문화예술", "확장자": e.get("확장자", "csv"), "수정일": e.get("수정일", ""), "내려받기수": 0,
                         "원천": e.get("원천") or f"https://www.data.go.kr/data/{e['pk']}/fileData.do", "순위": 1, "손 목록": True})
    return cand


POLICY_FIRST = re.compile(r"문화누리카드 발급실적|사용통계|문화예술위원회_공모사업|지역문화|문화기반시설|도서관 통계|독서")


def load_state(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return {r["pk"]: r for r in csv.DictReader(f)}


def save_csv(path, rows, fields):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def table_rows(b):
    t = R.read_csv(b)
    if not t:
        return [], []
    h = 0
    for i, r in enumerate(t[:5]):           # 제목 줄: 빈 칸이 가장 적은 앞줄
        if sum(1 for c in r if c.strip()) >= max(2, len(r) // 2):
            h = i
            break
    cols = [c.strip() or f"칸{j+1}" for j, c in enumerate(t[h])]
    rows = [dict(zip(cols, r)) for r in t[h + 1:] if any(c.strip() for c in r)]
    return cols, rows


RETRY_DAYS = 7
DECODED = "2026-12-26"   # 글자 읽는 법을 고친 날(research.decode). 이날보다 먼저 받아 칸 이름이 깨진 자료는 한 번 다시 받는다
CUT = re.compile(r"closed connection|timed out|UNEXPECTED_EOF|reset by peer|IncompleteRead", re.I)   # 원천이 잠깐 끊은 것은 하루 뒤 다시(2026-12-23: 새 자료 18종 중 6종이 이래서 한 주를 기다렸다)
BIG = int(os.environ.get("FILE_BULK_BIG_MB", "20")) * 1024 * 1024   # 이보다 큰 정리본은 본문에 두지 않고 Release 로만(2026-11-30 사용자 결정)


# 2026-12-07 H27: 공공누리 3·4유형(변경금지)·이용조건 미확인 자료는 정리본(칸 빼기·형식 바꾸기)과 시군구 집계를 공개 저장소에 두지 않는다.
# 원천에서 받은 원본은 바꾸지 않은 그대로 Release 에만 둔다. 0유형(자유이용)·1·2유형·'제한 없음'은 지금처럼.
NO_DERIV = re.compile(r"제\s*[34]\s*유형|변경\s*금지")
NO_DERIV_NOTE = "이용조건이 변경금지(공공누리 3·4유형)이거나 확인되지 않아 정리본·시군구 집계를 공개하지 않음. 원본은 받은 그대로 Release 에만 둠"


REFETCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "file_refetch.txt")


def load_refetch(path=REFETCH):
    """다시 받을 목록: 첫 줄 '# 날짜 …', 다음 줄부터 목록 번호. 그 날짜보다 먼저 받은 자료만 다시 받는다(원본이 Release 에 없는 것 등)."""
    try:
        lines = [x.strip() for x in open(path, encoding="utf-8") if x.strip()]
    except OSError:
        return "", []
    day = re.search(r"\d{4}-\d{2}-\d{2}", lines[0]).group(0) if lines and lines[0].startswith("#") else ""
    return day, [x for x in lines if not x.startswith("#")]


def no_derivative(lic):
    lic = (lic or "").strip()
    return not lic or lic == "미확인" or bool(NO_DERIV.search(lic))


def drop_extra(d):
    """latest.csv.gz 말고 따로 둔 표(표/)를 지운다. 지웠으면 ['표']."""
    p = os.path.join(d, O.SUB)
    if not os.path.isdir(p):
        return []
    shutil.rmtree(p)
    return [O.SUB]


def purge_derivatives(d):
    """이미 공개된 정리본이 이용조건상 안 되는 자료면 latest.csv.gz·by_sigungu.csv 를 지우고 meta.json 에 이유를 적는다."""
    mp = os.path.join(d, "meta.json")
    if not os.path.exists(mp):
        return False
    meta = json.load(open(mp, encoding="utf-8"))
    if not no_derivative(meta.get("이용조건")):
        return False
    gone = [x for x in ("latest.csv.gz", "by_sigungu.csv") if os.path.exists(os.path.join(d, x))]
    for x in gone:
        os.remove(os.path.join(d, x))
    gone += drop_extra(d)
    if gone or meta.get("정리본") != "공개 안 함":
        meta.update({"정리본": "공개 안 함", "정리본 안 둔 이유": NO_DERIV_NOTE})
        for k in ("남긴 칸", "뺀 칸", "정리본 크기", "정리본 sha256", "표 목록"):
            meta.pop(k, None)
        with open(mp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
    return bool(gone)


def write_clean(d, keep, rows, name="latest.csv.gz"):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=keep, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    with gzip.open(os.path.join(d, name), "wt", encoding="utf-8-sig", newline="") as f:
        f.write(buf.getvalue())


def personal_sweep(d, pk, today, rules_path=None):
    """이미 공개된 정리본을 지금의 개인정보 규칙에 맞춘다(2026-12-23). 바꾼 것이 있으면 True.
    칸 이름만으로 볼 것이 없으면 표를 열지 않는다. 원본이 비공개 Release 에 있다고 적힌 자료만 고친다."""
    mp, lp = os.path.join(d, "meta.json"), os.path.join(d, "latest.csv.gz")
    if not (os.path.exists(mp) and os.path.exists(lp)):
        return False
    meta = json.load(open(mp, encoding="utf-8"))
    cols = meta.get("남긴 칸") or []
    if not str(meta.get("원본", "")).startswith("Release 첨부"):
        return False
    extra = [x for x in meta.get("표 목록") or [] if x.get("파일") and x["파일"] != "latest.csv.gz" and os.path.exists(os.path.join(d, x["파일"]))]
    tables = [("latest.csv.gz", cols, meta)] + [(x["파일"], x.get("칸") or [], x) for x in extra]
    why = next((w for w in (personal.whole_reason("file_bulk", pk, c, rules_path) for _, c, _ in tables) if w), "")
    if why:
        os.remove(lp)
        drop_extra(d)
        personal.private_meta(meta, why)
    else:
        done = 0
        for name, has, row in tables:
            if not personal.worth_reading("file_bulk", pk, has, rules_path):
                continue
            csv.field_size_limit(10 ** 9)
            with gzip.open(os.path.join(d, name), "rt", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            new, gone, _ = personal.apply("file_bulk", pk, rows, rules_path)
            if new == rows:
                continue
            keep = [c for c in has if c not in gone]
            write_clean(d, keep, new, name)
            drop = list(dict.fromkeys((row.get("뺀 칸") or []) + gone))
            if row is meta:
                meta.update({"남긴 칸": keep, "뺀 칸": drop})
                for x in meta.get("표 목록") or []:
                    if x.get("파일") == name:
                        x.update({"칸": keep, "뺀 칸": drop})
            else:
                row.update({"칸": keep, "뺀 칸": drop})
            done += 1
        if not done:
            return False
    meta["개인정보 정리한 날"] = today
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return True


RESCRUB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "file_rescrub.txt")


def rescrub(d, today):
    """이미 공개된 표의 글 속 연락처를 지금 규칙(culture_api.scrub)으로 다시 지운다(2026-12-28). 줄 수와 칸은 그대로다. 표를 고쳤으면 True, 이 판으로 이미 봤으면 열지 않는다."""
    mp = os.path.join(d, "meta.json")
    if not os.path.exists(mp):
        return False
    with open(mp, encoding="utf-8") as f:
        meta = json.load(f)
    if str(meta.get("글 속 연락처 판") or "") >= ca.SCRUB_VER:
        return False
    names = ["latest.csv.gz"] + [x["파일"] for x in meta.get("표 목록") or [] if x.get("파일") and x["파일"] != "latest.csv.gz"]
    csv.field_size_limit(10 ** 9)
    changed = False
    for name in names:
        p = os.path.join(d, name)
        if not os.path.exists(p):
            continue
        with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))   # 칸 이름이 겹친 표도 그대로 두려고 이름으로 읽지 않는다
        new = rows[:1] + [[ca.scrub(v) for v in r] for r in rows[1:]]
        if new != rows:
            with gzip.open(p, "wt", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(new)
            changed = True
    meta["글 속 연락처 판"] = ca.SCRUB_VER
    if changed:
        meta["개인정보 정리한 날"] = today
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return changed


def offload(d, pk, raw_dir, today, log=print):
    """정리본(latest.csv.gz 와 표/ 의 표)이 BIG 보다 크면 raw 로 옮겨(워크플로가 Release 에 올림) 본문에서 빼고 meta.json 에 위치를 적는다."""
    big = [n for n in ["latest.csv.gz"] + ([f"{O.SUB}/{x}" for x in sorted(os.listdir(os.path.join(d, O.SUB)))] if os.path.isdir(os.path.join(d, O.SUB)) else [])
           if os.path.exists(os.path.join(d, n)) and os.path.getsize(os.path.join(d, n)) > BIG]
    if not big:
        return False
    mp = os.path.join(d, "meta.json")
    meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    for n in big:
        size = os.path.getsize(os.path.join(d, n))
        name = f"{pk}-latest.csv.gz" if n == "latest.csv.gz" else f"{pk}-table{os.path.basename(n)[:2]}.csv.gz"   # Release 첨부 이름은 영문·숫자만
        to = os.path.join(raw_dir, name)
        shutil.move(os.path.join(d, n), to)
        at = {"정리본": f"Release files-{today} 첨부 {name} (본문에 두지 않음: {BIG // 1048576}MB 넘음)", "정리본 크기": size,
              "정리본 sha256": hashlib.sha256(open(to, "rb").read()).hexdigest()}
        if n == "latest.csv.gz":
            meta.update(at)
        for x in meta.get("표 목록") or []:
            if x.get("파일") == n:
                x.update({"파일": "", "정리본": at["정리본"]})
        log(f"큰 정리본 Release 로: {pk} {n[:20]} {size // 1048576}MB")
    if os.path.isdir(os.path.join(d, O.SUB)) and not os.listdir(os.path.join(d, O.SUB)):
        os.rmdir(os.path.join(d, O.SUB))
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return True


KEPT = "다시 받기 실패: "
OLD = "새 판 못 받음, 앞 판("      # 뒤에 '<앞 판 기준일>) 유지: <까닭>'
STALLED = re.compile(r"timed out|timeout|Connection refused|unreachable", re.I)
DROPPED = re.compile(r"closed connection|UNEXPECTED_EOF|reset by peer|IncompleteRead", re.I)   # 시간 초과는 뺌: 90초씩 두 번 기다리면 STALL_STOP 이 늦어진다


def once_more(fn, wait):
    """포털이 바로 끊은 요청은 잠깐 쉬고 그 자리에서 한 번 더 한다(2026-12-27: 200건 가운데 35~60건이 끊겨 새 판을 못 받고 앞 판으로 남은 것이 하루에 562 → 1,029종)."""
    def go(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:  # noqa: BLE001
            if not DROPPED.search(str(e)):
                raise
        time.sleep(wait)
        return fn(*a, **k)
    return go


STALL_STOP = 5   # 이만큼 잇달아 포털에 닿지도 못하면 그 실행은 그만둔다


def keep_success(out, st):
    """다시 받기만 실패했고 앞서 받은 같은 판(수정일)이 폴더에 있으면 '성공'으로 둔다(2026-12-08: 원본 다시 받기 실패가 받은 자료 수를 깎았음).
    비고에 남겨 RETRY_DAYS 뒤 다시 한다.
    2026-12-26: 원천에 새 판이 올라와 다시 받다 끊긴 것도 앞 판 표가 폴더에 그대로 있으니 '성공'으로 두고, 비고에 앞 판 기준일을 적는다(12-25 에 157종이 '실패'로 적혀 받은 수에서 빠짐).
    끊긴 것이면 실패와 똑같이 하루 뒤 다시 받는다."""
    if st.get("상태") != "실패":
        return False
    try:
        with open(os.path.join(out, st["pk"], "meta.json"), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return False
    if not str(m.get("상태", "")).startswith("성공"):
        return False
    same = m.get("기준일") == st.get("수정일")
    st.update({"상태": m["상태"], "건수": m.get("건수", ""), "지문": m.get("지문", ""), "이용허락범위": st.get("이용허락범위") or m.get("이용조건", ""),
               "비고": (KEPT if same else f"{OLD}{m.get('기준일') or '미상'}) 유지: ") + str(st.get("비고") or "")})
    return True


def keep_link(prev, st):
    """전에 '외부 링크'(포털에 파일이 없는 바로가기)로 본 자료를 다시 보다 끊긴 것은 '실패'가 아니라 '외부 링크'로 둔다(2026-12-27: 밤새 15종이 실패로 넘어감).
    비고가 OLD 로 시작하므로 하루 뒤 다시 본다."""
    if prev.get("상태") != "외부 링크" or st.get("상태") != "실패" or not (CUT.search(str(st.get("비고") or "")) or STALLED.search(str(st.get("비고") or ""))):
        return False
    st.update({"상태": "외부 링크", "이용허락범위": st.get("이용허락범위") or prev.get("이용허락범위", ""), "비고": f"{OLD}{version_date(prev) or '미상'}) 유지: {st['비고']}"})
    return True


def version_date(st):
    """받아 둔 표의 기준일. 앞 판을 지킨 자료는 원천의 새 수정일이 아니라 앞 판 날짜다."""
    note = str(st.get("비고") or "")
    return note[len(OLD):].split(")")[0] if note.startswith(OLD) else st["수정일"]


def same_file(out, c, st, fp, today):
    """앞서 받은 것과 지문이 같으면 정리본·원본을 다시 만들지 않고 날짜만 고친다(2026-12-24: 같은 원본이 Release 에 겹쳐 쌓이지 않게). 이용조건이 바뀌었으면 처음부터."""
    mp = os.path.join(out, c["pk"], "meta.json")
    try:
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return False
    lic = st["이용허락범위"] or "미확인"
    if not m.get("제공기관"):   # 칸이 빈 목록으로 받았던 것(2026-12-23 밤 한 번)은 원본 확장자도 틀릴 수 있어 다시 만든다
        return False
    if m.get("지문") != fp or not str(m.get("상태", "")).startswith("성공") or not str(m.get("원본", "")).startswith("Release 첨부") or m.get("이용조건") != lic:
        return False
    m.update({"기준일": c["수정일"], "자료": c["목록명"], "제공기관": c["기관"] or m["제공기관"], "마지막 확인": today})
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    st.update({"상태": m["상태"], "건수": m.get("건수", ""), "지문": fp})
    return True


ITEM_SECONDS = int(os.environ.get("FILE_BULK_ITEM_SECONDS", "600"))


class ItemTimeout(BaseException):   # 안쪽의 except Exception(다시 시도)이 삼키지 않게
    pass


class item_limit:
    """자료 하나에 쓸 수 있는 시간(2026-12-07: 큰 파일 하나가 84분 멈춰 2시간 한도에 취소, 그 실행에서 받은 83건을 다 잃음)."""
    def __init__(self, seconds):
        self.seconds = seconds

    def _stop(self, *_):
        raise ItemTimeout(f"{self.seconds}초 넘게 걸려 건너뜀")

    def __enter__(self):
        try:
            self.old = signal.signal(signal.SIGALRM, self._stop)
        except (ValueError, AttributeError):   # 주 스레드가 아니거나 SIGALRM 이 없는 곳
            self.seconds = 0
        if self.seconds:
            signal.alarm(self.seconds)

    def __exit__(self, *_):
        if self.seconds:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, self.old)
        return False


def save_regions(d, title, date, counts):
    save_csv(os.path.join(d, "by_sigungu.csv"),
             [{"시도": a or "(미상)", "시군구": s or "(미상)", "항목": title, "값": v, "기준일": date} for (a, s), v in sorted(counts.items())],
             ["시도", "시군구", "항목", "값", "기준일"])


def open_into(d, pk, src, meta, rules_path=None):
    """묶음·엑셀 원본(src: 경로나 바이트)을 풀어 폴더 d 의 공개 표를 바꾸고 meta 를 고친다. 다 풀린 뒤에만 옛 표를 지운다(중간에 멈춰도 옛 표가 남게)."""
    for k in ("건수", "남긴 칸", "뺀 칸", "좌표 남긴 줄", "표 목록", "비고", "정리본", "정리본 안 둔 이유", "비공개로 옮김", "정리본 크기", "정리본 sha256"):
        meta.pop(k, None)
    lp = os.path.join(d, "latest.csv.gz")
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(d)), prefix="_open-") as new:
        try:
            r = O.build(src, pk, new, rules_path)
            note = ""
        except (ValueError, KeyError, zipfile.BadZipFile) as e:      # 한글·워드 문서거나 깨진 파일: 다시 해도 같다
            r, note = {"까닭": "", "묶은 표": 0, "표 목록": [], "counts": {}}, f"표로 풀지 못함: {str(e)[:80]}"
        for x in [lp, os.path.join(d, "by_sigungu.csv")]:
            if os.path.exists(x):
                os.remove(x)
        drop_extra(d)
        if r["까닭"]:
            meta.update({"건수": r["건수"], "상태": "성공"})
            personal.private_meta(meta, r["까닭"])
            save_regions(d, meta["자료"], meta["기준일"], r["counts"])
        elif not r["묶은 표"]:
            meta.update({"상태": "성공(원본만)", "비고": note or "파일 안에 표가 없음(글·그림·빈 시트)"})
            if r["표 목록"]:
                meta["표 목록"] = r["표 목록"]
        else:
            shutil.move(os.path.join(new, "latest.csv.gz"), lp)
            if os.path.isdir(os.path.join(new, O.SUB)):
                shutil.move(os.path.join(new, O.SUB), os.path.join(d, O.SUB))
            meta.update({"건수": r["건수"], "남긴 칸": r["남긴 칸"], "뺀 칸": r["뺀 칸"], "좌표 남긴 줄": r["좌표 남긴 줄"], "상태": "성공"})
            if len(r["표 목록"]) > 1 or r["표 목록"][0].get("묶은 파일"):
                n, off = r["묶은 표"], sum(1 for x in r["표 목록"] if x.get("까닭"))
                meta["표 목록"] = r["표 목록"]
                meta["비고"] = f"파일 안의 표를 모두 풂: 공개 표 {n}개" + (f", 싣지 않은 것 {off}개(까닭은 '표 목록')" if off else "") + ". 건수·남긴 칸은 latest.csv.gz 의 것"
            save_regions(d, meta["자료"], meta["기준일"], r["counts"])
    meta[O.MARK] = {"판": O.VER, "지문": meta["지문"], "결과": "비공개" if r["까닭"] else f"표 {r['묶은 표']}개"}


NO_TABLE = "파일 안에 표가 없음(사진·3D·음원·문서 등)"
OLD_NOTE = re.compile(r"(xlsx|csv) 형식이라 표로 풀지 않음")   # 2026-12-26 앞에 속을 안 보고 확장자로만 남긴 것


def no_table(meta):
    meta.update({"상태": "성공(원본만)", "비고": NO_TABLE, O.MARK: {"판": O.VER, "지문": meta["지문"], "결과": "표 없음"}})


def tables_inside(src):
    try:
        return O.holds_table(src)
    except zipfile.BadZipFile:                         # 깨진 묶음: open_into 가 까닭을 적는다
        return True


def private_bundles(path=O.U.CONF):
    """비공개 쪽에서 따로 푸는 자료(catalog/unpack_private.json). 공개 쪽에서는 열지 않는다."""
    try:
        with open(path, encoding="utf-8") as f:
            return {x["pk"] for g in json.load(f)["묶음"] for x in g["자료"]}
    except (OSError, ValueError, KeyError):
        return set()


class Remote(io.RawIOBase):
    """Release 첨부를 필요한 곳만 받아 읽는 파일. get(a, b) → a~b 바이트(b 포함)."""
    BLOCK, TAIL = 1 << 20, 66000

    def __init__(self, get, size):
        self.get, self.size, self.pos, self.have = get, size, 0, []

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, how=0):
        self.pos = max(0, off + (0 if how == 0 else self.pos if how == 1 else self.size))
        return self.pos

    def _block(self, at, n):
        for a, b in self.have:
            if a <= at < a + len(b):
                return a, b
        a, end = (max(0, self.size - self.TAIL), self.size) if at >= self.size - self.TAIL else (at, min(self.size, at + max(n, self.BLOCK)))
        b = self.get(a, end - 1)
        if len(b) != end - a:
            raise OSError(f"일부만 받기 실패({len(b)}/{end - a})")
        self.have = self.have[-3:] + [(a, b)]
        return a, b

    def read(self, n=-1):
        n = self.size - self.pos if n is None or n < 0 else min(n, self.size - self.pos)
        out = []
        while n > 0:
            a, b = self._block(self.pos, n)
            x = b[self.pos - a:self.pos - a + n]
            out.append(x)
            self.pos += len(x)
            n -= len(x)
        return b"".join(out)

    def readinto(self, buf):
        x = self.read(len(buf))
        buf[:len(x)] = x
        return len(x)


def why(e):
    """gh 가 낸 까닭. 공개 기록에 남으므로 주소의 물음표 뒤(서명)와 열쇠 꼴은 지운다."""
    s = getattr(e, "stderr", None) or b""
    s = s.decode("utf-8", "replace") if isinstance(s, bytes) else str(s)
    s = re.sub(r"\?\S*", "?…", re.sub(r"(gh[a-z]_|github_pat_|eyJ)\S+", "…", s))
    return " ".join(s.split())[-200:]


ESCAPES = "--allow-escape-sequences"


class Originals:
    """비공개 Release(files-날짜)에 둔 원본 찾기. 목록은 처음 쓸 때 한 번만 받는다."""
    def __init__(self, repo=O.U.REPO):
        self.repo, self.by = repo, None

    def _gh(self, *a, **k):
        """2026-12-27: 새 gh 는 csv 처럼 글로 된 첨부에 화면 제어 글자가 섞이면 내주지 않고 --allow-escape-sequences 를 붙이라고 한다(앞의 셋이 날마다 이래서 막혀 뒤의 원본까지 183개가 기다림).
        파일로만 받고 화면에 찍지 않으므로 붙여서 한 번 더 부른다. 옛 gh 는 이 말을 모르니 그 까닭으로 막혔을 때만 붙인다."""
        run = lambda *more: subprocess.run(["gh", "api", *more, *a], check=True, stderr=subprocess.PIPE, timeout=t, **k)
        t = k.pop("timeout", 300)
        try:
            return run()
        except subprocess.CalledProcessError as e:
            if ESCAPES.encode() not in (e.stderr or b""):
                raise
        if hasattr(k.get("stdout"), "truncate"):   # 앞에 조금 쓴 것이 있으면 지우고 처음부터
            k["stdout"].seek(0)
            k["stdout"].truncate()
        return run(ESCAPES)

    def _load(self):
        by = {}
        tags = self._gh(f"repos/{self.repo}/releases?per_page=100", "--paginate", "--jq", '.[] | select(.tag_name|startswith("files-")) | .id', stdout=subprocess.PIPE).stdout
        for i in tags.decode().split():
            t = self._gh(f"repos/{self.repo}/releases/{i}/assets?per_page=100", "--paginate", "--jq", ".[] | [.updated_at, .id, .size, .name] | @tsv", stdout=subprocess.PIPE).stdout
            for line in t.decode().splitlines():
                at, aid, size, name = line.split("\t")
                by.setdefault(name, []).append((at, aid, int(size)))
        self.by = {k: sorted(v, reverse=True) for k, v in by.items()}

    def __call__(self, name, size, fp, dest):
        """이름·크기·지문이 같은 가장 새 첨부를 dest 에 받는다. 없으면 LookupError."""
        if self.by is None:
            self._load()
        for _, aid, n in self.by.get(name, []):
            if n != size:
                continue
            with open(dest, "wb") as f:
                self._gh("-H", "Accept: application/octet-stream", f"repos/{self.repo}/releases/assets/{aid}", stdout=f, timeout=600)
            if file_print(dest) == fp:
                return dest
        raise LookupError("지문이 같은 원본이 Release 에 없음")

    def remote(self, name, size):
        if self.by is None:
            self._load()
        aid = next((a for _, a, n in self.by.get(name, []) if n == size), None)
        if aid is None:
            raise LookupError("이름·크기가 같은 원본이 Release 에 없음")

        def get(a, b, tries=3):
            for i in range(tries):
                try:
                    return self._gh("-H", "Accept: application/octet-stream", "-H", f"Range: bytes={a}-{b}", f"repos/{self.repo}/releases/assets/{aid}",
                                    stdout=subprocess.PIPE, timeout=90).stdout
                except (subprocess.SubprocessError, OSError):
                    if i == tries - 1:
                        raise
                    time.sleep(3 * (i + 1))
        return Remote(get, size)


def file_print(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for x in iter(lambda: f.read(1 << 20), b""):
            h.update(x)
    return h.hexdigest()[:16]


NOT_GOT = "못 함: "


def reopen_due(out, state, today):
    """다시 풀 자료 [(크기, pk)]: 엑셀로 저장된 원본(묶음 zip 포함)이고 아직 지금 판의 방법으로 안 푼 것과, 확장자만 보고 한 번도 안 연 것. 작은 것부터.
    통째로 비공개인 자료도 0줄로 잘못 적혔으면 줄 수를 바로 세려고 한 번 연다(표는 내지 않는다)."""
    skip, due = private_bundles(), []
    for pk in sorted(state):
        mp = os.path.join(out, pk, "meta.json")
        if pk in skip or not str(state[pk].get("상태", "")).startswith("성공") or not os.path.exists(mp):
            continue
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
        left = m.get("상태") == "성공(원본만)" and OLD_NOTE.match(str(m.get("비고") or "")) and int(m.get("크기") or 0)   # 확장자만 보고 안 연 것
        opened = m.get("상태") == "성공" and str(m.get("원본", "")).endswith(".xlsx") and not ("비공개로 옮김" in m and m.get("건수") != 0)
        if not (left or opened) or no_derivative(m.get("이용조건")):
            continue
        k = m.get(O.MARK) or {}
        if k.get("판") == O.VER and k.get("지문") == m.get("지문"):
            late = str(k.get("결과", "")).startswith(NOT_GOT) and k.get("날", "") <= (datetime.date.fromisoformat(today) - datetime.timedelta(days=RETRY_DAYS)).isoformat()
            if not late:
                continue
        due.append((int(m.get("크기") or 0), pk))
    return sorted(due)


def worth_open(originals, name, meta):
    """원본의 일부만 받아 보고: 표가 들었을 수 있나."""
    remote = getattr(originals, "remote", None)
    if not remote:
        return True
    f = remote(name, int(meta["크기"]))
    if f.read(4)[:2] == b"PK":
        f.seek(0)
        return tables_inside(f)
    f.seek(0)
    return O.maybe_text(f.read(4096))


def reopen(out, raw_dir, state, today, originals, minutes=25, max_n=600, log=print, rules_path=None):
    """0줄·첫 시트만 남은 자료를 비공개 Release 의 원본으로 다시 푼다. 남은 수를 돌려준다(한 건도 못 했으면 0: 이어 달리기가 헛돌지 않게)."""
    due = reopen_due(out, state, today)
    if not due:
        return 0
    log(f"원본을 다시 풀 자료 {len(due)}")
    t0, done, miss = time.time(), 0, 0
    for _, pk in due[:max_n]:
        if time.time() - t0 > minutes * 60:
            log("다시 풀기 시간 다 씀, 나머지는 다음 실행")
            break
        d = os.path.join(out, pk)
        mp = os.path.join(d, "meta.json")
        with open(mp, encoding="utf-8") as f:
            meta = json.load(f)
        old, t1, left = meta.get("건수"), time.time(), meta.get("상태") == "성공(원본만)"
        name = meta["원본"].replace("Release 첨부 ", "")
        try:
            with item_limit(ITEM_SECONDS), tempfile.TemporaryDirectory() as t:
                if left and not worth_open(originals, name, meta):   # 사진·3D 묶음은 끝부분의 파일 목록만 받아 본다(764종 37GB 가운데 표가 든 것은 90여 종)
                    p = None
                else:
                    p = originals(name, meta.get("크기"), meta.get("지문"), os.path.join(t, "원본"))
                miss = 0
                if p is None:
                    no_table(meta)
                elif left or zipfile.is_zipfile(p):
                    open_into(d, pk, p, meta, rules_path)
                else:                                  # 이름만 xlsx 인 csv: 지금 정리본이 맞다
                    meta[O.MARK] = {"판": O.VER, "지문": meta["지문"], "결과": "묶음 아님"}
        except (subprocess.SubprocessError, OSError) as e:       # 망 오류: 표시하지 않고 다음 실행에. 세 번 이어지면 이번은 그만
            log(f"::warning::원본 못 받음 {pk}: {type(e).__name__} {why(e)}")
            miss += 1
            if miss >= 3:
                break
            continue
        except (Exception, ItemTimeout) as e:  # noqa: BLE001 — 한 자료 때문에 멈추지 않는다
            with open(mp, encoding="utf-8") as f:
                meta = json.load(f)
            meta[O.MARK] = {"판": O.VER, "지문": meta.get("지문"), "결과": f"{NOT_GOT}{type(e).__name__}", "날": today}
            log(f"::warning::다시 풀기 실패 {pk}: {type(e).__name__}")
        with open(mp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        offload(d, pk, raw_dir, today, log)
        state[pk].update({"상태": meta["상태"], "건수": str(meta.get("건수", ""))})
        done += 1
        log(f"다시 풂 {pk} {old} → {meta.get('건수', '')} ({meta[O.MARK]['결과']}, {time.time() - t1:.0f}초)")
    return len(due) - done if done else 0


def run(out, raw_dir, key, get=R.http_get, post=R.http_post, rows=None, max_n=200, minutes=60, today=None, log=print, delay=1.0, refetch_path=REFETCH, extra_path=EXTRA,
        originals=None, open_minutes=25, rescrub_path=RESCRUB):
    today = today or datetime.date.today().isoformat()
    get, post = once_more(get, delay * 4), once_more(post, delay * 4)
    live = rows is None
    if live:
        rows, _, _ = ac.fetch_rows(key, log=log)   # 어느 판을 읽었는지 실행 기록에 남긴다
    cand = add_extra(pick(rows), extra_path) if (live or extra_path != EXTRA) else pick(rows)   # 손 목록은 실제 실행에서만(시험은 주어진 목록만)
    os.makedirs(out, exist_ok=True)
    os.makedirs(raw_dir, exist_ok=True)
    sp = os.path.join(out, "_state.csv")
    state = load_state(sp)
    moved = sum(offload(os.path.join(out, x), x, raw_dir, today, log) for x in sorted(os.listdir(out)) if os.path.isdir(os.path.join(out, x)))
    if moved:
        log(f"이미 본문에 있던 큰 정리본 {moved}개를 Release 로 옮김")
    purged = sum(purge_derivatives(os.path.join(out, x)) for x in sorted(os.listdir(out)) if os.path.isdir(os.path.join(out, x)))
    if purged:
        log(f"이용조건(변경금지·미확인) 때문에 공개 정리본을 뺀 자료 {purged}개")
    swept = 0
    for x in sorted(os.listdir(out)):
        try:
            swept += os.path.isdir(os.path.join(out, x)) and personal_sweep(os.path.join(out, x), x, today)
        except Exception as e:  # noqa: BLE001 — 한 자료 때문에 실행 전체가 멈추지 않게(다음 실행에 다시)
            log(f"::warning::개인정보 정리 실패 {x}: {type(e).__name__}")
    if swept:
        log(f"개인정보 규칙에 맞춰 공개 정리본을 고치거나 뺀 자료 {swept}개")
    wiped = 0
    for x in load_refetch(rescrub_path)[1]:
        try:
            wiped += rescrub(os.path.join(out, x), today)
        except Exception as e:  # noqa: BLE001 — 한 자료 때문에 실행 전체가 멈추지 않게
            log(f"::warning::글 속 연락처 다시 지우기 실패 {x}: {type(e).__name__}")
    if wiped:
        log(f"글 속 연락처를 다시 지운 공개 정리본 {wiped}개")
    def leaked(pk):   # 예전 판에서 남긴 칸 중 지금 기준으로 빼야 할 칸(사람 이름 등)이 있으면 다시 받는다
        mp = os.path.join(out, pk, "meta.json")
        if not os.path.exists(mp):
            return False
        meta = json.load(open(mp, encoding="utf-8"))
        keep = meta.get("남긴 칸") or []
        if str(meta.get("수집일") or "") < DECODED and any("\ufffd" in k for k in keep):   # 글자가 깨진 채 저장된 표(원천이 정말 깨진 것은 한 번만 다시)
            return True
        coord = bool(ca.coord_rule("file_bulk", pk))   # 공공시설로 적은 자료는 좌표 칸이 남아도 다시 받지 않는다
        return any(not ca.keep_col(k, coord) for k in keep)
    def retry_due(st):   # 실패는 7일 지나야 다시(2026-11-30: 같은 실패 200건만 계속 다시 해서 수집이 멈췄음)
        try:
            return (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(st.get("수집일", ""))).days >= (1 if CUT.search(str(st.get("비고") or "")) and not str(st.get("비고")).startswith(KEPT) else RETRY_DAYS)
        except ValueError:
            return True
    fresh = [c for c in cand if state.get(c["pk"], {}).get("수정일") != c["수정일"] or leaked(c["pk"])]
    again = [c for c in cand if c not in fresh and (state.get(c["pk"], {}).get("상태") == "실패" or str(state.get(c["pk"], {}).get("비고") or "").startswith((KEPT, OLD))) and retry_due(state[c["pk"]])]
    day, refetch = load_refetch(refetch_path)
    by_pk = {c["pk"]: c for c in cand}
    redo = [by_pk[pk] for pk in refetch if pk in by_pk and by_pk[pk] not in fresh and by_pk[pk] not in again
            and state.get(pk, {}).get("수집일", "") < day]   # 2026-12-07: 원본이 Release 에 없는 자료 다시 받기(3·4유형 먼저)
    forced = {c["pk"] for c in redo} | {c["pk"] for c in fresh if leaked(c["pk"])}   # 원본이나 정리본을 꼭 다시 만들어야 하는 것
    # 2026-12-25: 새 목록 판에서는 수정일만 바뀐 자료가 8천여 종이고 그 셋 중 둘은 열어 보면 같은 파일이었다 → 한 번도 안 본 자료를 앞에, 그다음 부천·정책 핵심, 도서관·독서, 나머지
    fresh.sort(key=lambda c: turn(c, state))
    todo = fresh + redo + again   # 새로 받을 것 먼저, 원본 다시 받기, 실패 다시 하기는 맨 끝
    log(f"문화 파일데이터 {len(cand)} — 이번에 볼 것 {len(todo)} (원본 다시 받기 {len(redo)}, 이미 같은 판 {len(cand) - len(todo)})")
    t0, done, stalled = time.time(), 0, 0
    for c in todo[:max_n]:
        if stalled >= STALL_STOP:   # 2026-12-26: 포털에 안 닿는 실행기에 걸리면 90초씩 37건을 모두 실패로 적으며 55분을 썼다(12번 중 5번). 다음 실행은 다른 실행기라 거의 된다
            log(f"::warning::잇달아 {stalled}건 접속 시간 초과 — 이 실행기에서는 포털에 안 닿음, 나머지는 다음 실행")
            break
        if time.time() - t0 > minutes * 60:
            log("시간 다 씀, 나머지는 다음 실행")
            break
        st = {**c, "상태": "", "건수": "", "지문": "", "비고": "", "수집일": today}
        try:
            with item_limit(ITEM_SECONDS):
                page = get(c["원천"]).decode("utf-8", "replace")
                fields = sf.parse_page(page)["항목"]
                lic = fields.get("이용허락범위", "") or next((x.strip() for x in LICENSE.findall(page) if x.strip() and "이용허락" not in x), "")
                st["이용허락범위"] = re.sub(r"\s+", " ", lic.split('"')[0]).strip()[:60]
                b, how = R.fetch_file(c["원천"], get=get, post=post, raw=page)
                if b is None:
                    # 바로가기 자료는 실패가 아니라 '외부 링크' — 다시 하기 대상에서 빠짐(원천 수정일이 바뀌면 다시 봄)
                    st.update({"상태": "외부 링크" if how == R.EXTERNAL else "실패", "비고": how})
                else:
                    fp = hashlib.sha256(b).hexdigest()[:16]
                    if c["pk"] not in forced and same_file(out, c, st, fp, today):   # 날짜만 바뀌고 속은 같은 파일
                        state[c["pk"]] = st
                        done, stalled = done + 1, 0
                        log(f"그대로     {st['건수']!s:>6}  {c['기관'][:14]} | {c['목록명'][:40]}")
                        time.sleep(delay)
                        continue
                    kind = R.kind_of(b)
                    ext = {"xlsx": "xlsx", "pdf": "pdf", "ole": "xls_or_hwp"}.get(kind, c["확장자"] or "csv")
                    d = os.path.join(out, c["pk"])
                    os.makedirs(d, exist_ok=True)
                    with open(os.path.join(raw_dir, f"{c['pk']}.{ext}"), "wb") as f:
                        f.write(b)
                    meta = {"자료": c["목록명"], "제공기관": c["기관"], "원천 목록 번호": c["pk"], "원천": c["원천"], "받은 주소": how.split("&dataNm=")[0],
                            "수집일": today, "기준일": c["수정일"], "이용조건": st["이용허락범위"] or "미확인", "분야": c["분야"], "원본": f"Release 첨부 {c['pk']}.{ext}",
                            "크기": len(b), "지문": fp}
                    drop_extra(d)
                    if no_derivative(meta["이용조건"]):
                        meta.update({"상태": "성공(원본만)", "정리본": "공개 안 함", "정리본 안 둔 이유": NO_DERIV_NOTE})
                    elif kind == "xlsx" and c["pk"] in private_bundles():
                        meta.update({"상태": "성공(원본만)", "비고": "비공개 쪽에서 표로 풂(catalog/unpack_private.json)"})
                    elif (kind == "xlsx" and (c["확장자"] in ("csv", "xlsx", "") or tables_inside(b))) or (kind == "csv" and c["확장자"] not in ("csv", "xlsx", "") and O.maybe_text(b[:4096])):
                        open_into(d, c["pk"], b, meta)
                        st["건수"] = meta.get("건수", "")
                    elif kind == "csv" and c["확장자"] in ("csv", "xlsx", ""):
                        cols, data = table_rows(b)
                        clean, n_coord = ca.clean_rows(data, ca.coord_rule("file_bulk", c["pk"]))   # 공공시설 줄만 좌표(2026-12-15)
                        clean, _, why = personal.apply("file_bulk", c["pk"], clean)   # 개인정보(2026-12-23)
                        seen = {k for r in clean for k in r}
                        keep = [x for x in cols if x in seen]
                        if why:
                            if os.path.exists(os.path.join(d, "latest.csv.gz")):
                                os.remove(os.path.join(d, "latest.csv.gz"))
                        else:
                            write_clean(d, keep, clean)
                        counts = {}
                        for r in data:
                            k = ca.region_of(r)
                            counts[k] = counts.get(k, 0) + 1
                        save_regions(d, c["목록명"], c["수정일"], counts)
                        meta.update({"건수": len(data), "남긴 칸": keep, "뺀 칸": [x for x in cols if x not in keep], "좌표 남긴 줄": n_coord, "상태": "성공"})
                        if why:
                            personal.private_meta(meta, why)
                        st["건수"] = len(data)
                    else:
                        no_table(meta)
                    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
                        json.dump(meta, f, ensure_ascii=False, indent=1)
                    offload(d, c["pk"], raw_dir, today, log)
                    st.update({"상태": meta["상태"], "지문": fp})
        except (Exception, ItemTimeout) as e:  # noqa: BLE001
            st.update({"상태": "실패", "비고": ca.redact(str(e), key)[:120] if key else str(e)[:120]})
        stalled = stalled + 1 if st["상태"] == "실패" and STALLED.search(st["비고"]) else 0
        keep_link(state.get(c["pk"], {}), st)
        state[c["pk"]] = st
        done += 1
        log(f"{st['상태']:<8} {st['건수']!s:>6}  {c['기관'][:14]} | {c['목록명'][:40]}")
        time.sleep(delay)
    kept = sum(keep_success(out, r) for r in state.values())
    if kept:
        log(f"다시 받기는 실패했지만 앞서 받은 판이 있어 성공으로 둔 자료 {kept}개")
    left = 0
    if originals:
        try:
            left = reopen(out, raw_dir, state, today, originals, open_minutes, log=log)
        except Exception as e:  # noqa: BLE001 — 다시 풀기가 막혀도 받은 것은 저장한다
            log(f"::warning::원본 다시 풀기 멈춤: {type(e).__name__}")
    fields = ["pk", "목록명", "기관", "분야", "분류체계", "확장자", "수정일", "내려받기수", "이용허락범위", "상태", "건수", "지문", "비고", "수집일", "원천"]
    save_csv(sp, sorted(state.values(), key=lambda r: r["pk"]), fields)
    ok = [r for r in state.values() if r["상태"].startswith("성공")]
    summary = {"저장소": "문화 파일데이터", "갱신": today, "후보": len(cand), "받은 자료": len(ok), "실패": sum(r["상태"] == "실패" for r in state.values()), "외부 링크": sum(r["상태"] == "외부 링크" for r in state.values()),
               "남은 것": max(0, len(todo) - done) + left, "이번에 본 것": done,
               "분야별": {a: sum(1 for r in ok if a in r["분야"]) for a, _ in R.CULTURE},
               "자료": [{"폴더": r["pk"], "자료": r["목록명"], "기관": r["기관"], "분야": r["분야"], "건수": r["건수"], "이용조건": r.get("이용허락범위", ""), "기준일": version_date(r)} for r in sorted(ok, key=lambda r: r["pk"])]}
    with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    log(json.dumps({k: summary[k] for k in ("후보", "받은 자료", "실패", "남은 것")}, ensure_ascii=False))
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--max", type=int, default=200)
    ap.add_argument("--minutes", type=int, default=60)
    ap.add_argument("--open-minutes", type=int, default=0, help="비공개 Release 원본으로 묶음·여러 시트를 다시 푸는 데 쓸 시간(0 이면 안 함, gh 와 GH_TOKEN 필요)")
    a = ap.parse_args()
    key = os.environ.get("DATA_GO_KR_KEY", "")
    if not key:
        sys.exit("DATA_GO_KR_KEY 환경변수가 없습니다")
    run(a.out, a.raw, key, max_n=a.max, minutes=a.minutes, originals=Originals() if a.open_minutes else None, open_minutes=a.open_minutes)


if __name__ == "__main__":
    main()
