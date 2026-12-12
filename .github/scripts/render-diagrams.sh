#!/usr/bin/env bash
# docs/의 D2 원본(.d2)을 같은 이름의 SVG로 다시 만듭니다. `_`로 시작하는 조각은 건너뜁니다.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
expected="v0.11.0"
actual="$(d2 --version 2>/dev/null || true)"
if [ "${actual}" != "${expected}" ]; then
  echo "D2 ${expected}이 필요합니다(현재: ${actual:-없음}). D2는 사람이 설치합니다. 에이전트는 설치하지 않고 그림 확인을 미실행으로 보고합니다. 공식 릴리스: https://github.com/d2lang/d2/releases/tag/${expected} (docs/architecture/service-flow/README.md에 'D2 설치' 절이 있으면 그 절도 참고하세요)." >&2
  exit 2
fi
# D2_LAYOUT, D2_THEME 같은 환경 변수는 원본의 d2-config보다 앞섭니다. 같은 원본이 늘 같은 SVG가 되도록 모두 지웁니다.
for name in $(compgen -e); do
  case "${name}" in D2_*) unset "${name}" ;; esac
done
git -c core.quotePath=false ls-files -z --cached --others --exclude-standard -- 'docs/*.d2' ':(exclude,glob)docs/**/_*.d2' |
  while IFS= read -r -d '' src; do
    [ -f "${src}" ] || continue
    d2 "${src}" "${src%.d2}.svg"
  done
