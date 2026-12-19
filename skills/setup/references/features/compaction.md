# Feature: compaction (user scope)

Needs: nothing for the native threshold; the Antigravity stop needs Antigravity present in the scan findings, otherwise skip that step. Optional. Every question uses neutral Yes and No with none preselected or marked recommended; a default, timeout or auto-selected option never counts as the yes. Asking and rechecking are advisory (agent judgment).

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals, explicit yes; fallback only as stated there (advisory, agent judgment).

## Native threshold (Claude Code, Codex)

The threshold and the reminder bands are rows of the setup table, saved under the one approval (`core.md`). Say first: with no limit or `auto`, Claude Code's `tidy` nudge assumes 400K (400,000 tokens), unless the window is smaller or a percent override set (Codex: 90% of the window). The threshold row recommends the host's own value when none is set, else the recorded one; the bands row 85% and 95%.
When the user asks for a limit in a sentence, recheck the host control in `tidy` "Context pressure". Claude Code: every repository (user scope, that whole install) or this repository only (untracked `.claude/settings.local.json` on this machine, overriding the user value; managed settings win); Codex supports user scope only.
Explain when shortening occurs. Show the "Recommended threshold" row and reason for this session kind and the Claude coordinator line in [compaction-details.md](../compaction-details.md), never preselected or prefilled; the user gives the token value (the task limit) and, on Claude Code, an optional coordinator threshold for the launch line.
Claude Code allows 100000 to 1000000; Codex 1000 to 10000000. Explain that `auto` is 400K on current 1M models from 2.1.334 (rolling out); lower compacts earlier; the user picks the number (advisory, agent judgment). Antigravity docs through 1.5.3 (07/11/2026) show no threshold or off switch, and `/compact` may not exist: skip this, offer the stop below and `/new` or `/fork` (advisory, agent judgment).
Bands: two whole numbers from 50 through 99, lower first; both hosts share them across repositories.

After the one approval, preview the limit and bands and apply as [compaction-details.md](../compaction-details.md) describes.

## Context reading

On request (G16), offer Claude Code context reading, and Antigravity context reading when present, each with its own neutral Yes/No question: "Show how much conversation space Claude Code or Antigravity is using?"
Yes: Prepare a local display-command plan for this host; save nothing in its settings until separate approval. The eventual reader keeps counts locally and sends nothing.
No: Leave this host’s display and recording unchanged; ask later.
Undo: Cancel now, or later approve removal of this command.
Choices: "Yes, prepare the space display" / "No, leave the display unchanged".
After yes follow [../context-reading.md](../context-reading.md): the previewed `statusline_setup.py` plan with its own separate approval, or the printed recipe when a status line already exists. Asking is advisory (agent judgment); the script enforces the plan, digest, expiry and safe writes. The reading is no compaction trigger; Codex is not covered.
Reading the current session's size on request instead (the context probe, Claude Code and Codex) needs `/setup quota`, which enables the selected family. Antigravity uses `--host antigravity` and keeps its separate byte-proxy stop.

## Antigravity stop

G17. Offer only when the findings show Antigravity present. Ask: "Set up Antigravity to ask for a fresh session when a saved conversation grows too large?"
Yes: Choose a byte limit to prepare a local stop-command plan; files change only after separate approval. It checks file size only, sends nothing and its first-call-of-turn assumption is unverified.
No: Leave this stop off; ask later.
Undo: Cancel now, or later approve removal of the stop.
Choices: "Yes, prepare the session stop" / "No, leave the stop off".

A No leaves it off. Explain that transcript bytes are a rough proxy, exclude the system prompt and are not tokens; recommend no default. Report "set up", not "enforced": live user-level delivery and TUI behavior remain unverified; the workspace hook was observed in Antigravity 1.5.1 `agy -p` on 06/11/2026 (advisory, agent judgment).
Antigravity [hooks docs](https://antigravity.google/docs/hooks), through installed 1.5.3 (07/11/2026), confirm `~/.gemini/config/hooks.json`; `~/.gemini/antigravity-cli/settings.json` is not loaded for hooks. The fixed script message still asks for `/compact`, which may not exist; explain `/new` or `/fork` instead (advisory, agent judgment). Changing that string needs an owner decision.

After its preparation yes, follow the stop preview procedure in [compaction-details.md](../compaction-details.md), then ask:
"Save the shown Antigravity session stop and its size limit?"
Yes: Write Compaction stop in local host.md and its own group in your account’s .gemini/config/hooks.json, with a hooks backup. It checks size locally and sends nothing; live behavior is unverified.
No: Leave both files unchanged; ask later.
Undo: Approve preview --remove, or disable with FNL_COMPACT_STOP=off.
Choices: "Yes, save the session stop" / "No, leave files unchanged".
Only after that yes run `compact_stop_setup.py apply --digest <full digest> --yes`; removal uses `preview --remove` with the same approval. Enforcer: the installer checks the stored private preview, full digest, 60-minute expiry, unchanged files, plugin root, owner, mode and safe paths; it writes the `## Compaction stop` section and its own `finolabs-vibecode-compact-stop` group atomically per file with a hooks backup, leaving the metrics group alone. It requires the whole plugin and an existing safe config folder.
Asking, showing and applying only the approved preview are advisory (agent judgment).

Enforcer: `compact_stop_hook.py` acts only on Antigravity `PreInvocation` with `invocationNum` 0, never on a tool call, prompt, session start or user stop. Whether the counter resets per user turn is unverified. It checks only a regular, non-symlink transcript's size within the account's conversation folder, stops again after both 10% and 20000 bytes of growth, resets on shrink, and allows on errors. It never runs `/compact`, reads content or sends data. `FNL_COMPACT_STOP=off` disables it.

## Steward explanation

Explain the existing tidy check and its limits from [compaction-details.md](../compaction-details.md); this adds no setup write (advisory, agent judgment).
