#!/usr/bin/env bash
# 이용조건이 애매한 자료 → 비공개 culture-research Release 'from-public'(폴더마다 tar.gz, 덮어쓰기). 올리기 성공한 폴더만 공개 쪽에서 뺀다.
# 한 폴더 실패로 멈추지 않는다(그 폴더는 공개 쪽에 남고 다음 실행에 다시). GH_TOKEN=DATA_REPOS_TOKEN 이 필요하다.
set -u
REPO=altarry-prog/culture-research
TAG=from-public
if [ -z "${GH_TOKEN:-}" ]; then echo "::warning::GH_TOKEN 없음 — 옮기지 않음"; exit 0; fi
gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 || gh release create "$TAG" -R "$REPO" --title "공개 저장소에서 옮긴 자료" --notes "gov-lib-data 에서 이용조건이 애매해 비공개로 옮긴 자료(폴더마다 tar.gz). catalog/private_move.json 참고." >/dev/null || { echo "::warning::Release 만들기 실패"; exit 0; }
mkdir -p /tmp/pm
n=0; f=0
ONLY="$*"   # 폴더를 주면 그 폴더만(kcisa-big 갈래마다)
for d in $(python3 collectors/private_move.py list); do
  if [ -n "$ONLY" ] && ! echo " $ONLY " | grep -q " $d "; then continue; fi
  name=$(echo "$d" | tr '/' '_').tar.gz
  tar czf "/tmp/pm/$name" --exclude='meta.json' "$d" || { f=$((f+1)); continue; }
  ok=0
  for i in 1 2 3; do gh release upload "$TAG" "/tmp/pm/$name" --clobber -R "$REPO" >/dev/null 2>&1 && { ok=1; break; }; sleep $((i*10)); done
  rm -f "/tmp/pm/$name"
  if [ $ok = 1 ]; then python3 collectors/private_move.py prune "$d" >/dev/null && n=$((n+1)); else f=$((f+1)); echo "::warning::$d 올리기 실패(공개 쪽에 남김)"; fi
done
echo "비공개로 옮김 $n, 실패 $f"
