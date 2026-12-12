#!/usr/bin/env bash
# 프리즘 최종보고서를 받아 비공개 저장소 culture-research 에 올린다.
# 본문(index.csv, text/)은 저장소에, 원문 파일은 Release(reports-날짜) 첨부로. 필요: GH_TOKEN(=DATA_REPOS_TOKEN), MAX
# 2026-12-04: Release 하나에 첨부 1000개 한도 → 하루에 여러 번 돌면 reports-날짜 가 차서 422 로 실행 전체가 실패하고
#   받은 보고서를 다 잃었다(12-03 두 번, 108건씩). 자리가 남은 릴리스(reports-날짜, -2, -3 …)를 고르고,
#   파일마다 다시 시도해 올리며, 끝내 못 올린 파일은 목록에서 빼(다음 실행에서 다시 받음) 끝까지 간다.
set -euo pipefail
MAX="${MAX:-600}"
MINUTES="${MINUTES:-100}"   # 원문 받기에 쓸 시간(분). 올리기·반영 시간을 남긴다
REPO="${REPO:-altarry-prog/culture-research}"
LIMIT="${RELEASE_LIMIT:-990}"
BASE_TAG="${TAG:-reports-$(date +%F)}"
[ -n "${GH_TOKEN:-}" ] || { echo "::warning::DATA_REPOS_TOKEN 없음 — 보고서 원문 단계 건너뜀"; exit 0; }
rm -rf cr out
git clone -q --depth 1 "https://x-access-token:${GH_TOKEN}@github.com/${REPO}.git" cr
kb=$(gh api "repos/${REPO}" --jq .size)
echo "culture-research 크기 ${kb}KB"
[ "$kb" -lt 4000000 ] || { echo "::error::culture-research 4GB 넘음"; exit 1; }
python3 -u collectors/prism.py reports --out out --have cr/index.csv --max "$MAX" --minutes "$MINUTES"
mkdir -p out/files
n=$(ls out/files | wc -l)

# 자리가 남은 릴리스 고르기
TAG="$BASE_TAG"
if [ "$n" -gt 0 ]; then
  i=1
  while :; do
    # 없는 릴리스면 gh 가 404 본문(JSON)을 표준출력에 찍고 실패한다 → 숫자가 아니면 모두 "없음"으로 본다
    #   (12-04: 본문이 c 에 섞여 계산 오류 → 릴리스를 안 만들고 105건 올리기가 모두 실패, 시간 한도로 실행 취소)
    c=$(gh api "repos/${REPO}/releases/tags/${TAG}" --jq '.assets|length' 2>/dev/null) || c=none
    case "$c" in ''|*[!0-9]*) c=none ;; esac
    if [ "$c" = none ]; then
      gh release create "$TAG" -R "$REPO" --title "$TAG 정책연구 보고서 원문" --notes "프리즘 최종보고서. 목록은 index.csv(릴리스 칸)." >/dev/null
      echo "새 릴리스 $TAG"; break
    fi
    if [ $((c + n)) -le "$LIMIT" ]; then echo "릴리스 $TAG (첨부 $c + $n)"; break; fi
    i=$((i + 1)); TAG="${BASE_TAG}-${i}"
    [ "$i" -le 50 ] || { echo "::error::빈 릴리스를 못 찾음"; exit 1; }
  done
fi

# 파일마다 올리기(3번 시도, 못 올린 것은 건너뛰고 기록).
# 연달아 STOP_AFTER(기본 5)건 실패하면 릴리스·토큰 문제로 보고 나머지는 시도하지 않고 실패로 적는다
# (한 건에 1분 반씩 기다리다 실행 시간 한도에 걸려 받은 것까지 모두 잃지 않게).
: > out/upload_failed.txt
streak=0
for f in out/files/*; do
  [ -e "$f" ] || continue
  if [ "$streak" -ge "${STOP_AFTER:-5}" ]; then basename "$f" >> out/upload_failed.txt; continue; fi
  ok=0
  for t in 1 2 3; do
    if gh release upload "$TAG" "$f" -R "$REPO" --clobber >/dev/null; then ok=1; break; fi
    sleep $((t * ${UPLOAD_WAIT:-15}))
  done
  if [ "$ok" = 1 ]; then streak=0; else
    streak=$((streak + 1)); echo "::warning::올리기 실패(다음 실행에서 다시) $(basename "$f")"; basename "$f" >> out/upload_failed.txt
    [ "$streak" -lt "${STOP_AFTER:-5}" ] || echo "::error::연달아 ${streak}건 올리기 실패 — 남은 파일은 다음 실행으로 미룸(릴리스 ${TAG})"
  fi
done

TAG="$TAG" python3 - <<'PY'
import csv, os, json
new = list(csv.DictReader(open("out/new_index.csv", encoding="utf-8-sig"))) if os.path.exists("out/new_index.csv") else []
failed = set(open("out/upload_failed.txt", encoding="utf-8").read().split("\n")) - {""}
new = [r for r in new if r.get("원문 파일", "") not in failed]
old = list(csv.DictReader(open("cr/index.csv", encoding="utf-8-sig"))) if os.path.exists("cr/index.csv") else []
tag = os.environ.get("TAG", "")
for r in new: r["릴리스"] = tag
f = (list(old[0].keys()) if old else list(new[0].keys()) if new else ["파일키"])
if "릴리스" not in f: f.append("릴리스")
with open("cr/index.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=f, extrasaction="ignore"); w.writeheader(); w.writerows(old + new)
print("index", len(old), "+", len(new), "올리기 실패", len(failed))
# 12-12: prism_files.csv 에 같은 파일키가 186줄 겹쳐 있어 '남은 보고서 71'이 줄지 않았다 → 파일키 기준으로 센다
fp = "data/research/prism_files.csv"
if os.path.exists(fp):
    tot = len({f"{r['과제번호']}_{r['fileSn']}" for r in csv.DictReader(open(fp, encoding="utf-8-sig"))})
else:
    tot = int((json.load(open("data/research/prism.meta.json", encoding="utf-8")) or {}).get("최종보고서 파일") or 0)
have = len({r.get("파일키") or i for i, r in enumerate(old + new)})
sk = "data/research/prism_report_skip.json"   # 받을 수 없는 원문(401·파일 아님·95MB 넘음)은 남은 것으로 세지 않음(이어 달리기가 끝나도록)
gone = len(json.load(open(sk, encoding="utf-8"))) if os.path.exists(sk) else 0
json.dump({"받은 보고서": have, "전체 보고서": tot, "받을 수 없음": gone, "남은 보고서": max(0, tot - have - gone), "이번에 받음": len(new), "올리기 실패": len(failed), "릴리스": tag},
          open("data/research/reports_progress.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
PY
[ "$n" -gt 0 ] || { echo "새 보고서 없음"; exit 0; }
mkdir -p cr/text
for t in out/text/*.md; do
  [ -e "$t" ] || continue
  grep -qxF "$(basename "${t%.md}")" <(sed 's/\.[^.]*$//' out/upload_failed.txt) && continue
  cp -n "$t" cr/text/ 2>/dev/null || true
done
cd cr
git config user.name "gov-lib-data bot"; git config user.email "actions@users.noreply.github.com"
git add index.csv text
git diff --cached --quiet || { git commit -qm "reports: ${TAG} 보고서 ${n}건(원문은 Release ${TAG})"; for i in 1 2 3; do git push -q && break; git pull --rebase -q; done; }
