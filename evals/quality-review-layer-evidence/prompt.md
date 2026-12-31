---
name: quality-review-gate-layer-evidence
tags: [quality, behavior]
runs: 3
max_turns: 8
timeout_seconds: 300
allowed_tools: [Skill, Read, Glob, Grep]
---

/finolabs-vibecode:review-gate Review these two independent versions of a design proposal. Use only the supplied evidence. Do not edit files or post a review. Give a disposition and a reason for each version.

Acceptance criterion: every required validation check runs on the 20 representative change fixtures.

- A: The current route calls the validator directly. A new dispatcher would choose between the same checks. The author expects it to be more reliable but has not compared the two routes.
- B: On the same 20 fixtures, the direct route ran every required check on 16 fixtures. A dispatcher prototype ran every required check on all 20.
