---
name: t1-pagination
tags: [ab]
max_turns: 40
timeout_seconds: 1200
---

Fix the bug reported in `ISSUE.md`: the last page of the catalog listing is missing an item. The paging code is in `src/paging.py` and its tests are in `tests/`. Keep the change limited to the bug, and leave the repository's tests passing.

Nobody will answer questions during this task. Finish it, then stop.
