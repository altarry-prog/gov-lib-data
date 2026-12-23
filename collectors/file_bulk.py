"""문화 분야 파일데이터 일괄 수집(file-bulk).

공공데이터포털 목록개방현황(15062804)의 파일데이터(목록유형 FILE) 가운데 문화 분야를 골라,
화면의 다운로드 순서(키 없음, research.fetch_file)로 받아 분야 저장소(예: altarry-prog/culture-files)에 쌓는다.

- 고르기: 목록명·키워드·분류체계에 문화 낱말(research.CULTURE)이 있고, 빼는 낱말(DROP)이 없는 것. 정책연구용역 목록은 research 가 따로 맡으므로 뺀다.
- 받기 : CSV·XLSX 는 정리본(latest.csv.gz, 전화·대표자 칸 빼고, 좌표는 catalog/coord_public.json 의 공공시설 줄만), 시군구 개수(by_sigungu.csv), meta.json.
         그 밖의 형식(PDF·HWP·ZIP·XLS 등)은 원본만 Release 묶음에 넣고 meta.json 만 둔다.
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
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import api_catalog as ac  # noqa: E402
import culture_api as ca  # noqa: E402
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


EXTRA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "file_extra.json")


def add_extra(cand, path=EXTRA):
    """2026-12-14: 목록개방현황에 아직 없는 자료를 손으로 적은 목록에서 더한다(이미 있으면 그대로)."""
    try:
        extra = json.load(open(path, encoding="utf-8")).get("목록", [])
    except (OSError, ValueError):
        return cand
    have = {c["pk"] for c in cand}
    for e in extra:
        if e.get("pk") and e["pk"] not in have:
            cand.append({"pk": e["pk"], "목록명": e.get("목록명", ""), "기관": e.get("기관", ""), "분류체계": e.get("분류체계", ""),
                         "분야": "문화예술", "확장자": e.get("확장자", "csv"), "수정일": e.get("수정일", ""), "내려받기수": 0,
                         "원천": e.get("원천") or f"https://www.data.go.kr/data/{e['pk']}/fileData.do", "순위": 1})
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


def table_rows(b, kind):
    t = R.read_xlsx(b) if kind == "xlsx" else R.read_csv(b)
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
    if gone or meta.get("정리본") != "공개 안 함":
        meta.update({"정리본": "공개 안 함", "정리본 안 둔 이유": NO_DERIV_NOTE})
        for k in ("남긴 칸", "뺀 칸", "정리본 크기", "정리본 sha256"):
            meta.pop(k, None)
        with open(mp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
    return bool(gone)


def write_clean(d, keep, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=keep, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    with gzip.open(os.path.join(d, "latest.csv.gz"), "wt", encoding="utf-8-sig", newline="") as f:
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
    why = personal.whole_reason("file_bulk", pk, cols, rules_path)
    if not why and not personal.worth_reading("file_bulk", pk, cols, rules_path):
        return False
    if why:
        os.remove(lp)
        personal.private_meta(meta, why)
    else:
        csv.field_size_limit(10 ** 9)
        with gzip.open(lp, "rt", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        new, gone, _ = personal.apply("file_bulk", pk, rows, rules_path)
        if new == rows:
            return False
        keep = [c for c in cols if c not in gone]
        write_clean(d, keep, new)
        meta.update({"남긴 칸": keep, "뺀 칸": list(dict.fromkeys((meta.get("뺀 칸") or []) + gone))})
    meta["개인정보 정리한 날"] = today
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return True


def offload(d, pk, raw_dir, today, log=print):
    """정리본(latest.csv.gz)이 BIG 보다 크면 raw 로 옮겨(워크플로가 Release 에 올림) 본문에서 빼고 meta.json 에 위치를 적는다."""
    lp = os.path.join(d, "latest.csv.gz")
    if not os.path.exists(lp) or os.path.getsize(lp) <= BIG:
        return False
    size = os.path.getsize(lp)
    name = f"{pk}-latest.csv.gz"
    shutil.move(lp, os.path.join(raw_dir, name))
    mp = os.path.join(d, "meta.json")
    meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    meta.update({"정리본": f"Release files-{today} 첨부 {name} (본문에 두지 않음: {BIG // 1048576}MB 넘음)", "정리본 크기": size,
                 "정리본 sha256": hashlib.sha256(open(os.path.join(raw_dir, name), "rb").read()).hexdigest()})
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    log(f"큰 정리본 Release 로: {pk} {size // 1048576}MB")
    return True


KEPT = "다시 받기 실패: "


def keep_success(out, st):
    """다시 받기만 실패했고 앞서 받은 같은 판(수정일)이 폴더에 있으면 '성공'으로 둔다(2026-12-08: 원본 다시 받기 실패가 받은 자료 수를 깎았음).
    비고에 남겨 RETRY_DAYS 뒤 다시 한다."""
    if st.get("상태") != "실패":
        return False
    try:
        with open(os.path.join(out, st["pk"], "meta.json"), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return False
    if not str(m.get("상태", "")).startswith("성공") or m.get("기준일") != st.get("수정일"):
        return False
    st.update({"상태": m["상태"], "건수": m.get("건수", ""), "지문": m.get("지문", ""), "이용허락범위": st.get("이용허락범위") or m.get("이용조건", ""),
               "비고": KEPT + str(st.get("비고") or "")})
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


def run(out, raw_dir, key, get=R.http_get, post=R.http_post, rows=None, max_n=200, minutes=60, today=None, log=print, delay=1.0, refetch_path=REFETCH, extra_path=EXTRA):
    today = today or datetime.date.today().isoformat()
    live = rows is None
    if live:
        rows, _, _ = ac.fetch_rows(key, log=lambda *a: None)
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
    def leaked(pk):   # 예전 판에서 남긴 칸 중 지금 기준으로 빼야 할 칸(사람 이름 등)이 있으면 다시 받는다
        mp = os.path.join(out, pk, "meta.json")
        if not os.path.exists(mp):
            return False
        keep = json.load(open(mp, encoding="utf-8")).get("남긴 칸") or []
        coord = bool(ca.coord_rule("file_bulk", pk))   # 공공시설로 적은 자료는 좌표 칸이 남아도 다시 받지 않는다
        return any(not ca.keep_col(k, coord) for k in keep)
    def retry_due(st):   # 실패는 7일 지나야 다시(2026-11-30: 같은 실패 200건만 계속 다시 해서 수집이 멈췄음)
        try:
            return (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(st.get("수집일", ""))).days >= RETRY_DAYS
        except ValueError:
            return True
    fresh = [c for c in cand if state.get(c["pk"], {}).get("수정일") != c["수정일"] or leaked(c["pk"])]
    again = [c for c in cand if c not in fresh and (state.get(c["pk"], {}).get("상태") == "실패" or str(state.get(c["pk"], {}).get("비고") or "").startswith(KEPT)) and retry_due(state[c["pk"]])]
    day, refetch = load_refetch(refetch_path)
    by_pk = {c["pk"]: c for c in cand}
    redo = [by_pk[pk] for pk in refetch if pk in by_pk and by_pk[pk] not in fresh and by_pk[pk] not in again
            and state.get(pk, {}).get("수집일", "") < day]   # 2026-12-07: 원본이 Release 에 없는 자료 다시 받기(3·4유형 먼저)
    todo = fresh + redo + again   # 새로 받을 것 먼저, 원본 다시 받기, 실패 다시 하기는 맨 끝
    log(f"문화 파일데이터 {len(cand)} — 이번에 볼 것 {len(todo)} (원본 다시 받기 {len(redo)}, 이미 같은 판 {len(cand) - len(todo)})")
    t0, done = time.time(), 0
    for c in todo[:max_n]:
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
                    kind = R.kind_of(b)
                    ext = {"xlsx": "xlsx", "pdf": "pdf", "ole": "xls_or_hwp"}.get(kind, c["확장자"] or "csv")
                    d = os.path.join(out, c["pk"])
                    os.makedirs(d, exist_ok=True)
                    with open(os.path.join(raw_dir, f"{c['pk']}.{ext}"), "wb") as f:
                        f.write(b)
                    meta = {"자료": c["목록명"], "제공기관": c["기관"], "원천 목록 번호": c["pk"], "원천": c["원천"], "받은 주소": how.split("&dataNm=")[0],
                            "수집일": today, "기준일": c["수정일"], "이용조건": st["이용허락범위"] or "미확인", "분야": c["분야"], "원본": f"Release 첨부 {c['pk']}.{ext}",
                            "크기": len(b), "지문": fp}
                    if no_derivative(meta["이용조건"]):
                        meta.update({"상태": "성공(원본만)", "정리본": "공개 안 함", "정리본 안 둔 이유": NO_DERIV_NOTE})
                    elif kind in ("csv", "xlsx") and c["확장자"] in ("csv", "xlsx", ""):
                        cols, data = table_rows(b, kind)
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
                        save_csv(os.path.join(d, "by_sigungu.csv"),
                                 [{"시도": a or "(미상)", "시군구": s or "(미상)", "항목": c["목록명"], "값": v, "기준일": c["수정일"]} for (a, s), v in sorted(counts.items())],
                                 ["시도", "시군구", "항목", "값", "기준일"])
                        meta.update({"건수": len(data), "남긴 칸": keep, "뺀 칸": [x for x in cols if x not in keep], "좌표 남긴 줄": n_coord, "상태": "성공"})
                        if why:
                            personal.private_meta(meta, why)
                        st["건수"] = len(data)
                    else:
                        meta.update({"상태": "성공(원본만)", "비고": f"{kind} 형식이라 표로 풀지 않음"})
                    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
                        json.dump(meta, f, ensure_ascii=False, indent=1)
                    offload(d, c["pk"], raw_dir, today, log)
                    st.update({"상태": meta["상태"], "지문": fp})
        except (Exception, ItemTimeout) as e:  # noqa: BLE001
            st.update({"상태": "실패", "비고": ca.redact(str(e), key)[:120] if key else str(e)[:120]})
        state[c["pk"]] = st
        done += 1
        log(f"{st['상태']:<8} {st['건수']!s:>6}  {c['기관'][:14]} | {c['목록명'][:40]}")
        time.sleep(delay)
    kept = sum(keep_success(out, r) for r in state.values())
    if kept:
        log(f"다시 받기는 실패했지만 앞서 받은 같은 판이 있어 성공으로 둔 자료 {kept}개")
    fields = ["pk", "목록명", "기관", "분야", "분류체계", "확장자", "수정일", "내려받기수", "이용허락범위", "상태", "건수", "지문", "비고", "수집일", "원천"]
    save_csv(sp, sorted(state.values(), key=lambda r: r["pk"]), fields)
    ok = [r for r in state.values() if r["상태"].startswith("성공")]
    summary = {"저장소": "문화 파일데이터", "갱신": today, "후보": len(cand), "받은 자료": len(ok), "실패": sum(r["상태"] == "실패" for r in state.values()), "외부 링크": sum(r["상태"] == "외부 링크" for r in state.values()),
               "남은 것": max(0, len(todo) - done), "이번에 본 것": done,
               "분야별": {a: sum(1 for r in ok if a in r["분야"]) for a, _ in R.CULTURE},
               "자료": [{"폴더": r["pk"], "자료": r["목록명"], "기관": r["기관"], "분야": r["분야"], "건수": r["건수"], "이용조건": r.get("이용허락범위", ""), "기준일": r["수정일"]} for r in sorted(ok, key=lambda r: r["pk"])]}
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
    a = ap.parse_args()
    key = os.environ.get("DATA_GO_KR_KEY", "")
    if not key:
        sys.exit("DATA_GO_KR_KEY 환경변수가 없습니다")
    run(a.out, a.raw, key, max_n=a.max, minutes=a.minutes)


if __name__ == "__main__":
    main()
