# Delegation mode and Routing (`/setup mode`)

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes. See `interview.md`.
1. Report values and sources from `python3 -I <this skill folder>/scripts/mode.py show`. `FNL_DELEGATION_MODE`/`FNL_ROUTING` override host config.
2. After one approval (`core.md`), preview `mode.py set --delegation-mode <manual|suggest> --routing <on|off>` (requested flags only). With `ORCHESTRATION_HOST_CONFIG`, preview the mode (that file) and Routing (canonical) as two commands; one approval binds both. `auto` is never a row value. If asked, preview `set --delegation-mode auto` alone for each target. Name its file (override: no token). Explain the minor office edit and one-task exception, then ask G2 for each: "Let the lead AI coordinate and hand off tasks to other AI helpers without asking each time?"
Yes: Save auto to that target. The lead coordinates. Helpers get tasks via providers.
No: Keep the mode; ask later.
Undo: /setup mode manual or suggest.
Choices: "Yes, allow handoffs" / "No, keep the mode".
3. In auto, preview `set --auto-gate on|off`. Ask G3: "Turn on the Claude Code gate for file edits and recognized Bash branch or worktree starts? It also denies recognized writes inside Bash commands to files the host may not write and checks covered implementation Skill calls. The Markdown write that reaches 12,000 characters in a turn passes. The next counted write needs a handoff. It runs read-only Git checks before and after some Bash calls and can pause the next Bash calls. It reads the `Host role` answer and the start of typed prompts for exceptions. Paths and Bash commands are read only in memory. The gate keeps digests, counts and times in the private state folder."
Yes: Save it.
No: Keep that setting; ask later.
Undo: /setup mode auto-gate off.
Choices: "Yes, turn on the gate" / "No, keep the setting". Errors allow silently. Hand off denied work or use `delegate` "Keep or hand off".
4. If yes, repeat exactly the previewed command with `--yes --token <full token>` (canonical) or `--yes` (mode override). Preview changes need a new yes. Verify with `show`. Report refusals and overrides.
