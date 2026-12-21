# Default and Advanced setup and light release units

Status: implemented; for 0.4.1; live setup interviews unverified.

Owner decision, 16/12/2026. This extends [Simple setup](setup-simple.md) and the [version flow](version-flow.md). Existing settings take effect as recorded until the user runs setup and approves changes.

## Setup

`/setup` and `/setup project` ask Default or Advanced. Default shows one screen of the exact changes, programs and files, data read or kept, checks that may stop work and ways to undo the changes. Unavailable features are shown with reasons and stay off. The approval applies only to the screen. A refused writer leaves its part unapplied. The [Default screen](../../skills/setup/references/default.md) lists each setting and the existing writer that saves it.

Default combines the quota probe, load guard, heavy-job gate, instruction check, Token saver and project progress with balanced model selection, planning by depth and release branches. It enables the shared sandbox and Antigravity compaction stop where supported. It enables auto delegation and the host role gate together only with a usable second agent and an eligible reviewer. A project gets up to four parallel independent runs at 16 GiB of physical memory or less and eight above. Critical and High block, with Medium and Low recorded. The rework limit is three REWORK verdicts, which allows up to two rounds of fixes before asking. The early stop can apply first.

Usage metrics, same-family security fallback, review posting, afk and the separate auto-merge permission are outside the Default approval. Advanced retains a settings table and separate grants. It also offers a tests-on-request choice. The writer reports “not tested” until the user requests tests. Required repository and hosted checks still apply, and the unit follows Full merge authority.

## Grouped units

An approved project setting `unit-review` overrides the user's `release_flow.unit_review`. With neither, or with unreadable or unapproved project settings, Full applies. Full keeps per-unit reviews and merges on the owner's go or under auto-merge. On a release branch the gate reads root instructions at the unit's exact base. `Unit reviews: full`, `Test policy: on request`, missing or unreadable instructions, or a removed or replaced root policy line keep the Full gate. An existing `Sensitive unit path:` line is still read as a policy line for that check.

| Level | Selected by | Evidence |
| --- | --- | --- |
| Tiny | Default | Passing build or syntax check at the unit head |
| Small | `Unit review level: Small` in the body | The writer's affected tests once |
| Large | `Unit review level: Large` in the body on the owner's request | The writer's affected tests and reviews due by content |

Writers run the tests of their changes once during implementation. Parallel worktrees and pull requests can land independently. Optional unit review is brought forward by raising the level in the pull request body. With no matching test, use the build or syntax check and report “not tested”. An explicit review kind in the router marker still applies. The gate excludes its own hosted status and blocks on running or failed hosted checks. With a clean merge and passing head evidence, `LIGHT UNIT MERGE OK` lets the coordinator merge without asking. Counted reviews must be independent and findings resolved before this verdict.

`release_stage.py` sends a ready unit with no review due straight to `unit-merge`. When all units land, run the full suite including end-to-end tests, then one version review pass for code and security. Earlier counted approvals cover their reviewed commits. A fix after review gets only the checks and review of the fix. The release pull request waits for the owner's go.
