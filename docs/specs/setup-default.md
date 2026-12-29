# Default and Advanced setup and light release units

Status: implemented; for 0.4.1; live setup interviews unverified.

Owner decision, 16/12/2026. This extends [Simple setup](setup-simple.md) and the [version flow](version-flow.md). Existing settings take effect as recorded until the user runs setup and approves changes.

## Setup

`/setup` and `/setup project` ask Default or Advanced. Default shows one screen of the exact changes, programs and files, data read or kept, checks that may stop work and ways to undo the changes. Unavailable features are shown with reasons and stay off. The approval applies only to the screen. A refused writer leaves its part unapplied. The [Default screen](../../skills/setup/references/default.md) lists each setting and the existing writer that saves it.

Default combines the quota probe, load guard, heavy-job gate, instruction check, Token saver and project progress with balanced model selection, planning by depth and release branches. It enables the shared sandbox with Claude Code dispatch permissions, the auto mode rule for each listed Claude Code install except a gateway (available only when setup runs from a protected installed release), and Antigravity compaction stop where supported. It enables auto delegation and the host role gate together only with a usable second agent and an eligible reviewer. A project gets up to four parallel independent runs at 16 GiB of physical memory or less and eight above. Critical and High block, with Medium and Low recorded. The rework limit is three REWORK verdicts, which allows up to two rounds of fixes before asking. The early stop can apply first.

Since 0.4.4 the same approval covers auto-merge into the default branch, review posting, the same-family security fallback and the afk permissions when the screen lists them ([Default means fast, cheap and autonomous](default-autonomy.md); owner decision, 26/12/2026, replacing the decision of 16/12/2026 that left them to Advanced). Auto-merge and the fallback need a second model family that can review. Usage metrics stay outside it, and an afk lease starts only when the user types it. Advanced retains a settings table and separate grants. It also offers a tests-on-request choice. The writer reports “not tested” until the user requests tests. Required repository and hosted checks still apply, and the unit follows Full merge authority.

## Grouped units

An approved project setting `unit-review` overrides the user's `release_flow.unit_review`. With neither, or with unreadable or unapproved project settings, Full applies. Full keeps per-unit reviews and merges on the owner's go or under auto-merge. On a release branch the gate reads root instructions at the unit's exact base. `Unit reviews: full`, `Test policy: on request`, missing or unreadable instructions, or a removed or replaced root policy line keep the Full gate. An existing `Sensitive unit path:` line is still read as a policy line for that check.

Writers test their changes once. Grouped units need a clean merge and a passed build or syntax check. On the owner's request, add `Unit review level: Large` to bring reviews due by content forward. Explicit added review kinds still apply. Running or failed hosted checks block. `LIGHT UNIT MERGE OK` permits merging without asking the owner.

`release_stage.py` sends a ready unit with no review due straight to `unit-merge`. When all units land, run the full suite including end-to-end tests, then one version review pass for code and security. Earlier counted approvals cover their reviewed commits. A fix after review gets focused checks and review. After the last fix, rerun the full suite at the final head before `main`. The release pull request merges on the owner's go or under auto-merge.
