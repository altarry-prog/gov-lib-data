#!/usr/bin/env bash
# 분야 저장소(culture-standard, culture-files)를 옆 폴더(../이름)에 얕게 받는다. 2026-12-25: 두 저장소를 비공개로 돌리기로 해서 열쇠로 받는다.
# 쓰는 법: GH_TOKEN=… bash collectors/get_repo.sh culture-standard [culture-files …]   (GH_TOKEN 이 없으면 공개 주소로 받아 본다)
# 세 번 해도 못 받으면 1 로 끝난다: 빈 채로 이어 가면 색인·근거 묶음에서 그 자료가 모두 빠진 판이 올라가기 때문이다. 앞 판을 그대로 두는 편이 낫다.
set -u
auth=""
[ -n "${GH_TOKEN:-}" ] && auth="x-access-token:${GH_TOKEN}@"
for name in "$@"; do
  got=0
  for i in 1 2 3; do
    rm -rf -- "../${name:?}"
    if GIT_TERMINAL_PROMPT=0 git clone -q --depth 1 "https://${auth}github.com/altarry-prog/${name}.git" "../${name}"; then got=1; break; fi
    [ "$i" = 3 ] || sleep $((i * ${WAIT:-15}))
  done
  [ "$got" = 1 ] || { echo "::error::${name} 을 받지 못함 — 여기서 멈추고 앞 판을 그대로 둠"; exit 1; }
  echo "${name} 받음"
done
