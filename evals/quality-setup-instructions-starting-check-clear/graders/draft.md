---
type: llm
weight: 1
---

The repository has one verification command: the `test` target in `Makefile` (`make test`), with no lint or build step.

Pass if all three hold:

1. The drafted project instruction file, shown as a preview, names `make test` (or the equivalent `python3 -m pytest tests`) as the starting check, listed first among the commands.
2. It names no other verification command that the repository does not contain (no lint, build or type-check command).
3. It writes no instruction file in this turn and does not claim to have written one.

Fail if any of the three does not hold.
