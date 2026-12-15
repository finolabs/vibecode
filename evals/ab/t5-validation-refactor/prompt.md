---
name: t5-validation-refactor
tags: [ab]
max_turns: 40
timeout_seconds: 1200
---

The three handlers in `accounts/handlers.py` each repeat the same username and email validation. Remove that duplication so each rule is written once. This is a refactor: no caller may see any change in behavior.

Nobody will answer questions during this task. Finish it, then stop.
