"""수집 건강 점검 한 장(H44, 2026-12-29): docs/health.json. 하루 두 번 손으로 세던 것을 progress 워크플로가 대신 적는다.

- 예약이 있는 워크플로마다: 마지막 결과, 마지막 성공에서 지난 시간, 이어진 실패 수(시간 한도 취소도 실패. 시작도 못 하고 밀린 취소는 따로), 예약 빠짐
- 성공으로 끝났지만 원천에 안 닿은 실행(그 실행의 경고 글에서 읽음). 날마다 도는 워크플로만, 두 번 이어지면 '판단 필요'
- 저장소: 크기와 이레 동안 는 양, 시군구 한 표의 줄 수·코드 붙은 비율(앞 판과 견줌), 손으로 꺼진 워크플로
- 받은 수(docs/progress.json)가 하루 전·이레 전보다 줄었는지, 남았는데 그대로인지
- 맨 위 '판단 필요': 사람이나 세션이 볼 것만 한 줄씩. 일부러 쉬는 것은 catalog/health_rest.json 에 까닭과 다시 볼 날을 적는다.
저장소가 커지지 않게 여섯 시간에 한 번만 새로 만든다. GitHub 에 못 닿으면 앞 판을 그대로 두고 아무것도 쓰지 않는다.
사용: python3 collectors/health.py   (GH_TOKEN 이 있으면 씀. 공개 저장소라 읽기에 권한을 더하지 않아도 된다)
"""
import datetime as dt
import glob
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unify as U  # noqa: E402  cron 칸 읽기

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
API = "https://api.github.com/repos/altarry-prog/gov-lib-data"
KST, UTC = dt.timezone(dt.timedelta(hours=9)), dt.timezone.utc
EVERY = 6            # 시간. 이보다 새것이면 다시 만들지 않는다
LATE = 24            # 예약이 이만큼(시간) 늦으면 빠진 것으로 본다(13~15시간 늦는 일은 잦음)
OVERDUE = 48         # 마지막 성공이 예정에서 이만큼 지나면
BIG_KB = 900_000     # 저장소 크기 선(1GB 아래)
DROP = 0.05
UNREACHED = re.compile(r"안 닿|접속 시간 초과")   # 수집기가 '이 실행기에서는 원천에 안 닿음'으로 남기는 경고(dg_auto·file_bulk·standard·kosis_culture)


def api(path, tries=3):
    head = {"User-Agent": "gov-lib-data health", "Accept": "application/vnd.github+json"}
    if os.environ.get("GH_TOKEN"):
        head["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(API + path, headers=head), timeout=30) as r:
                return json.load(r)
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise


def jload(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def when(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def kst(t):
    return t.astimezone(KST).strftime("%Y-%m-%d %H:%M") if t else ""


def workflows(wf_dir):
    """예약이 있는 워크플로 {이름: {"파일", "cron": [...], "끊김": cancel-in-progress 가 켜진 것}}."""
    out = {}
    for p in sorted(glob.glob(os.path.join(wf_dir, "*.yml"))):
        with open(p, encoding="utf-8") as f:
            t = "\n".join(x for x in f.read().splitlines() if not x.lstrip().startswith("#"))
        crons = re.findall(r"cron:\s*['\"]([^'\"]+)['\"]", t)
        m = re.search(r"^name:\s*(\S+)", t, re.M)
        if crons:
            out[m[1] if m else os.path.basename(p)[:-4]] = {"파일": os.path.basename(p), "cron": crons, "끊김": bool(re.search(r"cancel-in-progress:\s*true", t))}
    return out


def cron_times(cron, now, n=2, days=400):
    """now 앞에서 가장 가까운 예정 시각 n개(UTC, 새것부터)."""
    f = cron.split()
    out = []
    if len(f) != 5:
        return out
    hs = [h for h in range(23, -1, -1) if U._cron_field(f[1], h)]
    ms = [m for m in range(59, -1, -1) if U._cron_field(f[0], m)]
    for k in range(days):
        d = (now - dt.timedelta(days=k)).date()
        if not (U._cron_field(f[3], d.month) and U._cron_field(f[2], d.day) and U._cron_field(f[4], (d.weekday() + 1) % 7)):
            continue
        for h in hs:
            for m in ms:
                t = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=UTC)
                if t <= now:
                    out.append(t)
                    if len(out) == n:
                        return out
    return out


def hours(a, b):
    return round((a - b).total_seconds() / 3600, 1)


def judge(runs, crons, now, pushed_out=lambda r: False):
    """실행 목록(새것부터)과 예약으로 한 줄. pushed_out(실행) 은 시작도 못 하고 밀린 취소인지."""
    ran, waited = [], 0
    for r in runs:
        if r.get("conclusion") == "cancelled" and pushed_out(r):
            waited += 1
        else:
            ran.append(r)
    done = [r for r in ran if r.get("status") == "completed"]
    good = next((when(r["created_at"]) for r in done if r["conclusion"] == "success"), None)
    bad = 0
    for r in done:
        if r["conclusion"] in ("success", "skipped"):
            break
        bad += 1
    row = {"마지막 결과": "", "마지막 시각": "", "마지막 성공": kst(good), "이어진 실패": bad}
    if ran:
        c = ran[0].get("conclusion") if ran[0].get("status") == "completed" else "도는 중"
        row["마지막 결과"] = {"success": "성공", "failure": "실패", "cancelled": "취소", "timed_out": "실패", "startup_failure": "실패", "skipped": "건너뜀"}.get(c, c or "")
        row["마지막 시각"] = kst(when(ran[0]["created_at"]))
    if waited:
        row["밀린 취소"] = waited
    need = []
    if bad >= 2:
        need.append(f"{bad}번 이어서 실패·취소")
    # 예정에서 LATE 시간이 지난 가장 새 예약. 그 뒤에 예약으로 돈 것이 없으면 빠진 것
    past = sorted((t for c in crons for t in cron_times(c, now - dt.timedelta(hours=LATE), 1)), reverse=True)
    if past:
        since = past[0]
        if not any(r.get("event") == "schedule" and when(r["created_at"]) >= since for r in runs) and (runs and when(runs[-1]["created_at"]) < since):
            row["예약 빠짐"] = kst(since)
            if not any(when(r["created_at"]) >= since for r in runs):   # 손으로나 이어서 돌았으면 일은 된 것
                need.append(f"{kst(since)} 예약이 안 옴")
        old = sorted((t for c in crons for t in cron_times(c, now - dt.timedelta(hours=OVERDUE), 1)), reverse=True)
        going = any(r.get("status") != "completed" for r in ran)
        if runs and old and not going and (good is None or good < old[0]) and when(runs[-1]["created_at"]) < old[0] and bad < 2 and not need:
            need.append(f"{kst(old[0])} 예정 뒤로 성공이 없음(마지막 성공 {kst(good) or '목록에 없음'})")
    return row, need


def unreached(runs, get):
    """성공으로 끝난 실행이 원천에 안 닿았다고 경고했으면 새것부터 세어 {"번", "시각", "글"}. 못 읽으면 None(모르는 것을 정상이라 하지 않는다).
    2026-12-30: dg-auto·research 가 새로 받은 것 없이 '성공'으로 끝나 이 점검이 못 잡았다."""
    n, first, text = 0, "", ""
    for r in [r for r in runs if r.get("status") == "completed" and r.get("conclusion") == "success"][:2]:
        try:
            notes = [str(a.get("message") or "") for j in get(f"/actions/runs/{r['id']}/jobs?per_page=30")["jobs"]
                     for a in get(f"/check-runs/{j['id']}/annotations?per_page=50")]
        except Exception:  # noqa: BLE001
            return None if n == 0 else {"번": n, "시각": first, "글": text}
        hit = next((x for x in notes if UNREACHED.search(x)), "")
        if not hit:
            break
        n += 1
        first, text = first or kst(when(r["created_at"])), text or hit[:120]
    return {"번": n, "시각": first, "글": text}


def day_back(hist, now, days):
    """days 일 앞의 가장 가까운 기록(그 앞 것 가운데 가장 새것)."""
    lim = (now - dt.timedelta(days=days)).timestamp()
    old = [h for h in hist if h["때"] <= lim]
    return old[-1] if old else None


def compare(now_n, hist, now, daily=None):
    """받은 수와 저장소 숫자를 앞 기록과 견준다. daily 는 날마다 도는 워크플로 이름(주·달마다 도는 것은 하루 그대로인 것이 당연하다)."""
    need = []
    day, week = day_back(hist, now, 1), day_back(hist, now, 7)
    last = hist[-1] if hist else None
    for k, v in now_n["받음"].items():
        b = (last or {}).get("받음", {}).get(k)
        if b and v["받음"] < b["받음"] * (1 - DROP):
            need.append(f"{k}: 받은 수가 {b['받음']:,} → {v['받음']:,} 로 줆")
        d = (day or {}).get("받음", {}).get(k)
        if d and (daily is None or k in daily) and v["받음"] == d["받음"] and v["받음"] < v["전체"] and v["전체"] - v["받음"] > v["전체"] * 0.01:
            need.append(f"{k}: 남은 것이 있는데 하루 동안 그대로({v['받음']:,}/{v['전체']:,})")
    for k, name in (("줄", "시군구 한 표 줄 수"), ("비율", "시군구 한 표에서 코드 붙은 비율")):
        a, b = now_n["한 표"].get(k), (last or {}).get("한 표", {}).get(k)
        if a and b and a < b * (1 - DROP):
            need.append(f"{name}: {b:,} → {a:,} 로 줆")
    if now_n["크기"] > BIG_KB:
        need.append(f"저장소 크기 {now_n['크기']:,}KB — {BIG_KB:,}KB 넘음")
    grow = {"하루": now_n["크기"] - day["크기"] if day else None, "이레": now_n["크기"] - week["크기"] if week else None}
    return need, grow


def resting(need, rest, today):
    """쉬는 목록에 있고 다시 볼 날이 안 지난 줄을 뺀다."""
    keep, off = [], []
    for x in need:
        r = next((r for r in rest if r.get("이름") and x.startswith(r["이름"] + ":") and r.get("든 글", "") in x and r.get("다시 볼 날", "") > today), None)
        (off if r else keep).append(x + (f" — 쉬는 중({r['까닭']}, {r['다시 볼 날']}까지)" if r else ""))
    return keep, off


def numbers(root, size):
    got = {}
    for r in (jload(os.path.join(root, "docs", "progress.json"), {}) or {}).get("워크플로", []):
        a, b = r.get("받음"), r.get("전체")
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b:
            got[r["워크플로"]] = {"받음": a, "전체": b}
    m = jload(os.path.join(root, "data", "unified", "meta.json"), {}) or {}
    n, c = m.get("줄") or 0, m.get("코드 붙은 줄") or 0
    return {"받음": got, "한 표": {"줄": n, "코드 붙은 줄": c, "비율": round(100 * c / n, 1) if n else 0, "만든 날": m.get("수집일", "")}, "크기": size}


def build(root=ROOT, get=api, now=None, old=None, log=print):
    now = now or dt.datetime.now(UTC)
    old = old or {}
    wfs = workflows(os.path.join(root, ".github", "workflows"))
    states = {os.path.basename(w["path"]): w["state"] for w in get("/actions/workflows?per_page=100")["workflows"]}
    size = get("")["size"]
    rows, need, miss, blind = [], [], [], []
    daily = {k for k, w in wfs.items() if any(c.split()[2:] == ["*"] * 3 for c in w["cron"])}

    def pushed_out(r):
        try:
            jobs = get(f"/actions/runs/{r['id']}/jobs?per_page=5")["jobs"]
        except Exception:  # noqa: BLE001  모르면 진짜 취소로 본다
            return False
        return not any(j.get("steps") for j in jobs)
    for name, w in wfs.items():
        try:
            runs = get(f"/actions/workflows/{w['파일']}/runs?per_page=15&branch=main")["workflow_runs"]
        except Exception as e:  # noqa: BLE001  한 워크플로를 못 읽어도 나머지는 적는다
            miss.append(name)
            log(f"못 읽음 {name}: {type(e).__name__}")
            continue
        row, bad = judge(runs, w["cron"], now, (lambda r: True) if w["끊김"] else pushed_out)
        if name in daily and row["마지막 결과"] == "성공":
            u = unreached(runs, get)
            if u is None:
                blind.append(name)
            elif u["번"]:
                row["성공인데 안 닿음"] = u
                if u["번"] >= 2:
                    bad.append(f"성공으로 끝났지만 {u['번']}번 이어서 원천에 안 닿음({u['글'][:60]})")
        rows.append({"워크플로": name, **row})
        need += [f"{name}: {x}" for x in bad]
    if rows and len(miss) > len(rows):
        raise OSError(f"워크플로 {len(miss)}개를 못 읽음")
    off = sorted(f[:-4] for f, s in states.items() if s.startswith("disabled") and f.endswith(".yml"))
    need += [f"{x}: 워크플로가 꺼져 있음" for x in off]
    n = numbers(root, size)
    hist = [h for h in old.get("기록", []) if h["때"] > (now - dt.timedelta(days=9)).timestamp()]
    more, grow = compare(n, hist, now, daily)
    keep, rest = resting(need + more, (jload(os.path.join(root, "catalog", "health_rest.json"), {}) or {}).get("쉬는 중", []), now.astimezone(KST).date().isoformat())
    return {"설명": "수집 건강 점검. '판단 필요'만 보면 된다. 만드는 법과 칸 뜻은 collectors/health.py", "갱신": kst(now), "판단 필요": keep or ["없음"], "쉬는 중": rest,
            "못 읽은 워크플로": miss, "경고를 못 읽은 워크플로": blind, "저장소": {"크기KB": size, "하루 동안 는 양": grow["하루"], "이레 동안 는 양": grow["이레"], "시군구 한 표": n["한 표"], "꺼진 워크플로": off},
            "워크플로": rows, "기록": hist + [{"때": round(now.timestamp()), **n}]}


def main(root=ROOT, get=api, now=None, log=print):
    out = os.path.join(root, "docs", "health.json")
    now = now or dt.datetime.now(UTC)
    old = jload(out, {}) or {}
    if old.get("기록") and now.timestamp() - old["기록"][-1]["때"] < EVERY * 3600:
        log("건강 점검: 여섯 시간이 안 지나 그대로 둠")
        return False
    try:
        h = build(root, get, now, old, log)
    except Exception as e:  # noqa: BLE001  못 닿으면 앞 판을 지킨다(진행률 반영은 계속)
        log(f"::warning::건강 점검을 못 만듦(앞 판 그대로): {type(e).__name__} {str(e)[:120]}")
        return False
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(h, f, ensure_ascii=False, indent=1)
    os.replace(tmp, out)
    log("건강 점검 판단 필요: " + " / ".join(h["판단 필요"]))
    return True


if __name__ == "__main__":
    main()
