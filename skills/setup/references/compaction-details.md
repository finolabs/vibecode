# Compaction implementation details

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

For each change read the matching procedure. Approval questions are in [features/compaction.md](features/compaction.md).

## Recommended threshold

Suggested token counts are advisory (agent judgment), never a default. Before asking, show the matching row and reason. Preview only the user’s answer. Claude Code can compact about 33000 tokens below the saved number (`/context` on 2.1.334). At 400000, reminders fall at 340000 and 380000 by default, but compaction may occur near 367000. Check the chosen bands against that buffer.

| Session kind | Suggested threshold | Reason |
| --- | --- | --- |
| Coordinator (many pull requests, a ledger, background reviews) on a 1M-window model | about 300000 to 500000 tokens | Its state lives in the ledger and handover; early compaction keeps the summary small, and the first nudge, at 255000 to 425000 with default bands, leaves handover room. |
| Single-task implementation on a 1M-window model | later, about 600000 to 800000, with a fresh session per story | One task's context stays relevant longer; `tidy` advises a fresh session per story over a compaction. |
| A smaller window (for example 200000 tokens, or a Codex model) | about 70% to 80% of the window | Leaves room for a handover at the chosen first band; on Claude Code hand over at about 60% yourself (minimum 100000). |

Save the task row for both roles. A Claude Code coordinator opens with `CLAUDE_CODE_AUTO_COMPACT_WINDOW=<tokens> claude`, not `--autocompact`, which hooks miss and would nudge late (2.1.325). Desktop-app sessions get the saved value. Setup never sets it (advisory).

## Native threshold preview

Run `python3 -I <this skill folder>/scripts/compact_setup.py preview --host <claude|codex> --tokens <chosen value> --bands <first> <second>`. Claude defaults to the account home's `.claude/settings.json`; pass chosen folders as `--folder <absolute config folder>` (at most four, replacing the default). Codex uses an absolute `CODEX_HOME`, else the account home's `.codex/config.toml`. For this repository only (Claude Code), pass `--project <absolute repository root>` instead of `--folder`: the target is `<root>/.claude/settings.local.json`. The script refuses a path that is not the checkout root or a file in Git's index, creates `.claude` (0700) only when applying and never changes Git files; if `git status` lists the new file, say it can go in `.git/info/exclude`. For per-model `autoCompactWindow` overrides, offer `--clear-model-overrides` to remove them in the same write. `--model <id>` saves it for that model only (`modelSettings.<id>.autoCompactWindow`, like `/autocompact`); other models' values are only counted. Show the native targets and the user-wide nudge bands in canonical `host.md` or, after conversion, `compaction_stop.nudge_bands` in the data root's `settings.json`, even for a repository-only threshold. Run it only after the one approval and apply only when it matches the values shown; show scope, existence, changes, backups, warnings and `Digest:`. To keep the native threshold (an `auto` value or none included) and save only the bands, run `preview --host <claude|codex> --bands <first> <second>` without `--tokens` or `--off`: it reads and writes no native file and says so. Without bands it still needs `--tokens` or `--off`.

## Native threshold apply and enforcers

Only after the yes run `compact_setup.py apply --digest <full digest> --yes`. This approval is the one approval of `core.md`, bound to this preview. `--off` instead of `--tokens` removes the key (not auto-compaction), with the same preview and approval. Enforcers: the script checks the private stored plan (its scope included), full digest, 60-minute expiry, unchanged targets and safe paths (for `--project`, the checkout root and that the file is not in Git's index, again at apply), keeps backups and writes atomically; asking and invoking only from a user's `setup` request are advisory (agent judgment), never a hook.
The host enforces the threshold for new sessions. Running sessions and the Codex default are unverified. Never write environment variables or the percent override.

## Antigravity stop preview

After a yes ask for an integer from 50000 to 20000000 bytes, then run `python3 -I <this skill folder>/scripts/compact_stop_setup.py preview --limit <chosen bytes>`.
The target is fixed at the account home's `.gemini/config/hooks.json`; the file and its folder must be the user's, not symlinks, not group- or world-writable, outside every git work tree (so is the plugin folder, except Antigravity's installed copy with its `.git`; a development checkout is refused, so install into Antigravity first). Show the host section and hooks change, group, absolute command, byte caveat, backup and full `Digest:`, then ask:

## Steward explanation

Explain `tidy`'s threshold check (advisory, agent judgment); the first band also determines when to prepare a handover. The host enforces its threshold; `context_steward.py` decides `ok`, `prepare`, `wait` or `compact`. On `prepare` the agent writes a private handover (advisory); `handover_state.py` enforces size, safety and lifetime. SessionStart `source: compact` is the documented delivery path on both hosts (vendor docs, 07/11/2026; Codex 0.167.0); live plugin delivery is unverified.
For PreCompact behavior and limits see `tidy`'s `references/context-settings.md`. Writing before compaction remains advisory (agent judgment).
A standalone `tidy` install includes its context reader and steward scripts; automatic handover re-injection needs the plugin. Standalone setup keeps the manual status-line procedure above (advisory, agent judgment).
