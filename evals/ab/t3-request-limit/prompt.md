---
name: t3-request-limit
tags: [ab]
max_turns: 40
timeout_seconds: 1200
---

Add a request limit to `linkcheck`'s config file. The new setting is `request_limit` in the `[linkcheck]` section: the most requests one run may send, retries included. Its default is `60`, and it must be a positive integer. Once a run has sent that many requests, it sends no more; URLs it did not get to are reported with no status, like a failed URL. Document the setting with the others in `README.md`.

Nobody will answer questions during this task. Finish it, then stop.
