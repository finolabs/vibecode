# Scan agents (`/setup scan`)

Script: preview, atomic section-only writes, no symlinks.

1. Run `python3 -I <this skill folder>/scripts/agent_scan.py --host <claude|codex|antigravity|zcode>` (ask host if unknown). Checks PATH, `--version` (no shell, 3s), canonical config/cache. Shows root, source, quota times and pools. No network or probe. Read refusals at exit 0. Versions prove no access. Quota fresh: measured <= now < every reset. User wins.
2. Show coordinator/all rows (absent too) as the table's helper rows. `Proposed` ids come from the `delegate` tier table: say they are unverified against the account. A user edit (quoted `--models '<family>=<ids>'`) or refresh (`--refresh-models`) previews again.
3. The save is part of the one approval (`core.md`): rerun the accepted preview's arguments with `--yes --digest <Digest prefix, 8+ hex>`; mismatch writes nothing. Writes canonical inventory with coordinator: `agents` in data-root `settings.json` after conversion. Overrides and legacy settings read it.
4. Report changes/limits; suggest present families for reach, confirm separately; never write `Coordinators and reach`. Refresh after CLI changes or 30 days.
