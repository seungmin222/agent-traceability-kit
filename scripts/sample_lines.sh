#!/usr/bin/env bash
# 기준 4b용: 커밋(보통 squash 머지 커밋) 하나가 추가한 코드 줄 중 N곳을 고정 시드로 뽑는다.
# 사용: scripts/sample_lines.sh <커밋> [개수=5] [시드=traceability] [포함 정규식] [제외 정규식=테스트 코드]
set -euo pipefail
commit="$1"; n="${2:-5}"; seed="${3:-traceability}"; filter="${4:-\.(java|js|jsx|ts|tsx|py|sql)$}"; exclude="${5:-(^|/)(test|tests|__tests__)/|\.test\.|Test\.java$}"
git diff --unified=0 "${commit}^" "$commit" | awk -v filter="$filter" -v exclude="$exclude" '
  /^\+\+\+ / { if ($0 ~ /^\+\+\+ b\//) { file = substr($0, 7); keep = (file ~ filter) && !(file ~ exclude) } else keep = 0; next }
  /^@@/ { split($3, a, ","); line = substr(a[1], 2) + 0; next }
  /^\+/ && keep { text = substr($0, 2); gsub(/^[ \t]+/, "", text);
                  if (length(text) > 3 && text !~ /^(import|package|\}|\)|\/\/|\/\*|\*|@|#)/) print file ":" line; line++ ; next }
' | shuf -n "$n" --random-source=<(openssl enc -aes-256-ctr -pass pass:"$seed" -nosalt </dev/zero 2>/dev/null)
