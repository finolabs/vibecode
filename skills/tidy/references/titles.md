# Naming sessions per host

Confirm commands in the host’s help. CLI commands checked 2026-11-02 (Claude Code 2.1.316, Codex 0.166.0, agy 1.4.12).

| Host | Interactive session | New or headless session | Notes |
| --- | --- | --- | --- |
| Claude Code (CLI) | `/rename <title>` | `claude -n "<title>"` (`--name`) | Resume by name or id with `claude --resume`. |
| Claude Code (desktop app) | the agent's session-title tool (`set_session_title` with session id `self`; it is often deferred, so load it through tool search first), or the app's title control | the title given when the session is started | The app may refuse to start sessions on turns another session or an automated event began. If the title tool refuses, use the hook below. |
| Codex | `/rename` in the TUI, which asks for the name | `codex exec` takes no name: identify the run by its ledger label and log file names | `codex resume`, `archive` and `delete` accept a session name or id. Archive or delete only sessions this agent started, by id, since titles can repeat; `delete` is permanent and needs the user's explicit go. |
| Antigravity (`agy`) | no session title found in `agy --help` | group runs with `--project <name>`; identify each by its ledger label and log file names | Say that the host has no titles, and carry the name in the handover. |

After the Claude Code desktop title tool refuses, run `python3 -I <plugin root>/skills/tidy/scripts/session_title.py set --session <own session id> --title <title>`. The title applies at the next prompt in that session and can replace a title the user set. If the hook is off (`FNL_SESSION_TITLE=off`) or the request cannot apply, give the user `/rename <title>`.

## Archiving

For delegated work, use [cleanup.md](cleanup.md) for which sessions to archive. Outside that procedure, archive only with the user's agreement.

- **Claude Code (desktop app):** read the session with the session tools (`get_session`); when `remoteControlState` is `on` or `connecting`, call `set_remote_control` with `enabled: false` first, then `archive_session`. Each call asks the user to approve it unless the permission mode decides. Checked 19/11/2026: archived sessions report `remoteControlActive: false`, since archiving stops the process; whether a switch left `on` reconnects when the session is unarchived was not verified, so turning it off first keeps the state explicit.
- **Claude Code (desktop app), sessions a coordinator started:** use `list_sessions` with `linked: true`, check eligibility in Cleanup, then follow the Remote Control and archive steps above. The host's `set_monitor` option `auto_archive_on_close: true` is separate from this procedure and also fires when the bound pull request closes without merging. App tool use is advisory (agent judgment).
- **Claude Code (CLI) and headless runs:** no archive command. A one-shot `claude -p` run with `--no-session-persistence` saves nothing; a saved one stays in the config folder's `projects` folder. Never delete it: a deleted transcript cannot be resumed or recovered.
- **Codex:** `codex archive` takes a session name or id (see the table); it has no remote access switch, and `codex unarchive` restores the session. For an eligible delegated run, `delegate`'s `ledger.py codex-threads --dispatch <id>` prints the `codex archive <id>` command once the dispatch was accepted. A one-shot run with `codex exec --ephemeral` saves nothing to archive. `codex delete` is permanent and needs the user's explicit go.
- **Antigravity:** no archive command was found. Conversations made by `agy -p` and by the `agybird` desktop transport are `agybird`'s to archive.

## Emoji

A title starts with one emoji for the kind of work the session is doing now. Pick the most specific row for the activity, not the project; when the activity changes kind, change the emoji with it.

| Emoji | Work |
| --- | --- |
| 🐛 | bug fix, failing test, incident |
| 🚑 | urgent hotfix on a live problem |
| ✨ | new feature or capability |
| 🔧 | refactor, chore, configuration |
| 📦 | dependencies, packaging, plugin manifests |
| 🧭 | planning, spec, design |
| 💡 | brainstorm, shaping an idea |
| 🔍 | code review |
| 🔬 | investigation, root cause, research |
| 🔒 | security review or security fix |
| 🧪 | tests and verification |
| 📝 | docs, README, writing |
| 🎨 | UI, visual design, diagrams |
| ⚡ | performance |
| 💾 | data, schema, migration |
| 🧱 | infrastructure, CI, deploy |
| 📊 | metrics, dashboards, reports |
| 🌐 | translation, localization |
| 🔀 | merge, branches, conflicts |
| ⏪ | revert, rollback |
| 🚀 | release, versioning, publishing |
| 🤝 | coordinating delegated runs or sessions |
| 💬 | advice, second opinion, committee |
| 🧠 | knowledge, memory, decisions |
| 🧹 | cleanup, wrap-up, handover |

Use only these, so a user learns the set. For hosts without session titles, use the ledger label and log file names, and a slug is ASCII only.

## Background names

Delegated runs use `<shape> <model>: <task> · <install> · <project>`, for example `▣ sol: PR 7 code review · primary · demo`. The shape marks the family and model. Omit the install segment if absent. Keep the activity in `--task`.

Copy the label and log stem from `ledger.py start --details` verbatim. Claude Code takes the label in the Bash or Agent `description`. The wrapper adds `-n "<label>"` to covered `claude -p` runs. On other hosts use their background description field.

Plain background commands use an English role verb and the distinguishing words first in the user's language: `test: PR 7 deep JSON`, `wait: quota block ends 15:10`, `build: docs preview`, `merge: PR 7`. Skip the shape. This is advisory.

Log and output files for a delegated run are named `<ledger id>-<slug>`; its brief, written before the ledger records the dispatch, is `<slug>.md`. The slug is a short form of the task label the agent writes itself: lowercase `a-z`, `0-9` and `-`, at most 40 characters, never copied from an issue or pull request title.
