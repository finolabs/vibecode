# Scan agents (`/setup scan`)

Script: preview and atomic section-only writes, no symlinks. Use `interview.md` (advisory): neutral Yes and No, neither preselected nor recommended. Defaults, timeouts and auto-selection never count.

1. Run `python3 -I <this skill folder>/scripts/agent_scan.py --host <claude|codex|antigravity|zcode>` (ask host if unknown). Checks PATH, `--version` (no shell, 3s), canonical config/cache. Shows root, source, quota times and pools. No network or probe. Read refusals at exit 0. Versions prove no access. Quota fresh: measured <= now < every reset. User wins.
2. Show coordinator/all rows (absent too). `Proposed` ids come from the `delegate` tier table: say they are unverified against the account. Ask for full ids (free text) only for a present family still `unverified`, or on a user edit (quoted `--models '<family>=<ids>'`, preview again) or refresh (`--refresh-models`).
3. Ask: "Save this list of AI helpers and models for future tasks?"
Yes: Save the shown agents inventory in the previewed location; nothing sent.
No: Keep saved list; ask later.
Undo: Approve a rescan or restore prior section.
Choices: "Yes, save it" / "No, keep it unchanged".
After clear yes rerun the accepted preview's arguments with `--yes --digest <Digest prefix, 8+ hex>`; mismatch writes nothing. Writes canonical inventory with coordinator: `agents` in data-root `settings.json` after conversion. Overrides and legacy settings read it.
4. Report changes/limits; suggest present families for reach, confirm separately; never write `Coordinators and reach`. Refresh after CLI changes; stale after 30 days.
