# The setup flow in Advanced

The agent passes preview tokens and digests; never ask the user to type them.

`/setup` covers user scope; `/setup project` covers the repo. Scripts enforce writes. Other steps are advisory. After its screen, Default uses only this guide's detection and onboarding steps.

## 1. Detect

Read only; unread facts show "not detected".
User: data root and `host.md` (`data_root.py`), `settings_setup.py check`, `command -v claude codex agy zcode` (starts nothing), `mode.py show`, `matrix_setup.py show` and `recommend` (`--detected` until scan saved; `matrix.md`), host compaction setting, `command -v srt`, `setup_features.py show` (recorded answers and declines).
Project: git root, default branch, `origin`, `.github/workflows` (names only), `git_setup.py report`, instruction files and their Agent skills block, `work-tracking.md`, `checks_setup.py show`, `project_progress.py settings --show release`, `parallel_slots.py check-config`, `auto_merge.py state --repo <owner/name>`; `checks_setup.py detect` only when the checks row is in play, never for `/setup release` (its argv is the checks row); with saved inventory, `matrix_setup.py show` and `setup_features.py show`; else rows that need helpers say "run /setup first". Never the scan: no helper program starts and no data folder is created before an answer.

## 2. Table

Columns: Setting, Recommended, Why or source, Saved in. Keep saved values; reshow edits. Last row: grant state only.

| User row | Recommended from | Writer |
| --- | --- | --- |
| Data folder | keep current | none; move: G1 |
| Settings storage | `settings.json` on fresh install; else recorded | `machine-settings.md` "Convert" |
| Helpers and models | scan; tier-table ids unverified against the account | `agent_scan.py` (`scan.md`) |
| Assignment, review roles, plan, advisor; cost against quality | Keep saved routing; first assignment uses `matrix_setup.py recommend`, Default `recommend --default`. Helpers receive briefs and repo files through their providers | `matrix_setup.py` (`matrix.md`) |
| Delegation mode, coding guide | recorded, else `suggest`, on | `mode.py set` (`mode.md`) |
| Host config: helper start and reach | scan; unknown commands stay open | `features/delegation.md` |
| Runtime settings passed to helpers | as recorded; given names are listed, not saved | none; a new name is G4 |
| Compaction | Native threshold and Codex handover band | Preview for its own approval: [Compaction](features/compaction.md). |
| Release branch and unit review defaults | recorded, else off and full | `release-flow.md`, `features/release.md` |
| Rework limit; blocking findings | recorded; show current review rules | `features/delegation.md`; review briefs |
| Check lists | recorded or off (`features/verify.md`) | `settings_setup.py set checks` |
| Companions | missing (`companions.md`): print install lines | nothing stored |
| Instruction files | presence; "no draft now" | none; `instructions/procedure.md` on request |
| Setup notes | inert facts, through the access the user's instructions approve (`tidy`) | that store; report a failed write |

| Project row | Recommended from | Writer |
| --- | --- | --- |
| Git | local excludes/config, shared ignore removals, hook repair | [Git setup](features/git.md) |
| Agent skills block | `AGENTS.md` (`CLAUDE.md` keeps import) or lone `CLAUDE.md`. Show block and current text | `instructions_write.py` (below) |
| Workflow | detected; ask "How does this repository keep its building plan and task progress?" only when two fit | the block's line |
| Checks; local receipt | `checks_setup.py detect`; on without hosted CI; no row with Check lists on | `features/verify.md` |
| Parallel runs; family caps | 3; none | `project_progress.py settings` (`features/delegation.md`) |
| Ledger link; task file | newest tasks file; pending without metrics consent | `features/project.md` |
| Test policy; release branch; unit reviews | deferred tests on; release branch off unless found; reviews full unless set | `features/release.md`, `release-flow.md` |
| Release scale | repo evidence for scale and review stance | `features/project.md` first; `features/release.md` each new release branch |
| Auto-merge | read-only, shown only when on | none |

Agent skills block, with only the confirmed workflow line, neither when none:

```markdown
## Agent skills

This repository uses the finolabs-vibecode skills. Routing on: use `coding-router`. In `auto`, the host builds context, writes specs and ordinary Markdown (including plans and tasks), routes and accepts. Delegate long documents, code, tests, reviews, fixes, audio, video, HTML and office files. For a minor office edit, the host gets at most two calls per turn for one existing file or to place one finished file by plain `cp` or `mv`. If no usable agent, seek approval for one task in that turn. Follow `delegate` "Keep or hand off" before writes, branches or worktrees. One PR per unit (`commit-messages` "Branches"). <Spec Kit line, when present: use Spec Kit.> <Work-record line, when adopted: use work records.> Pull requests follow `review-gate` "Pull requests". Help: `/finolabs-vibecode:help` (Codex `$help`).

On Claude Code with the probe on, a typed `/delegate` is the owner's quota exception for the install they allow that turn.

Read the release scale before planning (`coding-router` "Proportion").
```

Writer: `instructions_write.py --target <file> --content-file <draft> --block "Agent skills"`: preview, then `apply --digest <full digest> --yes`; read back.

## 3. One approval

Use `features/git.md` for separate Advanced Git approvals. Show other rows' exact values read-only; no writer preview runs before the yes. Ask once: "Save the settings shown?"
Yes: Scan each present helper's `--version`; each row's writer saves it where listed, with backups; nothing is sent or granted.
No: Save and record nothing; still ask the grants below.
Undo: each writer's backup or removal preview.
Choices: "Yes, save these settings" / "No, keep current settings".
User scope, fresh data root: right before the first approved write, the table's or a later grant's, run `update_check.py onboard first` (in `update`).
One yes covers only the exact values shown. In table order (storage first; matrix after scan; checks after Git; receipt after checks), each writer previews, compares with the value shown and applies only a match using its own token or digest; `project_progress.py settings` has no preview. One that differs, changes, expires or is refused needs a new yes; others stand.

## 4. Grants

In grant order, use each home's wording and preview for one neutral question only when it can work here and no answer is recorded (a recorded decline counts). An old word or a sentence that names a grant opens it even when answered.

| # | Grant | Asked when | Home |
| --- | --- | --- | --- |
| G1 | Move data root; copy records | user changes row | below |
| G2, G3 | `auto` mode; auto gate | `auto` requested; effective `auto` | `mode.md` |
| G4 | Each new runtime variable's value | user names one | `features/delegation.md` |
| G6, G7 | Load guard; heavy-job gate | macOS or Linux; Claude Code | `load-guard.md`, `heavy-gate.md` |
| G8, G9 | Shared sandbox; Claude dispatch permissions and auto mode rule (separate approvals in Advanced) | macOS with `srt` | `sandbox.md` |
| G10 | Instruction check | always | `features/instruction-check.md` |
| G13 | Quota probe | helper family present | `features/quota.md` |
| G14, G15 | Usage metrics; Antigravity hook | always; Antigravity and metrics on | `features/metrics.md` |
| G16, G17 | Context reading; compaction stop | on request; Antigravity present | `features/compaction.md` |
| G18 to G20 | afk permissions, native rules, excerpts | on request | `features/afk.md` |
| G26 | Development build | on request | `release-flow.md` |
| G22 | Each instruction file write | after requested draft | `instructions/procedure.md` |
| G28 | Token saver; Antigravity hook | converted install | `features/output.md` |
| G27 | Auto-merge | in Default; else request only | `features/auto-merge.md` |

`/setup project` asks: G5 Antigravity test command (per detected command; `features/delegation.md`), G11 review posting (per family with a review role; `features/review-posting.md`), then G12 same-family fallback (`security-fallback.md`), G24 on GitHub with checks and no workflow (`features/verify.md`), and on request G21 (`afk-project.md`), G23/G24 (`features/verify.md`), G25 (`features/release.md`), G26 (`release-flow.md`) and G27 (`features/auto-merge.md`) for this repository.

**G1.** Ask: "Move this plugin’s saved settings and records to another folder?"
Yes: Choose a folder; a second approval precedes copying. Nothing is sent.
No: Keep this folder; ask later.
Undo: Move back here.
Choices: "Yes, choose a folder" / "No, keep it here".
Use an absolute path outside Git. Preview `data_location.py preview --to <path>`; show files and digest. Ask separately: "Copy the saved settings and records to the folder shown?"
Yes: Copy locally, switch pointer; source kept; nothing sent.
No: Keep files and location; ask later.
Undo: Switch back to retained source.
Choices: "Yes, copy and switch" / "No, keep it here".
After yes: `data_location.py apply --to <path> --yes --digest <full digest>`.
Keep project `settings.json` in place and the data-location pointer (`root.json`). After verifying the move, only old copies of previewed files may be cleaned up.

## 5. Report

Written, refused, skipped, open. Print missing companions' install lines; offer `/setup doctor`. In user scope say: "To adopt the review gate in a repository, run `/setup project` there."

## Conversion and recovery

Unconverted installs with records use each feature's legacy preview. `/setup doctor` offers `convert` and `rollback`. After yes, read the matching [Convert](machine-settings.md#convert) first.
