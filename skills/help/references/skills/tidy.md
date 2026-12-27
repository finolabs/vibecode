# tidy

Typed by the user, or loaded by the agent when the task matches.

**What it does.** Keeps sessions healthy: names and renames sessions, watches context pressure, saves handovers on its own before compaction or a fresh session and at coordinator milestones or the low-quota warning, and remembers or recalls decisions, lessons and project state in one shared knowledge base. It reports and prepares; it never runs a compaction itself.

**When to use it.** A session's first task starts, right after a compaction, when the task or phase changes, when the writer changes, after a delegated merge or a spec or release ends, at the Codex handover reminder, or when you ask to clean up, remember or recall something. Use `handoff` if you ask to wrap up, save progress or resume later.

**Type:** Claude Code `/finolabs-vibecode:tidy` or `/tidy`; Codex `$tidy`; Antigravity `/tidy`.

## Tips

- Follow `tidy` "Cleanup" for your repository's delegated worktrees and the idle sessions you started. It reports what was removed, archived or kept. Ask the user once what to do with a worktree kept after its pull request merged, and say why it was kept (advisory). `ledger.py clean-worktrees --dry-run` previews the worktrees, and repeatable `--worktree <path>` adds a linked worktree even if no finished dispatch names it.
- A handoff recorded before its worktree exists gives the cleaner no checkout instance to remove. A ledger `start` or `finish` can start background cleanup. It skips removal if cleanup is off or an away lease is live. When copying out a `.env` or similar file, keep its contents out of tool and chat output.
- The cleaner accepts remote default or approved release ancestry, or a merged pull request at the exact head with remote base ancestry. It preserves ignored regular files from `.finolabs/` and `evals/results/` in the main checkout. Removing the worktree deletes ignored files outside those folders. After previewing, copy out files you need or lock the worktree with `git worktree lock <path>`.

- In a delegated run, `tidy` is the coordinator's. `context_snapshot.py probe`, `quota_probe.py read` and `handover_state.py write`, `take`, `survey` and `check` refuse with `coordinator-only; report to the coordinator`.
- Save at milestones and on the cached low-quota warning. For a transfer or `/handoff all`, each coordinator records open work and whether it is safe to take over, then verifies its repository save before writing back decisions and lessons. When a replacement reconstructs missing or stale state, it saves and reads that handover back before doing work.
- Titles read `<emoji> <project> <scope>: <activity>`, for example `🐛 billing-api: fix webhook retries`. The agent names the session in its first turn whatever the task (a title the app made from the first prompt does not count), at a phase change, after a compaction, and when a spec, story or large pull request it ran is done, so a long coordinator session shows its current work. A session the agent starts for other work gets the same format.
- If the Claude Code desktop title tool refuses, the agent can queue its title for the next prompt in that session. It can replace a title you set. Use `/rename <title>` if the hook is off (`FNL_SESSION_TITLE=off`) or the request cannot apply.
- Delegated runs use the shaped ledger label, for example `▣ sol: PR 7 code review · primary · demo`. For other background commands, lead with an English role verb, as in `test: PR 7 deep JSON`.
- In Claude Code desktop, the app refuses the title tool in a Code Mode session that has used auto mode. The agent gives you the title without retrying. Set it with `/rename <title>` or the title bar. In the Claude Code CLI, type `/rename <title>`. In Codex, type `/rename`. Antigravity has no session titles.
- The agent saves a handover at milestones and lets the host compact automatically. When you want manual compaction, the agent saves the handover first and gives you the ready command: `/compact <focus>` on Claude Code or `/compact` followed by the handover read command on Codex. On Antigravity it can give you `/new` or `/fork` with the handover.
- On Claude Code and Codex, compact startup shows the whole handover or an excerpt with a read command. It lists recent stored outputs only if there is room. See `tidy` "Handover content".
- On Claude Code, run `handover_state.py check --session <id>` to check whether the handover arrived after compaction and the agent stated its code.
- About 60% context is a point to consider a boundary, not the host's compaction threshold.
- Open a coordinator session on Claude Code with its own threshold: `CLAUDE_CODE_AUTO_COMPACT_WINDOW=500000 claude`.
- On Codex, choose one handover band in `/setup compaction` (85% by default). The reminder prompts a save and writeback while work continues.
- `/autocompact <tokens>` saves the threshold for the current model.
- Before the agent archives a session in the Claude Code desktop app, it turns that session's Remote Control off first, as a precaution: whether a switch left on reconnects after an unarchive has not been verified.
- The coordinator archives idle sessions it started in this repository after their pull request merges or their one-shot work is accepted. Sessions are archived, never deleted.
- A wholly new task starts in a fresh, correctly named session with a short handover.
- Notes, briefs and logs go in `.finolabs/` at the main checkout's root, kept out of git; temporary folders are wiped on restart.
- Configuration is local by default. Plugin and agent settings go in the data root or untracked local files. Use a tracked file only when you name it.
