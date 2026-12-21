# Feature: metrics (user scope)

Needs: the plugin's hooks installed (the whole plugin on Claude Code, Codex or Antigravity; a single skill installed alone has none), otherwise skip. Optional. The Antigravity hook requires recorded metrics consent (declining it ends that step without recording any). Every question uses neutral Yes and No with none preselected or recommended; a default, a timeout or an auto-selected option never counts as the yes.

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals, explicit yes; fallback only as stated there (advisory, agent judgment).

## Usage metrics consent

Say, in this order: what is recorded (a time, a session id, a short repository code, a skill or agent name, the router's depth, a review verdict, the number of tasks a coordinator kept with a fixed reason and who settled it, judge receipt site, grader, result and followed status;
from 0.3.5 also merge-check outcomes (the pull request number, whether it passed, block reasons from a fixed list, the review kinds and the check mode), merges (the number and whether automatic or on the user's go), heavy jobs (a fixed outcome and result, the last wait reason, whole seconds waited and run, how many other heavy jobs were waiting) and heavy-job gate denials (one fixed line each), all under the fixed session id `cli`; never prompts, code, command text, labels, titles, repository names or file paths);
that counting waiting heavy jobs uses empty ticket files named by process id in `heavy-waiting/` of the plugin folder, written only with consent and removed when the wait ends, by a later run once a killed wrapper's process is gone, or by `status purge`, which says when it could not finish; where it lives (the state folder on this computer, readable only by the user); that usage metrics stay on this computer; and that it stays off until they say yes and `FNL_METRICS=off` turns it off at any time.

Preview the exact fields, source, retention and purge for any proposed new usage collector and ask for consent before enabling it.

Ask as one question of its own, never bundled: "Let this plugin keep a private record of how its skills and helpers are used on this computer?"
Yes: Save local consent and the chosen 30, 90 or 365 day retention; keep the private state records described above. Nothing leaves this computer.
No: Leave recording off; ask later.
Undo: Use FNL_METRICS=off to stop recording; status purge deletes saved records.
Choices: "Yes, record it for 30 days", "Yes, record it for 90 days", "Yes, record it for 365 days" / "No, leave recording off". Claude Code records skill and agent use, first edits, commits, review comments, the router's depth, keep and judge receipts, merge-check outcomes, merges, heavy jobs and heavy-job gate denials. Codex records the same except skill and agent use and gate denials (the gate is Claude Code only), and the user must also trust the plugin's hooks once, with `/hooks`, or they stay off.
Antigravity records the same events as Codex (merge-check, merge and heavy-job events come from the scripts, so they need no hook), but its hook is not part of the plugin, because a plugin hook's working folder is unverified. After a yes run `python3 -I <status folder>/scripts/usage.py consent --retention <days>` to record it with its date; `status` must be installed beside this skill, otherwise say so and skip. A declined or skipped step leaves everything off.

## Antigravity hook

Show what it adds, then ask: "Let Antigravity record plugin usage on this computer?"
Yes: Add the shown hook, a command Antigravity runs on its events, to your account’s .gemini/config/hooks.json with a backup. Records stay local; nothing is sent.
No: Leave the shared Gemini file unchanged; ask later.
Undo: Run usage.py antigravity-hook --remove.
Choices: "Yes, add usage recording" / "No, leave the file unchanged".
Only after the yes run `python3 -I <status folder>/scripts/usage.py antigravity-hook --yes`. It merges one group, `finolabs-vibecode`, into `~/.gemini/config/hooks.json` with an absolute path to the script, leaves every other group alone and keeps a backup; `--remove` takes it out. It refuses unless the skill sits inside the `finolabs-vibecode` plugin. That file is shared Gemini configuration, so never run it unasked.

## Project progress

Ask nothing here: `/status` shows project progress in chat from local task files and the ledger, needs no metrics consent and writes nothing. When the user wants it off, `FNL_PROGRESS=off` stops it, or preview with `python3 -I <this skill folder>/scripts/project_progress.py off --dry-run` and, after a yes, run `... off --yes --token <preview token>` (`on` turns it back on). A readable machine setting defaults to on; if the root cannot be resolved it is off.
