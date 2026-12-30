# Route around recorded quota outcomes

Status: released; in 0.4.1, and removed by the owner's decision of 30/12/2026.

From 0.4.1 to 0.4.7 routing skipped an install, or an Antigravity model pool, after a recorded run that ended on quota, until a stored or guessed reset time. The guess outlived the real limit. Routing now asks the install live, and a ledger outcome of `quota` or `--ended-on-quota` is a record that no decision reads. See [Quota read live for every decision](quota-on-demand.md).
