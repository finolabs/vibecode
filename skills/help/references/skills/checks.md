# checks

Typed by the user, or loaded by the agent when the task matches.

**What it does.** Verifies before work is claimed or accepted: chooses the targeted tests, reads the evidence, binds proof to the exact revision, and checks a delegated run's report before the coordinator accepts it. It also runs a repository's stored check list locally.

**When to use it.** Before saying work is done, fixed or passing; when you ask "is it done?" or "is it ready to merge?"; before choosing or proposing a test, an eval or a trial; when CI is red, slow or out of minutes.

**Type:** Claude Code `/finolabs-vibecode:checks` or `/checks`; Codex `$checks`; Antigravity `/checks`.

## Tips

- It picks a test level first, 0 (nothing more) to 4 (repeats or a full suite), and takes the lowest that answers an open question. From level 3 up the agent tells you the question, the cost and when it stops. A paid run or a trial by you does not hold a release unless the risk is high or you say so. If a proposal looks too big, ask for its level.
- It runs targeted tests for the changed code and its consumers; a full suite runs only when you ask for one.
- While a fix is in progress only the failing test class reruns; `select_tests.py` suggests classes when a change sits inside at most five functions, and lists whole modules otherwise.
- Cover each new behavior or fixed defect once. Sweep a class of inputs in one property test when the defect applies to a class.
- Timing tests use deterministic signals, clocks or events. Use at most ten sequential runs of one file. Artificial load, stress tools and parallel repeats are forbidden.
- During UI iteration, serve the build and run at most one targeted check. Run a requested full suite once after you approve the look. Use one browser unless engine behavior matters, and fixtures of about 1,000 items unless you ask for more.
- A wait that gives up is reported as "no test ran".
- A skipped or partly green run, a missing credential, an enabled setting or a tool's DONE is not a pass.
- Store a check list with `/setup checks`; `checks.py run [--changed]` then runs it. Checks that name test modules are saved light and run at once, outside the heavy-job lock; the rest queue for it. A list saved before light checks existed is all heavy until you save it again.
- When local receipts are enabled, each head keeps its own receipt, up to 20 per repository, and a heavy check that gives up waiting reports `no test ran:` with the gate that held its start. While it waits it says why, who holds the lock (or `unknown`) and how much of the wait is left.
- With local receipts on, the merge check needs the matching receipt even when hosted checks passed. A check marked `"merge_tree"` in the approved list also runs, through `checks.py merge-tree --base <sha> --head <sha>`, on the tree the merge would produce; the merge check blocks until that receipt matches the current base and head. Turn the mark on with `/setup checks` (its own question, off by default); it needs git 2.38 or later. `act` and Dagger are optional companions, never required.
- With usage metrics on, `heavy_run.py` records one event per run: its outcome (ran, gave up, refused), the kind of the last wait (load, memory, lock), the wait and run time in seconds, and how many other heavy jobs were waiting. While it waits it keeps an empty ticket file named by its process id in `heavy-waiting`, removed when the wait ends or by `/status purge`. The opt-in heavy-job gate records each denial the same way. Nothing from the command, its label or the repository path is kept; `FNL_METRICS=off` stops all of it, also for a job launched through `checks.py` or `run_env.py`.
- Each check is reported as PASS, FAIL, PENDING, SKIP, WAIVED or N/A; only you waive a check.
