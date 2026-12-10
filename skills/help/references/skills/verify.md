# verify

Typed by the user, or loaded by the agent when the task matches.

**What it does.** Verifies before work is claimed or accepted: chooses the targeted tests, reads the evidence, binds proof to the exact revision, and checks a delegated run's report before the coordinator accepts it. It also runs a repository's stored check list locally.

**When to use it.** Before saying work is done, fixed or passing; when you ask "is it done?" or "is it ready to merge?"; before choosing or proposing a test, an eval or a trial; when CI is red, slow or out of minutes.

**Type:** Claude Code `/finolabs-vibecode:verify` or `/verify`; Codex `$verify`; Antigravity `/verify`.

## Tips

- It picks a test level first, 0 (nothing more) to 4 (repeats or a full suite), and takes the lowest that answers an open question. From level 3 up the agent tells you the question, the cost and when it stops. A paid run or a trial by you does not hold a release unless the risk is high or you say so. If a proposal looks too big, ask for its level.
- It runs targeted tests for the changed code and its consumers; a full suite runs only when you ask for one.
- While a fix is in progress only the failing test class reruns; `select_tests.py` suggests classes when a change sits inside at most five functions, and lists whole modules otherwise.
- Cover each new behavior or fixed defect once. Sweep a class of inputs in one property test when the defect applies to a class.
- Timing tests use deterministic signals, clocks or events. Use at most ten sequential runs of one file. Artificial load, stress tools and parallel repeats are forbidden.
- During UI iteration, serve the build and run at most one targeted check. Run a requested full suite once after you approve the look. Use one browser unless engine behavior matters, and fixtures of about 1,000 items unless you ask for more.
- A wait that gives up is reported as "no test ran".
- A skipped or partly green run, a missing credential, an enabled setting or a tool's DONE is not a pass.
- Store a check list with `/setup verify`; `checks.py run [--changed]` then runs it. Every check, light or heavy, runs through the heavy-job lock and waits while another job holds it; a wait that gives up names the holder. Checks that name test modules are saved light, which `show` marks.
- When local receipts are enabled, each head keeps its own receipt, up to 20 per repository, and a check that gives up waiting reports `no test ran:` with the gate that held its start.
- With local receipts on, the merge check needs the matching receipt even when hosted checks passed. A check marked `"merge_tree"` in the approved list also runs, through `checks.py merge-tree --base <sha> --head <sha>`, on the tree the merge would produce; the merge check blocks until that receipt matches the current base and head. Turn the mark on with `/setup verify` (its own question, off by default); it needs git 2.38 or later. `act` and Dagger are optional companions, never required.
- With deferred tests on (`/setup release`; the default), tasks run no tests: the coordinator runs the modules `select_tests.py` picks in one `heavy_run.py run --batch` at the unit's ready point, and the merge check takes that batch's receipt at the pull request head as its test evidence (every module ran, no failure outside the base's baseline). Its checks line lists the test ids a baseline failure masked, so a new break in a test already red at the base stays visible. Hosted checks count only where `/setup release` turned hosted CI on, and a failing hosted check always blocks.
- While deferred tests are on, the proof nudge stays silent on a unit's branch (any branch but `main` and a release branch `dev/vX.Y.Z`): its tests run at the ready point.
- With usage metrics on, `heavy_run.py` records one event per run: its outcome (ran, gave up, refused), the kind of the last wait (load, memory, lock), the wait and run time in seconds, and how many other heavy jobs were waiting. While it waits it keeps an empty ticket file named by its process id in `heavy-waiting`, removed when the wait ends or by `/status purge`. A batch run in a repository keeps its raw output and a metadata receipt (head, checkout identity digest, clean state, modules, results, counts, failing test ids) privately under `state/test-batches/` for 14 days or the 20 newest batches per repository, whichever is fewer, and a `--baseline` run caches the base commit's failing test ids under `state/test-baselines/`; `/status purge` removes both. The opt-in heavy-job gate records each denial the same way. Nothing from the command, its label or the repository path is kept; `FNL_METRICS=off` stops all of it, also for a job launched through `checks.py` or `run_env.py`.
- In a run `delegate` launched, `heavy_run.py` records each plain unittest run in the dispatch's test receipt (head, checkout identity digest, clean state before and after, modules, exit code, counts, time; no output or paths; a summary it cannot read counts as a failure). The worker's own final `verify_claim.py` run is the acceptance evidence; only when it did not write a receipt does the coordinator run `verify_claim.py`, which counts the test receipt instead of rerunning only when every brief test is exactly `python3 -m unittest <module>...` and passed in full, with no failure or skip, at the same clean head in the same checkout. Whoever accepts a dispatch owns its verification; a coordinator above checks the receipt and does not rerun.
- Each check is reported as PASS, FAIL, PENDING, SKIP, WAIVED or N/A; only you waive a check.
