# Context reading (Claude Code and Antigravity)

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Offer Claude Code context reading, and Antigravity context reading when present, each with its own neutral Yes/No consent. Use the question in [features/compaction.md](features/compaction.md). A No leaves that host off. Asking, showing the preview and applying only after a separate explicit yes are advisory (agent judgment). The user's host settings configure the command; no plugin manifest declares `statusLine`. Explain that the reading is advisory, not a compaction trigger, and live delivery remains unverified.

After a yes run `python3 -I <this skill folder>/scripts/statusline_setup.py preview --host <claude|antigravity>`. Claude is the default; its target is the account home's `.claude/settings.json`. Claude alone accepts `--folder <absolute config folder>` for each chosen folder, at most four, replacing the default. Antigravity has one fixed target, the account home's `.gemini/antigravity-cli/settings.json`, and refuses `--folder`.

Enforcer: the writer requires existing user-owned folders, no symlinks or group/world writes, and no git work trees. Antigravity also checks the plugin root, allowing only its own installed copy at the account home's `.gemini/config/plugins/finolabs-vibecode` to retain a real `.git` directory. A development checkout is refused: install the whole plugin into Antigravity first. Script and script-folder safety are checked too. Every other settings value, including allow-rules, is preserved in meaning; non-strict JSON is refused.

Show the command, every target, backup and full digest; ask "Save the shown command to display and record conversation-space usage?"
Yes: Write statusLine, the app’s display-command setting, in the listed account settings file, with a backup. Counts go to private local state; nothing is sent.
No: Leave those settings unchanged; ask later.
Undo: Approve preview --remove; it removes only this exact recorder command.
Choices: "Yes, save the display command" / "No, leave settings unchanged".
Only after the yes run `statusline_setup.py apply --host <host> --digest <full digest> --yes`. Removal uses `preview --host <host> --remove`, then the same separate approval. Enforcer: the script binds the host into its private plan, checks the full digest, unchanged settings and install, 60-minute expiry and safe paths, keeps backups and writes atomically as 0600. Removal accepts only its exact recorder command. Old previews must be generated again; old commands that do not match require manual removal.

If any selected settings already has `statusLine` (including null), the script prints only a manual recipe, saves no new plan and changes no settings. Never edit that command automatically (script enforcer; manual restraint is advisory, agent judgment). Show the exact printed recipe: `mktemp` retains stdin, the silent recorder runs first with `record --host <host> < "$input"`, then the user's command receives the same stdin, with EXIT cleanup. Only the user's command renders the line. The user edits and verifies their own wrapper (advisory, agent judgment); composition remains unverified live.

Standalone setup keeps the manual procedure (advisory, agent judgment): locate a full plugin's `scripts/context_snapshot.py` first. With no status line, set the documented object `{"type":"command","command":"python3 -I <quoted absolute plugin path>/scripts/context_snapshot.py record --host <claude|antigravity> --line"}`. Shell-quote the actual script path. With an existing line, use the stdin-preserving recipe above. A standalone installer does not supply the full plugin (advisory, agent judgment).

Enforcer: the recorder stores only input-token usage, window, whole percent, UTC time, sanitized version and host (`claude` or `antigravity`). It hashes Claude's `session_id` or the namespaced Antigravity `conversation_id`; no raw id or transcript is retained. Null or invalid usage clears that host's old reading; window zero with valid usage records nothing. The reader's `read --latest --host antigravity` selects Antigravity; use `--host claude` for Claude. `check` accepts the same filter. Without a host, latest can belong to either host. Parallel sessions of one host remain ambiguous, which the agent discloses (advisory, agent judgment).

SessionStart's Context line stays Claude-only. Codex has no equivalent signal and stays out of scope. Antigravity keeps its separate transcript-size stop, with separate consent. Live Antigravity payloads and `invocationNum` semantics remain unverified.
