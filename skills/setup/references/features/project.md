# Feature: project (project scope)

Needs: metrics consent and project progress on. The report itself needs no metrics consent. Ask for metrics consent through the `metrics` feature, never bundled or assumed. A declined or missing prerequisite leaves this feature pending. Optional. In a run that covers both scopes, finish metrics consent and its `usage.py consent` write first. Every question uses neutral Yes and No with none preselected or marked recommended; a default, timeout or auto-selected option never counts as the yes. There is no user-scope default workflow.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals, explicit yes; fallback only as stated there (advisory, agent judgment).

## Work tracking settings

Follow [project-settings.md](../project-settings.md) for the implementation and validation. Show each exact line as the ledger link and task file rows of the `/setup project` table: the ledger value is the name joining local work-run records to this repository; the task file is the checkbox file the status report counts. Both are saved in this repository's own settings file under the one approval (`core.md`); nothing is sent. Undo: restore a previous value through project settings.
Settings in `host.md` (`## Project settings`, global `Ledger project:` and `Task file:` lines) are no longer read since 0.2.5; set them again here per repository. Enforcers: `project_progress.py` for writes and validation; agent judgment (advisory) for the interview.
