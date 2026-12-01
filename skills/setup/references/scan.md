# Scan agents (`/setup scan`)

Script: preview, atomic section-only writes, no symlinks. Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes. `interview.md` governs questions (advisory).

1. Run `python3 -I <this skill folder>/scripts/agent_scan.py --host <claude|codex|antigravity|zcode>` (ask host if unknown). Checks CLI PATH/`--version` (no shell, 3s), canonical config/cache; shows root/source, quota times/pools. No network/probe; read refusals even at exit 0. Versions prove no access; quota fresh: measured <= now < every reset; user wins.
2. Show coordinator/all rows (absent too). Confirm full model IDs (free text; recorded or `delegate` tier seeds, never availability proof); missing dependency/confirmation stays unverified. Pass repeated quoted `--models '<family>=<models>'` arguments.
   Seeded list: for a present family with no confirmed models, the preview already holds the ids of the plugin's tier table (`delegate` `references/models.md`, its frontier, strong and fast rows, read at run time) and prints `Proposed from the plugin tier table for <agent>: ...`. Say plainly they come from the plugin's table and are not verified against the user's account; the save question below confirms them, and an edit goes in `--models`. A confirmed list is kept; only when the user asks to refresh models add `--refresh-models`, which proposes the table's ids for every present family, and pass it again with `--yes`. Without `delegate` beside `setup` the script prints `Plugin tier table unavailable` and you ask for the ids as before (script-enforced: nothing is written without the yes and digest).
3. Ask: "Save this list of AI helpers and models for future tasks?"
Yes: Replace only Agents on this machine in local host.md; nothing sent.
No: Keep saved list; ask later.
Undo: Approve a rescan or restore prior section.
Choices: "Yes, save it" / "No, keep it unchanged".
After clear yes repeat with confirmed IDs, `--yes --digest <printed Digest prefix, at least 8 hex>`. Mismatch writes nothing. Only canonical `## Agents on this machine` changes; preview coordinator changes. Overrides/legacy settings read this inventory.
4. Report changes/limits; suggest present families for reach, confirm separately; never write `Coordinators and reach`. Refresh after CLI changes; stale after 30 days.
