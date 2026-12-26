---
name: status
description: Report project progress in chat. Use when asked how far the project is, what is left, what is blocking, or for a status report.
argument-hint: "[purge]"
---

# Project status

**Arguments:** $ARGUMENTS

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

Run these steps for the current repository. Use the paths in this skill's base directory and the sibling `delegate` skill when installed. The script supplies the counts. Evidence selection, grouping and waiting lines are advisory (agent judgment).

1. Run `python3 -I <status_report.py>` using `scripts/status_report.py`. It reads local task evidence and open ledger dispatches without writing anything or requiring metrics consent. Relay the seven-day delegation line, the `unverified` line when present, missing sources and any omitted rows. The kept count needs usage metrics on. `FNL_PROGRESS=off` and the saved project progress switch disable task reading. For a missing ledger, see `delegate` "Ledger". If the repository's ledger project is unknown, point to `setup`.
   Use `python3 -I <status_report.py> --session <id>` when the host provided this session's ID. Relay the Token saver block when the script includes it.
2. List open pull requests with `gh pr list` when it works. For each unfinished row, read the relevant spec, work record, pull request or run evidence and write one line saying what it waits on. Say the wait or pull request status is unknown when evidence is missing.
3. For each open dispatch past half its budget, check artifacts as `delegate` "Budget and liveness" says. Report **running**, **stalled** or **ended without a finish line** from evidence (agent judgment). When dispatch rows were omitted, check their ages with `python3 -I <ledger.py> open --project <this repository's ledger project>` only if the project is known. Add `--full` to see every open row. A coordinator closes a run when its log or the repository shows how it ended, with that outcome and a note that it was closed late. Otherwise report it and ask the user.
   When the `delegate` skill is installed, run `python3 -I <ledger.py> stale` on every report. If it lists records, follow [references/open-runs.md](references/open-runs.md). Keep an empty stale check silent.
4. Read the `Review by` date at the top of `delegate`'s `references/models.md` when installed. If today is past it, report that the capability map is stale and give the date.
5. Keep the `Development build:` line the script prints when a build is recorded. Without one it prints nothing, and neither do you. Advisory (agent judgment).
6. Sort the work of the recorded next release, or all work when none is recorded, into running, waiting on the user, to do and done. Render with [references/report.md](references/report.md).

## Purge

When the argument is `purge`, skip the report. Confirm that the user wants to delete the recorded usage events, old `data.js`, `dashboard.html`, `dashboard.js`, registered names in `projects.json`, heavy-job tickets, saved test batches and baselines, and cut outputs and their counters. Ask through the host's native question tool when the session has one. Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes.
Ask in text when there is no such tool, the tool is refused or fails, or the answer is free text. A headless run records the open decision and never assumes an answer. This is advisory (agent judgment).

After confirmation run `python3 -I <usage.py> purge --yes` using `scripts/usage.py` and report the removal count and any incomplete store. Purge keeps `repositories.json`.

Their consent record stays, so recording continues. Ask separately whether to withdraw consent, through the host's native question tool when the session has one. Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes. After a second yes run `python3 -I <usage.py> consent --revoke --yes` (or the user sets `FNL_METRICS=off`).
