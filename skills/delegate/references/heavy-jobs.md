## Heavy jobs

Wrap targeted tests and heavy jobs with `scripts/heavy_run.py` ([references/dispatch.md](dispatch.md) "Heavy-job lock"). Commands in `heavy_jobs.gate.commands` or the default list run alone up to `Load limit`. Other commands share `Light slots` (default 3) up to `Light load` (default 15). A heavy waiter blocks new light starts.

Repeat commands at the same clean checkout and head exit 76 if the exact arguments already passed. Use `run --again 'reason' -- <command>` for an intentional repeat. The reason must contain text and fit within 200 characters. `FNL_NO_RERUN=off` allows repeats and continues recording passes. Exit 75 means admission ended without a start. Exit 77 means a pause is active.

`run --batch` runs light modules in parallel. Use `--together a,b` for dependent modules. A light worker yields its slot and lock between modules for a waiting heavy job. The first worker queues again within its remaining wait budget and `--max-minutes`. Extra workers hand back unfinished modules. Recorded modules with matching launch arguments are `SKIPPED`. A `--together` group skips only when every member has a pass in that order. Unstarted modules without a pass are `NOT RUN`. Heavy batches keep the exclusive lock.

The exact `python3 -m unittest <module> [<module>]` form uses `Unit test memory minimum GB` (default 1.5 GiB). Discovery in any letter case is heavy. On macOS, readable free memory and the swap-out window can cover unreadable pressure for unit tests. Critical pressure blocks.

The wrapper samples child process-group RSS at launch and every 15 seconds, including descendants after the leader exits. Exceeding `Unit test memory ceiling GB` (default 2 GiB), or an unreadable live group, triggers SIGTERM, then SIGKILL after 10 seconds if needed, and exit 125. Set limits in `/setup delegation` (`heavy_jobs.limits`). Heavy jobs such as Docker, database, browser and build jobs use `Memory minimum GB` (default 4 GiB). Test scope follows `verify`. Using the wrapper and grouping tests are advisory (agent judgment).
