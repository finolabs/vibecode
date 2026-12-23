# Compaction implementation details

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

For each change read the matching procedure. Approval questions are in [features/compaction.md](features/compaction.md).

## Recommended threshold

Suggested token counts are advisory (agent judgment), never a default. Show the matching recommendation and reason. Claude Code can compact about 33000 tokens below the saved number (observed with `/context` on 2.1.334).

| Session kind | Suggested threshold | Reason |
| --- | --- | --- |
| Coordinator on a 1M-window model | about 300000 to 500000 tokens | The ledger and handover already carry operational state. |
| Single-task implementation on a 1M-window model | about 600000 to 800000 tokens | One task's context stays relevant longer. |
| A smaller window (for example 200000 tokens) | about 70% to 80% of the window | Preserves time to save state at work boundaries. Claude Code's minimum is 100000. |

A Claude Code coordinator can open a CLI session with `CLAUDE_CODE_AUTO_COMPACT_WINDOW=<tokens> claude`. A new desktop session uses its settings.

## Preview and apply

Run `python3 -I <this skill folder>/scripts/compact_setup.py preview --host <claude|codex> --tokens <chosen value>`. Claude defaults to the account home's `.claude/settings.json`; use `--folder <absolute config folder>` for the running install's custom folder or multiple approved installs (at most four). For a Claude Code repository-only request, use `--project <absolute repository root>` instead; the writer targets the untracked `.claude/settings.local.json`. For model-specific changes use `--model <id>`; offer `--clear-model-overrides` when the user wants to remove overriding values. Codex uses an absolute `CODEX_HOME` or the account home's `.codex/config.toml`.

On Codex add `--band <percent>` for the handover reminder. Run `preview --host codex --band <percent>` on its own to leave the native threshold as it is. Storage retains the existing pair in `compaction_stop.nudge_bands` or the legacy `Nudge bands:` line, with the selected value first. The writer fills the compatibility value with 99.

Show the exact scope, targets, changes, backup paths, warnings and `Digest:`. Ask for the separate approval in [Compaction](features/compaction.md). Only after that yes run `compact_setup.py apply --digest <full digest> --yes`. `--off` in the preview removes the native key, so the host uses its own threshold. The writer checks the stored digest, 60-minute expiry, unchanged targets and safe paths, backs up existing changed files and writes atomically. Never write environment variables or a percent override. Report the read-back as a file fact. Running sessions' settings remain unverified.

## Antigravity stop preview

After a yes ask for an integer from 50000 to 20000000 bytes, then run `python3 -I <this skill folder>/scripts/compact_stop_setup.py preview --limit <chosen bytes>`.
The target is fixed at the account home's `.gemini/config/hooks.json`; the file and its folder must be the user's, not symlinks, not group- or world-writable, outside every git work tree (so is the plugin folder, except Antigravity's installed copy with its `.git`; a development checkout is refused, so install into Antigravity first). Show the host section and hooks change, group, absolute command, byte caveat, backup and full `Digest:`, then ask:

## Steward explanation

Explain `tidy`'s threshold check (advisory, agent judgment); the band can prompt a handover on Codex. The host enforces its threshold; `context_steward.py` decides `ok`, `prepare`, `wait` or `compact`. On `prepare` the agent writes a private handover (advisory); `handover_state.py` enforces size, safety and lifetime. SessionStart `source: compact` is the documented delivery path on both hosts (vendor docs, 07/11/2026; Codex 0.167.0); live plugin delivery is unverified.
For PreCompact behavior and limits see `tidy`'s `references/context-settings.md`. Writing before compaction remains advisory (agent judgment).
A standalone `tidy` install includes its context reader and steward scripts; automatic handover re-injection needs the plugin. Standalone setup keeps the manual status-line procedure above (advisory, agent judgment).
