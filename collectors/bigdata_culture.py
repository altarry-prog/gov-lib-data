"""문화 빅데이터 플랫폼(한국문화정보원, bigdata-culture.kr) 데이터 상품 전체 목록.

목록 엑셀(allListDown.do, 키·로그인 없음)을 받아 catalog/bigdata_culture.csv 와 .meta.json 으로 둔다.
상품 파일 내려받기는 로그인이 있어야 해서(2026-11-30 확인) 여기서는 목록만 모은다.
전화·이메일·담당자 칸은 저장하지 않고, 상품 설명 글 속 전화·이메일도 지운다(2027-01-02 수집 점검: 문의처 전화·메일 95개가 남아 있었음).
"""
import collections, csv, datetime, hashlib, json, os, re, sys, urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import research as R  # noqa: E402
from culture_api import scrub  # noqa: E402

URL = "https://www.bigdata-culture.kr/bigdata/data_market/allListDown.do"
SRC = "https://www.bigdata-culture.kr/bigdata/user/data_market/list.do"
DROP = re.compile(r"전화|연락처|이메일|e-?mail|담당자|tel|phone|fax|팩스", re.I)
PRICE = re.compile(r"가격|유무료|과금|판매")


def http_get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def run(root=".", get=http_get, today=None, log=print):
    today = today or datetime.date.today().isoformat()
    raw = get(URL)
    grid = R.read_xlsx(raw)
    hi = next((i for i, r in enumerate(grid[:10]) if sum(1 for c in r if c) >= 3), None)
    if hi is None:
        raise SystemExit("목록 제목 줄을 못 찾음")
    cols = [c or f"칸{i}" for i, c in enumerate(grid[hi])]
    rows = [dict(zip(cols, r)) for r in grid[hi + 1:] if any(r)]
    rows = [{k: v if str(v).startswith("http") else scrub(v) for k, v in r.items()} for r in rows]   # 링크의 번호는 전화가 아니다
    head = [c for c in cols if not DROP.search(c)]
    out = os.path.join(root, "catalog")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "bigdata_culture.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=head, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    pc = next((c for c in head if PRICE.search(c)), None)
    meta = {"자료": "문화 빅데이터 플랫폼 데이터 상품 전체 목록", "원천": SRC, "호출": URL, "수집일": today, "기준일": today,
            "이용조건": "목록 공개(로그인 없이 받음). 상품별 이용조건은 각 상세 화면 기준", "상태": "성공", "건수": len(rows),
            "칸": head, "뺀 칸": [c for c in cols if DROP.search(c)],
            "가격 구분": dict(collections.Counter(r.get(pc, "") for r in rows).most_common()) if pc else "가격 칸 못 찾음",
            "비고": "상품 파일은 로그인해야 받음 → 아직 안 받음", "지문": hashlib.sha256(raw).hexdigest()}
    json.dump(meta, open(os.path.join(out, "bigdata_culture.meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"빅데이터 플랫폼 목록 {len(rows)}건, 가격: {meta['가격 구분']}")
    return meta


if __name__ == "__main__":
    run()
