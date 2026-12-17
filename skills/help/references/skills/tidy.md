# tidy

Typed by the user, or loaded by the agent when the task matches.

**What it does.** Keeps sessions healthy: names and renames sessions, watches context pressure, saves handovers on its own before compaction or a fresh session and at coordinator milestones or the low-quota warning, and remembers or recalls decisions, lessons and project state in one shared knowledge base. It reports and prepares; it never runs a compaction itself.

**When to use it.** A session's first task starts, right after a compaction, when the task or phase changes, when the writer changes, after a delegated merge or a spec or release ends, at the compaction nudge, or when you ask to clean up, remember or recall something. Use `handoff` if you ask to wrap up, save progress or resume later.

**Type:** Claude Code `/finolabs-vibecode:tidy` or `/tidy`; Codex `$tidy`; Antigravity `/tidy`.

## Tips

- Follow `tidy` "Cleanup" for your repository's delegated worktrees and the idle sessions you started. It reports what was removed, archived or kept. `ledger.py clean-worktrees --dry-run` previews the worktrees, and repeatable `--worktree <path>` adds a linked worktree even if no finished dispatch names it.
- A handoff recorded before its worktree exists gives the cleaner no checkout instance to remove. A ledger `start` or `finish` can start background cleanup. It skips removal if cleanup is off or an away lease is live. When copying out a `.env` or similar file, keep its contents out of tool and chat output.
- The cleaner accepts remote default or approved release ancestry, or a merged pull request at the exact head with remote base ancestry. It preserves ignored regular files from `.finolabs/` and `evals/results/` in the main checkout. Removing the worktree deletes ignored files outside those folders. After previewing, copy out files you need or lock the worktree with `git worktree lock <path>`.

- In a delegated run, `tidy` is the coordinator's. `context_snapshot.py probe`, `quota_probe.py read` and `handover_state.py write`, `take`, `survey` and `check` refuse with `coordinator-only; report to the coordinator`.
- Save at milestones and on the cached low-quota warning. For a transfer or `/handoff all`, each coordinator records open work and whether it is safe to take over, then verifies its repository save before writing back decisions and lessons. When a replacement reconstructs missing or stale state, it saves and reads that handover back before doing work.
- Titles read `<emoji> <project> <scope>: <activity>`, for example `🐛 billing-api: fix webhook retries`. The agent names the session in its first turn whatever the task (a title the app made from the first prompt does not count), at a phase change, after a compaction, and when a spec, story or large pull request it ran is done, so a long coordinator session shows its current work. A session the agent starts for other work gets the same format.
- To rename a session yourself: in the Claude Code desktop app use the app's title control (or ask the agent, which uses its session-title tool); in the Claude Code CLI type `/rename <title>`; in Codex type `/rename`; Antigravity has no session titles.
- When the agent asks you to compact (also when the compaction reminder fires), it first saves a handover and gives the command ready to copy, naming that handover so the session reads it back after the compaction: `/compact <focus>` on Claude Code, a bare `/compact` on Codex, `/new` or `/fork` with the handover on Antigravity. `handover_state.py write --focus` prints that command, so the agent copies it instead of composing it, with the exact read command for the handover at the end.
- On Claude Code and Codex, compact startup shows the whole handover or an excerpt with a read command. It lists recent stored outputs only if there is room. See `tidy` "Handover content".
- On Claude Code, run `handover_state.py check --session <id>` to check whether the handover arrived after compaction and the agent stated its code.
- About 60% context is a point to consider a boundary, not the host's compaction threshold.
- Open a coordinator session on Claude Code with its own threshold: `CLAUDE_CODE_AUTO_COMPACT_WINDOW=500000 claude`. The reminder to save a handover before compaction sees this variable but not the `--autocompact` flag.
- Choose the two nudge bands for Claude Code and Codex in `/setup compaction` (defaults 85% and 95%). On Claude Code the nudge measures them as percentages of the effective auto-compact threshold for the current model, or, when no threshold is set (`auto` counts as unset), of an assumed 400K, because Claude Code 2.1.334 compacts current 1M models near 367K on `auto` as that change rolls out. At 400K and above, or when the window is known to be 400K or smaller, it measures them against the context window; with a valid `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, of that share of it. To change when the reminders appear, choose new bands in `/setup compaction`.
- `/autocompact <tokens>` saves the threshold for the current model, and since 0.3.3 the reminder follows the session's model too.
- Before the agent archives a session in the Claude Code desktop app, it turns that session's Remote Control off first, as a precaution: whether a switch left on reconnects after an unarchive has not been verified.
- The coordinator archives idle sessions it started in this repository after their pull request merges or their one-shot work is accepted. Sessions are archived, never deleted.
- A wholly new task starts in a fresh, correctly named session with a short handover.
- Notes, briefs and logs go in `.finolabs/` at the main checkout's root, kept out of git; temporary folders are wiped on restart.
- Configuration is local by default. Plugin and agent settings go in the data root or untracked local files. Use a tracked file only when you name it.
