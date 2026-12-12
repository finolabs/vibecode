---
name: status
description: Report project progress in chat. Use when asked how far the project is, what is left, what is blocking, or for a status report.
argument-hint: "[purge]"
---

# Project status

**Arguments:** $ARGUMENTS

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

Run these steps for the current repository. Use the paths in this skill's base directory and the sibling `delegate` skill when installed. The script supplies the counts. Evidence selection, grouping and waiting lines are advisory (agent judgment).

1. Run `python3 -I <status_report.py>` using `scripts/status_report.py`. It reads local task evidence and open ledger dispatches without writing anything or requiring metrics consent. Relay missing sources and any omitted rows. `FNL_PROGRESS=off` and the saved project progress switch disable task reading. For a missing ledger, see `delegate` "Ledger". If the repository's ledger project is unknown, point to `setup`.
2. List open pull requests with `gh pr list` when it works. For each unfinished row, read the relevant spec, work record, pull request or run evidence and write one line saying what it waits on. Say the wait or pull request status is unknown when evidence is missing.
3. For each open dispatch past half its budget, check artifacts as `delegate` "Budget and liveness" says. Report **running**, **stalled** or **ended without a finish line** from evidence (agent judgment). When dispatch rows were omitted, check their ages with `python3 -I <ledger.py> open --project <this repository's ledger project>` only if the project is known. A coordinator closes a run when its log or the repository shows how it ended, with that outcome and a note that it was closed late. Otherwise report it and ask the user.
   When the `delegate` skill is installed, run `python3 -I <ledger.py> stale` on every report. If it lists records, follow [references/open-runs.md](references/open-runs.md). Keep an empty stale check silent.
4. Read the `Review by` date at the top of `delegate`'s `references/models.md` when installed. If today is past it, report that the capability map is stale and give the date.
5. From the checkout, run `python3 -I <verify skill folder>/scripts/dev_build.py status` when the `verify` skill is installed. Add its build line with the commit in use, branch, time and commits behind that branch. Keep `none` silent so unused release flow adds no line. The script reads the local record. Showing it is advisory (agent judgment).
6. Sort the work of the recorded next release, or all work when none is recorded, into running, waiting on the user, to do and done. Render with [references/report.md](references/report.md).

## Purge

When the argument is `purge`, skip the report. Confirm that the user wants to delete the recorded usage events, old `data.js`, `dashboard.html`, `dashboard.js`, registered names in `projects.json`, heavy-job tickets, and saved test batches and baselines. Ask through the host's native question tool when the session has one. Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes.
Ask in text when there is no such tool, the tool is refused or fails, or the answer is free text. A headless run records the open decision and never assumes an answer. This is advisory (agent judgment).

After confirmation run `python3 -I <usage.py> purge --yes` using `scripts/usage.py` and report how many files it removed and any store it could not fully reach.

Their consent record stays, so recording continues. Ask separately whether to withdraw consent, through the host's native question tool when the session has one. Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes. After a second yes run `python3 -I <usage.py> consent --revoke --yes` (or the user sets `FNL_METRICS=off`).
