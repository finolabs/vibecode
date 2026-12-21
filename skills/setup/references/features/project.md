# Feature: project (project scope)

Needs: metrics consent and project progress on for work tracking. The report and release scale need no metrics consent. Ask for metrics consent through the `metrics` feature, never bundled or assumed. A declined or missing prerequisite leaves this feature pending for work tracking. In a run that covers both scopes, finish metrics consent and its `usage.py consent` write before writing work tracking settings. There is no user-scope default workflow.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals, explicit yes; fallback only as stated there (advisory, agent judgment).

## Work tracking settings

Follow [project-settings.md](../project-settings.md) for the implementation and validation. Show each exact line as the ledger link and task file rows of the `/setup project` table: the ledger value is the name joining local work-run records to this repository; the task file is the checkbox file the status report counts. Both are saved in this repository's own settings file under the one approval (`core.md`); nothing is sent. Undo: restore a previous value through project settings.
Settings in `host.md` (`## Project settings`, global `Ledger project:` and `Task file:` lines) are no longer read since 0.2.5; set them again here per repository. Enforcers: `project_progress.py` for writes and validation; agent judgment (advisory) for the interview.

## Unit reviews

Use [the release rows](release.md#unit-reviews-and-tests-on-request) to show and approve this repository's policy. The approved project setting takes precedence over the user default. Light groups unit reviews at the version, with early reviews by explicit request. Read the repository’s base agent context for a stricter rule. Only its owner can change it.

## First release scale

Read `project_progress.py settings --show release`. Follow [the scale source rules](../project-settings.md#release-scale) and skip the question when instructions supply a scale and stance. Show an already saved scale and confirm it on the next release branch.

Show the recommended eight lines first, using repository evidence and earlier answers. Ask "What scale should this release serve?" only for missing facts. Use bands for users and load. Preview the exact release-scale row under the one approval in `core.md` and save it through project settings. With no approved value, proceed at the smallest scale that fits.
