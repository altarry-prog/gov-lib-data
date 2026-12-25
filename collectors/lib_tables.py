"""도서관·독서 파일데이터를 한 틀의 표로 합치기 (2026-12-25).

공공데이터포털에서 받은 도서관·독서 자료(culture-files) 약 1천 종은 지자체마다 칸 이름·단위·기간이 달라 하나씩밖에 못 쓴다.
자료마다 손으로 적은 짝짓기 규칙(catalog/lib_tables.json)으로 세 표를 만든다. 규칙에 없는 칸은 짐작해 넣지 않고 비운다.
- programs.csv.gz(공개 쪽에 두지 않음)    : 도서관 프로그램·강좌·행사·영화상영 한 건에 한 줄(제목, 대상, 기간, 정원, 관).
                                            제목에 강사 이름이 남을 수 있어 --private 폴더에만 쓰고, unify 워크플로가 비공개 culture-research Release 'lib-tables' 에 올린다
- data/lib_tables/programs_by_sigungu.csv : 시군구 × 연도로 센 것(대상·주제별 건수, 정원 가운데값, 무료 비율). 영화·묶은 줄·되풀이는 빼고 셈
- data/lib_tables/book_lists.csv          : 도서관이 낸 인기대출·추천·교과연계 도서 목록 한 권에 한 줄
- data/lib_tables/book_picks.csv          : 책마다 몇 지자체가 추천했고 몇 지자체에서 인기 목록에 올랐나(두 지자체 이상)
- data/lib_tables/usage.csv               : 관 × 달·해 이용·장서 수(항목, 단위, 기간, 값). 합계 줄과 내역 줄을 '줄구실'로 가름
- data/lib_tables/rooms.csv               : 도서관 안의 방 하나에 한 줄(열람실, 강당·강의실·동아리방·미디어실: 넓이, 좌석, 가장 많은 인원, 요금). 관마다의 표준데이터에 없는 것
- data/lib_tables/outreach.csv            : 도서관 건물 밖에서 책을 빌리고 돌려주는 곳 하나에 한 줄(스마트도서관·예약대출기, 이동도서관 정류장, 순회문고, 희망도서 바로대출 서점)
- usage_private.csv.gz(공개 쪽에 두지 않음) : --loans 를 줄 때만. 대출 기록을 관 × 달 × 주제로 센 수(5 미만은 가림). 비공개로 정해진 자료라 센 수도 --private 폴더에만 쓴다
- data/lib_tables/sources.csv             : 훑은 자료 전부의 대응표(어느 표에 몇 줄, 짝지은 칸, 버린 줄과 까닭, 안 쓴 까닭)
- data/lib_tables/meta.json
지키는 것:
- 이용조건이 '제한 없음'·공공누리 0·1유형인 자료만 쓴다(2유형 상업금지, 3·4유형 변경금지, 불분명은 뺀다).
- 사람마다의 줄, 강사 칸, 설명 글은 넣지 않는다. 제목 속 사람 이름은 [이름 지움] 으로 바꾼다. 대출 한 건마다의 줄은 달마다 세기만 한다.
- 기간을 원천이 적지 않았으면 비우고 '기간 모름'으로 적는다.
국가도서관통계·정보나루는 다시 만들지 않는다(관 이름을 맞추고 자릿수를 견주는 데에만 culture-files 안의 국가도서관통계 파일을 읽는다).
전국 표준데이터(culture-standard)에서는 도서관이 여는 강좌(전국평생학습강좌), 도서관의 빌리는 방(전국공공시설개방정보), 스마트도서관(전국도서관)만 받는다. 파일데이터와 겹치는 줄은 '되풀이'.
사용: python3 collectors/lib_tables.py --files ../culture-files --standard ../culture-standard [--out data/lib_tables] [--private <폴더>] [--loans <폴더>]   (망 요청 없음)
"""
import argparse
import collections
import csv
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as CA  # noqa: E402  scrub(전화·메일)
import personal  # noqa: E402  사람 이름 모양
import unify as U  # noqa: E402  시도·시군구 이름과 코드

csv.field_size_limit(10 ** 9)
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RULES = os.path.join(ROOT, "catalog", "lib_tables.json")
OUT = os.path.join(ROOT, "data", "lib_tables")
MERGED = "전남광주통합특별시"
NAT_PUBLIC, NAT_SMALL = "15072611", "15072349"   # 국가도서관통계 공공도서관·작은도서관(관 이름표)
TOPIC = re.compile(r"도서관|독서|대출|문고|추천도서|도서\s*목록|북큐레이션")
OK_LICENSE = re.compile(r"^\s*(?:이용허락범위\s*)?제한\s*없음\s*$|제\s*[01]\s*유형")
BAD_LICENSE = re.compile(r"변경\s*금지|상업적?\s*(?:이용)?\s*금지|제\s*[234]\s*유형")
BLANK = re.compile(r"^(?:데이터\s*미집계|미집계|해당\s*없음|없음|-+|\.|null|nan|#NAME\?|#N/A|#REF!)?$", re.I)

PROGRAM_COLS = ["원천번호", "줄", "기준일", "시도", "시군구", "시군구코드", "관", "도서관코드", "유형", "제목", "분류", "대상", "대상묶음", "주제",
                "기간", "기간근거", "시작일", "종료일", "요일", "시작시각", "횟수", "정원", "참여", "참여뜻", "수강료", "재료비", "장소", "되풀이", "표시"]
BOOK_COLS = ["원천번호", "줄", "기준일", "시도", "시군구", "시군구코드", "관", "도서관코드", "목록", "독자", "주제", "기간", "순위", "대출횟수",
             "책이름", "저자", "출판사", "출판연도", "ISBN", "분류기호", "책묶음", "되풀이", "표시"]
PICK_COLS = ["책묶음", "책이름", "저자", "출판사", "출판연도", "ISBN", "분류기호", "추천 지자체 수", "추천 줄 수", "인기 지자체 수", "인기 관 수", "인기 최고 순위",
             "교과연계 줄 수", "독자", "최근 추천 기간", "추천 지자체", "인기 지자체"]
ROOM_COLS = ["원천번호", "줄", "기준일", "시도", "시군구", "시군구코드", "관", "도서관코드", "구분", "쓰임", "공간", "층", "빌림", "넓이(㎡)", "좌석", "최소인원", "최대인원", "유료", "요금", "쉬는날", "되풀이", "표시"]
POINT_COLS = ["원천번호", "줄", "기준일", "시도", "시군구", "시군구코드", "구분", "이름", "장소", "소재지", "맡은 곳", "도서관코드", "운영시간", "평일", "주말", "공휴일", "쉬는날",
              "권수", "권수 뜻", "대출권수", "대출일수", "연 때", "장비", "서는 요일", "첫날", "마지막날", "날수", "되풀이", "표시"]
USE_COLS = ["원천번호", "줄", "기준일", "시도", "시군구", "시군구코드", "관", "도서관코드", "항목", "단위", "기간", "값", "값성격", "나눔기준", "나눔", "줄구실",
            "되풀이", "국가통계 값", "국가통계 대비", "표시"]
SRC_COLS = ["원천번호", "자료", "제공기관", "원천", "이용조건", "기준일", "수집일", "원천 줄 수", "묶음", "쓰인 표", "결과 줄 수", "버린 줄", "짝지은 칸", "까닭·주의"]


# ── 글·수·날짜 다듬기 ──
def clean(v):
    v = str(v or "")
    if "&" in v and ";" in v:
        for _ in range(6):                           # '&amp;amp;lt;' 처럼 여러 번 싸인 것까지
            v = html.unescape(v)
    v = re.sub(r"\s+", " ", v.replace("\ufeff", "")).strip().strip('"').strip()
    return "" if BLANK.match(v) else v


def whole(v):
    """셀 수 있는 값만. '15명'·'1,234'는 받고 '15~20명'·'2인 1팀'은 비운다."""
    m = re.fullmatch(r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.0+)?\s*(?:명|권|회|인|건|개|점|일|석|팀)?", clean(v))
    return int(m[1].replace(",", "")) if m else None


def number(v):
    m = re.fullmatch(r"-?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|-?[0-9]+(?:\.[0-9]+)?", clean(v))
    if not m:
        return None
    f = float(m[0].replace(",", ""))
    return int(f) if f == int(f) else f


def won(v):
    """수강료(원). '무료'·'없음'은 0, 빈칸·'개인별 상이'는 빈칸."""
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    if re.fullmatch(r"무\s*료|없음|없 음|0\s*원?", s):
        return 0
    m = re.fullmatch(r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s*원?", s)
    return int(m[1].replace(",", "")) if m else None


_D = re.compile(r"(?<![0-9])((?:19|20)[0-9]{2})\s*[-./년]\s*([0-9]{1,2})\s*[-./월]\s*([0-9]{1,2})(?![0-9])")
_D8 = re.compile(r"(?<![0-9])((?:19|20)[0-9]{2})(0[1-9]|1[0-2])([0-3][0-9])(?![0-9])")
_YM = re.compile(r"(?<![0-9])((?:19|20)[0-9]{2})\s*[-./년]\s*([0-9]{1,2})(?![0-9])")
_Y = re.compile(r"(?<![0-9])((?:19|20)[0-9]{2})(?![0-9])")
_MD = re.compile(r"^\s*([0-9]{1,2})\s*[-./월]\s*([0-9]{1,2})(?![0-9])")
_M = re.compile(r"^\s*([0-9]{1,2})\s*월?\s*$")


def day(y, m, d):
    try:
        t = dt.date(int(y), int(m), int(d))
    except ValueError:
        return ""
    return t.isoformat() if 1990 <= t.year <= 2035 else ""


def date_of(s, year=""):
    """(날짜 YYYY-MM-DD 또는 '', 기간 YYYY-MM·YYYY 또는 ''). 해가 없는 '3월'·'02-10(금)'은 year 를 줄 때만 읽는다."""
    s = clean(s)
    m = _D.search(s) or _D8.search(s)
    if m:
        d = day(*m.groups())
        return d, d[:7]
    m = _YM.search(s)
    if m and 1 <= int(m[2]) <= 12:
        return "", f"{m[1]}-{int(m[2]):02d}"
    if year:
        m = _MD.match(s)
        if m:
            d = day(year, m[1], m[2])
            return d, d[:7]
        m = _M.match(s)
        if m and 1 <= int(m[1]) <= 12:
            return "", f"{year}-{int(m[1]):02d}"
    m = _Y.search(s)
    return ("", m[1]) if m else ("", "")


def span_of(s, year=""):
    """'시작~끝' 한 칸. 끝에 해가 없으면 시작의 해를 쓴다(끝이 시작보다 앞이면 끝은 비움)."""
    a, _, b = clean(s).partition("~")
    d1, p1 = date_of(a, year)
    y = (p1 or year or "")[:4]
    d2, _ = date_of(b, y) if b else ("", "")
    if d1 and d2 and d2 < d1:
        d2 = ""
    return d1, p1, d2


def month_of(y, m):
    """해 칸과 달 칸을 이은 기간."""
    y, m = _Y.search(clean(y)), clean(m)
    if not y:
        return ""
    k = re.fullmatch(r"0?([1-9]|1[0-2])(?:\.0)?\s*월?", m)
    return f"{y[1]}-{int(k[1]):02d}" if k else y[1]


def clock(s):
    m = re.search(r"(?<![0-9:])([01]?[0-9]|2[0-3])\s*:\s*([0-5][0-9])", clean(s))
    if m and (int(m[1]) or int(m[2])):
        return f"{int(m[1]):02d}:{m[2]}"
    return ""


def weekdays(s):
    s = clean(s)
    s = re.sub(r"[0-9]+\s*월(?!요일)|공휴일|휴관일|월\s*[0-9]+\s*회|매월|격월|개월|요일|둘째|셋째|첫째|넷째", " ", s)
    if re.search(r"매일|상시", s):
        return ""
    if "평일" in s:
        return "평일"
    got = [d for d in "월화수목금토일" if re.search(rf"(?<![가-힣]){d}(?![가-힣])", re.sub(r"(?<=[월화수목금토일])(?=[월화수목금토일])", " ", s))]
    return "".join(got)


# ── 이름 지우기 ──
_ROLE = (r"작가|시인|소설가|동화작가|그림책작가|저자|강사|교수|박사|대표|선생님|선생|감독|배우|성우|아나운서|기자|피디|PD|의사|변호사|건축가|평론가|비평가|연구원|연구가|연구소장|소장|"
         r"관장|원장|기자|만화가|웹툰작가|화가|가수|성악가|피아니스트|음악가|철학자|역사학자|과학자|천문학자|물리학자|번역가|편집자|유튜버|크리에이터|셰프|요리사|카피라이터|조향사|전시해설가|수녀|판사|검사|경찰관|프로파일러|공학자|미술사가|미술평론가|서평가|컬럼니스트|조사관|천체사진가|발명가|인생발명가|미술치료사|치료사|상담사|지도사|아저씨|아나운서|훈련사|북튜버|고전연구가|바리스타|소믈리에|큐레이터|해설사|코치|멘토|님|씨|스님|신부|목사|기획자|디자이너|여행가|탐험가|사진가|사진작가|일러스트레이터|에세이스트|칼럼니스트|스토리텔러|마술사|무용가|안무가|지휘자|원사|사서|명예교수|동화구연가|활동가|전문가|이사장|이사|본부장|센터장|팀장|국장|부장|차장|실장|장관|의원|선수|명장|명인|장인|훈장|회장|총장|학장")
_SN = personal.SURNAME
_NM = rf"(?:[{_SN}][가-힣]{{1,2}}|(?:남궁|황보|제갈|사공|선우|독고)[가-힣]{{1,2}})"
_BEFORE = re.compile(rf"(?<![가-힣])({_NM})(\s*(?:(?:그림책|영화|아동문학|웹툰|동화|시골|고전|여행|사진|방송|환경|만화|청소년|추리|역사)\s?)?(?:{_ROLE})(?=$|[^가-힣]|와|과|의|가|이|은|는|을|를|님|초청|특강|강연|북|편|에게|에서|선생|작가))")
_AFTER = re.compile(rf"((?:작가|강사|교수|저자|시인|소설가|감독|박사|진행|지은이|글쓴이|강연자|출연|with|By|by|강연)\s*[:：(<\[]?\s*)({_NM})(?=$|[^가-힣]|의(?:\s|$)|와의|과의|작가|님|편)")
_ALONE = re.compile(rf"(?<=[\[(<'‘「-])\s*({_NM})\s*(?=[\])>'’」])")
_TALK = re.compile(r"강연|특강|만남|인문|북\s*토크|토크|콘서트|초대석|소사이어티|초청|휴먼북|사람책")
_LIST = re.compile(rf"(?<=[,·&/])\s*{_NM}(?=\s*(?:{_ROLE}))")
_WITH = re.compile(rf"(?<![가-힣])({_NM})(?=(?:와|과)(?:의| 함께)|(?:이|가) (?:들려주는|쓴|만난|전하는|말하는|읽어주는|추천하는)|의 (?:북토크|북콘서트|강연|특강|인문학|콘서트|시선|이야기))")
# 이름 모양이지만 이름이 아닌 낱말(제목에 흔한 것). 앞뒤 역할 말과 붙어도 지우지 않는다
_COMMON = set("""
전문 지역 신진 동화 우리 이웃 여행 인기 유명 현직 전직 원화 원작 신인 한국 대표 마을 주민 시민 공동 도서 현대 근대 고전 문화 국내 국제 전업 신춘 방송 연극 영화 공연 무용 음악
기획 기자 명사 부모 엄마 아빠 가족 어린이 청소년 성인 유아 노인 여성 남성 장애인 지도 책임 전담 전임 전공 전시 전체 전통 전국 전자 주말 주중 주간 주제 주요 정기 정규 정식 정원 정보 정책 정신
이달의 이번 이제 이색 이런 이것 이상 이야기 이미지 이순신 이용자 이주민 이모 이웃집 하루 하반기 하나 하늘 하늘의 한글 한옥 한복 한책 한달 한줄 한여름 한밤 한자 한문 한시 한평생
조선 조선시 조각 조금 고려 고교 고민 고등 고래 고양이 고양시 고시 고향 신간 신나는 신비 신문 신규 신중년 신입 신화 신체 신중 최고 최신 최강 최초 최소한 최우수 최애
강연 강의 강좌 강사 강남 강북 강원 강동 박물관 박사 김치 김밥 김장 장르 장난감 장미 장편 장애 장수 임금 임시 임신 오늘 오후 오전 오감 오페라 오픈 오월 오르골 서울 서가 서점 서재 서예 서평 서로 서양 서툰
안전 안녕 안산 안내 송년 송편 류 홍보 문학 문해력 문장 문제 문해 문예 문화재 문구 손글씨 손님 손바닥 손뜨개 배움 배우 배우기 배리어 배경 백제 백일장 백세 백년 백두 허브 남도 남자 남녀 남은 심리 심화 심야 심리학 노래 노년 노벨 노동
하모니 하모 곽 성격 성교육 성장 성공 성경 성우 차 차세대 차담 주부 주니어 주인공 주식 주역 주경 우주 우수 우울 우리들 우리말 우리집 우리동 구연 구성 구립 구민 구비 민화 민요 민속 민주 민간 민중 진로 진짜 진행 진심 진정한 지구 지혜 지식 지금 지도자 지역민 지방
엄마표 엄마와 채식 채소 채움 원예 원어민 원데이 원두 원예사 천체 천문 천연 천자문 천 방학 방문 방구석 방과후 공예 공방 공감 공간 공룡 공부 공유 공모 공원 공공 공무원 현장 현악 현실 함께 함께하 변화 변신 염색 여름 여성들 여행지 여행 여우 여자 여유 여가 추억 추천 추석 추리 도전 도시 도예 도서관 도란 도자기 도구 소설 소리 소통 소원 소품 소중한 소녀 소년 석고 선물 선배 선거 선생 선정 설날 설화 설명 마음 마술 마을 마케 마법 마크라 마당 마스크 마라톤 길 길위의 연극 연주 연말 연구 연령 연애 연습 연휴 위인 위대한 위로 표현 표지 명작 명상 명화 명절 명사 명언 명예 기초 기획 기후 기억 기록 기술 기본 기적 기타 기쁨 반려 반짝 반고흐 왕초보 왕실 왕 금융 금요 금속 옥상 옥 육아 육아맘 인문 인공 인형 인생 인권 인문학 인터 인디 인물 맹 제로 제과 제주 제2 모두 모래 모여 모임 모빌 모둠 모닝 탁상 탁구 국악 국어 국민 국가 국제
그림 봄맞이 책방 자연 자녀 자기 자서전 생활 생각 생태 초등 초보 초청 클래식 웹툰 환경 과학 역사 미술 미래 건강 경제 부동산 재테크 북 캘리 사진 사람 사서 상담 세계 시니어 시 수학 수업 수채화 스토리 디지털 드론 동네 동양 동요 동시 독립 독서 독자 두 데뷔 대학 대화 대한 다문화 다 나의 나만의 너 내가 내 네 누구나 느린 
전래 전설 전설의 전쟁 전기 전선 전주 전라 전북 전남 황금 황혼 황제 황 권리 권장 안무 안데르센 유럽 유명한 유튜브 유쾌한 유아기 유산 유네스코 유화 유기 유익한 윤리 윤독 고 고3 고1 고전문 지구를 우주로 권리를 방울이 소리야 주부의 반하다 이모토 성적을 오늘의 공작소 마사지 하루키 하라리 마티스 주머니 반딧불 구하는 인디고 강연자 제임스 한겨울 모파상 고무신 마들렌 오스틴 오로라 선생님 오빠들 손글 지사업 인형극 양주고 도슨트 유령 이웃들 기념 위한 고양 변경 오조봇 위인들 백투더 하는 모집 신라의 권력의 인천의 하지 손오공 원더풀 공정 신문지 지렁이 이토록 배우들 연구소 왕과 왕자 이용한 고학년 저학년 유아반 한석봉 정규반 정년이 천재 기법을 강연내 추가 성장기 방송국 도보 공학자 하여 심곡 선녀 백자 남명 성포 한양대 석남 도리 금손 문명 조정 소방관 전각가 도전기 주하 현단 신석 도토리
엄마들 반려견 손유희 고급반 서대문 이다 한방 제대로 전자책 오전반 오후반 전하는
양육자 마인드 인물들 문학편 김선생
양육 양말 양모 양성 양주 양식 양자 양초 손 백 심 하 허 남 노 정 성 차 주
""".split())


def hide_people(v, known=None, found=None, writers=None):
    """제목 속 사람 이름을 [이름 지움] 으로. 역할 말(작가·강사·교수 등)이 앞뒤에 붙은 이름 모양만 지운다.
    known: 다른 제목에서 역할 말과 함께 나온 이름들 — 역할 말 없이 나와도 지운다. found: 이번에 찾은 이름을 담을 집합.
    writers: 책 목록의 지은이 이름들 — 마찬가지로 지운다('윤동주 시 읽기'처럼 책 주제로 나온 이름까지 지워지는 것은 감수한다)."""
    s = CA.scrub(clean(v))
    if not s:
        return s

    def keep(n):
        n = n.strip()
        return n in _COMMON or (len(n) == 3 and personal._NOT_NAME.search(n)) or (len(n) == 3 and n[:2] in _COMMON and n[2] in "의한로은는이가을를와과도에속")

    def gone(n, tail=""):
        if found is not None and len(n.strip()) == 3 and personal.is_name(n.strip()):
            found.add(n.strip())
        return personal.GONE + tail
    s = _BEFORE.sub(lambda m: m[0] if keep(m[1]) else gone(m[1], m[2]), s)
    s = _AFTER.sub(lambda m: m[0] if keep(m[2]) or re.match(rf"\s*(?:{_ROLE})", s[m.end():]) and len(m[2]) == 2 else m[1] + gone(m[2]), s)
    s = _WITH.sub(lambda m: m[0] if len(m[1]) != 3 or keep(m[1]) or not personal.is_name(m[1]) else gone(m[1]), s)
    s = re.sub(rf"(?<![가-힣])({_NM})(?=\s*(?:사람책|휴먼북))", lambda m: m[0] if not personal.is_name(m[1]) or keep(m[1]) else gone(m[1]), s)
    s = _LIST.sub(lambda m: m[0] if keep(m[0]) else gone(m[0]), s)
    if _TALK.search(s):
        s = _ALONE.sub(lambda m: m[0] if len(m[1]) != 3 or keep(m[1]) or not personal.is_name(m[1]) else gone(m[1]), s)
    names = (known or set()) | (writers or set())
    if names:
        s = re.sub(r"(?<![가-힣])([가-힣]{3})(?=$|[^가-힣]|와|과|의|이|가|은|는|에게|표\s)", lambda m: personal.GONE if m[1] in names and not keep(m[1]) else m[0], s)
    s = re.sub(rf"\[{re.escape(personal.GONE)} 지움\]", personal.GONE, s)          # 지운 표시를 또 지운 것
    return personal.hide_labeled(s)


# ── 대상·주제 ──
TARGETS = [
    ("영유아", r"영\s*유?아|유아|개월|어린이집|유치원|미취학|북스타트|(?<![0-9])[3-7]\s*세|[4-7]\s*[~-]\s*[5-9]\s*세|태교|임산부|예비\s*부모"),
    ("초등", r"초등|초\s*[1-6]|어린이(?!집|\s*자료실)|아동|초[·,]?중|(?<![0-9])(?:8|9|10|11|12)\s*세"),
    ("청소년", r"청소년|중학|고등|고교|중등|중\s*[1-3]|고\s*[1-3](?![0-9])|중고생|중·고"),
    ("성인", r"성인|일반|청년|신중년|50\s*(?:세|대|플러스|\+)|학부모|부모(?!님?\s*(?:동반|동행|함께))|주부|직장인|대학생|양육자|중장년|신중년|어른(?!이)|교사|지도자"),
    ("어르신", r"어르신|노인|시니어|실버|노년|[67][05]\s*세\s*이상"),
    ("가족", r"가족|보호자|부모님?\s*(?:동반|동행|함께)|엄마(?:랑|와)|아빠(?:랑|와)|부모\s*(?:와|\+|&)|자녀(?:와|랑|\s*동반)|\+\s*(?:보호자|부모|아이)|양육자\s*(?:와|\+)"),
    ("장애인", r"장애"),
    ("누구나", r"누구나|전\s*연령|제한\s*없음|시민|구민|군민|도민|주민|이용자|^전체$|^전체\s*(?:이용|관람)|^모두$|모든\s*(?:분|연령)"),
]
TOPICS = [   # 위에서부터 처음 맞는 하나
    ("디지털·AI", r"정보화|미디어|커팅\s*플로터|(?<![A-Za-z])[AV]R(?![A-Za-z])|(?<![A-Za-z])AI(?![A-Za-z])|인공\s*지능|챗\s*GPT|ChatGPT|코딩|로봇|드론|3D|메이커|스마트폰|디지털|유튜브|영상\s*(?:편집|제작)|컴퓨터|엑셀|파이썬|아두이노|메타버스|키오스크|레이저\s*커터|캔바|미리캔버스|웹툰|SNS|앱\s*만들기"),
    ("외국어", r"Grammar|(?<![A-Za-z])ABC(?![A-Za-z])|영어|English|중국어|일본어|스페인어|프랑스어|베트남어|한국어|회화(?!\s*전)|파닉스|외국어|storytime|story\s*time"),
    ("과학·수학", r"천체|관측|주산|암산|생물|숲\s*(?:해설|체험)|탄소|과학|수학|천문|별자리|우주|실험|생태|환경|기후|곤충|식물|발명|스팀|STEAM|보드\s*게임"),
    ("건강·생활", r"마사지|뱅쇼|샌드위치|쿠키(?!런)|케이크|타코|음식|김장|차\s*문화|다도|건강|요가|필라테스|명상|체조|요리|쿠킹|베이킹|커피|바리스타|재테크|부동산|경제|금융|정리\s*수납|심리|상담|부모\s*교육|양육|육아|성교육|스트레칭|댄스|타로|웰다잉"),
    ("미술·공예", r"스케치|크로키|캐리커[처쳐]|재봉|그림\s*교실|원화|미술|그림\s*그리기|드로잉|수채|민화|공예|캘리|서예|북아트|팝업북|만들기|클레이|뜨개|자수|도자기|도예|목공|꽃|원예|비누|캔들|일러스트|사진|퀼트|가죽|종이접기|스크래치|펜화|보태니컬|색연필"),
    ("음악·공연", r"음악|공연|연주|콘서트(?!.*(?:북|인문))|오케스트라|클래식|국악|우쿨렐레|기타\s*(?:교실|배우)|피아노|하모니카|뮤지컬|연극|인형극|마술|노래|합창|오카리나|칼림바|해금|가야금|버블쇼|난타|국악극|퓨전극|아동극|매직"),
    ("역사·인문", r"역사|한국사|세계사|인문|철학|고전|신화|한자|천자문|문화재|유산|답사|탐방|박물관|미학|명화|영화로|길\s*위의"),
    ("작가 만남·강연", r"작가|저자|북\s*토크|북\s*콘서트|강연|초청"),
    ("글쓰기·토론", r"글쓰기|글짓기|논술|토론|토의|에세이|자서전|시\s*쓰기|창작|문예(?!약)|수필|시인|시집|문장|시\s*창작|신문|NIE|스피치|발표|문해력|그림책\s*(?:만들|제작|작가\s*되)|책\s*(?:만들|쓰기)|하브루타"),
    ("책놀이·독서", r"책|독서|동화|이야기|구연|북스타트|읽기|읽어|도서관|북|서평|필사|낭독|문학|시(?=\s)|소설"),
    ("놀이·체험", r"놀이|체험|게임|레고|블록|퀴즈|축제|행사"),
]
NOT_PROGRAM = re.compile(r"전집\s*대출|몽땅\s*대출|꾸러미\s*(?:\(전집\)\s*)?(?:신청|배부|수령|대출)|사물함|휴관|(?:대출|이용)\s*(?:정지|중단|안내)|회원\s*증|자료실\s*(?:이용|운영)\s*(?:안내|시간)|점검|^테스트|^test\b|열람실\s*(?:운영|이용)|"
                         r"안심\s*도서|방문\s*(?:사전\s*)?예약|방문예약|단체\s*견학|무료\s*배포|반납|공사(?!례|명)|구매\s*희망|희망\s*도서|책\s*읽는\s*가족\s*신청|자원\s*봉사자?\s*(?:모집|신청)|견학\s*(?:신청|접수)|대관|대피\s*훈련|홈페이지|도서\s*기증|이용자\s*모집|^데이터\s*미집계$", re.I)
KIND = [("영화상영", r"영화\s*(?:상영|관람)|시네마|DVD\s*상영|상영회|영화의\s*날|토요\s*애니"), ("전시", r"전시|원화전|원화\s*전|展"),
        ("공연", r"공연|음악회|콘서트|인형극|연극|버블쇼|마술쇼")]


def ages(s, year=""):
    """'0세 ~ 99세'·'1927세 ~ 2007세'(태어난 해를 적은 것)처럼 나이의 폭으로 적힌 대상."""
    m = re.search(r"(?<![0-9])([0-9]{1,4})\s*(?:개월|세)?\s*(?:부터|~)\s*(?:만\s*)?([0-9]{1,4})\s*세", s)
    if not m:
        return ""
    a, b = int(m[1]), int(m[2])
    if a > 1900 and b > 1900:
        if not year:
            return ""
        a, b = int(year) - b, int(year) - a
    if not 0 <= a <= b <= 110:
        return ""
    if a <= 7 and b >= 60:
        return "누구나"
    out = [n for n, lo, hi in (("영유아", 0, 7), ("초등", 8, 13), ("청소년", 14, 18), ("성인", 19, 64), ("어르신", 65, 110)) if a <= hi and b >= lo]
    if "성인" in out and "어르신" in out and a < 50:
        out.remove("어르신")
    return "+".join(out)


def target_of(s, year=""):
    s = clean(s)
    if not s:
        return ""
    s = re.sub(r"\([^)]*\)", lambda m: m[0] if re.search(r"세|초|중|고|개월|학년|성인|유아|보호자|부모|가족", m[0]) else " ", s)
    if re.search(r"자녀를?\s*둔|자녀의", s):
        return "성인"
    old = ages(s, year) if re.search(r"[0-9]\s*세\s*~|[0-9]\s*~\s*[0-9]+\s*세", s) else ""
    if old:                                 # 나이의 폭으로 적힌 부분은 빼고 나머지 낱말을 더한다('유아 6~7세, 초등 1~3학년')
        s = re.sub(r"(?:만\s*)?[0-9]{1,4}\s*세?\s*~\s*(?:만\s*)?[0-9]{1,4}\s*세", " ", s)
    got = [n for n, p in TARGETS if n in old.split("+") or re.search(p, s)]
    if not got:
        m = re.search(r"(?<![0-9])([1-6])\s*[~-]?\s*[1-6]?\s*학년", s)
        got = ["초등"] if m else []
    if len(got) > 1 and "누구나" in got and not re.search(r"누구나|^전체", s):
        got.remove("누구나")      # '시민(성인)'·'성인 구민'은 성인
    return "+".join(got)


def topic_of(s):
    s = re.sub(r"[가-힣0-9A-Za-z]*도서관(?!에서|이|은|을)|원북원[가-힣]*|책\s*잔치", " ", s)      # '환경도서관'·'○○ 책 잔치' 같은 이름은 주제가 아니다
    for n, p in TOPICS:
        if re.search(p, s, re.I):
            return n
    return ""


def seats_in(s):
    """대상 칸 글에 '성인 25명'처럼 사람 수가 딱 하나 적혀 있으면 정원."""
    m = re.findall(r"([0-9]{1,3})\s*명", clean(s))
    return int(m[0]) if len(m) == 1 and not re.search(r"[0-9]\s*팀|1\s*명|이상|이하", clean(s)) else None


# ── 책 ──
def isbn13(v):
    """검사 숫자가 맞는 열세 자리만. 엑셀에서 뭉개진 '9.79E+12'·'9791190000000'은 버린다. 열 자리는 열세 자리로 바꾼다(11 로 시작하는 열 자리는 979-11 번호를 잘못 줄인 것이라 버린다)."""
    for t in re.findall(r"[0-9]{13}|[0-9]{9}[0-9Xx]", re.sub(r"(?<=[0-9])-(?=[0-9Xx])", "", str(v or ""))):
        if len(t) == 13:
            if t[:3] in ("978", "979") and not t.endswith("00000") and sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(t)) % 10 == 0:
                return t
        elif not t.startswith("11") and sum((10 if c in "Xx" else int(c)) * (10 - i) for i, c in enumerate(t)) % 11 == 0 and not t.endswith("0000") and len(set(t)) > 2:
            b = "978" + t[:9]
            return b + str(-sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(b)) % 10)
    return ""


def class_of(call):
    """청구기호에서 십진분류 세 자리(앞의 세 자리 수)만."""
    m = re.search(r"(?<![0-9])([0-9]{3})(?:\.[0-9]+)?(?=[-\s가-힣ㄱ-ㅎ]|$)", clean(call))
    return m[1] if m else ""


def year4(v):
    m = _Y.search(clean(v))
    return m[1] if m and 1900 <= int(m[1]) <= 2030 else ""


_VOL = re.compile(r"(?:[.\s,_]|제|(?<=[가-힣)]))\s*([0-9]{1,3})(?:\s*권)?(?=\s*(?:$|[,.:：=(]|[가-힣]))")


def book_key(title):
    """책을 묶는 열쇠: 괄호·부제·나란한 외국어 제목을 떼고 권차는 남긴다. '(흔한남매의) 흔한 호기심. 8 : …' → '흔한호기심#8'."""
    s = clean(title)
    s = re.sub(r"\[[^\]]*\]|【[^】]*】", " ", s)
    s = re.sub(r"^\s*\([^)]*\)\s*", "", s) or s
    vol = ""
    m = re.search(r"\.\s*([0-9]{1,3})(?=\s*(?:$|[,.:：=(]|\s))", s) or re.search(r"(?<=[가-힣\s)!?])([0-9]{1,3})\s*권?\s*(?=$|[:：=(,])", s)
    head = re.split(r"\s*[:：=;/]\s*|\s+-\s+", s, maxsplit=1)[0]
    if m:
        vol = str(int(m[1]))
        if m.start() < len(head):
            head = s[:m.start()]
    head = re.sub(r"\([^)]*\)", " ", head)
    core = re.sub(r"[^0-9A-Za-z가-힣ㄱ-ㅎ一-龥]", "", head).lower()
    return f"{core}#{vol}" if vol and core else core


def first_author(a):
    s = re.sub(r"^(?:지은이|글쓴이|글|저자|원작)\s*[:：]?\s*", "", clean(a))
    m = re.fullmatch(r"([가-힣]+),\s*([가-힣]+(?: [가-힣]+)?)", s)
    if m and len(m[1]) + len(m[2].replace(" ", "")) >= 5 and not (personal.is_name(m[1]) and personal.is_name(m[2])):
        s = f"{m[2]} {m[1]}"                # '레이놀즈, 애런' → 애런 레이놀즈
    s = re.split(r"[;,/·|]|\s외\s|\s+(?:지음|글|저|씀|엮음|원작|그림|옮김|지은이|편저|공저|감독)|\[|\(|글[·.]그림|지음", s, maxsplit=1)[0]
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s).lower()


def press(p):
    s = re.sub(r"\((?:주|유|사|재)\)|㈜|주식회사|도서출판|출판사|\s", "", clean(p))
    return re.sub(r"[^0-9A-Za-z가-힣]", "", re.split(r"[:：(/]", s)[0]).lower()


# ── 지역·관 이름 ──
class Places:
    def __init__(self, code_rows, public=(), small=()):
        self.codes = U.Codes(code_rows)
        self.known = {(r["시도"], r["시군구"]) for r in code_rows}
        self.gu = collections.defaultdict(set)
        for s, g in self.known:
            self.gu[g].add(s)
        self.lib = collections.defaultdict(list)      # (시도, 시군구) → [(열쇠, 이름, 코드)]
        self.of = {}                                  # 도서관코드 → 국가통계 줄
        self.standard = {}                            # 전국 표준데이터: 원천번호 → 폴더(줄마다 지역이 다름)
        self.people = set()                           # 제목에서 역할 말과 함께 나온 사람 이름(지우는 데에만 씀)
        self.writers = set()                          # 책 목록의 지은이 이름(위와 같음)
        for rows, pub in ((public, True), (small, False)):
            for r in rows:
                sido, sgg = self.canon(r.get("행정구역"), r.get("시군구"))
                name, code = clean(r.get("도서관명")), clean(r.get("도서관코드")) if pub else ""
                if name and sgg:
                    self.lib[(sido, sgg)].append((self.key(name, sido, sgg), name, code))
                    if code:
                        self.of[code] = r

    def canon(self, sido, sgg):
        """지금 쓰는 시도·시군구 이름(광주·전남 통합, 인천 구 개편, '포항시 남구' → 포항시)."""
        sido, sgg = U.norm_sido(clean(sido)), clean(sgg)
        if sido in ("광주광역시", "전라남도"):
            sido = MERGED
        if not sido and len(self.gu.get(sgg, ())) == 1:
            sido = next(iter(self.gu[sgg]))
        sgg = U.norm_sgg(sido, sgg) if sgg or sido.startswith("세종") else ""
        return (sido, sgg) if not sgg or (sido, sgg) in self.known else (sido, "")

    def org(self, org, name=""):
        """제공기관·자료 이름에서 시도와 시군구. 모르면 빈칸."""
        text = clean(org) or clean(name).split("_")[0]
        t = re.sub(r"[_]", " ", text)
        sido = next((s for s in list(U.SIDO_ALIAS.values()) + [MERGED, "광주광역시", "전라남도"] if t.startswith(s)), "")
        rest = t[len(sido):].strip() if sido else t
        if "교육청" in rest.split(" ")[0]:
            rest = ""
        m = re.match(r"([가-힣]{1,4}?(?:시|군|구))(?=\s|$|도시|시설|관리)", rest)
        return self.canon(sido, m[1] if m else "")

    @staticmethod
    def key(name, sido="", sgg=""):
        s = re.sub(r"[\s·ㆍ・.()\[\]-]", "", name)
        for w in sorted({sido, sido[:2], "광주광역시" if sido == MERGED else "", "전라남도" if sido == MERGED else "", "인천광역시서구" if sgg == "서해구" else ""} - {""}, key=len, reverse=True):
            if len(w) > 2 and s.startswith(w):
                s = s[len(w):]
        s = re.sub(r"^(?:광역시|특별자치도|특별시)", "", s)
        s = re.sub(r"^[가-힣]*?교육청(?=.{3,})", "", s)
        if sgg:
            stem = sgg[:-1]
            for w in ("광주", "전남") if sido == MERGED else (short(sido),):
                if s.startswith((w + sgg, w + stem)) and w != stem:
                    s = s[len(w):]                          # '울산남구도산도서관' → 도산도서관
            m = re.match(rf"{sgg}|{stem}(?=시립|군립|구립|중앙|교육)|{stem}(?=[가-힣]{{2,}}도서관)", s)
            if m and len(s) - m.end() > 3:
                s = s[m.end():]
        s = re.sub(r"^(?:시립|군립|구립|도립|공립|립)(?=.{2,}도서관|.{3,}$)", "", s)
        return s

    def find(self, sido, sgg, name):
        """(시군구, 도서관코드, 이름표에 있나). 같은 시군구(시군구를 모르면 같은 시도)에서 열쇠가 똑같은 관이 하나일 때만."""
        if not name:
            return sgg, "", False
        areas = [(sido, sgg)] if sgg else [k for k in self.lib if k[0] == sido] if sido else []
        flat = name.replace(" ", "")
        hit = {(g, c or n) for s, g in areas for k, n, c in self.lib.get((s, g), []) if n.replace(" ", "") == flat}
        if len(hit) != 1:
            hit = {(g, c or n) for s, g in areas for k, n, c in self.lib.get((s, g), []) if k == self.key(name, s, g)}
        if not sgg and not hit:
            k0 = self.key(name, sido)
            hit = {(g, c or n) for s, g in areas for k, n, c in self.lib.get((s, g), []) if c and k == k0}
        if len(hit) != 1:
            return sgg, "", bool(hit)
        g, c = next(iter(hit))
        return g, c if c in self.of else "", True


_LIBNAME = re.compile(r"(?<![가-힣A-Za-z0-9])((?:[가-힣A-Za-z0-9·&]+\s?)?[가-힣A-Za-z0-9·]*(?:도서관|책마루|책놀이터|책문화센터|정보관))")
_NOTLIB = re.compile(r"^(?:작은|어린이|공공|시립|구립|군립|우리|숲속|이동|스마트|전자|학교|사람|장난감|찾아가는|관내|각|해당|모든|지역|새|책|그림책|야외|온라인|신나는|즐거운|여름|겨울)?\s?도서관$")


def lib_in(text):
    """글 속 도서관 이름 하나. 둘 넘게 나오거나 '작은 도서관'처럼 이름이 아니면 비운다."""
    got = []
    for m in _LIBNAME.finditer(clean(text)):
        n = m[1].strip()
        t = n.split(" ")
        if len(t) == 2 and not re.fullmatch(r"작은도서관|어린이도서관|도서관|시립도서관", t[1]):
            n = t[1]                        # '3층 산본도서관' → 산본도서관
        elif len(t) == 2 and re.search(r"[0-9]층|에서|으로|월|일$", t[0]):
            n = t[1]
        n = re.sub(r"(도서관)(?:도서관)+$", r"\1", n.replace(" ", ""))
        if not _NOTLIB.match(n) and len(n) <= 16 and n not in got:
            got.append(n)
    return got[0] if len(got) == 1 else ""


# ── 읽기 ──
def read_table(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        rd = csv.reader(f)
        head = next(rd, [])
        return head, [dict(zip(head, r)) for r in rd]


def load_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def license_ok(s):
    s = str(s or "")
    return bool(OK_LICENSE.search(s)) and not BAD_LICENSE.search(s)


STAMP = re.compile(r"^데이터\s*(?:기준|출력)\s*(?:일자?|일)$|^기준일자?$|^REFERENCE_DATE$")


class Source:
    """자료 하나: 표, 기준일, 지역."""

    def __init__(self, base, pk, state, places):
        self.pk, self.dir = pk, places.standard.get(pk) or os.path.join(base, "data", pk)
        st = state.get(pk, {})
        try:
            self.meta = load_json(os.path.join(self.dir, "meta.json"))
        except (OSError, ValueError):
            self.meta = {}
        self.name = st.get("목록명") or self.meta.get("자료") or ""
        self.org = self.meta.get("제공기관") or st.get("기관") or ""
        self.license = self.meta.get("이용조건") or st.get("이용허락범위") or ""
        self.url = self.meta.get("원천") or st.get("원천") or ""
        self.status = st.get("상태") or self.meta.get("상태") or ""
        self.date = date_of(self.meta.get("기준일") or "")[0]
        self.got = str(self.meta.get("수집일") or st.get("수집일") or "")
        self.sido, self.sgg = places.org(self.org, self.name)
        self.places = places

    def area(self, row, rule):
        """그 줄의 (시도, 시군구). 전국 자료는 줄마다 적힌 제공기관에서, 거기에 시군구가 없으면(교육청 등) 주소에서 읽는다."""
        if not rule.get("지역칸"):
            return self.sido, self.sgg
        sido, sgg = self.places.org(row.get(rule["지역칸"]))
        t = clean(row.get(rule.get("주소칸"))).split(" ")
        if not sgg and len(t) > 1:
            a, b = self.places.canon(t[0], t[1])
            if not sido or a == sido:
                sido, sgg = a or sido, b
        return sido, sgg

    def tables(self):
        out = []
        for d, _, fs in os.walk(self.dir):
            out += [os.path.relpath(os.path.join(d, f), self.dir) for f in fs if f.endswith(".csv.gz")]
        return sorted(out, key=lambda f: (f != "latest.csv.gz", f))

    def read(self, rel="latest.csv.gz"):
        return read_table(os.path.join(self.dir, rel))

    @staticmethod
    def stamped(head):
        return any(STAMP.match(re.sub(r"\s+", " ", c.strip())) for c in head)

    def stamp(self, row, head):
        """줄마다의 기준일 칸이 있으면 그것, 없으면 자료의 기준일(원천 수정일)."""
        for c in head:
            if STAMP.match(re.sub(r"\s+", " ", c.strip())):
                d = date_of(row.get(c))[0]
                if d:
                    return d
        return self.date


def pick_ok(row, rule):
    return all(re.search(p, clean(row.get(c))) for c, p in rule.get("고를줄", {}).items()) and \
        not any(re.search(p, clean(row.get(c))) for c, p in rule.get("버릴줄", {}).items()) and \
        (not rule.get("하나라도") or any(re.search(p, clean(row.get(c))) for c, p in rule["하나라도"].items()))


def own_name(row, rule):
    """'관꼴'이 있는 자료: 관 칸이 도서관 이름으로 끝날 때만 그 이름을 믿는다(운영기관 칸에는 시청·학습관도 적힌다)."""
    v = clean(row.get(rule["관"])).replace("ㆍ", "·")
    return (lib_in(v) or re.sub(r"\s", "", v)) if rule.get("관꼴") and re.search(rule["관꼴"], v) else ""


def lib_name(row, rule, names):
    n = rule.get("관값", "")
    if rule.get("관꼴"):
        n = own_name(row, rule)
    elif not n and rule.get("관"):
        n = clean(row.get(rule["관"]))
        n = rule.get("관바꿈", {}).get(n, n)
        pair = rule.get("관짝")
        if pair:
            n = (names.get(pair, {}) if isinstance(pair, str) else pair).get(re.sub(r"\s", "", n), "")
        elif n and rule.get("관꼬리") and not re.search(r"도서관|센터|학습원|학습관", n):
            m = re.fullmatch(r"(.+?)\s*(\([^)]*\))", n)
            n = m[1] + rule["관꼬리"] + m[2] if m else n + rule["관꼬리"]        # '스마트(모래내)' → 스마트도서관(모래내)
    if not n and rule.get("관글"):
        n = lib_in(row.get(rule["관글"]))
    n = re.sub(r"\s*\((?:임시|장기)?\s*휴관[^)]*\)", "", n)
    n = n.replace(" ", "") if re.search(r"도서관|문고", n) else n
    return "" if re.fullmatch(r"도서관사업소|기타|전체|공통|main|(?:사립|공립|스마트)?작은도서관|[가-힣]{2,3}시", n) else CA.scrub(n)


NEED = ("관", "관글", "지역칸", "주소칸", "공간", "넓이", "좌석", "층", "최소", "최대", "유료", "요금", "쉬는날", "방수", "종류", "제목", "분류", "대상", "정원", "참여", "횟수", "요일", "시각", "수강료", "재료비", "장소", "시작", "종료", "접수", "등록", "기간글",
        "책", "저자", "출판사", "출판연도", "ISBN", "청구기호", "독자", "기간", "달", "순위", "주제", "합계칸", "날마다", "줄세기", "둘째칸", "항목칸", "값")


POINT_KEYS = ("이름칸", "장소칸", "소재지", "맡은칸", "운영시간", "평일", "주말", "공휴일", "요일글", "쉬는칸", "권수", "권수글", "대출권수", "대출일수", "연때", "장비글")   # 거점 규칙의 칸


def columns_of(rule):
    got = [rule[k] for k in NEED if isinstance(rule.get(k), str)]
    if rule.get("목록") is None and "제목" not in rule and isinstance(rule.get("횟수"), str):
        got.remove(rule["횟수"])
    for k in ("고를줄", "버릴줄", "하나라도", "주제칸", "펼칸", "관칸"):
        got += list(rule.get(k, {}))
    for k in ("연월일", *POINT_KEYS):
        got += rule[k] if isinstance(rule.get(k), list) else [rule[k]] if k in POINT_KEYS and rule.get(k) else []
    for k in ("휴관셈", "일정"):
        one = rule.get(k, {})
        got += [one[c] for c in ("날", "해", "달", "날들", "글") if one.get(c)] + list(one.get("관칸", {}))
    got += [v[0] for v in rule.get("값칸", [])] + list(rule.get("나눔칸") or [] if isinstance(rule.get("나눔칸"), list) else [])
    for r in rule.get("긴표", []):
        got += list(r["고르기"]) + [r[k] for k in ("나눔칸", "나눔둘째") if r.get(k)]
    return got


def paired(rule):
    """대응표에 적을 '우리 칸←원천 칸'. 여러 칸을 쓰면 + 로 잇는다."""
    got = [(k, v) for k, v in rule.items() if k in (*NEED, *POINT_KEYS, "연월일")]
    got += [(k, v) for one in (rule.get("휴관셈"), rule.get("일정")) if one for k, v in one.items() if k in ("날", "해", "달", "날들", "글")]
    return "; ".join(f"{k}←{v if isinstance(v, str) else '+'.join(v)}" for k, v in got if isinstance(v, (str, list)))


def missing_columns(rule, head):
    return sorted(set(columns_of(rule)) - set(head))


PLACE_ONLY = "도서관은 장소뿐(여는 곳은 다른 기관)"


# ── 표 만들기 ──
def programs(src, rule, places, names):
    head, rows = src.read()
    hide = lambda v: hide_people(v, places.people, writers=places.writers)   # noqa: E731
    drop = collections.Counter()
    out = []
    for i, r in enumerate(rows, 1):
        if not pick_ok(r, rule):
            drop["고른 줄이 아님"] += 1
            continue
        title = hide(r.get(rule["제목"]))
        if personal.is_name(title) and title in places.writers | places.people:
            title = personal.GONE            # 제목이 사람 이름뿐
        if len(re.sub(r"[^0-9A-Za-z가-힣]", "", title.replace(personal.GONE, ""))) < 2:
            drop["제목 없음"] += 1
            continue
        if rule.get("유형") != "영화상영" and NOT_PROGRAM.search(title):
            drop["프로그램이 아닌 안내·신청"] += 1
            continue
        year, note = rule.get("연도", ""), [rule["표시"]] if rule.get("표시") else []
        d1 = p1 = d2 = why = ""
        if rule.get("연월일"):                                       # 해·달·날이 세 칸
            d1 = day(*(whole(r.get(c)) or 0 for c in rule["연월일"]))
            p1 = d1[:7]
        elif rule.get("기간글"):
            d1, p1, d2 = span_of(r.get(rule["기간글"]), year)
        elif rule.get("시작"):
            d1, p1 = date_of(r.get(rule["시작"]), year)
            d2 = date_of(r.get(rule["종료"]), year)[0] if rule.get("종료") else ""
        if p1:
            why = "시작일"
        for k, w in (("접수", "접수일"), ("등록", "등록일")):
            if not p1 and rule.get(k):
                p1 = date_of(r.get(rule[k]))[1]
                why = w if p1 else ""
        if not p1 and rule.get("기간값"):
            p1, why = rule["기간값"], "자료 이름"
        if d1 and d2 and d2 < d1:
            note.append("끝나는 날이 시작하는 날보다 앞")
            d2 = ""
        got = src.stamp(r, head)
        if p1 and not "2000" <= p1[:4] <= str(int((src.got or "2035")[:4]) + 1):
            note.append("날짜가 이상함(원천대로)")
        if re.search(r"폐강|취소|잠정\s*연기", title):
            note.append("폐강·취소라고 적힘")
        who = clean(r.get(rule.get("대상"))) if rule.get("대상") else ""
        group = target_of(who, (p1 or src.date)[:4])
        if not group:
            group = target_of(title)
            if group in ("누구나", "성인", "초등", "가족") and not re.search(r"성인|초등|초[1-6]|가족|어린이|시민|누구나", title):
                group = ""
            if group:
                note.append("대상은 제목에서")
        seat = whole(r.get(rule["정원"])) if rule.get("정원") else None
        if not seat:
            seat = seats_in(who)
            if seat:
                note.append("정원은 대상 칸에서")
        kind = rule.get("유형") or "강좌"
        if kind in ("강좌", "행사"):
            kind = next((k for k, p in KIND if re.search(p, title)), kind)
        if rule.get("묶은줄"):
            note.append("여러 강좌를 묶은 줄")
        lib = lib_name(r, rule, names)
        sido, sgg = src.area(r, rule)
        sgg, code, known_lib = places.find(sido, sgg, lib)
        if rule.get("관글") and not known_lib and not (rule.get("관꼴") and own_name(r, rule)):
            lib = ""                       # 글 속에서 찾은 이름은 국가통계 이름표에 있을 때만 믿는다
        if rule.get("관꼴") and not re.search(r"도서관(?!과)", clean(r.get(rule["관"]))):   # '교육도서관과'는 도서관이 아니라 시청의 과
            note.append(PLACE_ONLY)
        fee, stuff = (won(r.get(rule[k])) if rule.get(k) else None for k in ("수강료", "재료비"))
        out.append({
            "원천번호": src.pk, "줄": i, "기준일": got, "시도": sido, "시군구": sgg, "시군구코드": places.codes.by.get((sido, sgg), ""), "관": lib, "도서관코드": code,
            "유형": kind, "제목": title, "분류": hide(r.get(rule["분류"])) if rule.get("분류") else rule.get("분류값", ""), "대상": hide(who), "대상묶음": group,
            "주제": "영화" if kind == "영화상영" else topic_of(title), "기간": p1, "기간근거": why, "시작일": d1, "종료일": d2,
            "요일": weekdays(r.get(rule["요일"])) if rule.get("요일") else "", "시작시각": clock(r.get(rule["시각"])) if rule.get("시각") else "",
            "횟수": whole(r.get(rule["횟수"])) or "" if rule.get("횟수") else "", "정원": seat or "",
            "참여": "" if not rule.get("참여") or whole(r.get(rule["참여"])) is None else whole(r.get(rule["참여"])), "참여뜻": rule.get("참여뜻", "") if rule.get("참여") else "",
            "수강료": "" if fee is None else fee, "재료비": "" if stuff is None else stuff, "장소": hide(r.get(rule["장소"])) if rule.get("장소") else "", "되풀이": "", "표시": "; ".join(note)})
    if rule.get("달력"):
        out = fold_calendar(out, drop)
    return out, drop, len(rows)


def fold_calendar(rows, drop):
    """날마다 한 줄인 달력: 같은 관·제목이 60일 안에 이어지면 한 프로그램으로 묶고 줄 수를 횟수로 적는다."""
    groups, out = {}, []
    for r in sorted(rows, key=lambda r: (r["관"], r["제목"], r["시작일"] or r["기간"], r["줄"])):
        k = (r["관"], re.sub(r"\s", "", r["제목"]))
        g = groups.get(k)
        last = g and (g["종료일"] or g["시작일"])
        if g and r["시작일"] and last and (dt.date.fromisoformat(r["시작일"]) - dt.date.fromisoformat(last)).days <= 60:
            g["_날"].add(r["시작일"])
            g["종료일"] = max(last, r["종료일"] or r["시작일"])
            drop["같은 프로그램의 다른 날(한 줄로 묶음)"] += 1
            continue
        g = dict(r, _날={r["시작일"]})
        groups[k] = g
        out.append(g)
    for g in out:
        n = len(g.pop("_날"))
        if n > 1:
            g["횟수"] = g["횟수"] or n
            g["표시"] = "; ".join(x for x in (g["표시"], "달력의 여러 날을 묶음") if x)
    return sorted(out, key=lambda r: r["줄"])


def books(src, rule, places, names):
    head, rows = src.read()
    drop, out, seen = collections.Counter(), [], set()
    hold = re.compile(rule["뺄책"]) if rule.get("뺄책") else None
    for i, r in enumerate(rows, 1):
        g = lambda k: clean(r.get(rule[k])) if rule.get(k) else ""   # noqa: E731
        title = re.sub(r"^\[신착\]\s*", "", g("책"))
        rank = whole(g("순위"))
        if not pick_ok(r, rule):
            drop["고른 줄이 아님"] += 1
            continue
        if not re.search(r"[0-9A-Za-z가-힣一-龥]", title):
            drop["책 이름 없음"] += 1
            continue
        if hold and hold.search(title):
            drop["책이 아님(영상)"] += 1
            continue
        if rule.get("순위까지") and rank and rank > rule["순위까지"]:
            drop[f"{rule['순위까지']}위 밖"] += 1
            continue
        period = month_of(g("기간"), g("달")) if rule.get("달") else date_of(g("기간"))[1] if rule.get("기간") else rule.get("기간값", "")
        lib = lib_name(r, rule, names)
        note = []
        if rule.get("기간근거"):
            note.append("기간은 " + rule["기간근거"])
        if not period:
            note.append("기간 모름")
        raw = g("ISBN")
        isbn = isbn13(raw)
        if raw and not isbn and re.search(r"[0-9]{6}|E\+", raw):
            note.append("원천 ISBN 이 깨짐")
        sgg, code, _ = places.find(src.sido, src.sgg, lib)
        row = {"원천번호": src.pk, "줄": i, "기준일": src.stamp(r, head), "시도": src.sido, "시군구": sgg, "시군구코드": places.codes.by.get((src.sido, sgg), ""), "관": lib, "도서관코드": code,
               "목록": rule["목록"], "독자": g("독자") or rule.get("독자값", ""), "주제": CA.scrub(g("주제")) or rule.get("주제값", ""), "기간": period, "순위": rank or "",
               "대출횟수": "" if whole(g("횟수")) is None else whole(g("횟수")), "책이름": CA.scrub(title), "저자": g("저자"), "출판사": g("출판사").strip(" ,:;"), "출판연도": year4(g("출판연도")),
               "ISBN": isbn, "분류기호": class_of(g("청구기호")), "책묶음": "", "되풀이": "", "표시": "; ".join(note)}
        k = tuple(row[c] for c in ("관", "독자", "주제", "기간", "책이름", "저자", "출판사", "출판연도"))
        if k in seen:
            drop["같은 책이 같은 목록에 또 나옴(복본)"] += 1
            continue
        seen.add(k)
        out.append(row)
    return out, drop, len(rows)


def seats(v):
    """'365석'·'644석(칸막이포함)'·'120명(스탠딩포함)'의 수. '최대 3석'·'고정식 의자 230개 및 …'은 비운다."""
    m = re.fullmatch(r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.0+)?\s*(?:석|명)?\s*(?:\([^)]*\))?", clean(v))
    return int(m[1].replace(",", "")) or None if m else None


READING = re.compile(r"열람|노트북|학습실|자료실|러닝실")
ROOM_USE = [   # 위에서부터 처음 맞는 하나
    ("미디어·창작", r"미디어|스튜디오|창작|메이커|녹음|영상|촬영|(?<![A-Za-z])[AV]R(?![A-Za-z])|인터뷰룸|게임|편집|모션|크리에이터|다면체험"),
    ("강당·공연·다목적", r"강당|공연장|시청각|다목적|다용도|홀|극장|아트|어울마루|소극장|무대"),
    ("강의·교실", r"강좌|강의|강연|교실|교육|배움|체험|학습장|전산"),
    ("회의·동아리", r"세미나|회의|동아리|모임|스터디|그룹|토론|독서회|사랑방|컨퍼런스|커뮤니티|촌락|소통"),
    ("전시", r"전시|갤러리"),
]


def rooms(src, rule, places, names):
    """방 하나에 한 줄. 방 이름이 없거나 도서관 건물 전체·주차장을 적은 줄은 뺀다."""
    head, rows = src.read()
    drop, out = collections.Counter(), []
    for i, r in enumerate(rows, 1):
        if not pick_ok(r, rule):
            drop["고른 줄이 아님"] += 1
            continue
        g = lambda k: clean(r.get(rule[k])) if rule.get(k) else ""   # noqa: E731
        lib = lib_name(r, rule, names)
        sido, sgg = src.area(r, rule)
        sgg, code, known_lib = places.find(sido, sgg, lib)
        if rule.get("관글") and not known_lib and not (rule.get("관꼴") and own_name(r, rule)):
            lib = ""
        room = CA.scrub(g("공간"))
        if rule.get("관꼴"):                                   # '복정도서관 커뮤니티실' → 커뮤니티실
            for w in sorted({g("관"), lib, lib.replace("작은도서관", " 작은도서관")} - {""}, key=len, reverse=True):
                room = room.replace(w, " ")
            room = re.sub(r"\s+", " ", room).strip(" _-")
        if len(re.sub(r"[^0-9A-Za-z가-힣]", "", room)) < 2 or re.search(r"주차장|^(?:본관|별관|앞|야외)?\s*마당$", room) or re.search(r"도서관\s*(?:\([^)]*\))?$", g("공간")):
            drop["방 이름이 없음(건물 전체·주차장·마당)"] += 1
            continue
        note = [rule["표시"]] if rule.get("표시") else []
        low, high = seats(r.get(rule.get("최소"))), seats(r.get(rule.get("최대")))
        if high and high == rule.get("최대없음"):
            high = None
            note.append(f"원천의 최대 {rule['최대없음']}명은 한도를 두지 않은 값으로 보고 비움")
        n = whole(r.get(rule["방수"])) if rule.get("방수") else 1
        if n and n > 1:
            note.append(f"방 {n}개를 더한 넓이")
        kind = rule.get("구분") or ("열람 공간" if READING.search(room) and not re.search(r"회의|세미나|평생학습", room) else "모임·행사 공간")
        words = room + " " + g("종류")
        use = "열람" if kind == "열람 공간" else next((k for t in (room, words) for k, p in ROOM_USE if re.search(p, t)), "")
        pay = {"Y": "유료", "N": "무료", "무료": "무료", "유료": "유료"}.get(g("유료"), "")
        out.append({"원천번호": src.pk, "줄": i, "기준일": src.stamp(r, head), "시도": sido, "시군구": sgg, "시군구코드": places.codes.by.get((sido, sgg), ""), "관": lib, "도서관코드": code,
                    "구분": kind, "쓰임": use, "공간": room, "층": g("층"), "빌림": rule.get("빌림", ""), "넓이(㎡)": number(r.get(rule.get("넓이"))) or "", "좌석": seats(r.get(rule.get("좌석"))) or "",
                    "최소인원": low or "", "최대인원": high or "", "유료": pay, "요금": CA.scrub(g("요금")) if pay != "무료" else "", "쉬는날": g("쉬는날"), "되풀이": "", "표시": "; ".join(note)})
    return out, drop, len(rows)


def hours(r, spec):
    """운영시간: 한 칸이면 그 글, [시작, 끝] 두 칸이면 'HH:MM~HH:MM'. '휴관'은 그대로 둔다."""
    if not spec:
        return ""
    if isinstance(spec, str):
        return CA.scrub(clean(r.get(spec)))
    a, b = (re.sub(r"^([0-9]{1,2}:[0-9]{2}):[0-9]{2}$", r"\1", clean(r.get(c))) for c in spec)
    return f"{a}~{b}" if a and b and a != b or a == b == "00:00" else a


DAY_PART = {"평일": r"\(평일\)([^+]*)", "주말": r"\(주말\)([^+]*)", "공휴일": r"\(공휴일\)([^+]*)"}


def points(src, rule, places, names):
    """도서관 건물 밖에서 책을 빌리고 돌려주는 곳 하나에 한 줄. 원천에 없는 칸은 비운다."""
    if rule.get("일정"):
        return stops(src, rule, places)
    head, rows = src.read()
    drop, out = collections.Counter(), []
    for i, r in enumerate(rows, 1):
        if not pick_ok(r, rule):
            drop["고른 줄이 아님"] += 1
            continue
        g = lambda k: CA.scrub(clean(r.get(rule[k]))) if rule.get(k) else ""   # noqa: E731
        name, place = g("이름칸"), g("장소칸")
        if not name and not place:
            drop["이름·장소 없음"] += 1
            continue
        sido, sgg = src.area(r, rule)
        keeper = g("맡은칸") or rule.get("맡은값", "")
        _, code, _ = places.find(sido, sgg, keeper)
        note = [rule["표시"]] if rule.get("표시") else []
        time = {k: hours(r, rule.get(k)) for k in ("운영시간", "평일", "주말", "공휴일")}
        if rule.get("요일글"):
            time.update({k: (re.search(p, clean(r.get(rule["요일글"]))) or [""] * 2)[1].strip() for k, p in DAY_PART.items()})
        rest = g("쉬는칸")
        if time["공휴일"] == "00:00~00:00" and "공휴일" in rest:
            time["공휴일"] = "휴관"
        if "00:00~00:00" in time.values():
            note.append("시작과 끝이 모두 00:00(하루 종일인지 안 적은 것인지 모름)")
        if rule.get("권수글"):
            m = re.search(r"([0-9,]+)\s*권", clean(r.get(rule["권수글"])))
            n = whole(m[1]) if m else None
        else:
            part = [whole(r.get(c)) for c in ([rule["권수"]] if isinstance(rule.get("권수"), str) else rule.get("권수", []))]
            n = sum(part) if part and None not in part else None
        kind = next((k for p, k in rule.get("구분표", []) if re.search(p, name + " " + place)), rule["구분"])
        opened = date_of(r.get(rule["연때"])) if rule.get("연때") else ("", "")
        out.append({"원천번호": src.pk, "줄": i, "기준일": src.stamp(r, head), "시도": sido, "시군구": sgg, "시군구코드": places.codes.by.get((sido, sgg), ""), "구분": kind, "이름": name, "장소": place,
                    "소재지": g("소재지"), "맡은 곳": keeper, "도서관코드": code, **time, "쉬는날": rest, "권수": "" if n is None else n, "권수 뜻": rule.get("권수뜻", "") if n is not None else "",
                    "대출권수": whole(r.get(rule.get("대출권수"))) or "", "대출일수": whole(r.get(rule.get("대출일수"))) or "", "연 때": opened[0] or opened[1],
                    "장비": re.split(r"\[", g("장비글"))[0].strip(), "서는 요일": "", "첫날": "", "마지막날": "", "날수": "", "되풀이": "", "표시": "; ".join(note)})
    return out, drop, len(rows)


_STOP = re.compile(r"(?:[▶?]\s*)?(?:\[[^\]]*\]\s*)?(.*?)\(?\s*([0-9]{1,2}:[0-9]{2})\s*~\s*([0-9]{1,2}:[0-9]{2})\)?\s*(.*)")


def stops(src, rule, places):
    """이동도서관 날마다의 일정('창우 부영 APT15:00~16:30(관리사무소 앞)') → 정류장 하나에 한 줄.
    같은 곳의 다른 표기는 규칙의 '이름맞춤'에 적은 것만 합치고, 시간·자리는 가장 가까운 날의 것을 쓴다."""
    head, rows = src.read()
    how, drop, by = rule["일정"], collections.Counter(), collections.defaultdict(list)
    for i, r in enumerate(rows, 1):
        text, d = clean(r.get(how["글"])), date_of(r.get(how["날"]))[0]
        m = _STOP.fullmatch(text)
        if re.search(how["버릴글"], text) or not d or not m:
            drop["정류장 일정이 아님(휴관·견학·행사·안내)"] += 1
            continue
        name, spot = m[1].strip(), m[4].strip()
        if re.search(how.get("이름이뒤", "$^"), name):
            name, spot = spot, ""
        inside = re.findall(r"\(([^()]*)\)", name + spot)
        name = re.sub(r"\([^()]*\)", "", name).strip(" (")
        shown = re.split(r"[(▶]", name)[-1].strip()                   # '야외 이동도서관(미사호수공원 물놀이장 옆' → 미사호수공원 물놀이장 옆
        key = re.sub(r"아파트|APT|ART|\s", "", name)
        if not key:
            drop["정류장 이름 없이 시간만"] += 1
            continue
        by[how.get("이름맞춤", {}).get(key, key)].append((d, i, shown, inside[-1] if inside else "", f"{m[2]}~{m[3]}"))
    out = []
    end = min(max((x[0] for v in by.values() for x in v), default=""), src.got or "9999")
    for v in by.values():
        v.sort()
        days = sorted({x[0] for x in v})
        if days[-1] < how["이날부터"]:
            drop[f"{how['이날부터']} 앞에 끝난 정류장의 날"] += len(v)
            continue
        drop["같은 정류장의 다른 날(한 줄로 묶음)"] += len(v) - 1
        last = v[-1]
        week = collections.Counter("월화수목금토일"[dt.date.fromisoformat(d).weekday()] for d in days[-20:])
        top, n = week.most_common(1)[0]
        out.append({**dict.fromkeys(POINT_COLS, ""), "원천번호": src.pk, "줄": last[1], "기준일": end, "시도": src.sido, "시군구": src.sgg, "시군구코드": places.codes.by.get((src.sido, src.sgg), ""), "구분": rule["구분"], "이름": last[2],
                    "장소": next((x[3] for x in reversed(v) if x[3]), ""), "맡은 곳": rule.get("맡은값", ""), "운영시간": last[4], "서는 요일": top if n >= 0.8 * min(len(days), 20) and len(days) >= 5 else "",
                    "첫날": days[0], "마지막날": days[-1], "날수": len(days), "표시": rule.get("표시", "")})
    return sorted(out, key=lambda r: (r["마지막날"], r["이름"]), reverse=True), drop, len(rows)


def point_key(r):
    t = re.sub(r"[^0-9a-z가-힣]", "", (r["이름"] or r["장소"]).lower())
    return (r["시도"], r["시군구"], r["구분"], t) if t else None


def room_key(r):
    return (r["시도"], r["시군구"], r["도서관코드"] or r["관"], re.sub(r"[^0-9a-z가-힣]", "", r["공간"].lower())) if r["관"] else None


def usage(src, rule, places, names):
    parts = rule.get("표") or {"latest.csv.gz": rule}
    out, drop, n = [], collections.Counter(), 0
    for rel, one in parts.items():
        head, rows = src.read(rel)
        lost = missing_columns(one, head)
        if lost:
            raise KeyError(f"{rel}: {', '.join(lost)}")
        n += len(rows)
        out += usage_table(src, one, head, rows, places, names, drop)
    return out, drop, n


def usage_table(src, rule, head, rows, places, names, drop):
    out, sums, last = [], {}, ""
    closed = collections.defaultdict(set)

    def put(i, r, lib, item, unit, kind, val, period="", by="전체", part="", role="관합계", note=""):
        if val is None:
            drop["값이 수가 아님"] += 1
            return
        if rule.get("지자체합") and role == "관합계":
            role = "지자체합계"
        sgg, code, _ = places.find(src.sido, src.sgg, lib)
        when = src.stamp(r, head) if r else src.date
        if kind in NOW and not period and src.stamped(head):
            period = when[:7]                       # 줄마다 기준일이 있는 자료만. 포털이 적은 날짜는 파일보다 옛것일 때가 있어 기간으로 쓰지 않는다
        out.append({"원천번호": src.pk, "줄": i, "기준일": when, "시도": src.sido, "시군구": sgg, "시군구코드": places.codes.by.get((src.sido, sgg), ""),
                    "관": lib, "도서관코드": code, "항목": item, "단위": unit, "기간": period, "값": val, "값성격": kind,
                    "나눔기준": by, "나눔": part, "줄구실": role, "되풀이": "", "국가통계 값": "", "국가통계 대비": "", "표시": "; ".join(x for x in (rule.get("표시", ""), note) if x)})

    for i, r in enumerate(rows, 1):
        if not pick_ok(r, rule):
            drop["합계 줄 등 고른 줄이 아님"] += 1
            continue
        lib = lib_name(r, rule, names)
        if "관거름" in rule and lib in rule["관거름"]:
            drop["관을 알 수 없는 줄"] += 1
            continue
        if rule.get("휴관셈"):                                       # 쉬는 날의 달력 → 해마다 쉰 날 수
            for name, d in closed_days(r, rule["휴관셈"], lib):
                closed[(name, d[:4])].add(d)
            continue
        period = date_of(r.get(rule["기간"]))[1] if rule.get("기간") else rule.get("기간값", "")
        if rule.get("줄세기"):                                       # 대출 한 건마다 한 줄 → 달마다 센 수
            p = date_of(r.get(rule["줄세기"]))[1]
            if not p or (rule.get("달고르기") and not re.search(rule["달고르기"], p)):
                drop["날짜 없음·고른 달이 아님"] += 1
                continue
            last = max(last, p)
            k = (lib, p[:4] if rule.get("해로") else p, rule["항목"], rule["단위"], rule["성격"])
            sums[k] = sums.get(k, 0) + 1
            continue
        if rule.get("날마다"):                                       # 날마다의 줄 → 달마다 더함
            p = date_of(r.get(rule["날마다"]))[1]
            if not p:
                drop["날짜 없음"] += 1
                continue
            last = max(last, p)
            vals = [(v[1], v[2], v[3], number(r.get(v[0]))) for v in rule.get("값칸", [])]
            if rule.get("주제칸"):
                vals += [(*rule["주제항목"], number(r.get(c)), t) for c, t in rule["주제칸"].items()] + [(*rule["주제항목"], number(r.get(rule["합계칸"])))]
            for v in vals:
                if v[3] is not None:
                    k = (lib, p, *v[:3], *v[4:])
                    sums[k] = sums.get(k, 0) + v[3]
            continue
        if rule.get("관칸"):                                         # 관마다 칸이 있는 표
            for c, (name, item, unit, kind) in rule["관칸"].items():
                put(i, r, name, item, unit, kind, number(r.get(c)), period)
            continue
        for one in rule.get("긴표", []):                             # 항목이 줄로 놓인 표
            if not all(re.search(p, clean(r.get(c))) for c, p in one["고르기"].items()):
                continue
            part = clean(r.get(one["나눔칸"])).replace(one.get("나눔빼기", "\0"), "") if one.get("나눔칸") else ""
            if part and one.get("나눔기준") == "주제":
                part = subject(part)
            two = clean(r.get(one["나눔둘째"])) if one.get("나눔둘째") else ""
            note = one.get("표시", "") or one.get("표시해", {}).get(period, "")
            kind = "해 일부 합" if one.get("표시해", {}).get(period) else one["성격"]
            put(i, r, lib, one["항목"], one["단위"], kind, number(r.get(rule["값"])), period if kind != "누적" else "", (one.get("나눔기준", "전체") + ("·자료" if two else "")),
                f"{part}·{two}" if two else part, "내역" if part else "관합계", note)
        # 넓은 표
        part = "·".join(x for x in (clean(r.get(c)) for c in rule["나눔칸"]) if x) if isinstance(rule.get("나눔칸"), list) else ""
        by0 = rule.get("나눔기준", "전체") if part else "전체"
        role0 = "내역" if part or rule.get("모두내역") else "관합계"
        for c, item, unit, kind in rule.get("값칸", []):
            put(i, r, lib, item, unit, kind, number(r.get(c)), period, by0, part, role0)
        if rule.get("펼칸"):
            item = rule["항목짝"].get(clean(r.get(rule["항목칸"])))
            if not item:
                drop["모르는 항목"] += 1
                continue
            for c, t in rule["펼칸"].items():
                put(i, r, lib, item, rule["펼단위"], rule["펼성격"], number(r.get(c)), period, rule["나눔기준"], t, "내역")
            put(i, r, lib, item, rule["펼단위"], rule["펼성격"], number(r.get(rule["합계칸"])), period)
        elif rule.get("주제칸"):
            item, unit, kind = rule["주제항목"]
            two = clean(r.get(rule["둘째칸"])) if rule.get("둘째칸") else ""
            total, ok = 0, 0
            for c, t in rule["주제칸"].items():
                v = number(r.get(c))
                if v is None and not clean(r.get(c)):
                    continue                                      # 빈칸은 0 이 아니라 모름
                put(i, r, lib, item, unit, kind, v, period, "·".join(x for x in (by0 if part else "", "주제", "자료" if two else "") if x),
                    "·".join(x for x in (part, t, two) if x), "내역")
                total, ok = total + (v or 0), ok + 1
            tc = rule.get("합계칸")
            if tc and tc in [v[0] for v in rule.get("값칸", [])]:
                continue                                          # 합계는 값칸으로 이미 넣음
            said = number(r.get(tc)) if tc else None
            if ok:
                put(i, r, lib, item, unit, kind, said if said is not None else total, period, "자료" if two else by0, two or part, "내역" if two or part else "관합계",
                    "" if said is not None else "내역을 더한 값")
    for (lib, y), days in sorted(closed.items()):
        if not re.search(rule["휴관셈"].get("고를해", ""), y):
            drop["고른 해가 아님(날)"] += len(days)
        elif len({d[5:7] for d in days}) < 12:                        # 몇 달만 적힌 해는 한 해의 수가 아니다
            drop["쉰 날이 없는 달이 있는 해(덜 적은 것과 가를 수 없어 뺌, 날)"] += len(days)
        else:
            put("", {}, lib, "휴관일수", "일", "그해", len(days), y, note="쉬는 날 달력을 센 값" + ("; 아직 오지 않은 날의 계획 포함" if y >= src.got[:4] else ""))
    for k, v in sorted(sums.items()):
        lib, p, item, unit, kind, *part = k
        note = rule.get("마지막달표시", "") if p == last else ""
        put("", {}, lib, item, unit, kind, v, p, "주제" if part else "전체", part[0] if part else "", "내역" if part else "관합계", "; ".join(x for x in ("원천 줄을 더하거나 센 값", note) if x))
    add_totals(out, src)
    return out


def closed_days(r, how, lib):
    """한 줄에 적힌 (관, 쉬는 날)들. 날 한 칸, 해·달·날들('01, 05, 12') 세 칸, 관마다 칸이 있고 쉬면 Y 인 표를 읽는다."""
    if how.get("날들"):
        y, m = (_Y.search(clean(r.get(how["해"]))) if how.get("해") else None), clean(r.get(how["달"]))
        ym = month_of(y[1], m) if y else date_of(m)[1]
        days = [day(*ym.split("-"), d) for d in re.findall(r"[0-9]+", clean(r.get(how["날들"])))] if len(ym) == 7 else []
    else:
        days = [date_of(r.get(how["날"]))[0]]
    names = [n for c, n in how["관칸"].items() if clean(r.get(c)) == "Y"] if how.get("관칸") else [lib] if lib else []
    return [(n, d) for n in names for d in days if d]


SUBJECT = {"사화과학": "사회과학", "순수과학": "자연과학", "어학": "언어", "사회": "사회과학", "순수": "자연과학", "기술": "기술과학"}


def subject(s):
    s = re.sub(r"[0-9()\s]", "", s)
    return SUBJECT.get(s, s)


NOW = ("그날 현재", "누적", "하루 평균")


def add_totals(rows, src):
    """관 합계가 없고 내역만 있는 항목은 가장 잘게 나눈 내역을 더해 관 합계 줄을 하나 만든다."""
    have = {(r["관"], r["항목"], r["기간"], r["기준일"]) for r in rows if r["줄구실"] != "내역"}
    group = collections.defaultdict(list)
    for r in rows:
        k = (r["관"], r["항목"], r["기간"], r["기준일"])
        if r["줄구실"] == "내역" and k not in have and r["나눔기준"] != "순회지역":
            group[k].append(r)
    for k, rs in group.items():
        by = collections.defaultdict(list)
        for r in rs:
            by[r["나눔기준"]].append(r)
        b = max(by, key=lambda x: (x.count("·"), "주제" in x))
        t = by[b]
        rows.append(dict(t[0], 줄="", 값=sum(r["값"] for r in t), 나눔기준="전체", 나눔="", 줄구실="관합계", 표시="; ".join(x for x in (t[0]["표시"], f"내역({b})을 더한 값") if x)))


# ── 되풀이 표시·견줌·묶음 ──
def mark_repeats(rows, key, order=lambda r: 0):
    """같은 열쇠가 앞에 나온 줄이면 '되풀이'에 처음 나온 원천번호를 적는다(지우지 않음)."""
    first, n = {}, 0
    for r in sorted(rows, key=order):
        k = key(r)
        if k is None:
            continue
        if k in first:
            r["되풀이"] = first[k]
            n += 1
        else:
            first[k] = r["원천번호"]
    return n


def program_key(r):
    t = re.sub(r"[^0-9a-z가-힣]", "", r["제목"].lower())
    return (r["시도"], r["시군구"], t, r["시작일"], r["관"] if r["유형"] == "영화상영" else "", r["시작시각"], str(r["정원"]), r["대상"]) if r["시작일"] else None


def program_loose(r, least=6):
    t = re.sub(r"[^0-9a-z가-힣]", "", r["제목"].lower())
    return (r["시도"], r["시군구"], t, r["시작일"]) if r["시작일"] and len(t) >= least else None


def mark_programs(rows, later=()):
    """later: 전국 표준데이터 번호. 지자체가 따로 낸 자료를 먼저 남기고 표준데이터 쪽을 되풀이로 적는다.
    같은 자료 안은 시각·정원·대상까지 같아야 되풀이, 다른 자료끼리는 지역·제목·시작일이 같으면 되풀이(한쪽에 정원이 없는 일이 많아서)."""
    n = 0
    seen, loose = {}, {}
    local = {program_loose(r, 2): r["원천번호"] for r in rows if r["원천번호"] not in later} if later else {}   # 표준데이터와는 짧은 제목('코딩')도 견준다
    local.pop(None, None)
    for r in sorted(rows, key=lambda r: (r["원천번호"] in later, -(bool(r["정원"]) + bool(r["대상"])), r["원천번호"], r["줄"])):
        k, w = program_key(r), program_loose(r)
        if k and k in seen and seen[k] == r["원천번호"]:
            r["되풀이"] = r["원천번호"]
        elif w and w in loose and loose[w] != r["원천번호"]:
            r["되풀이"] = loose[w]
        elif r["원천번호"] in later and program_loose(r, 2) in local:
            r["되풀이"] = local[program_loose(r, 2)]
        else:
            if k:
                seen.setdefault(k, r["원천번호"])
            if w:
                loose.setdefault(w, r["원천번호"])
        n += bool(r["되풀이"])
    return n


def use_key(r):
    return (r["시도"], r["관"], r["항목"], r["기간"], r["나눔기준"], r["나눔"], r["값"]) if r["값"] and r["줄구실"] != "내역" and r["기간"] else None


def check_parts(rows):
    """관 합계와 내역의 합이 1% 넘게 다르면 합계 줄에 표시한다(원천의 주제 칸이 다른 것을 나눈 표를 찾는 그물)."""
    parts = collections.defaultdict(float)
    key = lambda r: (r["원천번호"], r["관"], r["항목"], r["기간"], r["기준일"], r["값성격"])   # noqa: E731
    for r in rows:
        if r["줄구실"] == "내역":
            parts[key(r) + (r["나눔기준"],)] += r["값"]
    n, totals = 0, collections.defaultdict(list)
    for r in rows:
        if r["줄구실"] == "관합계":
            totals[key(r)].append(r)
    for k, v in parts.items():
        rs = totals.get(k[:-1], [])
        t = sum(r["값"] for r in rs)
        if rs and abs(t - v) > max(1, t * 0.01):
            n += 1
            for r in rs:
                r["표시"] = "; ".join(x for x in (r["표시"], f"내역({k[-1]}) 합 {v:g} 과 다름") if x)
    return n


NAT = {"대출권수": "대출권수", "장서수": "장서수(인쇄)"}   # 대출자수는 파일의 뜻(센 방법)이 달라 견주지 않는다


def compare_nation(rows, places):
    """같은 관의 국가도서관통계 값(파일에 든 해)과 견준 비. 해 전체의 합이거나 그날 현재 장서일 때만 비를 적고, 두 배 넘게 다르면 표시한다."""
    out = []
    for r in rows:
        nat = places.of.get(r["도서관코드"])
        if not nat or r["줄구실"] != "관합계" or r["항목"] not in NAT:
            continue
        v = number(nat.get(NAT[r["항목"]]))
        if not v:
            continue
        r["국가통계 값"] = f"{v}({clean(nat.get('평가년도'))})"
        if r["값성격"].startswith("그해") or r["값성격"] in ("그날 현재", "기간 모름"):
            q = round(r["값"] / v, 2)
            r["국가통계 대비"] = q
            if q > 2 or q < 0.5:
                r["표시"] = "; ".join(x for x in (r["표시"], "국가통계와 두 배 넘게 다름") if x)
            out.append((r, q))
    return out


def group_books(rows):
    """책 묶음 번호를 붙인다. ISBN 이 같거나, 제목 열쇠와 첫 지은이가 같으면 한 책. 지은이가 없으면 제목·출판사로만 붙이고, 짧은 제목은 붙이지 않는다."""
    parent = {}

    def root(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    pub_owner = collections.defaultdict(set)
    for r in rows:
        k, a = book_key(r["책이름"]), first_author(r["저자"])
        r["_k"], r["_a"] = k, a
        if k and a:
            pub_owner[(k, press(r["출판사"]))].add(("제목", k, a))
    alone = collections.defaultdict(set)      # 지은이도 출판사도 없는 줄: 긴 제목이고 그 제목의 지은이가 한 사람뿐일 때만 붙임
    for (k, _), own in pub_owner.items():
        alone[k] |= own
    for i, r in enumerate(rows):
        k, a = r["_k"], r["_a"]
        me = ("제목", k, a) if k and a else None
        if not me and k:
            own = pub_owner.get((k, press(r["출판사"])), ()) if press(r["출판사"]) else alone.get(k, ()) if len(k) >= 5 else ()
            me = next(iter(own)) if len(own) == 1 else ("제목출판사", k, press(r["출판사"])) if press(r["출판사"]) and len(k) >= 3 else ("줄", i, "")
        r["_n"] = me or ("줄", i, "")
        root(r["_n"])
    # 한 자료 안에서 여러 책에 같은 ISBN 이 적혀 있으면 원천이 틀린 것이라 지운다
    many = collections.defaultdict(set)
    for r in rows:
        if r["ISBN"]:
            many[(r["원천번호"], r["ISBN"])].add(r["_k"].split("#")[0][:4])
    for r in rows:
        if r["ISBN"] and len(many[(r["원천번호"], r["ISBN"])]) > 1:
            r["ISBN"], r["표시"] = "", "; ".join(x for x in (r["표시"], "원천이 여러 책에 같은 ISBN 을 적음") if x)
    # ISBN 으로 잇기: 제목 열쇠도 같을 때만(원천이 틀린 ISBN 을 적은 줄이 다른 책을 끌어오지 않게)
    by = {}
    for r in rows:
        if r["ISBN"] and r["_k"]:
            a = by.setdefault((r["ISBN"], r["_k"]), r["_n"])
            parent[root(r["_n"])] = root(a)
    number_of, out = {}, collections.defaultdict(list)
    for r in rows:
        out[root(r["_n"])].append(r)
    for rs in out.values():                  # 번호는 제목·지은이에서 만들어, 목록이 늘어도 다른 책의 번호가 밀리지 않게
        name = min(json.dumps([r["_k"], r["_a"], "" if r["_a"] else press(r["출판사"])], ensure_ascii=False) for r in rs)
        n = 8
        while True:
            no = "B" + hashlib.md5(name.encode("utf-8")).hexdigest()[:n]
            if no not in number_of:
                break
            n += 1
        for r in rs:
            r["책묶음"] = no
        number_of[no] = rs
    for r in rows:
        for k in ("_k", "_a", "_n"):
            r.pop(k)
    return number_of


def most(vals, longest=False):
    c = collections.Counter(v for v in vals if v)
    return max(c, key=lambda v: (c[v], len(v) if longest else -len(v), v)) if c else ""


def area_name(r):
    return r["시군구"] or r["시도"]


def book_picks(groups):
    out = []
    for no, rs in groups.items():
        rec = [r for r in rs if r["목록"] == "추천"]
        hot = [r for r in rs if r["목록"] == "인기대출"]
        ra = sorted({(r["시도"], area_name(r)) for r in rec})
        ha = sorted({(r["시도"], area_name(r)) for r in hot})
        if len(set(ra) | set(ha)) < 2:
            continue
        name = lambda a: a[1] if a[1].endswith(("도", "특별시", "광역시", "자치시")) else f"{short(a[0])} {a[1]}"   # noqa: E731
        ranks = [r["순위"] for r in hot if r["순위"]]
        out.append({"책묶음": no, "책이름": most([r["책이름"] for r in rs]), "저자": most([r["저자"] for r in rs]), "출판사": most([r["출판사"] for r in rs]), "출판연도": most([r["출판연도"] for r in rs]),
                    "ISBN": most([r["ISBN"] for r in rs]), "분류기호": most([r["분류기호"] for r in rs]), "추천 지자체 수": len(ra), "추천 줄 수": len(rec), "인기 지자체 수": len(ha),
                    "인기 관 수": len({(r["시도"], r["시군구"], r["관"], r["원천번호"]) for r in hot}), "인기 최고 순위": min(ranks) if ranks else "", "교과연계 줄 수": sum(r["목록"] == "교과연계" for r in rs),
                    "독자": "+".join(sorted({reader_of(r["독자"]) for r in rs} - {""}, key="유아 어린이 청소년 어른".split().index)),
                    "최근 추천 기간": max([r["기간"] for r in rec if r["기간"]], default=""), "추천 지자체": ", ".join(name(a) for a in ra), "인기 지자체": ", ".join(name(a) for a in ha)})
    out.sort(key=lambda b: (-b["추천 지자체 수"], -b["인기 지자체 수"], -b["추천 줄 수"], b["책이름"]))
    return out


def reader_of(s):
    for n, p in (("유아", r"^유아|유아도서"), ("청소년", r"청소년|중등|고등|^[중고][1-3]?$|10대"), ("어린이", r"어린이|초등|아동|영유아~|^초[1-6]|초등 [고저]학년"), ("어른", r"일반|성인|[2-6]0대|60대이상")):
        if re.search(p, s):
            return n
    return ""


def short(sido):
    return {"충청북도": "충북", "충청남도": "충남", "경상북도": "경북", "경상남도": "경남", "전북특별자치도": "전북", MERGED: "전남광주"}.get(sido, sido[:2])


BAND = ["영유아", "초등", "청소년", "성인", "어르신", "가족", "장애인", "누구나"]


def by_sigungu_year(rows):
    group = collections.defaultdict(list)
    for r in rows:
        if r["유형"] == "영화상영" or r["되풀이"] or re.search("묶은 줄|폐강|이상함|장소뿐", r["표시"]) or not r["기간"] or not r["시군구"]:
            continue
        group[(r["시도"], r["시군구"], r["시군구코드"], r["기간"][:4])].append(r)
    out = []
    for (sido, sgg, code, y), rs in sorted(group.items()):
        seats = [r["정원"] for r in rs if r["정원"]]
        fees = [r["수강료"] for r in rs if r["수강료"] != ""]
        row = {"시도": sido, "시군구": sgg, "시군구코드": code, "연도": y, "프로그램 수": len(rs), "관 수": len({r["관"] for r in rs if r["관"]}), "원천": "+".join(sorted({r["원천번호"] for r in rs}, key=int)),
               "기간 있는 달 수": len({r["기간"] for r in rs if len(r["기간"]) == 7}), "대상 적힌 수": sum(bool(r["대상묶음"]) for r in rs)}
        row.update({"대상 " + b: sum(b in r["대상묶음"].split("+") for r in rs) for b in BAND})
        row.update({"주제 " + t: sum(r["주제"] == t for r in rs) for t, _ in TOPICS})
        row.update({"정원 적힌 수": len(seats), "정원 가운데값": f"{statistics.median(seats):g}" if len(seats) >= 10 else "", "수강료 적힌 수": len(fees),
                    "무료 비율(%)": round(100 * sum(f == 0 for f in fees) / len(fees), 1) if len(fees) >= max(10, len(rs) / 2) else "",   # 적힌 것이 적으면 비운다
                    "표준데이터에서 온 수": sum(r["표시"].startswith("표준데이터") for r in rs)})
        if not row["대상 적힌 수"]:               # 0 이 아니라 모름: 원천이 관·대상을 안 적었거나 제목으로 주제를 못 가름(2026-12-26)
            row.update({"대상 " + b: "" for b in BAND})
        if not any(r["주제"] for r in rs):
            row.update({"주제 " + t: "" for t, _ in TOPICS})
        row["관 수"] = row["관 수"] or ""
        out.append(row)
    return out


# ── 비공개로 정해진 대출 기록: 센 수도 비공개 쪽에만 ──
def loan_counts(base, rules, places):
    """대출 기록을 이미 센 표(culture-research from-public 의 data_bucheon_libspace, 이용자 번호·책 이름 없음)를 관 × 달 × 주제로 더한다.
    한 달에 '가림'(5) 미만인 칸은 수를 비운다. 빈칸이 하나뿐이면 합계에서 빼서 알 수 있으므로 그다음 작은 칸도 비운다."""
    out = []
    for pk, rule in rules.get("비공개 이용", {}).items():
        folder, sums = os.path.join(base, rule["폴더"]), collections.Counter()
        area = tuple(rule["지역"])
        for f in sorted(os.listdir(folder)):
            head, rows = read_table(os.path.join(folder, f))
            if rule["건수"] not in head:
                continue                                          # 칸 설명 표
            for r in rows:
                p = date_of(r.get(rule["기간"]))[1]
                sums[(clean(r.get(rule["관"])).replace(" ", ""), p, subject(clean(r.get(rule["주제"]))))] += whole(r.get(rule["건수"])) or 0
        by = collections.defaultdict(dict)
        for (lib, p, t), v in sums.items():
            by[(lib, p)][t] = v
        for (lib, p), parts in sorted(by.items()):
            sgg, code, _ = places.find(*area, lib)
            total, least = sum(parts.values()), rule["가림"]
            hide = {t for t, v in parts.items() if v < least}
            for t in sorted(parts, key=lambda t: (parts[t], t)):
                if hide and (len(hide) < 2 or sum(parts[h] for h in hide) < least):
                    hide.add(t)
            row = {"원천번호": pk, "줄": "", "기준일": rule["기준일"], "시도": area[0], "시군구": sgg, "시군구코드": places.codes.by.get((area[0], sgg), ""), "관": lib, "도서관코드": code, "항목": "대출권수", "단위": "권",
                   "기간": p, "값": total if total >= least else "", "값성격": "그달", "나눔기준": "전체", "나눔": "", "줄구실": "관합계", "되풀이": "", "국가통계 값": "", "국가통계 대비": "", "표시": "" if total >= least else f"{least} 미만이라 가림"}
            out.append(row)
            out += [dict(row, 값="" if t in hide else parts[t], 나눔기준="주제", 나눔=t, 줄구실="내역", 표시="작은 수를 가림" if t in hide else "") for t in sorted(parts)]
    return out


# ── 자료 묶기(훑은 것 전부) ──
GROUPS = [
    ("나 프로그램·강좌·행사", r"강좌|프로그램|문화행사|행사|교실|특강|독서회|영화|수강|전시|동화구연|견학|교육\s*정보|메이커스페이스\s*정보"),
    ("다 인기·추천 도서", r"인기|최다|베스트|다대출|대출순위|대출\s*순위|추천|권장|큐레이션|선정\s*도서|교과연계|최대대출|한책"),
    ("가 이용·대출 통계", r"대출|이용자|방문|이용현황|이용\s*현황|이용실적|통계|운영실적|운영\s*현황|동아리|독서\s*마라톤"),
    ("라 시설·좌석·개관시간", r"좌석|열람실|휴관|휴일|개관|운영시간|시설|도서관\s*현황|도서관현황|도서관\s*정보|주소|위치|작은\s*도서관|스마트\s*도서관|대관|공공도서관$|도서관$"),
    ("마 소장·신간 도서 목록", r"소장|장서|신간|신착|도서\s*목록|전자책|비치|구입|도서\s*현황|도서현황|도서정보|도서\s*정보|간행물|보유|서지|자료현황|자료\s*현황"),
]


def group_of(name):
    t = name.split("_", 1)[-1] if "_" in name else name
    return next((g for g, p in GROUPS if re.search(p, t)), "바 그 밖(누리집 설정·게시글 등)")


# ── 쓰기 ──
def write_csv(path, rows, cols):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def load_places(base, codes_path):
    with open(codes_path, encoding="utf-8-sig") as f:
        codes = list(csv.DictReader(f))
    got = []
    for pk in (NAT_PUBLIC, NAT_SMALL):
        p = os.path.join(base, "data", pk, "latest.csv.gz")
        got.append(read_table(p)[1] if os.path.exists(p) else [])
    return Places(codes, *got)


def write_gz(path, rows, cols):
    write_csv(path, rows, cols)
    with open(path, "rb") as f, open(path + ".gz", "wb") as g, gzip.GzipFile("", "wb", fileobj=g, mtime=0) as z:
        z.write(f.read())
    os.remove(path)


def build(base, rules, codes_path, log=print, standard=None):
    with open(os.path.join(base, "data", "_state.csv"), encoding="utf-8-sig") as f:
        state = {r["pk"]: r for r in csv.DictReader(f)}
    places = load_places(base, codes_path)
    places.standard = {pk: os.path.join(standard, "data", d) for pk, d in rules.get("표준데이터", {}).items()} if standard else {}
    names = rules.get("관 이름 짝", {})
    jobs = [("프로그램", programs, "programs"), ("책목록", books, "book_lists"), ("이용", usage, "usage"), ("공간", rooms, "rooms"), ("거점", points, "outreach")]
    result, srcs = {t: [] for _, _, t in jobs}, []
    for pk, rule in rules.get("프로그램", {}).items():              # 먼저 훑어 사람 이름을 모은다: 한 제목에만 '작가'가 붙은 이름도 다 지우려고
        try:
            for r in Source(base, pk, state, places).read()[1]:
                if pick_ok(r, rule):
                    hide_people(r.get(rule["제목"]), found=places.people)
        except (OSError, KeyError, EOFError):
            continue
    for pk, rule in rules.get("책목록", {}).items():
        try:
            for r in Source(base, pk, state, places).read()[1] if rule.get("저자") else ():
                places.writers.update(w for w in re.findall(r"(?<![가-힣])[가-힣]{3}(?![가-힣])", clean(r.get(rule["저자"]))) if personal.is_name(w) and w not in _COMMON)
        except (OSError, KeyError, EOFError):
            continue
    ruled = {pk for k, _, _ in jobs for pk in rules.get(k, {})} | set(rules.get("안 씀", {}))
    ruled -= set(rules.get("표준데이터", {})) - set(places.standard)
    for pk in sorted(ruled | {k for k, r in state.items() if TOPIC.search(r.get("목록명", ""))}, key=lambda x: int(x) if x.isdigit() else 0):
        src = Source(base, pk, state, places)
        row = {"원천번호": pk, "자료": CA.scrub(src.name), "제공기관": src.org, "원천": src.url, "이용조건": src.license, "기준일": src.date, "수집일": src.got, "원천 줄 수": "", "묶음": group_of(src.name),
               "쓰인 표": "", "결과 줄 수": "", "버린 줄": "", "짝지은 칸": "", "까닭·주의": ""}
        srcs.append(row)
        have = src.tables() if os.path.isdir(src.dir) else []
        row["원천 줄 수"] = src.meta.get("건수", "") if have else ""
        mine = [(k, fn, t, rules[k][pk]) for k, fn, t in jobs if pk in rules.get(k, {})]
        if src.license and not license_ok(src.license):
            row["까닭·주의"] = "이용조건이 변경금지·상업금지이거나 분명하지 않아 뺌"
        elif not have:
            row["까닭·주의"] = rules.get("안 씀", {}).get(pk) or no_table(src)
        elif not src.license:
            row["까닭·주의"] = "이용조건을 알 수 없어 뺌"
        elif not mine:
            row["까닭·주의"] = rules.get("안 씀", {}).get(pk) or WHY_NOT.get(row["묶음"][0], "")
        else:
            for key, fn, table, rule in mine:
                try:
                    if key != "이용":
                        lost = missing_columns(rule, src.read()[0])
                        if lost:
                            raise KeyError(", ".join(lost))
                    got, drop, n = fn(src, rule, places, names)
                except (KeyError, OSError, ValueError, EOFError) as e:      # 한 자료가 바뀌거나 깨져도 나머지는 끝까지 만든다
                    row["까닭·주의"] = f"칸이 바뀌었거나 읽지 못해 건너뜀: {e}"
                    log("건너뜀", pk, row["까닭·주의"])
                    continue
                result[table] += got
                row.update({"쓰인 표": "+".join(x for x in (row["쓰인 표"], table) if x), "결과 줄 수": len(got) + (row["결과 줄 수"] or 0), "원천 줄 수": n,
                            "버린 줄": "; ".join(f"{k} {v}" for k, v in drop.most_common()), "짝지은 칸": paired(rule),
                            "까닭·주의": rule.get("비고", "")})
    return result, srcs, places


def no_table(src):
    """읽을 표가 없는 까닭: 사람마다의 줄이라 비공개, 20MB 가 넘어 Release 에만, 원본만, 받지 못함."""
    if "개인정보" in str(src.meta.get("정리본 안 둔 이유", "")) or src.meta.get("비공개로 옮김"):
        return "사람마다의 줄이라 공개 정리본이 없음(비공개 원본만)"
    if "20MB" in str(src.meta.get("정리본", "")):
        return "정리본이 20MB 를 넘어 본문에 없음(소장 목록·대출 기록)"
    if "원본만" in src.status:
        return "표가 아닌 형식(문서·그림)이라 원본만 있음"
    return f"원천에서 받지 못함({src.status or '이유 모름'})"


WHY_NOT = {
    "가": "이번 표에 넣지 않음: 기간·관이 없거나 접속·동아리·대회 기록",
    "나": "이번 표에 넣지 않음: 견학·동아리·신청 줄이거나 제목·날짜가 모자람",
    "다": "이번 표에 넣지 않음: 책 이름이 아닌 검색어이거나 목록이 아님",
    "라": "이번 표에 넣지 않음: 방마다의 줄이 아니라 관 목록·휴관일·도서 목록(전국도서관표준데이터·국가도서관통계와 겹침)",
    "마": "소장·신간 목록은 정보나루 장서와 겹쳐 합치지 않음",
    "바": "도서관 일에 쓸 값이 없는 표(누리집 설정, 게시글, 장난감, 다른 기관 등)",
}


def save(result, srcs, places, out, private=None, loans=()):
    os.makedirs(out, exist_ok=True)
    prog, book, use, room, point = result["programs"], result["book_lists"], result["usage"], result["rooms"], result["outreach"]
    mark_programs(prog, places.standard)
    mark_repeats(room, room_key, lambda r: (r["원천번호"] in places.standard, r["원천번호"], r["줄"]))
    for r in room:                             # 한 자료 안에서 이름이 같은 방(강의실 두 개)은 되풀이가 아니다
        if r["되풀이"] == r["원천번호"]:
            r["되풀이"] = ""
    mark_repeats(point, point_key, lambda r: (r["원천번호"] in places.standard, r["원천번호"], r["줄"]))
    for r in point:                            # 한 자료 안에서 이름이 같은 곳(시청 로비의 서가 두 대, 두 도서관이 맡은 유치원)은 되풀이가 아니다
        if r["되풀이"] == r["원천번호"]:
            r["되풀이"] = ""
    mark_repeats(use, use_key, lambda r: (r["원천번호"], r["줄"] or 0))
    differ = check_parts(use)
    ratio = compare_nation(use, places)
    groups = group_books(book)
    mark_repeats(book, lambda r: (r["시도"], r["시군구"], r["관"], r["목록"], r["기간"], r["책묶음"], r["독자"], r["주제"]), lambda r: (r["원천번호"], r["줄"]))
    picks, table = book_picks(groups), by_sigungu_year(prog)
    if private:   # 공개 폴더(out)에는 어떤 경우에도 쓰지 않는다
        os.makedirs(private, exist_ok=True)
        write_gz(os.path.join(private, "programs.csv"), prog, PROGRAM_COLS)
        if loans:
            write_gz(os.path.join(private, "usage_private.csv"), loans, USE_COLS)
    write_csv(os.path.join(out, "programs_by_sigungu.csv"), table, list(table[0]) if table else ["시도"])
    write_csv(os.path.join(out, "book_lists.csv"), book, BOOK_COLS)
    write_csv(os.path.join(out, "book_picks.csv"), picks, PICK_COLS)
    write_csv(os.path.join(out, "usage.csv"), use, USE_COLS)
    write_csv(os.path.join(out, "rooms.csv"), room, ROOM_COLS)
    write_csv(os.path.join(out, "outreach.csv"), point, POINT_COLS)
    write_csv(os.path.join(out, "sources.csv"), srcs, SRC_COLS)
    meta = make_meta(prog, table, book, picks, use, room, point, srcs, ratio, differ)
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return meta


def summary(rows):
    p = sorted(r["기간"] for r in rows if r.get("기간"))
    if rows and "기간" not in rows[0]:         # 기간이 없는 표(방)
        return {"줄": len(rows), "자료": len({r["원천번호"] for r in rows}), "시군구": len({(r["시도"], r["시군구"]) for r in rows if r["시군구"]}), "관": len({(r["시도"], r["시군구"], r["관"]) for r in rows if r["관"]}),
                "되풀이 표시한 줄": sum(bool(r["되풀이"]) for r in rows)}
    return {"줄": len(rows), "자료": len({r["원천번호"] for r in rows}), "시군구": len({(r["시도"], r["시군구"]) for r in rows if r["시군구"]}), "관": len({(r["시도"], r["시군구"], r["관"]) for r in rows if r["관"]}),
            "기간": f"{p[0]}~{p[-1]}" if p else "", "기간 모르는 줄": sum(not r["기간"] for r in rows), "되풀이 표시한 줄": sum(bool(r["되풀이"]) for r in rows)}


def make_meta(prog, table, book, picks, use, room, point, srcs, ratio, differ):
    used = [s for s in srcs if s["쓰인 표"]]
    groups = collections.Counter(s["묶음"] for s in srcs)
    out = [q for _, q in ratio if q > 2 or q < 0.5]
    return {
        "자료": "도서관·독서 파일데이터 한 틀 표(프로그램·추천과 인기 도서·이용 수·도서관 안의 방·건물 밖에서 빌리는 곳)",
        "세분화 칸": "도서관·독서",
        "원천": "공공데이터포털 도서관·독서 파일데이터와 전국 표준데이터 세 종(평생학습강좌, 공공시설개방정보, 도서관). 자료마다 주소는 sources.csv 의 원천",
        "원천주소": "https://www.data.go.kr",
        "만든 방법": "culture-files·culture-standard 의 정리본을 자료마다 적은 짝짓기 규칙(catalog/lib_tables.json)으로 이음. collectors/lib_tables.py",
        "수집일": max((s["수집일"] for s in used), default=""),
        "기준일": "줄마다 다름(기준일 칸)",
        "이용조건": "제한 없음 또는 공공누리 0·1유형(출처표시)인 자료만. 제공기관과 원천 주소는 sources.csv",
        "상태": "완료",
        "건수": len(prog) + len(book) + len(use) + len(room) + len(point),
        "훑은 자료": {"모두": len(srcs), "표에 쓰임": len(used), "묶음별": dict(sorted(groups.items())),
                  "묶음별 쓰임": dict(sorted(collections.Counter(s["묶음"] for s in used).items())),
                  "이용조건 때문에 뺀 자료": [s["원천번호"] for s in srcs if s["까닭·주의"].startswith("이용조건")]},
        "비공개 표": {"programs.csv.gz": "culture-research(비공개) Release lib-tables. 프로그램 제목에 강사 이름이 남을 수 있어 공개 쪽에는 시군구 집계만 둔다",
                  "usage_private.csv.gz": "같은 곳. 부천시 도서관별 대출현황(15111936, 2019-01~2021-05)을 관 × 달 × 주제로 센 수. 이용 기록을 비공개로 둔 결정에 따라 센 수도 공개하지 않고, 5 미만은 가림"},
        "표": {"programs.csv.gz": summary(prog), "programs_by_sigungu.csv": {"줄": len(table), "시군구": len({(r["시도"], r["시군구"]) for r in table})},
              "book_lists.csv": dict(summary(book), 책묶음=len({r["책묶음"] for r in book}), **{"ISBN 있는 줄": sum(bool(r["ISBN"]) for r in book)}), "book_picks.csv": {"줄": len(picks)},
              "usage.csv": dict(summary(use), 항목=dict(collections.Counter(r["항목"] for r in use).most_common())),
              "outreach.csv": {"줄": len(point), "자료": len({r["원천번호"] for r in point}), "시군구": len({(r["시도"], r["시군구"]) for r in point if r["시군구"]}), "되풀이 표시한 줄": sum(bool(r["되풀이"]) for r in point),
                               "구분": dict(collections.Counter(r["구분"] for r in point).most_common()), "표준데이터에서 온 줄": sum(r["표시"].startswith("표준데이터") for r in point)},
              "rooms.csv": dict(summary(room), 구분=dict(collections.Counter(r["구분"] for r in room).most_common()), **{"표준데이터에서 온 줄": sum(r["표시"].startswith("표준데이터") for r in room)})},
        "국가도서관통계와 견줌": {"견준 줄": len(ratio), "두 배 넘게 다름": len(out), "설명": "같은 관의 대출권수·장서수(인쇄). 해가 다를 수 있어 자릿수만 본다"},
        "내역 합이 합계와 다른 곳": differ,
        "읽는 법": [
            "usage.csv 는 줄구실이 '관합계'인 줄만 더한다. '내역'은 그 관합계를 나눈 것이고 '지자체합계'는 여러 관을 이미 더한 것이라 함께 더하면 두 번 센다",
            "'되풀이'가 찬 줄은 앞선 자료(적힌 원천번호)와 같은 것이다. 셀 때 뺀다",
            "'값성격'이 '그해'·'그달'이 아니면(해 중간까지 합, 누적, 기간 모름) 다른 해와 견주지 않는다",
            "프로그램 수는 자료를 낸 만큼만 잡힌다. 지자체끼리는 건수보다 비율(대상·주제·무료)과 정원으로 견준다",
            "programs_by_sigungu.csv 의 빈칸은 0 이 아니라 모름이다(원천이 관이나 대상을 적지 않음, 제목으로 주제를 가르지 못함). 대상별 수는 '대상 적힌 수' 안에서 센 것이라 비율의 분모도 그것이다",
            "programs 표의 '도서관은 장소뿐'인 줄(시·군 평생학습관이 도서관에서 연 강좌)은 programs_by_sigungu.csv 에서 세지 않는다. 프로그램 수와 '표준데이터에서 온 수'가 같은 시군구는 전국 표준데이터에 올린 강좌만 잡힌 것이라 다른 시군구와 건수를 견주지 않는다",
            "rooms.csv 는 자료를 낸 곳의 방만 있다. 방 수가 아니라 방 하나의 크기·인원·요금을 견준다. 좌석(원천이 좌석이라 적은 것)과 최대인원(빌릴 때의 한도)은 다른 칸이다",
            "outreach.csv 도 자료를 낸 곳만 있어 줄이 없는 시군구에 스마트도서관이 없다는 뜻이 아니다. 권수는 '권수 뜻'(원천의 칸 이름)이 같은 것끼리만 견준다(기계에 넣어 둔 수, 넣을 수 있는 수, 장서 전체가 섞임)",
            "outreach.csv 의 이동도서관 정류장은 날마다의 일정을 묶은 것이다. '마지막날'이 지난 곳은 이제 서지 않을 수 있다. 서는 요일은 가장 가까운 스무 번에서 센 것",
            "usage.csv 의 휴관일수는 쉬는 날 달력을 센 것이다. 쉰 날이 하나도 없는 달이 있는 해는 덜 적은 것인지 알 수 없어 뺐다(공휴일에만 쉬는 관이 빠질 수 있음)",
        ],
        "한계": [
            "기준일은 줄에 적힌 날, 없으면 포털이 적은 수정일이다. 포털의 날은 실제 파일보다 옛것일 때가 있다(그래서 그 날로 기간을 채우지 않았다)",
            "자료를 낸 지자체만 있어 전국 순위가 아니다. 같은 까닭으로 by_sigungu.csv(공통 틀)는 만들지 않았다",
            "대상묶음·주제는 낱말로 가른 것이라 틀릴 수 있다. 원문 대상과 제목을 함께 둔다",
            "인기대출 목록은 도서관마다 센 기간이 다르고 많은 자료가 기간을 적지 않아 대출횟수를 서로 견주지 못한다. 순위와 겹침만 본다",
            "책묶음은 제목·지은이·출판사로 맞춘 것이라 판이 다른 같은 책이 묶이거나, 표기가 다른 같은 책이 갈릴 수 있다",
            "rooms.csv 의 넓이·인원은 원천 값 그대로다. 방 하나에 건물 전체의 넓이를 적은 것으로 보이는 줄이 섞여 있다",
            "제목 속 이름은 '작가·강사·교수' 같은 말이 붙은 것을 지웠다. 책 지은이는 서지 정보로 남긴다",
        ],
        "개인정보": "사람마다의 줄, 강사 칸, 설명 글, 전화·메일 없음",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="도서관·독서 파일데이터를 한 틀의 표로")
    ap.add_argument("--files", default=os.path.join(ROOT, "..", "culture-files"), help="culture-files 폴더(data/ 가 든 곳)")
    ap.add_argument("--standard", default=os.path.join(ROOT, "..", "culture-standard"), help="culture-standard 폴더(전국 표준데이터)")
    ap.add_argument("--loans", help="비공개 대출 셈을 푼 폴더(data/bucheon_libspace 가 든 곳, 저장소 밖). --private 와 함께일 때만 쓴다")
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--private", help="프로그램 한 건마다의 표(programs.csv.gz)를 쓸 폴더. 주지 않으면 그 표는 쓰지 않는다")
    ap.add_argument("--rules", default=RULES)
    ap.add_argument("--codes", default=os.path.join(ROOT, "data", "codes", "sigungu.csv"))
    a = ap.parse_args(argv)
    if not os.path.exists(os.path.join(a.files, "data", "_state.csv")):
        print("culture-files 가 없어 만들지 않음:", a.files)
        return 1
    rules = load_json(a.rules)
    lost = [d for d in rules.get("표준데이터", {}).values() if not os.path.exists(os.path.join(a.standard, "data", d, "latest.csv.gz"))]
    if lost:                                       # 반쪽 표로 앞선 결과를 덮지 않는다
        print("culture-standard 에 표준데이터가 없어 만들지 않음:", a.standard, lost)
        return 1
    result, srcs, places = build(a.files, rules, a.codes, standard=a.standard)
    if not all(result.values()):
        print("빈 표가 있어 앞선 결과를 덮지 않음:", {k: len(v) for k, v in result.items()})
        return 1
    loans = []
    if a.loans and a.private:
        try:
            loans = loan_counts(a.loans, rules, places)
        except (OSError, KeyError, ValueError, EOFError) as e:   # 비공개 묶음이 없거나 깨져도 공개 표는 만든다
            print("비공개 대출 셈을 건너뜀:", e)
    meta = save(result, srcs, places, a.out, a.private, loans)
    print(json.dumps({k: meta[k] for k in ("훑은 자료", "표", "국가도서관통계와 견줌")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
