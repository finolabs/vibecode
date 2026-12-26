# A second heavy job by free memory, light runs beside a heavy job, and one machine-wide run per local gateway install

Status: accepted; in 0.4.4 (owner decision, 26/12/2026: a second heavy job may run when free memory allows it, and a gateway install that serves a local model runs once per machine; light runs may start beside one heavy job, part C). In 0.4.5 (owner decision, 26/12/2026): light runs may also start beside the job that holds `heavy-2.lock`, and a light run that gives no time stops after 15 minutes.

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
- No heavy job starts beside a light run, as today. Light runs can start beside one heavy job under part C.
- A heavy batch is one heavy job.

### Mechanism

One more lock file, `heavy-2.lock`, beside `heavy.lock`, with the same rules for its location, ownership, twin descriptors, holder record and inheritance.

1. A heavy job first tries `heavy.lock` exclusively, as today. If it gets it and `heavy-2.lock` is free, it is the only heavy job. If `heavy-2.lock` is held, it is the second job and must meet the table above; otherwise it releases `heavy.lock` and waits.
2. If `heavy.lock` is taken, it first checks the other job's holder record (valid heavy holder, live child group, both repository codes, a different repository, 60 seconds) and, when that fails, waits without locking `heavy-2.lock` exclusively. When it passes, it takes `heavy-2.lock` exclusively, repeats those checks there and checks that `heavy.lock` is held exclusively (a shared, non-blocking try fails). If that try succeeds, light runs hold it or it has just become free: the job releases both and tries again from step 1. If it fails, the job must meet the table above; otherwise it releases `heavy-2.lock` and waits.
3. A light admission, after its shared lock on `heavy.lock`, also needs `heavy-2.lock` free of a heavy job or the conditions of part C, else it releases and waits. When `heavy.lock` is taken, part C applies.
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

## Part C: light runs beside one heavy job

Unit tests are light runs. Before this part they waited for every heavy job on the machine, so the test receipts of one repository could wait behind back-to-back heavy test shards of another while the load was low and most of the memory was free.

Light runs may start beside the only running heavy job, whichever of the two locks it holds, when all of these hold:

| Condition | Value |
| --- | --- |
| The heavy job | a readable, valid heavy holder record with a live child group |
| Repository | known for both, and different |
| Time since the heavy job started | at least 60 seconds |
| Free memory | at least 12 GB, or `memory_gb` when that is higher, also for a unit test |
| Load | at most the light load limit |
| Every gate a light run has today | unchanged |

The holder record counts only when its process started before the record was written. That start time comes from `ps`, or on macOS from the kernel's `kern.proc.pid` reading where the shared sandbox refuses `ps`, so delegated runs can start beside a heavy job too.

Load, memory and pressure are read once more during the admission, with the second lock held. When a condition fails, the light run waits and its waiting line names the condition.

Beside the job that holds `heavy.lock`, these light runs hold `heavy-2.lock` shared and one light slot each, up to `Light slots` counted over every light run on the machine. A heavy job needs `heavy-2.lock` alone, so a second heavy job and these light runs never run together. With two heavy jobs running, light runs wait. When the job left holds `heavy-2.lock`, a light run keeps its shared lock on `heavy.lock`, checks that job's holder record and takes a slot. A new heavy job needs `heavy.lock` alone, so it waits for these light runs and stops new ones.

### A run that asks for more than 15 minutes

While a heavy job waits, no new light run starts, so one long light run can hold up the whole machine. A run that asks for more than 15 minutes is therefore a heavy job, whatever its command (owner decision, 26/12/2026). It takes a heavy lock with the gates of a heavy job, light runs of other repositories can start beside it, and one line says why:

`heavy_run: this run asks for 80 minutes, above the 15 minute limit of a light run, so it counts as a heavy job`

- The time asked for is `--max-minutes`, or `--max-minutes-each` for a batch. A batch that gives only `--max-minutes` is judged by that. A batch that gives both is judged by the limit per module, because a light batch gives way to heavy jobs between modules.
- Exactly 15 minutes is still light.
- A run that gives no time keeps the class of its command. A light run that gives no time stops after 15 minutes, or after the saved `max_minutes` when that is lower; in a batch the limit is per module. A run that needs longer gives `--max-minutes` and then counts as a heavy job. A heavy job that gives no time keeps 90 minutes.
- The plugin's own callers: `dev_build.py` asks for 30 minutes, so each approved build command is a heavy job, except `current`, which asks for 15 and stays light. `verify_claim.py` asks for 5 minutes and `checks.py` for none, so their classes do not change.

### Fairness

A waiting heavy job stops new light runs, so it waits for no more than the light runs already started. One kind of waiter does not stop them: a heavy job whose own repository runs the only heavy job. It cannot start before that job ends, so it gives up its shared lock on `heavy-intent.lock` and keeps its mark there, with its repository code in a second table behind the marks. A light run ignores that mark only while the job of the same repository runs. Once the job ends, the mark stops new light runs again. A mark without a repository code, such as one from an older version, always stops them.

A light batch beside a heavy job follows the same rule between its modules: it yields to a waiter that stops light runs and keeps its place otherwise.

### Lock order

Every try is non-blocking. A run that fails a try or a check releases what the admission took before it waits.

| Run | Order |
| --- | --- |
| Heavy, first | `heavy.lock` exclusive, then a momentary exclusive probe of `heavy-2.lock`, which fails while light runs share it |
| Heavy, second | `heavy.lock` exclusive fails, then `heavy-2.lock` exclusive, then the checks |
| Light, no heavy job | `heavy-intent.lock` exclusive, `heavy.lock` shared, a look at `heavy-2.lock`, a slot |
| Light, beside a heavy job | `heavy-intent.lock` exclusive, `heavy.lock` shared fails, `heavy-2.lock` shared, the checks, a slot, then one more look at `heavy.lock` |
| Light, beside the job that holds `heavy-2.lock` | `heavy-intent.lock` exclusive, `heavy.lock` shared, `heavy-2.lock` held, the checks, a slot |

- **No deadlock.** No run blocks on a lock during an admission. A waiting run holds none of the two heavy locks and no slot. The one lock a heavy job keeps while it waits is `heavy-intent.lock`, shared, and a light run that meets it gives way.
- **Never two kinds on `heavy-2.lock`.** The kernel grants it either exclusively to one heavy job or shared to light runs, and each keeps it until its command's process group ends.
- **A new first heavy job.** The heavy job that light runs started beside can end before they do. A heavy job that then takes `heavy.lock` probes `heavy-2.lock`, finds it shared, releases `heavy.lock` and waits. A light run still in admission holds `heavy-2.lock` before its last look at `heavy.lock`. If the first job has ended by then, the light run releases everything. If it has not, any later first heavy job finds the shared lock.
- **A light run and a second heavy job.** Both need `heavy-2.lock`, so the kernel picks one kind and the other waits.

### An older version

A version that knows only `heavy.lock` never sees the shared `heavy-2.lock`. It does read the slot records, and it treats a nonempty record that it cannot decode, or one that names a live group, as a held slot. So a light run writes a fixed text to its slot before its last look at `heavy.lock`, replaces it with the holder record at the launch without emptying the file, and a batch writes the text again between modules. An older heavy job therefore waits from the admission until the light run ends.

### After a crash

The command inherits `heavy-2.lock` and its slot on read-only descriptors, never the main lock. When the wrapper is killed, the command keeps both until it ends, and the slot's holder record covers a group that closed them. A wrapper killed before the launch leaves only the fixed text, which this version reads as a free slot because the kernel lock is gone. An older heavy job waits on that text until a light run of this version uses the slot.

`status` prints `second heavy lock: shared by light runs that started beside a heavy job` with the light slots, and counts a waiter that keeps only its mark. `pause.py status` prints the same line and counts running light runs as remaining work.

## Machine defaults

For `n` logical cores, the default load limit is `n × 5/3`, the light load is `n`, and the light-slot count is `n / 3` rounded down and clamped to 2–6. An unreadable core count uses 25, 15 and 3 respectively. An explicit setting wins for its key. Light jobs admit at the lower of the two load limits. `heavy_run.py status` and `/setup doctor` report the effective values and their sources. Default project parallel capacity continues to use physical memory.

## Acceptance

1. Two heavy jobs of different repositories run together when free memory is enough; with less, the second waits and says why.
2. Two heavy jobs of one repository, from two worktrees, never overlap.
3. A third heavy job waits. A light run waits while two heavy jobs run, and may start beside the one that is left.
4. A killed wrapper whose command still runs keeps its place, for both lock files.
5. A missing, unsafe or refused `heavy-2.lock` gives today's behaviour.
6. A second start of a local gateway install is refused from another project and allowed after the first finishes. A remote gateway can have two open runs.
7. Each condition of part C, missing one at a time, keeps the light run waiting with its reason.
8. A light run and a heavy job that race for `heavy-2.lock` start exactly one kind.
9. A heavy job of a third repository starts after the light runs that already run, not after later ones.
10. `status` and `pause.py` show light runs beside a heavy job.
11. A light wrapper killed beside a heavy job, before or after the launch, leaves nothing that blocks a later run.
12. A light command that asks for 15 minutes is light and one that asks for more is heavy, single or batch and whatever limit is saved. A light run of another repository starts beside the long one.
