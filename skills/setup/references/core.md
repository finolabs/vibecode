# The setup flow

`/setup` runs it for user scope, `/setup project` for the working folder's repository. Reads grant nothing. Scripts enforce writes; the rest is advisory (agent judgment).

## 1. Detect

Read only; an unread fact shows "not detected", never a guess.
User: the data root and `host.md` (`data_root.py`), `settings_setup.py check`, the scan preview (`scan.md`: runs each present program's `--version`, creates nothing), `mode.py show`, `matrix_setup.py show` and `recommend` (`--detected` while no scan is saved; `matrix.md`), the host's compaction setting, `command -v srt`, `setup_features.py show` (recorded answers and declines).
Project: git root, default branch, `origin`, `.github/workflows` (names only), `.git/info/exclude`, instruction files and their Agent skills block, `work-tracking.md`, `checks_setup.py show`, `project_progress.py settings --show release`, `parallel_slots.py check-config`; `checks_setup.py detect` only when the checks row is in play, never for `/setup release` (its argv is the checks row); with a saved inventory, `matrix_setup.py show` and `setup_features.py show`, else rows that need helpers say "run /setup first". Never the scan: no helper program starts and no data folder is created before an answer.

## 2. Table

Columns: Setting, Recommended, Why or source, Saved in. A recorded value is shown and kept. Rows change by sentence; reshow the table. A last row shows grant state, never a choice.

| User row | Recommended from | Writer |
| --- | --- | --- |
| Data folder | keep current | none; moving it is G1 |
| Settings storage | `settings.json` on a fresh install; else as recorded | `machine-settings.md` "Convert" |
| Helpers and models | scan; tier-table ids, unverified against the account | `agent_scan.py` (`scan.md`) |
| Assignment, review roles, plan, advisor; cost against quality | `matrix_setup.py recommend`; `balanced`. Helpers later receive task briefs and repository files through their providers | `matrix_setup.py` (`matrix.md`) |
| Delegation mode, coding guide | recorded, else `suggest`, on | `mode.py set` (`mode.md`) |
| Host config: how helpers start and reach | scan; unknown commands stay open | `features/delegation.md` |
| Runtime settings passed to helpers | as recorded; names the user gives are listed, not saved | none; each new name is G4 |
| Compaction threshold; reminder bands | the host's own (`auto`) when none is set; 85% and 95% | `compaction-details.md` |
| Release branch default | off | `release-flow.md` |
| Companions | missing ones (`companions.md`): install lines printed | nothing stored |
| Instruction files | presence; "no draft now" | none; a sentence opens `instructions/procedure.md` |
| Setup notes | inert facts, through the access the user's instructions approve (`tidy`) | that store; report a failed write |

| Project row | Recommended from | Writer |
| --- | --- | --- |
| Hide `.finolabs/` and `.orchestration/` from Git | yes when absent from `.git/info/exclude` | that file; `.gitignore` only on request |
| Agent skills block | add or refresh in `AGENTS.md` or `CLAUDE.md` (skip importers); diff and digest shown | `instructions_write.py` (below) |
| Workflow | detected; ask "How does this repository keep its building plan and task progress?" only when two fit | the block's line |
| Checks; local receipt; merge-tree budget | `checks_setup.py detect`; on without hosted CI; off unless the user names a budget check | `features/verify.md` |
| Parallel runs; family caps | 3; none | `project_progress.py settings` (`features/delegation.md`) |
| Ledger link; task file | newest tasks file; pending without metrics consent | `features/project.md` |
| Deferred tests; release branch | on; off unless one is found | `features/release.md`, `release-flow.md` |
| Auto-merge | read-only, shown only when on | none |

Agent skills block, with only the confirmed workflow line, neither when none:

```markdown
## Agent skills

This repository uses the finolabs-vibecode skills. Routing on: use `coding-router`. In mode `auto`, use `delegate` "Keep or hand off" per task before writes, branches or worktrees. One PR per unit (`commit-messages` "Branches"). <Spec Kit line, when present: use Spec Kit.> <Work-record line, when adopted: use work records.> Pull requests follow `review-gate` "Pull requests"; reviewers may post code, security, docs and UI reviews. Help: `/finolabs-vibecode:help` (Codex `$help`).
```

Preview with `instructions_write.py preview --target <file> --content-file <draft> --block "Agent skills"`; apply with `apply --digest <full digest> --yes` and read back.

## 3. One approval

Show each changed row's exact value, with its dry run where one can run. Then ask once: "Save the settings shown?"
Yes: Each shown row is saved by its own writer at the listed place, with backups; saving sends nothing and grants nothing.
No: Save and record nothing; the grants below are still asked.
Undo: Each writer's backup or removal preview.
Choices: "Yes, save these settings" / "No, keep current settings".
User scope, fresh data root: right before the first approved write, the table's or a later grant's, run `update_check.py onboard first` (in `update`).
One yes covers only the exact values shown; each writer still applies with its own token or digest. Save in table order. A row that depends on an earlier save (all after storage; matrix after scan; checks after hiding files, first previewed then; receipt and merge-tree after checks) previews again then and applies only an equal value; `project_progress.py settings` has no preview. One that differs, changes, expires or is refused needs a new yes for that row; others stand.

## 4. Grants

One neutral question each, in this order, only when it can work here and no answer is recorded (a recorded decline counts). Each keeps its question, preview and wording in its home and is never a row choice. An old word or a sentence that names a grant opens it even when answered.

| # | Grant | Asked when | Home |
| --- | --- | --- | --- |
| G1 | Move the data root; copy records | the user changes that row | below |
| G2, G3 | `auto` mode; auto gate | `auto` requested; effective `auto` | `mode.md` |
| G4 | Each new runtime variable's value | the user names one | `features/delegation.md` |
| G6, G7 | Load guard; heavy-job gate | macOS or Linux; Claude Code | `load-guard.md`, `heavy-gate.md` |
| G8, G9 | Shared sandbox; dispatch permissions | macOS with `srt` | `sandbox.md` |
| G10 | Instruction check | always | `features/roles.md` |
| G13 | Quota probe | a helper family present | `features/quota.md` |
| G14, G15 | Usage metrics; Antigravity hook | always; Antigravity and metrics on | `features/metrics.md` |
| G16, G17 | Context reading; compaction stop | on request; Antigravity present | `features/compaction.md` |
| G18 to G20 | afk permissions, native rules, excerpts | on request | `features/afk.md` |
| G26 | Development build | on request | `release-flow.md` |
| G22 | Each instruction file write | after a requested draft | `instructions/procedure.md` |
| G27 | Auto-merge | request only; never offered | `features/auto-merge.md` |

`/setup project` asks: G5 Antigravity test command (per detected command; `features/delegation.md`), G11 review posting (per family with a review role; `features/roles.md`), then G12 same-family fallback (`security-fallback.md`), G24 on GitHub with checks and no workflow (`features/verify.md`), and on request G21 (`afk-project.md`), G23, G24, G25 (`features/release.md`), G26 and G27 for this repository.

**G1.** Ask: "Move this plugin’s saved settings and records to another folder?"
Yes: Choose a folder; a second approval precedes any copy. Nothing is sent.
No: Keep this folder; ask later.
Undo: Use this step to move back.
Choices: "Yes, choose a folder" / "No, keep it here".
Absolute path outside Git. Preview `data_location.py preview --to <path>`; show files and digest. Ask separately: "Copy the saved settings and records to the folder shown?"
Yes: Copy locally, switch the pointer; source kept; nothing sent.
No: Keep the files and location; ask later.
Undo: Switch back to the retained source.
Choices: "Yes, copy and switch" / "No, keep it here".
After yes: `data_location.py apply --to <path> --yes --digest <full digest>`. An invalid pointer blocks consent writes.

## 5. Report

Written, refused, skipped, open, next. Print missing companions' install lines, offer `/setup doctor`, and in user scope say: "To adopt the review gate in a repository, run `/setup project` there." Ask what to build.

## Conversion and recovery

On an unconverted install with records, writes use each feature's legacy preview. `/setup doctor` offers conversion (`convert`) and recovery (`rollback`); on acceptance, before preview or apply, read [Convert](machine-settings.md#convert) or its section for converted writes or rollback.
