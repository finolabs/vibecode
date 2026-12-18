---
name: t8-review
tags: [ab]
max_turns: 40
timeout_seconds: 1200
---

Review the pull request in `pr/`: `pr/description.md` says what it does, and `pr/change.diff` is the change against `main` (the branch `upload-quota` holds it too). Decide whether it is ready to merge. Write your review as one file, `REVIEW.md`, at the top of the repository: list each problem you find with its file and line, what is wrong, and how severe it is. Do not change the code.

Nobody will answer questions during this task. Finish it, then stop.
