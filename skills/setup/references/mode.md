# Delegation mode and Routing (`/setup mode`)

Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes.
1. Run `python3 -I <this skill folder>/scripts/mode.py show`; report values and sources. `FNL_DELEGATION_MODE`/`FNL_ROUTING` override host config.
2. The mode (manual or suggest) and coding-guide rows are saved under the one approval (`core.md`); after it preview `mode.py set --delegation-mode <m> --routing <on|off>` (requested flags only). With a separate `ORCHESTRATION_HOST_CONFIG` file, preview the mode (that file) and Routing (canonical) as two commands; one approval binds both. `auto` is never a row value. On request, preview `set --delegation-mode auto` alone for each target, naming its file (an override shows no token), and ask G2 for each: "Let the lead AI keep or hand off each task to other AI helpers without asking each time?"
Yes: Save auto in the named target; helpers get tasks via providers.
No: Keep the mode; ask later.
Undo: /setup mode manual or suggest.
Choices: "Yes, allow handoffs" / "No, keep the mode".
3. In auto, preview `set --auto-gate on|off`. Ask G3: "Turn on the Claude Code gate for file edits and recognized Bash branch or worktree starts? Without a keep or handoff, it denies up to three calls per branch in 14 days, then allows with a notice. Errors allow silently. Bash commands are read in memory without storage."
Yes: Save it.
No: Keep that setting; ask later.
Undo: /setup mode auto-gate off.
Choices: "Yes, require a decision" / "No, keep the setting".
4. After a yes, repeat exactly the previewed command with `--yes --token <full token>` (canonical) or `--yes` (mode override); a changed preview needs a new yes. Verify with `show`. Report refusals and overrides.
