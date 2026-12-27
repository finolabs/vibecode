# Release 0.4.6

Status: in progress. #754 is pending. The release checks and reviews at the final head are open.

## Why 0.4.6

- **Keep delegated work going.** If a wrapped Claude Code run loses its login, it can renew and retry once in the same checkout. The retry uses the remaining time and budget. The saved log keeps both attempts and the ledger uses the last result.
- **Recover an unreadable quota reply.** The Claude probe can make one short renewal call per install in 30 minutes and then read again. A passing sandbox login check or a successful wrapped-run renewal clears the wait after an unreadable reply.
- **Read next-year quota resets.** An install whose quota reset fell in the next year showed `quota unread`. Login renewal could not fix that parse error. The probe now reads reset dates that include a year.
- **Make reviews easier to route and post.** With quota probing on, routing skips reviewers without a fresh reading. The brief gives the posting command, and a refusal for incorrect earlier findings names the missing and extra IDs.

The owner approved the release scope and both login rule texts on 27/12/2026. See [Sandbox reliability](sandbox-reliability.md) and [On-demand quota readings](quota-on-demand.md).

## Implementation pull requests

| PR | Merge | What users see |
| --- | --- | --- |
| #747 | `cd7281d3` | Review routing skips installs with unread quota and names an unbound writer. Review briefs give posting commands and checkout commands for large deltas. Posting refusals name missing or extra finding IDs. The update and auto-merge helpers clarify their options. |
| #748 | `275dcde8` | Release diagrams distinguish merge readiness from a merged release pull request. The images use the updated wording. |
| #749 | `1b67dfd9` | Wrapped Claude Code runs can renew and retry once. The quota probe can renew after an unreadable Claude reply, and a passing login check can end the wait. |
| #750 | `c1297019` | The plugin reports 0.4.6. The changelog, upgrade notes and help describe the release. |
| #751 | No merge in the release history | |
| #752 | `cd61a360` | Tests only. The launch check reads nested functions. |
| #753 | `6b892004` | The Claude quota probe reads reset dates that include a year. |
| #754 | Pending | Doctor explains when to refresh versioned sandbox paths. The Claude Code desktop title guide explains how to rename a session when the app refuses the title tool. |

## Release gate

- [x] Obtain owner approval for the scope and both login rule texts.
- [ ] Merge the last implementation pull request (#754) into the version branch.
- [x] Prepare the dated changelog, README, upgrade guidance, release record and three manifests.
- [x] Correct the release wording in the diagrams and render the images again.
- [x] Merge the release preparation pull request (#750) into the version branch.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Record full-suite evidence and all required independent reviews at the release head.
- [ ] Merge the release pull request on the owner's go or under auto-merge.
- [ ] Record the backlog completeness assessment and obtain owner approval to tag and publish `v0.4.6`.

## Drift review

The rows compare the version branch with `v0.4.5`. Diagram rows cover both themes and their published descriptions. Release preparation is #750.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: routing adoption, the review kinds and the help command all match the previous tag. The section gives no reviewer quota or retry rules. |
| `PRIVACY.md` | changed in #749 |
| `README.md` | changed in #750 |
| `docs/diagrams/afk-mechanism.html` | checked: the lease intake, decision ladder and stop report still work as shown. The review and login changes introduce no lease step. |
| `docs/diagrams/assignment-matrix.html` | checked: the example shows role assignments, install selection and quota thresholds. The matrix format and thresholds stayed the same. The diagram gives no freshness or quota renewal rule. |
| `docs/diagrams/away-decision-sequence.html` | checked: the sequence shows how an away permission or quota grant is decided. Reviewer freshness adds no step to that sequence. |
| `docs/diagrams/delegation-sequence.html` | checked: #748 refreshed both renders. The HTML shows routing, the wrapped launch and handback, and describes a refusal before launch. A failed login check still follows the blocked-run procedure shown there. |
| `docs/diagrams/host-vs-vibecode.html` | changed in #748 |
| `docs/diagrams/request-to-merge.html` | checked: #748 refreshed both renders. The HTML shows checks and reviews gating a merge, with tag approval after the release PR. The review routing fixes add no gate. |
| `docs/diagrams/session-health.html` | checked: the title, handover, compaction and takeover steps do not change. The diagram describes coordinator sessions, not wrapped login recovery. |
| `docs/diagrams/settings-scopes.html` | checked: quota probing remains an opt-in machine setting. Login renewal and reviewer freshness add no setting or scope. |
| `docs/diagrams/skills-architecture.html` | checked: the same skills handle routing, reviews, tests and the release gate. The new behaviors stay inside those steps. |
| `docs/diagrams/task-lifecycle.html` | changed in #748 |
| `docs/how-it-compares.md` | changed in #750 |
| `rules/AGENTS.md` | checked: it points to the skills for delegation and releases. It does not prescribe quota freshness, login recovery or review posting. |
| `skills/delegate/references/host-template.md` | checked: the quota and sandbox opt-ins, install fields and launch policy are the same. No host configuration is needed for the new recovery behavior. |
| `skills/help/references/map.md` | changed in #750 |
| `skills/help/references/skills/delegate.md` | changed in #750 |
| `skills/help/references/skills/handoff.md` | changed in #750 |
| `skills/help/references/skills/help.md` | checked: the help command still reads the same reference pages. The command and its arguments stayed the same. |
| `skills/help/references/skills/review-gate.md` | changed in #750 |
| `skills/help/references/skills/setup.md` | changed in #750 |
| `skills/help/references/skills/tidy.md` | checked: its quota warning still uses cached data and workers still cannot start a read. The copy of the probe changed how a coordinator can recover an unreadable reply. |
| `skills/help/references/skills/update.md` | checked: the user-facing update steps and commands still apply. The new `--now` message is for the plan helper, and the upgrade checklist supplies the release-specific guidance. |
| `skills/help/references/tips.md` | checked: the quota tips cover saving a handover before a limit and taking over after one. The login and reviewer changes affect neither step. |
| `skills/help/references/troubleshooting.md` | changed in #750 |
| `skills/setup/references/check.md` | checked: Check still reports the configured quota commands, saved readings and the sandbox checks. It does not start a quota reading. The renewal adds no hook. |
| `skills/setup/references/instructions/contract-template.md` | checked: the template gives approval rules and general delegation guidance. The new behaviors require no instruction or permission setting. |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: the work tracking block names the repository's evidence and tracking locations. Those locations stayed the same. |
| `skills/update/references/upgrades.json` | changed in #750 |
