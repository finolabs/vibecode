# A second heavy job by free memory, and one machine-wide run per local gateway install

Status: accepted; in 0.4.4 (owner decision, 26/12/2026: a second heavy job may run when free memory allows it, and a gateway install that serves a local model runs once per machine).

## Why

`heavy_run.py` runs one heavy job at a time on the whole machine. The rule comes from a 16 GB machine that reset under load (`heavy-jobs.md` "Why"). On a machine with 48 GB, release checks waited up to 20 minutes behind an unrelated job of another repository while a third of the memory was free.

A gateway install can serve a model that runs on the same machine. One measured setup held about 21 GB of memory and the whole GPU, almost no CPU, and answered one request at a time. The load average does not show such a run, and the parallel limits count runs per repository, so two repositories can start two runs that then queue behind each other and time out.

## Part A: the second heavy job

Two heavy jobs at most. The second one starts only when all of these hold at the moment it is admitted:

| Condition | Value |
| --- | --- |
| Every gate a heavy job has today | load, memory pressure and swap-outs, unchanged |
| Free memory | at least 12 GB, or `memory_gb` when that is higher |
| Time since the other job started | at least 60 seconds, so its memory use is visible in the reading |
| Repository | known for both jobs, and different; two worktrees of one repository count as the same |
| The other job | a heavy job with a readable, valid holder record |

When one of them fails, the job waits as it does today, and the waiting line names the condition. A machine with less memory rarely has 12 GB free beside a heavy job, so it keeps today's behaviour without a setting.

- Memory held by a loaded local model is already absent from the reading: macOS counts it as wired.
- Two jobs of one repository never overlap, because they share ports, containers and build folders.
- No light run starts while either heavy job runs or waits, and no heavy job starts beside a light run, as today.
- A heavy batch is one heavy job.

### Mechanism

One more lock file, `heavy-2.lock`, beside `heavy.lock`, with the same rules for its location, ownership, twin descriptors, holder record and inheritance.

1. A heavy job first tries `heavy.lock` exclusively, as today. If it gets it and `heavy-2.lock` is free, it is the only heavy job. If `heavy-2.lock` is held, it is the second job and must meet the table above; otherwise it releases `heavy.lock` and waits.
2. If `heavy.lock` is taken, it first checks the other job's holder record (valid heavy holder, live child group, both repository codes, a different repository, 60 seconds) and, when that fails, waits without locking `heavy-2.lock` exclusively. When it passes, it takes `heavy-2.lock` exclusively, repeats those checks there and checks that `heavy.lock` is held exclusively (a shared, non-blocking try fails). If that try succeeds, light runs hold it or it has just become free: the job releases both and tries again from step 1. If it fails, the job must meet the table above; otherwise it releases `heavy-2.lock` and waits.
3. A light admission, after its shared lock on `heavy.lock`, also needs `heavy-2.lock` to be free, else it releases and waits.
4. A process group left by a stopped wrapper counts as a running job for either lock file.

When `heavy-2.lock` cannot be opened safely, heavy jobs run one at a time as today, and light runs keep starting only if `heavy-2.lock` is missing or free. An older plugin version knows only `heavy.lock`; beside a new one there can still be at most two heavy jobs.

The shared sandbox adds `heavy-2.lock` to the lock files a run may write, one file and never the folder. `status` prints both jobs.

There is no new setting. `heavy_jobs.limits` is unchanged, because an older version of the plugin refuses a settings file with a key it does not know.

## Part B: one run per local gateway install on a machine

An install whose entry in `decision-matrix.json` has `"local": true` alongside `gateway` has one run at a time on the machine, counted over every project. Use this marker for an install that serves a model on this machine. Remote gateways use regular project and family slots.

- `ledger.py start` refuses a second start with one fixed line that names the install and the open dispatch. An open dispatch that the ledger already treats as stale does not count.
- `route_pick.py` drops the install with a reason that says its machine slot is in use, and goes on to the next candidate.
- `parallel_slots.py check` keeps its output for families. Its summary names the gateway install when its slot is in use.

A run started without `ledger.py start` is invisible to the slot check. Matrix files without the optional key stay valid.

## Machine defaults

For `n` logical cores, the default load limit is `n × 5/3`, the light load is `n`, and the light-slot count is `n / 3` rounded down and clamped to 2–6. An unreadable core count uses 25, 15 and 3 respectively. An explicit setting wins for its key. Light jobs admit at the lower of the two load limits. `heavy_run.py status` and `/setup doctor` report the effective values and their sources. Default project parallel capacity continues to use physical memory.

## Acceptance

1. Two heavy jobs of different repositories run together when free memory is enough; with less, the second waits and says why.
2. Two heavy jobs of one repository, from two worktrees, never overlap.
3. A third heavy job waits. A light run waits while either job runs, whichever of the two ends first.
4. A killed wrapper whose command still runs keeps its place, for both lock files.
5. A missing, unsafe or refused `heavy-2.lock` gives today's behaviour.
6. A second start of a local gateway install is refused from another project and allowed after the first finishes. A remote gateway can have two open runs.
