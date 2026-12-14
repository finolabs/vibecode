# Delegation mode and Routing (`/setup mode`)

Script: preview, atomic sections, no symlinks/network/model. Offer neutral Yes and No choices with none preselected or marked recommended; a default, a timeout or an auto-selected option never counts as the yes.

1. Run `python3 -I <this skill folder>/scripts/mode.py show`; report values and sources. `FNL_DELEGATION_MODE`/`FNL_ROUTING` override host config. Unset or invalid values default to suggest/on. Only canonical Auto gate on enables the hook. `FNL_AUTO_GATE=off|0|false|no` disables.
2. The mode (manual or suggest) and coding-guide rows are saved under the one approval (`core.md`): preview `mode.py set --delegation-mode <m> --routing <on|off>` (requested flags only) and show changes and overrides. Routing off removes the session-start reminder; stronger/named instructions remain. `auto` is never a row value. When the user asks for it, preview `mode.py set --delegation-mode auto` alone (no other flag) and show it for each target it changes, a separate `ORCHESTRATION_HOST_CONFIG` override included. Then ask G2: "Let the lead AI keep or hand off each task to other AI helpers without asking each time?"
Yes: Save auto in each previewed target; helpers get tasks via providers.
No: Keep the mode; ask later.
Undo: /setup mode manual or suggest.
Choices: "Yes, allow handoffs" / "No, keep the mode".
3. In effective auto, preview `set --auto-gate on|off`. Ask G3: "Require a handoff decision before the first file edit or Bash branch/worktree start in a repository? Bash commands are read in memory to detect those starts."
Yes: Save the canonical setting. Claude Code may deny that call once in eight hours. It stores or sends no command text. Elsewhere advisory.
No: Keep that setting; ask later.
Undo: /setup mode auto-gate off.
Choices: "Yes, require a decision" / "No, keep the setting".
4. After a yes, repeat exactly the previewed command with `--yes --token <full token>` for canonical writes or `--yes` for a separate mode override; for G2 that applies only `--delegation-mode auto`. A changed preview needs a new yes. Verify with `show`. Routing and Auto gate use canonical data-root `settings.json` after conversion, else `host.md`. Confirm a separate `ORCHESTRATION_HOST_CONFIG` target for mode on its own. Change only requested sections and report refusals, pending items and overrides.
