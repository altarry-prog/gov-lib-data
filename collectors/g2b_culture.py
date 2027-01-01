"""나라장터(조달청) 문화 분야 용역 — 입찰공고·사전규격·개찰/낙찰·계약 목록(g2b-culture).

왜: 정책·기본계획·타당성 용역이 "누구에게, 얼마에, 얼마 동안" 맡겨졌는지 = 용역 검증의 기준선(2026-12-03 용역 연구원 관점 자료 지도 ①).
원천: 공공데이터포털 조달청 나라장터 API(2026-12-03 활용신청·승인, 키 DATA_GO_KR_KEY)
- 입찰공고  15129394  https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02
- 사전규격  15129437  https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService/getPublicPrcureThngInfoServcPPSSrch
- 개찰결과  15129397  https://apis.data.go.kr/1230000/as/ScsbidInfoService/getOpengResultListInfoServcPPSSrch
- 계약      15129427  https://apis.data.go.kr/1230000/ao/CntrctInfoService/getCntrctInfoListServcPPSSrch
- 공사 계약 15129427  https://apis.data.go.kr/1230000/ao/CntrctInfoService/getCntrctInfoListCnstwkPPSSrch (낱말 '도서관'만, 이름에 리모델링·증축·건립·공사 등)
검색: 문화 낱말(도서관·박물관·문화시설 …)로 한 달씩 찾고, 이름에 계획·연구·조사·타당성·용역·설계·컨설팅이 든 것만 남긴다.
저장: data/g2b_culture/<종류>.csv(최근 두 해. 계약·공사 계약은 올해만)와 <종류>-<연도>.csv(그 전 해마다, 공고번호 기준 중복 없음), meta.json, _state.json. 담당자·전화·이메일·대표자 칸은 저장하지 않는다.
하루 호출 한도는 종류마다 따로(LIMITS: bid·result·contract 운영계정 10만, prespec 개발계정 1천, 2026-12-07). 남으면 다음 실행이 이어 받는다.
사용: python3 collectors/g2b_culture.py run [--since 2016-01] [--calls 900] [--minutes 50]
"""
import argparse
import csv
import datetime as dt
import glob
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "data", "g2b_culture")
KEY = "DATA_GO_KR_KEY"
B = "https://apis.data.go.kr/1230000/"
KINDS = {
    "bid": {"url": B + "ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02", "q": "bidNtceNm", "id": ("bidNtceNo", "bidNtceOrd"), "pk": "15129394"},
    "prespec": {"url": B + "ao/HrcspSsstndrdInfoService/getPublicPrcureThngInfoServcPPSSrch", "q": "prdctClsfcNoNm", "id": ("bfSpecRgstNo",), "pk": "15129437"},
    "result": {"url": B + "as/ScsbidInfoService/getOpengResultListInfoServcPPSSrch", "q": "bidNtceNm", "id": ("bidNtceNo", "bidNtceOrd", "bidClsfcNo"), "pk": "15129397"},
    "contract": {"url": B + "ao/CntrctInfoService/getCntrctInfoListServcPPSSrch", "q": "cntrctNm", "id": ("untyCntrctNo",), "pk": "15129427",
                 "date": ("inqryBgnDate", "inqryEndDate", 8)},   # 계약은 날짜 칸 이름·자리수가 다름(필수값 08 오류)
    # 2026-12-12: 계약 중 '공사'(같은 계약정보서비스 15129427 의 공사 오퍼레이션). 도서관 건립·리모델링 공사비 근거(수집-요청 H32·6)
    # 12-14: 공사는 공사명 칸이 cnstwkNm(cntrctNm 은 무시돼 0건이었음)
    # 12-15: 응답의 이름 칸도 cnstwkNm(cntrctNm 없음) → 이름으로 거르는 데서 모두 버려 0건이었음. "판"이 바뀌면 그 종류를 처음부터 다시
    "works": {"url": B + "ao/CntrctInfoService/getCntrctInfoListCnstwkPPSSrch", "q": "cnstwkNm", "id": ("untyCntrctNo",), "pk": "15129427",
              "date": ("inqryBgnDate", "inqryEndDate", 8), "terms": ["도서관"], "판": 2,
              "keep": re.compile(r"리모델링|증축|신축|건립|개축|개보수|보수|환경개선|공사|건축|시설")},
}
# 2026-12-07: bid·result·contract 는 운영계정 승인(하루 100,000회), prespec 은 개발계정(하루 1,000회) 그대로 → 종류마다 한도를 따로 둔다.
NAMES = ("bidNtceNm", "cntrctNm", "cnstwkNm", "prdctClsfcNoNm", "bfSpecRgstNm")


def name_of(r, spec=None):
    """줄의 이름(공고명·계약명·공사명). 검색 칸과 같은 이름 칸을 먼저 본다."""
    for f in ((spec or {}).get("q"),) + NAMES:
        if f and r.get(f):
            return str(r[f])
    return ""


DESC = ("나라장터 문화 분야 용역(입찰공고·사전규격·개찰결과·계약) — 계획·연구·조사·타당성·설계 용역만"
        " + 공사 계약(works: 낱말 '도서관'만, 이름에 리모델링·증축·건립·공사 등). 계약(contract)과 공사 계약(works)은"
        " 같은 조달청 계약정보서비스(15129427)의 다른 오퍼레이션(용역 getCntrctInfoListServcPPSSrch, 공사 getCntrctInfoListCnstwkPPSSrch)")
LIMITS = {"bid": 95000, "result": 95000, "contract": 89000, "works": 6000, "prespec": 950}   # works 는 contract 와 같은 API → 둘 합이 95,000 안
AUTH = re.compile(r"SERVICE_KEY|NOT_REGISTERED|UNREGISTERED|DEADLINE|LIMITED_NUMBER|\b(20|22|30|31|32)\b")
TERMS = ["도서관", "박물관", "미술관", "문화시설", "문화예술회관", "공연장", "문화재단", "생활문화", "문화도시", "지역문화",
         "체육시설", "관광", "국가유산", "문화재", "독서", "기록관", "문화원", "문화예술"]
KEEP = re.compile(r"계획|연구|조사|타당성|용역|설계|컨설팅|진단|평가|전략|로드맵|마스터플랜|검증|검토|자문|감리")   # 검증·검토 용역(남의 용역을 검토하는 일)도 본다
PHONE = re.compile(r"(?<![0-9-])(?:0(?:2|[3-6][1-5]|1[016789]|70)[-.)]\s?[0-9]{3,4}[-.][0-9]{4})(?![0-9])")   # 부서 이름 칸에 전화가 섞임(12-07 점검)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")   # 개찰 장소 칸에 담당자 전자우편이 섞임(2026-12-08 점검)
DROP = re.compile(r"(?i)ofcl|tel|fax|mail|rprsnt|ceo|psnnm|chrgr|dmstcNm$|addr|adrs|exctv|crdtr")   # exctvNm: 집행관 이름(2026-12-04), crdtrNm: 채권자 칸에 사람 이름이 섞임(2026-12-08)
LICENSE = "공공데이터포털 조달청 나라장터 API(이용허락범위 제한 없음). 담당자·연락처·대표자 칸 제외"


def terms_of(k):
    return KINDS[k].get("terms", TERMS)


def redact(s, key):
    return str(s).replace(key, "***") if key else str(s)


DEAD = 12   # 한 묶음도 못 끝낸 채 망 오류가 이만큼 이어지면 그 종류는 이번 실행에서 멈춘다


def http_get(u, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data g2b"}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def months(since, today):
    y, m = since
    out = []
    while (y, m) <= (today.year, today.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def window(ym):
    y, m = map(int, ym.split("-"))
    nxt = dt.date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return f"{y:04d}{m:02d}010000", (nxt - dt.timedelta(days=1)).strftime("%Y%m%d") + "2359"


def items_of(text):
    try:
        j = json.loads(text)
    except ValueError:
        return None, 0, text[:120]
    if not isinstance(j, dict):
        return None, 0, str(text)[:120]
    env = j.get("response")
    if env is None:   # 2026-12-03: 나라장터는 오류를 {"nkoneps.com.response.ResponseError": {"header": ...}} 로 돌려줌 → 0건으로 착각했음
        env = next((v for k, v in j.items() if isinstance(v, dict) and "header" in v), {})
    body = (env or {}).get("body") or j.get("body") or {}
    head = (env or {}).get("header") or {}
    if head and str(head.get("resultCode", "00")) not in ("00", "0", "0000"):
        return None, 0, f"{head.get('resultCode')} {head.get('resultMsg')}"
    it = body.get("items") or []
    if isinstance(it, dict):
        it = it.get("item") or []
    if isinstance(it, dict):
        it = [it]
    return it, int(body.get("totalCount") or 0), ""


# 2026-12-04: 업체 묶음 칸 안에 대표자 이름이 들어 있다 → 그 자리만 비운다(업체명·사업자번호는 남김)
#   corpList: [순번^주계약업체^단독^업체명^대표자명^국가^…^사업자번호] 여러 개
#   opengCorpInfo: 업체명^사업자번호^대표자명^투찰금액^투찰률 (여러 개면 | 로 이어짐)
NESTED = {"corpList": ("[]", 4), "opengCorpInfo": ("|", 2)}


def blank_field(text, sep, idx):
    if sep == "[]":
        return re.sub(r"\[([^\]]*)\]", lambda m: "[" + blank_field(m.group(1), "", idx) + "]", text)
    parts = text.split(sep) if sep else [text]
    out = []
    for part in parts:
        f = part.split("^")
        if len(f) > idx:
            f[idx] = ""
        out.append("^".join(f))
    return sep.join(out) if sep else out[0]


def clean(row):
    out = {k: EMAIL.sub("[메일 지움]", PHONE.sub("[전화 지움]", "" if v is None else str(v))) for k, v in row.items() if not DROP.search(k)}
    for k, (sep, idx) in NESTED.items():
        if out.get(k):
            out[k] = blank_field(out[k], sep, idx)
    return out


def params(spec, key, a, b, term, page, rows="100"):
    bn, en, n = spec.get("date", ("inqryBgnDt", "inqryEndDt", 12))
    return {"serviceKey": key, "type": "json", "inqryDiv": "1", bn: a[:n], en: b[:n], spec["q"]: term, "numOfRows": rows, "pageNo": str(page)}


def days_of(a, b):
    return (dt.datetime.strptime(b[:8], "%Y%m%d").date() - dt.datetime.strptime(a[:8], "%Y%m%d").date()).days + 1


def chunks(ab, n):
    a, b = ab
    d0, d1, out = dt.datetime.strptime(a[:8], "%Y%m%d").date(), dt.datetime.strptime(b[:8], "%Y%m%d").date(), []
    while d0 <= d1:
        e = min(d1, d0 + dt.timedelta(days=n - 1))
        out.append((d0.strftime("%Y%m%d") + "0000", e.strftime("%Y%m%d") + "2359"))
        d0 = e + dt.timedelta(days=1)
    return out


def split(a, b):
    d0, d1 = dt.datetime.strptime(a[:8], "%Y%m%d").date(), dt.datetime.strptime(b[:8], "%Y%m%d").date()
    mid = d0 + (d1 - d0) // 2
    return [(a, mid.strftime("%Y%m%d") + "2359"), ((mid + dt.timedelta(days=1)).strftime("%Y%m%d") + "0000", b)]


# 2026-12-08: contract.csv 하나가 105MB 가 되어 GitHub 이 push 를 거절(파일 하나 100MB), 그 뒤 실행이 받은 것을 모두 잃었다
# → <종류>.csv 는 최근 두 해(와 연도를 모르는 줄)만, 그 전 해는 <종류>-<연도>.csv 로 나눈다.
YEAR_FIELD = {"bid": "bidNtceDt", "prespec": "rgstDt", "result": "opengDt", "contract": "cntrctCnclsDate", "works": "cntrctCnclsDate"}
# 2026-12-29: 날마다 통째로 다시 쓰는 contract.csv(49MB)·works.csv(47MB)가 저장소를 하루 약 14MB 늘렸다 → 이 둘은 올해만 <종류>.csv 에 두고 지난해부터 따로(바뀐 줄이 없으면 git 도 안 늚).
# bid·prespec·result 는 최근 두 해 그대로: 브리핑(gov-ax-lab bucheon_extra)이 bid.csv 하나에서 최근 60일을 읽어 1월에 지난해 것이 필요하다.
KEEP_YEARS = {"contract": 1, "works": 1}


def kind_files(out, k):
    return sorted(glob.glob(os.path.join(out, f"{k}-[0-9][0-9][0-9][0-9].csv"))) + [p for p in [os.path.join(out, f"{k}.csv")] if os.path.exists(p)]


def write_kind(out, k, rows, today):
    fields = sorted({f for r in rows.values() for f in r}, key=lambda f: (not f.startswith("_"), f))
    parts = {f"{k}.csv": []}
    for r in sorted(rows.values(), key=lambda r: r["_id"]):
        m = re.match(r"(?:19|20)\d\d", str(r.get(YEAR_FIELD.get(k, ""), "") or ""))
        old = m and int(m.group(0)) <= today.year - KEEP_YEARS.get(k, 2)
        parts.setdefault(f"{k}-{m.group(0)}.csv" if old else f"{k}.csv", []).append(r)
    for name, part in parts.items():
        with open(os.path.join(out, name), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(part)
    for p in kind_files(out, k):          # 줄이 다른 해로 옮겨 가 비게 된 옛 파일
        if os.path.basename(p) not in parts:
            os.remove(p)


def run(since=(2016, 1), calls=None, minutes=50, get=http_get, out=OUT, today=None, log=print, wait=0.3, parallel=False, limits=None, skip=()):
    today = today or dt.date.today()
    key = os.environ.get(KEY, "").strip()
    if not key:
        raise SystemExit("DATA_GO_KR_KEY 없음")
    os.makedirs(out, exist_ok=True)
    sp = os.path.join(out, "_state.json")
    state = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {"끝난": {}, "실패": {}}
    if state.get("판") != 2:   # 2026-12-03: 오류 응답을 0건 성공으로 적은 bid·result·contract 묶음을 지우고 다시
        state["끝난"] = {k: v for k, v in state["끝난"].items() if k.split("|")[0] == "prespec"}
        state["판"] = 2
    # 2026-12-14: 종류마다 검색 칸 이름을 적어 두고, 바뀌면(works cntrctNm → cnstwkNm) 그 종류 묶음을 처음부터 다시
    qk = state.setdefault("검색 칸", {})
    for k, spec in KINDS.items():
        if k in qk and qk[k] != spec["q"] or (k == "works" and "works" not in qk):
            state["끝난"] = {x: v for x, v in state["끝난"].items() if x.split("|")[0] != k}
        qk[k] = spec["q"]
    kv = state.setdefault("종류판", {})
    for k, spec in KINDS.items():
        if spec.get("판", 1) != kv.get(k, 1):
            state["끝난"] = {x: v for x, v in state["끝난"].items() if x.split("|")[0] != k}
            kv[k] = spec.get("판", 1)
    # 2026-12-07: 하루 한도(429)로 '실패'에 적힌 묶음(722)은 실패가 아니다 → 지워서 맨 뒤로 밀리지 않고 다시 받게 한다.
    state["실패"] = {k: v for k, v in state["실패"].items() if "429" not in str(v.get("오류", ""))}
    lim = dict(LIMITS, **(limits or {}))
    if calls:   # 예전 --calls(모든 종류 같은 한도)
        lim = {k: calls for k in KINDS}
    allm = months(since, today)
    recent = set(allm[-2:])                                    # 최근 두 달은 매번 다시
    todo = [(k, t, m) for k in KINDS for m in allm for t in terms_of(k)
            if f"{k}|{t}|{m}" not in state["끝난"] or m in recent]
    # 2026-12-06: 최근 달부터(쓸모 있는 최근 자료가 먼저 차도록). 실패한 묶음은 맨 뒤.
    todo.sort(key=lambda x: (f"{x[0]}|{x[1]}|{x[2]}" in state["실패"], x[2] not in recent, -int(x[2].replace("-", ""))))
    data = {}
    for k in KINDS:
        data[k] = {}
        for p in kind_files(out, k):
            with open(p, encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    data[k][r["_id"]] = clean(r)   # 지난 줄도 다시 걸러 저장(칸 규칙이 바뀌어도 남지 않게)
    t0 = time.time()
    kused = {k: 0 for k in KINDS}   # 2026-12-03: 호출 한도는 API(종류)마다 따로 → 종류마다 calls 번까지
    kdone = {k: 0 for k in KINDS}
    bad = {k: 0 for k in KINDS}     # 이어서 망 오류가 난 묶음 수
    span = state.setdefault("창", {})   # 종류마다 '입력범위값 초과'가 안 나는 기간(일)을 기억해 처음부터 그만큼 나눔

    stopped = {}

    def work(k):
        """한 종류(API)의 묶음을 차례로. 2026-12-06: 네 종류는 호출 한도가 따로라 동시에 돌린다(--parallel).
        429(한도 넘음)가 끝내 나면 그 종류는 오늘 멈춘다 — 남은 묶음을 실패로 적지 않는다."""
        spec = KINDS[k]
        for kk, term, ym in todo:
            if kk != k:
                continue
            if time.time() - t0 > minutes * 60 or kused[k] >= lim[k]:
                return
            wins, ok = chunks(window(ym), int(span.get(k) or 31)), True
            while wins and ok:
                a, b = wins.pop(0)
                page = 1
                while True:
                    q = params(spec, key, a, b, term, page)
                    u = spec["url"] + "?" + urllib.parse.urlencode(q)
                    text, err = None, ""
                    for i in range(3):
                        kused[k] += 1
                        try:
                            text = get(u)
                            break
                        except Exception as e:  # noqa: BLE001
                            err = redact(e, key)[:120]
                            time.sleep(3 * (i + 1))
                    if text is None and "429" in err:
                        log(f"{k}: 호출 한도(429) — 이 종류는 오늘 멈춤(호출 {kused[k]})")
                        return
                    if text is None:
                        bad[k] += 1
                        state["실패"][f"{k}|{term}|{ym}"] = {"날짜": today.isoformat(), "오류": err}
                        if bad[k] >= DEAD and not kdone[k]:   # 2027-01-01: 원천에 한 번도 안 닿는데 두 시간 동안 438번 묻고 '성공'으로 끝났다
                            stopped[k] = f"원천에 안 닿음(묶음 {bad[k]}개 이어서 망 오류)"
                            log(f"{k}: {stopped[k]} — 이 종류는 이번 실행에서 멈춤")
                            return
                        ok = False
                        break
                    bad[k] = 0
                    its, total, msg = items_of(text)
                    if its is None and msg.startswith("07") and a[:8] < b[:8]:   # 입력범위값 초과 → 기간을 반으로 나눠 다시
                        half = split(a, b)
                        span[k] = min(int(span.get(k) or 31), days_of(*half[0]))
                        wins = half + wins
                        break
                    if its is None:
                        state["실패"][f"{k}|{term}|{ym}"] = {"날짜": today.isoformat(), "오류": redact(msg, key)}
                        ok = False
                        break
                    if its and not any(name_of(r, spec) for r in its):
                        # 12-15: 줄은 왔는데 이름 칸을 하나도 못 읽음 → 0건으로 '끝남' 적지 않고 칸 이름을 실패에 남김
                        state["실패"][f"{k}|{term}|{ym}"] = {"날짜": today.isoformat(), "오류": "이름 칸 없음: " + ",".join(sorted(its[0])[:40])}
                        ok = False
                        break
                    for r in its:
                        name = name_of(r, spec)
                        if not spec.get("keep", KEEP).search(name):
                            continue
                        rid = "-".join(str(r.get(x, "")) for x in spec["id"]) or name
                        row = clean(r)
                        row["_id"], row["_낱말"] = rid, term
                        data[k][rid] = {**data[k].get(rid, {}), **row}
                    if page * 100 >= total or not its:
                        break
                    page += 1
                    time.sleep(wait)
            if ok:
                state["끝난"][f"{k}|{term}|{ym}"] = today.isoformat()
                state["실패"].pop(f"{k}|{term}|{ym}", None)
                kdone[k] += 1
            time.sleep(wait)

    def work_safe(k):
        if k in skip:
            stopped[k] = "건너뜀(키 확인 실패)"
            return
        try:
            work(k)
        except Exception as e:  # noqa: BLE001  한 종류가 죽어도 나머지·저장은 계속
            stopped[k] = "오류: " + redact(e, key)[:100]

    if parallel:
        ths = [threading.Thread(target=work_safe, args=(k,)) for k in KINDS]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
    else:
        for k in KINDS:
            work_safe(k)
    used, done = sum(kused.values()), sum(kdone.values())
    for k, rows in data.items():
        if not rows:
            continue
        write_kind(out, k, rows, today)
    kleft = {k: sum(1 for m in allm for t in terms_of(k) if f"{k}|{t}|{m}" not in state["끝난"]) for k in KINDS}
    left = sum(kleft.values())
    # 2026-12-16 목록 세션: works(공사 계약)가 함께 들어 있어 설명·오퍼레이션을 적음(오류검증 12-15 '고칠 것')
    meta = {"자료": DESC,
            "원천": {k: f"https://www.data.go.kr/data/{v['pk']}/openapi.do" for k, v in KINDS.items()},
            "원천 오퍼레이션": {k: v["url"].rsplit("/", 2)[-2] + "/" + v["url"].rsplit("/", 1)[-1] for k, v in KINDS.items()},
            "수집일": today.isoformat(), "기간": f"{allm[0]}~{allm[-1]}", "낱말": TERMS, "건수": {k: len(v) for k, v in data.items()},
            "이번 호출": used, "이번에 끝낸 묶음": done, "남은 것": left, "실패": len(state["실패"]),
            "종류별": {k: {"호출": kused[k], "한도": lim[k], "끝낸 묶음": kdone[k], "남은 묶음": kleft[k], **({"멈춤": stopped[k]} if k in stopped else {})} for k in KINDS},
            "운영계정 남은 묶음": sum(v for k, v in kleft.items() if lim[k] > 5000),
            "상태": "성공" if not left and not state["실패"] else "일부", "이용조건": LICENSE}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)
    dead = [k for k, v in stopped.items() if "안 닿음" in v]
    if dead:   # 수집 건강 점검(health.py)이 이 글을 읽어 '성공인데 안 닿음'을 센다
        log(f"::warning::나라장터 {'·'.join(dead)}: 이 실행기에서는 원천에 안 닿음(앞 판 그대로)")
    log(json.dumps({k: meta[k] for k in ("건수", "이번 호출", "남은 것", "실패", "상태", "종류별")}, ensure_ascii=False))
    return meta


def check(get=http_get, today=None, term="도서관", out=os.path.join(ROOT, "data", "_check", "g2b_check.json")):
    """2026-12-03: bid·result·contract 가 몇백 묶음째 0건 → 종류마다 지난달 한 번씩 불러 응답 머리만 남긴다(키는 가림)."""
    key = os.environ.get(KEY, "")
    today = today or dt.date.today()
    last = today - dt.timedelta(days=7)   # 2026-12-07: 한 달 창은 bid·result·contract 에서 '07 입력범위값 초과'라 키 확인이 안 됨 → 하루 창
    a, b = last.strftime("%Y%m%d") + "0000", last.strftime("%Y%m%d") + "2359"
    res = {}
    for k, spec in KINDS.items():
        q = params(spec, key, a, b, term, 1, rows="5")
        try:
            text = get(spec["url"] + "?" + urllib.parse.urlencode(q))
            its, total, msg = items_of(text)
            res[k] = {"전체 건수": total, "받은 줄": len(its or []), "오류": redact(msg, key),
                      "첫 이름": name_of(its[0], spec) if its else "",
                      "칸 이름": sorted(its[0])[:60] if its else [],
                      "응답 앞부분": redact(text[:200], key) if not its else ""}
        except Exception as e:  # noqa: BLE001
            res[k] = {"오류": redact(e, key)[:160]}
        r = res[k]
        err = str(r.get("오류", "")) + str(r.get("응답 앞부분", ""))
        bad = r.get("받은 줄") is None or (r.get("오류") and (AUTH.search(err) or "429" in str(r["오류"])))
        if not bad:
            r["키"] = "됨"
        elif "429" in str(r.get("오류", "")):
            r["키"] = "한도(429)"
        elif r.get("받은 줄") is None and not AUTH.search(err):
            # 2026-12-17: 원천 시간 초과(timed out)·끊김을 '안 됨'으로 적어 --skip-bad-key 가 다섯 종류를 다 건너뜀(그날 호출 0) → 망 오류는 '확인 못 함'(건너뛰지 않음)
            r["키"] = "확인 못 함(망 오류)"
        else:
            r["키"] = "안 됨"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"확인일": today.isoformat(), "기간": f"{a}~{b}", "낱말": term, "결과": res}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--since", default="2016-01")
    r.add_argument("--calls", type=int, default=0, help="모든 종류 같은 한도(예전 방식). 0이면 LIMITS")
    r.add_argument("--skip-bad-key", action="store_true", help="data/_check/g2b_check.json 에서 키가 '안 됨'인 종류는 건너뜀")
    r.add_argument("--minutes", type=int, default=50)
    r.add_argument("--parallel", action="store_true", help="네 종류(API)를 동시에(호출 한도가 종류마다 따로)")
    sub.add_parser("check")
    a = ap.parse_args()
    if a.cmd == "check":
        check()
        raise SystemExit(0)
    y, m = map(int, a.since.split("-"))
    skip = ()
    if a.skip_bad_key:
        try:
            ck = json.load(open(os.path.join(ROOT, "data", "_check", "g2b_check.json"), encoding="utf-8"))["결과"]
            skip = tuple(k for k, v in ck.items() if v.get("키") == "안 됨")
        except (OSError, ValueError, KeyError):
            skip = ()
    run(since=(y, m), calls=a.calls or None, minutes=a.minutes, parallel=a.parallel, skip=skip)
