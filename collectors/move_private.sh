#!/usr/bin/env bash
# 이용조건이 애매한 자료 → 비공개 culture-research Release 'from-public'(폴더마다 tar.gz, 덮어쓰기). 올리기 성공한 폴더만 공개 쪽에서 뺀다.
# 한 폴더 실패로 멈추지 않는다(그 폴더는 공개 쪽에 남고 다음 실행에 다시). GH_TOKEN=DATA_REPOS_TOKEN 이 필요하다.
# restore <폴더…> : 옮겨 둔 폴더를 Release 에서 받아 되돌린다(이어받기·계산에 앞선 자료가 필요한 워크플로가 처음에 부름).
set -u
REPO=altarry-prog/culture-research
TAG=from-public
if [ -z "${GH_TOKEN:-}" ]; then echo "::warning::GH_TOKEN 없음 — 옮기지 않음"; exit 0; fi
if [ "${1:-}" = "restore" ]; then
  shift; mkdir -p /tmp/pr; n=0
  for d in "$@"; do
    name=$(echo "$d" | tr '/' '_').tar.gz
    grep -q '비공개로 옮김' "$d/meta.json" 2>/dev/null || continue   # 아직 안 옮긴 폴더는 그대로
    for i in 1 2 3; do gh release download "$TAG" -R "$REPO" -p "$name" -D /tmp/pr --clobber >/dev/null 2>&1 && break; sleep $((i*10)); done
    [ -f "/tmp/pr/$name" ] && tar xzf "/tmp/pr/$name" && n=$((n+1)) || echo "::warning::$d 되돌리기 실패"
    rm -f "/tmp/pr/$name"
  done
  echo "비공개에서 되돌림 $n"; exit 0
fi
gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 || gh release create "$TAG" -R "$REPO" --title "공개 저장소에서 옮긴 자료" --notes "gov-lib-data 에서 이용조건이 애매해 비공개로 옮긴 자료(폴더마다 tar.gz). catalog/private_move.json 참고." >/dev/null || { echo "::warning::Release 만들기 실패"; exit 0; }
mkdir -p /tmp/pm
# 12-08: 앞서 옮긴 묶음이 있는데 공개 쪽에 남은 일부만으로 덮어쓰면 나머지를 잃는다 → 있던 묶음을 받아 그 위에 겹쳐 다시 묶는다. 목록·묶음을 못 받으면 옮기지 않는다.
ASSETS=""; got=0
for i in 1 2 3; do ASSETS=$(gh release view "$TAG" -R "$REPO" --json assets --jq '.assets[].name' 2>/dev/null) && { got=1; break; }; sleep $((i*10)); done
[ $got = 1 ] || { echo "::warning::Release 목록을 못 봐 옮기지 않음"; exit 0; }
n=0; f=0
ONLY="$*"   # 폴더를 주면 그 폴더만(kcisa-big 갈래마다)
for d in $(python3 collectors/private_move.py list ${ONLY:+--big}); do   # 폴더를 이름으로 줄 때만 용량 자료(kosis 등)도
  if [ -n "$ONLY" ] && ! echo " $ONLY " | grep -q " $d "; then continue; fi
  name=$(echo "$d" | tr '/' '_').tar.gz
  W=$(mktemp -d)
  if printf '%s\n' "$ASSETS" | grep -Fxq "$name"; then
    ok=0
    for i in 1 2 3; do gh release download "$TAG" -R "$REPO" -p "$name" -D "$W" --clobber >/dev/null 2>&1 && tar xzf "$W/$name" -C "$W" && { ok=1; break; }; sleep $((i*10)); done
    if [ $ok = 0 ]; then echo "::warning::$d 앞선 묶음을 못 받아 옮기지 않음(공개 쪽에 남김)"; rm -rf "$W"; f=$((f+1)); continue; fi
    rm -f "$W/$name"
  fi
  mkdir -p "$W/$d" && cp -a "$d/." "$W/$d/" && rm -f "$W/$d/meta.json" && tar czf "/tmp/pm/$name" -C "$W" "$d" || { rm -rf "$W"; f=$((f+1)); continue; }
  rm -rf "$W"
  ok=0
  for i in 1 2 3; do gh release upload "$TAG" "/tmp/pm/$name" --clobber -R "$REPO" >/dev/null 2>&1 && { ok=1; break; }; sleep $((i*10)); done
  rm -f "/tmp/pm/$name"
  if [ $ok = 1 ]; then python3 collectors/private_move.py prune "$d" >/dev/null && n=$((n+1)); else f=$((f+1)); echo "::warning::$d 올리기 실패(공개 쪽에 남김)"; fi
done
echo "비공개로 옮김 $n, 실패 $f"
