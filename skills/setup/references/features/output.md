# Feature: Token saver (user scope)

Needs: a converted install (`/setup convert`), since the setting lives only in `settings.json`. Run `/setup shorten` to open these questions. Token saver shortens long tool output so the model reads fewer tokens. It is off until you approve it. Each question follows [interview.md](../interview.md). A default, timeout or auto-selected option never counts as the yes.

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

If another plugin shortens output, flag the conflict. Both may change the same output with undefined results. The user chooses which to keep. Leave other plugins alone (advisory, agent judgment).

Update every plugin install before saving either answer ([0.4.0 compatibility](../project-settings.md#compatibility-with-040)).

Preview `settings_setup.py set output_cut --value '{"enabled": true}'`, keeping any `protected_servers` already there, as [Write converted settings](../machine-settings.md#write-converted-settings) says.

Ask "Shorten long tool output before the agent reads it?"
Yes: Tool output above 4,096 bytes is shortened, and every line that shows a failure stays. The full text, with the secrets the scan finds masked, stays on this machine for about 24 hours, up to 256 MiB, readable only by you. A secret the scan does not know can be in it until then. Nothing is sent and no command is blocked. On Codex the hook adds its cutter after a plain command, so Codex may ask again about a command you had allowed.
No: Output stays whole and nothing is stored. Save `enabled` as `false`, so setup does not ask again.
Undo: Set `enabled` to `false` the same way. `FNL_OUTPUT_CUT=off` stops it at once, and the `status` skill's purge deletes the stored text.
Choices: "Yes, shorten long output" / "No, keep it whole".

Then say what each host needs:

- **Claude Code**: nothing more.
- **Codex**: the user trusts the plugin's new hook when Codex asks. Never answer that prompt for them.
- **Antigravity**, when present: preview `python3 -I <this skill folder>/scripts/output_cut_setup.py preview`, which changes only the user's hooks file. Ask "Add the shown Token saver hook to Antigravity?"
  Yes: Save the shown hook, with a backup beside the file. It acts only while the setting above is on.
  No: Antigravity keeps whole output.
  Undo: `output_cut_setup.py preview --remove`, then the same apply.
  Choices: "Yes, add the hook" / "No, leave it out".
  After yes: `output_cut_setup.py apply --digest <full digest> --yes`.

**Protected servers.** When the user names an MCP server whose output must stay whole (a knowledge base that holds rules), add its name to `protected_servers` in the same area.

Check that it works: run a command that prints about 8 KB of plain text, such as `seq 1 2000`. If the agent sees all of it, the host does not use the replacement; say so (advisory, agent judgment).
