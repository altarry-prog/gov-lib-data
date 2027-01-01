"""문화·도서관 공개 API 묶음 수집기. 시군구 단위 비교에 쓰도록 목록(공공시설)과 집계(업소)를 남긴다.

원칙(CLAUDE.md):
- 인증키는 환경변수로만. 응답·로그·파일에 키를 남기지 않는다(오류 문구도 가린다).
- 전화번호·개인 이름·이메일 칸은 버린다. 좌표는 catalog/coord_public.json 에 적은 공공시설 줄만 남긴다(2026-12-15). 인허가 업소는 목록을 남기지 않고 시군구별 개수만 남긴다.
- 결과마다 meta.json(원천 주소·수집일·건수·필드 이름·이용조건)을 붙인다.
- 처음 보는 응답 구조는 data/_probe/<id>.json 에 필드 이름만 남겨 다음 수정에 쓴다.

사용: python3 collectors/culture_api.py run [--only id1,id2] [--max-pages N]
"""
import gzip
import argparse
import contextlib
import csv
import functools
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import personal  # noqa: E402

ROOT = "data"
TODAY = dt.date.today()
# 2026-12-15: 칸 규칙을 셋(연락처·좌표·사람 이름)으로 나눔. DROP 은 예전처럼 셋 모두(기본은 좌표도 뺌).
# 좌표는 catalog/coord_public.json 에 적은 공공시설 목록의 공공시설 줄에서만 남긴다(사용자 결정, clean_row(coord=True)).
_CONTACT = r"tel|tlphn|tlno|phone|fax|전화|팩스|연락처|contact|mail|이메일|(?:휴대폰|핸드폰)(?!\s*충전)|電話|电话|傳眞|传真"
_COORD = (r"lat|lon|lng|위도|경도|mapx|mapy|좌표|crd|wgs84|logt$|_x$|_y$|^x$|^y$|lot$|_lat$|^lat$|geo_|coordinat|adresl[ao]$|lttd|lgtd|logitude|gps_?[xy]$|^[xy](cnts|dnts)$|_la$|_lo$|^la$|^lo$|[緯经経纬]度|^(?:the_)?geom(?:etry)?$|^wkt$")
_PERSON = (r"rprsv|re?prsntv|delegatee|reprsntcoach|head_officer|ins_officer|teacherNm|staffnm|^nttCn1$|대표자|ceo|owner|담당자|관리자명|소유자|보유자|ledr_nm|leader|설립자|관장명|"
           r"^\ufeff?\s*이름\s*$|인명|instrctr|강사|성명|작성자|등록자|신청자|기안자|저자명|^author|writer|personNm|psnNm|chrgr|charger|cttpc")   # 사람 이름 칸(ledr_nm·설립자: 12-06 점검, 경기 작은도서관 TBGGIBLLBR 설립자 이름 323줄)
DROP = re.compile(f"({_CONTACT}|{_COORD}|{_PERSON})", re.I)
COORD_COL = re.compile(f"({_COORD})", re.I)
PERSONAL = re.compile(f"({_CONTACT}|{_PERSON})", re.I)   # 좌표를 남겨도 늘 빼는 칸
ADDR_KEYS = ("ROAD_NM_ADDR", "LOTNO_ADDR", "rdnmadr", "lnmadr", "addr1", "address", "ADRES", "adres", "addr",
             "instAddr", "ADDRESS", "FCLTY_ROAD_NM_ADDR", "EDC_RDNMADR", "EDC_LNMADR", "faci_road_addr", "faci_addr", "소재지도로명주소", "소재지지번주소", "주소", "도로명주소", "지번주소",
             "INSTT_NM")   # 마지막 수단: 기관 이름이 "전남광주통합특별시 화순군"처럼 지역으로 시작할 때
SIDO_KEYS = ("ctprvnNm", "sido", "sidonm", "ctprvn_nm", "CTPRV_NM", "ctpvNm", "addr_ctpv_nm", "areaNm", "CTPV_NM", "CTPRVN_NM", "areaNm", "시도명", "시도")
SGG_KEYS = ("signguNm", "sggNm", "gungu", "gugunnm", "signgu_nm", "SGG_NM", "lclgvNm", "addr_cpb_nm", "SGG_NM", "LCLGV_NM", "SIGNGU_NM", "CODE_VALUE", "sigunguNm", "시군구명", "시군구")
LICENSE = "각 원천 기관 이용조건(공공데이터포털 이용허락범위·공공누리)을 따른다"

DG = "https://apis.data.go.kr"
JOBS = [
    # 전국문화기반시설총람(한국문화정보원, 15125097): 공공시설 목록
    *[{"id": f"chongram-{k}", "name": f"문화기반시설총람 {n}", "kind": "facility", "key": "DATA_GO_KR_KEY",
       "url": f"{DG}/B553457/rgnCltrFcltExmnv1/{op}", "params": {"resultType": "json", "instNm": ""},
       "year_param": "pblshYr", "page": ("pageNo", "numOfRows", 1000), "src": "https://www.data.go.kr/data/15125097/openapi.do"}
      for k, n, op in [("lib", "공공도서관", "clifLbrryv1"), ("natlib", "국립도서관", "clifNtnLbrryv1"),
                       ("museum", "박물관", "clifMsmv1"), ("gallery", "미술관", "clifArglv1"),
                       ("lvcl", "생활문화센터", "clifLvclCntrv1"), ("arts-hall", "문예회관", "clifClcnv1"),
                       ("culture-center", "지방문화원", "clifLclcv1"), ("culture-house", "문화의집", "clifClhsv1"),
                       ("foundation", "지역문화재단", "clifLcclFndtv1"), ("literature", "문학관", "clifLtrm1")]],
    # 행정안전부 문화 인허가(2025-11 신규, 매일 갱신): 업소는 개수만
    *[{"id": f"license-{k}", "name": f"인허가 {n}", "kind": "business", "key": "DATA_GO_KR_KEY",
       "url": [f"{DG}/1741000/{s}/info" for s in slugs], "params": {"returnType": "json"},
       "page": ("pageNo", "numOfRows", 100), "max_pages": 2000, "src": f"https://www.data.go.kr/data/{pk}/openapi.do"}
      for k, n, slugs, pk in [("film-screening", "영화상영업", ["film_screenings"], 15154857),
                              ("movie-theater", "영화상영관", ["movie_theaters"], 15154848),
                              ("museum-gallery", "박물관·미술관", ["museums_and_art_galleries"], 15155146),
                              ("local-culture-center", "지방문화원", ["local_culture_centers"], 15155246),
                              ("karaoke", "노래연습장업", ["karaoke_rooms"], 15155135),
                              ("arts-corp", "문화예술법인", ["cultural_art_corporations"], 15155142),
                              ("performance-hall", "공연장", ["performance_halls", "performance_venues", "theaters"], 15154966),
                              ("tour-performance", "관광공연장업", ["tourist_performance_halls", "tourism_performance_halls",
                                                               "tourist_performance_venues"], 15154970)]],
    {"id": "nl-libraries", "name": "국립중앙도서관 도서관 정보", "kind": "facility", "key": "DATA_GO_KR_KEY",
     "url": f"{DG}/1371029/LibraryInformationService/getLibraryList", "params": {"type": "json"},
     "page": ("pageNo", "numOfRows", 1000), "max_pages": 2000, "src": "https://www.data.go.kr/data/15154373/openapi.do"},
    {"id": "sports-facilities", "name": "공공체육시설(국민체육진흥공단)", "kind": "facility", "key": "DATA_GO_KR_KEY",
     "url": f"{DG}/B551014/SRVC_SFMS_FACIL_INFO/TODZ_SFMS_FACIL_INFO", "params": {"resultType": "json"},
     "page": ("pageNo", "numOfRows", 1000), "src": "https://www.data.go.kr/data/15107764/openapi.do"},
    {"id": "arte-groups", "name": "문화예술교육 자원지도 단체", "kind": "facility", "key": "DATA_GO_KR_KEY",
     "url": f"{DG}/B551463/arteApiService/getGroupInfo", "params": {"resultType": "json"},
     "page": ("pageNo", "numOfRows", 1000), "src": "https://www.data.go.kr/data/15140200/openapi.do"},
    {"id": "reading-rooms", "name": "공공도서관 열람실(전국 통합)", "kind": "facility", "key": "DATA_GO_KR_KEY",
     "url": f"{DG}/B551982/plr_v2/info_v2", "params": {"type": "json"},
     "page": ("pageNo", "numOfRows", 1000), "src": "https://www.data.go.kr/data/15142580/openapi.do"},
    {"id": "tour-culture-venues", "name": "관광정보 문화시설(TourAPI)", "kind": "facility", "key": "DATA_GO_KR_KEY",
     "url": f"{DG}/B551011/KorService2/areaBasedList2",
     "params": {"_type": "json", "MobileOS": "ETC", "MobileApp": "govlibdata", "contentTypeId": "14", "arrange": "A"},
     "page": ("pageNo", "numOfRows", 1000), "src": "https://www.data.go.kr/data/15101578/openapi.do"},
    {"id": "tour-festivals", "name": "관광정보 축제공연행사(TourAPI)", "kind": "facility", "key": "DATA_GO_KR_KEY",
     "url": f"{DG}/B551011/KorService2/areaBasedList2",
     "params": {"_type": "json", "MobileOS": "ETC", "MobileApp": "govlibdata", "contentTypeId": "15", "arrange": "A"},
     "page": ("pageNo", "numOfRows", 1000), "src": "https://www.data.go.kr/data/15101578/openapi.do"},
    {"id": "tour-visitors", "name": "기초지자체 방문자 수(최근 30일 합)", "kind": "series", "key": "DATA_GO_KR_KEY",
     "url": f"{DG}/B551011/DataLabService/locgoRegnVisitrDDList",
     "params": {"_type": "json", "MobileOS": "ETC", "MobileApp": "govlibdata",
                # 2026-12-24: 원천이 한 달쯤 늦게 올려, 33일 전부터 물으면 나흘 치만 왔다(시군구 269 × 구분 3 × 4일 = 3,228줄).
                #   → 넉넉히 물어 받은 날 가운데 마지막 30일만 더한다(series_table)
                "startYmd": (TODAY - dt.timedelta(days=80)).strftime("%Y%m%d"),
                "endYmd": (TODAY - dt.timedelta(days=4)).strftime("%Y%m%d")},
     "page": ("pageNo", "numOfRows", 1000), "src": "https://www.data.go.kr/data/15101972/openapi.do"},
    {"id": "seoul-libraries", "name": "서울시 공공도서관", "kind": "facility", "key": "SEOUL_KEY",
     "url": "http://openapi.seoul.go.kr:8088/{key}/json/SeoulPublicLibraryInfo/{start}/{end}/", "seoul": True,
     "src": "https://data.seoul.go.kr"},
    {"id": "kopis-venues", "name": "공연시설(KOPIS)", "kind": "facility", "key": "KOPIS_KEY", "xml": True,
     "url": "https://www.kopis.or.kr/openApi/restful/prfplc", "keyparam": "service", "params": {},
     "page": ("cpage", "rows", 100), "src": "https://www.kopis.or.kr/por/cs/openapi/openApiInfo.do"},
    # 문화공공데이터광장(한국문화정보원): 키는 API마다 메일로 따로 발급. 호출 주소는 원천 안내 화면(swagger)에서 확인(2026-11-26)
    # 독립·중고서점은 민간 업소라 시군구 개수만 남긴다(2026-11-26, 공개 저장소 원칙). 보도자료는 목록.
    *[{"id": k, "name": n, "kind": kind, "key": env,
       "url": [f"https://api.kcisa.kr/openapi/{api}/request", f"https://api.kcisa.kr/{api}/request"],
       "params": {}, "page": ("pageNo", "numOfRows", 1000),
       "src": f"https://www.culture.go.kr/data/openapi/openapiView.do?id={pid}"}
      for k, n, env, pid, api, kind in [("indie-bookstores", "전국 독립서점", "KCISA_BOOKSTORE_KEY", 623, "API_CIA_089", "business"),
                                        ("used-bookstores", "전국 중고서점", "KCISA_USEDBOOK_KEY", 547, "API_CNV_045", "business"),
                                        ("mcst-press", "문체부 및 소속기관 보도자료", "KCISA_PRESS_KEY", 549, "API_CNV_046", "facility")]],
]
for _j in JOBS:
    if _j["id"] == "mcst-press":
        _j["skip_pages"] = True   # 2026-12-11: 6쪽 시간 초과 세 번 연속 — 끊긴 쪽만 건너뛴다
        # 2026-12-14: 1,000건 쪽은 응답이 커서 4쪽부터 시간 초과(141,046건 중 100건) → 100건 쪽으로 작게, 쪽 수 한도는 늘림,
        # 끊긴 쪽이 다섯 번 연달아일 때만 멈춤
        _j["page"] = ("pageNo", "numOfRows", 100)
        _j["max_pages"] = 1500
        _j["skip_max"] = 5
        # 2026-12-15: 그래도 35분에 27쪽(2,700건)만 받혀 매번 같은 곳에 머묾(1,411쪽) → 멈춘 쪽부터 이어받고 앞서 받은 줄과 합친다.
        # 작업 시간도 150분(워크플로 timeout 160m)으로. 같은 글은 localId·url 로 한 번만 남긴다
        _j["resume"] = True
        _j["uid"] = ("localId", "url")
        _j["budget_min"] = 150
        _j["slow"] = True   # 2026-12-24: 1,261쪽에서 60초 시간 초과가 되풀이 → 기다림을 늘려 가며 묻는다(press_get)


def http_get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "gov-lib-data", "Accept": "application/json, */*"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if attempt == 4:
                raise
            time.sleep(5 * (attempt + 1))


def slow_get(url, timeouts=(60, 120, 180, 240), tries=5, wait=30, get=None, sleep=time.sleep):
    """느린 원천용(2026-12-24). 시간 초과면 다음에는 더 오래 기다린다.
    kcisa-131 이 850쪽 뒤에서 60초씩 다섯 번을 모두 채우고 끊기기를 네 번 되풀이했고(같은 60초로는 몇 번을 물어도 같다),
    182 는 한 쪽에 106초(첫 물음이 60초에 끊기고 다시 물어 받는 만큼)가 걸렸다. 한 쪽에 쓰는 시간은 앞과 같게 11분 안.
    429·5xx 는 wait 초씩 늘려 쉬고, 404(주소가 틀림)는 짧게 세 번만."""
    get = get or _get_once
    slow = 0
    for i in range(tries):
        try:
            return get(url, timeout=timeouts[slow])
        except Exception as e:  # noqa: BLE001
            timed_out = "timed out" in str(e).lower()
            missing = getattr(e, "code", None) == 404
            slow += timed_out
            if i == tries - 1 or slow >= len(timeouts) or (missing and i >= 2):
                raise
            sleep(10 if timed_out else 5 if missing else wait * (i + 1))


def _get_once(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "gov-lib-data", "Accept": "application/json, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def press_get(url):
    """mcst-press: 한 쪽에 6분 남짓까지만(작업 150분 + 마지막 한 쪽이 워크플로의 160분 한도를 넘지 않게)."""
    return slow_get(url, timeouts=(60, 120, 180))


def redact(text, key):
    if not key:
        return text
    return text.replace(key, "***").replace(urllib.parse.quote(key, safe=""), "***")


# 응답 봉투(자료가 아닌 머리·몸통) 칸. 칸이 이것뿐인 묶음은 자료 줄이 아니다(소문자로 비교)
ENVELOPE = {"items", "item", "numofrows", "pageno", "resultcode", "resultmsg", "totalcount", "header", "body",
            # 2026-12-23: 기관마다 다른 쪽·전체 건수 이름(괴산 totCnt, 계룡 totalRows, 문화정보원 reseultCode …)
            "reseultcode", "pageindex", "firstindex", "pageunit", "perpage", "currentpage", "startpage", "pagesize", "page",
            "totcnt", "totalcnt", "totalrows", "totalpage", "totalpages", "datatype", "responsetime"}
# 오류 봉투 칸. 2026-12-23: DATABASE ERROR·인증실패 같은 오류 답을 자료 1건으로 세고 '성공'으로 남긴 기능이 17개 있었다
ERROR_KEYS = {"errmsg", "returnauthmsg", "returnreasoncode", "returncode", "resultmessage", "errorcode", "errormsg", "errormessage"}
OKMSG = re.compile(r"^(?:ok|success|정상.*|normal.*|성공.*)\W*$", re.I)
NODATA = re.compile(r"NO_?\s?DATA|데이터\s*없|자료\s*없|결과가?\s*없", re.I)
HARD_ERROR = re.compile(r"LIMIT|EXCEED|초과|DATABASE.ERROR|HTTP_ERROR|SERVICE_KEY|SERVICETIME|인증", re.I)


def filled_keys(row):
    """값이 있는 칸 이름(소문자)."""
    return {str(k).lower() for k, v in row.items() if v not in (None, "", [], {}) and str(v).strip()}


def envelope_only(row):
    """자료 없이 봉투(머리글·쪽 정보·오류) 칸만 있는 묶음인가. 값이 하나도 없는 줄도 자료로 치지 않는다."""
    return isinstance(row, dict) and filled_keys(row) <= ENVELOPE | ERROR_KEYS


def error_text(rows):
    """봉투에 적힌 오류 문구(정상이면 빈 글)."""
    out = []
    for r in rows:
        low = {str(k).lower(): str(v).strip() for k, v in r.items() if v not in (None, "")}
        msg = [low[k] for k in ("errmsg", "returnauthmsg", "resultmsg", "resultmessage", "errormsg", "errormessage") if low.get(k)]
        code = [low[k] for k in ("returnreasoncode", "resultcode", "reseultcode", "returncode", "errorcode") if low.get(k)]
        if msg and not all(OKMSG.match(m) for m in msg):
            out += [x for x in code + msg if x not in out]
    return " ".join(out)[:200]


def _nested_item(el):
    """<item> 안에 사진 목록처럼 겹친 칸이 있는 줄(2026-12-23 충주: 본문은 버려지고 안쪽 imgUrl 만 줄이 됐다). 아니면 None."""
    kids = list(el)
    leaf = {k.tag: (k.text or "").strip() for k in kids if len(k) == 0}
    if str(el.tag).lower() not in ("item", "row") or len(leaf) < 2 or len(leaf) == len(kids) or envelope_only(leaf):
        return None
    if any(str(x.tag).lower() in ("item", "row") for x in el.iter() if x is not el):
        return None
    return {**leaf, **{k.tag: " | ".join(t.strip() for t in k.itertext() if t.strip()) for k in kids if len(k)}}


def xml_items(text):
    """XML 안의 줄. 머리글(resultCode …)·쪽 정보 묶음은 자료 줄이 있으면 뺀다(2026-12-23: 104개 폴더에 512줄이 섞여 있었다).
    자료가 없으면 봉투를 그대로 돌려준다(부르는 쪽이 오류 문구를 읽게)."""
    root = ET.fromstring(text)
    out, inside = [], set()
    for el in root.iter():
        if el in inside:
            continue
        kids = list(el)
        if kids and all(len(k) == 0 for k in kids) and len(kids) >= 2:
            out.append({k.tag: (k.text or "").strip() for k in kids})
        elif kids and (row := _nested_item(el)):
            out.append(row)
            inside.update(x for x in el.iter() if x is not el)
    return [r for r in out if not envelope_only(r)] or out


TOTAL_TAGS = {"totalcount", "total_count", "list_total_count", "totalcnt", "totcnt", "totalrows"}


def xml_total(text):
    """XML 봉투에 적힌 전체 건수. 자료 줄 속 칸은 보지 않는다. 없거나 0이면 None."""
    for el in ET.fromstring(text).iter():
        leaf = {k.tag: (k.text or "").strip() for k in el if len(k) == 0}
        for k, v in leaf.items():
            if str(k).lower() in TOTAL_TAGS and v.isdigit() and (envelope_only(leaf) or len(leaf) < len(el)):
                return int(v) or None
    return None


CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)


def bare(row):
    """JSON 값 안에 글자로 남은 '<![CDATA[…]]>' 껍데기를 벗긴다(2027-01-02: 국고보조금 78,220줄의 금액·연도가
    숫자로 읽히지 않았다). XML 은 읽을 때 저절로 벗겨진다."""
    if not isinstance(row, dict) or not any(isinstance(v, str) and "<![CDATA[" in v for v in row.values()):
        return row
    return {k: CDATA.sub(r"\1", v).strip() if isinstance(v, str) else v for k, v in row.items()}


def real_rows(items):
    """[{"item": {...}}] 처럼 한 겹 싸인 줄은 풀고, 쪽 전체가 빈 줄이면 자료 없음([])으로 본다."""
    out = []
    for it in items:
        if isinstance(it, dict) and len(it) == 1 and str(next(iter(it))).lower() in ("item", "row"):
            v = next(iter(it.values()))
            if isinstance(v, dict):
                it = v
            elif isinstance(v, list):
                out += [x for x in v if isinstance(x, dict)]
                continue
        out.append(it)
    out = [bare(x) for x in out]
    return out if any(filled_keys(x) for x in out) else []


def find_items(obj):
    """응답 안에서 가장 큰 '사전들의 목록'을 찾는다(기관마다 구조가 달라서)."""
    best = []

    def walk(o):
        nonlocal best
        if isinstance(o, list):
            if o and all(isinstance(x, dict) for x in o) and len(o) > len(best):
                best = o
            for x in o:
                walk(x)
        elif isinstance(o, dict):
            vals = list(o.values())
            if o and all(isinstance(v, (str, int, float, type(None))) for v in vals) and not best:
                pass
            for v in vals:
                walk(v)
    walk(obj)
    if not best and isinstance(obj, dict):
        # item 이 하나뿐이라 사전으로 오는 경우
        for k in ("item", "row", "items"):
            def dig(o):
                if isinstance(o, dict):
                    if k in o and isinstance(o[k], dict):
                        return [o[k]]
                    for v in o.values():
                        r = dig(v)
                        if r:
                            return r
                return None
            r = dig(obj)
            if r:
                return r
    return best


def total_count(obj):
    m = re.search(r'"(?:totalCount|total_count|list_total_count|totalCnt)"\s*:\s*"?(\d+)', json.dumps(obj, ensure_ascii=False))
    if m:
        return int(m.group(1))

    def outside(o):   # 2026-12-23: totCnt·totalRows(괴산·계룡). 자료 칸 이름일 수도 있어 목록 바깥(봉투)에서만 찾는다
        for k, v in o.items():
            if str(k).lower() in ("totcnt", "totalrows") and str(v).isdigit():
                return int(v) or None
        return next((n for n in (outside(v) for k, v in o.items() if isinstance(v, dict) and k not in ("item", "row")) if n), None)
    return outside(obj) if isinstance(obj, dict) else None


SIDO_SHORT = {"서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시", "광주": "광주광역시",
              "대전": "대전광역시", "울산": "울산광역시", "세종": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도",
              "충북": "충청북도", "충남": "충청남도", "전북": "전북특별자치도", "전남": "전라남도", "경북": "경상북도",
              "경남": "경상남도", "제주": "제주특별자치도"}


def region_of(row):
    row = {**{str(k).lower(): v for k, v in row.items()}, **row}   # 칸 이름 대소문자 상관없이(포털 파일 받기는 대문자)
    sido = next((str(row.get(k) or row.get(k.lower())).strip() for k in SIDO_KEYS if row.get(k) or row.get(k.lower())), "")
    sgg = next((str(row.get(k) or row.get(k.lower())).strip() for k in SGG_KEYS if row.get(k) or row.get(k.lower())), "")
    if not (sido and sgg):
        addr = next((str(row.get(k) or row.get(k.lower())).strip() for k in ADDR_KEYS if row.get(k) or row.get(k.lower())), "")
        addr = re.sub(r"^\s*[\(\[]?\d{5}[\)\]]?\s*", "", addr)   # 앞에 붙은 우편번호 "(12345)" 떼기
        toks = addr.replace("(", " ").split()
        if toks:
            sido = sido or toks[0]
            if not sgg and len(toks) > 1:
                sgg = toks[1]
                # 시 아래 구가 있으면 시 이름으로 묶는다(예: 부천시 원미구 → 부천시)
    for short, full in SIDO_SHORT.items():
        if sido.startswith(short):
            sido = full if len(sido) <= len(short) + 1 else sido
            break
    return sido, sgg


KEEP = re.compile(r"^lon_?(co|daycnt)$|^NLON_|(?:강사|담당자|대표자|소유자|보유자|신청자|등록자)\s*(?:수|인원)(?:\s*\([^)]*\))?$", re.I)   # 대출 가능 권수·일수(LON_CO, LON_DAYCNT)는 좌표가 아님.
# NLON_(국립중앙도서관 도서관 정보의 칸 앞머리: 도서관 유형·개관 시간 등)도 좌표가 아님. '예방강사 수' 처럼 센 수도 사람 이름이 아님(2026-12-15, "lon" 에 걸려 다 빠졌었음)


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<![0-9])(?:0(?:2|[3-6][1-5]|1[016789]|70|50[0-9]?)[-.)\s]{0,2}[0-9]{3,4}[-.\s]{1,2}[0-9]{4}|1(?:5|6|8)[0-9]{2}-(?!(?:1[5-9][0-9]|20[0-2])[0-9](?![0-9]))[0-9]{4}|010[2-9][0-9]{7})(?![0-9])")   # 2026-12-23: 붙여 쓴 휴대전화도. '1840-1923' 같은 생몰년은 대표번호가 아니다


# 나라 번호를 붙인 전화(+82-41-332-0000, 82)2-000-0000)와 수신자 부담 전화(080)(2026-12-28: 코리아넷 행사 정보 한 표에 8천 개가 남아 있었음. 같은 날 저녁 "+ 82 51-…" 처럼 띄어 쓴 것도). 080 뒤가 19xx·20xx 면 도서 번호라 뺀다
_AREA = r"\(?0?\)?\s?(?:2|[3-6][1-5]|1[016789]|70)"
_D = r"\-.\s\u2010-\u2015\u2212\uff0d"   # 나라 번호 뒤에서는 긴 줄표·전각 줄표·&ndash; 로 이은 것도(2026-12-28)
PHONE_MORE = re.compile(rf"(?<![0-9])(?:\+\s?82[{_D})]{{0,3}}(?:{_AREA}[{_D})]{{0,3}})?[0-9]{{3,4}}(?:&[nm]dash;|[{_D}]{{0,3}})[0-9]{{4}}|82[-.)]{{1,2}}\s?{_AREA}[-.)\s]{{1,3}}[0-9]{{3,4}}[-.\s]{{1,2}}[0-9]{{4}}|"
                        r"080[-.)]\s?(?!(?:19|20)[0-9]{2}[-.\s])[0-9]{3,4}[-.\s]{1,2}[0-9]{4})(?![0-9])")
# 줄표 앞뒤를 띄우거나 긴 줄표로 이은 국내 전화(02) 0000 – 0000, 032 - 000 - 0000)(2026-12-29: 코리아넷 행사 정보에 둘이 남아 있었음). '0.02 1990 – 2000' 같은 해의 범위는 뺀다
PHONE_DASH = re.compile(r"(?<![0-9.,])\(?0(?:2|[3-6][1-5]|1[016789]|70|50[0-9]?)\)?\s?[-.)\u2010-\u2015\u2212\uff0d]?\s?(?!(?:19|20)[0-9]{2}\s?[^0-9\s]\s?(?:19|20)[0-9]{2})[0-9]{3,4}\s?(?:&[nm]dash;|[-\u2010-\u2015\u2212\uff0d])\s?[0-9]{4}(?![0-9])")
SCRUB_VER = "2026-12-31"   # 위 규칙을 넓힌 날. file_bulk 가 catalog/file_rescrub.txt 의 이미 공개된 표를 이 판으로 한 번 다시 지운다


# 주민등록번호 꼴(태어난 날과 맞고, 붙임표가 있는 것만). 법인번호는 앞 두 자리가 11~28 이라 태어난 해와 겹치지 않는 범위만 본다(2026-12-23, 저작권 등록부 글 속에 있음)
_DAY = r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])"
RRN = re.compile(rf"(?<![0-9-])(?:[3-9][0-9]{_DAY}\s?-\s?[1256]|0[0-9]{_DAY}\s?-\s?[3478])[0-9*]{{6}}(?![0-9-])")


# 입금 계좌(2026-12-31: 강좌 안내 글 속 강사 개인 계좌와 예금주 이름. culture-files 두 표에서 손으로 지웠으나 다시 받으면 되살아남).
# 은행 이름이나 '계좌' 바로 뒤의, 줄표가 둘 넘고 숫자가 열~열다섯인 번호만. 날짜와 0 으로 시작하는 전화 꼴은 아니다. 이름은 그 번호에 붙은 석 자만
_BANK = r"(?:농협|축협|수협|신협|새마을금고|우체국|(?:카카오|케이|토스)뱅크|(?:국민|신한|우리|하나|기업|부산|대구|경남|광주|전북|제주|제일|산업|씨티|아이엠)은행|계좌(?:번호)?)"
ACCOUNT = re.compile(r"(?<![0-9-])[0-9]{2,6}(?:\s?-\s?[0-9]{1,8}){2,4}\*{0,4}(?![0-9-])")
_BEFORE = re.compile(rf"{_BANK}[^\n0-9]{{0,20}}$")
_NAME_BEFORE = re.compile(r"(?<=계좌:)\s?[가-힣]{3}(?=\s)|[가-힣]{3}(?=담당자\s?:)|(?<=은행 )[가-힣]{3}(?=\s*$)|(?<=(?:농협|축협|수협|신협|금고) )[가-힣]{3}(?=\s*$)")
_NAME_AFTER = re.compile(r"(\s?\(\s?|\s)[가-힣]{3}(?=\s?\))")


def no_account(v):
    out, at = [], 0
    for m in ACCOUNT.finditer(v):
        n = re.sub(r"[^0-9*]", "", m[0])
        near = v[max(at, m.start() - 40):m.start()]
        if not 10 <= len(n) <= 15 or (n[0] == "0" and len(n) <= 11) or re.match(r"(?:19|20)[0-9]{2}\s?-\s?[0-9]{1,2}\s?-", m[0]) or not _BEFORE.search(near):
            continue
        out += [v[at:m.start() - len(near)], _NAME_BEFORE.sub("[이름 지움]", near), "[계좌 지움]"]
        at = m.end()
        after = _NAME_AFTER.match(v, at)
        if after:
            out.append(after[1] + "[이름 지움]")
            at = after.end()
    return "".join(out) + v[at:] if out else v


def scrub(v):
    """칸 이름으로 못 거르는 글 속 연락처를 지운다(2026-12-01 보안 점검: 공연·채용 안내 본문에 개인 메일·전화가 섞여 있었음)."""
    if not isinstance(v, str) or (len(v) < 9 and "@" not in v):   # 아홉 글자가 안 되면 전화·메일일 수 없다(수백만 칸이라 빠르게)
        return v
    if "-" in v:
        v = no_account(RRN.sub("[번호 지움]", v))
    if "82" in v or "080" in v:   # PHONE 보다 먼저: '+82-(0)2-…' 의 뒷부분만 지워지지 않게
        v = PHONE_MORE.sub("[전화 지움]", v)
    v = PHONE.sub("[전화 지움]", EMAIL.sub("[메일 지움]", v))
    return PHONE_DASH.sub("[전화 지움]", v) if "0" in v else v


COORD = r"(?:12[4-9]|13[0-2]|3[3-9])\.[0-9]{4,}"
COORD_PAIR = re.compile(rf"\s*{COORD}\s*,\s*{COORD}\s*")
COORD_ONE = re.compile(rf"\s*{COORD}\s*")


MISPLACED = re.compile(r"^(nttCn|ho?me?page$|majorContents$)", re.I)   # 원천이 칸을 밀어 넣어 좌표가 들어온 칸(12-07 점검)


def no_coord(k, v):
    """칸 이름(nttCn 등)으로 좌표인지 알 수 없는 칸: 값이 통째로 좌표면 비운다(2026-12-07 무형유산 공방·전수관)."""
    if isinstance(v, str) and (COORD_PAIR.fullmatch(v) or (MISPLACED.search(str(k)) and COORD_ONE.fullmatch(v))):
        return ""
    return v


@functools.lru_cache(maxsize=20000)
def keep_col(k, coord=False):
    """남길 칸인가. coord=True(공공시설 줄)면 좌표 칸은 남기되 연락처·사람 이름 칸은 늘 뺀다."""
    k = str(k)
    if KEEP.search(k) or not DROP.search(k):
        return True
    return bool(coord) and bool(COORD_COL.search(k)) and not PERSONAL.search(k)


def clean_row(row, coord=False):
    """coord=True: 이 줄은 공공시설(coord_ok)이라 좌표 칸을 남긴다. 좌표 칸 값은 no_coord 로 비우지 않는다."""
    out = {}
    for k, v in row.items():
        if isinstance(v, (dict, list)) or not keep_col(k, coord):
            continue
        is_coord = coord and DROP.search(str(k)) and not KEEP.search(str(k))
        out[k] = scrub(v if is_coord else no_coord(k, v))
    return out


# ── 공공시설 좌표(2026-12-15 사용자 결정: 공공시설만 좌표를 남기고, 사립 작은도서관 같은 개인 시설은 계속 뺀다) ──
COORD_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "coord_public.json")
PRIVATE_MARK = re.compile(r"사립|사유|민간|개인")
PUBLIC_OPER = re.compile(r"시청|군청|구청|도청|교육청|교육지원청|행정복지센터|주민센터|동사무소|읍사무소|면사무소|"
                         r"시립|구립|군립|도립|국립|공립|문화재단|시설관리공단|도시공사|도서관사업소")
GOV_NAME = re.compile(r"(?:[가-힣]+(?:특별시|광역시|특별자치시|특별자치도|도)\s*)?[가-힣]{1,4}(?:시|군|구)(?:\s*[가-힣]{1,4}구)?")
NOT_PUBLIC = re.compile(r"아파트|입주자|관리사무소|교회|성당|선교|사찰|법인|협회|복지관|아동센터|유치원|어린이집|마을회|부녀회|노인회|경로당|사단|"
                        r"교구|연구|도시$|지구$|가구$|친구")
_rules_cache = {}


def coord_rule(section, key, path=None):
    """catalog/coord_public.json 의 [section][key] 규칙. 없으면 None(좌표 뺌)."""
    path = path or COORD_RULES
    if path not in _rules_cache:
        try:
            with open(path, encoding="utf-8") as f:
                _rules_cache[path] = json.load(f)
        except (OSError, ValueError):
            _rules_cache[path] = {}
    return (_rules_cache[path].get(section) or {}).get(str(key))


def public_operator(name):
    """운영 기관 이름이 지자체·공공기관인가(공립 작은도서관 가리기). 모르면 False(좌표 뺌)."""
    n = re.sub(r"\(.*?\)|\[.*?\]", "", str(name or "")).strip()
    if not n or NOT_PUBLIC.search(n):
        return False
    return bool(PUBLIC_OPER.search(n) or GOV_NAME.fullmatch(n))


def coord_ok(row, rule):
    """이 줄의 좌표를 남겨도 되는가(공공시설인가). rule: "전부" 또는 {"칸", "공공", "작은", "운영칸"}."""
    if not rule:
        return False
    if rule == "전부":
        return True
    v = str(row.get(rule.get("칸"), "") or "").strip()
    if not v or PRIVATE_MARK.search(v):
        return False
    if rule.get("작은") and re.search(rule["작은"], v):
        return bool(rule.get("운영칸")) and public_operator(row.get(rule["운영칸"]))
    return bool(rule.get("공공") and re.search(rule["공공"], v))


def clean_rows(rows, rule):
    """줄마다 공공시설이면 좌표를 남기고, 아니면 뺀다. (정리한 줄, 좌표 남긴 줄 수)"""
    out, n = [], 0
    for r in rows:
        ok = coord_ok(r, rule)
        n += ok
        out.append(clean_row(r, coord=ok))
    return out, n


def fetch_kcisa_url(page_id, get=http_get):
    html = get(f"https://www.culture.go.kr/data/openapi/openapiView.do?id={page_id}")
    m = re.search(r"https://api\.kcisa\.kr/openapi/[A-Za-z0-9_/\-.]+", html)
    return m.group(0) if m else None


def build_url(job, url, key, extra):
    params = dict(job.get("params", {}))
    params[job.get("keyparam", "serviceKey")] = key
    params.update(extra)
    q = urllib.parse.urlencode(params, safe="")
    return url + ("&" if "?" in url else "?") + q


# 쪽이 안 넘어가는 원천의 비고. 전체 건수로 다 받은 것이 확인되지 않으면 '일부'다(2026-12-23: 첫 쪽만 받고 '성공'이던 기능 33개)
STUCK = "쪽 넘김이 안 되는 원천(같은 쪽 반복)"


LEAPS = (10, 30)   # 이어받기가 연달아 끊기는 자리에서 뛰어 볼 쪽 수


def run_job(job, get=http_get, max_pages=None, log=print):
    """한 자료를 페이지 단위로 받는다.

    상태: 성공(끝까지 받음) / 일부(중간 끊김·페이지 한도 도달·전체 건수보다 적음) / 실패(한 건도 못 받음).
    주소·연도 후보를 차례로 시도하고, 상태와 비고는 **실제로 자료를 받은 시도**의 것만 쓴다.
    앞선 시도의 실패는 '시도' 칸에 따로 남긴다.
    """
    cap = job.get("max_pages", 200)
    if max_pages:  # 명령줄 --max-pages 는 줄이는 쪽으로만 쓴다(시험·점검용)
        cap = min(cap, max_pages)
    key = os.environ.get(job["key"], "").strip()
    if not key:
        return {"상태": "키 없음", "키": job["key"]}
    urls = job["url"] if isinstance(job.get("url"), list) else [job.get("url")]
    if job.get("kcisa_page"):
        u = fetch_kcisa_url(job["kcisa_page"], get)
        if not u:
            return {"상태": "호출 주소 못 찾음", "원천": job["src"]}
        urls = [u]
    years = [None]
    if job.get("year_param"):
        years = [str(TODAY.year - i) for i in range(0, 4)]
    pname, sname, size = job.get("page", ("pageNo", "numOfRows", 1000))
    tried = []
    best = None
    for url in urls:
        for yr in years:
            rows, fields, note, total, partial, first_len = [], set(), "", None, False, None
            reached_end, prev_sig, page_cap = False, None, cap
            skipped, bad_run = [], 0
            leaps, first_bad = list(LEAPS) if job.get("resume") and job.get("skip_pages") else [], None
            got, prev_items = 0, []   # got: 원천이 준 줄 수
            # 2026-12-15: 이어받기(resume) — 앞 실행이 멈춘 쪽부터. 다음 실행이 받을 쪽은 next_page 로 돌려준다(끝까지 받았으면 None)
            start = max(1, int(job.get("start_page") or 1))
            if start > 1:
                # 2026-12-17: 쪽 한도는 이번 실행에서 받을 쪽 수다. kcisa-540 이 241쪽부터 이어받는데 한도 60(grow 는 첫 쪽을 받은 뒤에야
                # 늘어남)이라 한 쪽도 안 받고 '페이지 한도 60쪽 도달'로 끝남(12-16 22:55Z) → 이어받는 쪽부터 한도를 센다
                page_cap = start - 1 + cap
            page = start - 1
            next_page = None
            while page < page_cap:
                if job.get("deadline") and time.time() > job["deadline"] and rows:
                    # 2026-12-03: 일 제한(timeout)에 끊기면 받은 것까지 버려진다 — 그 전에 멈추고 일부로 남긴다
                    note = f"{page}쪽에서 시간 한도로 멈춤"
                    partial = True
                    next_page = page + 1
                    break
                page += 1
                if job.get("seoul"):
                    full = url.format(key=urllib.parse.quote(key, safe=""), start=(page - 1) * size + 1, end=page * size)
                else:
                    extra = {pname: page - 1 + int(job.get("page_base", 1)), sname: size}   # page_base 0: 첫 쪽이 0인 원천
                    if yr:
                        extra[job["year_param"]] = yr
                    full = build_url(job, url, key, extra)
                try:
                    text = get(full)
                except Exception as e:  # noqa: BLE001
                    if bad_run == 0:
                        first_bad = page
                    # 2026-12-24: 이어받기는 첫 쪽(rows 가 빔)이 끊겨도 건너뛴다(kcisa-131 이 849쪽 하나 때문에 두 번 연달아 한 줄도 못 받음)
                    if job.get("skip_pages") and (rows or (job.get("resume") and start > 1)) and bad_run < job.get("skip_max", 3) - 1:
                        # 2026-12-11: 한 쪽만 늘 시간 초과로 끊기는 원천(mcst-press 6쪽, 세 번 연속) — 그 쪽만 건너뛰고 계속,
                        # 세 쪽 연달아 끊기면 멈춘다
                        bad_run += 1
                        skipped.append(page)
                        partial = True
                        continue
                    if leaps and (rows or start > 1) and (job.get("deadline") is None or time.time() < job["deadline"]):
                        # 2026-12-24: 세 쪽이 늘 끊기는 자리에 이어받기가 갇힌다(kcisa-131 849~852쪽) → 조금 뛰어 본다.
                        # 못 받은 쪽은 _resume.json '못 받은 쪽'에 남긴다. 뛰어도 안 되면 앞처럼 멈추고 끊긴 첫 쪽부터 다시
                        jump = leaps.pop(0)
                        if page + jump <= page_cap and not (total and page + jump > -(-total // size)):
                            skipped += range(page, page + jump)
                            bad_run += 1
                            partial = True
                            page += jump - 1
                            continue
                    note = f"{page}쪽에서 끊김: " + redact(str(e), key)[:180]
                    partial = bool(rows)
                    next_page = first_bad   # 연달아 끊긴 첫 쪽부터 다시
                    break
                bad_run = 0
                is_xml = job.get("xml") or text.lstrip().startswith("<")
                try:
                    items = xml_items(text) if is_xml else find_items(json.loads(text))
                    if total is None:
                        total = xml_total(text) if is_xml else total_count(json.loads(text))
                except Exception:  # noqa: BLE001
                    note = f"{page}쪽 응답 해석 실패: " + redact(text, key)[:180].replace("\n", " ")
                    partial = bool(rows)
                    next_page = page
                    break
                if items and set(items[0]) >= {"returncode", "errmsg"}:
                    note = "원천 오류: " + str(items[0].get("errmsg", ""))[:120]
                    rows, partial = [], False
                    break
                items, err = real_rows(items), ""
                if items and all(envelope_only(it) for it in items):
                    # 2026-12-03: 자료 없이 머리·몸통 칸만 온 응답(필수 변수 누락 등)을 자료로 세던 문제 — 빈 응답으로 본다
                    err, items = redact(error_text(items), key), []
                if not items:
                    if page > 1 and HARD_ERROR.search(err) and not NODATA.search(err) and not (total and got >= total):
                        note, partial, next_page = f"{page}쪽에서 원천 오류: {err}", True, page   # 하루 한도 초과 따위를 '끝'으로 보지 않는다
                        break
                    if page == 1:
                        note = "빈 응답: " + (f"원천 오류 {err} / " if err else "") + redact(text, key)[:200].replace("\n", " ")
                    reached_end = True
                    break
                sig = json.dumps(items, ensure_ascii=False, sort_keys=True, default=str)
                # 쪽 번호 변수가 사실은 '시작 줄 번호'라 한 줄씩만 밀려 오는 것도 되풀이다(이름만 보면 firstIndex 가 그럴 수 있다)
                slid = len(prev_items) >= 3 and len(items) >= len(prev_items) - 1 and items[:len(prev_items) - 1] == prev_items[1:]
                if sig == prev_sig and page == 2 and job.get("page_base") == 0:
                    continue   # 0쪽과 1쪽을 같은 것으로 주는 원천: 다음 쪽을 한 번 더 본다
                if sig == prev_sig or slid:   # 2026-12-01: 쪽 번호를 무시하고 같은 쪽을 계속 주는 원천(같은 줄이 50번 쌓이던 문제)
                    # 2026-12-23: '성공'으로 남겨 첫 쪽만 받은 것이 숨었다 → 전체 건수를 다 받은 것이 확인될 때만 성공
                    if total and got >= total:
                        note = "같은 쪽 반복이지만 전체 건수는 다 받음"
                    else:
                        note = STUCK + (" — 한 줄씩 밀려 옴(쪽 번호가 아니라 줄 번호로 보임)" if slid else f" — {page - 1}쪽까지만 남김") + ", 더 있을 수 있음"
                        partial = True
                    reached_end = True
                    break
                prev_sig, prev_items = sig, items
                got += len(items)
                rows += [x for x in items if not isinstance(x, dict) or filled_keys(x)]
                for it in items:
                    fields.update(it.keys())
                if first_len is None:
                    first_len = len(items)
                    # XML 은 2026-12-23 부터 전체 건수를 읽는다. 갑자기 수십만 줄을 받지 않게, 쪽 크기를 다 채우면 한도 안에 드는 자료만 늘린다
                    if job.get("grow") and not max_pages and total and first_len and is_xml and total <= cap * size:
                        page_cap = max(page_cap, min(500, -(-total // first_len) + 1))
                    if job.get("grow") and not max_pages and total and first_len and not is_xml:   # 전체 건수를 알면 필요한 쪽 수만큼 한도를 늘린다(이번 실행에서 최대 2,000쪽)
                        # 2026-12-25: 2,000쪽을 1쪽부터 세어 kcisa-182(3,268쪽)가 2,001쪽부터는 한 번에 60쪽씩만 받게 되던 것 → 이어받는 쪽부터 센다
                        page_cap = max(page_cap, min(start - 1 + max(2000, cap), -(-total // first_len) + 1))
                if is_xml:
                    # 전체 건수 칸에 그 쪽의 줄 수를 적는 원천이 있어, 쪽이 꽉 찼거나 첫 쪽이 딱 떨어지면 한 쪽 더 본다
                    if total and got >= total and len(items) < size and not (page == 1 and total % 10 == 0):
                        reached_end = True
                        break
                elif total is not None and (got >= total or (start > 1 and page * len(items) >= total and len(items) == first_len)):
                    reached_end = True
                    break
                if len(items) < first_len and (total is None or (is_xml and got >= total)):
                    reached_end = True
                    break
                time.sleep(0.3)
            if not reached_end and not note and page >= page_cap:
                # 페이지 한도까지 다 돌았는데 끝에 닿지 못함
                note = f"페이지 한도 {page_cap}쪽 도달"
                partial = True
                next_page = page + 1
            if skipped:
                note = (note + " / " if note else "") + "건너뛴 쪽 " + ",".join(map(str, skipped[:20])) + (f" 외 {len(skipped) - 20}" if len(skipped) > 20 else "")
            if rows and total is not None and got < total and not partial:
                note = (note + " / " if note else "") + "전체 건수보다 적음"
                partial = True
            label = (f"{url.split('?')[0].replace(key, '***')}" + (f" {job['year_param']}={yr}" if yr else ""))
            if rows:
                if total is not None:
                    note = (note + " / " if note else "") + f"{len(rows)}/{total}건"
                best = {"rows": rows, "fields": fields, "url": url, "note": note, "partial": partial, "total": total,
                        "yr": yr, "next": None if reached_end else next_page, "skipped": skipped}
                break
            tried.append(f"{label}: {note or '자료 없음'}")
        if best:
            break
    if not best:
        return {"상태": "실패", "rows": [], "fields": [], "url": urls[-1], "비고": " | ".join(tried)[:300],
                "시도": tried}
    note = best["note"]
    if best["yr"]:
        note = (note + " / " if note else "") + f"{job['year_param']}={best['yr']}"
    return {"상태": "일부" if best["partial"] else "성공", "rows": best["rows"], "fields": sorted(best["fields"]),
            "url": best["url"], "비고": note, "전체건수": best["total"], "시도": tried, "다음쪽": best["next"], "건너뜀": best["skipped"]}


@contextlib.contextmanager
def gz_text(path):
    """압축 글 파일 쓰기. 만든 시각을 넣지 않아 내용이 같으면 파일도 같다(2027-01-02: 같은 표를 다시 받아도 저장소가 압축 파일만큼 커지던 것)."""
    with open(path, "wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as z, \
            io.TextIOWrapper(z, encoding="utf-8-sig", newline="") as f:
        yield f


RESUME_FILE = "_resume.json"   # '_' 로 시작해 비공개로 옮길 때도 공개 쪽에 남는다(collectors/private_move.py prune)


def load_rows_why(out):
    """앞서 저장한 목록(list.csv / list.csv.gz)과 못 읽은 까닭. 읽으면 (줄, ""), 못 읽으면 (None, 까닭).
    2026-12-16: kcisa-540 이 비공개에서 되돌렸다는데도 두 번 '앞서 받은 표를 못 읽어' 1쪽부터 받음 — 까닭을 남긴다.
    박물관 설명 칸처럼 긴 칸은 csv 기본 한도(131,072자)를 넘으므로 한도를 늘려 읽는다."""
    try:
        csv.field_size_limit(sys.maxsize)
    except OverflowError:
        csv.field_size_limit(2 ** 31 - 1)
    names = [n for n in ("list.csv.gz", "list.csv") if os.path.exists(os.path.join(out, n))]
    if not names:
        have = sorted(os.listdir(out)) if os.path.isdir(out) else []
        return None, "목록 파일 없음(폴더에 " + (", ".join(have[:8]) or "아무것도 없음") + ")"
    name = names[0]
    opener = gzip.open if name.endswith(".gz") else open
    try:
        with opener(os.path.join(out, name), "rt", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f)), ""
    except (OSError, ValueError, EOFError, csv.Error) as e:
        return None, f"{name} 읽기 오류 {type(e).__name__}: {str(e)[:120]}"


def load_rows(out):
    """앞서 저장한 목록(list.csv / list.csv.gz). 없거나 못 읽으면 None."""
    return load_rows_why(out)[0]


def resume_plan(job, root):
    """이어받기 계획: (시작 쪽, 앞서 받은 줄, 알림).
    다음 쪽은 _resume.json 에서, 없으면 앞선 '일부' 정리본의 줄 수로 어림한다(1쪽부터 빠짐없이 받은 것이므로).
    앞서 받은 표를 못 읽으면(비공개에서 못 되돌림) 1쪽부터 받는다 — 앞선 정리본은 save 가 줄 수를 보고 지킨다."""
    out = os.path.join(root, job["id"])
    size = (job.get("page") or ("", "", 0))[2] or 0
    old, why = load_rows_why(out)
    try:
        with open(os.path.join(out, RESUME_FILE), encoding="utf-8") as f:
            nxt = int(json.load(f).get("다음쪽") or 1)
    except (OSError, ValueError, TypeError):
        nxt = 1
        try:
            with open(os.path.join(out, "meta.json"), encoding="utf-8") as f:
                m = json.load(f)
            if str(m.get("상태", "")).startswith("일부") and size and "건너뛴 쪽" not in str(m.get("비고", "")):
                nxt = int(m.get("받은건수") or 0) // size + 1
        except (OSError, ValueError, TypeError):
            pass
    if nxt > 1 and not old:
        return 1, [], f"이어받기 못 함(앞서 받은 표를 못 읽어 {nxt}쪽 대신 1쪽부터 — {why})"
    return max(1, nxt - 1), old or [], ""   # 한 쪽 겹쳐 받는다(그 사이 새 글이 앞에 붙어 밀린 줄을 놓치지 않게)


def missed_pages(out):
    """앞 실행들이 끊겨서 건너뛴 쪽(_resume.json '못 받은 쪽')."""
    try:
        with open(os.path.join(out, RESUME_FILE), encoding="utf-8") as f:
            return {int(x) for x in json.load(f).get("못 받은 쪽") or []}
    except (OSError, ValueError, TypeError, AttributeError):
        return set()


def row_key(job, r):
    for k in job.get("uid", ()):
        if str(r.get(k, "")).strip():
            return k + "=" + str(r.get(k)).strip()
    # 저장했다 읽은 줄은 빈 칸이 ""로 오므로 빈 값은 빼고 비교한다
    return json.dumps({k: str(v) for k, v in r.items() if v not in ("", None)}, ensure_ascii=False, sort_keys=True)


def run_resumable(job, root=None, get=None, max_pages=None, log=print, today=None):
    """job["resume"] 이 있으면 앞 실행이 멈춘 쪽부터 받고 앞서 받은 줄과 합친다(2026-12-15: mcst-press 141,075건이
    35분에 27쪽씩만 받혀 늘 같은 2,700건에 머물던 문제). 없으면 run_job 그대로."""
    kw = {"max_pages": max_pages, "log": log}
    if get is not None:
        kw["get"] = get
    if not job.get("resume"):
        return run_job(job, **kw)
    root = root or ROOT
    start, old, warn = resume_plan(job, root)
    if warn and job.get("need_old"):
        # 2026-12-16: kcisa-540 은 앞선 표(291,500줄)를 못 읽으면 1쪽부터 2시간 받아도 줄 수가 적어 버려졌다(12-14·12-15 두 번).
        # 앞선 표가 꼭 있어야 하는 큰 자료는 받지 않고 까닭만 남긴다(앞선 정리본·다음 쪽 기록은 그대로)
        return {"상태": "일부", "rows": [], "fields": [], "url": "", "전체건수": None, "시도": [], "다음쪽": None,
                "비고": warn.replace("1쪽부터", "받지 않음")}
    res = run_job(dict(job, start_page=start), **kw)
    rows = res.get("rows") or []
    if not rows:
        if warn:
            res["비고"] = (str(res.get("비고") or "") + " / " + warn).strip(" /")
        return res   # 한 줄도 못 받으면 다음 쪽 기록을 그대로 둔다
    seen, merged = set(), []
    fresh = [clean_row(x) for x in rows]
    for r in fresh + list(old):   # 새로 받은 줄이 앞(같은 글이면 새 것)
        k = row_key(job, r)
        if k not in seen:
            seen.add(k)
            merged.append(r)
    # 2026-12-16: 원천이 쪽을 넘겨도 같은 글을 되풀이하는지 본다(kcisa-540 새 141,000줄 → 합친 7,268, mcst-press 새 12,900 → +4,761)
    fresh_uniq = len({row_key(job, r) for r in fresh})
    old_uniq = len({row_key(job, r) for r in old}) if old else 0
    total, nxt = res.get("전체건수"), res.get("다음쪽")
    done = nxt is None
    res["rows"] = merged
    if old:
        res["앞선표서로다른줄"] = old_uniq   # save: 앞선 표를 모두 품은 합본이면, 겹친 줄을 뺀 만큼 줄어도 앞선 정리본을 지키지 않는다
    stuck = STUCK in str(res.get("비고") or "") and not total
    res["상태"] = "성공" if done and not stuck and (not total or len(merged) >= total) else "일부"
    res["fields"] = sorted(set(res.get("fields") or []) | {k for r in old[:1] for k in r})
    bits = [f"이어받기 {start}쪽부터 새로 {len(rows)}건(그중 서로 다른 줄 {fresh_uniq})",
            f"합친 {len(merged)}" + (f"/{total}건" if total else "건"),
            "끝까지 받음" if done else f"다음 실행은 {nxt}쪽부터"]
    res["비고"] = " / ".join(x for x in (str(res.get("비고") or ""), warn, " · ".join(bits)) if x)
    out = os.path.join(root, job["id"])
    os.makedirs(out, exist_ok=True)
    state = {"다음쪽": 1 if done else nxt, "날짜": today or TODAY.isoformat(), "합친건수": len(merged), "원천전체건수": total,
             "시작쪽": start, "새로받은줄": len(rows), "새줄중서로다른줄": fresh_uniq,
             "앞선줄": len(old), "앞선줄중서로다른줄": old_uniq, "앞선표": "읽음" if old else (warn or "없음")}
    gaps = sorted(missed_pages(out) | {p for p in res.get("건너뜀") or [] if done or p < nxt})   # 나중에 따로 받을 자리
    if gaps:
        state["못 받은 쪽"] = gaps
    if done:
        state["끝까지 받은 날"] = state["날짜"]   # 다음부터는 1쪽(최신)부터 받아 새 글만 더한다
    with open(os.path.join(out, RESUME_FILE), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    return res


GZIP_BYTES = 40 * 1024 * 1024   # 평문 CSV 가 이보다 크면 압축(GitHub 은 50MB 경고·100MB 거부)


def _csv_bytes(rows, cols):
    """평문 CSV 로 쓸 때의 대략 바이트 수(UTF-8). 큰 표에서 한도를 넘기 전에 압축으로 돌리려고 잰다."""
    total = 0
    for r in rows:
        total += sum(len(str(r.get(c, "")).encode("utf-8")) + 3 for c in cols)
        if total > GZIP_BYTES:
            break
    return total


# 시군구 코드 앞 두 자리 → 시도(행정안전부 코드. 옛 강원 42·전북 45·광주 29·전남 46 도 함께)
SIDO_CODE = {"11": "서울특별시", "12": "전남광주통합특별시", "26": "부산광역시", "27": "대구광역시", "28": "인천광역시", "29": "광주광역시", "30": "대전광역시",
             "31": "울산광역시", "36": "세종특별자치시", "41": "경기도", "42": "강원특별자치도", "43": "충청북도", "44": "충청남도", "45": "전북특별자치도",
             "46": "전라남도", "47": "경상북도", "48": "경상남도", "50": "제주특별자치도", "51": "강원특별자치도", "52": "전북특별자치도"}
SERIES_DAYS = 30


def series_table(rows, days=SERIES_DAYS):
    """날마다·구분마다 한 줄인 방문자 수 → (시군구 표, 구분 이름, 기간 정보). 2026-12-24: 시군구는 이름이 아니라 코드로 나눈다
    (시도 칸이 없어 이름이 같은 중구·동구·고성군 등이 한 줄로 합쳐졌었다). 받은 날 가운데 마지막 날부터 거꾸로 days 일만 더한다."""
    def day(r):
        try:
            return dt.datetime.strptime(str(r.get("baseYmd") or "").strip(), "%Y%m%d").date()
        except ValueError:
            return None
    got = {d for d in map(day, rows) if d}
    if not got:
        return [], [], {"처음": "", "끝": "", "날 수": 0, "물은 날 수": days, "줄 수": 0}
    last = max(got)
    use = sorted(d for d in got if (last - d).days < days)
    table, kinds, seen = {}, [], set()
    for r in rows:
        d = day(r)
        if d is None or d < use[0]:
            continue
        code = str(r.get("signguCode") or "").strip()
        name = str(r.get("signguNm") or "").strip()
        kind = re.sub(r"\s*\(.*?\)", "", str(r.get("touDivNm") or r.get("touDivCd") or "")).strip() or "구분 모름"
        if (d, code, name, kind) in seen:   # 쪽이 밀려 두 번 온 줄은 한 번만
            continue
        seen.add((d, code, name, kind))
        try:
            n = float(r.get("touNum"))
        except (TypeError, ValueError):
            continue
        if kind not in kinds:
            kinds.append(kind)
        row = table.setdefault((code, name), {"시도": SIDO_CODE.get(code[:2], ""), "시군구": name, "시군구코드": code})
        row[kind] = row.get(kind, 0) + n
    out = []
    for _, row in sorted(table.items()):
        row["값"] = sum(row.get(k, 0) for k in kinds)
        out.append({k: (int(v) if float(v).is_integer() else round(v, 1)) if isinstance(v, float) else v for k, v in row.items()})
    return out, sorted(kinds), {"처음": use[0].isoformat(), "끝": last.isoformat(), "날 수": len(use), "물은 날 수": days, "줄 수": len(seen)}


def save(job, res, root=ROOT, today=None):
    today = today or TODAY.isoformat()
    out = os.path.join(root, job["id"])
    os.makedirs(out, exist_ok=True)
    rows = res.get("rows", [])
    mp = os.path.join(out, "meta.json")
    if not rows and os.path.exists(mp):
        # 2026-12-02: 원천이 잠깐 막혀(503·시간 초과) 한 건도 못 받으면 앞서 받은 정리본을 빈 표로 덮지 않는다
        try:
            old = json.load(open(mp, encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        if int(old.get("건수") or 0) > 0:
            old["마지막 실패"] = {"날짜": today, "상태": res.get("상태"), "비고": str(res.get("비고", ""))[:200]}
            with open(mp, "w", encoding="utf-8") as f:
                json.dump(old, f, ensure_ascii=False, indent=2)
            return old | {"상태": f"{res.get('상태')}(앞선 정리본 유지)"}
    if rows and res.get("상태") == "일부" and os.path.exists(mp):
        # 2026-12-08: 원천이 중간에 끊겨 200/2,844건만 받은 것이 앞서 다 받은 공연장 집계를 덮었다 → 앞선 것이 '성공'이고 더 많으면 그대로 둔다
        try:
            old = json.load(open(mp, encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        # 2026-12-11: 앞선 것도 '일부'일 때 더 적게 받은 것이 덮었다(mcst-press 500 → 100건) → 앞선 것이 성공·일부 어느 쪽이든 더 많으면 둔다
        merged_all = res.get("앞선표서로다른줄") is not None and len(rows) >= int(res["앞선표서로다른줄"])
        if job["kind"] == "series" and "기간" not in old:   # 2026-12-24 전의 방문자 수는 시군구가 합쳐진 틀린 표라 지키지 않는다
            merged_all = True
        if not merged_all and str(old.get("상태", "")).startswith(("성공", "일부")) and int(old.get("받은건수") or 0) > len(rows):
            old["마지막 실패"] = {"날짜": today, "상태": "일부", "비고": str(res.get("비고", ""))[:200]}
            with open(mp, "w", encoding="utf-8") as f:
                json.dump(old, f, ensure_ascii=False, indent=2)
            return old | {"상태": "일부(앞선 정리본 유지)"}
    if job["kind"] == "business":
        def active(r):
            code = str(r.get("SALS_STTS_CD", r.get("DTL_SALS_STTS_CD", ""))).strip()
            name = str(r.get("SALS_STTS_NM", r.get("DTL_SALS_STTS_NM", "")))
            return code in ("01", "1") or "영업" in name or "정상" in name or not (code or name)
        rows_all, rows = rows, [r for r in rows if active(r)]
    if job["kind"] == "facility":
        rows = [r for r in rows if str(r.get("del_yn", "N")).upper() != "Y"]
    counts, period = {}, None
    if job["kind"] == "series":
        table, kinds, period = series_table(rows)
        counts = {(r["시군구코드"], r["시군구"]): r["값"] for r in table}
    for r in rows if job["kind"] != "series" else []:
        sido, sgg = region_of(r)
        counts[(sido, sgg)] = counts.get((sido, sgg), 0) + 1
    if period:
        with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["시도", "시군구", "시군구코드", "값", *kinds, "기준일"], restval=0)
            w.writeheader()
            w.writerows(dict(r, 기준일=f"{period['처음']}~{period['끝']}") for r in table)
    else:
        with open(os.path.join(out, "by_sigungu.csv"), "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["시도", "시군구", "값"])
            for (a, b), v in sorted(counts.items()):
                w.writerow([a, b, v])
    kept = []
    n_coord = 0
    cleaned, why = [], ""
    if job["kind"] == "facility" and rows:
        cleaned, n_coord = clean_rows(rows, coord_rule("culture_api", job["id"]))
        cleaned, _, why = personal.apply("culture_api", job["id"], cleaned)   # 개인정보(2026-12-23 사용자 결정)
    if why:   # 사람마다 한 줄인 표 등: 목록을 공개하지 않는다
        for n in ("list.csv", "list.csv.gz"):
            if os.path.exists(os.path.join(out, n)):
                os.remove(os.path.join(out, n))
    elif job["kind"] == "facility" and rows:
        cols = sorted({k for r in cleaned for k in r})
        # 2026-12-02: 10만 줄 넘으면 압축(파일 하나 100MB 아래)
        # 2026-12-03: 줄 수가 적어도 설명 칸이 길면 100MB 를 넘는다(kcisa-580 5만6천 줄 = 107MB, push 거부로 받은 것을 잃음).
        #             그래서 평문 크기를 먼저 재고 GZIP_BYTES(기본 40MB)를 넘어도 압축한다.
        big = len(cleaned) > 100000 or _csv_bytes(cleaned, cols) > GZIP_BYTES
        name = "list.csv.gz" if big else "list.csv"
        opener = gz_text if big else (lambda p: open(p, "w", encoding="utf-8-sig", newline=""))
        with opener(os.path.join(out, name)) as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(cleaned)
        stale = os.path.join(out, "list.csv" if big else "list.csv.gz")
        if os.path.exists(stale):
            os.remove(stale)
        kept = cols
    meta = {"자료": job["name"], "수집일": today, "상태": res["상태"], "건수": len(rows),
            "받은건수": len(res.get("rows", [])), "원천전체건수": res.get("전체건수"),
            "앞선시도": res.get("시도", []),
            "시군구수": len(counts), "원천": job["src"],
            "호출주소": (res.get("url") or "").split("?")[0].replace(os.environ.get(job["key"], "") or "\0", "***"),
            "남긴칸": kept, "필드": res.get("fields", []), "버린칸": sorted(set(res.get("fields", [])) - set(kept)) if kept else [],
            "좌표 남긴 줄": n_coord,
            "저장방식": {"facility": "공공시설 목록(전화·개인 칸 제외, 좌표는 catalog/coord_public.json 의 공공시설 줄만)+시군구 개수",
                       "business": "시군구별 개수만(업소 목록은 저장하지 않음)",
                       "series": "시군구별 합계"}[job["kind"]],
            "비고": res.get("비고", ""), "이용조건": job.get("license", LICENSE)}
    if period:
        n = period["날 수"]
        meta.update({"기간": period, "기준일": f"{period['처음']}~{period['끝']}", "건수": period["줄 수"],
                     "세는 법": f"받은 날 가운데 마지막 {period['물은 날 수']}일을 시군구코드·방문자 구분마다 더함. '값'은 구분({'·'.join(kinds)})의 합. "
                             "날마다 센 수를 더한 것이라 같은 사람이 여러 번 들어감. 시 전체 줄과 그 아래 구 줄이 함께 있으니 둘을 더하지 않기"})
        blank = sum(1 for r in table if not r["시도"])
        if blank:
            meta["시도를 못 붙인 시군구"] = blank
        if n < period["물은 날 수"]:
            meta["상태"] = f"일부({period['물은 날 수']}일 가운데 {n}일만 받음)"
    if why:
        meta.update({"정리본": "공개 안 함", "정리본 안 둔 이유": f"{personal.WHY}({why})", "버린칸": sorted(res.get("fields", []))})
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "list"])
    ap.add_argument("--only", default="")
    ap.add_argument("--resume", action="store_true", help="list: 이어받기 작업만(워크플로가 비공개에서 앞선 표를 되돌릴 대상)")
    ap.add_argument("--max-pages", type=int, default=None, help="페이지 한도를 이 값으로 줄인다(자료마다 정한 한도보다 크게는 못 함)")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for j in JOBS:
            if a.resume and not j.get("resume"):
                continue
            print(j["id"], j["name"], j["key"])
        return 0
    only = set(filter(None, a.only.split(",")))
    summary = {}
    for job in JOBS:
        if only and job["id"] not in only:
            continue
        # 2026-12-14: 작업마다 40분(timeout 40m)에 끊기면 받은 것을 다 잃었다(mcst-press 141,046건 중 0 반영) →
        # 한도보다 먼저(기본 35분) 받은 데까지 '일부'로 저장한다. run_job 의 deadline 은 그동안 아무도 넣지 않았다
        budget = float(job.get("budget_min") or os.environ.get("JOB_BUDGET_MIN", "35") or 0)
        if budget > 0:
            job = dict(job, deadline=time.time() + budget * 60)
        try:
            res = run_resumable(job, max_pages=a.max_pages, get=press_get if job.get("slow") else None)
        except Exception as e:  # noqa: BLE001
            res = {"상태": "오류", "비고": redact(str(e), os.environ.get(job["key"], ""))[:200]}
        if res["상태"] == "키 없음":
            summary[job["id"]] = "키 없음"
            continue
        meta = save(job, res)
        summary[job["id"]] = f'{meta["상태"]} {meta["건수"]}건 {meta["비고"][:60]}'
        print(job["id"], summary[job["id"]], flush=True)
    write_check(os.path.join(ROOT, "_check", "culture_api.json"), summary, TODAY.isoformat(), {j["id"] for j in JOBS})
    return 0


def write_check(chk, summary, today, ids):
    """점검표를 쓴다. 작업을 하나씩 따로 돌려도(--only) 다른 작업의 지난 결과는 남긴다.
    2026-12-04: 같은 날일 때만 합쳐서, 다른 날 only=arte-groups 한 번에 28종이 1종으로 줄어 현황판이 0/1 로 보였다."""
    os.makedirs(os.path.dirname(chk), exist_ok=True)
    try:
        old = json.load(open(chk, encoding="utf-8")).get("결과", {}) or {}
    except (OSError, ValueError):
        old = {}
    merged = {k: v for k, v in {**old, **summary}.items() if k in ids}   # 목록에서 뺀 작업은 지움
    with open(chk, "w", encoding="utf-8") as f:
        json.dump({"수집일": today, "결과": merged}, f, ensure_ascii=False, indent=2)
    return merged


if __name__ == "__main__":
    sys.exit(main())
