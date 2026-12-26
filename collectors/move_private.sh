#!/usr/bin/env bash
# 이용조건이 애매한 자료 → 비공개 culture-research Release 'from-public'(폴더마다 tar.gz, 덮어쓰기). 올리기 성공한 폴더만 공개 쪽에서 뺀다.
# 한 폴더 실패로 멈추지 않는다(그 폴더는 공개 쪽에 남고 다음 실행에 다시). GH_TOKEN=DATA_REPOS_TOKEN 이 필요하다.
# 2026-12-26: 이미 비공개로 옮긴 폴더(meta.json 에 '비공개로 옮김')는 되돌려 쓴 뒤 올리기에 실패하면 공개 쪽에 남기지 않고 마지막 커밋 모습으로 되돌린다.
#   남기면 뒤이은 'git add -A data' 가 비공개 원표를 공개 저장소에 올린다. 상태 파일도 함께 되돌아가므로 그날 새로 받은 것은 다음 실행이 다시 받는다.
# restore <폴더…> : 옮겨 둔 폴더를 Release 에서 받아 되돌린다(이어받기·계산에 앞선 자료가 필요한 워크플로가 처음에 부름).
set -u
REPO=altarry-prog/culture-research
TAG=from-public
LIMIT=${LIMIT:-2147483648}   # Release 파일 하나 한도 2GiB. 이보다 크면 올리지 않는다(--clobber 는 앞 묶음을 먼저 지우므로 올리기가 거절되면 둘 다 잃는다)
fetch() {   # fetch <묶음 이름> <둘 곳> <풀 곳>
  local i
  for i in 1 2 3; do gh release download "$TAG" -R "$REPO" -p "$1" -D "$2" --clobber >/dev/null 2>&1 && tar xzf "$2/$1" -C "$3" && { rm -f "$2/$1"; return 0; }; sleep $((i*10)); done
  rm -f "$2/$1"; return 1
}
put() {   # put <묶음 파일>
  local i s; s=$(stat -c %s "$1")
  if [ "$s" -ge "$LIMIT" ]; then echo "::warning::$(basename "$1") ${s}바이트 — 파일 하나 한도를 넘어 올리지 않음(catalog/private_move.json '나눠 묶을 자료'에 넣기)"; return 1; fi
  for i in 1 2 3; do gh release upload "$TAG" "$1" --clobber -R "$REPO" >/dev/null 2>&1 && return 0; sleep $((i*10)); done
  return 1
}
names() { gh release view "$TAG" -R "$REPO" --json assets --jq '.assets[].name' 2>/dev/null; }
moved_before() { git show "HEAD:$1/meta.json" 2>/dev/null | grep -q '비공개로 옮김'; }   # 커밋된 meta 로 본다(수집기가 새로 쓴 meta 에는 표시가 없을 수 있다)
hold() {   # hold <폴더> : 옮기지 못한 폴더. 앞서 비공개로 옮긴 폴더면 마지막 커밋 모습으로, 아직 안 옮긴 폴더면 그대로(전처럼 다음 실행에 다시)
  if moved_before "$1"; then git reset -q -- "$1"; git checkout -q -- "$1" && git clean -fdxq -- "$1" && echo "::warning::$1 옮기지 못해 앞선 모습으로 되돌림(비공개 원표를 공개 쪽에 남기지 않음, 다음 실행에 다시)"
  else echo "::warning::$1 옮기지 못함(공개 쪽에 남김, 다음 실행에 다시)"; fi
}
hold_all() { for d in $(python3 collectors/private_move.py list ${1:+--big}); do [ -z "$1" ] || echo " $1 " | grep -q " $d " || continue; hold "$d"; done; }
if [ -z "${GH_TOKEN:-}" ]; then echo "::warning::GH_TOKEN 없음 — 옮기지 않음"; [ "${1:-}" = "restore" ] || hold_all "$*"; exit 0; fi
if [ "${1:-}" = "restore" ]; then
  shift; mkdir -p /tmp/pr; n=0
  for d in "$@"; do
    name=$(echo "$d" | tr '/' '_').tar.gz
    grep -q '비공개로 옮김' "$d/meta.json" 2>/dev/null || continue   # 아직 안 옮긴 폴더는 그대로
    for i in 1 2 3; do gh release download "$TAG" -R "$REPO" -p "$name" -D /tmp/pr --clobber >/dev/null 2>&1 && break; sleep $((i*10)); done
    [ -f "/tmp/pr/$name" ] && tar xzf "/tmp/pr/$name" && n=$((n+1)) || echo "::warning::$d 되돌리기 실패"
    rm -f "/tmp/pr/$name"
    P=$(python3 collectors/private_move.py parts "$d")
    if [ -n "$P" ]; then   # 원본 조각(나눠 묶는 자료). 아직 없는 조각은 건너뛴다
      HAVE=$(names || { sleep 10; names; }) || { HAVE=$P; }
      for q in $P; do printf '%s\n' "$HAVE" | grep -Fxq "$q" && { fetch "$q" /tmp/pr . || echo "::warning::$q 되돌리기 실패"; }; done
    fi
  done
  echo "비공개에서 되돌림 $n"; exit 0
fi
gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 || gh release create "$TAG" -R "$REPO" --title "공개 저장소에서 옮긴 자료" --notes "gov-lib-data 에서 이용조건이 애매해 비공개로 옮긴 자료(폴더마다 tar.gz). catalog/private_move.json 참고." >/dev/null || { echo "::warning::Release 만들기 실패"; hold_all "$*"; exit 0; }
mkdir -p /tmp/pm
# 12-08: 앞서 옮긴 묶음이 있는데 공개 쪽에 남은 일부만으로 덮어쓰면 나머지를 잃는다 → 있던 묶음을 받아 그 위에 겹쳐 다시 묶는다. 목록·묶음을 못 받으면 옮기지 않는다.
ASSETS=""; got=0
for i in 1 2 3; do ASSETS=$(names) && { got=1; break; }; sleep $((i*10)); done
[ $got = 1 ] || { echo "::warning::Release 목록을 못 봐 옮기지 않음"; hold_all "$*"; exit 0; }
n=0; f=0
ONLY="$*"   # 폴더를 주면 그 폴더만(kcisa-big 갈래마다)
for d in $(python3 collectors/private_move.py list ${ONLY:+--big}); do   # 폴더를 이름으로 줄 때만 용량 자료(kosis 등)도
  if [ -n "$ONLY" ] && ! echo " $ONLY " | grep -q " $d "; then continue; fi
  name=$(echo "$d" | tr '/' '_').tar.gz
  W=$(mktemp -d)
  PARTS=$(python3 collectors/private_move.py parts "$d")
  ok=1
  for q in $name $PARTS; do   # 앞선 묶음(나눠 묶는 자료는 원본 조각까지) 가운데 하나라도 못 받으면 옮기지 않는다
    printf '%s\n' "$ASSETS" | grep -Fxq "$q" || continue
    fetch "$q" "$W" "$W" || { ok=0; break; }
  done
  if [ $ok = 0 ]; then echo "::warning::$d 앞선 묶음을 못 받아 옮기지 않음"; hold "$d"; rm -rf "$W"; f=$((f+1)); continue; fi
  mkdir -p "$W/$d" && cp -a "$d/." "$W/$d/" && rm -f "$W/$d/meta.json" || { hold "$d"; rm -rf "$W"; f=$((f+1)); continue; }
  ok=1
  if [ -n "$PARTS" ]; then   # 원본 조각을 모두 올린 뒤에만 본 묶음을 바꾼다(가운데서 멈춰도 앞선 본 묶음에 원본이 남아 있게)
    L=$(mktemp -d)
    python3 collectors/private_move.py split "$d" "$W" "$L" > "$L/plan" || ok=0
    while [ $ok = 1 ] && read -r q list; do
      tar czf "/tmp/pm/$q" -C "$W" -T "$list" && put "/tmp/pm/$q" < /dev/null || ok=0
      rm -f "/tmp/pm/$q"
    done < "$L/plan"
    rm -rf "$L"
  else
    tar czf "/tmp/pm/$name" -C "$W" "$d" && put "/tmp/pm/$name" || ok=0
    rm -f "/tmp/pm/$name"
  fi
  rm -rf "$W"
  if [ $ok = 1 ]; then python3 collectors/private_move.py prune "$d" >/dev/null && n=$((n+1)); else f=$((f+1)); echo "::warning::$d 올리기 실패"; hold "$d"; fi
done
echo "비공개로 옮김 $n, 실패 $f"
