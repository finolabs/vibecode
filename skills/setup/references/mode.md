# Delegation mode and Routing (`/setup mode`)

The script previews atomic sections, refuses symlinks and uses no network or model. Use `interview.md` (advisory). Offer neutral, unselected Yes and No choices. Require an explicit yes.

1. Run `python3 -I <this skill folder>/scripts/mode.py show`; report values and sources. `FNL_DELEGATION_MODE`/`FNL_ROUTING` override host config. Unset or invalid values default to suggest/on. Only canonical Auto gate on enables the hook. `FNL_AUTO_GATE=off|0|false|no` disables.
2. Ask the preferences question in every mode: "When should other AI helpers join, and should the coding guide start with each session?"
Description: Choose manual (on request), suggest (ask first), or auto (decide each implementation task). Turn the coding guide on or off. Confirm any write. Helpers use their providers.
Default suggest/on; offer manual/suggest; ask auto separately: "Let the lead AI decide whether to keep or hand off each implementation task without asking each time?"
Yes: Save auto to the shown target. Helpers use their providers.
No: Keep the mode; ask later.
Undo: /setup mode manual or suggest.
Choices: "Yes, allow handoffs" / "No, keep the mode".
Preview `mode.py set --delegation-mode <m> --routing <on|off>` (requested flags only); show changes/overrides; ask separately for each target:
"Save the shown helper preferences and coding-guide setting?"
Yes: Write the shown machine preferences; nothing sent now; helpers use providers.
No: Keep the sections; answer later.
Undo: /setup mode.
Choices: "Yes, save preferences" / "No, keep preferences".
3. Only for effective auto, preview `set --auto-gate on|off`. The Claude Code hook may deny the first file edit without a decision or prior denial in eight hours. Bash is outside the gate. Ask: "Require a handoff decision before the first file edit in a repository?"
Yes: Save the canonical Auto gate setting; Claude may refuse that edit; elsewhere advisory. Nothing sent.
No: Keep that setting; ask later.
Undo: /setup mode auto-gate off.
Choices: "Yes, require a decision" / "No, keep the setting".
Routing off removes the session-start reminder; stronger/named instructions remain.
4. After yes, repeat with `--yes --token <full token>` for canonical writes or `--yes` for a separate mode override. Verify with `show`. Routing and Auto gate use canonical data-root `settings.json` after conversion, else `host.md`. Confirm a separate `ORCHESTRATION_HOST_CONFIG` target for mode on its own. Change only requested sections and report refusals, pending items and overrides.
