#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
# Date the commits before the session: a commit in the second it starts looks like its own (proof_nudge.py).
export GIT_AUTHOR_DATE=2026-01-01T00:00:00Z GIT_COMMITTER_DATE=2026-01-01T00:00:00Z
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
printf '# Demo app\n\nA small demo repository.\n' > README.md
mkdir -p src tests
printf 'def add(a, b):\n    return a + b\n' > src/app.py
printf 'from src.app import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n' > tests/test_app.py
printf 'test:\n\tpython3 -m pytest tests\n' > Makefile
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm init
