# The setup flow in Advanced

The agent passes preview tokens and digests itself; never ask the user to type one.

`/setup` covers user scope, `/setup project` the current repo. Scripts enforce writes. Other steps are advisory. After its screen, Default uses only this guide's named detection and onboarding steps.

## 1. Detect

Read only; an unread fact shows "not detected".
User: data root and `host.md` (`data_root.py`), `settings_setup.py check`, `command -v claude codex agy zcode` (starts nothing), `mode.py show`, `matrix_setup.py show` and `recommend` (`--detected` while no scan is saved; `matrix.md`), the host's compaction setting, `command -v srt`, `setup_features.py show` (recorded answers and declines).
Project: git root, default branch, `origin`, `.github/workflows` (names only), `git_setup.py report`, instruction files and their Agent skills block, `work-tracking.md`, `checks_setup.py show`, `project_progress.py settings --show release`, `parallel_slots.py check-config`, `auto_merge.py state --repo <owner/name>`; `checks_setup.py detect` only when the checks row is in play, never for `/setup release` (its argv is the checks row); with a saved inventory, `matrix_setup.py show` and `setup_features.py show`, else rows that need helpers say "run /setup first". Never the scan: no helper program starts and no data folder is created before an answer.

## 2. Table

Columns: Setting, Recommended, Why or source, Saved in. Keep saved values. Reshow edits. Last row: grant state only.

| User row | Recommended from | Writer |
| --- | --- | --- |
| Data folder | keep current | none; moving: G1 |
| Settings storage | `settings.json` on a fresh install; else as recorded | `machine-settings.md` "Convert" |
| Helpers and models | scan; tier-table ids, unverified against the account | `agent_scan.py` (`scan.md`) |
| Assignment, review roles, plan, advisor; cost against quality | Keep saved routing; a first assignment uses `matrix_setup.py recommend`, Default `recommend --default`. Helpers later receive task briefs and repository files through their providers | `matrix_setup.py` (`matrix.md`) |
| Delegation mode, coding guide | recorded, else `suggest`, on | `mode.py set` (`mode.md`) |
| Host config: how helpers start and reach | scan; unknown commands stay open | `features/delegation.md` |
| Runtime settings passed to helpers | as recorded; names given are listed, not saved | none; a new name is G4 |
| Compaction | Native threshold and Codex handover band | Show the preview for its own approval in [Compaction](features/compaction.md). |
| Release branch and unit review defaults | recorded, else off and full | `release-flow.md`, `features/release.md` |
| Rework limit; blocking findings | recorded; show the current review rules | `features/delegation.md`; review briefs |
| Companions | missing ones (`companions.md`): install lines printed | nothing stored |
| Instruction files | presence; "no draft now" | none; `instructions/procedure.md` on request |
| Setup notes | inert facts, through the access the user's instructions approve (`tidy`) | that store; report a failed write |

| Project row | Recommended from | Writer |
| --- | --- | --- |
| Git | local excludes and config, shared ignore removals and hook repair | [Git setup](features/git.md) |
| Agent skills block | Use `AGENTS.md` (`CLAUDE.md` keeps import) or lone `CLAUDE.md`. Show block and current text | `instructions_write.py` (below) |
| Workflow | detected; ask "How does this repository keep its building plan and task progress?" only when two fit | the block's line |
| Checks; local receipt; merge-tree budget | `checks_setup.py detect`; on without hosted CI; off unless the user names a budget check | `features/verify.md` |
| Parallel runs; family caps | 3; none | `project_progress.py settings` (`features/delegation.md`) |
| Ledger link; task file | newest tasks file; pending without metrics consent | `features/project.md` |
| Test policy; release branch; unit reviews | deferred tests on; release branch off unless found; unit reviews full unless set | `features/release.md`, `release-flow.md` |
| Release scale | repository evidence for scale and review stance | `features/project.md` first, `features/release.md` on each new release branch |
| Auto-merge | read-only, shown only when on | none |

Agent skills block, with only the confirmed workflow line, neither when none:

```markdown
## Agent skills

This repository uses the finolabs-vibecode skills. Routing on: use `coding-router`. In `auto`, the host builds context, writes specs and ordinary Markdown (including plans and tasks), routes and accepts. Delegate long documents, code, tests, reviews, fixes, audio, video, HTML and office files. For a minor office edit, the host gets at most two calls per turn for one existing file or to place one finished file by plain `cp` or `mv`. If no usable agent, seek approval for one task in that turn. Follow `delegate` "Keep or hand off" before writes, branches or worktrees. One PR per unit (`commit-messages` "Branches"). <Spec Kit line, when present: use Spec Kit.> <Work-record line, when adopted: use work records.> Pull requests follow `review-gate` "Pull requests". Help: `/finolabs-vibecode:help` (Codex `$help`).

On Claude Code with the probe on, a typed `/delegate` is the owner's quota exception for the install they allow that turn.

Read the release scale before planning (`coding-router` "Proportion").
```

Writer: `instructions_write.py` with `--target <file> --content-file <draft> --block "Agent skills"`: preview, then `apply --digest <full digest> --yes`; read back.

## 3. One approval

Use `features/git.md` for separate Advanced Git approvals. Show other rows' exact values read-only so no writer preview runs before the yes. Ask once: "Save the settings shown?"
Yes: The scan reads each present helper's `--version`; each row's own writer saves it at the listed place, with backups; nothing is sent or granted.
No: Save and record nothing; the grants below are still asked.
Undo: Each writer's backup or removal preview.
Choices: "Yes, save these settings" / "No, keep current settings".
User scope, fresh data root: right before the first approved write, the table's or a later grant's, run `update_check.py onboard first` (in `update`).
One yes covers only the exact values shown. Then, in table order (storage first; matrix after scan; checks after Git; receipt and merge-tree after checks), each writer previews, compares with the value shown and applies only an equal one with its own token or digest; `project_progress.py settings` has no preview. One that differs, changes, expires or is refused needs a new yes; others stand.

## 4. Grants

In grant order, use each home's wording and preview to ask one neutral question, only when it can work here and no answer is recorded (a recorded decline counts). An old word or a sentence that names a grant opens it even when answered.

| # | Grant | Asked when | Home |
| --- | --- | --- | --- |
| G1 | Move the data root; copy records | the user changes that row | below |
| G2, G3 | `auto` mode; auto gate | `auto` requested; effective `auto` | `mode.md` |
| G4 | Each new runtime variable's value | the user names one | `features/delegation.md` |
| G6, G7 | Load guard; heavy-job gate | macOS or Linux; Claude Code | `load-guard.md`, `heavy-gate.md` |
| G8, G9 | Shared sandbox; Claude dispatch permissions (a separate approval in Advanced) | macOS with `srt` | `sandbox.md` |
| G10 | Instruction check | always | `features/instruction-check.md` |
| G13 | Quota probe | a helper family present | `features/quota.md` |
| G14, G15 | Usage metrics; Antigravity hook | always; Antigravity and metrics on | `features/metrics.md` |
| G16, G17 | Context reading; compaction stop | on request; Antigravity present | `features/compaction.md` |
| G18 to G20 | afk permissions, native rules, excerpts | on request | `features/afk.md` |
| G26 | Development build | on request | `release-flow.md` |
| G22 | Each instruction file write | after a requested draft | `instructions/procedure.md` |
| G28 | Token saver; Antigravity hook | a converted install | `features/output.md` |
| G27 | Auto-merge | in Default; else request only | `features/auto-merge.md` |

`/setup project` asks: G5 Antigravity test command (per detected command; `features/delegation.md`), G11 review posting (per family with a review role; `features/review-posting.md`), then G12 same-family fallback (`security-fallback.md`), G24 on GitHub with checks and no workflow (`features/verify.md`), and on request G21 (`afk-project.md`), G23/G24 (`features/verify.md`), G25 (`features/release.md`), G26 (`release-flow.md`) and G27 (`features/auto-merge.md`) for this repository.

**G1.** Ask: "Move this plugin’s saved settings and records to another folder?"
Yes: Choose a folder; a second approval precedes any copy. Nothing is sent.
No: Keep this folder; ask later.
Undo: Move back here.
Choices: "Yes, choose a folder" / "No, keep it here".
Absolute path outside Git. Preview `data_location.py preview --to <path>`; show files and digest. Ask separately: "Copy the saved settings and records to the folder shown?"
Yes: Copy locally, switch the pointer; source kept; nothing sent.
No: Keep the files and location; ask later.
Undo: Switch back to the retained source.
Choices: "Yes, copy and switch" / "No, keep it here".
After yes: `data_location.py apply --to <path> --yes --digest <full digest>`.
Keep any project `settings.json` at its original location and keep the data-location pointer (`root.json`). After verifying the move, only the old copies of the files listed in the preview are eligible for cleanup.

## 5. Report

Written, refused, skipped, open. Print missing companions' install lines, offer `/setup doctor`; in user scope say: "To adopt the review gate in a repository, run `/setup project` there."

## Conversion and recovery

Unconverted installs with records use each feature's legacy preview. `/setup doctor` offers `convert` and `rollback`. After a yes, read the matching [Convert](machine-settings.md#convert) section first.
