# status

**What it does.** Reports this repository's progress in chat: tasks done and total per feature, what unfinished work waits on, open pull requests and open delegated runs. The report writes and publishes nothing.

**When to use it.** Ask how this repository is progressing and the agent can run it, or type the command yourself.

**Type.** Claude Code `/finolabs-vibecode:status` (plain `/status` opens Claude Code's own status), Codex `$status`, or Antigravity `/status`.

## Tips

- Status reports need no usage-metrics consent. `FNL_PROGRESS=off` and the saved project progress switch stop task reading. A missing source is reported with its reason.
- Task counts measure completed checkboxes. The agent adds what unfinished work waits on from the evidence it reads.
- Ask explicitly for `status purge` and confirm to delete usage events, heavy-job tickets, kept test batches and baselines, and files left by the old page. Stopping recording is a separate question.

- The seven-day delegation line counts implementation dispatches from the ledger. The kept count needs usage metrics on.
- When implementations were accepted without a receipt, the report gives their share and the most common cause. Runs from before 0.4.4 count as `unknown`.
- Token saver reports bytes kept out, reopened and added, and their net saving for this session and the last seven UTC days. Reopened bytes come from `output.py find` or `output.py show` with a stored file redirected to standard input.
- Token saver is opt-in on all three hosts. Claude Code cuts eligible Bash, Read, WebFetch and MCP text. Codex cuts the stdout of a plain command, or of the last one in a chain, after hook trust; a command that leaves a background process holding its output returns only when that process ends. Its temporary store can be read with `output.py show` or `grep`. Antigravity cuts `run_command` results after a separate hook installation and keeps the exit status and the host's file link. Each host was tried live with the real cutter on 15/12/2026.
- With a recorded development build, the report adds the commit in use, its branch, time and how far it is behind. `dev_build.py status` reads the record. The agent shows the line when a build is recorded (advisory).
