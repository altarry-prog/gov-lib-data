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


# 키 묶음 + API 하나짜리 키(이름 붙은 Secrets)도 모두 후보로 본다(2026-12-07: 새로들어온책 키가 묶음에 없어 '맞는 키 없음').
KEY_ENVS = ("KCISA_KEYS", "KCISA_KEYS2", "KCISA_KEYS3", "KCISA_KEYS4", "KCISA_KEYS5", "KCISA_KEYS6", "KCISA_KEYS7", "KCISA_NEWBOOK_KEY", "KCISA_PRESS_KEY",
            "KCISA_POLICY_KR_KEY", "KCISA_POLICY_INTL_KEY", "KCISA_NLCY_RECO_KEY", "KCISA_BOOKSTORE_KEY", "KCISA_USEDBOOK_KEY", "KCISA_KEY")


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


PROBE_TIMEOUT = 45   # 키 시험 한 번의 기다림(초)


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


def job_of(a, big=False):
    j = {"id": f"kcisa-{a['id']}", "name": a["name"], "kind": a.get("kind", "facility"), "key": ENV,
         "url": [a["url"]], "params": {}, "page": ("pageNo", "numOfRows", 500), "src": a["src"], "max_pages": 60}
    if big:   # 2026-12-02: 60쪽(3만 건) 한도에 걸린 큰 자료는 전체 건수만큼 쪽 수를 늘려 따로(kcisa-big) 받는다
        j["grow"] = True
        # 2026-12-14: 540 국립중앙박물관이 두 번 연달아 같은 584쪽 504 로 멈춤(294,508건 중 291,500) — 큰 자료는
        # 끊긴 쪽만 건너뛰고 계속 받는다(세 쪽 연달아 끊기면 멈춤). 건너뛴 쪽은 비고에 남는다
        j["skip_pages"] = True
        # 2026-12-15: 540 이 셋째 실행에서 원천이 느려 220쪽에서 시간 한도(앞선 291,500건 유지) — 남은 6쪽을 받으려고
        # 매번 1쪽부터 다시 받지 않게, 멈춘 쪽부터 이어받고 앞서 받은 줄과 합친다(워크플로가 처음에 비공개에서 되돌림)
        j["resume"] = True
        # 2026-12-16: 앞선 표를 못 읽으면 1쪽부터 2시간 받아도 줄 수가 적어 버려졌다(12-14·12-15) → 받지 않고 까닭만 남긴다
        j["need_old"] = True
    return j


def is_big(aid, root=ROOT):
    """큰 자료(kcisa-big 이 끝까지 받은 것)는 매월 묶음 실행에서 건너뛴다(3만 건으로 덮지 않게)."""
    try:
        return bool(json.load(open(os.path.join(root, "data", f"kcisa-{aid}", "meta.json"), encoding="utf-8")).get("큰자료"))
    except (OSError, ValueError):
        return False


def patient_get(url, timeout=60, tries=5, wait=30):
    """큰 자료용: 429(요청 과다)·5xx·끊김이면 30·60·90·120초 쉬었다 다시."""
    for i in range(tries):
        try:
            return quick_get(url, timeout=timeout)
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(wait * (i + 1))


def big_targets(check=None):
    """지난 결과에서 '페이지 한도'·'429'·'끊김'·'시간 한도' 로 일부만 받은 API id 들."""
    check = check or os.path.join(ROOT, "data", "_check", "kcisa.json")
    try:
        res = json.load(open(check, encoding="utf-8"))["결과"]
    except (OSError, ValueError, KeyError):
        return []
    # 2026-12-17: '일부(앞선 정리본 유지)'(되돌린 결과)도 일부다. == 로 보면 540·380 이 대상에서 빠져 이어받기가 멈춘다
    # 2026-12-22: '시간 한도로 멈춤'(55·56·131·182·580)은 이어받기가 없던 때 늘 같은 쪽에서 멈춰 뺐다. 지금은 멈춘 쪽부터 이어받으므로 넣는다
    return sorted((k for k, v in res.items() if str(v.get("상태", "")).startswith("일부")
                   and re.search(r"페이지 한도|429|끊김|시간 한도", str(v.get("비고", "")))), key=lambda x: int(x) if x.isdigit() else 0)


def run_big(aid, log=print, get=None, root=ROOT):
    """API 하나를 끝까지 받는다(쪽 수 = 전체 건수 ÷ 한 쪽, 최대 2,000쪽). 결과는 data/_check/kcisa_big/<id>.json."""
    keys = parse_keys("\n".join(os.environ.get(n, "") for n in KEY_ENVS))
    a = next((x for x in json.load(open(CAT, encoding="utf-8"))["apis"] if x["id"] == aid), None)
    out = os.path.join(root, "data", "_check", "kcisa_big", f"{aid}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if not a or not keys:
        r = {"자료": (a or {}).get("name", aid), "상태": "키 없음" if a else "목록에 없음"}
        json.dump(r, open(out, "w", encoding="utf-8"), ensure_ascii=False)
        return r
    found = match([a], keys, log=log)
    if aid not in found:
        r = {"자료": a["name"], "상태": "맞는 키 없음"}
    else:
        job = job_of(a, big=True)
        # 2026-12-03: kcisa-big 갈래 일 제한은 150분. 429 로 오래 쉬면 제한에 걸려 받은 것까지 잃으므로 130분에 멈추고 저장
        job["deadline"] = time.time() + int(os.environ.get("KCISA_BIG_BUDGET_MIN", "130")) * 60
        os.environ[ENV] = keys[found[aid]]
        try:
            res = ca.run_resumable(job, root=os.path.join(root, "data"), get=get or patient_get, log=lambda *x: None)
            meta = ca.save(job, res, root=os.path.join(root, "data"))
            mp = os.path.join(root, "data", job["id"], "meta.json")
            if os.path.exists(mp) and res.get("rows"):
                m = json.load(open(mp, encoding="utf-8"))
                m["큰자료"] = True
                json.dump(m, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            r = {k: meta.get(k) for k in ("자료", "상태", "건수", "시군구수", "비고")}
        except Exception as e:  # noqa: BLE001
            r = {"자료": a["name"], "상태": "오류", "비고": ca.redact(str(e), keys[found[aid]])[:200]}
        finally:
            os.environ.pop(ENV, None)
    json.dump(r, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"{aid}: {r['상태']} {r.get('건수', '')} {r.get('비고', '')}")
    return r


def page_check(aid, log=print, get=None, root=ROOT, keys=None, plan=None):
    """쪽 넘김이 먹는지 본다(받지 않음, 줄 내용은 남기지 않고 셈만). 결과 data/_check/kcisa_pagecheck/<id>.json.

    2026-12-18: 540 국립중앙박물관이 끝까지 받았는데 466,009줄 중 서로 다른 줄이 23,346(원천전체 294,509) —
    원천이 같은 줄을 되풀이하는지, 쪽 번호가 어느 쪽부터 안 먹어 같은 쪽을 주는지 가리려고.
    - 500줄 1·2쪽이 서로 겹치는지, 100줄 1~5쪽을 합치면 500줄 1쪽과 같은지(쪽 크기·쪽 번호가 먹는지)
    - 뒤쪽(기본 300·301쪽)이 서로 다른지, 같은 쪽을 두 번 부르면 같은지(순서가 흔들리는지)
    한 번 부르기 실패는 그 칸만 '실패'로 적고 끝까지 간다."""
    keys = keys if keys is not None else parse_keys("\n".join(os.environ.get(n, "") for n in KEY_ENVS))
    a = next((x for x in json.load(open(CAT, encoding="utf-8"))["apis"] if x["id"] == aid), None)
    out = os.path.join(root, "data", "_check", "kcisa_pagecheck", f"{aid}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    get = get or patient_get
    r = {"자료": (a or {}).get("name", aid), "날짜": time.strftime("%Y-%m-%d"), "쪽": {}, "실패": []}
    found = match([a], keys, log=log) if a and keys else {}
    if aid not in found:
        r["상태"] = "맞는 키 없음" if a else "목록에 없음"
    else:
        key, job = keys[found[aid]], job_of(a, big=True)
        sets = {}
        for size, page in (plan or [(500, 1), (500, 2), (100, 1), (100, 2), (100, 3), (100, 4), (100, 5), (500, 300), (500, 300), (500, 301)]):
            name = f"{size}줄 {page}쪽" + (" 다시" if f"{size}줄 {page}쪽" in sets else "")
            try:
                text = get(ca.build_url(job, a["url"], key, {"pageNo": page, "numOfRows": size}))
                rows = ca.xml_items(text) if text.lstrip().startswith("<") else ca.find_items(json.loads(text))
            except Exception as e:  # noqa: BLE001
                r["실패"].append(f"{name}: {ca.redact(str(e), key)[:80]}")
                continue
            ks = [ca.row_key(job, x) for x in rows if isinstance(x, dict)]
            sets[name] = set(ks)
            r["쪽"][name] = {"줄": len(ks), "서로 다른 줄": len(set(ks))}
            time.sleep(1)

        def ov(x, y):
            return len(sets[x] & sets[y]) if x in sets and y in sets else None
        small = set().union(*[sets[f"100줄 {i}쪽"] for i in range(1, 6) if f"100줄 {i}쪽" in sets]) if any(f"100줄 {i}쪽" in sets for i in range(1, 6)) else None
        r["비교"] = {"500줄 1쪽∩2쪽": ov("500줄 1쪽", "500줄 2쪽"), "500줄 300쪽∩301쪽": ov("500줄 300쪽", "500줄 301쪽"),
                    "500줄 300쪽 두 번 같은 줄": ov("500줄 300쪽", "500줄 300쪽 다시"),
                    "100줄 1~5쪽 합∩500줄 1쪽": len(small & sets["500줄 1쪽"]) if small is not None and "500줄 1쪽" in sets else None}
        p1, p2 = r["쪽"].get("500줄 1쪽"), r["쪽"].get("500줄 2쪽")
        c = r["비교"]
        if c["500줄 1쪽∩2쪽"] is None or not p1:
            r["판정"] = "판정 못 함(부르기 실패)"
        elif c["500줄 1쪽∩2쪽"] >= 0.9 * p1["서로 다른 줄"]:
            r["판정"] = "쪽 번호가 안 먹음(1·2쪽이 거의 같음)"
        elif c["500줄 300쪽∩301쪽"] and c["500줄 300쪽∩301쪽"] >= 0.9 * r["쪽"]["500줄 300쪽"]["서로 다른 줄"]:
            r["판정"] = "뒤쪽에서 쪽 번호가 안 먹음(300·301쪽이 거의 같음)"
        elif p1["서로 다른 줄"] < 0.5 * p1["줄"]:
            r["판정"] = "원천 되풀이(한 쪽 안에서도 같은 줄이 되풀이)"
        else:
            r["판정"] = "쪽 넘김 정상(쪽끼리 안 겹침) — 서로 다른 줄이 적으면 원천 되풀이"
        r["상태"] = "확인"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    log(f"{aid}: {r['상태']} {r.get('판정', '')}")
    return r


def merge_big(root=ROOT):
    """갈래별 결과(data/_check/kcisa_big/*.json)를 data/_check/kcisa.json 에 반영하고 지운다."""
    d = os.path.join(root, "data", "_check", "kcisa_big")
    main_p = os.path.join(root, "data", "_check", "kcisa.json")
    m = json.load(open(main_p, encoding="utf-8")) if os.path.exists(main_p) else {"결과": {}}
    n = 0
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".json"):
            r = json.load(open(os.path.join(d, f), encoding="utf-8"))
            if r.get("상태") not in ("키 없음", "목록에 없음"):
                prev = m["결과"].get(f[:-5]) or {}
                # 2026-12-13: 갈래에서 키 시험만 잠깐 끊겨도 '맞는 키 없음'이 앞선 '일부 3만 건'을 덮었다(54·652).
                # 받은 것이 없는 결과(맞는 키 없음·오류)는 앞선 결과를 그대로 두고 비고에만 남긴다 → 다음 달 대상에서도 안 빠짐
                if r.get("상태") in ("맞는 키 없음", "오류") and prev.get("건수"):
                    prev = dict(prev)
                    note = f"kcisa-big {time.strftime('%Y-%m-%d')}: {r.get('상태')}(앞선 결과 유지)"
                    prev["비고"] = " / ".join(x for x in (str(prev.get("비고") or "").split(" / kcisa-big ")[0], note) if x)
                    m["결과"][f[:-5]] = prev
                else:
                    m["결과"][f[:-5]] = r
                n += 1
            os.remove(os.path.join(d, f))
    json.dump(m, open(main_p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return n


def probe(a, key, get):
    """키 하나로 1쪽만 받아 본다. 환경변수 대신 주소를 직접 만든다(여러 갈래로 동시에 돌리므로)."""
    job = job_of(a)
    url = ca.build_url(job, a["url"], key, {"pageNo": 1, "numOfRows": 5})
    for i in range(4):   # 2026-11-30: 키 68개를 동시에 시험하다 429(요청 과다)로 맞는 키를 "없음"으로 잘못 판정 → 429 면 쉬었다 다시
        try:
            text = get(url)
            break
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "429" in msg and i < 3:
                time.sleep(15 * (i + 1))
                continue
            # 2026-12-12: 틀린 키는 문지기가 곧바로 403 을 준다. 느린 원천(보도자료·박물관)은 맞는 키일 때만 오래 걸려
            # 12초에 끊겨 '맞는 키 없음'이 됐다(같은 키로 culture-api 는 받음) → 시간 초과면 한 번 더 기다려 본다
            if ("timed out" in msg or "timeout" in msg.lower()) and i < 1:
                continue
            return False
    try:
        rows = ca.xml_items(text) if text.lstrip().startswith("<") else ca.find_items(json.loads(text))
    except Exception:  # noqa: BLE001
        return False
    return looks_ok(rows)


def match(apis, keys, get=None, log=print, workers=3):
    """API마다 맞는 키의 순번을 찾는다. API 하나에 키들을 동시에 시험하고, 한 번 맞은 키는 다음 API에서 먼저 본다."""
    from concurrent.futures import ThreadPoolExecutor
    get = get or (lambda u: quick_get(u, timeout=PROBE_TIMEOUT))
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
    keys = parse_keys("\n".join(os.environ.get(n, "") for n in KEY_ENVS))
    apis = json.load(open(CAT, encoding="utf-8"))["apis"]
    if only:
        apis = [a for a in apis if a["id"] in set(only.split(","))]
    summary = {}
    if not keys:
        log("KCISA_KEYS 가 비어 있음"); return {"상태": "키 없음"}
    log(f"키 {len(keys)}개, API {len(apis)}개")
    t0 = time.time()
    found = match(apis, keys, log=log)
    old = {}
    try:
        old = json.load(open(os.path.join(ROOT, "data", "_check", "kcisa.json"), encoding="utf-8"))["결과"]
    except (OSError, ValueError, KeyError):
        pass
    for a in apis:
        if is_big(a["id"]) and a["id"] in old:
            summary[a["id"]] = old[a["id"]]   # 큰 자료는 kcisa-big 이 받는다
            continue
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
    ap.add_argument("--big", help="큰 자료 하나(id)를 끝까지")
    ap.add_argument("--big-targets", action="store_true", help="큰 자료 id 목록(JSON)을 찍는다")
    ap.add_argument("--merge-big", action="store_true")
    ap.add_argument("--page-check", help="쪽 넘김 확인만(받지 않음, id)")
    a = ap.parse_args()
    if a.page_check:
        page_check(a.page_check)
    elif a.big_targets:
        print(json.dumps(big_targets()))
    elif a.merge_big:
        print("반영", merge_big())
    elif a.big:
        run_big(a.big)
    else:
        run(a.only)
