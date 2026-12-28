# Release 0.4.6

Status: in progress

The implementation pull requests through #770 are merged. Final documentation, release checks and reviews at the final head are open.

## Why 0.4.6

- **Keep delegated work going.** If a wrapped Claude Code run loses its login, it can renew and retry once in the same checkout. The retry uses the remaining time and budget. The saved log keeps both attempts and the ledger uses the last result.
- **Recover an unreadable quota reply.** The Claude probe can make one short renewal call per install in 30 minutes and then read again. A passing sandbox login check or a successful wrapped-run renewal clears the wait after an unreadable reply.
- **Read next-year quota resets.** An install whose quota reset fell in the next year showed `quota unread`. Login renewal could not fix that parse error. The probe now reads reset dates that include a year.
- **Make reviews easier to route and post.** With quota probing on, routing skips reviewers without a fresh reading. The brief gives the posting command, and a refusal for incorrect earlier findings names the missing and extra IDs.
- **Keep Claude Code desktop titles current.** After the title tool refuses, the agent can queue a rename for the next prompt.
- **Focus verification on changed code.** The selector lists direct test modules first. Approved checks can report an unchanged failure already present on the pull request base.
- **Record the model that reviewed.** Ordinary review acceptance now requires the observed model. A dispatch stays open when the model is missing so acceptance can be retried.
- **Keep the away stop reminder with the coordinator.** When a covered repository names a coordinator, only that session gets the stop reminder.
- **Recover a held route sooner.** A later sandbox pass can end a 60-minute routing block for the same install. A later outside login pass can clear a login block.

The owner approved the release scope and both login rule texts on 27/12/2026. See [Sandbox reliability](sandbox-reliability.md) and [On-demand quota readings](quota-on-demand.md).

## Implementation pull requests

| PR | Merge | What users see |
| --- | --- | --- |
| #747 | `cd7281d3` | Review routing skips installs with unread quota and names an unbound writer. Review briefs give posting commands and checkout commands for large deltas. Posting refusals name missing or extra finding IDs. The update and auto-merge helpers clarify their options. |
| #748 | `275dcde8` | Release diagrams distinguish merge readiness from a merged release pull request. The images use the updated wording. |
| #749 | `1b67dfd9` | Wrapped Claude Code runs can renew and retry once. The quota probe can renew after an unreadable Claude reply, and a passing login check can end the wait. |
| #750 | `c1297019` | The plugin reports 0.4.6. The changelog, upgrade notes and help describe the release. |
| #751 | No merge in the release history | No release change recorded. |
| #752 | `cd61a360` | Tests only. The launch check reads nested functions. |
| #753 | `6b892004` | The Claude quota probe reads reset dates that include a year. |
| #754 | `be5b7dc4` | Claude Code can apply a queued title on the next prompt after a desktop title-tool refusal. |
| #755 | `38f4b135` | Release diagrams and rendered images clarify approval and merge states. |
| #756 | `a3e78f51` | Doctor explains when to refresh versioned sandbox paths. |
| #757 | `dcdabace` | Log scans reduce false alarms. The Auto gate recognizes more writes and rejects invalid literal branch names. Output shortening leaves Codex prompts and agent workflows whole. |
| #758 | `20b34224` | Away checks resolve more GitHub repository flag forms. Git setup tolerates a capped ignore inspection. Setup and dispatch respect review pins and try another eligible launch after a refusal. |
| #759 | `2c8275be` | Release guidance reports running hosted checks and the drift check recognizes squash merges. Quota overlap, worktree receipts and development-build return reports are corrected. |
| #760 | `5a02ac28` | Test selection lists direct test modules before name-only matches. |
| #761 | `2a195a14` | Setup preserves approved preview wording. Delegation and setup guides are shorter. |
| #762 | `2e59314d` | Approved checks report failures already present on the base. Setup and doctor warn about check lists without tests. The away stop hook respects registered coordinators and cleanup asks about kept merged worktrees. |
| #763 | `7d794be6` | Later passing checks can clear a routing block. Review acceptance needs the observed model. Failed branch starts can be retried under the same one-branch exception. |
| #764 | `a061d37a` | The changelog, rules, help and diagram sources describe the merged behavior. |
| #765 | `77ca083f` | A typed host exception binds immediately when a branch start also changes branch refs. The title script loads only from a valid plugin installation. |
| #766 | `a79b59a9` | Stopping a wrapped Claude Code run ends the agent and keeps the log. Only a reported login error triggers renewal, and the first attempt ends before retry. Baseline checks compare failing unittest names and remove leftover comparison folders once they are 24 hours old. |
| #767 | `02d2db25` | Reviews use the full file list at GitHub's 300-file cap. Removed UI files need code and security. Token names require a supported extension to trigger UI review. An open REWORK keeps a grouped unit under review. |
| #768 | `5c048c12` | A passing Claude login check can clear a quota wait of up to five hours left by 0.4.5. |
| #769 | `e0ab6e34` | Nested heavy runs exit 78 before queuing. An open run-log folder gets a chmod message. Abbreviated Git branch options count when binding a host exception. |
| #770 | `c3987e87` | A test expects the new refusal text for an open run-log folder. |
| Final documentation | This pull request | Record the approved rule and privacy text, the changes users see and the upgrade advice. |

## Release gate

- [x] Obtain owner approval for the scope and both login rule texts.
- [x] Merge implementation and documentation pull requests through #761 into the version branch.
- [x] Merge #762 and #763 into the version branch.
- [x] Merge #764 through #770 into the version branch.
- [ ] Merge the final documentation pull request into the version branch.
- [x] Prepare the dated changelog, README, upgrade guidance, release record and three manifests.
- [x] Clarify release and approval states in the diagrams and render those images.
- [x] Render the final diagram source edits in both themes.
- [x] Merge the release preparation pull request (#750) into the version branch.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Record full-suite evidence and all required independent reviews at the release head.
- [ ] Merge the release pull request on the owner's go or under auto-merge.
- [ ] Record the backlog completeness assessment and obtain owner approval to tag and publish `v0.4.6`.

## Drift review

The rows compare the version branch with `v0.4.5`. Diagram rows cover both themes and their published descriptions. Rows that name this pull request give the text checked before it has a merge number.

| Place | Result |
| --- | --- |
| `CHANGELOG.md` | checked: this pull request records the user-visible fixes from #765 through #769. |
| `CLAUDE.md` | checked: this pull request updates the UI review row and tightens the adjacent floor summary. |
| `CLAUDE.md: ## Agent skills` | checked: the adoption block still names the routing levels, review kinds and help command. The test selector wording is in Checks before committing. |
| `PRIVACY.md` | checked: this pull request records when a later comparison removes a leftover worktree. |
| `README.md` | checked: this pull request describes capped comparisons, UI deletions, host exceptions and run refusals. |
| `docs/diagrams/afk-mechanism.html` | checked: this diagram covers lease intake, the decision ladder and the stop report. The coordinator-only prompt to continue a turn is outside that flow. |
| `docs/diagrams/assignment-matrix.html` | changed in #764 |
| `docs/diagrams/away-decision-sequence.html` | checked: this diagram already follows the registered coordinators and shows target coverage before recording a decision. |
| `docs/diagrams/delegation-sequence.html` | changed in #764 |
| `docs/diagrams/host-vs-vibecode.html` | changed in #755 |
| `docs/diagrams/request-to-merge.html` | changed in #755 |
| `docs/diagrams/session-health.html` | changed in #764 |
| `docs/diagrams/settings-scopes.html` | checked: quota probing remains a machine opt-in and the title hook has an environment switch outside the setup settings. |
| `docs/diagrams/skills-architecture.html` | changed in #764 |
| `docs/diagrams/task-lifecycle.html` | changed in #755 |
| `docs/how-it-compares.md` | changed in #764 |
| `docs/rules/exceptions.md` | checked: this pull request records the session id limit of the title hook. |
| `docs/rules/reviews.md` | checked: this pull request records the UI deletion and grouped-unit REWORK rules. |
| `docs/specs/checks.md` | changed in #766 |
| `docs/specs/heavy-jobs.md` | changed in #769 |
| `docs/specs/host-role-gate.md` | changed in #765 |
| `docs/specs/release-0.4.6.md` | checked: this pull request records the final fixes and the documents checked against them. |
| `docs/specs/release-drift-check.md` | changed in #765 |
| `docs/specs/review-kinds.md` | changed in #767 |
| `docs/specs/version-flow.md` | changed in #767 |
| `rules/AGENTS.md` | checked: it refers to the release and delegation skills for their workflows. |
| `skills/delegate/references/heavy-jobs.md` | changed in #769 |
| `skills/delegate/references/host-template.md` | changed in #764 |
| `skills/help/references/map.md` | checked: this pull request describes host binding, run refusals and changed review inputs. |
| `skills/help/references/skills/afk.md` | changed in #762 |
| `skills/help/references/skills/coding-router.md` | checked: the entry still covers the same routing depths and when the router runs. It leaves targeted test selection to verify. |
| `skills/help/references/skills/commit-messages.md` | checked: the worktree sweep tip still points to the same command and lists the removal conditions. |
| `skills/help/references/skills/delegate.md` | checked: this pull request describes host binding and run refusals. |
| `skills/help/references/skills/handoff.md` | changed in #750 |
| `skills/help/references/skills/help.md` | checked: the help command and reference locations still apply. |
| `skills/help/references/skills/review-gate.md` | checked: this pull request describes capped comparisons, UI deletions and open REWORK. |
| `skills/help/references/skills/setup.md` | changed in #764 |
| `skills/help/references/skills/status.md` | checked: the status page still describes usage totals and local reports. The additional refusal metric fits the existing heavy-job totals. |
| `skills/help/references/skills/tidy.md` | changed in #764 |
| `skills/help/references/skills/ui-review-gate.md` | checked: this pull request describes UI deletions and supported token files. |
| `skills/help/references/skills/update.md` | checked: update and return commands still apply. The release-specific changes are in the upgrade checklist. |
| `skills/help/references/skills/verify.md` | checked: this pull request describes nested-run refusals and unittest baseline matching. |
| `skills/help/references/tips.md` | changed in #759 |
| `skills/help/references/troubleshooting.md` | checked: this pull request explains review file lists, branch binding and run refusals. |
| `skills/review-gate/references/merge-check.md` | changed in #767 |
| `skills/setup/references/check.md` | changed in #764 |
| `skills/setup/references/instructions/contract-template.md` | changed in #764 |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: the work tracking block points to the same evidence and tracking files. |
| `skills/update/references/upgrades.json` | checked: this pull request explains why all installs should update together. |
| `skills/verify/references/checks.md` | changed in #766 |
