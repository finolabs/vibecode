# Release 0.4.2

Status: released; tagged v0.4.2 on 23/12/2026.

The open gate boxes were not updated at the time of release.

## Why 0.4.2

Version reviews can split across reviewers, with a host subagent as an independent fallback. Routing checks fresh quota and offered models before dispatch. Claude Code compacts in the background, Codex gives one handover reminder, and setup gives Token saver a clearer command.

## Already merged

The nine first-parent pull request merges in `v0.4.1..455d7424` on `dev/v0.4.2`, in landing order.

| PR | Merge | What users see |
| --- | --- | --- |
| #664 | `4753ae26` | All three hosts report the 0.4.2 development build. |
| #665 | `243776de` | Version code reviews can run in parts. Routing refusals name the stage and next action. |
| #666 | `8d070f87` | Grouped units use Tiny or Large. Default approval covers the instruction check when listed. Git setup warns about Claude settings, and compact verification shows lock waits and caps its output. |
| #667 | `c006e0c9` | An independent host subagent can review before an owner exception. |
| #668 | `48fc2f2b` | Fresh Antigravity CLI offer lists filter model picks. |
| #669 | `eb4b733f` | Fresh usable quota precedes no-limits gateways in a row. Unknown settings keys are ignored. Token saver opens with `/setup shorten`. |
| #670 | `066b7910` | Claude Code removes its nudge and setup proposes `autoCompactWindow`. Codex uses one handover band. |
| #671 | `557fab87` | The start gate resolves literal Git `-C` paths. The launcher prints a shared-sandbox notice on stderr before starting the delegate. |
| #673 | `455d7424` | Setup describes user-run configuration in plain terms. Merge-check guidance clarifies when carry applies. |

## Release gate

- [x] Grouped units merged. The full suite passed on CI at `455d7424`. Version code and security reviews approved with deferrable findings only.
- [x] Prepare the dated changelog and all three manifests.
- [x] Close each diagram row with a diagrams pull request or owner deferral. Rows closed by #675.
- [ ] Check the README and final release head, including full-suite evidence and required review coverage.
- [ ] Record owner approval to merge and tag `v0.4.2`.

## Drift review

The table walks each product surface against the nine merges. A dash means the merge changed no behavior described by that surface. A reference to merged guidance means it already matches the implementation.

### #664

| Surface | Result |
| --- | --- |
| README skill table | — |
| README setup table | — |
| README release, install and hook text | Install pin and release version updated here. |
| README diagram alt text and links | — |
| Help per-skill pages | Update guidance is version-neutral. |
| Help map | — |
| Help tips | — |
| Help troubleshooting | — |
| Setup Check | — |
| Upgrade notes | Version entry present. |
| Privacy | — |
| Host comparison | — |
| Other product specs | — |

### #665

| Surface | Result |
| --- | --- |
| README skill table | Review gate still owns routing and review. |
| README setup table | — |
| README release, install and hook text | Added code review parts. |
| README diagram alt text and links | Fixed here. Version code review parts. |
| Help per-skill pages | `review-gate` covers version review and points to split rules. |
| Help map | Merged: review routing and parts. |
| Help tips | — |
| Help troubleshooting | Routing failures still point to review evidence. |
| Setup Check | — |
| Upgrade notes | — |
| Privacy | Existing review ledger fields cover the proof. |
| Host comparison | One version review pass can have several parts. |
| Other product specs | Merged: version flow and review scope. |

### #666

| Surface | Result |
| --- | --- |
| README skill table | Verify and status keep their scope. |
| README setup table | Git preview covers sensitive paths. |
| README release, install and hook text | Gate recovery aligned in the host-role spec. |
| README diagram alt text and links | Fixed here. Setup paths and approvals. |
| Help per-skill pages | `review-gate` and `verify` retain grouped proof. `setup` explains consent. `status` covers savings in the plugin. |
| Help map | Grouped and full checks still apply. |
| Help tips | Grouped checks and Default approval still apply. |
| Help troubleshooting | — |
| Setup Check | Added the Git preview warning for Claude settings. Default consent and test points still apply. |
| Upgrade notes | — |
| Privacy | Merged: listed instruction checks can use Default consent. |
| Host comparison | Grouped units already name Large. |
| Other product specs | Merged: output status and privacy. |

### #667

| Surface | Result |
| --- | --- |
| README skill table | Review gate still owns independent reviews. |
| README setup table | — |
| README release, install and hook text | Added host subagent review. |
| README diagram alt text and links | Fixed here. Independent host subagent fallback. |
| Help per-skill pages | Merged: `delegate` and `review-gate` explain review dispatch. |
| Help map | Merged: subagent fallback. |
| Help tips | — |
| Help troubleshooting | Merged: route to an implementation runner after a denied write. |
| Setup Check | No new hook. |
| Upgrade notes | — |
| Privacy | Ledger and host boundary reviewed. |
| Host comparison | Added the independent host subagent route. |
| Other product specs | Corrected host-role gate command and recovery. |

### #668

| Surface | Result |
| --- | --- |
| README skill table | Delegate still selects the model. |
| README setup table | Quota setup still covers the CLI probe. |
| README release, install and hook text | Added offered models. |
| README diagram alt text and links | Fixed here. Fresh Antigravity offered-model filtering. |
| Help per-skill pages | Added the filter to `delegate`. |
| Help map | No change to quota setup entry. |
| Help tips | — |
| Help troubleshooting | Added the model filter in delegate help. |
| Setup Check | Cached quota report and no-probe behavior still apply. |
| Upgrade notes | — |
| Privacy | Merged: local CLI model listing. |
| Host comparison | Model choice already follows routing. |
| Other product specs | Merged: quota offer source. |

### #669

| Surface | Result |
| --- | --- |
| README skill table | — |
| README setup table | Merged: `shorten`. |
| README release, install and hook text | Added routing, settings and the setup rename. |
| README diagram alt text and links | Fixed here. Fresh usable quota before no-limits gateways, listed Default instruction-check consent and /setup shorten. |
| Help per-skill pages | Merged: `setup` choices. Added quota order to `delegate`. |
| Help map | Merged: Advanced rows and Token saver. |
| Help tips | Commands already use current names. |
| Help troubleshooting | Token saver names already match. |
| Setup Check | Settings reader tolerates added keys. |
| Upgrade notes | Added the new Token saver command. |
| Privacy | Data handling stays within the existing settings and quota scope. |
| Host comparison | Quota and setup summaries still apply. |
| Other product specs | Merged: forward-compatible settings reads. |

### #670

| Surface | Result |
| --- | --- |
| README skill table | Tidy still owns handovers. |
| README setup table | Merged: native thresholds. |
| README release, install and hook text | Added host behavior. The hook table already lists Codex only. |
| README diagram alt text and links | Fixed here. Host compaction behavior and separate Claude Code window approval. |
| Help per-skill pages | Merged: `setup` and `tidy` explain saves and host settings. `update` reads the release notes. |
| Help map | Merged: Codex-only nudge and new preview. |
| Help tips | Merged: save and continue on Codex. |
| Help troubleshooting | Merged: compaction reminder and hook trust. |
| Setup Check | Merged: Codex-only nudge and Claude Code PreCompact. |
| Upgrade notes | Named `autoCompactWindow` in the existing note and kept Codex hook trust. |
| Privacy | Merged: native Claude compaction and Codex state. |
| Host comparison | The host still compacts. |
| Other product specs | Merged: compaction, hook and worker specs. |

### #671

| Surface | Result |
| --- | --- |
| README skill table | Delegate still owns sandboxed dispatch. |
| README setup table | — |
| README release, install and hook text | Added Git `-C` and shared-sandbox notes. |
| README diagram alt text and links | Fixed here. Literal git -C checkout selection. |
| Help per-skill pages | Added sandbox recovery to troubleshooting. `delegate` still points to start rules. |
| Help map | Map points to the gate and wrapper. |
| Help tips | Sandbox tip still describes scope. |
| Help troubleshooting | Added recovery for project settings and worktree refusals. |
| Setup Check | Auto gate coverage remains opt-in. |
| Upgrade notes | — |
| Privacy | Merged: literal Git paths and sandbox scope. |
| Host comparison | The sandbox comparison already describes command-line coverage. |
| Other product specs | Merged: start-of-work and shared-sandbox specs. |

### #673

| Surface | Result |
| --- | --- |
| README skill table | Setup scope still fits. |
| README setup table | Default, Advanced, project and doctor still apply. |
| README release, install and hook text | Existing install and hooks apply. |
| README diagram alt text and links | — |
| Help per-skill pages | `setup` already describes the three entry points. |
| Help map | — |
| Help tips | — |
| Help troubleshooting | — |
| Setup Check | — |
| Upgrade notes | — |
| Privacy | — |
| Host comparison | — |
| Other product specs | Merged: review carry reference. |

### Diagrams

Both themes and the published renders were checked. Keep the linked README descriptions with the corresponding render update.

| Diagram | Merge | Result |
| --- | --- | --- |
| `afk-mechanism` | #665–#673 | Checked. Lease coverage, the exception ladder and the grant sequence still apply. |
| `assignment-matrix` | #667–#669 | Fixed here. Independent host subagent fallback, fresh Antigravity offers and quota before no-limits gateways. |
| `away-decision-sequence` | #667, #671 | Checked. The lease, owner grants and permission checks still apply. |
| `delegation-sequence` | #665, #667–#669 | Fixed here. Version code review parts, host subagent fallback, fresh offers and quota-first picks. |
| `host-vs-vibecode` | #665, #667 | Fixed here. Version code review parts and independent host subagent fallback in the review lane. |
| `request-to-merge` | #665, #667 | Fixed here. Version code review parts and independent host subagent fallback in the review stage. |
| `session-health` | #670 | Fixed here. Claude Code summary guidance and handover restore, one Codex reminder and Antigravity’s compaction stop. |
| `settings-scopes` | #666, #669–#670 | Fixed here. Listed Default instruction-check consent, /setup shorten and separate Claude Code window approval. |
| `skills-architecture` | #665, #667, #669–#670 | Fixed here. Review parts and host subagent routing, /setup shorten and one Codex handover reminder. |
| `task-lifecycle` | #665, #667, #671 | Fixed here. Literal Git -C selects the checkout. Review shows code parts and the independent host subagent route. |

## Deferred to 0.4.3

These items are historical: release 0.4.6 closed them or the owner dropped them on 28/12/2026.

1. Mixed-family version review recording. The review start parser already takes a repeated `--author` per family. Confirm the routed cross-family reviewer can be recorded end to end. Base-merge starts take one family.
2. Clarify the `subagent` agent form wherever review starts are explained. The ledger reference already names it. Routed host subagent reviews use `--coordinator`. The ledger refuses subagent implementation.
3. `quota_family` returns no family for ZCode, so overlap handling marks it against every family.
4. The `agy_model_pattern` copies in `tidy` and `update` read a file outside their skill.
5. `process_cwd_reason` accepts exit 1 from `lsof`.
6. Unknown settings keys are ignored without a notice.
7. A `Small` unit level reads as `Tiny` without a notice.
8. Verify the brief template's final receipt step in a live dispatch. An explicit valid `--ledger-id` is accepted. Omitting it uses the worker dispatch id when available. Passing it alone lacks the required brief, base and head.
