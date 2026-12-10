# Dispatch mechanics

Procedures from `SKILL.md` that only some runs reach.

## Quota fallback

Classify the stopped run using the routed family's contract under [agents.md](agents.md) before applying this fallback (advisory, agent judgment).

When a model's quota runs out, move to the next line the resolver prints for the same row and level: rerun `route_pick.py pick`, or `decision_matrix.py resolve --out dispatch:<install>:<model>` for the candidate that stopped, and take its first line; the family's next install comes before another family as [parallel-dispatch.md](parallel-dispatch.md) "Choose one install per family" says, and a Codex or Claude install that stops on its limit has no separate pool left. Antigravity pools are separate, so one empty pool leaves its other models usable. Moving to a weaker agent at the same tier, split the task smaller. A line marked `needs-yes` moves up a tier and spends more quota: ask first (a review row's next candidate, and any row's under an away lease, needs no yes). Moving down a tier is allowed only for easy and medium work; for hard work, wait for the reset or ask. When every reachable agent is out, report the reset times and wait. Record the fallback in the ledger as `references/ledger.md` says.

## Parallel dispatch

Read [parallel-dispatch.md](parallel-dispatch.md) for family pools, shared quota and advisory total/per-family slots before assigning runs (advisory, agent judgment). Several independent runs may use the same family.

- Size each run small: one task or a tight pair, budget up to 90 minutes. A long run holding many tasks is slower, bloats the agent's context and loses more when it breaks.
- Give each parallel run its own git worktree on its own branch, cut from the integration branch tip. One writer per worktree.
- Merge back one branch at a time into the integration branch, rerunning the targeted tests after each merge. Resolve conflicts yourself or brief a fix run. Naming, syncing, conflicts and cleanup of these branches follow `commit-messages` "Branches".

## Heavy-job lock

Run each local test or heavy command through the wrapper, a light targeted test included, which holds one machine-wide lock and waits for load and memory. A review or delegated run that is active does not by itself hold a test back; the lock does. The lock covers local runs only: the hosted CI command is unchanged.

The form:

```bash
python3 -I <this skill folder>/scripts/heavy_run.py run --label "<what it is>" -- <heavy command...>
```

The command gets only the allowlisted environment of `run_env.py`. A variable the test suite needs to turn a step on, such as `CI_E2E=1`, must be named with `heavy_run.py run --pass-env CI_E2E` (repeat the option per name; a named variable is forwarded as it is, so name only what the step needs and never a secret), or the step is skipped silently.

It records who started the job in the lock file itself (label, repository code and folder name, dispatch id, the command's program name, pids, start time and deadline; never paths, arguments or environment values), and `status` prints it. It stops a command that runs past its maximum time (default 90 minutes, exit 124). It starts the command only when the one-minute load average is at or below the limit (default 25), free memory is at least
the applicable minimum, on macOS the kernel's memory pressure has been acceptable at every poll for the whole window
(default 60 seconds) and swap-outs over that window average at most the limit (default 5 MB/s), and no other heavy job
holds the lock, in any repository. For heavy work, unreadable pressure or swap-outs restart the window. Only a plain targeted unittest can use readable,
sufficient free memory in place of unreadable pressure, with the same swap-out window. A pressure warning holds the start only when free memory is below the minimum. Critical pressure always
holds it. On other platforms the pressure and swap-out gates are off. Once admitted on the unit tier, the child process group is subject to the sampled
`Unit test memory ceiling GB` (default 2 GiB, stop with exit 125). The admission wait lasts up to the cap (default 40
minutes), then exits 75 with `no test ran:`, the gate that held the start and the holder when known. `python3 -I <this skill folder>/scripts/heavy_run.py status`
shows whether the lock is held and by whom, or "owner unknown". The lock is released when the command and anything it
left running have ended; nothing needs removing by hand, and a killed wrapper does not leave a lock to repair. Detached
Docker launches (the short and long detach flags) are refused; wrap a foreground script that starts, tests and tears down.
The wrapper also refuses recognizable artificial load with exit 2. The limits
come from `## Heavy jobs` in the host config (`Load limit`, `Memory minimum GB`, `Unit test memory minimum GB`, `Unit test memory ceiling GB`, `Memory window seconds`, `Swap-out limit
MB per second`, `Wait cap minutes`, `Max job minutes`). The enforcer is the script for commands run through it; using it
is advisory (agent judgment). The unit-test form and its limits are in [heavy-jobs.md](heavy-jobs.md).

## Handover after an interrupted run

When a run times out, fails or stops with uncommitted work, before any other agent gets write access to that checkout:

1. Confirm the process has stopped (`ps`, the run's exit status).
2. Capture its state in the briefs folder: `git status`, the diff saved as a patch, the last lines of its log.
3. Keep the work: commit it on the run's behalf as work in progress, or name the files in the next brief.
4. Write the next brief's "Current state" and "What was tried" from that capture.

## Where files go

Sort every file that delegation produces by who will read it:

- **Shared**: documentation, design notes and briefs with lasting value for the project's community or as future usage docs. Put them in the project's normal documentation folders (`docs/`, `specs/` or whatever the project uses) and commit them under the project's rules for public content.
- **Local**: logs, working notes, handoff briefs, captured state from interrupted runs; anything that only serves development on this machine. Put them in the hidden folder `.finolabs/` at the main checkout's root (`git rev-parse --path-format=absolute --git-common-dir`, then its parent): `briefs/` for briefs and notes, `logs/` for logs and final outputs. Keep it out of git with a local `.finolabs/` line in `.git/info/exclude`; the shared `.gitignore` changes only with the user's approval. The host config may name another durable local folder. Temporary directories and session scratchpads are wiped on restart, so never keep briefs there.

When unsure, treat a file as local; promoting it to shared later is a deliberate edit and commit.
