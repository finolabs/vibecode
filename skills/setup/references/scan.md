# Scan agents (`/setup scan`)

Script: preview, atomic section-only writes, no symlinks. Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes. `interview.md` governs questions (advisory).

1. Run `python3 -I <this skill folder>/scripts/agent_scan.py --host <claude|codex|antigravity|zcode>` (ask host if unknown). Checks CLI PATH/`--version` (no shell, 3s), canonical config/cache; shows root/source, quota times/pools. No network/probe; read refusals even at exit 0. Versions prove no access; quota fresh: measured <= now < every reset; user wins.
2. Show coordinator/all rows (absent too). `Proposed` ids come from the `delegate` tier table: say they are unverified against the account. Ask for full ids (free text) only for a present family still `unverified`, or on a user edit (quoted `--models '<family>=<ids>'`, preview again) or refresh (`--refresh-models`).
3. Ask: "Save this list of AI helpers and models for future tasks?"
Yes: Save the shown agents inventory in the previewed location; nothing sent.
No: Keep saved list; ask later.
Undo: Approve a rescan or restore prior section.
Choices: "Yes, save it" / "No, keep it unchanged".
After clear yes rerun the accepted preview's arguments with `--yes --digest <Digest prefix, 8+ hex>`; mismatch writes nothing. The scan updates the canonical agents inventory, including its coordinator. Converted installations store it under `agents` in the data root's `settings.json`. Overrides/legacy settings read this inventory.
4. Report changes/limits; suggest present families for reach, confirm separately; never write `Coordinators and reach`. Refresh after CLI changes; stale after 30 days.
