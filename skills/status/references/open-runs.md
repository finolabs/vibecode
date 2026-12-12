# Open and stale runs

Read this when the report lists open dispatches or the stale check lists records.

The report shows this repository's open dispatch ids, labels, agents and ages in minutes. Compare age with half the budget for the liveness check in the skill. When a budget is missing, report it as unknown. Use the dispatch's own artifacts to establish liveness (agent judgment).

## Stale records

`python3 -I <ledger.py> stale` flags by default an open record past twice its budget and at least 24 hours; `--older-than-hours <n>` sets another threshold, never inside a budget.

It writes nothing to the ledger and lists each stale record with its id, age, label, what its run log's last line says and the outcome it would get; it covers only this repository's ledger project and refuses when none resolves (script-enforced); do not widen it with `--all-projects` to close other repositories' runs.

When it lists records, show the list and offer the one `stale --close --digest <digest>` command it prints; only after the user's yes run it (closing stays the user's step; the digest check is script-enforced, asking is advisory, agent judgment).

The session-start open count and `open` drop the closed records.
