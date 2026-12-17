# Release 0.4.1

Status: in progress; units are merged and the version and changelog are prepared. Review, full-suite evidence and owner approval to merge and tag are pending.

## Why 0.4.1

Setup now uses one settings table per scope and a separate question for each permission. Release branches collect unit reviews, then run the full suite and one version-wide security review before merge. This release also adds opt-in output cutting, records routing decisions by branch, and fixes problems in delegation, updates and cleanup.

## Already merged

All 29 first-parent merges in `v0.4.0..4a6cd3c6`, in landing order.

| PR | Merge | What users see |
| --- | --- | --- |
| #598 | `13512817` | The 0.4.0 release record captures post-tag evidence. |
| #559 | `b5642728` | The A/B spec defines the comparison, evidence and pilot gates. |
| #601 | `f9daa82c` | The review convergence spec uses generic project names. |
| #605 | `fba54857` | Adds routing coverage and settings conversion and revocation tests. Commands and settings are unchanged. |
| #604 | `cfcd2f52` | Cleanup protects busy or uncertain worktrees and separates same-name archives. Away queues accept older records, bound answer files and refuse unsupported GitHub targets. Startup flags stale holders. Setup ignores polling intervals when comparing load limits. Dispatch help explains argument refusals, and merge advisories stay in interactive output. |
| #606 | `5ecefdc3` | Codex updates list by catalog, Claude Code skips redundant project scopes, and Antigravity quota skips unused weekly windows. The README check accepts split skill counts. Development-build help names refused command forms. |
| #600 | `fe92eeb3` | The opt-in Claude Code auto gate decides by branch for 14 days. The ledger binds keep and dispatch evidence to commits. Keeps for missing context need a fixed reason, level 1 single-task keeps can cite brief cost, and merge check notes untied agent commits. |
| #607 | `70528be0` | Handovers share an advisory stop procedure and keep the recorded coordinator when identity is uncertain. Workers put decisions and lessons in their reports. Launch templates show how to deny access to knowledge tools. |
| #609 | `c9de1653` | The offline A/B helper checks cases and isolation, exports the comparison package, prepares plans, computes stop codes and renders results from recorded files. |
| #610 | `c97153de` | Eight A/B cases and their acceptance fixtures ship with a frozen UI rubric. Running the comparison and dispatching reviews remain pending. |
| #612 | `f3f8606a` | A job that needs a memory reading releases its wait slot and exits 75 after three consecutive unreadable readings. |
| #599 | `4796d495` | `/setup`, `/setup project` and `/setup doctor` replace the beginner, Quick and Advanced paths. A table approval saves settings, and each permission or doctor fix has its own question. |
| #608 | `687cea32` | `ledger.py start --details` supplies the run label and log stem. A covered Claude launch uses that label for its name. The Claude Code gate checks the Bash description and, with the new host form, the literal log name. |
| #613 | `82fc2d13` | Agents are directed to read complete instruction files in ranges. Large reports fold routine detail, and `--full` restores it. |
| #615 | `14bc214e` | `/setup roles` announces the move to delegation. Instruction checks and project review posting have separate approvals. |
| #616 | `2d837fb0` | The run-name gate reads the last 4 MiB of the ledger, including when the ledger is larger. |
| #617 | `f5627c97` | Delegation and review routing skip installs with a recorded quota failure, or just the affected Antigravity model pool, and report when to retry. |
| #619 | `59330139` | Setup shows recommended assignment rows, then runs the writer preview after the settings approval and scan save. |
| #611 | `0def5c6c` | The output-cutting spec records eligible results, protected reads, local storage and the measurement method. |
| #618 | `da10b69f` | The router documents the order for unit review, version tests, focused fixes and one version security review. |
| #614 | `ca09b616` | Opt-in cutting shortens eligible tool output on Claude Code, Codex and Antigravity. `output.py` retrieves saved text, status reports savings, and compaction can resurface recent outputs. |
| #620 | `59fd25b9` | Output cutting preserves more failure forms and leaves Codex checker output whole. |
| #621 | `80df9a69` | Release gates count unit reviews, require full-suite evidence at the release head and accept split security reviews and qualifying fix rounds. Review carry understands ungrouped changelog entries. |
| #622 | `95cf9e95` | Hooks and briefs show the release stage, brief validation checks the stage and review kinds, `select_tests.py --all` lists the suite, and unit pull requests into release branches skip the test shards in this repository. |
| #623 | `3fd3cb41` | Project instructions preview a separate Claude companion importing `AGENTS.md`. Doctor flags a missing companion or import. |
| #625 | `646a5724` | The stage check uses the open release pull request's head or reads the hosted release branch head before the pull request opens. Each unit keeps its own base for reviews. The stage is unknown if the hosted head or required local commits cannot be read. |
| #627 | `e17be166` | The opt-in Claude Code auto gate shares up to three denials per branch in 14 days. A keep permits writes and recognized Bash starts. A handoff permits those starts and subagent writes. The host needs a keep in the edited file's checkout. The latest decision clears the count. After the cap, normal permissions apply with a notice. A handoff can bind a receipt to a future worktree under an existing parent. |
| #626 | `ac81d1b8` | Updates all ten product diagrams and their light and dark renders, plus the README alt text and links. |
| #628 | `4a6cd3c6` | Records the merged units and remaining release gates and aligns the README, help and specs with the release. |

## Release gate

- [ ] Full suite passes at the last head of the release pull request. Exact-head evidence is not verified here.
- [ ] One security review covers the tested version, with all parts and any fix round accounted for. Review is not verified.
- [x] #626 merged the updated diagrams, renders, README alt text and links.
- [x] Record the owner’s versioning exception, date the 0.4.1 changelog and synchronize the three manifests and Claude marketplace description. The README checklist passes.
- [ ] Record the owner's go to merge and tag `v0.4.1`. Approval is not verified.

## Drift review

Each surface was screened against all 28 first-parent merge diffs through `ac81d1b8`. The PR numbers in each row identify the changes that reach that surface. `matches` and `fixed here` refer to repository evidence. Host execution at this release head is not verified. The output-cutting spec records earlier host trials. [Output cutting](output-cut.md)

| Surface | PRs and what was checked | Result |
| --- | --- | --- |
| README skill table and workflow | #599, #600, #607, #608, #613, #615, #617, #618, #621–#623, #627. Setup companion, dispatch label and release review exceptions. Routing, handover and report guidance. Align the request-to-merge and sequence introductions with #626. The merged auto-gate guidance covers host and subagent writes, future worktrees and the shared cap. | fixed here |
| README setup table | #599, #614, #615, #619, #623, #627. Settings approval, assignment writer order and opt-in output cutting. The separate auto-gate grant remains available through setup mode. | fixed here |
| README release section and hook inventory | #598, #599, #604, #607, #608, #614, #617–#623, #625. The 0.4.1 section describes the release-stage check, its hosted head source and the Codex output hook. The install examples pin v0.4.1. | fixed here |
| README diagram alt text and links | #599, #600, #604, #607, #608, #614, #615, #617–#623, #627. #626 updates all ten descriptions and publishes both themes. The task lifecycle description summarizes the auto gate. | fixed in #626 |
| Settings scopes and skills architecture diagrams | The README alt text describes Default and Advanced. Both themes of the diagrams still describe the previous setup flow. | open for the release diagram update |
| Task lifecycle diagram | Both themes still describe the gate as requiring a keep or handoff before every host write and show its denial limit. The host can now write ordinary Markdown, plans and tasks up to 12,000 characters per turn. | open for the release diagram update |
| Help skill `afk` | #604, #607, #627. GitHub target bounds, away queue and coordinator roles. Explain that the branch decision and denial limit still apply during a lease. | fixed here |
| Help skill `coding-router` | #600, #613, #618, #621, #622, #625, #627. Clarify which gates enforce the version order. Per-task routing and whole reads already match. The stage table uses the stage check. The per-task routing step still applies before any write. | fixed here |
| Help skill `commit-messages` | #604, #613, #618. Cleanup, branch and release branch flow. | matches |
| Help skill `delegate` | #600, #604, #607, #608, #612, #613, #616, #617, #627. Add memory-read and recorded-quota behavior and clarify when the gate checks the log name. Proof and cleanup already described. Explain the handoff permissions and the future checkout's receipt binding and cleanup limit. | fixed here |
| Help skill `handoff` | #604, #607, #613, #622, #625. Name the stage and the scope of fix reviews in the brief. Stop procedure and reconstruction already match. The brief names the stage without choosing the head itself. | fixed here |
| Help skill `plugin-packaging` | #606, #613. Split skill counts and short reports. | matches |
| Help skill `review-gate` | #604, #615, #617, #618, #621, #622, #625. Version review coverage and split security beside ordinary deferred checks. The stage check uses the release head to assess version evidence. | fixed here |
| Help skill `security-review-gate` | #618, #621. Security review criteria apply to the version review. Routing and timing are described by the review gate. | matches |
| Help skill `setup` | #599, #600, #606, #614, #615, #618, #619, #621–#623, #627. Clarify eligible output, role shortcut and assignment approval order. The merged setup guidance covers the handoff split, cap, notices and in-memory inputs. | fixed here |
| Help skill `status` | #613, #614, #620. Output saving, time window and purge. | matches |
| Help skill `tidy` | #604, #607, #608, #613, #627. Cleanup preserves archived results and respects busy worktrees. Takeover uses recorded confirmation. Explain that a handoff recorded before worktree creation gives cleanup no checkout instance. | fixed here |
| Help skill `ui-review-gate` | #615, #618, #621. Assignment and UI review when the change calls for it. | matches |
| Help skill `update` | #606, #615, #623, #625, #627. Catalog-scoped and non-redundant updates. The upgrade notes are unchanged and already cover the release-stage and auto-gate changes. | matches |
| Help skill `verify` | #605, #613, #618, #621, #622, #625. Require full-suite evidence at the release head. The proof reminder uses the saved stage. | fixed here |
| Help skill `versioning` | #618, #621, #622. Checked release prerequisites and owner go. | fixed here |
| Help map | #599, #600, #608, #609, #612–#615, #617–#623, #625, #627. Test points, recorded quota, memory refusal and output retrieval. Name the stage head source and the reset on a new gate decision. | fixed here |
| Help tips | #607, #613, #619. Recommended assignment approval and writer preview order. Handover advice already matches. | fixed here |
| Help troubleshooting | #600, #604, #606–#608, #612–#617, #621–#623, #625, #627. Explain the memory refusal and version-stage refresh. Quota, run names and Claude companion already covered. Describe what to check for an unknown stage and which decision to record before retrying a denied gate call. | fixed here |
| Setup Check | #599, #600, #604, #607, #608, #613, #614, #616, #622, #623, #625, #627. Describe the run-name tail and log condition, stale holders and output-cutting file evidence. Name the stage head source and retain the merged auto-gate description. | fixed here |
| Upgrade notes | #599, #600, #607, #614, #615, #618, #621, #623, #625, #627. The notes match the release branch. The [changelog](../../CHANGELOG.md) and help document the [head the full suite runs on](../../skills/help/references/map.md), the [move from `/setup roles` to `/setup delegation`](../../skills/help/references/skills/setup.md) and the auto gate's denial count reset on a new decision. | matches |
| Privacy | #600, #604, #607, #608, #614, #616, #620–#623, #625, #627. Add the companion write and backup, the proof hook's stage read and the Codex checker exemption. Document the hosted head lookup. The merged text records in-memory target paths, the denial count and the future checkout hash. | fixed here |
| Host comparison | #600, #604, #607, #618, #621, #622, #625, #627. Correct review and test enforcement, branch gate timing and the away lease's GitHub scope. Name the stage head source, subagent writes after handoff and the same opt-in gate during an away lease. | fixed here |
| Spec index | #598, #559, #609–#611, #614, #618, #620–#622, #625, #627. Index 0.4.1, update the 0.4.0 tag and mark the version-flow and output work implemented. Name the stage head source, shared cap, reset and handoff permissions. | fixed here |
| Changelog 0.4.1 | Screened against all 29 PRs above. The former `Unreleased` entries are under the dated 0.4.1 heading. Add the assignment writer order (#619), ungrouped-entry carry (#621) and release-stage brief validation (#622). Spec-only and test-only changes are recorded above where they add no product behavior. Name the hosted head source (#625) and retain the merged auto-gate entry (#627). The diagram updates (#626) are recorded in the Diagrams section. | fixed here |
| Version flow spec | #625. Defines the hosted branch head and uses unit bases for unit evidence. | matches |
| Route evidence, auto-gate and token-budget specs | #627. Documents the branch decision, cap, checkout lookup, exemptions and future checkout, including the sizes of the two denial messages and notices. | matches |
| `CLAUDE.md` auto-gate rule | #627. Describes the target checkout, memory-only inputs, decision types, cap, reset and notices. | matches |
| Delegation references | #627. Coordinator sessions, delegation mode, dispatch, keep receipt, ledger, modes and route describe the required decision, future checkout and receipt binding. | matches |
| Away lease rules | #627. The opt-in gate keeps its normal decision and limit under a lease. | matches |
| Setup Mode | #627. The opt-in preview describes eligible tools, the decision types, the shared count and notices. | matches |
| `CLAUDE.md` output-hook exception | #614, #620. The owner approved the revised rule on 16/12/2026. It covers host-saved shell output, eight days of savings counters per UTC day and session digest, and unchanged Codex stderr. Part I of the output-cut spec mirrors the rule. | fixed here |
| Phase-0 version rule | #600. Requiring `--missing` for `record.py keep --reason needs-context` is an incompatible change to a documented command. The phase-0 versioning rule would require 0.5.0. The owner kept 0.4.1 on 16/12/2026. The existing upgrade note tells callers which values to supply. | settled by owner |
| Plugin manifests and Claude marketplace | #599, #613, #614, #618. The three manifests report `0.4.1`. They and the Claude marketplace report about 2,400 tokens at session start, using the manifest check’s rounding to hundreds. The token-budget test’s Claude Code profile measures 2,416.75 tokens using decoded characters divided by four. README check D1 passes. | fixed here |

### Diagrams

The light and dark sources merged in #626 have the same labels. Results refer to the merged sources, renders and README descriptions.

| Files | PRs and panel checked | Result |
| --- | --- | --- |
| `afk-mechanism-light.html`, `afk-mechanism-dark.html` | #604, #607. The action flow puts GitHub organization, GraphQL and out-of-repository targets in Tier 3. | fixed in #626 |
| `assignment-matrix-light.html`, `assignment-matrix-dark.html` | #615, #617. Shows review and planning roles with the assignment rows, and skips an exhausted install or Antigravity model pool after a recorded quota finish. | fixed in #626 |
| `away-decision-sequence-light.html`, `away-decision-sequence-dark.html` | #604, #607. The action check and Tier 3 list include GitHub organization, GraphQL and out-of-repository targets. | fixed in #626 |
| `delegation-sequence-light.html`, `delegation-sequence-dark.html` | #604, #607, #608, #613, #616, #618, #621. Shows `start --details`, the run label and log stem, the worker brief rule and unit merges before full-suite proof and version security. | fixed in #626 |
| `host-vs-vibecode-light.html`, `host-vs-vibecode-dark.html` | #618, #621, #622. Shows standalone proof and the version gate for reviewed units, full-suite proof and security. | fixed in #626 |
| `request-to-merge-light.html`, `request-to-merge-dark.html` | #600, #618, #621, #622. Shows the keep-or-handoff routing step and separates standalone checks from reviewed units, the full suite and version security. | fixed in #626 |
| `session-health-light.html`, `session-health-dark.html` | #607, #608, #613, #614, #622, #625. The compact pane shows saved outputs and the saved stage. Takeover checks the stop procedure and confirms the coordinator identity. | fixed in #626 |
| `settings-scopes-light.html`, `settings-scopes-dark.html` | #599, #614, #615, #619, #623. Shows the settings table and separate grants for user output cutting and project review posting. | fixed in #626 |
| `skills-architecture-light.html`, `skills-architecture-dark.html` | #599, #614, #615, #618, #621–#623, #625. Shows the three setup commands, separate grants, output cutting and the release-stage hook and gate. | fixed in #626 |
| Settings scopes and skills architecture, both themes | The project Git row and Git doctor findings are missing from the sources and renders. | open for the release diagram update |
| `task-lifecycle-light.html`, `task-lifecycle-dark.html` | #600, #618, #621, #622, #627. Shows the unit/version split, focused fix loop and cap. The auto-gate summary covers keep or handoff for writes and starts, handoff opening the start, host writes requiring a keep, and up to three denials per decision. The README, help and spec cover the 14-day window and subagent writes. | fixed in #626 |
| `assignment-matrix-*.html`, `delegation-sequence-*.html`, `away-decision-sequence-*.html`, `afk-mechanism-*.html` | [Owner quota exception](owner-quota-exception.md). Routing and dispatch omit the typed turn mark and the named afk grant that a start consumes. | open |

## Deferred to 0.4.2

1. Parallel edits on one branch can spend all three denials at once.
2. A worktree created after its handoff was recorded has no `checkout_instance`, so cleanup never removes it.
3. A submodule or a folder with a stray `.git` makes no gate decision for files inside it.
4. A keep recorded from another repository's folder does not open the edited file's repository. The denial message does not explain the mismatch.
5. A burst of gated calls can cause a keep or handoff to lose the state lock. The denial cap bounds the burst of denials.
6. A future worktree with a missing parent folder stores no checkout ID.
7. Make `merge_check.py` block a commit that no dispatch range or keep covers after a handoff. First make the route evidence check work above 2,000 ledger records and measure its false-positive rate.
