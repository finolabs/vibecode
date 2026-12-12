# Core path

Unavailable checks stay unverified; reads grant nothing. Enforcers: scripts, otherwise advisory (agent judgment).

## Machine settings conversion and recovery

Run `python3 -I <this skill folder>/scripts/settings_setup.py check` for source states and classes. On an unconverted install, ask separately whether to move machine settings from `host.md` into the plugin data folder's `settings.json`. Explain the backup, that every host should update first, and that older plugins will treat moved sections as absent. If declined, continue the requested feature's own legacy preview and confirmation.

Before showing settings values or a preview, explain that paths, install labels and machine settings shown in this session enter the host model's context. Offer to run the same commands in the user's terminal. On agreement show `settings_setup.py convert`. A refusal names the area and class. Repair the section before trying again. Only after a yes to the actual preview run `settings_setup.py apply convert --yes <full token>`. Verify the result with `check`: every area reads `source=settings` (or `missing`, which reads defaults) and no `stale section` line remains, so `host.md` holds prose only; `upgrade_state.py settings-file` prints `done` only then. Name any area that fails with its fix path: `ambiguous` (a line conversion does not know, or a value outside its bounds, in that area's section: correct or delete the line, then preview again), `rejected` (a line its own reader already ignores: delete it), `views` (the section cannot move without changing what a reader sees: repair the section, or keep the install unconverted and say so), `stale section` (a moved area written back to `host.md` by hand: its values have no effect; move each value with that feature's `/setup` command and delete the section). An install already converted with nothing stale needs no change: say so and stop. The subsequent feature change needs its own preview and yes.

After conversion use the feature's setup command. For reach, delegate environment, review posting, reviews or instruction check, preview `settings_setup.py set <area> --value '<area JSON>'` and use the same arguments for apply. Start from the current area shown by the reader and change only the requested keys. The manual writer replaces the entire area. Ask each consent question the preview lists separately. Include `--approve <key>` for each affirmative answer, preview again with the same complete area value, then add `--yes <full token>` after approval of that output. A stale preview requires a new preview and yes. For heavy-job limits, preview `settings_setup.py set heavy_jobs.limits --value '{"load":18}'` with the requested numeric fields. For load guard thresholds use `set heavy_jobs.load_guard` with `limit` or `minutes`. Each preserves the other fields. To replace the list of heavy command prefixes, use `set heavy_jobs.gate.commands` with an array of word arrays. Gate and load guard consent each have their own setup step. A missing marker is repaired by the next settings transaction. For the simple feature writers and canonical mode changes, pass the preview's `--token <full token>` alongside the feature's `--yes`.

For recovery, preview `settings_setup.py rollback --to host` for the conversion backup, or use a named settings backup from `state/settings/backups/`. Read the consent changes first. Reconfirm each opt-in, then confirm the final preview and repeat with its approvals and token. A rollback to host keeps current prose. If a stale section contains prose that would be lost, resolve the reported section before trying again. Once recovered, offer conversion again.

## User scope

Find hosts/knowledge base; resolve canonical `host.md` via `scripts/data_root.py`.

1. **Data root.** Show root/source: "Move this plugin’s saved settings and records to another folder?"
Yes: Choose a folder; a separate copy approval precedes any file/pointer change. Nothing is sent.
No: Keep this folder; ask later.
Undo: Use this step to move back.
Choices: "Yes, choose a folder" / "No, keep it here".
Move: absolute/non-git. Preview: `python3 -I <this skill folder>/scripts/data_location.py preview --to <path>`; show files/digest; ask separately: "Copy the saved settings and records to the folder shown?"
Yes: Copy locally, switch the pointer; source kept; nothing sent.
No: Keep the files and location; ask later.
Undo: Switch back to the retained source.
Choices: "Yes, copy and switch" / "No, keep it here".
After yes: `data_location.py apply --to <path> --yes --digest <full 64-hex digest>`. Script checks digest/target; private copy, no symlinks; pointer last, source kept. Invalid pointer blocks consent writes.
Then run `python3 -I <update skill folder>/scripts/update_check.py onboard first` (fresh root only).
2. **Scan.** `references/scan.md`.
3. **Mode/Routing.** `references/mode.md`.
4. **Knowledge base.** Follow `tidy` "Remember or recall" to save judge/date, coordinators/limit/host path with approved access. No new consent. Report write failures.
5. **Read-back.** Nothing that grants something is in it. Both scopes ask:
"Save only the notes shown about this setup?"
Yes: Save shown inert notes at listed local targets; saving sends nothing.
No: Keep notes unchanged; answer later.
Undo: Restore prior notes.
Choices: "Yes, save these notes" / "No, keep current notes".
6. **Report.** Writes, skips, pending items and reasons. After the first result offer instructions (except beginner, before Codex coding), missing companions and doctor. Ask what to build.

For user [release flow](release-flow.md), load on request.

## Project scope

Find git root/context/excludes; [work-tracking.md](work-tracking.md).

1. **Local files.** Ask: "Hide this plugin’s local working files from Git’s untracked-file list?"
Yes: Add .finolabs/ and .orchestration/ to this repository’s local .git/info/exclude; nothing is sent.
No: Keep the list; ask later.
Undo: Remove those entries.
Choices: "Yes, hide these files" / "No, keep the list".
`.gitignore` only on request.
2. **Agent skills block.** Existing context only; offer per file in `AGENTS.md` and `CLAUDE.md` (skip one that imports it):

```markdown
## Agent skills

This repository uses the finolabs-vibecode skills. Routing on: use `coding-router`. <Spec Kit line, when present: use Spec Kit.> <Work-record line, when adopted: use work records.> Pull requests follow `review-gate` "Pull requests"; reviewers may post code, security, docs and UI reviews. Help: `/finolabs-vibecode:help` (Codex `$help`).
```

   Include only the confirmed workflow line, neither when none. `python3 -I <this skill folder>/scripts/instructions_write.py preview --target <file> --content-file <draft> --block "Agent skills"`; show diff/full digest. Ask: "Save these plugin rules for AI sessions in this repository?"
Yes: Save only Agent skills in the shown file with backup; future sessions use their AI provider.
No: Keep the file; ask later.
Undo: Restore the backup.
Choices: "Yes, save the rules" / "No, keep the file".
After yes: `instructions_write.py apply --digest <full digest> --yes`. Read back. Script checks target/digest/expiry; no symlinks; atomic backup/block.
3. **Workflow detection.** Ask: "How does this repository keep its building plan and task progress?"
Description: Choose Spec Kit (plan/task files), work records (goals/evidence), or neither. Undecided keeps notes; choose/correct later. Nothing sent; separate write approval.
Instructions owns Work tracking/open questions.
4. **Read-back and report.** Inert facts; report as user step 6. Ledger and task-file settings: `project` feature (metrics/progress prerequisites).
