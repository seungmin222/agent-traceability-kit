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
# `git commit`, `git -C dir commit`, `git -c k=v commit`, `git --no-pager commit` 등 전역 옵션을 앞에 둔 형태도 잡는다.
m = re.search(r"\bgit((?:\s+(?:-[Cc]\s+\S+|--[\w-]+(?:=\S+)?))*)\s+commit\b", command)
if not m:
    sys.exit(0)

cwd = data.get("cwd") or os.getcwd()
for d in re.findall(r"-C\s+(\S+)", m.group(1)):
    cwd = os.path.join(cwd, d.strip("'\""))
bindir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")

# 키트를 쓰는 저장소에서만 검사한다. 플러그인을 user 범위로 설치하면 모든 저장소의 커밋에
# 훅이 돌기 때문에, git 저장소가 아니거나 `.traceability.json`도 결정 기록 파일도 없으면 넘어간다.
top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True)
if top.returncode != 0:
    sys.exit(0)
root = top.stdout.strip()
sys.path.insert(0, bindir)
import tracecheck  # noqa: E402

if not os.path.exists(os.path.join(root, tracecheck.CONFIG_FILE)):
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.splitlines()
    pat = tracecheck.glob_to_regex(tracecheck.DEFAULTS["notes_glob"])
    if not any(pat.match(f) for f in files):
        sys.exit(0)

proc = subprocess.run(
    [sys.executable, os.path.join(bindir, "tracecheck.py"), "check-commit", "HEAD"], cwd=root, capture_output=True, text=True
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
