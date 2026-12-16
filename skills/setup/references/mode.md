# Delegation mode and Routing (`/setup mode`)

Offer neutral Yes and No choices with none preselected or recommended. A default, timeout or auto-selection never counts as yes.
1. Run `python3 -I <this skill folder>/scripts/mode.py show`; report values and sources. `FNL_DELEGATION_MODE`/`FNL_ROUTING` override host config.
2. The mode (manual or suggest) and coding-guide rows are saved under the one approval (`core.md`); after it preview `mode.py set --delegation-mode <m> --routing <on|off>` (requested flags only). With a separate `ORCHESTRATION_HOST_CONFIG` file, preview the mode (that file) and Routing (canonical) as two commands; one approval binds both. `auto` is never a row value. On request, preview `set --delegation-mode auto` alone for each target, naming its file (an override shows no token), and ask G2 for each: "Let the lead AI coordinate and hand off work to other AI helpers without asking each time?"
Yes: Save auto in the named target; helpers get tasks via providers.
No: Keep the mode; ask later.
Undo: /setup mode manual or suggest.
Choices: "Yes, allow handoffs" / "No, keep the mode".
3. In auto, preview `set --auto-gate on|off`. Ask G3: "Turn on the Claude Code host role gate? It blocks covered host writes and planning, task or implementation skill calls unless you approve an exception. A recorded handoff opens recognized Bash branch or worktree starts. The hook checks file paths and shell commands in memory."
Yes: Save it.
No: Keep that setting; ask later.
Undo: /setup mode auto-gate off.
Choices: "Yes, turn on the gate" / "No, keep the setting". For denied work, hand off or follow the [Host exception](../../delegate/references/route.md#host-exception).
4. After a yes, repeat exactly the previewed command with `--yes --token <full token>` (canonical) or `--yes` (mode override); a changed preview needs a new yes. Verify with `show`. Report refusals and overrides.
