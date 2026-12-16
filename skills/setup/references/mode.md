# Delegation mode and Routing (`/setup mode`)

Follow `interview.md` for neutral choices and explicit consent.
1. Run `python3 -I <this skill folder>/scripts/mode.py show` for values and sources. `FNL_DELEGATION_MODE`/`FNL_ROUTING` override host config.
2. After the one approval (`core.md`), preview the requested flags in `mode.py set --delegation-mode <manual|suggest> --routing <on|off>`. With `ORCHESTRATION_HOST_CONFIG`, preview the mode (that file) and Routing (canonical) as two commands; one approval binds both. On request, preview `set --delegation-mode auto` alone for each target and name the file (an override shows no token). Explain that keeping work is limited to a minor office edit or a separately approved one-task exception. Ask G2 for each: "Let the lead AI keep or hand off each task to other AI helpers without asking each time?"
Yes: Save auto. The lead coordinates and helpers receive tasks via providers.
No: Keep the mode; ask later.
Undo: /setup mode manual or suggest.
Choices: "Yes, allow handoffs" / "No, keep the mode".
3. In auto, preview `set --auto-gate on|off`. Ask G3: "Turn on the Claude Code gate for file edits and recognized Bash branch or worktree starts? It also checks covered planning, task and implementation Skill calls. Paths and commands are read in memory."
Yes: Save it.
No: Keep that setting; ask later.
Undo: /setup mode auto-gate off.
Choices: "Yes, turn on the gate" / "No, keep the setting". Hand off denied work or follow the [Host exception](../../delegate/references/route.md#host-exception).
4. After a yes, repeat exactly the previewed command with `--yes --token <full token>` (canonical) or `--yes` (mode override); a changed preview needs a new yes. Verify with `show`. Report refusals and overrides.
