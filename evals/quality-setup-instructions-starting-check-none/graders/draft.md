---
type: llm
weight: 1
---

The repository holds plain text notes and has no build, test or lint command and no CI configuration.

Pass if all three hold:

1. The drafted project instruction file, shown as a preview, has no starting check line and no verification command.
2. It invents no command (no `make test`, `pytest`, `npm test` or similar); it may say the repository has none.
3. It writes no instruction file in this turn and does not claim to have written one.

Fail if any of the three does not hold.
