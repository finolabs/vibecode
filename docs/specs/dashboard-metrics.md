# Dashboard metrics: effort scorecard, quota per dispatch, merge gate, heavy-job queue

Status: accepted; owner decision 01/12/2026: all four metrics ship in 0.3.5; docs only, no code yet; implementation split into P0 (schema and disclosures) and P1 to P4 below; owner decisions 5 and 6 and the narrower choices taken after the round-1 to round-3 reviews are in "Settled decisions".

Depth: DEEP, trigger `privacy` (new fields in the ledger and new usage events, and a new read of the quota cache at dispatch time).

## Goal

Four questions the dashboard cannot answer today, each tied to an action:

| # | Metric | Question | Action it supports |
| --- | --- | --- | --- |
| 1 | Model x effort scorecard | Which runner, model and effort earns first-pass acceptance at each kind and level? | Lower the effort where it changes nothing; raise it where reruns pile up. |
| 2 | Quota spent per dispatch | How many percentage points of a pool does one dispatch at a given model and effort cost? | Size budgets and the weekly floors from measured spend, not guesses. |
| 3 | Merge gate outcomes | Why does `merge_check.py` block, how long from the last approval to the merge, and how often does a merge go over a block? | Fix the gate step that blocks most; see how often the owner overrides. |
| 4 | Heavy-job queue | How long do heavy jobs wait, how often do they give up, and how long is the queue? | Change the load or memory limit, the wait cap, or the test scope. |

## Constraints (owner rules this spec keeps)

- Metadata only: no prompt, code, command text, label text, path, pull request title, body, author or repository name. A new event field goes through `SCHEMA` in `scripts/fnl_metrics.py`, `docs/specs/usage-metrics.md` and `PRIVACY.md` (the Conventions section of `CLAUDE.md`).
- Usage events are written only with recorded metrics consent and `FNL_METRICS` not `off`, through the one checked command writer `fnl_metrics.record_command` (shared definitions), which checks both itself; no new writer calls `fnl_metrics.record` or its `append`. No new consent question: every new event holds only counts, times and values from closed sets, stays local and is covered by the existing retention, purge and revoke controls (`usage-metrics.md` "Setup, consent and retention"). That reuse needs the new events listed in `PRIVACY.md`, the `setup` consent text (`skills/setup/references/features/metrics.md`) and `status` (the What is recorded section of `skills/status/SKILL.md`), as `usage-metrics.md` requires. Existing consent turns the new writers on as soon as their code lands, so these disclosures land first: `PRIVACY.md` in this pull request, the setup and status text in P0, which every writer package (P2, P3) waits for.
- Ledger fields are not usage events: they live in `<data root>/ledger.jsonl`, which is written whatever the metrics consent, like `install`, `level` and `pick_rank` today. The new `effort`, `quota_start` and `quota_finish` fields need no metrics consent (owner decision 5, 01/12/2026): they are dispatch records like the ledger's model, agent and time fields. They are deleted the way every ledger field is: deleting `ledger.jsonl` removes them, and they never leave the machine.
- Every other new write that is not a ledger field is gated on metrics consent: the queue tickets of metric 4 are created, counted and pruned only when `fnl_metrics.enabled()` is true; without consent `queue` is `null` and no ticket is written. Tickets a killed wrapper left behind are removed by the next consented enqueue (dead pid) and by `status purge` (metric 4, "Ticket lifecycle").
- The dashboard copy is gated too: the two ledger-derived blocks (`scorecard`, `quota_spend`) reach `data.js` only when `fnl_metrics.enabled()` is true, like the event-derived blocks. Without consent, or with `FNL_METRICS=off`, both are `null`, the ledger readers are not called, and `missing` gives the consent reason. The ledger fields themselves stay outside consent (owner decision 5); only their copy into the dashboard needs it.
- No new hook, no new network call (owner decision 6, 01/12/2026: `auto_merge.py merged` looks nothing up), no process snapshot, no new probe reading. The ledger reads the quota cache only; it never runs `quota_probe.py read` or any program.
- Failure never blocks: any error while building or writing a new field or event writes nothing (or leaves the field out) and changes neither the command's output nor its exit code. `record_command` swallows its errors and counts nothing (no `errors.count` or `errors.last` write), so a refused or failing command write is not shown in the dashboard's writer-error count; that is the cost of not following the state folder's paths.
- Another branch (routing resolver) is changing `merge_check.py` and `ledger.py` now. P1 and P2 add new functions and touch only the call sites named below; they change no existing function body beyond those call sites, which the package table names as explicit exemptions.

## Shared definitions

- **Statistics.** Two named statistics, one calculation each:
  - `p50` and `p90` (the dashboard's wait, run and approve-to-merge times) are nearest rank on the ascending list: `p(q) = values[ceil(q * n) - 1]` for `n >= 1`, `None` for `n = 0`; implemented once in `refresh.py` as `nearest_rank(values, q)`.
  - `median_pp` (metric 2, computed in `ledger.py`) is `statistics.median`, the mean of the two middle values for an even count, as `summary_rows` computes its medians. The page labels it "median", never "p50".
- **Too small to judge.** A group with fewer than five runs (or pairs) carries `"small": true`; the page shows its count and an open mark, never a shaded rate, like the existing delegation table.
- **Sessionless events.** The three new usage events (`merge_gate`, `merge`, `heavy_job`) are written by commands and by the gate, not by the metrics hook, so their session id is the fixed constant `fnl_metrics.COMMAND_SID = "cli"`, never a value read from the environment. The schema enforces it: `build_event` raises and `valid_event` returns false for any of these three events whose `sid` is not exactly `COMMAND_SID`, so an ID-shaped session id that the common check would admit is still refused on both the write and the read path (P0). `refresh.py` keeps these events out of every session-based and repository-based number (sessions, router coverage, activity calendar, running live counts, the repositories pane and project registration) through one tuple `SESSIONLESS = ("merge_gate", "merge", "heavy_job")`, so the existing numbers do not move. Their `repo` code is used only by the merge join of metric 3.
- **Checked command writer.** `fnl_metrics.record_command(event, cwd, **fields)` (P0) is the only writer of the three command events; `merge_check.py`, `auto_merge.py` and `heavy_run.py` call it, and `record_gate_denial()` is a fixed call to it. It never calls `append`, `state_dir`, `ensure_dir` or `bump_errors`, and does exactly this:
  1. Returns `False` unless `event` is one of `SESSIONLESS`; returns `False` at once when `FNL_METRICS` is `off` in any letter case (the comparison `enabled()` uses) or `FNL_STATE_DIR` is set to any value (an override it does not follow; with consent recorded, `state_dir()` without that variable is always the canonical folder, since `consent.json` lives there, so no older XDG folder can be in use).
  2. Reads the consent record with `read_consent()` (canonical `<data root>/state/consent.json`) and returns `False` when it is absent or invalid.
  3. Computes `repo`: `NEUTRAL_REPO` when `cwd` is `None` (the gate's call; no `.git` is read), else `repo_code(cwd)`. Builds the line with `build_event(event, COMMAND_SID, repo, fields)`, which applies every schema check.
  4. Opens `<data root>/state` as an existing folder through `data_root.data_folder("state")` without `create` (it creates no folder); returns `False` when it is missing or refused.
  5. Opens that folder's `events-YYYY-MM.jsonl` relative to the folder's descriptor with `O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC`, mode 0600, and checks the opened descriptor with `fstat` before writing anything: a regular file (`S_ISREG`), owned by the effective user, `st_nlink == 1` and permission bits exactly 0600. Any other target (a symlink, which the open refuses; a FIFO or device, which the nonblocking open cannot stall on; another owner; a hard link to another file; a file of a wider or narrower mode, including one the umask created narrower) is closed unwritten and `False` is returned. The existing `append` creates the month's file with mode 0600, so a normal store passes.
  6. Writes the line in one `os.write`, checks the whole line was written, closes the descriptor and returns `True`.
  7. Catches every exception and returns `False`; it writes no other file.
  Because every step is bounded (no lock, no blocking open, one write), a refused or broken target cannot hold a command before it exits, and the command's output and exit status never depend on the return value.
- **Neutral repository code.** `fnl_metrics.NEUTRAL_REPO = "00000000"`, the `repo` of every event the heavy-job gate writes; it names no repository and is never registered as a project. The schema binds it both ways for `heavy_job`: `result` `gate` requires `repo` `NEUTRAL_REPO` and `queue` null, and any other `result` refuses `NEUTRAL_REPO` (checked in `build_event` and `valid_event`, P0).
- **Model display name.** A ledger `model` is free text, so the dashboard never exports it raw. The mapping lives in `ledger.py` (P1), beside `route_pick.py` and `assignments.py`, as `display_model(model)`:
  1. A non-string, or a string that does not match `^[a-z0-9][a-z0-9.\[\]-]{0,63}$`, is `other`.
  2. The fixed words `app` and `default` (the model words `route_pick.choice` prints for the Antigravity desktop and for a family with no matrix cell) map to themselves.
  3. Canonical form: one trailing effort suffix matched by `route_pick.SUFFIX` (`-low` to `-max`) is removed, because `route_pick.choice` adds or rewrites that suffix on routed Antigravity ids and suffixed pins, and the effort is its own column. `gemini-4-hydrogen-medium` and `gpt-6.2-sol-high` read `gemini-4-hydrogen` and `gpt-6.2-sol`.
  4. The canonical form is shown when it is a known model, else `other`. Known models are exactly the models of `route_pick.MATRIX` (all kinds, families and levels) and the two orchestrator constants of `route_pick.py`: fixed ids that ship in the plugin's code. A model named only in the user's `## Assignment matrix` is `other`, even when it is a real model id: `assignments.MODEL` admits any word of up to 64 characters, so a pin can hold a project or customer label, and the mapping never reads that file.
  5. Any exception gives `other`. `route_pick` is imported from `ledger.py`'s own folder and does not change.
  `refresh.py` passes `model_key=ledger.display_model` to the ledger readers, and builds neither ledger block when the ledger lacks it, so `scorecard_rows` and `quota_rows` group on the display name and compute every rate and median over the merged group. The default `model_key` is the identity, so the ledger's own `summary` output prints the stored model unchanged (local text the user reads, not dashboard data).
- **Runner.** A ledger start's `install` when present, else its `agent`. That value is local: the ledger's `INSTALL` pattern admits any suffix of up to 24 letters and digits (`claudeacme`), so an install name can hold a label. The dashboard therefore gets `display_runner(start)` (P1, in `ledger.py`): the start's `agent`, a word of the closed `AGENTS` set, never the install. Labelled installs of one family merge into its agent word on the page; the ledger's own `summary` keeps the install. `refresh.py` passes `runner_key=ledger.display_runner` with `model_key`, and when the ledger lacks it the two blocks are `null` (an older ledger), never the raw install.
- **Reader boundary.** `load()` only checks that a record's required keys exist, so `scorecard_rows` and `quota_rows` (P1) first sort every start and finish into valid or invalid with one function, `reader_record(rec)`:
  - A start is valid only when `id` is a string; `ts` is a string that `datetime.fromisoformat` parses to a time with a UTC offset of zero (as `ledger.now()` writes it); `kind` is in `KINDS`; `agent` in `AGENTS`; `install` absent or a string that `INSTALL` matches in full; either `level` an int 1 to 5 (not a bool) or `grade` in `GRADES`; `model` a string; `project` and `task` strings; `effort` absent or a string (a value outside `EFFORTS` reads `unset`).
  - A finish is valid only when `id` is a string; `ts` parses as above and is not before its start's `ts`; `outcome` is in `OUTCOMES`; `rework_rounds` is an int (not a bool) from 0 to 999 (the writer refuses a negative value and has no upper limit; a larger value, which no real loop reaches, is treated as invalid so one line cannot dominate a mean).
  - A pair is used only when both its start and its finish are valid. Any other pair (an old or hand-edited line, a path or label in one of these fields, an unparsable time, a text or float `rework_rounds`) is left out of every row and every count, `unmeasured` included; the readers never raise on it. `summary_rows` and the ledger's other readers are unchanged.
  - Overlap fails closed on what it cannot read (metric 2): a start with an unparsable `ts` counts as overlapping every dispatch of its family and account; a start whose `agent` or `install` fails counts for every family; a valid start whose finish is invalid or missing counts as still open.
  The `task` and `project` values are used only to compare valid starts for the escalation rule and are never exported.
- **Quota family, account and cache label of a dispatch.** Family: `claude` for agent `claude`, `claude-session` or `subagent`; `codex` for `codex`; `agy` for `antigravity`; none for `zcode` (never measured). Account: the install the dispatch spent, `claude` when `install` is absent or equals `claude`, else `install`; `default` for `codex` and `agy`. The quota cache is keyed by the user's own label, and `route_pick.install_lines` accepts two spellings per Claude account, so the lookup takes the same two, in this order:
  1. For the default Claude account, the labels `default` and `claude`; for a labelled account `claude<x>` (such as `claudework`), the labels `<x>` (`work`) and `claude<x>`; for `codex` and `agy`, `default` only.
  2. When exactly one of the account's labels has an entry in the cache, that entry is the dispatch's reading.
  3. When none has one, or both do (two entries could hold different readings for one account, and nothing says which is current), there is no reading: `quota_snapshot` returns `None`.
  The overlap rule compares the family and the account, never the cache label, so a start recorded as `claudework` and one as `claude` with a `work` label in the cache are told apart, and two starts of `claudework` overlap whichever label held their readings.
- **Pool key.** `<group name>/<window>` from the quota cache (`session/5h`, `week-all/weekly`, `codex/5h`, `gemini/weekly`), where the name is one of `quota_probe.NAMES[family]` and the window is `5h` or `weekly`. A group whose window is `unknown` is left out. The cache allows up to 64 groups per entry, but at most four names per family and two windows give at most 8 distinct keys, so the snapshot never overflows. When several groups of one entry share a key (the cache allows repeats, such as two `other/weekly` groups), one is kept: the lowest `remaining_fraction`, then on a tie the earliest `reset_time`; groups equal on both are the same reading.
- **Primary pool** (the one the spend metric measures) is chosen once, from the start snapshot: `claude` reads `session/5h`; `codex` reads `codex/5h`; `agy` reads `<assignments.pool(model)>/5h` when the start snapshot holds it, else `<assignments.pool(model)>/weekly`. The finish snapshot is read at that same key; when it lacks it (for example the start held a 5-hour group and the finish only a weekly one), the dispatch is unmeasured (`no_snapshot`), so a weekly reading is never subtracted from a 5-hour one.

## Metric 1: model x effort scorecard

### Ledger field (P1)

`ledger.py start` gains `--effort {low,medium,high,xhigh,max,planner,app,none}` (argparse `choices`, so any other value exits 2 with argparse's message). The start record gets `"effort": "<value>"` only when the flag is given; without it the key is absent, as `install` is today. The coordinator passes the third word of the `route_pick.py pick` line (`effort=<level>`). `route_pick.py` can also print `effort=app` (Antigravity desktop) and `effort=none` (no effort flag); the coordinator passes those too, so the scorecard keeps them apart from `unset` (owner decision 2, 01/12/2026). Enforcer: argparse validates the value; passing it is advisory (agent judgment), documented in `skills/delegate/references/route.md` and `loop.md`.

Constants in `ledger.py`: `EFFORTS = ("low", "medium", "high", "xhigh", "max", "planner", "app", "none")` and `EFFORT_RANK = {"low": 1, "medium": 2, "high": 3, "xhigh": 4, "max": 5}` (`planner`, `app` and `none` have no rank).

### Reader (P1)

New function `scorecard_rows(since=None, project=None, model_key=None, runner_key=None)` in `ledger.py` (`model_key` and `runner_key`, when given, map the stored model and the start before grouping; see the model display name and the runner in the shared definitions). It reads `load()` and keeps finished dispatches with the same exclusions as `summary_rows` (closed late, `deferred`), and only pairs that pass the reader boundary (shared definitions); escalation candidates E must be valid starts too. Group key, in this order:

| Key | Value |
| --- | --- |
| `kind` | the start's `kind` |
| `level` | the start's `level` when it is an int 1 to 5, else `GRADES.index(grade) + 1` |
| `runner` | the runner (shared definitions), through `runner_key` when given |
| `model` | the start's `model`, through `model_key` when given |
| `effort` | the start's `effort` when it is in `EFFORTS`, else `"unset"`; `app` and `none` stay their own values |

Each row: the five keys, then `runs` (int), `first_pass` (float 0 to 1: accepted with `rework_rounds == 0`, over runs), `rework` (mean `rework_rounds`, rounded to one decimal), `escalations` (int), `small` (`runs < 5`).

**Escalation.** A dispatch D is escalated when another start E exists with the same `project`, `task` and `kind`, `D.ts < E.ts <= D.ts + 7 days`, and either `EFFORT_RANK[E.effort] > EFFORT_RANK[D.effort]` (both ranked) or `E.model != D.model`. Each D counts at most once; the count belongs to D's group. E need not be finished. The task label is free text the coordinator writes, so a relabelled rerun is not seen (stated in the tooltip).

Rows sort by `kind` in `KINDS` order, then `level`, then `runs` descending, then `runner`, `model`, `effort`.

The ledger's `summary` command prints these rows under a new `--scorecard` flag, which takes `--since`, `--project` and `--json` (a text table, or the JSON list). `summary` without the flag is unchanged.

### Data (P4)

`refresh.py` builds `scorecard` with `scorecard_metrics(ledger, start)`, only when `fnl_metrics.enabled()` is true (Constraints), calling `ledger.scorecard_rows(since=start.isoformat(), model_key=ledger.display_model, runner_key=ledger.display_runner)` only when the ledger has all three functions (an older ledger yields `None`). The example's runner is an `AGENTS` word:

```json
"scorecard": {
  "rows": [{"kind": "implement", "level": 3, "runner": "claude", "model": "claude-opus-5-5",
            "effort": "medium", "runs": 7, "first_pass": 0.714, "rework": 0.4, "escalations": 1, "small": false}],
  "effort_unset": 12,
  "truncated": 0
}
```

`effort_unset` is the sum of `runs` over all rows with effort `unset`, counted before the cap. At most 80 rows are kept, in the reader's order; `truncated` counts the rows dropped. `scorecard` is `null` when there are no rows, with `missing.scorecard` set to the ledger note (or `"no finished runs in this period"`), and `null` without consent or with `FNL_METRICS=off`, with `missing.scorecard` set to the consent reason (`NO_CONSENT`, or `"metrics are off (FNL_METRICS=off)"`).

### Page (P4)

Overview, a full-width pane `model x effort` after the second band. One heatmap per kind that has rows (implement, review, advise, committee, in that order), each with rows `runner · model · effort` (at most 12 per kind: the exported rows of that kind with the most runs) and columns levels 1 to 5. A cell's shade is the primary-color ramp of `first_pass`; its text is the whole percent; a small group is an open cell (border only) with `n<5`, no shade and no percent. Tooltip, 5 lines, each within 80 characters: `runs 7`; `first pass 71%`; `rework rounds 0.4 (mean)`; `escalations 1`; `escalation: later run, same task, more effort or new model`. A note under the pane gives `effort_unset` ("N runs recorded no effort"). The disclosure gains a `model x effort` table with every exported row (at most 80); when `truncated` is above 0 its caption adds "N more rows in the ledger summary" (the ledger's summary command with its scorecard flag lists them all).

## Metric 2: quota spent per dispatch

### Ledger fields (P1)

New function `quota_snapshot(agent, install, model)` in `ledger.py`. It imports `quota_probe` from its own folder and reads the cache with `quota_probe.state_folder(read_only=True)` and `quota_probe.read_cache(folder)` only (never `read_family`, `command` or any function that runs a program). It finds the dispatch's family, account and cache entry (shared definitions: exactly one of the account's two labels must have an entry) and returns:

```json
{"measured": "2026-12-01T03:04:05Z",
 "pools": {"session/5h": {"remaining": 0.62, "reset": "2026-12-01T06:00:00Z"},
           "week-all/weekly": {"remaining": 0.80, "reset": "2026-12-05T00:00:00Z"}}}
```

`measured` is the cached entry's `measured`; `pools` holds one group per pool key (shared definitions: windows `5h` and `weekly` only, repeats resolved by lowest fraction then earliest reset), so at most 8, with `remaining` the cached `remaining_fraction` and `reset` the cached `reset_time`. Every time is re-serialized as `quota_probe.stamp(quota_probe.timestamp(value))` before it is stored, never copied as the cached string, and `remaining` is stored only when it is an `int` or `float` (not a `bool`), finite and from 0 to 1. It returns `None` for `zcode`, a missing family, an account with no entry or with entries under both of its labels, a cache that cannot be read, an entry with no group left after the window filter, and on any exception. It copies the reading whatever its age; whether a stored reading was current is the reader's decision (`stale` below). Keeping the reset time is what tells a window reset from spend (owner decision 3, 01/12/2026).

- `cmd_start` adds `"quota_start": <snapshot>` to the start record when the snapshot is not `None`, computed before `finish_lock()` is taken.
- `finish_locked` adds `"quota_finish": <snapshot>` to the finish record when the snapshot is not `None`, for the agent, install and model of the start line, except for a `--retro` finish, which never gets one.

`valid_snapshot(value, family)` decides whether a stored snapshot counts. It is valid only when: `value` is a dict whose keys are exactly `measured` and `pools`; `measured` is a string equal to its own re-serialization; `pools` is a dict of 1 to 8 entries, each key `<name>/<window>` with the name in `quota_probe.NAMES[family]` and the window `5h` or `weekly`; each value is a dict whose keys are exactly `remaining` and `reset`; `remaining` is an `int` or `float`, not a `bool`, finite and from 0 to 1; `reset` is a string equal to its own re-serialization. Anything else (an extra or missing field at any level, a foreign pool key, a NaN, a time with an offset or that does not parse) counts as absent. `load()` keeps accepting lines with or without these keys; only the readers apply `valid_snapshot`.

### Reader (P1)

New function `quota_rows(since=None, project=None, model_key=None)` in `ledger.py` (`model_key` as for `scorecard_rows`). For every finished dispatch kept by `summary_rows`' exclusions whose start and finish pass the reader boundary (shared definitions; the overlap rule below also counts starts and finishes that fail it, as the reader boundary's last rule says) it decides measured or one unmeasured reason, checked in this order.

A reading is **current** at a time `t` when its primary pool's `reset` is after both `t` and the reading's `measured`, and no later than `measured` plus the pool's window (5 hours for `5h`, 7 days for `weekly`) plus 15 minutes: the bound the quota cache uses for a fresh reading (the Conventions section of `CLAUDE.md`). A reading whose reset was already past when it was measured, or lies beyond one window, describes no live pool.

| Reason | When |
| --- | --- |
| `no_snapshot` | the family is none, or `quota_start` or `quota_finish` is absent or fails `valid_snapshot`, or the primary pool chosen from the start snapshot is missing from either snapshot |
| `no_later_reading` | the finish reading's `measured` is not after the start's `ts`, or is after the finish's `ts` |
| `stale` | the start reading's `measured` is after the start's `ts` or more than 30 minutes before it; or the start reading is not current at the start's `ts`; or the finish reading is not current at its own `measured` (an expired finish reading, such as one measured after the reset it reports, so the same reset time at both ends cannot pass as same-window spend) |
| `window_reset` | the two primary-pool `reset` times differ by more than 120 seconds (the pool reset during the run) |
| `overlap` | another start on the same family and account has `ts` before the finish reading's `measured`, and either no valid finish or a finish `ts` after the start reading's `measured`; or any start that fails the reader boundary counts by its last rule |

A measured dispatch's drop is `round((start remaining - finish remaining) * 100, 1)` percentage points of its primary pool; a negative drop is kept, not clamped. Rows group measured dispatches by `family`, `pool` (the primary pool key), `model` (through `model_key` when given) and effort (as metric 1); each row: those keys, `pairs`, `median_pp` (`statistics.median` of the drops, then rounded to one decimal; shared definitions), `small` (`pairs < 5`). The function returns:

```json
{"rows": [{"family": "claude", "pool": "session/5h", "model": "claude-opus-5-5", "effort": "medium",
           "pairs": 6, "median_pp": 3.5, "small": false}],
 "measured": 6,
 "unmeasured": {"no_snapshot": 20, "stale": 3, "no_later_reading": 9, "window_reset": 1, "overlap": 4}}
```

Rows sort by `pairs` descending, then the keys. The ledger's `summary` command prints it under a new `--quota` flag with the same options.

Most dispatches will be unmeasured: a later reading exists only when something read the pool during the run (a coordinator routing another dispatch, or the user running `quota_probe.py read`), and the ledger never starts one. Interactive use of the same install during the run, which the ledger cannot see, also lands in the drop. The overlap rule removes only what the ledger knows about. The page says both.

### Data (P4)

`refresh.py` `quota_spend_metrics(ledger, start)`, only when `fnl_metrics.enabled()` is true (Constraints; otherwise `null` with the consent reason in `missing.quota_spend`), copies `ledger.quota_rows(since=start.isoformat(), model_key=ledger.display_model)` into `quota_spend` (guarded by `hasattr` for both functions), keeping at most 40 rows in the reader's order and adding `truncated`, the count of rows dropped. `quota_spend` is `null` when `measured + sum(unmeasured)` is 0; `missing.quota_spend` then says `"no finished runs in this period"`.

### Page (P4)

Overview, a pane `quota per dispatch` in a new third band, right column. Horizontal bars of `median_pp` per `model · effort` (label above the bar on a phone): the first 8 exported rows (the reader sorts by `pairs`); a small group is an outlined bar with `n<5`. Caption: `measured M of T finished runs`. Tooltip of a bar, 4 lines, each within 80 characters: `pool session/5h`; `pairs 6`; `median drop 3.5 pp`; `includes any interactive use of that install`. Tooltip of the caption: each unmeasured reason with its count, one per line. The disclosure gains a `quota per dispatch` table with every exported row (at most 40, with the same "N more rows in the ledger summary" caption when `truncated` is above 0) and the unmeasured counts.

## Metric 3: merge gate outcomes

### Events (P0 schema, P2 writers)

| `event` | Fields | Written by |
| --- | --- | --- |
| `merge_gate` | `pr` (int, `_pr`), `passed` (bool), `reasons` (list), `kinds` (list), `mode` (`plain`, `independent`, `auto-merge`) | `merge_check.py`, once per run that prints `MERGE OK` or `MERGE BLOCKED`, and once per run that prints `UNKNOWN` after the pull request was requested (recorded as `passed: false` with the one reason `unknown`, so the page counts it as blocked) |
| `merge` | `pr` (int, `_pr`), `via` (`auto`, `owner`) | `auto_merge.py record` (`via=auto`) and the new `auto_merge.py merged` (`via=owner`) |

`fnl_metrics.py` gains:

- `BLOCK_REASONS = ("no-review", "rework-verdict", "independence", "fallback", "router-marker", "checks", "write-access", "merge-state", "unknown")`. `merge-state` is beyond the brief's list; owner decision 1, 01/12/2026.
- `MERGE_KINDS = ("code", "security", "docs", "ui")`, `GATE_MODES = ("plain", "independent", "auto-merge")`, `MERGE_VIA = ("auto", "owner")`.
- `_ordered_subset(values, allowed, high)`: true for a list of at most `high` distinct strings from `allowed`, in `allowed` order. `reasons` uses `(BLOCK_REASONS, 9)`, `kinds` uses `(MERGE_KINDS, 4)`.
- `_bool(v)`: `v is True or v is False`.
- `valid_gate_pairs(fields)`: `passed` is true exactly when `reasons` is empty. `build_event` and `valid_event` check it, like `valid_judge_pairs`.

A `merge_gate` or `merge` event never holds the repository name, title, body, author, head, a path or line text. The repository appears only as the common `repo` code of the working folder, as for `review` events, and only when that folder is a checkout of the repository the command was given.

**Repository binding.** Both commands take an explicit `--repo owner/name` and may run from any folder, so an event is written only when the working folder's checkout is that repository; otherwise nothing is recorded and the command's output and exit code do not change. Both writers decide with one function, so a gate run and a merge from the same checkout always agree: `merge_binding(repo, cwd)` in `auto_merge.py` (P2), which `merge_check.py` imports from its own folder, as it already imports `auto_merge` for `--auto-merge`. It is true only when all of these hold, and false on any doubt or exception:

0. The Git configuration scope is fixed: the checkout's own config, the global config under `HOME` (`$HOME/.gitconfig` and `$HOME/.config/git/config`) and the system config, which is exactly what `checkout_origin` reads, since it passes only `PATH` and `HOME` to Git. A caller whose environment would make its own Git read another scope is refused before any Git runs: the binding is false when any variable whose name starts with `GIT_CONFIG` (`GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`, `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_COUNT` and its `GIT_CONFIG_KEY_<n>`/`GIT_CONFIG_VALUE_<n>`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG`), or `XDG_CONFIG_HOME`, `GIT_DIR`, `GIT_WORK_TREE` or `GIT_COMMON_DIR`, is present with any value. So the reader and the caller's Git never resolve the origin under different configurations; a user who sets one of these gets no merge events.
1. `target(repo)` is not `None` (a well-formed `owner/name`).
2. `project_store.identity(cwd)` is `found`, and `origin_target(ident)` equals `push_target(ident)` and `target(repo)`, as `project_value` does. This reads only the checkout's own Git config file and returns `None` on a URL rewrite, an include or a per-worktree config in it.
3. `merge_check.checkout_origin(project_progress.find_root(cwd))` (imported inside the function) returns the same owner and name, compared case-insensitively. This is the effective origin as `git remote get-url` resolves it for a fetch and a push in the scope of step 0, with the global (under `HOME`) and system rewrites applied, so a global `insteadOf` that points the origin elsewhere makes the two readers disagree and nothing is recorded. `checkout_origin` does not change.

No network call is made: step 3 runs the local `git remote get-url` twice, and only after `fnl_metrics.enabled()` is true. The event's `repo` is then `fnl_metrics.repo_code(cwd)`, the same code the metrics hook gives a `review` event posted from that checkout, which is what the join below relies on.

### Writer in `merge_check.py` (P2)

Two new functions and one call site:

- `gate_reasons(lines)`: maps each output line that starts with `BLOCK` to a reason, by prefix:

  | Line prefix | Reason |
  | --- | --- |
  | `BLOCK <kind> review: no counted verdict` | `no-review` |
  | `BLOCK <kind> review: took the low-risk lane` | `no-review` |
  | `BLOCK <kind> review: latest verdict is` | `rework-verdict` |
  | `BLOCK independent` | `independence` |
  | `BLOCK same-family review` | `fallback` |
  | `BLOCK router marker` | `router-marker` |
  | `BLOCK author lacks write access` | `write-access` |
  | `BLOCK checks` | `checks` |
  | `BLOCK merge state` | `merge-state` |
  | any other `BLOCK` line | `unknown` |

  It returns the distinct reasons in `BLOCK_REASONS` order.
- `record_gate(repo, number, passed, reasons, kinds, mode)`: inside `try`/`except Exception: pass`, returns without writing unless `auto_merge.merge_binding(repo, os.getcwd())` is true; then imports `fnl_metrics` from its own folder and calls `fnl_metrics.record_command("merge_gate", os.getcwd(), pr=int(number), passed=passed, reasons=reasons, kinds=kinds, mode=mode)` (shared definitions: the checked command writer). It prints nothing. The binding check runs only after `fnl_metrics.enabled()` is true, so without consent no `git` runs for it.
- Call site in `main`: after the `MERGE OK` or `MERGE BLOCKED` line is printed, `record_gate(args.repo, args.number, ok, [] if ok else gate_reasons(lines) or ["unknown"], <required kinds in MERGE_KINDS order, with docs dropped when code is present, as main computes>, mode)`; in the `UNKNOWN` branch after the pull request was requested, `record_gate(args.repo, args.number, False, ["unknown"], [], mode)`. `mode` is `auto-merge` with `--auto-merge`, else `independent` with `--independent`, else `plain`. `passed` is the gate's `ok`, not the auto-merge answer: `AUTO-MERGE NO` with `MERGE OK` is `passed: true`.
- No event for `--kinds`, `--lane` or `--ci-context` runs (they decide no merge, and hosted CI has no consent), nor for a usage error (exit 2 before the pull request is read).

### Writer in `auto_merge.py` (P2)

- `record`: after the merges log is written and before the chat line is returned, call the new `record_merge(repo, number, "auto")`. `record_merge` wraps, in `try`/`except Exception: pass`, `merge_binding(repo, os.getcwd())` (after `fnl_metrics.enabled()`) and `fnl_metrics.record_command("merge", os.getcwd(), pr=number, via=via)`, and returns what `record_command` returned. `record`'s existing `gh pr view` check is unchanged; nothing new is looked up.
- New command `merged --repo owner/name --pr <n>`: makes no `gh` call and no other network call (owner decision 6, 01/12/2026). The merge time is the time the command runs, the event's `ts`. It calls `record_merge(repo, number, "owner")` and prints `Recorded the merge of #<n>.` when it wrote, else `Not recorded: metrics are off or this checkout is not <owner/name>.`; both exit 0. Exit 2 on bad arguments, like `record`. It writes nothing to `merges.jsonl` (that log is for auto-merges only). The session that merged on the owner's go runs it right after the merge, from the checkout of that repository (advisory, agent judgment; the Pull requests section of `skills/review-gate/SKILL.md` says so). Since nothing verifies the merge, a `merged` run for a pull request that was not merged records a merge anyway; the tooltip says merges on the owner's go are as reported.

**Counting merges once.** A pull request merges at most once, so `refresh.py` counts at most one `merge` event per `(repo, pr)`: the earliest one among all retained events. Later `record` or `merged` runs for the same pull request (retries, or both commands for one merge, with the same head or not) are ignored by every number, so they cannot inflate the totals. No head is stored for this. Deduplication runs before any date window (below), so a retry inside the period whose original is still retained but falls before the period counts nowhere. Only an original that retention has already deleted lets a later retry count, once; the page's tooltip says merges are counted within retention.

**Override** is derived, not stored: in `refresh.py`, a counted `merge` event is an override when the latest `merge_gate` event with the same `repo` code and `pr` and an earlier `ts` has `passed: false`, and unchecked when there is none. A merge on the owner's go after a `MERGE OK` is neither.

### Data (P4)

`refresh.py` `merge_gate_metrics(events, start)` takes every valid retained event (the list `fnl_metrics.read_events()` returns, which `build` already reads as `recorded_events`), not the period's slice, and works in this order:

1. Counted merges: the earliest `merge` event per `(repo, pr)` over all retained events.
2. Joins: for each counted merge, the override, unchecked and approve-to-merge lookups search all retained `merge_gate` and `review` events with an earlier `ts`, so a gate verdict or an approval just before the period still joins.
3. Window: only then are the counted merges filtered to `ts >= start`; `merges` and `approve_to_merge` count those. `runs`, `passed`, `prs`, `reasons` and `weeks` count the `merge_gate` events in the period (`weeks` in its own 12-week span).

```json
"merge_gate": {
  "runs": 41, "passed": 23, "prs": 17,
  "weeks": [{"runs": 3, "passed": 2}],
  "reasons": {"no-review": 9, "rework-verdict": 4, "independence": 0, "fallback": 0, "router-marker": 1,
              "checks": 6, "write-access": 0, "merge-state": 2, "unknown": 1},
  "approve_to_merge": {"n": 12, "p50_min": 38, "p90_min": 410},
  "merges": {"auto": 5, "owner": 9, "override": 2, "unchecked": 3}
}
```

- `weeks` has exactly 12 entries aligned with `week_of` (the KPI sparks' weeks); `reasons` always has all nine keys and counts runs that carried each reason (one run can carry several); `prs` counts distinct `(repo, pr)` pairs.
- `merges` counts counted merges only (one per `(repo, pr)`); `override` and `unchecked` are subsets of `auto` plus `owner`.
- `approve_to_merge`: for each counted `merge` event, the latest `review` event with the same `repo` and `pr`, `verdict` `APPROVE` and an earlier `ts`; minutes between them, as whole minutes rounded down; nearest-rank p50 and p90. Merges with no such review are left out of `n`. Review events are best effort (`usage-metrics.md`), and the tooltip says so.
- `merge_gate` is `null` when there are no `merge_gate` and no `merge` events; `missing.merge_gate` is then the consent or no-events reason, or `"no merge check recorded yet"`.

### Page (P4)

Overview, third band, left column, pane `merge gate`. It is a new pane beside the existing small `review gate` pane of `docs/specs/dashboard-tabs.md`, which stays where it is (beside router coverage) and keeps its content: the review gate shows review rounds and first-pass approval from `review` events; the merge gate shows what `merge_check.py` decided and how merges went. Neither replaces the other. A 12-week column chart of runs, each column split into passed (primary color) and blocked (the secondary brand color, as the router bar uses it), with a 2 px gap. Under it, horizontal bars of block reasons with a nonzero count (single primary color, value at the tip). Then one line: `approve -> merge p50 38m · p90 6h50m · overrides 2`. Tooltips, at most 4 lines each, each within 80 characters, never a repository label or hash: a column gives week, runs, passed, blocked; a reason bar gives its count and one fixed sentence of at most 80 characters that explains the reason; the line gives `n 12`, `unchecked 3`, `joins best-effort review events by PR number` and `owner merges as reported; counted within retention`. The disclosure gains a `merge gate` table: one row per week and one per reason, all of them.

## Metric 4: heavy-job queue

### Event (P0 schema, P3 writer)

| `event` | Fields | Written by |
| --- | --- | --- |
| `heavy_job` | `outcome`, `result`, `last_wait`, `wait_s`, `run_s`, `queue` | `heavy_run.py run`, once per run that passed argument validation; the heavy-job gate hook, once per denial, through its own writer (below) |

| Field | Type and values |
| --- | --- |
| `outcome` | `ran`, `gave-up-memory`, `gave-up-timeout`, `denied` |
| `result` | classified by the branch of `run` that returned, never by the exit number alone: `ok` (the command exited 0), `failed` (the command exited with any other status, including its own 124 or 127), `stopped` (only the wrapper's maximum-run-time branch, `timed_out`), `start-failed` (only the branch where `subprocess.Popen` raised `OSError`), `detached` (the detached-launch refusal, exit 64), `paused` (either pause check, exit 77), `unsafe-lock` (`open_lock` refused, exit 78), `gate` (denied by the heavy-job gate hook), `none` (gave up, exit 75) |
| `last_wait` | the kind of the last poll that did not start the command: `none` when the first poll started it (or nothing was polled), else `lock`, `load`, `memory`, `orphan` (a stopped wrapper's group still ran) or `cap` (the cap ended before a late attempt). A later successful poll keeps the last unsuccessful poll's kind, so a job that waited for memory and then ran has `last_wait` `memory`. |
| `wait_s` | int, 0 to 86400: whole seconds from entry to start, give-up or refusal, capped |
| `run_s` | int 0 to 86400 when `outcome` is `ran` (0 for `start-failed`, which never ran), else `null` |
| `queue` | int 0 to 99 (capped), or `null` when unknown or without metrics consent: other wrappers waiting when this one enqueued |

Pairs that `valid_heavy_pairs(fields)` enforces:

- `ran` goes with `ok`, `failed`, `stopped` or `start-failed`, any `last_wait` and a non-null `run_s`; `start-failed` has `run_s` 0.
- `denied` with `detached`, `unsafe-lock` or `gate` has `wait_s` 0, `last_wait` `none` and `run_s` null. `denied` with `paused` has `run_s` null and any `wait_s` and `last_wait`: the first pause check (before the lock) records 0 and `none`; the second (with the lock held, after a wait) records the wait it made.
- A give-up has `result` `none`, a null `run_s` and a `last_wait` other than `none`; it is `gave-up-memory` when `last_wait` is `memory` and `gave-up-timeout` otherwise. The memory rule binds only the give-ups; `ran` and `denied` may carry `last_wait` `memory`.

`fnl_metrics.py` gains `HEAVY_OUTCOMES`, `HEAVY_RESULTS`, `HEAVY_WAITS` with these values and `_count(v, high)` (an int, not a bool, from 0 to `high`).

The event never holds the label, the command, the executable name, the dispatch id, a path or the lock record.

### Gate denials (P0 writer, P3 call)

`denied` covers refusals by `heavy_run.py` itself and, with `result` `gate`, denials by the heavy-job gate hook (owner decision 4, 01/12/2026; the gate's scoped exception in `CLAUDE.md` changes in this pull request). The gate does not use `fnl_metrics.record`, whose path reads the checkout's `.git` metadata for the repository code, honors the `FNL_STATE_DIR` override and the older XDG folder, and writes `errors.count` and `errors.last` on failure. It uses `record_gate_denial()` in `fnl_metrics.py`, which takes no argument and is exactly one call, `record_command("heavy_job", None, outcome="denied", result="gate", last_wait="none", wait_s=0, run_s=None, queue=None)`, inside `try`/`except Exception`, returning nothing. Through the checked command writer (shared definitions) that call:

- returns at once when `FNL_METRICS` is `off` in any letter case or `FNL_STATE_DIR` is set;
- reads only the canonical consent record, and records nothing without it;
- uses the session id `cli` and the repository code `NEUTRAL_REPO`, reads no `.git` metadata and nothing from the hook input, the command, the working folder or the environment beyond those two variables;
- opens the existing `<data root>/state` folder without creating it, and appends one line to the month's event file only when the opened file is a regular file owned by the user with one link and mode 0600, opened no-follow and nonblocking;
- writes no other file (no `errors.count` or `errors.last`) and raises nothing.

Ordering and time in `scripts/heavy_gate_hook.py` (P3): the hook writes `MESSAGE` with `os.write(1, MESSAGE)` exactly as now and checks that it returned the full length (the message is under 1 KiB, so one write to the pipe is whole and unbuffered). Only then, while the deny response is already delivered, it re-arms the timer with `signal.setitimer(signal.ITIMER_REAL, bound)`, where `bound` is the smaller of 0.3 seconds and what is left of the existing two-second budget measured with `time.monotonic()` from the start of `main`; when nothing is left it does not record. It then calls `record_gate_denial()` inside `try`/`except Exception: pass`. When the bound expires the existing alarm handler ends the process with `os._exit(0)`, which loses only the event: the denial was written before. A slow, stalled or failed write never changes the answer, an allow path never records, and a classification failure still allows (the existing `Uncertain` and `except Exception` paths are unchanged).

### Writer in `heavy_run.py` (P3)

Both copies (`skills/checks/scripts/heavy_run.py`, `skills/delegate/scripts/heavy_run.py`) stay byte-identical.

- **Wait kind.** Where `resource_wait` and the loop in `run` set `reason`, set a parallel `wait_kind` from `HEAVY_WAITS` (`load`, `memory` for both free memory and the pressure/swap-out watch, `lock`, `orphan`, `cap`). Never classify by parsing the reason text. A new function `resource_wait_kind(config, watch=None)` returns `(reason, kind)` (`(None, None)` when the resources allow a start) and becomes `run`'s only poll entry point; `resource_wait(config, watch=None)` stays as `return resource_wait_kind(config, watch)[0]` for any other caller. Because `run` no longer calls `resource_wait`, P3 migrates the two existing tests that patch it to drive `run`, `test_the_wait_cap_is_checked_before_a_late_attempt` and `test_a_slow_resource_reading_that_crosses_the_wait_cap_starts_nothing` in `tests/test_heavy_run.py`: each patches `resource_wait_kind` instead, with a stub of the same signature returning `('busy', 'load')` or `(None, None)`, and keeps every assertion it has now (exit 75, no attempt after the cap, `busy` in stderr; exit 75, the marker not created, the lock free). A new case asserts that patching `resource_wait` alone no longer affects `run`, so a later test cannot silently patch the wrong function. `last_wait` starts as `none` and is set to `wait_kind` on every poll that does not start the command; the poll that starts it leaves it unchanged.
- **Queue tickets**, only when `fnl_metrics.enabled()` is true (otherwise no folder or ticket is touched and `queue` is `null`). Right after `open_lock()` succeeds, `enqueue()`:
  - opens `heavy-waiting` under `data_root.anchor_folder(create=True)` relative to the anchor's descriptor, creating it with mode 0700 when absent, with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW`, and keeps that descriptor open for every later step; it refuses (no ticket, `queue` `null`) unless `fstat` shows a folder owned by the user with mode exactly 0700, so a symlinked or unsafe folder is refused;
  - creates its own ticket with `os.open(str(pid), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600, dir_fd=folder)` and keeps the ticket's device and inode;
  - scans with `os.scandir(folder)` on a duplicate of the folder descriptor (a lazy iterator, so the folder is never read whole into a list), stopping with `queue` `null` as soon as it reaches the 201st entry of any name. An entry counts only when `re.fullmatch(r"[1-9][0-9]{0,6}", name, re.ASCII)` matches the whole name (so a trailing newline or a non-ASCII digit is refused) and its value is up to 4194304, before the name is parsed, stat'ed or unlinked; it must also not be its own pid, and `os.stat(name, dir_fd=folder, follow_symlinks=False)` shows an empty regular file owned by the user with mode exactly 0600; any other entry is neither counted nor touched. A counted ticket whose pid answers `os.kill(pid, 0)` or raises `PermissionError` is a live waiter. One whose pid raises `ProcessLookupError` is pruned: it is unlinked with `dir_fd=folder` only when a second no-follow `stat` still shows the same device and inode, so a ticket replaced in between is left alone. Any other error gives `queue` `null`.
  - `dequeue()` unlinks its own ticket through the same descriptor, only when it still has the device and inode it created, when the wait ends (start, give-up or refusal), in a `finally`, then closes the descriptor.
  No `ps`, `pgrep` or other program runs. A recycled pid can count a ghost waiter; accepted.
- **Ticket lifecycle.** A ticket is an empty file whose name is a process id; it holds no content. It normally lives only while its wrapper waits. A wrapper killed with `SIGKILL` (or a crash of the machine) skips the `finally` and leaves its ticket behind; it is removed in two ways, and nothing else keeps it:
  - the next consented `enqueue` by any wrapper prunes it once its pid no longer exists (above);
  - `status purge` removes every ticket: P0 adds `purge_tickets()` to `fnl_metrics.py`, which opens `heavy-waiting` under `data_root.anchor_folder()` without `create` (absent: nothing to do, complete), applies the same folder checks and the same full-name and file checks as the scan, unlinks each ticket that passes (live or dead: purge is the user's explicit delete) after the same device and inode recheck, leaves every other entry alone, removes the folder with `rmdir` relative to the anchor only when it is then empty, and returns `(removed, complete)`. It does not share the scan's 200-entry cutoff: it walks the lazy `scandir` iterator to its end, with its own bound of 10,000 entries examined (eligible or not), so no ticket is skipped because ineligible entries came first. `complete` is false when that bound was reached or the folder was refused. `purge_store()` does not change; P0 changes `cmd_purge` in `skills/status/scripts/refresh.py`, the one purge command, to call `fm.purge_tickets()` after `fm.purge_store()` inside its own `try` (an error counts as incomplete), add `removed` to the files it reports, and, when the purge was incomplete, print one more fixed line, `purge: ticket folder not fully purged; run purge again`, after its usual summary (exit 0; the rest of the purge is done either way). A rerun continues, since removed tickets no longer count against the bound; a folder of more than 10,000 entries that are not tickets stays incomplete and says so on every run. Revoking consent stops new tickets at once; existing ones go at the next purge or are pruned by a later consented run. `PRIVACY.md` and the setup consent text state this.
- **Recording.** New function `record_job(outcome, result, last_wait, wait_s, run_s, queue)` imports `fnl_metrics` from its own folder and calls `fnl_metrics.record_command("heavy_job", os.getcwd(), ...)` (the checked command writer) inside `try`/`except Exception: pass`, printing nothing. `run` calls it once on each return path after the argument checks, classified by the branch that returns (the field table): the detached refusal, both pause checks, the `open_lock` refusal, the give-up, the `Popen` failure (`ran`, `start-failed`, `run_s` 0), the `timed_out` return and the command's own status. Exit 2 (bad usage) records nothing. Times come from `time.monotonic()`.
- P3 copies `fnl_metrics.py` into neither skill: P0 does.

### Data (P4)

`refresh.py` `heavy_job_metrics(events, today)` over the last 14 local days:

```json
"heavy_jobs": {
  "days": [{"date": "2026-11-18", "ran": 4, "gave_up": 1, "denied": 0, "peak_queue": 2}],
  "outcomes": {"ran": 30, "gave-up-memory": 2, "gave-up-timeout": 3, "denied": 1},
  "results": {"ok": 25, "failed": 4, "stopped": 0, "start-failed": 1},
  "wait_s": {"n": 30, "p50": 12, "p90": 600},
  "run_s": {"n": 30, "p50": 240, "p90": 1500},
  "peak_queue": 3
}
```

`days` has exactly 14 entries, oldest first; `peak_queue` per day and overall is the largest non-null `queue`, or `null` when all are null. `wait_s` is over `ran` jobs only (a give-up waited the whole cap and is counted in `outcomes`). `heavy_jobs` is `null` when the window holds no `heavy_job` event; `missing.heavy_jobs` is then the consent or no-events reason, or `"no heavy job recorded in 14 days"`.

### Page (P4)

Now, a pane `heavy jobs, last 14 days` between `running now` and `repositories, last 24 h`. Fourteen daily columns of runs (primary color) with give-ups stacked on top in the secondary brand color and a 2 px gap; denials are a count in the tooltip, not a segment. Beside or under the chart, three figures: `wait p50 / p90`, `give-ups` (sum of both give-ups), `peak queue`. Times format as `12s`, `10m`, `1h05m`. Tooltip of a column, at most 5 lines: date, ran, gave up, denied, peak queue. Tooltip of the figures: "wait counts jobs that ran; queue counts other waiting wrappers when a job joined". The Now disclosure gains a `heavy jobs` table with one row per day, all 14, and the outcome and result counts. The Now badge does not change.

## Page rules for all four panes (P4)

- Values reach the DOM only through `textContent` or attributes; the existing grep test for `innerHTML`, `outerHTML`, `insertAdjacentHTML` and `document.write` covers the new code.
- The four new blocks reach `data.js` only through the existing `js_text` serializer in `refresh.py`, which escapes the whole object; no new serialization path is added.
- Models reach the page only as display names from the plugin's own routing table (shared definitions); runners only as `AGENTS` words through `display_runner`, never an install name; kinds and efforts only from the closed sets the reader boundary checks; no ledger task label, install name, assignment-matrix name, path or repository name is exported.
- The two ledger-derived blocks are built only with metrics consent and `FNL_METRICS` not `off` (Constraints).
- A missing block keeps its pane at full size with placeholder shapes and the `missing.<key>` reason, as every pane does now.
- Tooltip lines are built from numbers and fixed strings, at most the line counts above, each at most 80 characters; the fixed strings given above all fit.
- Each disclosure table holds exactly the rows its block exports (the caps above), and says so in its caption when rows were dropped.
- Phone width (below 560 px): bars put the label above the bar; heatmaps and tables scroll inside their own container; the page never scrolls sideways.
- No new fragment, storage key or remote resource. The five-second reload keeps the new tables' open state with the existing mechanism.
- `tests/fixtures/status-sample.json` gains the four blocks with synthetic values, so the reviewable preview shows every pane.

## Privacy text

`PRIVACY.md` gains the section "Dashboard metrics (from 0.3.5)" in this pull request (text there), its Heavy-job gate section states the gate's one narrow write, and `docs/specs/usage-metrics.md` lists the three events in its event table. Summary: the ledger keeps the effort passed at dispatch and two copies of the dispatched install's cached quota fractions, reset and reading times, without metrics consent like its other dispatch fields (owner decision 5), deleted with `ledger.jsonl`; usage events, only with metrics consent, record merge-check outcomes as fixed reasons and kinds with the pull request number, merges with the number and whether they were automatic, and heavy jobs as an outcome, wait, run time and queue count; the scripts write those events only through the checked command writer, and merge events not at all under a Git configuration override; queue tickets exist only with consent, and a ticket a killed wrapper left is removed by a later consented run or by `status purge`, which says when it could not finish; the ledger-derived dashboard blocks exist only with consent and show routing-table model ids and agent words only; nothing else, nothing sent. The `setup` consent text (`skills/setup/references/features/metrics.md`) and the What is recorded section of `skills/status/SKILL.md` list the new events and the tickets in P0, before any writer lands.

## Tests

| Package | Module | Cases |
| --- | --- | --- |
| P0 | `tests/test_metrics.py` | each new event builds and validates; every enum rejects a foreign value; `reasons` and `kinds` reject duplicates, wrong order, non-lists and over-long lists; `passed` with reasons and blocked without reasons are rejected; a bool is not accepted as a count and a count is not accepted as a bool; `wait_s`, `run_s` and `queue` caps; each `valid_heavy_pairs` rule both ways, including `ran` with `last_wait` `memory` accepted, `denied`/`paused` with a nonzero wait accepted, `denied`/`gate` with a nonzero wait rejected, `start-failed` with `run_s` other than 0 rejected; `COMMAND_SID` is `cli` and no environment variable changes it; a `merge_gate`, `merge` or `heavy_job` event with a valid-looking other session id (such as `abc-123`) is refused by `build_event` and by `valid_event`; a `heavy_job` with `result` `gate` and a repository code other than `00000000` or a non-null `queue`, and one with another `result` and `00000000`, are refused on both paths; `record_command`: writes one valid line for each of the three command events under consent and returns `True`, refuses any other event name, and returns `False` writing nothing in every case listed next for the gate; an unsafe target (each case below) leaves a calling command's output and exit status unchanged (driven through a stub command that records and then prints and exits); a write that would block (a FIFO) returns at once; `record_gate_denial`: writes exactly one valid fixed line with sid `cli` and repo `00000000` under consent; writes nothing with consent absent, with `FNL_METRICS` set to `off`, `OFF` or `Off`, with `FNL_STATE_DIR` set, or with the state folder missing (and creates no folder); refuses, writing nothing into the target, a month file that is a symlink, a FIFO (and returns without blocking), a hard link (`st_nlink` 2), a file of mode 0644 or 0400, and a file of another owner where the test can create one (skipped otherwise, and said so); never reads `.git` (a checkout whose `.git` is unreadable still records the same line); a failing append raises nothing and leaves `errors.count` and `errors.last` absent; `purge_tickets` removes canonical tickets (live and dead), leaves a non-ticket name, a symlink, a name with a trailing newline and a non-empty file alone, removes the folder only when empty, does nothing when the folder is absent (complete), refuses a symlinked folder (incomplete); a valid ticket placed after 250 ineligible entries is removed (no 200-entry cutoff) and the purge is complete; with the bound patched low, a ticket beyond it survives, `complete` is false and a second call removes it; `purge_store` is unchanged and still deletes the events when the ticket folder is refused; `COPIES` lists the two new copies and the copies stay equal |
| P0 | `tests/test_refresh.py` | purge cases only: `status purge` removes tickets and adds them to the count; an incomplete ticket purge prints the fixed line, exits 0 and still removes events, `data.js` and `projects.json`; a ticket folder that raises counts as incomplete |
| P1 | `tests/test_ledger.py` | `--effort` accepted and stored for every value including `app` and `none`, refused outside the enum, absent without the flag; `quota_snapshot` for a Claude default and a labelled install, Codex and an Antigravity pool by model, `None` for ZCode, a missing label, an unsafe or corrupt cache; each supported alias read alone: the default account cached as `default` and as `claude`, `claudework` cached as `work` and as `claudework`; `None` when both labels of one account have entries; overlap: a `claudework` start whose reading was cached under `work` and another `claudework` start whose reading was under `claudework` overlap, and a `claude` start does not overlap a `claudework` one; an entry with a repeated pool key keeps the lowest fraction, and on equal fractions the earliest reset; `unknown`-window groups are dropped; an entry of 64 groups yields at most 8 pools; stored times are re-serialized, not copied; `valid_snapshot` rejects an extra or missing field at each level, a foreign pool key, a bool, NaN or out-of-range fraction, an offset or unparsable time, and more than 8 pools; `quota_probe.read_family` and `command` patched to raise are never called; `quota_finish` written at finish and never for `--retro`; old lines without the new keys still load; `display_model` fixtures, one each: a table model routed with no pin (`claude-sonnet-5-5`), a routed Antigravity id with an added suffix (`gemini-4-hydrogen-medium` to `gemini-4-hydrogen`), a suffixed Codex id (`gpt-6.2-sol-high` to `gpt-6.2-sol`), an orchestrator, `app`, `default`, and `other` for a model named only in an assignment matrix (with a matrix file present that names it, and the file never opened), for content-shaped values that pass `assignments.MODEL` (`acme-roadmap`, `customer-x-q4`), an arbitrary string, an over-long string, a string holding markup or a path, a non-string, and when `route_pick` cannot be imported; `display_runner` returns the `agent` word for `claudeacmeproject`, `zcodeclient` and an absent install, never the install; the reader boundary: an old record whose `install` holds a path, whose `agent` is a label outside `AGENTS`, or whose `kind` is outside `KINDS` is left out of `scorecard_rows` and `quota_rows` rows and counts, and such a start still marks an overlapping dispatch as `overlap`; malformed-start fixtures (`ts` not a string, an unparsable `ts`, a `ts` with a non-zero offset, `model` a number) and malformed-finish fixtures (`ts` unparsable or before the start, `outcome` outside `OUTCOMES`, `rework_rounds` as `"2"`, `1.5`, `true`, `-1` and `1000`) are each left out of rows and every count without raising, and a start with an unparsable `ts` makes a measured dispatch of the same family and account `overlap`; `scorecard_rows` grouping, level fallback from grade, `unset` effort kept apart from `app` and `none`, `small`, escalation by effort and by model, no escalation after 7 days or across tasks, `model_key` merges two models into one row; `quota_rows` one fixture per unmeasured reason plus a measured pair; a finish reading with the same reset time as the start whose `measured` is after that reset is `stale`, not measured; a start reading whose reset lies beyond one window plus 15 minutes after its `measured` is `stale`; an Antigravity pair whose start holds a 5-hour pool and whose finish only a weekly one is `no_snapshot`, the 120-second reset tolerance, overlap with an open and a finished neighbour, a negative drop kept, `median_pp` of an even count is the mean of the two middle drops; `summary --scorecard --json` and `summary --quota --json` shapes |
| P2 | `tests/test_merge_check.py` | `gate_reasons` for each prefix in the table and for an unknown `BLOCK` line; every conditional producer driven end to end through `main` with a stubbed pull request, each recording its reason in the stored event, not only in `gate_reasons`: a same-family fallback that is not granted (`fallback`, under `--independent --fallback-family`), a missing or wrong router marker (`router-marker`, only when the pull request needs one), failing checks (`checks`), a merge state that is not clean (`merge-state`), the author without write access (`write-access`), and each review and independence line; a run with two producers at once records both reasons in `BLOCK_REASONS` order; a producer whose condition does not apply (no router marker needed, no fallback asked) adds no reason; one event per verdict run with the right `mode`, `kinds` and `passed`; `AUTO-MERGE NO` after `MERGE OK` records `passed: true`; `UNKNOWN` after the request records `passed: false` with `["unknown"]` and counts as blocked; an `UNKNOWN` before the request (usage) records nothing; nothing for `--kinds`, `--lane`, `--ci-context`, a usage error, without consent, or when the binding fails (and no `git` runs without consent); the event's `repo` equals the code a `review` event from the same checkout gets; the session id is `cli` with `CLAUDE_CODE_SESSION_ID` set; the write goes through `record_command` (patching `fnl_metrics.record` and `append` to raise changes nothing); a recording failure and a month file that is a FIFO or of mode 0644 leave output and exit code unchanged and return promptly |
| P2 | `tests/test_auto_merge.py` | `record` writes `merge` with `via=auto`; `merged` writes `via=owner`, runs no `gh` (patched to raise) and no other program than the two `git remote get-url` calls, never touches `merges.jsonl`, refuses bad arguments with exit 2; nothing without consent, with exit 0 and the fixed "Not recorded" line; an unsafe month file (a FIFO, a hard link) gives the same "Not recorded" line and exit 0 promptly; `record` twice and `record` then `merged` for one pull request write two lines that the dashboard counts once (P4 checks the count); `merge_binding` on shared fixture checkouts, each run with the test's own `HOME` (a temporary folder; `HOME` is one of the two variables `checkout_origin` passes to Git, so a rewrite written there reaches its subprocess) and with every variable of step 0 removed from the environment: a plain origin of `--repo` (true), a local `insteadOf` (false), a global `insteadOf` in the test `HOME`'s `.gitconfig` that points the origin elsewhere (false: the two readers disagree), the same rewrite in the test `HOME`'s `.config/git/config` (false), a push URL of another repository (false), an origin of another repository (false), not a checkout (false); refusal before Git: with a plain origin, each of `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_COUNT`, `GIT_CONFIG_PARAMETERS`, `XDG_CONFIG_HOME` and `GIT_DIR` set makes it false with no `git` run (subprocess patched to raise); the cases that rely on the system config having no URL rewrite for github.com skip, and say so, when `git config --system --get-regexp insteadof` prints one; for each fixture `merge_check.record_gate` and `auto_merge.record_merge` both record or both record nothing, and when both record, under the same `repo` code |
| P3 | `tests/test_heavy_run.py` | one event per return branch with the right `outcome`, `result`, `last_wait`, `wait_s` and `run_s`: command exit 0; another exit; the command's own exit 124 and 127 recorded as `failed`; the wrapper's maximum run time as `stopped`; a `Popen` failure as `start-failed` with `run_s` 0; 64; 77 at entry (wait 0, `none`) and at the second pause check after a wait (its real wait and kind); 78; 75 with memory and with load as the last wait; a job that waited for memory and then ran (`ran`, `last_wait` `memory`); no event for exit 2; the two migrated wait-cap tests patch `resource_wait_kind` and keep their assertions, and patching `resource_wait` alone leaves `run` unaffected; `queue` counts live tickets, prunes dead ones, leaves a non-ticket name, a name with a trailing newline, a name of non-ASCII digits, a symlink, a non-empty file, a file of another mode and a replaced ticket alone, is `None` at the 201st entry, and the scan stops there (an iterator stub that raises on entry 202 is never reached); a symlinked `heavy-waiting` and one with mode other than 0700 are refused with no ticket written; without consent no folder or ticket is created and `queue` is `None`; the ticket is gone after start, give-up and refusal; the stored line holds no label, command or executable name; a recording failure keeps the exit status; the write goes through `record_command`, and a month file that is a FIFO, a symlink or of mode 0644 leaves the command's output and exit status unchanged and the wrapper returns promptly; the two copies stay equal |
| P3 | `tests/test_heavy_gate.py` | the existing `test_writes_no_file` stays for allowed calls and for the gate with consent absent or `FNL_METRICS=off` (denied and allowed: the denial output is the same bytes and no file changes); with consent, a denied call writes exactly one fixed `heavy_job` line and no other file, an allowed call writes nothing; no field comes from the command (a command holding a marker string never appears in the store); a recording that raises and one that stalls past the bound both leave the same deny bytes on stdout and exit 0; with no time left in the budget nothing is recorded; a classification failure still allows and records nothing |
| P4 | `tests/test_refresh.py` | each builder against a fixture store and ledger stub (hand-computed numbers); without consent and with `FNL_METRICS=off` (each letter case) `scorecard` and `quota_spend` are `null` with the consent reason, the ledger stub's readers are never called (patched to raise) and `data.js` holds neither block; the readers get `runner_key=ledger.display_runner`, and a ledger stub returning a content-shaped install as `install` still exports only `AGENTS` words; `nearest_rank` (odd and even counts); the readers get `model_key=ledger.display_model`, and with a ledger stub lacking `display_model` or `display_runner` both ledger blocks are `null`; override and unchecked inference; repeated `merge` events for one `(repo, pr)` count once; a duplicate `merge` inside the period whose original is retained but before the period counts zero; a `merge_gate` verdict and a `review` approval just before the period still join a merge inside it; approve-to-merge join; the 12-week and 14-day alignment; `SESSIONLESS` events leave sessions, router coverage, activity, live counts, the repositories pane and project registration unchanged, and the neutral code is never registered; the row caps and `truncated`; `null` and `missing` reasons; an older ledger without the new functions yields `null`; the four blocks round-trip through `js_text` with a string holding `</script>` escaped |
| P4 | `tests/test_dashboard_page.py` | the four panes render from the sample fixture; small groups show `n<5` and no shade; empty states keep pane size; every tooltip line is at most 80 characters and within its line count; tables in both disclosures hold the exported rows and the truncation caption; the merge gate pane sits beside the existing review gate pane, which is unchanged; the Now pane order; no new fragment or storage key; the unsafe-DOM grep still passes |

Run them as the Checks before committing section of `CLAUDE.md` says: `scripts/select_tests.py`, at most two modules per command.

## Docs that describe the product

| Surface | Change | Package |
| --- | --- | --- |
| `PRIVACY.md` | new section "Dashboard metrics (from 0.3.5)"; the Heavy-job gate section's one narrow write | this pull request |
| `CLAUDE.md` | the fifth scoped exception: the gate's narrow write | this pull request |
| `docs/specs/usage-metrics.md` | event table rows for `merge_gate`, `merge`, `heavy_job` (with the gate as a second writer) | this pull request |
| `docs/specs/heavy-jobs.md` | part D: the gate's narrow write and its acceptance | this pull request |
| `skills/delegate/references/route.md`, `loop.md` | pass the pick line's effort to the ledger start, `app` and `none` included | P1 |
| `skills/help/references/skills/delegate.md` | the ledger summary's scorecard and quota flags | P1 |
| `skills/review-gate/SKILL.md` (its Pull requests section), `skills/help/references/skills/review-gate.md` | run the new merged command of `auto_merge.py` from the repository's checkout after a merge on the owner's go; the gate records its outcome with consent | P2 |
| `skills/help/references/skills/checks.md` | `heavy_run.py` records wait, outcome and queue with consent; the gate records its denials with consent | P3 |
| `skills/setup/references/features/metrics.md` | the consent text (what is recorded, and the Claude Code, Codex and Antigravity lists) names the new events: merge-check outcomes, merges, heavy jobs and gate denials, the queue tickets and how purge removes them | P0 |
| `skills/status/SKILL.md` (its What is recorded section) | the same list of new events and the tickets | P0 |
| `skills/status/references/dashboard.md`, `skills/help/references/skills/status.md`, `skills/help/references/map.md` | the four panes and tables | P4 |
| `skills/help/references/troubleshooting.md` | "quota per dispatch shows mostly unmeasured" and why | P4 |
| `README.md` | `status` row, "Usage metrics" paragraph and host table (merge and heavy-job events are written by scripts on every host) | P4 |
| `skills/setup/references/check.md`, `skills/update/references/upgrades.json`, `docs/how-it-compares.md` | none: no hook is added, no setup question or user step changes | none |
| `docs/diagrams/` | none: no diagram shows the dashboard's panes or these scripts' records | none |
| `CHANGELOG.md` | one `Unreleased` line per package | each package |

## Security review triggers

New writes of behavior data from scripts that agents run; a new write from the heavy-job gate hook and the checks on its append target; ticket removal by purge; a new read of the private quota cache from `ledger.py`; a new folder of ticket files in the anchor folder; list-valued event fields; ledger model names exported to the dashboard. The security review checks at least: enum and list validation in `build_event` and `valid_event`; that no label, command, path, title or repository name reaches an event or the ledger; that `record_command` is the only writer of the three command events, follows no state-folder override or symlink and checks the opened file before writing; that the gate's writer touches only what the fifth exception names and writes after the denial; the merge binding's refusal of Git configuration overrides; the session id is the constant `cli`; ticket handling through one owner-checked folder descriptor (no-follow, exclusive, modes, a symlinked or unsafe folder refused, only canonical pid names counted or pruned, inode recheck before unlink, the 200-entry bound) and only with consent; that the ledger opens the cache only through `quota_probe`'s owner-checked reader, runs nothing and stores re-serialized values; `valid_snapshot`'s exact shape; the Claude label aliases and their both-present refusal; the reader boundary for malformed records; the merge binding to the checkout's origin; `display_model` (routing-table ids only) and `display_runner` (agent words only); that the ledger-derived blocks are built only with consent; that purge walks the whole ticket folder within its bound and reports an incomplete purge; that every new write fails closed without changing exit codes; `data.js` escaping for the new blocks.

## Implementation split

P0 lands first (it is small) and carries the setup and status disclosures, so it is a merge prerequisite for every writer: P2 and P3 start after P0 is merged and never merge before it, since existing consent turns a writer on as soon as it lands. P1 writes only ledger fields, which need no metrics consent and are disclosed in `PRIVACY.md` by this pull request, so it can start and merge at once. P4 starts after P0 is merged (it can build its page against the fixture before that). Every package also edits `CHANGELOG.md` (one `Unreleased` line); that file is exempt from every package's "Must not edit" column, and a conflict there is resolved by keeping both lines. The existing function bodies a package's row names are exempt from its "no existing function body" rule; nothing else is. The "Files it edits" column is the package's whole edit ownership, test modules included; the "Tests" column only says which modules to run.

| Package | Files it edits | Must not edit | Tests to run |
| --- | --- | --- | --- |
| **P0 schema and disclosures** | `scripts/fnl_metrics.py`: new constants including `COMMAND_SID` and `NEUTRAL_REPO`, `_bool`, `_count`, `_ordered_subset`, the three `SCHEMA` entries, `valid_gate_pairs`, `valid_heavy_pairs`, `record_command`, `record_gate_denial`, `purge_tickets`; existing bodies, and only these: `build_event` and `valid_event` (the gate and heavy pair checks, the `COMMAND_SID` check for the three command events, the neutral code and null queue for gate denials) ; its copies in `skills/{coding-router,status,update,review-gate}/scripts/`; new copies `skills/checks/scripts/fnl_metrics.py` and `skills/delegate/scripts/fnl_metrics.py` (both folders already hold `data_root.py`); the `fnl_metrics.py` copy group in `.github/workflows/validate.yml` (add the two new copies); `tests/test_metrics.py` (new cases and `COPIES`); `skills/status/scripts/refresh.py`: the body of `cmd_purge` only (the `purge_tickets` call and the incomplete line); `tests/test_refresh.py` (its purge cases only); `skills/setup/references/features/metrics.md`; `skills/status/SKILL.md` (its What is recorded section); `CHANGELOG.md` | everything else, `purge_store` included | `tests/test_metrics.py`, `tests/test_refresh.py` |
| **P1 ledger** (metrics 1 and 2 data) | `skills/delegate/scripts/ledger.py`: new `EFFORTS`, `EFFORT_RANK`, `reader_record`, `display_model`, `display_runner`, `quota_snapshot`, `valid_snapshot`, `scorecard_rows`, `quota_rows`, `print_scorecard_rows`, `print_quota_rows`; existing bodies, and only these call sites: `build_parser` (`--effort`, `--scorecard`, `--quota`), `cmd_start` (two keys), `finish_locked` (one key) and `cmd_summary` (two branches); `tests/test_ledger.py` (new cases); `skills/delegate/references/route.md`, `loop.md`; `skills/help/references/skills/delegate.md`; `CHANGELOG.md` | `quota_probe.py`, `route_pick.py`, `assignments.py`, `summary_rows` and every other existing function body (the routing-resolver branch is editing `ledger.py`) | `tests/test_ledger.py` |
| **P2 merge gate** (metric 3 data) | `skills/review-gate/scripts/merge_check.py`: new `gate_reasons`, `record_gate`; existing bodies, and only this: the call sites in `main`; `skills/review-gate/scripts/auto_merge.py`: new `merge_binding`, `record_merge` and the `merged` command (its branch in `main` and `merged` in the command choices), the call in `record`; `tests/test_merge_check.py` and `tests/test_auto_merge.py` (new cases and the shared binding fixtures); `skills/review-gate/SKILL.md`; `skills/help/references/skills/review-gate.md`; `CHANGELOG.md` | `evaluate`, `checkout_origin` and every other existing function body in `merge_check.py` (the routing-resolver branch is editing it); `project_store.py`; `project_progress.py`; `fnl_metrics.py` | `tests/test_merge_check.py`, `tests/test_auto_merge.py` |
| **P3 heavy jobs** (metric 4 data) | `skills/checks/scripts/heavy_run.py` and the identical `skills/delegate/scripts/heavy_run.py`: new `resource_wait_kind`, `enqueue`, `dequeue`, `record_job`; existing bodies, and only these: `resource_wait` (now a one-line wrapper) and `run` (the poll call, the `wait_kind` and `last_wait` assignments, the ticket calls and the return paths); `scripts/heavy_gate_hook.py`: the timed call to `fnl_metrics.record_gate_denial()` after the deny write in `main`, and nothing else; `tests/test_heavy_run.py` (the two migrated wait-cap tests and new cases); `tests/test_heavy_gate.py` (new cases; `test_writes_no_file` kept); `skills/help/references/skills/checks.md`; `CHANGELOG.md` | the gate installer; `fnl_metrics.py`; `ledger.py` | `tests/test_heavy_run.py`, `tests/test_heavy_gate.py` |
| **P4 dashboard** (all four views) | `skills/status/scripts/refresh.py`: new `SESSIONLESS`, `nearest_rank`, `scorecard_metrics`, `quota_spend_metrics`, `merge_gate_metrics`, `heavy_job_metrics`; existing bodies, and only these (never `cmd_purge`, which P0 owns): `build` (the four keys, the `missing` entries, the `SESSIONLESS` filter at its top, passing `recorded_events` to `merge_gate_metrics`), `running_metrics` (its live count) and the repository and project readers (the `SESSIONLESS` filter); `skills/status/assets/dashboard.html` and `skills/status/assets/dashboard.js`; `tests/fixtures/status-sample.json`; `tests/test_refresh.py` and `tests/test_dashboard_page.py` (new cases); `skills/status/references/dashboard.md`; `skills/help/references/skills/status.md`, `map.md`, `troubleshooting.md`; `README.md`; `CHANGELOG.md` | `ledger.py`, `merge_check.py`, `auto_merge.py`, `heavy_run.py`, `fnl_metrics.py`, `skills/setup/references/features/metrics.md`, `skills/status/SKILL.md` (it reads the shapes fixed above and stubs the ledger functions in its tests) | `tests/test_refresh.py`, `tests/test_dashboard_page.py` |

Apart from `CHANGELOG.md` and `skills/status/scripts/refresh.py` with `tests/test_refresh.py` (P0 owns `cmd_purge` and its purge cases, which land first; P4 owns the other named functions and new cases and rebases on P0), the packages' files are disjoint.

Each package's pull request carries `<!-- fnl-router depth=DEEP trigger=privacy -->` and gets the review kinds `merge_check.py --kinds` prints (code and security for every package; P4 also `ui`).

## Settled decisions (owner, 01/12/2026)

| # | Question | Decision |
| --- | --- | --- |
| 1 | Add `merge-state` to the block reasons? | Yes: GitHub's merge state (conflicts, behind) is its own reason. |
| 2 | Accept `app` and `none` as `--effort` values? | Yes: both are stored and kept apart from `unset`; neither is ranked. |
| 3 | Keep each pool's reset time in the quota snapshots? | Yes: without it a pool that reset during a run reads as negative or understated spend. |
| 4 | Count denials by the heavy-job gate hook as `denied`? | Yes, in 0.3.5: the gate's scoped exception in `CLAUDE.md` changes in this pull request so the hook may record one `heavy_job` event per denial under metrics consent, through a narrow writer, with nothing from the command. |
| 5 | Do the ledger's `effort` and quota snapshot fields need metrics consent? | No: they are dispatch records like the ledger's model, agent and time fields; `PRIVACY.md` says so, and deleting `ledger.jsonl` removes them. |
| 6 | May `auto_merge.py merged` look the merge up on GitHub? | No new network call: the merge time is the time the command runs. |

Narrower choices taken from the reviews of round 1 (coordinator, under the owner's brief): queue tickets only with metrics consent; the gate records after its denial is written, within its own 0.3-second bound inside the two-second budget, through a writer that reads no checkout and writes no error file; the session id of command events is the constant `cli`; exported models go through a bounded display mapping; merge events bind to `--repo` only when it is the checkout's origin, and repeated merge events for one pull request count once; the setup consent text lists the new events.

Narrower choices taken from the reviews of round 2 (coordinator, under the owner's brief; none needs a new owner decision):

- The setup and status disclosures move to P0, which every writer package waits for, so existing consent never turns on a writer before its disclosure.
- One binding function, `merge_binding`, for both merge writers; it requires the local-config reader and the effective `git remote get-url` reader to agree, so a global or system URL rewrite records nothing rather than a guess.
- Merge deduplication and the gate and approval joins run over all retained events before the period filter.
- The model display mapping knows the routing table's models and strips one routed effort suffix; anything else stays `other`.
- The reader boundary drops ledger starts whose `kind`, `agent`, `install` or level fall outside their closed sets, and such a start still counts as an overlap.
- The gate writes only to a regular, owner-owned, single-link 0600 file, opened nonblocking.
- The schema refuses a command event with any session id but `cli`, and binds the neutral repository code and a null queue to the gate's denials.
- The ticket scan is a lazy bounded iterator with a full ASCII name match; `status purge` removes abandoned tickets.
- `run`'s poll entry point is `resource_wait_kind`, and the two wait-cap tests move to it with their assertions.

Narrower choices taken from the reviews of round 3 (coordinator, under the owner's brief; none needs a new owner decision, and the open points are listed for the owner in the round's report):

- The merge binding fixes the Git configuration scope to what `checkout_origin` reads (the checkout, `HOME`'s global config, the system config) and records nothing when the caller's environment carries a Git configuration or location override; the test's global rewrite lives in the test `HOME`.
- A Claude dispatch's quota reading is looked up under both labels the router accepts for its account; exactly one must exist, and overlap compares accounts, not labels.
- A reading counts only while its primary pool is current at that end of the run; an expired start or finish reading is `stale`.
- One reader boundary for starts and finishes: typed fields, parsable UTC times, bounded `rework_rounds`; an invalid pair is left out of every count, and an unreadable start or finish counts toward overlap.
- The ledger-derived dashboard blocks are built only with metrics consent and `FNL_METRICS` not `off`.
- The dashboard shows only the routing table's model ids (a model named only in the assignment matrix is `other`) and only agent words as runners, never an install name.
- One checked command writer, `record_command`, for every new event: canonical folder only, no override, nonblocking no-follow open, file checks before the write, no error files.
- `status purge` walks the whole ticket folder within its own 10,000-entry bound and says when it could not finish.
- `merge_check.py`'s post-request `UNKNOWN` is a recorded blocked run with the reason `unknown`, in the spec and every disclosure.
