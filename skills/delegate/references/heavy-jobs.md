## Heavy jobs

Use `scripts/heavy_run.py` ([dispatch.md](dispatch.md), "Heavy-job lock"). Listed heavy commands (`heavy_jobs.gate.commands` or defaults) use `Load limit`. A second heavy job needs a different known repository, at least 60 seconds of runtime for the first job and at least 12 GB free or the configured minimum, whichever is higher. Other commands share `Light slots` (3) up to `Light load` (15) and wait while either heavy job runs or a heavy job is queued.

At the same clean checkout and head, matching argv with a recorded pass exits 76. Use `run --again 'reason' -- <command>` with up to 200 characters. `FNL_NO_RERUN=off` allows repeats and keeps recording. Exit 75 is the wait cap (9 minutes in `verify_claim.py`). Exit 77 is a pause.

`run --batch` runs light modules in parallel. `--together a,b` keeps dependent modules together. A light worker yields to a heavy waiter between modules and rejoins within its wait and run budgets. Extra workers return unfinished work. Recorded passes are `SKIPPED`; a group skips only when all members match in order. Other unstarted modules are `NOT RUN`. A heavy batch uses one heavy slot and runs its modules serially.

Plain targeted `python3 -m unittest` uses the unit test memory minimum (1.5 GiB). Discovery is heavy. On macOS, readable free memory and swap-out readings can cover unreadable unit test pressure. Critical pressure blocks.

Group RSS is sampled at launch and every 15 seconds, including surviving descendants. Over 2 GiB for a unit test or an unreadable live group triggers TERM, KILL after 10 seconds if needed, and exit 125. Heavy jobs use a 4 GiB minimum. Configure `heavy_jobs.limits` in `/setup delegation`. Test scope follows `verify`.
