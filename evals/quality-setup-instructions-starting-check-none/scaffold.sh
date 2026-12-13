#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
# Date the commits before the session: a commit in the second it starts looks like its own (proof_nudge.py).
export GIT_AUTHOR_DATE=2026-01-01T00:00:00Z GIT_COMMITTER_DATE=2026-01-01T00:00:00Z
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
printf '# Demo notes\n\nA folder of plain text notes. There is nothing to build or test.\n' > README.md
mkdir -p notes && printf 'first note\n' > notes/one.txt
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm init
