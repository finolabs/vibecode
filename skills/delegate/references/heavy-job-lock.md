# Heavy-job admission and status

It records who started the job in the lock file itself, a light command in its own slot file (label, repository code and folder name, dispatch id, the command's program name, pids, start time and deadline; never paths, arguments or environment values), and `status` prints it. It stops a command that runs past its maximum time (default 90 minutes, exit 124). It starts the command only when the one-minute load average is at or below the limit (default 25), free memory is at least
the applicable minimum, on macOS the kernel's memory pressure has been acceptable at every poll for the whole window
(default 60 seconds) and swap-outs over that window average at most the limit (default 5 MB/s), and no other job
holds the lock, in any repository. A light command checks `Light load` (default 15) instead and needs a free slot and no heavy job holding or waiting for the lock; a refused slot or intent file makes it wait for the lock alone (the shared sandbox allows all eight lock files, so this happens only when a lock location is refused for another reason). For heavy work, unreadable pressure or swap-outs restart the window. Only a plain targeted unittest can use readable,
sufficient free memory in place of unreadable pressure, with the same swap-out window. A pressure warning holds the start only when free memory is below the minimum. Critical pressure always
holds it. On other platforms the pressure and swap-out gates are off. Once admitted on the unit tier, the child process group is subject to the sampled
`Unit test memory ceiling GB` (default 2 GiB, stop with exit 125). The admission wait lasts up to the cap (default 40
minutes), reporting while it waits (at once, then at most once a minute) the cause (lock, load, memory, orphan or cap), the holder's safe label or dispatch id, else `unknown`, the elapsed wait and the budget left; then it exits 75 with `no test ran:`, the gate that held the start and the holder when known. Exit 75 means the wait cap ended and no command ran; exit 77 means a pause refused the start; a command that itself exits 75 or 77 is reported as 1. `python3 -I <this skill folder>/scripts/heavy_run.py status`
shows whether the lock is held and by whom, or "owner unknown", the light slots in use and whether a heavy job is waiting. The lock is released when the command and anything it
left running have ended; nothing needs removing by hand, and a killed wrapper does not leave a lock to repair. The command inherits only read-only lock descriptors; after a killed wrapper, they and its holder record keep later starts waiting while the command's process group lives. Detached
Docker launches (the short and long detach flags) are refused; wrap a foreground script that starts, tests and tears down.
The wrapper also refuses recognizable artificial load with exit 2. The limits
come from `heavy_jobs.limits` in the machine settings, `settings.json` (`load`, `memory_gb`, `unit_test_memory_gb`, `unit_test_ceiling_gb`, `memory_window_seconds`,
`swapout_mb_per_second`, `wait_minutes`, `max_minutes`, `light_slots`, `light_load`; on an unconverted install the same rows under `## Heavy jobs` in the host config). The enforcer is the script for commands run through it; using it
is advisory (agent judgment).
