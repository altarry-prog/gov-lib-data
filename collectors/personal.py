"""개인정보 거르기(2026-12-23 사용자 결정: 개인정보는 비공개 자료에만 두고 공개 저장소에는 두지 않는다).

culture_api 의 칸 이름 규칙(연락처·사람 이름)만으로는 새는 것이 있어 셋을 더한다.
- 이름으로 아는 칸(COLS): 예약자명·요청자·대표·지도자·위원명·사용자아이디·회원번호처럼 개인이나 개인의 계정을 가리키는 칸. 늘 뺀다.
- 값을 봐야 아는 칸(MAYBE): 관리자·기증자·입수처·발행인처럼 기관일 수도 사람일 수도 있는 칸. 사람 이름 모양의 값이 있으면 칸을 뺀다.
- 사람마다 한 줄인 표(person_rows): 성별과 나이가 줄마다 있고 세는 칸이 없으면 이용 기록·신청 기록으로 보고 정리본을 공개하지 않는다.
자료마다 정한 것은 catalog/personal_private.json 에 적는다(통째로 비공개, 뺄 칸, 이름만 지울 칸 등). 여기에는 칸 이름과 까닭만 적고 값은 적지 않는다.
온전한 원본은 늘 비공개 culture-research Release 에 있다. 이름이 이미 가려진 값(홍○○, 홍**)은 사람 이름으로 보지 않는다.
"""
import json
import os
import re

RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog", "personal_private.json")
WHY = "개인정보: 온전한 자료는 비공개 저장소에만 둠"

# 칸 이름은 빈칸을 지우고 본다('대 표 자', '소 유 자'). 끝에 붙은 괄호 설명은 있어도 된다.
_TAIL = r"(?:\([^)]*\)|\[[^\]]*\])?$"
COLS = re.compile(
    r"^(?:"
    r"대표(?:자|명|이름|자명)?|소유(?:자|권자)(?:명)?|보유자(?:명)?|담당자(?:명)?|강사(?:명)?|성명|지도자(?:명|이름)?|(?:심사|운영|자문)?위원(?:명|이름)|(?:문화관광)?해설사(?:이름)?|"
    r"기증자명|기증인(?:명)?|예약자(?:명)?|요청자(?:명)?|신청인(?:명)?|신청팀|사용자(?:명|이름)|수강(?:생|자)(?:명)?|참가자명|회원(?:명|이름)|"
    r"건축주(?:명)?|교수(?:명)?|센터장(?:명)?|(?:개인정보(?:관리|보호)?)?책임자(?:명)?|자원관리자(?:명)?|연구자(?:명)?|"
    r"주지(?:명|스님|스님명)?|법명|권리주체명|중도매인(?:명)?|최종수정자(?:명)?|"
    r"(?:유저|사용자|회원|고객|이용자|신청자|예약자|작성자|요청자)아이디|(?:회원|이용자|고객|가상고객|수첩|예약자)번호|"
    r"(?:수정자|수정지|확정|(?:입소|퇴소)?승인자)아이디|(?:최종|최초)?(?:수정자|등록자)ID|(?:최초)?처리직원번호|"
    r"(?:게시|답변)자(?:명|이름)|게시자(?:아이디|ID)|(?:수정|갱신|내부결재|결재)자(?:명|이름)?|회원고유번호|참여자식별자|"   # 2026-12-26: 누리집 게시물·행사 표에 남은 직원 이름과 계정, 회원·참여자 번호
    r"이수자(?:명)?|전승자(?:명)?|(?:접속|답변|등록|작성|수정|방문)?(?:자)?(?:아이피|IP)(?:주소)?|(?:.*_)?ip(?:_?addr(?:ess)?)?|"
    r"(?:최종|최초)?(?:수정|등록|승인|작성|생성)자?(?:ID|아이디|식별자)|.*고객관리번호|비밀번호|비번|passw(?:or)?d|pwd|차(?:량)?번호\d*|"
    r"(?:연구|과제)책임(?:자)?(?:명)?|(?:ftr|att|reg|upd|ent)_?usr|"
    r"(?:.*_)?user_?id|(?:lec_)?tch_name|owNm|FNDR_NM|(?:rsvt?|rsrvt?|mber|mbr|usr)_?(?:nm|name|id)"
    r")" + _TAIL, re.I)
MAYBE = re.compile(r"^(?:관리(?:자|처|인|단체|의무자|주체|책임자)|기증(?:자|처)|입수처|수집처|발행인|편집인|생산자|운영자|소장자|점유자|제공자|대관(?:사|기업명|자))" + _TAIL)

SURNAME = "김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국"
_NAME = re.compile(rf"(?:[{SURNAME}][가-힣]{{2}}|(?:남궁|황보|제갈|사공|선우|독고)[가-힣]{{1,2}})")
# 기관·장소·역할로 보이는 세 글자는 이름으로 보지 않는다. 이름에도 흔한 끝 글자(정·재·성·원·동 …)는 낱말로만 가른다(애매하면 이름으로 본다)
_NOT_NAME = re.compile(
    r"(?:시|군|읍|면|청|사|암|당|실|과|팀|부|처|회|단|계|점|집|교|각|루|궁|릉|묘|탑|씨|체|층)$|"
    r"^(?:강남|강동|강북|강서|구로|금천|남동|노원|도봉|마포|서초|성동|성북|송파|양천|연수|용산|유성)구$|^(?:강원|제주|전라|경상|충청)도$|"
    r"(?:문화|연수|수련|유치|수목|의료|공공|연구|교육|박물|한의|동물|식물)원$|(?:도서|미술|전시|문화|체육|수련|홍보|복지|주민|공연|민속|천문|한옥|생활|과학|국악|향토|교육)관$|"
    r"^(?:시|군|구|면|읍|동)장|(?:문중|종중|주지|위원|주민|기증|구입|기탁|위탁|수집|유산|문화|공원|마을|시장|군수|도지사|전시|행사)$")
_SPLIT = re.compile(r"[,/·・･;、.\n()\[\]:&_]|\s+")
GONE = "[이름 지움]"   # 글 속 전화를 [전화 지움] 으로 바꾸는 것과 같은 꼴(culture_api.scrub)


def norm(col):
    return re.sub(r"[\s\ufeff]+", "", str(col or ""))


def names_of(col):
    """칸 이름과, 두 줄 제목을 이은 이름('시설_대표자')이면 맨 아래 이름도."""
    n = norm(col)
    return (n, n.rsplit("_", 1)[-1]) if "_" in n else (n,)


def is_person_col(col):
    return any(COLS.search(n) for n in names_of(col))


def is_name(w):
    """낱말 하나가 사람 이름 모양(성 + 두 글자)인가. 가려진 이름(홍○○·홍*동)과 '전주이씨' 같은 집안 이름은 아니다."""
    w = re.sub(r"(?<=[가-힣]{3})(?:님|선생|교수|관장|대표|스님)$", "", w)
    if len(w) == 4 and w.endswith("씨") and w[2] not in SURNAME:
        w = w[:3]
    return bool(_NAME.fullmatch(w)) and not _NOT_NAME.search(w)


_ORG = re.compile(r"(?:\((?:주|사|재|유|합)\)|㈜|주식회사|(?:사단|재단)법인)\s*[^\s,(]+")   # (주)뒤의 상호는 이름이 아니다
_PLACE = re.compile(r"(?<=[시군구읍면]\s)[가-힣]{2,3}[동리](?=\s|$)|(?<![가-힣])[가-힣]{3}(?=\s+(?:\S+\s+)*\S*(?:센터|도서관|교회|보존회|위원회|사업회|아파트|주민자치|문중)(?:\s|$|\())")   # 신풍동, 신장동 행정복지센터


def _hold(s):
    """이름으로 보면 안 되는 낱말(상호·동네·'○○○ 도서관')을 같은 길이의 빈 표시로 바꾼다(자리는 그대로)."""
    return _PLACE.sub(lambda m: "□" * len(m[0]), _ORG.sub(lambda m: "□" * len(m[0]), s))


def name_like(v):
    s = _hold(str(v or "")).strip()
    return is_name(re.sub(r"\s+", "", s)) if re.fullmatch(r"[가-힣](?:\s+[가-힣]){2}", s) else any(is_name(w) for w in _SPLIT.split(s))


def hide_names(v):
    """칸 값에서 사람 이름 모양의 낱말만 지우고 기관 이름은 남긴다."""
    s = str(v or "")
    if not name_like(s):
        return v
    if is_name(re.sub(r"\s+", "", s)):
        return ""
    held, out, i = _hold(s), [], 0
    for w in re.split("(" + _SPLIT.pattern + ")", held):
        out.append(GONE if is_name(w) else s[i:i + len(w)])
        i += len(w)
    return "".join(out)


_IN_TEXT = re.compile(rf"(?:(?<=[)\]_\-\s/.(*]))(?:[{SURNAME}][가-힣]{{2}})(?=$|[)\s,/&(]|강사|선생)")
_LABELED = re.compile(rf"((?:강\s*사|담\s*당\s*자?|문\s*의|작성자|등록자|신청자|성\s*명|이\s*름|대표자?|관\s*장|예약자|연락처)(?:\s*[:：]\s*|\s*\(\s*))((?:[{SURNAME}][가-힣]{{2}}|(?:남궁|황보|제갈|사공|선우|독고)[가-힣]{{1,2}})(?![가-힣]))")


def hide_labeled(v):
    """설명 글 속 '강사 : 홍길동' 꼴의 이름을 지운다(묶음을 풀 때, open_tables)."""
    if not isinstance(v, str) or len(v) < 5 or not (":" in v or "：" in v or "(" in v):
        return v
    return _LABELED.sub(lambda m: m[0] if _NOT_NAME.search(m[2]) else m[1] + GONE, v)


_WORD_END = re.compile(r"(?:반|생|초|터|핏|트|발|사|기는|와|의|는|를|을)$")   # 신기초·마스터·연습생처럼 강좌 이름에 흔한 낱말


def hide_in_title(v):
    """강좌 이름 끝에 붙은 강사 이름을 지운다('요가(월수)홍길동')."""
    return _IN_TEXT.sub(lambda m: m[0] if _WORD_END.search(m[0]) or _NOT_NAME.search(m[0]) else GONE, str(v)) if v else v


def split_mixed(rows):
    """MAYBE 칸을 둘로 나눈다: (사람 이름이 많아 칸째 뺄 것, 이름 낱말만 지울 것)."""
    cols = []
    for r in rows:
        for k in r:
            if k not in cols and needs_values(k):
                cols.append(k)
    drop, mask = [], []
    for c in cols:
        vals = {str(r.get(c) or "").strip() for r in rows} - {""}
        n = sum(name_like(v) for v in vals)
        if n >= 3 or (n >= 2 and n >= len(vals) * 0.2):
            drop.append(c)
        elif n:
            mask.append(c)
    return drop, mask


_SEX = re.compile(r"^(?:열람자|이용자|응답자|신청자|대출자|회원)?(?:성별|성별구분|남녀구분)$|^(?:sex|gender)$", re.I)
_AGE = re.compile(r"^(?:열람자|이용자|응답자|신청자|대출자|회원)?(?:생년|생년월일|출생년도|출생연도|태어난해|나이|연령|연령대|대출연령)$|^(?:birth|age)$", re.I)
_COUNT = re.compile(r"(?:수|건수|인원|인원\(명\)|\(명\)|비율|율|점수|매수|횟수|합계|계|값|금액|평균|천회\)|열량|\d+대이상|\d+세이상)$|^명$|조회|발급|키워드")


# 값이 대부분 사람 이름 모양이어도 그대로 두는 칸: 지은이·출연·수상·강연처럼 이름을 알리는 칸과 땅 이름·갈래 이름 칸
_PUBLIC_WORD = re.compile(
    r"저자|작가|지은이|글쓴이|그린이|엮은이|옮긴이|역자|필자|집필|저작자|작사|작곡|편곡|연주|지휘|안무|연출|감독|각색|^작(?:$|[/(])|출연|배우|가수|영화인|수상|발제|강연|인물|위인|작명|한글명|"
    r"읍면동|행정동|법정동|동명|동별|리명|리$|지명|지역|소재지|도로명|구역|마을|장소|공원|시장|노선|"
    r"명칭|품명|자료명|시설명|상호|전시|문양|분류|구분|유형|종류|종목|종단|종파|업종|업태|장르|용도|재료|재질|언어|매체|부서|학과|요일|단위|상태|비고|내용|"
    r"aut|auhr|dire|prodc|artist|actor|composer|title|addr|emd|dong|_ri$|sect|kind|_se_|div|biz|sort|type|cate|rmrk", re.I)


def guess_people(cols, rows, look=5000):
    """이름만으로는 모르는 칸 가운데 값이 거의 다 사람 이름인 칸(2026-12-23). 규칙에 없는 새 자료가 와도 이름이 공개되지 않게 하는 그물.
    기준: 앞 look 줄에서 값의 60% 넘게 이름 모양이고 서로 다른 이름이 8개 이상. 기관 이름 칸은 네 글자를 넘어 걸리지 않는다."""
    seen = {c: [0, 0, set()] for c in cols if not _PUBLIC_WORD.search(norm(c))}
    for r in rows[:look]:
        for c, t in seen.items():
            v = str(r.get(c) or "").strip()
            if v:
                t[0] += 1
                if len(v) <= 4 and is_name(v):
                    t[1] += 1
                    t[2].add(v)
    return [c for c, (n, k, names) in seen.items() if len(names) >= 8 and k > n * 0.6]


def person_rows(cols):
    """성별과 나이가 줄마다 있고 세는 칸이 없으면 사람(또는 이용 한 건)마다 한 줄인 표로 본다."""
    n = [norm(c) for c in cols]
    bare = [re.sub(r"[(\[].*$", "", c) for c in n]          # '성별(1.남성 / 2.여성)' 처럼 보기를 붙인 칸
    return any(_SEX.search(c) for c in bare) and any(_AGE.search(c) for c in bare) and not any(_COUNT.search(c) for c in n)


_WHO = re.compile(r"^(?:(?:회원|이용자|대출자|신청자|예약자|응답자|수강생|선수|고객)(?:id|아이디|번호|명|이름|일련번호)|user_?(?:id|no)|(?:member|mbr|mber)_?(?:id|no|sn|seq))$", re.I)
_LOGIN = re.compile(r"^아이디$")                      # '아이디' 는 줄 번호일 때가 많아 사람을 가리키는 다른 칸이 있을 때만
_ABOUT = re.compile(r"성별|연령|나이|생년|성명|선수|대출|열람|수강|예약|입장일")
_LOAN = re.compile(r"^(?:대출|반납|대여|열람)(?:일|일자|일시|날짜)$")
_TITLE = re.compile(r"^(?:도서명|서명|책이름|자료명|도서제목|제목)$")
_ROW_ID = re.compile(r"^(?:id|no|연번|번호|순번|일련번호|응답자.*)$", re.I)
_QUESTION = re.compile(r"^(?:S?Q|문)\d+", re.I)


def log_reason(cols):
    """사람마다·이용 한 번마다 한 줄인 기록(회원 번호, 대출 기록, 설문 응답)인가. 아니면 빈 글. 묶음을 풀 때 표마다 본다(open_tables)."""
    n = [norm(c) for c in cols]
    if any(_WHO.search(c) for c in n) or (any(_LOGIN.search(c) for c in n) and any(_ABOUT.search(c) for c in n)):
        return "사람마다의 기록(회원·이용자·선수를 가리키는 칸)"
    if any(_LOAN.search(c) for c in n) and any(_TITLE.search(c) for c in n) and not any(_COUNT.search(c) for c in n):
        return "대출·열람 한 건마다 한 줄인 이용 기록"
    if n and _ROW_ID.search(n[0]) and sum(bool(_QUESTION.search(c)) for c in n) >= 5:
        return "설문 응답자마다 한 줄"
    return ""


_MOBILE = re.compile(r"(?<![0-9])01(?:0[2-9][0-9]{7}|[16789][2-9][0-9]{6,7})(?![0-9])")   # 누리집 주소·글 속에 붙여 쓴 휴대전화(옛 번호까지)
_cache = {}


def rules(section, key, path=None):
    """catalog/personal_private.json 의 자료별 규칙."""
    path = path or RULES
    if path not in _cache:
        try:
            with open(path, encoding="utf-8") as f:
                _cache[path] = json.load(f)
        except (OSError, ValueError):
            _cache[path] = {}
    r = ((_cache[path].get("자료") or {}).get(section) or {}).get(str(key)) or {}
    return {"통째": r.get("통째로 비공개", ""), "뺄 칸": r.get("뺄 칸", []), "이름만": r.get("이름만 지울 칸", []),
            "제목": r.get("제목 속 이름 지울 칸", []), "번호": r.get("휴대전화 지울 칸", []), "사람 표 아님": bool(r.get("사람 표 아님")), "이름은 명칭": bool(r.get("이름 칸은 명칭"))}


def whole_reason(section, key, cols, path=None):
    """정리본을 공개하지 않을 까닭. 공개해도 되면 빈 글."""
    r = rules(section, key, path)
    return r["통째"] or ("" if r["사람 표 아님"] or not person_rows(cols) else "사람마다 한 줄이고 성별·나이가 함께 있음")


def worth_reading(section, key, cols, path=None):
    """표를 열어 볼 까닭이 있는가(칸 이름과 자료별 규칙만으로)."""
    r = rules(section, key, path)
    listed = {norm(c) for k in ("뺄 칸", "이름만", "제목", "번호") for c in r[k]}
    return any(norm(c) in listed or is_person_col(c) or needs_values(c) for c in cols)


def needs_values(col):
    """값을 봐야 뺄지 정할 수 있는 칸(MAYBE)."""
    return any(MAYBE.search(n) for n in names_of(col))


def plan(section, key, cols, rows, path=None, sample=None):
    """칸마다 할 일을 정한다. rows 는 MAYBE 칸의 값만 있어도 된다(큰 표를 두 번 나눠 읽을 때, open_tables).
    그때 온전한 앞줄은 sample 로 준다(guess_people)."""
    r = rules(section, key, path)
    want, only, title, phone = ({norm(c) for c in r[k]} for k in ("뺄 칸", "이름만", "제목", "번호"))
    auto_drop, auto_mask = split_mixed(rows)
    drop = {c for c in cols if norm(c) in want or ((is_person_col(c) or c in auto_drop) and norm(c) not in only)}
    fine = only | title | phone                      # 사람이 보고 정한 칸은 짐작으로 빼지 않는다
    drop |= {c for c in guess_people([c for c in cols if c not in drop], rows if sample is None else sample) if norm(c) not in fine}
    left = [c for c in cols if c not in drop]
    return {"뺄": drop, "이름": {c for c in left if norm(c) in only or c in auto_mask},
            "제목": {c for c in left if norm(c) in title}, "번호": {c for c in left if norm(c) in phone}}


def follow(p, rows):
    """plan 대로 줄을 고친다."""
    if not any(p.values()):
        return rows

    def fix(k, v):
        if k in p["번호"] and v:
            v = _MOBILE.sub("[전화 지움]", str(v))
        return hide_names(v) if k in p["이름"] else hide_in_title(v) if k in p["제목"] else v
    return [{k: fix(k, v) for k, v in x.items() if k not in p["뺄"]} for x in rows]


def apply(section, key, rows, path=None):
    """정리한 줄에 개인정보 규칙을 더한다. (남긴 줄, 뺀 칸, 통째로 비공개인 까닭)"""
    cols = list(dict.fromkeys(k for x in rows for k in x))
    why = whole_reason(section, key, cols, path)
    if why:
        return [], cols, why
    p = plan(section, key, cols, rows, path)
    return follow(p, rows), [c for c in cols if c in p["뺄"]], ""


def private_meta(meta, why, where="culture-research(비공개) Release files-날짜"):
    """정리본을 공개하지 않는 자료의 meta. 색인(index_cols)이 '비공개로 옮김' 을 읽는다."""
    for k in ("남긴 칸", "뺀 칸", "정리본 크기", "정리본 sha256", "좌표 남긴 줄"):
        meta.pop(k, None)
    meta.update({"정리본": "공개 안 함", "정리본 안 둔 이유": f"{WHY}({why})",
                 "비공개로 옮김": {"곳": where, "파일": str(meta.get("원본", "")).replace("Release 첨부 ", ""), "까닭": f"개인정보(2026-12-23 사용자 결정): {why}"}})
    return meta
