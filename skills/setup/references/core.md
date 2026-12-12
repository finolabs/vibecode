# Core path

Unavailable checks are unverified. Reads grant nothing. Scripts enforce writes; other steps are advisory (agent judgment).

## Machine settings conversion and recovery

Run `python3 -I <this skill folder>/scripts/settings_setup.py check` for source states and classes. If unconverted, separately offer moving `host.md` settings to the data folder's `settings.json`. Explain the backup, update every host first, and older plugins see moved sections as absent. On decline, use the requested feature's legacy preview and confirmation.

On acceptance, before preview or apply, read [Convert](machine-settings.md#convert). For converted writes or rollback, use its matching section. Feature changes need their own preview and yes.

## User scope

Find hosts and knowledge base. Resolve canonical `host.md` via `scripts/data_root.py`.

1. **Data root.** Show root/source: "Move this plugin’s saved settings and records to another folder?"
Yes: Choose a folder; a separate copy approval precedes any file/pointer change. Nothing is sent.
No: Keep this folder; ask later.
Undo: Use this step to move back.
Choices: "Yes, choose a folder" / "No, keep it here".
Absolute path outside Git. Preview `python3 -I <this skill folder>/scripts/data_location.py preview --to <path>`. Show files and digest. Ask separately: "Copy the saved settings and records to the folder shown?"
Yes: Copy locally, switch the pointer; source kept; nothing sent.
No: Keep the files and location; ask later.
Undo: Switch back to the retained source.
Choices: "Yes, copy and switch" / "No, keep it here".
After yes: `data_location.py apply --to <path> --yes --digest <full 64-hex digest>`. Script checks digest/target, copies privately without links, switches pointer last. Invalid pointer blocks consent writes.
Then run `python3 -I <update skill folder>/scripts/update_check.py onboard first` (fresh root only).
2. **Scan.** `references/scan.md`.
3. **Mode/Routing.** `references/mode.md`.
4. **Knowledge base.** Save judge/date, coordinators/limit/host path through the access those instructions approve; follow `tidy` "Remember or recall". It asks nothing new; no consent row; report any write that failed.
5. **Read-back.** Nothing that grants something is in it. Ask in both scopes:
"Save only the notes shown about this setup?"
Yes: Save shown inert notes at listed local targets; saving sends nothing.
No: Keep notes unchanged; answer later.
Undo: Restore prior notes.
Choices: "Yes, save these notes" / "No, keep current notes".
6. **Report.** Writes, skips, pending and reasons. After your first result, offer instructions before Codex coding (skip for beginner), missing-companion reminders and `/setup doctor`. Ask what to build.

## Project scope

Find git root/context/excludes; [work-tracking.md](work-tracking.md).

1. **Local files.** Ask: "Hide this plugin’s local working files from Git’s untracked-file list?"
Yes: Add .finolabs/ and .orchestration/ to this repository’s local .git/info/exclude; nothing is sent.
No: Keep the list; ask later.
Undo: Remove those entries.
Choices: "Yes, hide these files" / "No, keep the list".
`.gitignore` only on request.
2. **Agent skills block.** Offer or refresh in `AGENTS.md` or `CLAUDE.md` (skip importers):

```markdown
## Agent skills

This repository uses the finolabs-vibecode skills. Routing on: use `coding-router`. In mode `auto`, use `delegate` "Keep or hand off" per task before writes, branches or worktrees. One PR per unit (`commit-messages` "Branches"). <Spec Kit line, when present: use Spec Kit.> <Work-record line, when adopted: use work records.> Pull requests follow `review-gate` "Pull requests"; reviewers may post code, security, docs and UI reviews. Help: `/finolabs-vibecode:help` (Codex `$help`).
```

   Include only the confirmed workflow line, neither when none. `python3 -I <this skill folder>/scripts/instructions_write.py preview --target <file> --content-file <draft> --block "Agent skills"`; show diff/full digest. Ask: "Save these plugin rules for AI sessions in this repository?"
Yes: Save only Agent skills in the shown file with backup; future sessions use their AI provider.
No: Keep the file; ask later.
Undo: Restore the backup.
Choices: "Yes, save the rules" / "No, keep the file".
After yes: `instructions_write.py apply --digest <full digest> --yes`. Read back. It checks target, digest, expiry; rejects symlinks, writes both atomically.
3. **Workflow detection.** Ask: "How does this repository keep its building plan and task progress?"
Description: Spec Kit (plan/task files), work records (goals/evidence), or neither. If undecided, keep notes and choose or correct later. Nothing sent; approve writes separately.
Instructions owns Work tracking/open questions.
4. **Read-back and report.** Inert facts; report as user step 6. Ledger and task-file settings: `project` feature (metrics/progress prerequisites).
