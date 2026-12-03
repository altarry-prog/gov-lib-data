#!/usr/bin/env bash
# 프리즘 최종보고서를 받아 비공개 저장소 culture-research 에 올린다.
# 본문(index.csv, text/)은 저장소에, 원문 파일은 Release(reports-날짜) 첨부로. 필요: GH_TOKEN(=DATA_REPOS_TOKEN), MAX
set -euo pipefail
MAX="${MAX:-300}"
REPO="altarry-prog/culture-research"
[ -n "${GH_TOKEN:-}" ] || { echo "::warning::DATA_REPOS_TOKEN 없음 — 보고서 원문 단계 건너뜀"; exit 0; }
rm -rf cr out
git clone -q --depth 1 "https://x-access-token:${GH_TOKEN}@github.com/${REPO}.git" cr
kb=$(gh api "repos/${REPO}" --jq .size)
echo "culture-research 크기 ${kb}KB"
[ "$kb" -lt 4000000 ] || { echo "::error::culture-research 4GB 넘음"; exit 1; }
python3 -u collectors/prism.py reports --out out --have cr/index.csv --max "$MAX"
python3 - <<'PY'
import csv, os
new = list(csv.DictReader(open("out/new_index.csv", encoding="utf-8-sig")))
old = list(csv.DictReader(open("cr/index.csv", encoding="utf-8-sig"))) if os.path.exists("cr/index.csv") else []
tag = os.environ.get("TAG", "")
for r in new: r["릴리스"] = tag
f = (list(old[0].keys()) if old else list(new[0].keys()) if new else ["파일키"])
if "릴리스" not in f: f.append("릴리스")
with open("cr/index.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=f, extrasaction="ignore"); w.writeheader(); w.writerows(old + new)
print("index", len(old), "+", len(new))
import json
tot = int((json.load(open("data/research/prism.meta.json", encoding="utf-8")) or {}).get("최종보고서 파일") or 0)
have = len(old) + len(new)
json.dump({"받은 보고서": have, "전체 보고서": tot, "남은 보고서": max(0, tot - have), "이번에 받음": len(new), "릴리스": tag},
          open("data/research/reports_progress.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
PY
n=$(ls out/files | wc -l)
[ "$n" -gt 0 ] || { echo "새 보고서 없음"; exit 0; }
mkdir -p cr/text && cp -n out/text/*.md cr/text/ 2>/dev/null || true
gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 || gh release create "$TAG" -R "$REPO" --title "$TAG 정책연구 보고서 원문" --notes "프리즘 최종보고서 ${n}건. 목록은 index.csv(릴리스 칸)." 
gh release upload "$TAG" out/files/* -R "$REPO" --clobber
cd cr
git config user.name "gov-lib-data bot"; git config user.email "actions@users.noreply.github.com"
git add index.csv text
git diff --cached --quiet || { git commit -qm "reports: ${TAG} 보고서 ${n}건(원문은 Release ${TAG})"; git push -q; }
