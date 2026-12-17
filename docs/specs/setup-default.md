# Default and Advanced setup and light release units

Status: implemented; for 0.4.1; live setup interviews unverified.

Owner decision, 16/12/2026. This extends [Simple setup](setup-simple.md) and the [version flow](version-flow.md). Existing settings take effect as recorded until the user runs setup and approves changes.

## Setup

`/setup` and `/setup project` ask Default or Advanced. Default shows one screen of the exact changes, programs and files, data read or kept, checks that may stop work and ways to undo the changes. Unavailable features are shown with reasons and stay off. The approval applies only to the screen. A refused writer leaves its part unapplied. The [Default screen](../../skills/setup/references/default.md) lists each setting and the existing writer that saves it.

Default combines the quota probe, load guard, heavy-job gate, instruction check and project progress with balanced model selection, planning by depth and release branches. It enables the shared sandbox and Antigravity compaction stop where supported. It enables auto delegation and the host role gate together only with a usable second agent and an eligible reviewer. A project gets up to four parallel independent runs at 16 GiB of physical memory or less and eight above. Critical and High block, with Medium and Low recorded. The rework limit is three REWORK verdicts, which allows up to two rounds of fixes before asking. The early stop can apply first.

Usage metrics, shorter tool output, same-family security fallback, review posting, afk and the separate auto-merge permission are outside the Default approval. Advanced retains a settings table and separate grants. It also offers a tests-on-request choice. The writer reports “not tested” until the user requests tests. Required repository and hosted checks still apply, and the unit follows Full merge authority.

## Light units

An approved project setting `unit-review` overrides the user's `release_flow.unit_review`. With neither, Full applies. Full keeps the existing review and check behavior, with merges on the owner's go or under auto-merge. Unreadable or unapproved project settings also keep Full. With release branches on, `merge_check.py` uses the exact base commit of the unit to read the root agent context. A standalone `Unit reviews: full` or `Test policy: on request` there, a missing context or an unreadable context keeps Full. The plugin's own repository records Full.

Light counts additions plus deletions against the unit's merge base. The count includes instruction files, code under documentation folders and dependency lists. It excludes documents, tests, lock files and named generated files. Both names of a rename are considered. A binary or submodule change on a counted path makes the unit Large. A path for sign-in, permissions, payments, personal data, migrations or secrets makes a unit Large even at one line. The repository can add patterns in its base agent context, one `Sensitive unit path: <glob>` per line. A writer can raise a level with `Unit review level: Small` or `Unit review level: Large` in the pull request body. Changes that remove or replace a root policy line withhold Light. Drafts are ineligible for `LIGHT UNIT MERGE OK`. Content whose sensitivity is not visible in the path needs agent judgment.

| Level | Changed code lines | Evidence |
| --- | --- | --- |
| Tiny | Up to 50 | Build or syntax check |
| Small | 51 to 500 | One run of the existing affected tests by the writer |
| Large | Above 500 or any sensitive path | That test run and a review of each kind due by content, with security at the version |

Only failed tests rerun within a unit. No new test is required. Where there is no matching test, use the build or syntax check and report “not tested”. Explicit review kinds in the router marker still apply. The merge check needs a receipt for the head or a passed hosted check at that head, along with the counted head reviews due. Its own hosted status is excluded as evidence. Running and failed hosted checks block. The coordinator can merge a light unit pinned to the head named by `LIGHT UNIT MERGE OK` when each review due also passes the independence checks at that head. Host permission rules still apply.

The release-stage script skips `unit-review` for a light unit with no review due and no open findings. A counted `REWORK` with open findings at this or an earlier head withholds `LIGHT UNIT MERGE OK`. Version coverage still counts approvals from reviewed units. Unreviewed commits go to the release head's code reviewer, with a security pass for the whole version and a clean full run at the head. After fixes rerun failed and affected modules, then finish with the required full run. The release pull request waits for the owner's go.
