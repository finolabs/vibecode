## Heavy jobs

Run manual targeted tests and heavy jobs through `scripts/heavy_run.py` ([references/dispatch.md](dispatch.md) "Heavy-job lock"). A heavy job (the machine settings' `heavy_jobs.gate.commands`, else the built-in list) runs alone at or below `Load limit`; other commands share `Light slots` (default 3) at or below `Light load` (default 15); a waiting heavy job blocks new ones. A running review or delegated run does not by itself block admission. Run at most two test modules per command, or more with `heavy_run.py run --batch`.

The exact form `python3 -m unittest <module> [<module>]` uses `Unit test memory minimum GB` (default 0.5 GiB). Discovery in any letter case uses the heavy tier. On macOS the unit tier can use readable free memory and the swap-out window when pressure is unreadable. Critical pressure still blocks.

A sampled ceiling replaces the acknowledged limitation that a named module can turn into a heavy suite. The wrapper sums RSS for its child process group at launch and every 15 seconds, including workers that outlive the leader. A total above `Unit test memory ceiling GB` (default 2 GiB), or a live group whose RSS cannot be read, triggers SIGTERM, then SIGKILL after 10 seconds if needed. The wrapper prints one line naming the ceiling and exits 125. Set the floor and ceiling with `/setup delegation` (`heavy_jobs.limits` in the machine settings; under `## Heavy jobs` in the canonical host config before conversion).

Use the heavy gate for known Docker, real database, browser and build jobs. It uses `Memory minimum GB` (default 4 GiB). Test scope follows the `verify` skill. Choosing the wrapper is advisory (agent judgment).
