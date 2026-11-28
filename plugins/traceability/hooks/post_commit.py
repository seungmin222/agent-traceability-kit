#!/usr/bin/env python3
"""PostToolUse 훅: 에이전트가 `git commit`을 실행한 직후 그 커밋을 검사한다.

실패하면 종료 코드 2와 stderr로 에이전트에게 알린다. 에이전트는 커밋을
고치거나(`git commit --amend`), 사용자에게 이유를 말해야 한다.
"""
import json
import os
import re
import subprocess
import sys

data = json.load(sys.stdin)
command = (data.get("tool_input") or {}).get("command", "")
if not re.search(r"\bgit\s+(-C\s+\S+\s+)?commit\b", command):
    sys.exit(0)

cwd = data.get("cwd") or os.getcwd()
script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "tracecheck.py")
proc = subprocess.run(
    [sys.executable, script, "check-commit", "HEAD"], cwd=cwd, capture_output=True, text=True
)
if proc.returncode == 0:
    sys.exit(0)
print(
    "추적성 검사 실패 (방금 만든 커밋):\n"
    + proc.stderr.strip()
    + "\n규칙은 traceability:decision-records 스킬을 따른다. 커밋 메시지를 고치려면 "
    "`git commit --amend`, push한 커밋이면 고치지 말고 사용자에게 알린다.",
    file=sys.stderr,
)
sys.exit(2)
