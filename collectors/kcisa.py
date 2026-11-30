"""문화데이터광장(한국문화정보원, culture.go.kr) 오픈API 여러 개를 키 묶음 하나로 받는다.

키는 API마다 메일로 따로 오는데, 사용자가 어느 키가 어느 API 것인지 모른 채 Secrets KCISA_KEYS 에
한 줄에 하나씩 넣는다(2026-11-29 사용자 결정). 그래서 API마다 키를 차례로 1쪽만 시험해 맞는 키를 찾고,
찾으면 그 키로 끝까지 받는다. 키·짝은 어떤 파일·기록에도 남기지 않는다.
저장은 culture_api.save 를 그대로 쓴다(전화·좌표·개인 칸 제거, 민간 업소는 시군구 개수만).
"""
import argparse, json, os, re, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import culture_api as ca  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CAT = os.path.join(ROOT, "catalog", "kcisa_apis.json")
ENV = "_KCISA_TRY"
BUDGET = 100 * 60   # 한 번 실행에 쓰는 시간(초). 넘으면 남은 API는 다음 실행에서


def parse_keys(text):
    """키 묶음을 읽는다. 한 줄에 하나("이름=키" 처럼 적어도 됨)도 되고, 서비스키 메일 본문을 통째로 붙여도 된다
    (2026-11-30 사용자 결정: 메일을 그대로 붙여 넣음). 주소(URL)는 먼저 지우고, 숫자와 글자가 섞인 20자 넘는
    토막(UUID 포함)만 키로 본다. 중복은 뺀다."""
    out = []
    body = re.sub(r"https?://\S+", " ", text or "")
    for line in body.splitlines():
        line = line.strip().strip('"\'')
        if not line or line.startswith("#"):
            continue
        for tok in re.findall(r"[A-Za-z0-9%+/_-]{20,}={0,2}", line):
            uuid = re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", tok)
            mixed = re.search(r"\d", tok) and re.search(r"[A-Za-z]", tok)
            if len(tok) >= 20 and (uuid or mixed) and tok not in out:
                out.append(tok)
    return out


def quick_get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": "gov-lib-data", "Accept": "application/json, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


ERRKEYS = {"resultcode", "resultmsg", "errmsg", "returnreasoncode", "returnauthmsg", "returncode", "errcode", "message"}


def looks_ok(rows):
    """키가 틀려도 응답 머리(resultCode 등)나 빈 사전이 '항목'처럼 잡히므로 실제 자료 줄인지 본다."""
    good = [r for r in rows if len([v for v in r.values() if str(v).strip()]) >= 2 and not ({k.lower() for k in r} & ERRKEYS)]
    return bool(good)


def fast_get(url, timeout=30):
    """끝까지 받을 때: 두 번만 다시 시도하고 오래 기다리지 않는다(culture_api.http_get 은 5번·최대 25초 대기)."""
    for i in range(3):
        try:
            return quick_get(url, timeout=timeout)
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(3)


def job_of(a):
    return {"id": f"kcisa-{a['id']}", "name": a["name"], "kind": a.get("kind", "facility"), "key": ENV,
            "url": [a["url"]], "params": {}, "page": ("pageNo", "numOfRows", 500), "src": a["src"], "max_pages": 60}


def probe(a, key, get):
    """키 하나로 1쪽만 받아 본다. 환경변수 대신 주소를 직접 만든다(여러 갈래로 동시에 돌리므로)."""
    job = job_of(a)
    url = ca.build_url(job, a["url"], key, {"pageNo": 1, "numOfRows": 5})
    for i in range(4):   # 2026-11-30: 키 68개를 동시에 시험하다 429(요청 과다)로 맞는 키를 "없음"으로 잘못 판정 → 429 면 쉬었다 다시
        try:
            text = get(url)
            break
        except Exception as e:  # noqa: BLE001
            if "429" in str(e) and i < 3:
                time.sleep(15 * (i + 1))
                continue
            return False
    try:
        rows = ca.xml_items(text) if text.lstrip().startswith("<") else ca.find_items(json.loads(text))
    except Exception:  # noqa: BLE001
        return False
    return looks_ok(rows)


def match(apis, keys, get=quick_get, log=print, workers=3):
    """API마다 맞는 키의 순번을 찾는다. API 하나에 키들을 동시에 시험하고, 한 번 맞은 키는 다음 API에서 먼저 본다."""
    from concurrent.futures import ThreadPoolExecutor
    found, hits = {}, []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for a in apis:
            order = hits + [i for i in range(len(keys)) if i not in hits]
            res = list(ex.map(lambda i: (i, probe(a, keys[i], get)), order))
            ok = [i for i, r in res if r]
            if ok:
                found[a["id"]] = ok[0]
                if ok[0] not in hits:
                    hits.insert(0, ok[0])
            log(f"{a['id']} {a['name']}: {'키 찾음' if ok else '맞는 키 없음'}")
    return found


def run(only=None, log=print):
    keys = parse_keys("\n".join(os.environ.get(n, "") for n in ("KCISA_KEYS", "KCISA_KEYS2", "KCISA_KEYS3")))
    apis = json.load(open(CAT, encoding="utf-8"))["apis"]
    if only:
        apis = [a for a in apis if a["id"] in set(only.split(","))]
    summary = {}
    if not keys:
        log("KCISA_KEYS 가 비어 있음"); return {"상태": "키 없음"}
    log(f"키 {len(keys)}개, API {len(apis)}개")
    t0 = time.time()
    found = match(apis, keys, log=log)
    for a in apis:
        if a["id"] not in found:
            summary[a["id"]] = {"자료": a["name"], "상태": "맞는 키 없음"}
            continue
        job = job_of(a)
        os.environ[ENV] = keys[found[a["id"]]]
        try:
            if time.time() - t0 > BUDGET:
                summary[a["id"]] = {"자료": a["name"], "상태": "시간 예산 초과(다음 달에)"}
                continue
            res = ca.run_job(job, get=fast_get, log=lambda *x: None)
            meta = ca.save(job, res)
            summary[a["id"]] = {k: meta.get(k) for k in ("자료", "상태", "건수", "시군구수", "비고")}
        except Exception as e:  # noqa: BLE001
            summary[a["id"]] = {"자료": a["name"], "상태": "오류", "비고": ca.redact(str(e), keys[found[a["id"]]])[:200]}
        finally:
            os.environ.pop(ENV, None)
        log(f"{a['id']}: {summary[a['id']]['상태']} {summary[a['id']].get('건수', '')}")
        time.sleep(0.5)
    out = os.path.join(ROOT, "data", "_check", "kcisa.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"수집일": ca.TODAY.isoformat(), "키수": len(keys), "결과": summary}, open(out, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    run(ap.parse_args().only)
