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
ENV = "_KCISA_TRY"   # 시험 중인 키를 잠깐 넣어 두는 환경변수(culture_api.run_job 이 job['key'] 이름으로 읽음)


def parse_keys(text):
    """한 줄에 하나. "이름=키", "이름: 키" 처럼 적어도 마지막 토막만 쓴다. 빈 줄·중복은 뺀다."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip().strip('"\'')
        if not line or line.startswith("#"):
            continue
        tok = re.split(r"[=:\s]+", line)[-1].strip()
        if len(tok) >= 16 and tok not in out:
            out.append(tok)
    return out


def quick_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "gov-lib-data", "Accept": "application/json, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


ERRKEYS = {"resultcode", "resultmsg", "errmsg", "returnreasoncode", "returnauthmsg", "returncode", "errcode", "message"}


def looks_ok(rows):
    """키가 틀려도 응답 머리(resultCode 등)나 빈 사전이 '항목'처럼 잡히므로 실제 자료 줄인지 본다."""
    good = [r for r in rows if len([v for v in r.values() if str(v).strip()]) >= 2 and not ({k.lower() for k in r} & ERRKEYS)]
    return bool(good)


def job_of(a):
    return {"id": f"kcisa-{a['id']}", "name": a["name"], "kind": a.get("kind", "facility"), "key": ENV,
            "url": [a["url"]], "params": {}, "page": ("pageNo", "numOfRows", 100), "src": a["src"], "max_pages": 300}


def match(apis, keys, get=quick_get, log=print):
    """API마다 맞는 키의 순번을 찾는다(키 하나가 여러 API에 맞아도 된다)."""
    found = {}
    for a in apis:
        job = job_of(a)
        for i, k in enumerate(keys):
            os.environ[ENV] = k
            try:
                res = ca.run_job(job, get=get, max_pages=1, log=lambda *x: None)
            except Exception:  # noqa: BLE001
                continue
            if looks_ok(res.get("rows") or []):
                found[a["id"]] = i
                break
        log(f"{a['id']} {a['name']}: {'키 찾음' if a['id'] in found else '맞는 키 없음'}")
    os.environ.pop(ENV, None)
    return found


def run(only=None, log=print):
    keys = parse_keys(os.environ.get("KCISA_KEYS", ""))
    apis = json.load(open(CAT, encoding="utf-8"))["apis"]
    if only:
        apis = [a for a in apis if a["id"] in set(only.split(","))]
    summary = {}
    if not keys:
        log("KCISA_KEYS 가 비어 있음"); return {"상태": "키 없음"}
    log(f"키 {len(keys)}개, API {len(apis)}개")
    found = match(apis, keys, log=log)
    for a in apis:
        if a["id"] not in found:
            summary[a["id"]] = {"자료": a["name"], "상태": "맞는 키 없음"}
            continue
        job = job_of(a)
        os.environ[ENV] = keys[found[a["id"]]]
        try:
            res = ca.run_job(job, log=lambda *x: None)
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
