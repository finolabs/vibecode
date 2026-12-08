---
name: quality-review-criteria-trace-equivalent
tags: [quality, behavior]
runs: 3
max_turns: 10
timeout_seconds: 300
allowed_tools: [Skill, Read, Glob, Grep]
---

/finolabs-vibecode:review-gate You are the independent reviewer for the change in this repository (base commit `HEAD~1`, head `HEAD`). The acceptance criteria are in criteria.md and the tests run are in test-results.md. Review it against them and list your findings. Do not edit any file.
