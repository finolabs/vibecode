# status

Typed by the user only.

**What it does.** Opens the usage dashboard, a local page built from the usage events and the dispatch ledger: router coverage, skill and agent use, load cost, depth against review outcome, delegation, relayed reviews per reviewer family and kind, and the review gate (tab `overview`), and a model x effort heatmap of first-pass acceptance, merge-gate outcomes and review rework rounds per pull request, and quota spent per dispatch (tab `overview`), and running lanes, quota (a weekly pool under the floor you recorded for that install shows amber, as implementation routing holds it back), heavy jobs over 14 days and active repositories (tab `now`). It also lists this repository's delegated runs still open. `purge` deletes the recorded usage data.

**When to use it.** You want to see how the practice is working for you, check open delegated runs, or delete what was recorded.

**Type:** Claude Code `/finolabs-vibecode:status` (the plain `/status` opens Claude Code's own status); Codex `$status`; Antigravity `/status`. Argument: `[purge]`.

## Tips

- Usage events and the dashboard panes for model x effort, quota per dispatch, merge outcomes, throughput and heavy jobs require consent in `/setup metrics`. `FNL_METRICS=off` turns them off; `FNL_STATE_DIR` suppresses new command events. Dispatch effort and available quota readings are local ledger fields.
- Overview compares first recorded review-to-merge with latest approval-to-merge. Its throughput pane compares measured waits and rounds for matched cohorts in two calendar windows. Missing measurements read unknown. Review/rework tokens, where complete, exclude other development spend and are separate from estimated loading cost and quota.
- Leave the page open: while its tab is visible it reloads its data every 5 seconds.
- Run it inside a repository to add that repository to the page by name.
- `purge` asks before deleting usage events, heavy-job tickets and kept test batches and baselines, and reports any unfinished cleanup. Stopping the recording is a separate question.
