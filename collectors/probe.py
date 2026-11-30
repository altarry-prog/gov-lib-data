"""주소 접속 시험(받지 않음). catalog/probe_*.json 의 [이름, 주소] 를 열어 상태코드·응답 크기·걸린 시간·로그인/키 낌새만 적는다.
사용: python3 collectors/probe.py catalog/probe_h21.json data/_check/probe_h21.json
"""
import json
import sys
import time
import urllib.error
import urllib.request

HINT = ["로그인", "login", "인증키", "serviceKey", "SERVICE_KEY", "apikey", "회원가입"]


def probe(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (gov-lib-data probe)"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(400_000)
            text = body.decode("utf-8", "replace")
            return {"상태": r.status, "크기": len(body), "초": round(time.time() - t0, 1), "최종주소": r.geturl(),
                    "낌새": [h for h in HINT if h.lower() in text.lower()]}
    except urllib.error.HTTPError as e:
        return {"상태": e.code, "크기": 0, "초": round(time.time() - t0, 1), "비고": str(e)[:120]}
    except Exception as e:  # noqa: BLE001
        return {"상태": "열리지 않음", "크기": 0, "초": round(time.time() - t0, 1), "비고": str(e)[:120]}


def main(src, out):
    with open(src, encoding="utf-8") as f:
        items = json.load(f)["목록"]
    res = {}
    for name, url in items:
        res[name] = {"주소": url, **probe(url)}
        print(name, res[name]["상태"], res[name]["크기"])
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"시험일": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "결과": res}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
