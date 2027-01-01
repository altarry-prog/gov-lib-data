#!/usr/bin/env bash
# 정보나루 월별 CSV 를 시도 하나 받아 비공개 lib-collection 의 Release(YYYY-MM)에 올린다.
# 필요: GH_TOKEN(=DATA_REPOS_TOKEN), REGION(시도 코드), MONTH(YYYY-MM), WORK(빈 작업 폴더). 다시 돌리면 앞서 받은 묶음에 이어 받는다.
set -euo pipefail
REPO="${REPO:-altarry-prog/lib-collection}"
D="${WORK:?작업 폴더 WORK 가 필요}"
MINUTES="${MINUTES:-310}"      # 경기 한 곳이 269분 걸렸다(2026-12-08). 넘으면 남은 도서관이 "시간 부족"으로 빠진다. 워크플로 timeout-minutes 보다 30분 넘게 짧게
STEM="${MONTH:?}_${REGION:?}"
[ -n "${GH_TOKEN:-}" ] || { echo "::error::DATA_REPOS_TOKEN 없음"; exit 1; }
# 몇 시간 받은 뒤에야 쓰기 권한이 없는 것을 알지 않게, 릴리스부터 만들어 본다
gh release view "$MONTH" -R "$REPO" >/dev/null 2>&1 \
  || gh release create "$MONTH" -R "$REPO" --title "$MONTH 정보나루 장서·대출" --notes "정보나루(data4library.kr) 월별 장서/대출데이터, 저작자표시. 파일 이름: 달_시도코드_번호.tar, 목록은 _list.csv" >/dev/null \
  || { echo "::error::lib-collection 에 릴리스를 못 만듦(토큰 권한 확인)"; exit 1; }
ASSETS=$(gh release view "$MONTH" -R "$REPO" --json assets --jq '.assets[].name')
for a in $(printf '%s\n' "$ASSETS" | grep -E "^${STEM}_[0-9]+\.tar$" || true); do
  ok=0
  for i in 1 2 3; do gh release download "$MONTH" -R "$REPO" -p "$a" -D "$D" --clobber && tar xf "$D/$a" -C "$D" && { ok=1; break; }; sleep $((i * 10)); done
  [ $ok = 1 ] || { echo "::error::앞서 받은 $a 를 못 받아 멈춤(덮어쓰지 않음)"; exit 1; }
done
python3 -u collectors/d4l_month.py --region "$REGION" --month "$MONTH" --dir "$D" --minutes "$MINUTES"
bad=0
for f in "$D/${STEM}"_*.tar "$D/${STEM}_list.csv"; do
  ok=0
  for i in 1 2 3; do gh release upload "$MONTH" "$f" -R "$REPO" --clobber >/dev/null && { ok=1; break; }; sleep $((i * ${UPLOAD_WAIT:-20})); done
  if [ $ok = 1 ]; then echo "올림 $(basename "$f")"; else bad=1; echo "::error::올리기 실패 $(basename "$f")"; fi
done
exit $bad
