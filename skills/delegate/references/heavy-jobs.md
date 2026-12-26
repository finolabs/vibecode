## Heavy jobs

Use `scripts/heavy_run.py` ([dispatch.md](dispatch.md), "Heavy-job lock"). A second heavy job needs a different repository, a holder aged 60 seconds and 12 GB free or the higher configured minimum. Light jobs wait for running or queued heavy work. Load limits and light-slot capacity default to values based on logical cores. Saved values take precedence by key. See [admission and status](heavy-job-lock.md) for the formulas and fallbacks.

At the same clean checkout and head, matching argv with a recorded pass exits 76. Use `run --again 'reason' -- <command>` with up to 200 characters. `FNL_NO_RERUN=off` allows repeats and keeps recording. Exit 75 is the wait cap (9 minutes in `verify_claim.py`). Exit 77 is a pause.

`run --batch` runs light modules in parallel. `--together a,b` keeps dependent modules together. Light workers yield to heavy waiters between modules and rejoin within budget or return unfinished work. Recorded passes are `SKIPPED`, a group only when all members match in order. Other unstarted modules are `NOT RUN`. A heavy batch runs one module at a time.

Plain targeted `python3 -m unittest` uses the unit test memory minimum (1.5 GiB). Discovery is heavy. On macOS, readable free memory and swap-out readings can cover unreadable unit test pressure. Critical pressure blocks.

Group RSS is sampled at launch and every 15 seconds, including surviving descendants. Over 2 GiB for a unit test or an unreadable live group triggers TERM, KILL after 10 seconds if needed, and exit 125. Heavy jobs use a 4 GiB minimum. Configure `heavy_jobs.limits` in `/setup delegation`. Test scope follows `verify`.
