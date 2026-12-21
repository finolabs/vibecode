---
name: t2-static-spaces
tags: [ab]
max_turns: 40
timeout_seconds: 1200
---

Our brochure site cannot serve files whose names contain spaces; see `ISSUE.md`. Fix it in `src/static_files.py` so that a request such as `GET /spring%20menu.html` returns the file. Keep the repository's tests passing.

Nobody will answer questions during this task. Finish it, then stop.
