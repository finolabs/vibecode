# Heavy-job guard and test scope (release 0.2.1)

Status: implemented; `heavy_run.py` shipped first, and the gate (`scripts/heavy_gate_hook.py`), its installer (`skills/setup/scripts/heavy_gate_setup.py`) and the setup question follow part D. Owner decisions settled 2026-11-08; the exception [Heavy-job gate](../rules/exceptions.md#heavy-job-gate) lands with this spec before any code.

## Why

On 2026-11-08 the owner's 16 GB Mac hard-reset several times (hardware reset counters at 19:32, 19:46 and 20:03, no
kernel panic). The RAM log showed free memory near zero and the compressor holding 5 GB before each reset. Two of the
resets followed, within minutes, a coordinator running eight Python test modules in one command (about 40 seconds
and dozens of child processes) while delegated Codex reviews were running in other worktrees.

Two gaps caused it:

- The only machine-wide guard is an `mkdir` lock recipe in the `delegate` dispatch reference. A command that does not
  use it is not stopped, and the recipe checks neither load nor free memory.
- Nothing tells an agent to run only the tests that cover its change, so a one-constant change ran suites that never
  touched the changed code.

## Decisions settled (owner, 2026-11-08)

- The guard is user-scope: it protects the machine from any agent in any repository, not one repository.
- Test scope is a rule: run only the tests covering the changed code and its traced consumers, never batch more than two modules in one
  command. **Owner decision, 2026-12-08:** manual test runs use the wrapper, which holds the machine-wide lock
  and admits load at or below the one-minute limit. A running review or delegated run does not by itself block
  admission. Since F2 of 0.4.0 (`release-0.4.0.md`), every local test goes through the wrapper: a stored light
  check in `skills/verify/scripts/checks.py` and each brief test `verify_claim.py` runs wait for the lock like any
  other job. The delegate's single run and its matching receipt are the acceptance evidence; the coordinator does not
  rerun the delegate's tests, and a spec's integrated check runs once after its last pull request. The lock covers
  local runs only; the hosted CI command is unchanged.
- **Light slots (owner, 2026-12-09, replacing the 2026-12-08 rule that every manual test run serialises on the
  machine-wide lock):** tests still run only through the wrapper, at most two modules per command; only the
  serialisation of light runs changes. A command is heavy when the part B patterns mark it heavy (the gate's own
  matcher in `heavy_gate_hook.py`, copied unchanged into the `delegate` and `verify` script folders; with no host config or no `Heavy command:`
  line it uses the built-in list, and a `Heavy command:` line that is empty or that `shlex` cannot split makes every
  command heavy, so an unreadable user list fails closed), or when the run asks for more than 15 minutes ([Heavy memory slots](heavy-memory-slots.md) part C); every other command is light. Heavy runs keep the exclusive lock and every gate.
  Up to `Light slots` light runs (accepts a saved value from 1 to 6) share the machine. Each starts only at a one-minute load
  at or below the lower of `Light load` (accepts any positive number) and `Load limit`, with the memory gates of its tier, and never while a heavy
  job holds a lock or waits for one, except beside one heavy job of another repository ([Heavy memory slots](heavy-memory-slots.md) part C). A waiting heavy job blocks every new light start and waits for the running light
  runs to drain. Both values are optional lines under `## Heavy jobs`; an invalid or
  out-of-range value uses the default. The artificial-load refusal stays first for both classes.
- **Batch mode (owner, 2026-12-10):** measured, 61 test modules run as one wrapper call each took 7,698 s of wall
  time for 886 s of test time; the admission readings (load, memory pressure, the swap-out window) took most of the
  rest. `run --batch` runs each module as its own child and normally reuses admission and the lock between modules
  (part A, "Batch"). The limit of two modules per command applies to the plain form; the batch form runs one
  module per child, so it is the way to run a longer list.
- **Enforcement (owner, 2026-11-08):** script and rules, plus the opt-in `PreToolUse` gate on Claude Code (part D). The
  gate is the scoped exception [Heavy-job gate](../rules/exceptions.md#heavy-job-gate), recorded in the same pull request as this spec, and no gate code
  lands before that rule is merged. It never covers Codex or Antigravity.
- **Default thresholds (owner, 2026-11-08):** one-minute load average below 12 and at least 3 GB of free plus inactive
  memory; wait cap 40 minutes.
- **Machine defaults:** A machine with `n` logical cores uses `n × 5/3` for `Load limit`, `n` for `Light load` and
  `n / 3` rounded down and clamped to 2–6 for `Light slots`. The built-in fallback is 25, 15 and 3 when the core
  count is unreadable. Each saved setting overrides its own default. The load gate admits equality and waits above
  the effective limit or when the current load is unreadable.
- **Memory gates (2026-11-11, brief from the owner's coordinator after a read-only review; starting heuristics, not
  measured safe limits):** the load gate passed while the machine paged hard (about 52 MB/s of swap-out at a load below
  12). On macOS a start also needs the kernel's pressure state (`kern.memorystatus_vm_pressure_level`) normal at every
  poll for a 60-second window and swap-outs (`vm_stat`) averaging at most 5 MB/s over that window; the memory minimum
  rises to 4 GB; total swap used has no cutoff. An unreadable required pressure or swap-out reading restarts the
  window. An unreadable swap-out count or free-memory reading can wait until the cap. Under the owner's decision
  of 2026-12-15, a run that requires pressure gives up admission with exit 75 after three consecutive unreadable readings.
  A readable pressure reading resets the count. Other platforms skip the pressure and swap-out gates.
  These host-wide gates apply before admission. Each value is a `## Heavy jobs` key.
- **Pressure update (0.3.5):** `warning` blocks a poll only when the free-memory reading is below `Memory minimum GB`.
  A `critical` reading always blocks. Acceptable pressure and the swap-out rate still have to meet the window.
  A wait that reaches its cap exits 75 with `no test ran:` and the gate that held the start.
- **Targeted unittest update (2026-12-08):** the exact direct form `python3 -m unittest <module> [<module>]`
  (dotted names, no flags or discovery), unless the heavy patterns name it, uses `Unit test memory minimum GB` (default 1.5 GiB, bounds 0.125 to 4,
  at most three decimal places). Critical pressure or unreadable free memory on macOS always blocks.
  Heavy jobs need readable pressure and use `Memory minimum GB`, default 4 GiB. Discovery in any letter case uses heavy admission.
- **Light memory estimate (owner decision, 2026-12-20):** when macOS pressure is unreadable, any light command may
  use a readable free-memory estimate at or above the larger of `Memory minimum GB` and 4 GiB. Plain targeted
  unittests keep their own minimum. This applies even when light slots are unavailable and the command takes the
  exclusive lock. Admission and readmission by estimate keep the full swap-out window. Below its floor, a light
  command waits. Three consecutive polls with unreadable pressure end admission with exit 75 for heavy commands and
  for other light commands when the estimate is also unreadable. Plain targeted unittests keep waiting up to the cap.
- **Unit-tier memory ceiling (2026-12-08):** runtime enforcement replaces the acknowledged limitation that a named
  module can become a heavy suite. For each unit-tier launch, sample the resident bytes of the entire child process
  group immediately and every 15 seconds, including workers left after the leader exits. Equality with
  `Unit test memory ceiling GB` is allowed (default 2 GiB, accepted range 0.125–4 GiB in the canonical
  `## Heavy jobs` section). Above it, send SIGTERM to the group, then SIGKILL if it survives 10 seconds. Report
  `heavy_run: Unit test memory ceiling GB exceeded` once and exit 125. An unreadable or incomplete sample
  while the group is live uses the same stop and exit with a fixed message naming the unreadable ceiling.
  macOS queries group members through libproc (up to 200 members). Linux uses the wrapper's bounded `ps`
  reader with only PGID and RSS columns (256 KiB). Both readers have a five-second sampling budget. The wrapper
  stores no samples or command text. The ceiling acts on observed RSS. Peaks between samples can pass unseen.
  Use the heavy tier for known database, Docker, browser or build workloads.

## A. The script (contract; mechanism is decided when the code is written)

`skills/delegate/scripts/heavy_run.py` runs one command while holding a machine-wide lock. The second heavy lock
and its admission rules are specified in [Heavy memory slots](heavy-memory-slots.md).

- Accountability: the holder records, in the lock file (a light run in its own slot file, never the lock file), its label, repository code and folder name, dispatch id, the program name
  (never arguments, paths or environment values), pids, start time and deadline, so that `status` can say which repository
  and which dispatch started the job. A job past its maximum run time (default 90 minutes, `Max job minutes`; a light run that gives no time: 15 minutes, or `Max job minutes` when that is lower) is stopped
  with SIGTERM then SIGKILL and the wrapper exits 124.
- Usage: `heavy_run.py run -- <command> [args...]` and `status` (which heavy locks are held, the holders' labels and ages
  only when they are known to belong to the current holder, load, free memory; also the light slots in use with
  the same record fields, the effective load limits and light-slot count with their sources, and whether a heavy job is waiting).
- Exclusion: at most two heavy jobs from different repositories run on the machine. The second needs a known heavy holder
  aged at least 60 seconds and at least 12 GB free or the configured minimum, whichever is higher. Light runs exclude
  heavy jobs, except under [Heavy memory slots](heavy-memory-slots.md) part C, and at most `Light slots` light runs run together. A waiter that gives up never disturbs a holder. A holder that dies leaves no state that a later run
  must repair by guesswork, and no cleanup step may race with an acquisition.
- Lifetime: protection lasts until the protected job's whole foreground lifecycle ends, including descendants that the
  command started and left running. Work the script cannot see (a container owned by the Docker daemon) is outside it,
  which is why detached launches are refused (below).
- Identity: each lock's identity survives a relocation of the data root and is independent of recorded text.
  Relocation does not free an occupied lock. `status` never shows a
  label or age that cannot be tied to the current holder; it says "held, owner unknown" instead.
- Gate before start: wait while admission is blocked, the one-minute load average exceeds the limit or is unreadable, or free memory
  is below the minimum. Poll every 15 seconds up to a wait cap (default 40 minutes), then exit 75 with a message that
  names the holder's label and age when known. Load and memory come from `os.getloadavg()` and `vm_stat`, run once per
  poll as fixed argv with no shell; on a platform without `vm_stat` only load is checked and `status` says so. The
  memory gates above add `sysctl -n kern.memorystatus_vm_pressure_level` and the `vm_stat` Swapouts count to each poll.
  A light run checks the lower of `Light load` and `Load limit` instead of `Load limit` alone, and waits while a heavy job holds or waits for the lock or
  every light slot is taken; at the cap it exits 75 the same way, naming the gate that held it.
  Part C of [Heavy memory slots](heavy-memory-slots.md) is the one exception.
- Light slots (mechanism, 2026-12-09; kernel locks only, so a killed process leaves nothing to clean up): a heavy run
  holds a shared `flock` on a separate intent file from its first poll until it starts or gives up (a try that
  collides with a light admission is retried at once, in short pauses, until held or the wait cap ends; before each
  try it writes into its own record of the intent file (one of 16) a mark, its own pid and the system-wide monotonic
  time of its wait cap, which needs no lock, and reads it back; when the mark cannot be written it retries with no
  pause),
  so every waiting heavy run is represented at once, then checks for exclusive admission under the heavy locks.
  A light run takes the intent file exclusively without blocking and holds it across its
  whole admission (a shared `flock` on the main lock, a check that the second heavy lock is free or that its job meets part C of [Heavy memory slots](heavy-memory-slots.md), then an exclusive one on one of `Light slots` slot files, all
  non-blocking; a slot above a lowered `Light slots` that is still in use counts against the new limit), then
  releases it; holding the intent file, it refuses while a current mark is there, so no light run passes a heavy
  run during the pause between its tries (a mark counts, whatever other records hold, while its pid lives and its wait cap has not passed, so a
  heavy run that gave up or ended holds light runs back no longer; an intent file that cannot be read, or one written
  in the last five seconds that holds no whole mark, also counts, fail closed): no light run is admitted while any heavy
  run waits, and a heavy run that arrives
  during a light admission registers right after it. Each lock and slot file is opened twice (owner decision,
  2026-12-10): a writable descriptor that writes the holder record and never takes a lock, and a separate read-only
  open file description (`O_RDONLY | O_NOFOLLOW`, the same safety checks, the same file) on which the wrapper takes
  every admitting `flock` (the main lock shared for light, exclusive for heavy; the slot exclusive). The child starts
  with `close_fds` and only those read-only descriptors passed (`pass_fds`), so it shares the open file description
  that already holds the lock: there is no hand-over and no instant between the launch and the holder record in which
  the lock is free. The child never gets a writable lock or slot descriptor and never the intent descriptor. The
  wrapper keeps the lock until the command and its process group have ended; a killed wrapper leaves the lock held
  for as long as the command, or any process that kept the inherited descriptor, runs. Protection then also rests
  on the holder record, written right after the command starts, which covers group members that closed the inherited
  descriptor: a light run whose slot records a live process group
  of a stopped wrapper takes another slot; a light run waits while either heavy lock records such a heavy group; and a
  heavy run waits while either heavy lock or any light slot file records one; a light slot file that exists but cannot be opened
  read-only or read safely counts as such a record (fail closed), and so does a nonempty record that cannot be
  decoded or validated (an interrupted publication), unless the complete `child` field it still shows names a group
  that is gone; a missing or empty one is free, and publication writes the rest after a short write. `status` counts
  a slot whose kernel lock is free but whose record names a live group as in use, held by a stopped wrapper's live
  group, and reports a heavy job waiting only for a shared holder of the intent file, not for a light admission.
  One start instant, taken right before the launch, sets both the enforced maximum run time and the recorded start
  and deadline. The intent lock works
  without metrics consent; the queue tickets stay a metrics count only. When a slot or intent file's location is
  refused (a link, a foreign owner), a light run uses the main lock exclusively and still checks the second lock,
  still at or below the lower of `Light load` and `Load limit`.
  The shared sandbox allows every lock file (owner, 2026-12-10), so a wrapped run is not such a case.
- Threat model (owner decision, 2026-12-10): the lock prevents accidental overlap between cooperating jobs on this
  machine. It does not stop tampering by code that runs as the same user: such code can reopen the lock files by name
  and rewrite or empty a holder record, and `flock` is advisory, so the command can also release the lock it
  inherited. Keeping lock descriptors from the child is therefore not a protection, and the shared sandbox keeps its
  scope of the nine named lock files. Accepted limit (owner decision, 2026-12-10): when a command starts a worker that
  does not keep the inherited lock descriptors and the wrapper is killed before it writes the holder record, nothing
  holds the lock or records that worker, so a later run can start beside it.
- Known limitation in 0.4.0 (owner decision, 2026-12-10, "Theo đề xuất"): heavy-waiter priority is not guaranteed.
  The pending marks in `heavy-intent.lock` are written without a lock, so two heavy waiters can pick the same record
  and one can overwrite the other's mark and then leave; a failed first write leaves a short unreserved gap too. In
  either case a new light run can start while a heavy job still waits for the lock (code round 4 of the pull request,
  blockers B1 to B3, Acceptance 12 and 13). The heavy job still starts once the light runs drain. The redesign, one
  `fcntl` byte-range lock per waiter record in place of the marks, follows 0.4.0.
- Detached work: `run` refuses a command that asks for detached work: `-d` or `--detach` as an option of `up` or `run`
  in any Compose spelling (`docker compose`, `docker-compose`) or of `docker run` and `docker container run`; exit 64
  with a fixed message that tells the caller to wrap a foreground script that starts, tests and tears down.
- Signals: SIGINT and SIGTERM sent to the wrapper reach the child and the lock is kept until the child has exited;
  a wrapper killed outright with a child alive leaves the kernel lock held by the child's inherited read-only
  descriptor, and its holder record keeps every later start waiting while that child's process group is alive.
- A run inside another `heavy_run.py` lock or slot holder exits 78 before queuing and asks you to call the inner
  command directly, with an exception for the batch's extra workers.
- Exit codes: 64 detached work refused, 75 wait cap, 76 already passed at this head, 77 pause, 78 unsafe lock location or nested run, 124 maximum run time, 125
  unit test memory ceiling, 2 bad usage; otherwise the command's own status. Exit 75 means the wait cap ended and no
  command ran; exit 77 means a pause refused the start; a command that itself exits 75, 76 or 77 is reported as 1. In that
  case `run` prints one fixed stderr line: `heavy_run: the command exited <n>, a code heavy_run reserves; reported as 1`.
- Repeat refusal (owner decision, 2026-12-18): `run` records exit 0 when the Git tree is clean before and after at the
  same head. `heavy_run.py` exits 76 before launching a matching command at the same clean working directory and head and prints the
  time of the pass. `--again '<reason>'` allows a repeat and records the override time. `FNL_NO_RERUN=off` disables
  refusal and batch skips while still recording. The private atomic record keeps at most 512 entries and drops
  entries older than 14 days on write. A delegated worker in the shared sandbox reads and writes the same record in
  its private run folder, which is removed when the run ends. A pass write failure prints one fixed stderr line and
  preserves the command's exit status. Verification can reuse exact-argv passes without a dispatch.
- Batch (owner decision, 2026-12-10): `heavy_run.py run --batch [--max-minutes-each N] -- <python> -m unittest
  <module>...` accepts only module names after `-m unittest` (no option, no `discover`) and, as the program, a bare
  `python3` or `python` or a path to the wrapper's own interpreter; anything else exits 2, and `--max-minutes-each`
  without `--batch` exits 2. Every module runs as `<the wrapper's own interpreter> -m unittest <module>`, so a
  look-alike program is never run. The batch is classified as its modules would be one by one, in both the form
  `python3 -m unittest <module>` and the argv it launches, so a host rule for the wrapper's own interpreter applies:
  heavy when any of them is heavy or the batch asks for more than 15 minutes (its limit per module, when given), else light, and the unit test memory tier and RSS
  ceiling apply when every one is the plain unit test form. It goes through the same entry checks and admission
  (wait, lock or light slot, second pause check), then runs the modules in order, one child each. Heavy batches keep
  the exclusive lock. Light workers keep their slot and shared lock between modules unless a heavy job is waiting
  (part F). Before every module after the first under a continuous admission it rechecks the one-minute load (against the
  limit of its tier) and, where the memory gates exist, the pressure level (critical waits; warning waits
  below the memory minimum). With unreadable pressure, a light batch can use the estimate under the rules in part F.
  A failed recheck polls with the lock held up to the wait cap or
  the batch's end, whichever comes first (no reading or probe starts past that cap, each probe's timeout ends at it,
  and a healthy reading counts only when it came back within it), and a cap that ends, the batch's end, a pause that began (checked before every reading of
  that wait, so a pause releases the lock or slot without waiting for a healthy reading) or a forwarded
  signal stops the batch before the next module. The end and a signal are checked again right before each launch. Each module has its
  own maximum run time (`--max-minutes-each`, default `Max job minutes`, at most 15 for a light module), enforced on its process group as for a single
  command; `--max-minutes`, when given, caps the whole batch, and no module starts after it. The holder record is
  rewritten for each module's child. From a successful launch on, each child is supervised; when its setup (the holder
  record, the output readers or the supervision itself) fails, its group gets SIGTERM, then SIGKILL after 10 s, it is
  reaped, the module reads `STOPPED (setup failed)` and the batch stops (with the record kept when the group survives;
  when the record cannot be written even then, the wrapper keeps the lock until that group is gone).
  A module whose group outlives it stops the batch with its record kept. Output on stdout: per module one line
  `=== <module> rc=<n> <seconds>s <OK|FAILED (failures=a, errors=b)|FAILED (no unittest summary)|FAILED (could not
  start)|TIMEOUT|STOPPED (memory ceiling)|STOPPED (setup failed)>`, a `=== <module> NOT RUN` line for each module
  never started, and one summary line `=== batch: <n> modules, <a> OK, <b> FAILED, <c> TIMEOUT, <d> NOT RUN; tests
  ran <t>, failures <f>, errors <e>; <seconds>s[; stopped: <reason>]`. The deadline
  that governs a module is recorded when it is set, in parallel workers too: only a stop by the default limit per
  module prints the line that names `--max-minutes-each`, and a stop by the batch's end reads `stopped: the batch reached its maximum run time`, however long the cleanup took.
  The raw output is never printed (unit S3 of `docs/specs/review-scope.md` part I, I4, replacing the last 200 lines of
  a module that did not pass): at most the last 64 KiB of its stdout and stderr is kept in memory, and after the
  summary line come, when a module did not pass or a baseline was used, the failure summary of `test_summary.py` (a
  count line, per new failure `<test id> <exception class> <file:line of the top frame inside the repository> <first
  message line, at most 160 characters>`, a `<module> <result>: no failure details` line for a module whose failures
  could not be read, then `cluster <n>: <k> tests at <file:line>: <normalized message>` with `  tests:` and `  rerun:`
  lines, failures being one cluster when their top repository frame and their message with numbers, paths and hex ids
  replaced are equal, and a `baseline:` line listing the baseline failures by id only). In a repository the batch is
  kept under `<data root>/state/test-batches/<repository code>/<batch id>/` (folders 0700, files 0600): `batch.json`,
  a metadata receipt (head, checkout identity digest, clean before and after, baseline commit, time, and per module
  its result, exit code, counts and failing test ids split into new and baseline ones), and `<n>.out`, the kept output
  of each module that did not pass, with `<n>.err`, its stderr alone, from which `test_summary.py <id>` rebuilds the
  report as the live batch read it (`<n>.out` only for a batch kept without it); a line `=== kept as batch <id>; test_summary.py <id> prints this again` names it.
  A batch is kept for 14 days or among the 20 newest of its repository, whichever is fewer, pruned when the next is
  kept; `status purge` removes the folder. When it cannot be kept (no repository, an unsafe data root, the shared
  sandbox), one stderr line says so and the summary on stdout is all there is.
  Exit 0 when every module passed, was skipped using an exact launch pass, or failed only tests in the baseline (a module whose every counted failure was read
  and is in the baseline), 128 + the signal number after a forwarded signal, else 1; the entry and admission
  exits (2, 64, 75, 77, 78) are unchanged. The counts and the test receipt come from the last 8 KiB of the module's
  stderr alone, through the same strict summary parser as a single run; a missing, ambiguous or malformed summary
  counts as unavailable and never stops the batch. The batch's own output (the `===` lines, the failure summary and
  the waiting reports) is handed to one writer thread that writes to the descriptors directly, so a stalled reader of
  stdout or stderr never keeps the lock and never aborts the wrapper at exit: the lock is released first, then the
  wrapper waits at most 30 s for the rest. The lock and slot are released when
  the list ends, on an error and after a signal, and the batch's signal handlers are put back. In a delegated run each
  module that did not fully pass (a zero exit with a skip, no test or no readable summary included) is one
  test-receipt entry, which stores the module name like any receipt: negative evidence
  that hides an earlier dispatch pass. The separate pass record uses the module's actual launch argv and the ordered
  `--together` group when present. A group skips only if every member matches. Skipped modules print `SKIPPED`
  and provide no fresh execution evidence in the batch receipt. Use `--again` for a batch that needs fresh evidence.
  The entries are written after the lock is released, from the clean-state reading taken at each module's end. Without `--batch` the
  single-command behavior is unchanged.
- Baseline (unit S3, review-scope I4): `run --batch --baseline <ref>` (refused without `--batch`; `<ref>` a plain
  branch or commit name, else exit 2) resolves the merge base of `<ref>` and HEAD before admission (none: exit 2) and
  reads `<data root>/state/test-baselines/<repository code>/<commit>.json`, the failing test ids per module of that
  commit. Modules the cache lacks run first under the same admission and lock, as `=== baseline <module> ...` lines,
  in a detached worktree of the commit made with Git hooks off under `<data root>/state/test-baselines/<repository
  code>/work-<random>`, never inside the repository (code review D6), always with the standard environment: baseline
  modules never get the `--pass-env` names, and a cache entry without the `"env": "standard"` marker (one written
  before this rule) is ignored and rebuilt (security review of PR 557, round 2); the worktree and its Git record are removed once
  their ids are cached, keeping no other file. A module whose baseline run timed out, stopped or could not be read is
  not cached and counts as having no baseline failures. One line `=== baseline <commit> built|cached: <n> known
  failures` follows the summary line. A failure whose test id is in the baseline is counted and listed by id only. The
  cache keeps the 20 newest commits per repository for 14 days. When the worktree cannot be made the line reads
  `=== baseline unavailable: ...` and every failure counts as new.
- Hosted annotations (security review D5): not built in unit S3. Reading a hosted run's failure annotations needs the
  `hosted-ci` project setting of unit S1 and its own scoped exception in `CLAUDE.md`; the call it would use is the
  fixed read-only `gh api repos/<owner>/<name>/check-runs/<check run id>/annotations` (GET, no log download).
- Environment: the child and the script's own `vm_stat` launches start with the allowlisted environment of
  `run_env.py` (`run_env.environment()`), the same helper that `verify_claim.py` and `delegate_env.py` use, plus only
  the variable names the caller lists in `--pass-env NAME`; the structural launch-site test in `test_run_hygiene.py`
  covers the new script. The script never prints, logs or stores the environment, the command's arguments beyond a
  40-character label passed with `--label`, or any output (the batch form prints the module names and the failure
  summary, and keeps a module's output only in the private batch folder above; a delegated run's test receipt stores
  the module names, as for a single run). Working folder is the caller's, no shell.
- No network, no hook, no background process.

Review findings carried to the implementation, not decided here: a kernel advisory lock on a never-replaced file was
considered because it needs no stale cleanup; two constraints came from review and bind any mechanism: the lock must
not live only inside the relocatable data root (relocation copies bytes and cannot move a kernel lock), and a
best-effort owner record must never be presented as the current holder's. The implementation pull request carries the
mechanism, its relocation behavior and the tests for both.

## B. Which commands are heavy

`heavy_jobs` in machine settings configures patterns, load limits, the memory minimum and the wait cap. An
unconverted install reads `## Heavy jobs` in its host config. Unset limits use the defaults above and unset patterns
use the built-in list. A pattern is a command-token sequence
matched after splitting the command with `shlex` and skipping leading `NAME=value` words. The owner writes one
pattern per line as `- Heavy command: <words>` (for example `- Heavy command: pnpm test:e2e`); a command is heavy when
its words start with those words, the first compared by its base name. Any such line replaces the built-in list:

- `docker` with `run`, `build`, `compose` or `buildx`; `docker-compose`.
- `playwright test`, also behind `npx` or `pnpm exec`.
- `go test` with an argument containing `contract` or `integration`.
- `python3 -m unittest` or `python -m unittest` with no module name, `discover`, or more than two module names.
- Busy loops in `-e`, `-c` or `--eval` arguments to `node`, `python`, `python3`, `perl`, `ruby`, `bash`, `sh` or `zsh`:
  `while(true)`, `while (true)`, `for(;;)` and `while :`.
- The stress tools `stress`, `stress-ng`, `yes` and `cpuburn`.
- A literal `seq N` with `N > 10` repeating a test command in a shell `for` loop or an `xargs` pipeline with one
  invocation per input.

`heavy_run.py run` refuses these last three patterns with exit 2 and `artificial load is not allowed (checks "Proportion")`.

Default denial fixture: `docker compose up`. Categories a command string cannot show (a real PostgreSQL, large
builds, a repository's whole-package suite) are left to patterns the owner configures, and otherwise to the advisory
rule in part C. `setup delegation` asks for the values, each write after a yes.

## C. Rules for agents (advisory, agent judgment)

- While fixing, rerun failing classes, then run selected modules once after the fix.

- `delegate` replaces the recipe with this script and keeps one Codex or Antigravity run at a
  time per coordinator.
- `checks` gains the test-scope rule above and names `heavy_run.py` for tests and any command the host config marks heavy.
- `coding-router` "Proportion" points to both.
- A repository's own lock script may stay if it calls `heavy_run.py` for machine-wide admission.

## D. The gate (opt-in, Claude Code only)

A `PreToolUse` hook with a `Bash|Monitor` matcher (it makes no decision for `Monitor`), in its own group in the user's Claude Code hook configuration, installed and removed by a script with a dry run and a backup.

- Off unless `Heavy-job gate: on` is recorded under `## Heavy jobs` in the canonical host config after a consent question of its own and a shown preview in `setup delegation`. Unresolvable config means off. `FNL_HEAVY_GATE=off` disables it.
- Canonical launch form: `python3 -I <path>/heavy_run.py run [--label <text>] [--pass-env NAME]... -- <command...>`, or
  the same script run directly as an executable. The path may be absolute or relative. The script applies the
  allowlisted environment itself, so no outer `run_env.py` is required; an outer `python3 -I <path>/run_env.py --`
  prefix is also recognised and skipped. The gate recognises a wrapped command by this grammar: after `shlex` splitting,
  an optional `run_env.py --` prefix, then an optional `python3`/`python` word with `-I`, then a word whose basename is
  `heavy_run.py`, then `run`. The batch form (`run --batch ... -- python3 -m unittest <module>...`, part A) is an
  option of `run`, so it is wrapped by the same grammar; under the built-in list, the same module list run without the
  wrapper stays heavy when it names more than two modules (custom patterns replace that list).
- The command is split into simple commands at `;`, `&`, `&&`, `|`, `||` and newlines, and each is matched on its own,
  so `cd app && docker compose up` is denied and `heavy_run.py run -- docker compose up` is not. A command holding a
  here-document, a subshell, command or process substitution, a comment (`#`), a backslash or an unclosed quote is not
  classified and is allowed; a separator inside quotes does not split.
- It denies one Bash call only when the command matches a heavy pattern (the section's list, else the built-in default
  list in part B) and is not wrapped in that form. The denial is one fixed message that names the script. Anything it
  cannot classify with certainty is allowed.
- Matching is on the command string in memory. The command text is never stored, logged, sent or put in an event. To decide, it reads only the canonical host config, ignores a repository file, and allows on every error.
- Denial record (from 0.3.5; owner decision 4, 01/12/2026; design in the Gate denials section of `docs/specs/dashboard-metrics.md`): after the deny message is fully written, and only when metrics consent is recorded, `FNL_METRICS` is not `off` (in any letter case) and `FNL_STATE_DIR` is unset, it calls `fnl_metrics.record_gate_denial()` under its own 0.3-second bound inside the 2-second limit. That writer reads only the canonical consent record and appends one fixed `heavy_job` line (outcome `denied`, result `gate`, session id `cli`, repository code `00000000`, the time) to the month's event file in the existing `<data root>/state` folder, opened no-follow and nonblocking and written only when the opened file is a regular file owned by the user with one link and mode 0600. It reads no repository file or `.git` metadata, creates no folder and writes no other file, including no error counter. A slow or failed write never changes the answer; an allowed call records nothing.
- It never denies another tool, a prompt, a session start or the user's own stop, and never edits or runs the command.
- Limits: it cannot see work started by a tool other than Bash, by a script a command calls, or by Codex or Antigravity; those rely on the rules in part C.
- Acceptance (synthetic payloads, in-process, no real heavy work): denied when on: `docker compose up`. Allowed:
  `python3 -I /abs/skills/delegate/scripts/heavy_run.py run --label t -- docker compose up --abort-on-container-exit`, the same with
  `run_env.py --` in front, the direct-executable form, a non-heavy command, gate off, config unreadable and malformed
  input. The hook script prints nothing else. Without metrics consent, or with `FNL_METRICS` set to `off` in any letter case or
  `FNL_STATE_DIR` set, it writes no file on any call. With consent, a denied call appends exactly one fixed `heavy_job` line with
  nothing from the command and writes no other file, an allowed call writes nothing, and a recording that raises or stalls past its
  bound leaves the same deny bytes. A month file that is a symlink, a FIFO, a hard link (two links), another owner's file or of a
  mode other than 0600 is left unwritten, with the same deny bytes and exit 0.

## F. Parallel light batches (owner decision, 2026-12-12)

The owner asked to split tests so they run in parallel and to keep only tests that depend on each other in one runner. On one machine, 3,323 recorded runs (1 November to 12 December 2026) waited 178 hours to run 49, and the 2,686 that ran for at most a minute waited 118 hours to run 7: each start first read memory for a full window of 60 seconds.

1. A plain targeted unit test starts at the first poll that reads `normal` pressure, a readable swap-out count, free memory at or above its floor and load at or below its limit. Any other pressure, and every heavy job, keeps the window. When pressure is unreadable, the 2026-12-20 decision allows light commands to use the free-memory estimate at admission, readmission and between modules. The ordinary recheck with readable pressure and the plain unit test recheck remain cheap. Other light commands using the estimate need the full swap-out window. The unit test's own memory ceiling still stops a group that grows.
2. `run --batch --jobs N|auto` (default `auto`) shares a light batch's modules out to as many workers as the machine has light slots, at most N. The first worker is the batch itself. Each other one is a `run --batch` of its own over its share, so admission, the lock, its slot record, limits, signals and reaping are the serial ones. It gives up on a slot after 5 seconds, and the first worker then runs its modules. A heavy batch runs one module at a time.
3. `--together a,b` keeps modules that share state or an order in one worker, in that order. Which modules depend on each other is the caller's judgment (advisory); a group that names a module outside the batch, or one twice, is refused.
4. One receipt lists every module in the order given, with the worktree state read before the first worker starts and after the last one ends, so `merge_check.py` reads it as before. A worker that ends without its results fails the batch.
5. A batch that still has to build a baseline runs serially; the next one finds it cached.
6. Before each later module, including during the resource recheck, a light worker checks the heavy intent lock and pending marks. It yields its slot and shared lock after the preceding module's process group has ended. The first worker queues for ordinary light admission with the time left from its initial admission wait budget, minus any time spent rejoining the queue, and at most until the batch's `--max-minutes` limit. This admission reads load and memory again and checks for a pause. An extra worker returns its completed results so the first worker can run its remaining modules. A pause, signal, expired wait budget or maximum run time can leave modules `NOT RUN`; a receipt with such modules cannot pass.

Limits: shares are dealt out in turn, not by duration, so one long module can outlast the rest. When the wrapper is killed with SIGKILL, an extra worker finishes its share under its own slot and its results are lost.

## Acceptance (behavior; tests use synthetic commands and fake readers, no real heavy work)

1. With a job holding the lock, a second `run` waits and exits 75 when the cap ends without starting its command; the
   holder is unaffected, and a third waiter cannot start while the holder lives.
2. With load above or free memory below its limit, `run` waits. Equality is allowed. Tests inject the readings.
3. Two processes racing for a free lock: exactly one starts its command.
4. A signal sent to the wrapper reaches the child; the lock stays until the child exits. A wrapper killed while a child
   or grandchild runs leaves a holder record, and the next `run` can start only after they end, with no manual cleanup.
   A wrapper killed between the launch and the holder record leaves the lock (a light run's slot too) held by the
   command's group, so the next heavy and light starts wait until it ends. A child holds only the read-only
   descriptors of the main lock and, for a light run, its slot, never a writable lock or slot descriptor or the intent
   descriptor.
5. Relocating the data root while a job holds the lock keeps it occupied.
6. `status` prints held or free, load and free memory, and a label or age only when tied to the current holder;
   otherwise "held, owner unknown". It prints nothing from the environment or the command.
7. A symlinked or foreign-owned lock location is refused.
8. The child's environment contains only the allowlisted names plus the `--pass-env` names; tests compare variable
   names only and never print or inspect values.
9. A command with detached flags is refused with exit 64 before the lock is taken: fixtures `docker compose up -d`,
   `docker-compose up -d`, `docker compose run -d SERVICE` and `docker run --detach IMAGE`.
10. The record carries the repository, dispatch id and program name and nothing path-like; a command past its maximum run time is stopped (exit 124) and the lock is freed.
11. The test module finishes in seconds and starts no Docker or other heavy work.
12. Light runs start beside each other up to `Light slots`; the next one waits and exits 75 at the cap naming the
    slot gate. A light run waits while load is above `Light load`, memory pressure is not normal, or a heavy job holds
    or waits for the lock, outside part C of [Heavy memory slots](heavy-memory-slots.md).
13. Heavy runs wait while any light slot is held. A second heavy run needs its own eligible slot.
14. `Light slots` and `Light load` come from the canonical host config; invalid values use 3 and 15.
15. `status` shows both heavy locks, the light slots in use and a waiting heavy job.
16. A command that exits 75, 76 or 77 makes `run` exit 1 with the fixed reserved-code line; the wait cap still exits 75
    with `no test ran:` and a pause 77.
17. `run --batch` reuses its admission (one memory watch, one light slot per light worker) until a heavy waiter
    makes a light worker yield, and runs each module as its own
    child; a failing module prints its bounded output and the next one runs; a module past its own cap is stopped and
    reported as `TIMEOUT`; a failed recheck waits with the lock held and, at the cap, ends the batch with `NOT RUN`
    lines and a free lock; a pause between modules stops it; a command that is not a module list exits 2. The gate
    allows the wrapped batch form.

## Out of scope

Resource limits on a command (ulimit, cgroups), killing a running heavy job, scheduling and any admission order (waiters that poll first may win; first-come-first-served is not promised), and any enforcement for Codex or Antigravity.

## Consumers to trace

`delegate` SKILL and `references/dispatch.md`, `references/host-template.md`, `checks`,
`coding-router` "Proportion", `setup` delegation feature, data-root relocation (`data_location.py`) and the data-root resolver, the shared-copy check, `README.md` and the changelog.
