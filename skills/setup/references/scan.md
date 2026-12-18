# Scan agents (`/setup scan`)

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Script: preview, atomic section-only writes, no symlinks.

1. Only after the table's yes, which names this step, run `python3 -I <this skill folder>/scripts/agent_scan.py --host <claude|codex|antigravity|zcode>` (ask host if unknown). Checks PATH, `--version` (no shell, 3s), canonical config/cache. No network or probe. Read refusals at exit 0. Quota fresh: measured <= now < every reset. User wins.
2. Before it, the helper rows show `command -v` results (absent too). `Proposed` ids come from the `delegate` tier table, unverified against the account. A user edit (quoted `--models '<family>=<ids>'`) or refresh (`--refresh-models`) previews again.
3. The save is part of the one approval (`core.md`): when its rows equal those shown, rerun its arguments with `--yes --digest <Digest prefix, 8+ hex>`; mismatch writes nothing. Writes the canonical inventory with coordinator (`agents` in `settings.json` after conversion), which overrides and legacy settings read.
4. Report changes/limits; suggest present families for reach, confirm separately; never write `Coordinators and reach`. Refresh after CLI changes or 30 days.
