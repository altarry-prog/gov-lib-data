#!/usr/bin/env bash
# 문화 파일데이터 속 문서의 글을 뽑아 비공개 culture-research 의 file_text/ 에 올리고, 공개 쪽에는 셈(data/file_docs/meta.json)만 남긴다.
# 필요: GH_TOKEN(=DATA_REPOS_TOKEN). MINUTES(글 뽑기에 쓸 분), ONLY(자료 번호, 쉼표로. 비우면 새 것·바뀐 것 모두)
# - 두 저장소는 필요한 폴더만 받는다(culture-research 본문은 2GB 넘음). culture-files 는 meta.json 만
# - 올리지 못했으면 공개 쪽 meta 도 고치지 않고 실패로 끝낸다(없는 것을 있다고 적지 않게)
set -euo pipefail
MINUTES="${MINUTES:-35}"
ONLY="${ONLY:-}"
FILES_REPO="${FILES_REPO:-altarry-prog/culture-files}"
REPO="${REPO:-altarry-prog/culture-research}"
META="${META:-data/file_docs/meta.json}"
[ -n "${GH_TOKEN:-}" ] || { echo "::warning::DATA_REPOS_TOKEN 없음 — 문서 글 뽑기 건너뜀"; exit 0; }
BASE="${GIT_BASE:-https://x-access-token:${GH_TOKEN}@github.com}"
[[ "$ONLY" =~ ^[0-9,\ ]*$ ]] || { echo "::error::ONLY 는 자료 번호와 쉼표만"; exit 1; }

kb=$(gh api "repos/${REPO}" --jq .size)
echo "culture-research 크기 ${kb}KB"
[ "$kb" -lt 4000000 ] || { echo "::error::culture-research 4GB 넘음"; exit 1; }

W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
get() {   # 저장소, 받을 자리, sparse-checkout 에 줄 말들 (세 번까지)
  local repo=$1 to=$2 i; shift 2
  for i in 1 2 3; do
    rm -rf "$to"
    git clone -q --depth 1 --filter=blob:none --no-checkout "${BASE}/${repo}.git" "$to" && git -C "$to" sparse-checkout set "$@" && git -C "$to" checkout -q && return 0
    sleep $((i * ${WAIT:-10}))
  done
  echo "::error::${repo} 를 받지 못함"; return 1
}
get "$FILES_REPO" "$W/files" --no-cone '/data/*/meta.json'
get "$REPO" "$W/research" --cone file_text

python3 -u collectors/file_docs.py --files "$W/files/data" --out "$W/research/file_text" --meta "$W/meta.json" --minutes "$MINUTES" --only "$ONLY"

cd "$W/research"
git config user.name "gov-lib-data bot"; git config user.email "actions@users.noreply.github.com"
git add file_text
if ! git diff --cached --quiet; then
  git commit -qm "file-docs: $(date +%F) 문화 파일데이터 속 문서의 글"
  ok=0
  for i in 1 2 3 4 5; do
    git push -q && { ok=1; break; }
    sleep $((i * ${WAIT:-10})); git pull --rebase -q || true
  done
  [ "$ok" = 1 ] || { echo "::error::culture-research 에 올리지 못함 — 공개 쪽 셈도 고치지 않음"; exit 1; }
else
  echo "바뀐 글 없음"
fi
cd - >/dev/null
mkdir -p "$(dirname "$META")"
cp "$W/meta.json" "$META"
