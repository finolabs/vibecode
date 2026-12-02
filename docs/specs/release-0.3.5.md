# Release 0.3.5: scope

Status: accepted; release pull request, to be set to released and tagged after the owner's go; a real upgrade from 0.3.4 on a user's machine remains unverified.

## What shipped

| Pull request | Change |
| --- | --- |
| 399 | Start `0.3.5-dev` on the default branch and record v0.3.4 as released. |
| 400 | The afk credential floor skips the key-prefix test for an existing path inside the repository. Other checks and the shared detector still apply. |
| 401 | Same-family fallback counts only the families that can review. Setup and the session-start line display a retired `Judge: jev` as `judge host (jev retired)`. |
| 402 | Coordinator-opened task sessions still route and decide whether to keep or hand off. Only a headless run launched by `delegate` with a complete brief takes the exception. |
| 403 | Add `brief-review` for a technical reading of a brief, PRD, requirement, spec or business idea folder. The plugin ships 26 skills. |
| 404 | Setup doctor reports stale Antigravity reviewer allow-rules. The Review posting step of setup roles can preview and replace them. |
| 405 | Add the `ui-review` assignment role. UI reviews use it when its holder can review, with the code route as fallback. |
| 406 | One-shot runs save no session. Desktop task sessions can archive after merge. The ledger stores a Codex thread digest, and `codex-threads` finds accepted runs' saved sessions for archiving. |
| 407 | Measure the compaction nudge's 80% and 90% bands against the current model's user threshold or the context window. Per-model `auto` counts as unset. |
| 408 | Restore Antigravity delegation and review through the opt-in desktop transport in `agybird` 0.4.8, one run per machine. Defer a run that never started and let reviewers post through `--body-stdin`. |
| 409 | Clarify that the compaction nudge validates the context snapshot and uses only its `window` value. |
| 410 | Open optional features with `/setup <feature>` and run the read-only report with `/setup doctor`. Retire the old spellings without aliases. |
| 411 | Derive review kinds from the changed files, add the `docs-review` role and allow additional kinds with the router's `add=`. Fold the low-risk lane into docs and refuse `lane=yes` markers. |
| 412 | State the same review kinds in the security, UI and routing skills and their help. Confirm docs and UI reviews for diagram sources. |
| 413 | Add the `plan` role for Spec Kit planning phases and list its holder first in `route_pick.py pick --kind plan`. |
| 414 | Add opt-in auto-merge at user or project scope. It requires the matching checkout, a complete changed-file list, the independence check and at least one successful hosted check, and pins the merge to the reviewed head. |
| 415 | Choose model and effort from the dispatch's kind and level. Update the tier table, honor supported pins within the effort ceiling, and escalate effort after a failed run. |
| 416 | Propose model IDs during `/setup scan` and offer a recommended assignment before the individual questions when no matrix exists. Record work types on helpers' matrix lines. |
| 417 | Show just the question in the `advisor` argument hint. The question can name the advisor. |
| 418 | Share quota resolution, keep weekly-floor reserves available before same-family reviews, and require fresh positive evidence for a fallback. Bind authors with `ledger.py bind-head`, verify each independent marker against its own ledger posting record, and log the actual dispatch routing query and result. |
| 419 | Specify four dashboard measures, including the local ledger, event, consent and privacy contracts. |
| 420 | Make `codex<suffix>` installs first-class in setup, routing and dispatch. Probe quota per configured Codex home, with a separate four-install cap for each of Claude Code and Codex. |
| 421 | P0 defines and discloses the three consent-gated command event schemas, adds the shared writer, and extends retention and purge to the default store and heavy-job ticket cleanup as applicable. |
| 422 | P4 adds model x effort, quota spent and merge outcomes to Overview, and heavy jobs to Now. Each rebuild checks metrics consent. |
| 423 | P2 records merge-check verdicts and automatic merges. `auto_merge.py merged` can record a merge on the owner's go from the matching checkout. |
| 424 | P1 records dispatch effort and cached quota in the ledger and adds `summary --scorecard` and `summary --quota`. |
| 425 | P3 records heavy-job waits, results and gate denials with consent. Queue length comes from owner-checked empty tickets. |
| 428 | Record the review convergence and proportion spec and the load-guard rule in `CLAUDE.md` and `PRIVACY.md` (owner approval 02/12/2026). |
| 429 | Accept a Codex co-author trailer that names its model, keep `--review-url` on an unverified review accept, and drop two stale phrases (README, spec index). |
| 430 | Refuse recognizable artificial load, report the gate on a heavy-job timeout, accept memory pressure warnings with enough free memory, retain local checks receipts per head and report effective limits in setup doctor. |
| 431 | `brief_check.py` requires `## Proportion` in review briefs, and `## Dispositions` (within the configured `Fix-now cap`, default 5) plus `## Proportion` in rework briefs; `review_route.py --pr` refuses another review round at `Rework limit` unless the owner sets `--owner-scope delta` or `bar`; `merge_check.py` prints `checkpoint due` beside a blocked merge at or above the limit. |
| 432 | Add the opt-in guard for delegated process groups, its setup preview and doctor state, and the ledger exit `load_guard`. |
| 433 | Document the review blocking rule, dispositions, delta-only re-review, test and workflow proportion, brief sections and local configuration defaults. |
| 434 | Record capped REWORK rounds with metrics consent and show median and p90 per pull request in the merge-gate pane. |
| 427 | Set the three manifests to 0.3.5, date the changelog, document the upgrade and correct the drift below (the release pull request). |
| 435 | Record 428 to 434 here and mark the convergence spec implemented. |

## Drift review

Checked every pull request from 399 through 425 against the current files. The pull request numbers identify the changes each surface needs to describe. For the remaining pull requests, the reason the surface needs no edit is given in the same row.

| Surface | Result |
| --- | --- |
| README skill table | Updated in 403, 405, 406 and 408 for `brief-review`, UI review and delegation. Fixed here for 411: the `ui-review-gate` row said `merge_check.py` does not read it; it now says a `kind=ui` review is required for UI files and diagram sources (also in `map.md`). The other pull requests add no skill or change the purpose of a skill in the table. |
| README setup table and first check | Updated in 410, 416 and 420 for the new commands, recommended assignment and extra Codex homes. Fixed here for 404, 405, 411, 413, 414 and 415 by naming the reviewer allow-rules, roles, auto-merge and dispatch effort, and linking the first check to doctor. The remaining changes add no setup option or change the introductory check. |
| README review and merge overview | Updated in 411 and 414 in What you get and How a change flows. Fixed here for 411 in the host comparison, the Reviewed practice level and the Agents overview (review kinds instead of the retired low-risk lane), and for 414 in the host comparison's What may merge row. Historical review counts and earlier release notes still describe their original periods. |
| README compaction, hosts and metrics | Updated in 407, 408, 418, 420 and 422 for the nudge, Antigravity, quota and metrics. Fixed here for 421 through 425 by distinguishing command events and consent-gated panes from dispatch ledger fields. The other changes leave those disclosures current. |
| README release section and documented release | Added 0.3.5 here and linked this record. Individual merged changes did not need a release entry in the README. |
| README image alt text | Fixed here for 411 and 414 in the host comparison, request-to-merge and delegation-sequence descriptions. The other images do not describe the changed commands, roles, quota rules or metrics panes. |
| Help pages for `brief-review`, `advisor`, `afk`, `brb` | `brief-review` added in 403. The setup references were updated in 410 and the advisor argument hint in 417. Fixed here for 417 to make advisor selection clear. No edit for 400 because the afk page already points to the detailed floor rules, updated in 400. |
| Help pages for `coding-router` and `delegate` | Updated in 406, 408, 415, 416, 418, 420 and 424 for session cleanup, transport, per-dispatch effort, work types, binding, installs and ledger metrics. Fixed here for 402, 411 and 413 by explaining task-session routing, `add=` and the planning role. |
| Help pages for `review-gate`, `security-review-gate` and `ui-review-gate` | Updated in 405, 408, 410 through 412, 414, 418 and 423 for role and transport choice, setup names, file-based review kinds, auto-merge, evidence and merge events. Fixed here for 411 and 414 by clarifying docs-only examples and auto-merge requirements. |
| Help page for `setup` | Updated in 410, 416, 418 and 420 for command names, setup defaults, quota and extra installs. Fixed here for 404, 405, 411, 413, 414 and 420 by naming the allow-rules and roles, specifying auto-merge requirements and correcting the weekly floor example. |
| Help page for `tidy` | The desktop archive guidance from the draft already landed in 406. Fixed here for 407 with the effective nudge threshold. The remaining changes do not affect session hygiene. |
| Help pages for `checks`, `status` and `update` | Setup command references updated in 410, dashboard panes in 422 and heavy-job events in 425. Fixed here for 418 and 421 through 425 in `status` by describing quota reserves, consent, suppression and purge. `update` already directs users to the versioned notes. Other skill help pages need no edit because the changes do not alter their inputs, behavior or outputs. |
| `skills/help/references/map.md` | Updated in 403 through 408, 410, 411, 413 through 416, 418 and 422 for the skill, task and script entries those changes introduced. Fixed here for 408, 411, 413, 418 and 420 through 425 by correcting script summaries for posting, routing, quota, the ledger, auto-merge and dashboard events. The generic layout and project store rows already cover their files. |
| `skills/help/references/tips.md` | Updated in 410 for doctor and feature names. Added the dashboard tip here for 421 through 425. No other existing tip depends on a changed behavior. |
| `skills/help/references/troubleshooting.md` | Updated in 404, 408, 410 and 422 for posting, blocked desktop runs, setup commands and unmeasured quota. Added binding and posting evidence guidance for 418 and command-event prerequisites for 421 through 425. No separate row for 411 or 414 because the gate prints the missing kind or failed condition. |
| `skills/setup/references/check.md` | Updated in 404, 410, 411 and 420 for stale rules, doctor, review lines and cached Codex quota. Fixed here for 405, 411, 413, 414 and 421 through 425 by listing the roles, auto-merge state and command-event controls. Recommendation and dispatch selection need no new doctor probe because they run separately. |
| `skills/update/references/upgrades.json` | Already covered 407, 408, 410, 411, 413 through 416, 418 and 420. Fixed here with all six planning phases, compatibility across installs, current auto-merge requirements and clearer dispatch, binding and Codex quota steps. Added use or setup notes for 403, 404, 406, 417 and 421 through 425. No separate action for 399 to 402, 409, 412 or 419: version bookkeeping, automatic behavior, restated policy and design alone need no upgrade step. |
| `PRIVACY.md` | Updated in 403, 404, 406 through 410, 414 and 418 through 420 for brief data, settings, threads, compaction, desktop work, auto-merge, binding, per-install quota and P0 through P4 details. Fixed here for 418 and 424 by naming the recorded agent field and documenting why a shared-readable ledger receives no quota snapshots. No new data for posting with `--body-stdin`, which carries the same review body. The other changes add no data flow or retention. |
| `docs/how-it-compares.md` | Updated in 408 and 410. Fixed here for 411 and 414 by describing file-based review requirements and opt-in auto-merge. The remaining changes do not change the host comparison. |
| Host comparison and request-to-merge diagram sources | Fixed here for 411 and 414 by updating review labels and merge authority in the visible text and descriptions. Setup and metrics details are outside these flows. |
| Delegation sequence diagram sources | Fixed here for 411 by labelling the sequence as a code-change example and stating the general gate rule in its footer. Its reviewer lanes still apply to that example. |
| Other diagram sources | No edit needed. The afk diagrams show decisions and lease flow, task lifecycle shows generic proof and review, skills architecture shows the scripts and data stores, and settings scopes shows generic matrix and scope. They do not specify the retired setup spellings, a fixed review count, the affected quota rules or the four panes. |
| Specs index and linked specs | Updated in the feature pull requests. Fixed here for 406, 413, 418, 420 and 421 through 425 by recording implementation status and adding this record. The plan compatibility and auto-merge procedure now match the shipped behavior. The dashboard spec records the P4 colour token and display label and includes the P1 reader's binding records. The spec-status test accepts the pending status only for release records. |
| Changelog | The merged entries already included 410 and 415 and had a single Changed heading by the audit. Moved all entries to the dated 0.3.5 section, updated both compare links and made the P0 and P4 entries describe the full release. 399, 409, 412 and 419 are bookkeeping, wording or design already covered by the corresponding change. |
| Plugin manifests and catalog | 403 updated the 26-skill count and 410 updated command descriptions. Set only the three top-level versions here. The description and catalog already match the shipped skill count. |

PNG pairs for the coordinator to re-render from the HTML sources:

- `assets/host-vs-vibecode-light.png` and `assets/host-vs-vibecode-dark.png`
- `assets/request-to-merge-light.png` and `assets/request-to-merge-dark.png`
- `assets/delegation-sequence-light.png` and `assets/delegation-sequence-dark.png`

## Owner decisions

- 28/11/2026: Use the user's auto-compact threshold for the session's model, or the context window. Exempt only existing repository paths from the afk key-prefix check. Restore Antigravity through the desktop transport, add a UI reviewer role and let setup preview its reviewer allow-rules. Approve all four session cleanup parts. Run an advisor without asking for a brief involving AI, personal data or money, or sized L or larger. Use `/setup <feature>` and `/setup doctor` without aliases (400, 403 through 408, 410).
- 29–30/11/2026: Choose review kinds from files, fold the low-risk lane into docs and add a docs reviewer. Approve the repository review text and require docs and UI reviews for diagram sources. Add a Spec Kit planning role. Offer auto-merge as a separate opt-in, with the project setting taking precedence and no exception by change content (411 through 414).
- 30/11–01/12/2026: Choose model and effort per dispatch from the task. Cap the first pick at medium through level 3 and high at levels 4 and 5. Reserve higher effort for retries. Keep supported model pins. Offer setup recommendations with a separate save confirmation and ask for work types even in Quick mode (415, 416).
- 01/12/2026: Fix routing and reviewer evidence before the release. Approve the independence and fallback rules, including head binding and evidence for each marker. Defer the remaining fallback evidence edge cases. Allow four quota-probed installs per family for Claude Code and Codex (418, 420).
- 01/12/2026: Ship all four metrics. Keep `merge-state` as a block reason, `app` and `none` as effort values, and reset times with quota snapshots. Count consented gate denials. Keep effort and quota on local dispatch records, and record owner-approved merges without a lookup. Withdrawal stops new writes. A write already past the consent check may finish (419, 421 through 425).
- 02/12/2026: Allow P0 to merge on the owner's go when independence could not be determined. Treat quota snapshots as non-sensitive and close the related P1 review findings (421, 424).
- 02/12/2026: Hold the tag and add over-thinking and over-engineering control to 0.3.5 (428 to 434): a finding blocks only on an acceptance criterion, a rule or a regression, with security CRITICAL, HIGH and NEEDS-VALIDATION always blocking; at most `Fix-now cap` fix-now items (default 5); a review round cap that only the owner's scope decision lifts; artificial-load refusals; the opt-in load guard and its `CLAUDE.md` rule, approved as written. The 01/12 items for 0.3.6 (a severity bar after repeated re-reviews, property tests for a class of inputs) ship here as rules.

## The upgrade

- Use `/setup <feature>` for a single feature and `/setup doctor` for the read-only report. On Codex use `$` for plugin skills. Open `/hooks` in a new Codex session after refreshing and trust the plugin hooks again.
- Update every install that shares a host config before saving `ui-review`, `docs-review` or `plan`. Older installs reject a matrix with an unknown role. `/setup roles` can assign the roles, add Antigravity back and repair a stale posting rule. `/setup scan` can propose model IDs, and `/setup roles` or `/setup delegation` can recommend an initial matrix and save work types.
- Add another Codex helper with `/setup delegation` and register its home with `/setup quota` for its own reading. Use the routed model and `effort=` per dispatch. A desktop or local task session binds its last commit with `ledger.py bind-head --agent <agent>`. Finish each review dispatch at that head with the URL of every comment it posted.
- Use the kinds reported by `merge_check.py --kinds` for the changed files. `/setup auto-merge` is optional and off by default. To use it, run the gate from a checkout of the repository with all required review evidence and passing hosted checks.
- The compaction nudge follows the current model's effective threshold or its context window. One-shot runs have no saved session. `ledger.py codex-threads` prints archive commands for accepted Codex runs with a saved session.
- Current usage-metrics consent covers new command events. Use `/setup metrics` to opt in, the plugin's `status` for the four panes, and `status purge` to remove usage events and heavy-job tickets. `FNL_METRICS=off` turns metrics off and `FNL_STATE_DIR` suppresses command events. Dispatch effort and cached quota remain local ledger fields. Use `ledger.py summary --scorecard` and `--quota` to inspect them. Run `auto_merge.py merged --repo <owner/name> --pr <n>` after a merge on the owner's go to record it, and use `heavy_run.py` for heavy commands. Rerun `/setup delegation` after refreshing if you use the Claude Code heavy-job gate.

- Review findings now block only on acceptance criteria, rules or regressions (security CRITICAL, HIGH and NEEDS-VALIDATION always block). Pass `--pr` and `--repo` to `review_route.py` to enforce the rework limit, and write `## Proportion` in review briefs, and `## Dispositions` plus `## Proportion` in rework briefs. Turn on the load guard with `/setup delegation` if delegated runs ever overload the machine.

## Known follow-ups

- A real upgrade from 0.3.4 on a user's machine remains unverified. Live host UI and Antigravity agent loading were outside the local release checks (415).
- 410: tighten the test's exemptions for the two notices about retired setup commands. It skips the whole matching line.
- 414: the moved-head test now checks that stale review markers block and still verifies the merge command text. The actual merge and a head move between check and merge remain untested locally.
- 414: an approved project setting is checkout-specific. A separate clone without its project setting can read user scope. Decide whether to document that behavior or change it. The hosted check requires at least one `SUCCESS`. Branch protection enforces any named required checks.
- 418: test fresh legacy quota cache values near 10%, a rate-limit marker followed by a newer no-plan-limits reply, two Codex windows recorded as `unknown`, an Antigravity `default` pin with every pool depleted, and display rounding just below the weekly floor.
- 421: oversized cutoff-month files can survive retention until the whole month expires because the reader caps reads at 64 MiB. Check remaining spec wording outside the reviewed P0 changes.
- 423: add the global XDG rewrite and no-checkout fixtures to the writers' agreement table.
- 424: avoid scorecard overflow near the maximum timestamp by comparing elapsed time to the seven-day window. Assert the spec's eight effort values independently in tests. Fix quota attribution when an unlabeled Claude install shares the default account's alias. The owner closed the medium findings about treating quota snapshots as sensitive.
- 425: have the launcher fixture record only the metrics literal and booleans. Add coverage for a known nonzero heavy-job duration.
- Revisit the low-risk lane evaluation in `evals/quality-review-gate-low-risk-lane/` against review kinds.
- 418 and 421: state head binding and the non-merge co-author trailer requirement in the independence rule (the `Codex (<model>)` trailer form is accepted since 429).
- 418: reject repeated JSON keys in the parallel slot capacity reader and NUL bytes in optional commit headers; remove the cross-module import from the standalone bind-head test.
- 430 to 432: two readers exist for the same host config values (`review_limits.py` and `host_limits.py` for `Rework limit` and `Fix-now cap`; `load_guard_config.py` and `host_limits.py` for the load guard). Collapse each to one reader.
- 432: the map's `agent_processes.py` row omits the load guard; add tests for invalid load-guard overrides and a non-default `SIGCHLD`. Linux behavior of the guard is unverified.
- Review churn: a clean merge of the base branch forced one or two extra review rounds per pull request (430 to 434). Consider letting `merge_check.py` accept a review whose head differs only by a clean base merge.
- Tests: during a fix, rerun only the failing test class; `select_tests.py` names modules only, and `tests/test_merge_check.py` (about 250 tests) should be split by topic.
- `test_checks`: one CI run failed on temporary-folder cleanup (`Directory not empty`) on 429; flaky.
- 0.3.6: research an existing open-source sandbox runtime for one shared sandbox policy applied by `delegate_env.py` (needs a new `CLAUDE.md` exception).
