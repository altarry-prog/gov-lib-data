"""KOSIS(국가통계포털) 문화 분야 통계표를 찾아 표마다 최근 여러 해 값을 받아 둔다.

원천: KOSIS 공유서비스 오픈API(https://kosis.kr/openapi/). 키 KOSIS_KEY(환경변수, 기록에서 가림).
1) 통계표 찾기: statisticsSearch(문화 낱말마다) → data/kosis/tables.csv
2) 값 받기: statisticsParameterData(itmId=ALL, 분류 ALL, 최근 10개 시점) → data/kosis/tables/<기관>_<표>.csv
3) 골라 넣는 표: 문화 낱말은 없지만 도서관이 찾아갈 사람 수를 보는 시군구 표(FIXED, REGION).
이미 받은 표는 30일 안에는 다시 받지 않는다(data/kosis/_state.csv). 시간이 다 되면 멈추고 다음 실행이 이어 받는다.
"""
import argparse, csv, datetime as dt, json, os, re, time, urllib.error, urllib.parse, urllib.request  # noqa: E401

BASE = "https://kosis.kr/openapi/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "kosis")
WORDS = ["문화기반시설", "공공도서관", "작은도서관", "도서관", "박물관", "미술관", "공연", "문화예술", "예술인", "문화향수", "여가", "독서",
         "관광", "체육", "생활체육", "문화재", "국가유산", "콘텐츠", "출판", "영화", "지역축제", "생활문화", "문화시설", "문화재정", "평생교육",
         "기능별 세출", "분야별 세출", "세출결산", "재정자립도",
         "디지털정보격차", "인터넷이용실태", "생성형", "디지털 역량", "인공지능 서비스",
         "평생학습", "문화누리", "통합문화이용권", "지역문화", "문화예술교육",
         # 2026-12-02 세분화 지도 빈 칸(장르·인력·국어·기록): 장르별 실태조사, 문화 인력, 국어·종교, 기록물
         "미술시장", "문학", "공예", "디자인", "만화", "웹툰", "애니메이션", "캐릭터", "음악산업", "방송영상", "저작권",
         "무용", "연극", "국악", "전통예술", "예술단체", "공연시설", "공연장", "문예회관",
         "학예", "사서", "문화산업 종사자", "문화예술 종사자", "예술 일자리", "문화체육관광 일자리",
         "국어", "언어 사용", "종교", "기록물", "문화다양성", "국제문화교류", "지방문화원", "문화원", "문화의집",
         # 2026-12-07 H25 보강 1·2: 장래인구추계(시도·시군구), 읍면동 1인 가구·고령·외국인 주민(문화 처방전·다문화 지도·동네 성적표)
         "장래인구추계", "추계인구", "시군구 장래인구", "1인가구", "고령자", "외국인주민", "다문화가구",
         # 2026-12-23 수집-요청 12-22: 인구감소지역 생활인구(시군구 × 월 체류 인구)
         "생활인구", "체류인구", "인구감소지역"]   # 2026-12-01 H24: 디지털 포용·AI 이용 수치 대조용   # 2026-12-01: 지방재정365가 막혀 시군구 재정은 KOSIS 로
NOT = re.compile(r"관광숙박업 종사자 임금|사업체노동")  # 문화 아닌 것이 섞이면 여기에 더함
TITLE = re.compile(r"평생학습|문화누리|이용권|지역문화|문화예술교육|디지털|정보격차|인터넷|생성형|인공지능|AI|기능별|분야별 세출|세출결산|재정자립도|재정자주도|문화|예술|도서관|독서|도서|출판|박물관|미술관|공연|관광|체육|스포츠|여가|문화재|국가유산|유산|콘텐츠|영화|음악|게임|축제|평생교육|예술인|생활문화|미술|문학|공예|디자인|만화|웹툰|애니메이션|캐릭터|방송|저작권|무용|연극|국악|전통|학예|사서|종사자|일자리|국어|언어|종교|기록|장래인구|추계인구|1인\s?가구|고령자|외국인주민|다문화|생활인구|체류인구|인구감소")  # 표 이름에 있어야 함


# 2026-12-25 도서관이 찾아갈 사람 수(장애인·홀몸 노인·아기·학생·통근자·외국인)의 시군구 표. 문화 낱말이 없어 위 규칙으로는 빠진다.
# 표 번호를 아는 것은 그대로 더한다: 시군구별 등록장애인(수집-요청 12-12).
FIXED = [{"기관코드": "117", "기관": "보건복지부", "표ID": "DT_11761_N009", "표이름": "시군구별,장애정도별,성별 등록장애인수", "통계명": "", "주제": "", "찾은 낱말": "골라 넣음"}]
# 표 번호를 모르는 것은 e-지방지표(기관 101)의 지표 이름으로 찾아, 그 지표의 표만 더한다(지역마다 따로 낸 같은 이름의 표 수백 개가 섞이지 않게).
# 이름은 KOSIS 의 e-지방지표 목록(https://kosis.kr/visual/eRegionIndex/index.do, 2026-12-25 봄)에 적힌 그대로다.
REGION = ["등록장애인수", "독거노인가구비율", "출생아수", "유아 천명당 보육시설수", "유치원 원아수", "초등학교 학생수", "인구 천명당 사설학원수",
          "타지역 통근 취업자", "인구 천명당 외국인수", "다문화 혼인건수", "국민 기초생활보장 수급자수", "사회적 관계망", "재정자주도",
          # 2026-12-31 수집-요청(H21): 지자체 공무원 수. e-지방지표에는 '정원'이 없고 '현원'(실제 일하는 사람 수)만 있다
          "지방자치단체 공무원 현원", "인구 천명당 지방자치단체 공무원 현원"]
# '거주지내 통근 취업자'는 2027-01-01 뺌: 통계목록에 그 이름의 표가 없다(비슷한 것은 '타지역'뿐, data/kosis/meta.json 「원천이 대신 준 표」)
REGION_ORG, REGION_STAT = "101", "e-지방지표"
AREAS = re.compile(r"\((?:시도|시/군|시군구)[시도군구/]*\)\s*$")   # e-지방지표 표 이름의 꼬리: (시도) · (시도/시/군/구) · (시/군/구)
NEAR = 8   # 못 찾은 지표마다 적어 둘 비슷한 표 이름 수


def is_region(name, title, stat):
    """e-지방지표의 그 지표 표인가. 표 이름은 '지표 이름(시도/시/군/구)' 꼴이라 괄호 앞을 띄어쓰기 없이 맞춰 본다.
    통계명 칸에 'e-지방지표' 대신 원래 조사 이름(인구동향조사 등)이 적힌 표도 있어, 이름 끝이 지역 꼬리면 받아들인다(2027-01-01: 일곱이 늘 '못 찾음'이던 까닭)."""
    return (stat == REGION_STAT or bool(AREAS.search(title or ""))) and re.sub(r"\s", "", re.split(r"[(:]", title or "")[0]) == re.sub(r"\s", "", name)


def find_region(get, key, names, log=print, near=None):
    """near(dict)를 주면, 맞는 표가 없던 지표마다 원천이 대신 준 표 이름을 적는다. 이름이 어떻게 다른지 봐야 고칠 수 있다(2026-12-31: 일곱이 엿새째 까닭 없이 '못 찾음')."""
    out = {}
    for w in names:
        d = call(get, "statisticsSearch.do", key, searchNm=w, orgId=REGION_ORG, resultCount=500, startCount=1)
        if isinstance(d, dict):
            log("찾기 실패", w, d.get("errMsg", ""))
            if near is not None:
                near[w] = [f"찾기 실패: {d.get('errMsg', '')}"[:120]]
            continue
        if near is not None and not any(r.get("ORG_ID") == REGION_ORG and is_region(w, r.get("TBL_NM"), r.get("STAT_NM")) for r in d):
            same = sorted((r for r in d if r.get("ORG_ID") == REGION_ORG), key=lambda r: r.get("STAT_NM") != REGION_STAT)   # e-지방지표부터
            near[w] = [f"{r.get('TBL_ID', '')} {r.get('TBL_NM', '')} [{r.get('STAT_NM', '')}]" for r in same[:NEAR]] or [f"기관 {REGION_ORG} 표 없음(답 {len(d)}줄)"]
        hit = [r for r in d if r.get("ORG_ID") == REGION_ORG and r.get("TBL_ID") and is_region(w, r.get("TBL_NM"), r.get("STAT_NM"))]
        for r in hit:
            if r.get("STAT_NM") == REGION_STAT or not any(x.get("STAT_NM") == REGION_STAT for x in hit):   # 통계명이 e-지방지표인 표가 있으면 그것만
                out[r["TBL_ID"]] = {"기관코드": REGION_ORG, "기관": r.get("ORG_NM", ""), "표ID": r["TBL_ID"], "표이름": r["TBL_NM"],
                                    "통계명": r["STAT_NM"], "주제": r.get("MT_ATITLE", ""), "찾은 낱말": w}
        time.sleep(0.3)
    return list(out.values())


def region_left(tables):
    return [w for w in REGION if not any(is_region(w, t.get("표이름"), t.get("통계명")) for t in tables)]


def http_get(u, timeout=90):
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "gov-lib-data"}), timeout=timeout) as r:
        return r.read()


class Unreached(Exception):
    """원천에 잇따라 안 닿음. 이 실행기에서는 더 물어도 소용없다."""


REACH = 6   # 가벼운 물음(찾기·표 정보)이 잇따라 이만큼 안 닿으면(두 물음 × 세 번) 그만둔다
AGAIN = 3   # 앞서 받은 표를 이번에 망 때문에 못 받았으면 며칠 뒤 다시 묻나


def watch_reach(get, limit=REACH):
    """잇따라 안 닿으면 Unreached 를 낸다. 값 묻기는 표가 커서 늦는 것일 수 있어 세지 않는다.
    2026-12-31: 안 닿는 실행기에서 표마다 5분씩 기다리다 작업 시간 한도(130분)에 걸려 그 실행의 결과를 모두 잃음."""
    miss = [0]

    def go(u, *a, **k):
        try:
            out = get(u, *a, **k)
        except urllib.error.HTTPError:   # 오류 답이라도 왔으면 닿은 것
            miss[0] = 0
            raise
        except OSError as e:             # 시간 초과·끊김(URLError 포함)
            miss[0] += "statisticsParameterData" not in u
            if miss[0] >= limit:
                raise Unreached(str(e)[:80]) from e
            raise
        miss[0] = 0
        return out
    return go


ESC = re.compile(r'\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})|\\')


def parse(raw):
    """JSON 읽기. KOSIS 가 분류 이름 속 역슬래시를 그대로 보내는 표가 있어(Invalid \\escape, 12개 표) 그때만 고쳐서 읽는다."""
    t = raw.decode("utf-8", "replace")
    try:
        return json.loads(t)
    except ValueError:
        return json.loads(ESC.sub(lambda m: m[0] if len(m[0]) > 1 else "\\\\", t), strict=False)


def call(get, path, key, **q):
    u = BASE + path + "?" + urllib.parse.urlencode({"method": "getList", "apiKey": key, "format": "json", "jsonVD": "Y"} | q)
    last = ""
    for i in range(3):
        try:
            return parse(get(u))
        except Unreached:
            raise
        except Exception as e:  # noqa: BLE001
            last = str(e).replace(key, "***") if key else str(e)
            time.sleep(3 * (i + 1))
    return {"err": "net", "errMsg": last[:120]}


def find_tables(get, key, words=WORDS, log=print):
    seen = {}
    for w in words:
        d = call(get, "statisticsSearch.do", key, searchNm=w, resultCount=500, startCount=1)
        if isinstance(d, dict):
            log("찾기 실패", w, d.get("errMsg", ""))
            continue
        for r in d:
            k = (r.get("ORG_ID", ""), r.get("TBL_ID", ""))
            if not all(k) or NOT.search(r.get("TBL_NM", "")) or not TITLE.search(r.get("TBL_NM", "")):
                continue
            row = seen.setdefault(k, {"기관코드": k[0], "기관": r.get("ORG_NM", ""), "표ID": k[1], "표이름": r.get("TBL_NM", ""),
                                      "통계명": r.get("STAT_NM", ""), "주제": r.get("MT_ATITLE", ""), "찾은 낱말": ""})
            if w not in row["찾은 낱말"].split("/"):
                row["찾은 낱말"] = "/".join(x for x in [row["찾은 낱말"], w] if x)
        time.sleep(0.3)
    return list(seen.values())


PRD_CODE = {"년": "Y", "반기": "H", "분기": "Q", "월": "M", "일": "D", "부정기": "IR"}   # 그 밖(2년·3년·5년 등)은 F(다년)

# 최근 10개로는 모자란 표: 월 단위 인구감소지역 생활인구(2024.01~, 연령별이 한 달 856줄이라 45개월까지 4만 셀 안). 2026-12-25
LONG = {"DT_1YL12001E": 45, "DT_1YL12002E": 45}
LONG_MARK = "긴 기간 표"
SPAN = 10   # 한꺼번에 못 받는 긴 표를 나눠 물을 때 한 번에 묻는 달 수


def month_spans(first, last, size=SPAN):
    """'2024.01', '2026.06' → [('202401', '202410'), …]. 달로 읽을 수 없으면 빈 목록"""
    m = [re.fullmatch(r"(\d{4})\D?(\d{2})", str(x or "").strip()) for x in (first, last)]
    if not all(m):
        return []
    a, b = (int(x[1]) * 12 + int(x[2]) - 1 for x in m)
    ym = lambda n: f"{n // 12}{n % 12 + 1:02d}"  # noqa: E731
    return [(ym(i), ym(min(i + size - 1, b))) for i in range(a, b + 1, size)]


def fetch_spans(get, key, base, spans):
    """기간을 나눠 모두 받는다. (줄들, 안 된 까닭). 하나라도 안 되면 빈 줄 — 가운데 달이 빠진 표를 온전한 것처럼 두지 않게"""
    rows = []
    for a, b in spans:
        d = call(get, "Param/statisticsParameterData.do", key, **base, startPrdDe=a, endPrdDe=b)
        if not isinstance(d, list):
            return [], f"{a}~{b} {d.get('err')}:{d.get('errMsg', '')}"[:120]
        rows += d
        time.sleep(0.3)
    return rows, ""


def fetch_table(get, key, org, tbl, log=print):
    """표 정보(주기, 분류 단수)를 먼저 물은 뒤 한 번에 받는다. 셀이 많으면 시점 수를 줄인다. (줄들, 비고)"""
    prd = call(get, "statisticsData.do", key, method="getMeta", type="PRD", orgId=org, tblId=tbl)
    itm = call(get, "statisticsData.do", key, method="getMeta", type="ITM", orgId=org, tblId=tbl)
    if not isinstance(prd, list) or not prd or not isinstance(itm, list):
        e = prd if isinstance(prd, dict) else itm
        return [], f"표 정보: {e.get('err', '')}:{e.get('errMsg', '')}"[:120] if isinstance(e, dict) else "표 정보 없음"
    se = prd[0].get("PRD_SE", "")
    code = PRD_CODE.get(se, "F")
    depth = max([int(x.get("OBJ_ID_SN") or 0) for x in itm] or [0])
    last = ""
    more = [LONG[tbl], 24] if tbl in LONG else []
    why = []   # 긴 기간이 거절된 까닭. 2026-12-26: 까닭 없이 '긴 기간 표'로만 적혀, 열 달치만 받은 연령별 표를 30일 동안 다시 안 물었다
    span = f"{prd[0].get('STRT_PRD_DE', '')}~{prd[0].get('END_PRD_DE', '')}"
    for n in (*more, 10, 3, 1):
        q = {"orgId": org, "tblId": tbl, "itmId": "ALL", "prdSe": code}
        q.update({f"objL{i}": "ALL" for i in range(1, depth + 1)})
        if more and n == SPAN:   # 한꺼번에는 다 거절됨 → 열 달씩 나눠 묻는다
            spans = month_spans(prd[0].get("STRT_PRD_DE"), prd[0].get("END_PRD_DE"))
            rows, bad = fetch_spans(get, key, q, spans) if spans else ([], "기간을 못 읽음")
            if rows:
                return rows, f"주기 {se}({code}), {len(spans)}번에 나눠 받음, 분류 {depth}단, {span}, {LONG_MARK}"
            why.append(f"나눠 받기 {bad or '빈 표'}")
        d = call(get, "Param/statisticsParameterData.do", key, **q, newEstPrdCnt=n)
        if isinstance(d, list):
            tail = f", {LONG_MARK}" if n in more else f", 긴 기간 못 받음({' / '.join(why)})" if more else ""
            return d, f"주기 {se}({code}), 최근 {n}개, 분류 {depth}단, {span}{tail}"
        last = f"{d.get('err')}:{d.get('errMsg', '')}"[:120]
        if n in more:
            why.append(f"{n}개 {last[:40]}")
        if str(d.get("err")) != "31" and n not in more:   # 31 = 4만 셀 넘음 → 시점 수 줄여 다시. 긴 기간은 다른 까닭으로 안 돼도 10개로 다시
            break
    return [], f"주기 {se}({code}), 분류 {depth}단 → {last}"


STATE_COLS = ["기관코드", "표ID", "표이름", "받은날", "줄", "상태", "비고", "다시볼날"]
KEEP = ["PRD_DE", "PRD_SE", "C1", "C1_NM", "C2", "C2_NM", "C3", "C3_NM", "C4", "C4_NM", "ITM_ID", "ITM_NM", "UNIT_NM", "DT", "LST_CHN_DE"]


def whole(note):
    """긴 기간으로 받은 표인가. 12-25 에 열 달치만 받고도 '긴 기간 표'라고 적은 줄은 아니다."""
    return LONG_MARK in note and "최근 10개" not in note


def load(p):
    return list(csv.DictReader(open(p, encoding="utf-8-sig"))) if os.path.exists(p) else []


def save(p, rows, cols):
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


GONE = "표 정보: 30:"   # KOSIS 오류 30 = 데이터가 존재하지 않습니다
WITHDRAWN = "원천에서 사라짐"


def withdrawn(note, day):
    """'원천에서 사라짐(날짜 확인), 앞서 받은 표를 둠 / 앞 비고'. 처음 안 날을 지킨다"""
    note = str(note or "")
    if note.startswith(WITHDRAWN):
        return note
    return f"{WITHDRAWN}({day.isoformat()} 확인), 앞서 받은 표를 둠" + (f" / {note}" if note and GONE not in note else "")


def healed(out, k):
    """받아 둔 표 파일의 줄 수. 없으면 0"""
    return len(load(os.path.join(out, "tables", f"{k[0]}_{k[1]}.csv")))


def heal(out, state, today):
    """2027-01-01: 해양관광 표 다섯이 원천에서 사라지자 받아 둔 표가 있는데도 '실패'·0줄로 적혔다 → 파일이 남아 있으면 되돌린다. 되돌린 수를 준다"""
    n = 0
    for k, s in state.items():
        if s.get("상태") == "실패" and GONE in str(s.get("비고")) and (rows := healed(out, k)):
            s.update({"상태": "성공", "줄": rows, "비고": withdrawn(s.get("비고"), today)})
            n += 1
    return n


def run(out=OUT, key=None, get=http_get, minutes=60, today=None, log=print, refind_days=30):
    key = key or os.environ.get("KOSIS_KEY", "")
    today = today or dt.date.today()
    get, t0 = watch_reach(get), time.time()   # 시간 예산은 표 찾기까지 더해 센다
    os.makedirs(os.path.join(out, "tables"), exist_ok=True)
    try:
        return _run(out, key, get, minutes, today, log, refind_days, t0)
    except Unreached as e:   # 표를 찾다가 안 닿음 → 앞서 적어 둔 것을 하나도 바꾸지 않는다
        log(f"::warning::KOSIS 에 안 닿아 그만둠(앞 결과 그대로): {e}")
        return None


def _run(out, key, get, minutes, today, log, refind_days, t0):
    tp = os.path.join(out, "tables.csv")
    tables = load(tp)
    cols = ["기관코드", "기관", "표ID", "표이름", "통계명", "주제", "찾은 낱말"]
    if not tables:
        tables = find_tables(get, key, log=log)
        save(tp, tables, cols)
    else:   # 낱말을 새로 더했으면 그 낱말만 찾아 덧붙인다(2026-12-01 지방재정 낱말)
        used = {w for t in tables for w in (t.get("찾은 낱말") or "").split("/") if w}
        new_words = [w for w in WORDS if w not in used]
        fp = os.path.join(out, "_found.json")   # 스스로 넓히기(2026-12-04): 30일마다 모든 낱말로 다시 찾아 새로 생긴 표를 덧붙인다
        last = json.load(open(fp, encoding="utf-8")).get("찾은날", "") if os.path.exists(fp) else ""
        try:
            stale = (today - dt.date.fromisoformat(last)).days >= refind_days
        except ValueError:
            stale = True
        if stale:
            new_words = list(WORDS)
        if new_words:
            have = {(t["기관코드"], t["표ID"]) for t in tables}
            add = [t for t in find_tables(get, key, words=new_words, log=log) if (t["기관코드"], t["표ID"]) not in have]
            if add:
                tables += add
                save(tp, tables, cols)
                log(f"  새 낱말로 표 {len(add)}개 더함")
        if stale:   # 다 찾은 뒤에 적는다(안 닿아 못 찾은 날을 '찾은날'로 적으면 30일 동안 다시 안 찾음)
            with open(fp, "w", encoding="utf-8") as f:
                json.dump({"찾은날": today.isoformat()}, f, ensure_ascii=False)
    near = {}
    have = {(t["기관코드"], t["표ID"]) for t in tables}   # 골라 넣는 표: 아직 없는 것만 묻고, 못 찾은 지표는 다음 실행에 다시 찾는다
    add = [dict(t) for t in FIXED if (t["기관코드"], t["표ID"]) not in have]
    add += [t for t in find_region(get, key, region_left(tables), log=log, near=near) if (t["기관코드"], t["표ID"]) not in have]
    if add:
        tables += add
        save(tp, tables, cols)
        log(f"  골라 넣은 표 {len(add)}개 더함")
    missing = region_left(tables)
    if missing:
        log("::warning::못 찾은 e-지방지표:", ", ".join(missing))
    sp = os.path.join(out, "_state.csv")
    state = {(r["기관코드"], r["표ID"]): r for r in load(sp)}
    if n := heal(out, state, today):
        log(f"  원천에서 사라졌지만 받아 둔 표 {n}개를 '성공'으로 되돌림")
    done_now, stop = 0, ""
    # 한 번도 안 받은 표부터(2026-12-31): 목록 맨 끝에 더한 새 표가, 30일이 지나 다시 받을 표 수천 개 뒤에 서서 70분짜리 실행을 거듭해도 차례가 안 왔다
    for t in sorted(tables, key=lambda t: (t["기관코드"], t["표ID"]) in state):
        k = (t["기관코드"], t["표ID"])
        s = state.get(k)
        if s and s.get("받은날") and (today - dt.date.fromisoformat(s["받은날"])).days < refind_days \
                and (k[1] not in LONG or s["받은날"] == today.isoformat() or whole(s.get("비고") or "")):  # 다시 받을 때 아님(긴 기간으로 아직 못 받은 표는 하루 한 번 다시)
            continue
        if s and (s.get("다시볼날") or "") > today.isoformat():
            continue
        if time.time() - t0 > minutes * 60:
            break
        try:
            rows, note = fetch_table(get, key, *k, log=log)
        except Unreached as e:   # 받은 것까지만 적고 끝낸다. 이 표의 앞 기록은 그대로
            stop = f"KOSIS 에 안 닿음: {e}"
            log(f"::warning::{stop} → 여기까지 받은 {done_now}개만 적음")
            break
        if not rows and "net:" in note and s and s.get("상태") == "성공":   # 받아 둔 표를 망 문제로 '실패'라 적지 않는다(파일은 그대로 있음)
            s["다시볼날"] = (today + dt.timedelta(days=AGAIN)).isoformat()
            continue
        if not rows and GONE in note and s and s.get("상태") == "성공":   # 원천이 표를 내림. 받아 둔 표는 그대로 있으니 '실패'·0줄로 적지 않는다
            s.update({"받은날": today.isoformat(), "비고": withdrawn(s.get("비고"), today), "다시볼날": ""})
            done_now += 1
            continue
        if rows:
            save(os.path.join(out, "tables", f"{k[0]}_{k[1]}.csv"), rows, [c for c in KEEP if any(c in r for r in rows)])
        state[k] = {"기관코드": k[0], "표ID": k[1], "표이름": t["표이름"], "받은날": today.isoformat(), "줄": len(rows), "상태": "성공" if rows else "실패", "비고": note}
        done_now += 1
        if done_now % 50 == 0:   # 중간에 멈춰도 받은 것을 다시 묻지 않게
            save(sp, list(state.values()), STATE_COLS)
        time.sleep(0.3)
    save(sp, list(state.values()), STATE_COLS)
    left = sum(1 for t in tables if (t["기관코드"], t["표ID"]) not in state)
    ok = sum(1 for s in state.values() if s["상태"] == "성공")
    old = sum(1 for s in state.values() if s.get("받은날") and (today - dt.date.fromisoformat(s["받은날"])).days >= refind_days)
    meta = {"자료": "KOSIS 문화 분야 통계표(찾은 낱말: " + ", ".join(WORDS) + ")", "원천": "https://kosis.kr/openapi/",
            "호출": [BASE + "statisticsSearch.do", BASE + "Param/statisticsParameterData.do"], "수집일": today.isoformat(),
            "기준일": "표마다 최근 10개 시점(셀이 많으면 3·1개, 인구감소지역 생활인구는 45개월까지)", "이용조건": "KOSIS 공유서비스 이용약관(출처: 통계청 KOSIS, 작성기관 표시)",
            "골라 넣은 표": [t["표이름"] for t in tables if t.get("찾은 낱말") in ["골라 넣음", *REGION]], "못 찾은 e-지방지표": missing, "원천이 대신 준 표": near,
            "상태": "일부" if left or missing else "성공", "통계표": len(tables), "받은 표": ok, "실패 표": len(state) - ok, "원천에서 사라진 표": sum(1 for s in state.values() if str(s.get("비고")).startswith(WITHDRAWN)), "남은 표": left, "다시 받을 때가 지난 표": old, "이번에 받은 표": done_now, "멈춘 까닭": stop}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"KOSIS 표 {len(tables)} 중 받음 {ok}, 실패 {len(state) - ok}, 남음 {left}, 다시 받을 때가 지난 표 {old}")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--minutes", type=int, default=60); a = ap.parse_args()
    run(minutes=a.minutes)
