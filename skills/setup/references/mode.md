# Delegation mode and Routing (`/setup mode`)

Offer neutral Yes and No choices with none preselected or recommended. A default, timeout or auto-selection never counts as yes (`interview.md`).
1. Run `python3 -I <this skill folder>/scripts/mode.py show` and report values and sources. `FNL_DELEGATION_MODE`/`FNL_ROUTING` override host config.
2. After the one approval (`core.md`), preview the requested flags in `mode.py set --delegation-mode <manual|suggest> --routing <on|off>`. With `ORCHESTRATION_HOST_CONFIG`, preview mode (that file) and Routing (canonical) separately. One approval binds both. `auto` is never a row value. On request, preview `set --delegation-mode auto` alone for each target, naming the file (override: no token). Explain the minor office edit and one-task exception, then ask G2 for each: "Let the lead AI coordinate and hand off tasks to other AI helpers without asking each time?"
Yes: Save auto in the named target. The lead coordinates and helpers receive tasks via providers.
No: Keep the mode; ask later.
Undo: /setup mode manual or suggest.
Choices: "Yes, allow handoffs" / "No, keep the mode".
3. In auto, preview `set --auto-gate on|off`. Ask G3: "Turn on the Claude Code gate for file edits and recognized Bash branch or worktree starts? It also checks covered planning, task and implementation Skill calls. Paths and Bash commands are read only in memory."
Yes: Save it.
No: Keep that setting; ask later.
Undo: /setup mode auto-gate off.
Choices: "Yes, turn on the gate" / "No, keep the setting". Errors allow silently. Hand off denied work or follow `delegate` "Keep or hand off".
4. After a yes, repeat exactly the previewed command with `--yes --token <full token>` (canonical) or `--yes` (mode override); a changed preview needs a new yes. Verify with `show`. Report refusals and overrides.
