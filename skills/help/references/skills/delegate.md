# delegate

Loaded by the agent when work is split across agents; you can also type it.

**What it does.** Hands work to other coding agents (Claude Code, Codex, Antigravity, ZCode) and runs it from whichever one you are in: grade, route, brief, dispatch, watch, accept and record each run in the ledger.

**When to use it.** Giving a task to another agent, choosing the agent and model for several tasks, running independent tasks in parallel, a quota running out, or a watched run that stalls or times out.

**Type:** Claude Code `/finolabs-vibecode:delegate` or `/delegate`; Codex `$delegate`; Antigravity `/delegate`.

## Tips

- `/setup mode` shows or changes Delegation mode; `/setup scan` refreshes which agents and models are present.
- Implementation work such as frontend, design or video goes first to the helper whose matrix line lists that type (`works on`, set in `/setup roles`); a preference written only as prose in `host.md` is not read, and the agent asks you once to move it into the matrix. Reviews follow their roles. For Spec Kit planning, `route_pick.py pick --kind plan` lists the `plan` role holder first, and for a review that review role's holder when its line pins the model.
- A family with several installs, such as `codex` and `codexalt`, uses its first eligible matrix line for new runs. Out-of-quota installs are skipped. Plan holders and pinned review holders keep role precedence. `route_pick.py` selects the install, and `review_route.py` selects the review family.
- `ledger.py start` requires `--level` and refuses models and installs outside the routed set. `delegate_env.py` requires an unused start for the routed agent and install before launching Claude Code, Codex, Antigravity or ZCode. It checks the model when the runner takes one. To choose a different assignment, use `setup`. A `user-choice` reason does not override the route.
- Only the coordinator's exact install is its own host. `route_pick.py pick` appends `self` only to that candidate line, using the coordinator family's default install unless you pass `--coordinator-install <label>`. A different install of the same family is a dispatch through `ledger.py start` and `delegate_env.py`.
- Parallel runs go up to the limit you set per repository (3 by default); Antigravity runs one at a time on this machine with `agybird` 0.4.8.
- Antigravity works through the `agybird` desktop transport first (the signed-in app on macOS, with the model the app has set); `agy -p` is used only when the app cannot be, or when the work must run a chosen model, such as a review kept by a pinned higher model. A desktop run that comes back `blocked` (you are typing, the screen is locked, another run holds the app) has not run: it is recorded as `deferred` and retried later, and never counts against Antigravity.
- Each delegated or spawned agent gets a model and an effort chosen for its work, never inherited from your session: `route_pick.py` prints both from the model and effort matrix in its capability map, with where they came from (a model your assignment matrix pins, such as Opus for main implementation, stays; a removed one such as Argon is replaced). Effort is `medium` by default and `low` for trivial and mechanical work; `high` is for very complex work or complex UI, and a frontier model or `high` needs a stated reason. The plugin's agents set `effort: medium`.
- A task session opened by the coordinator still loads `coding-router` and decides whether to keep or hand off the work. A headless run launched by `delegate` with a complete brief follows that brief.
- Accepting a run needs a passing check receipt for its current head (`checks`).
- A desktop or local task session binds its committed head with `ledger.py bind-head --agent <agent> --model <model id>`, so review routing and the merge check know which families and models wrote the pull request; nobody writes implementation records by hand for it.
- Each dispatch records the effort it ran at (`ledger.py start --effort`, the pick line's `effort=` word) and, when the quota cache holds one reading for that install, the cached quota fractions at its start and finish. `ledger.py summary --scorecard` shows first-pass rate, rework and escalations per kind, level, runner, model and effort; `ledger.py summary --quota` shows the median quota points one dispatch spent, and why most runs are unmeasured (no reading during the run, a pool reset, an overlapping run). Both take `--since`, `--project` and `--json`.
- For the brief of a single task, use `handoff`.
- Heavy jobs run one at a time through `heavy_run.py`, which admits one-minute load at the limit (default 25) and waits when load is higher or unreadable; on Claude Code the opt-in heavy-job gate refuses a listed heavy command run without it (`FNL_HEAVY_GATE=off` for one session).
- With the opt-in shared sandbox on (macOS, `/setup delegation`), a Codex, Claude Code or Antigravity command-line run starts inside one `srt` policy or is refused. Inside it an agent can commit, use `gh` and post its own review; it can push only when you let it reach `github.com`. An Antigravity desktop run starts only as the exact Node and `desktop.mjs` command you confirmed, with nothing before it and only the basic environment variables.
- Pass `--dispatch-id <id> --hard-cap-minutes <minutes>` before `--family`. At the deadline the wrapper stops the process group and records `hard_cap`.
- The opt-in load guard can stop a delegated run that contributes the most CPU during sustained high load and marks it `ended` with exit `load_guard`.
- Worktrees of finished runs are removed in the background once their branch merges, clean and pushed. `ledger.py clean-worktrees` runs it by hand with a report; `FNL_WORKTREE_CLEAN=manual` keeps only that, and `off` stops it.
- A second Claude Code or Codex account works as its own helper: a command such as `claudealt` or `codexalt` (a shell function that sets `CLAUDE_CONFIG_DIR` or `CODEX_HOME`) gets its own `## Assignment matrix` line, counts as its family for reviews and is recorded with `ledger.py start --install <name>`.
- One-shot runs (reviews, advice, navigator runs, small tasks with no rework expected) save no session: `codex exec --ephemeral` and `claude -p --no-session-persistence`. A rework round after one is a new run whose brief carries the earlier findings and the diff.
- An accepted Codex run's saved session can be archived once its pull request merged: `ledger.py codex-threads --dispatch <id>` prints the `codex archive <id>` command. The ledger keeps only a digest of the session id (`codex_thread`). `codex unarchive` brings a session back; nothing deletes session files.
- Antigravity conversations from `agy -p` and the `agybird` desktop transport are `agybird`'s to archive.
