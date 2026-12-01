# Dashboard metrics: effort scorecard, quota per dispatch, merge gate, heavy-job queue

Status: accepted; owner decision 01/12/2026: all four metrics ship in 0.3.5; docs only, no code yet; implementation split into P0 (schema) and P1 to P4 below.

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
- Usage events are written only with recorded metrics consent and `FNL_METRICS` not `off` (`fnl_metrics.record` already checks both). No new consent question: every new event holds only counts, times and values from closed sets, stays local and is covered by the existing retention, purge and revoke controls (`usage-metrics.md` "Setup, consent and retention").
- Ledger fields are not usage events: they live in `<data root>/ledger.jsonl`, which is written whatever the metrics consent, like `install`, `level` and `pick_rank` today.
- No new hook, no new network call, no process snapshot, no new probe reading. The ledger reads the quota cache only; it never runs `quota_probe.py read` or any program.
- Failure never blocks: any error while building or writing a new field or event writes nothing (or leaves the field out) and changes neither the command's output nor its exit code. `fnl_metrics.record` already swallows and counts its own errors in `errors.count`.
- Another branch (routing resolver) is changing `merge_check.py` and `ledger.py` now. P1 and P2 add new functions and touch only the call sites named below; they change no existing function body beyond those call sites.

## Shared definitions

- **Percentile.** Nearest rank on the ascending list: `p(q) = values[ceil(q * n) - 1]` for `n >= 1`; `None` for `n = 0`. Used for every p50 and p90 here (implemented once in `refresh.py` as `nearest_rank(values, q)` and once in `ledger.py` for the medians it prints; `ledger.py` medians use `statistics.median`, as `summary_rows` does).
- **Too small to judge.** A group with fewer than five runs (or pairs) carries `"small": true`; the page shows its count and an open mark, never a shaded rate, like the existing delegation table.
- **Sessionless events.** The three new usage events (`merge_gate`, `merge`, `heavy_job`) are written by commands, not hooks, so the session id is `fnl_metrics.command_sid()`: `CLAUDE_CODE_SESSION_ID` when it is set and passes `valid_id`, else the fixed id `cli`. `refresh.py` keeps these events out of every session-based number (sessions, router coverage, activity calendar, running live counts) through one tuple `SESSIONLESS = ("merge_gate", "merge", "heavy_job")`, so the existing numbers do not move.
- **Runner.** A ledger start's `install` when present, else its `agent`.
- **Quota family and label of a dispatch.** Family: `claude` for agent `claude`, `claude-session` or `subagent`; `codex` for `codex`; `agy` for `antigravity`; none for `zcode` (never measured). Label: for `claude`, `default` when `install` is absent or equals `claude`, else `install` without its leading `claude` (`claudework` reads `work`), as `route_pick.install_lines` reads it; `default` for `codex` and `agy`.
- **Pool key.** `<group name>/<window>` from the quota cache (`session/5h`, `week-all/weekly`, `codex/5h`, `gemini/weekly`). When two groups of one entry share a key, the lower `remaining_fraction` is kept, with its reset.
- **Primary pool** (the one the spend metric measures): `claude` reads `session/5h`; `codex` reads `codex/5h`; `agy` reads `<assignments.pool(model)>/5h`, else `<assignments.pool(model)>/weekly` when no 5-hour group exists. A missing primary pool makes the dispatch unmeasured.

## Metric 1: model x effort scorecard

### Ledger field (P1)

`ledger.py start` gains `--effort {low,medium,high,xhigh,max,planner,app,none}` (argparse `choices`, so any other value exits 2 with argparse's message). The start record gets `"effort": "<value>"` only when the flag is given; without it the key is absent, as `install` is today. The coordinator passes the third word of the `route_pick.py pick` line (`effort=<level>`). `route_pick.py` can also print `effort=app` (Antigravity desktop) and `effort=none` (no effort flag); the coordinator passes those too, so the scorecard keeps them apart from `unset` (owner decision 2, 01/12/2026). Enforcer: argparse validates the value; passing it is advisory (agent judgment), documented in `skills/delegate/references/route.md` and `loop.md`.

Constants in `ledger.py`: `EFFORTS = ("low", "medium", "high", "xhigh", "max", "planner", "app", "none")` and `EFFORT_RANK = {"low": 1, "medium": 2, "high": 3, "xhigh": 4, "max": 5}` (`planner`, `app` and `none` have no rank).

### Reader (P1)

New function `scorecard_rows(since=None, project=None)` in `ledger.py`. It reads `load()` and keeps finished dispatches with the same exclusions as `summary_rows` (closed late, `deferred`). Group key, in this order:

| Key | Value |
| --- | --- |
| `kind` | the start's `kind` |
| `level` | the start's `level` when it is an int 1 to 5, else `GRADES.index(grade) + 1` |
| `runner` | the runner (shared definitions) |
| `model` | the start's `model` |
| `effort` | the start's `effort` when it is in `EFFORTS`, else `"unset"` |

Each row: the five keys, then `runs` (int), `first_pass` (float 0 to 1: accepted with `rework_rounds == 0`, over runs), `rework` (mean `rework_rounds`, rounded to one decimal), `escalations` (int), `small` (`runs < 5`).

**Escalation.** A dispatch D is escalated when another start E exists with the same `project`, `task` and `kind`, `D.ts < E.ts <= D.ts + 7 days`, and either `EFFORT_RANK[E.effort] > EFFORT_RANK[D.effort]` (both ranked) or `E.model != D.model`. Each D counts at most once; the count belongs to D's group. E need not be finished. The task label is free text the coordinator writes, so a relabelled rerun is not seen (stated in the tooltip).

Rows sort by `kind` in `KINDS` order, then `level`, then `runs` descending, then `runner`, `model`, `effort`.

The ledger's `summary` command prints these rows under a new `--scorecard` flag, which takes `--since`, `--project` and `--json` (a text table, or the JSON list). `summary` without the flag is unchanged.

### Data (P4)

`refresh.py` builds `scorecard` with `scorecard_metrics(ledger, start)`, calling `ledger.scorecard_rows(since=start.isoformat())` only when `hasattr(ledger, "scorecard_rows")` (an older ledger yields `None`):

```json
"scorecard": {
  "rows": [{"kind": "implement", "level": 3, "runner": "claudework", "model": "claude-opus-5-5",
            "effort": "medium", "runs": 7, "first_pass": 0.714, "rework": 0.4, "escalations": 1, "small": false}],
  "effort_unset": 12,
  "truncated": 0
}
```

`effort_unset` is the sum of `runs` over rows with effort `unset`. At most 80 rows are kept, in the reader's order; `truncated` counts the rows dropped. `scorecard` is `null` when there are no rows, with `missing.scorecard` set to the ledger note (or `"no finished runs in this period"`).

### Page (P4)

Overview, a full-width pane `model x effort` after the second band. One heatmap per kind that has rows (implement, review, advise, committee, in that order), each with rows `runner · model · effort` (at most 12 per kind, by runs; the table holds all) and columns levels 1 to 5. A cell's shade is the primary-color ramp of `first_pass`; its text is the whole percent; a small group is an open cell (border only) with `n<5`, no shade and no percent. Tooltip, at most 5 lines of at most 80 characters: runs; first pass; mean rework rounds; escalations; "escalation: a later run of the same task label at a higher effort or another model, within 7 days". A note under the pane gives `effort_unset` ("N runs recorded no effort"). The disclosure gains a `model x effort` table with every row.

## Metric 2: quota spent per dispatch

### Ledger fields (P1)

New function `quota_snapshot(agent, install, model)` in `ledger.py`. It imports `quota_probe` from its own folder and reads the cache with `quota_probe.state_folder(read_only=True)` and `quota_probe.read_cache(folder)` only (never `read_family`, `command` or any function that runs a program). It finds the dispatch's family and label (shared definitions) and returns:

```json
{"measured": "2026-12-01T03:04:05Z",
 "pools": {"session/5h": {"remaining": 0.62, "reset": "2026-12-01T06:00:00Z"},
           "week-all/weekly": {"remaining": 0.80, "reset": "2026-12-05T00:00:00Z"}}}
```

`measured` is the cached entry's `measured`; `pools` holds every group of that entry under its pool key, at most 8, with `remaining` the cached `remaining_fraction` and `reset` the cached `reset_time`. It returns `None` for `zcode`, a missing family or label, a cache that cannot be read, and on any exception. Keeping the reset time is what tells a window reset from spend (owner decision 3, 01/12/2026).

- `cmd_start` adds `"quota_start": <snapshot>` to the start record when the snapshot is not `None`, computed before `finish_lock()` is taken.
- `finish_locked` adds `"quota_finish": <snapshot>` to the finish record when the snapshot is not `None`, for the agent, install and model of the start line, except for a `--retro` finish, which never gets one.

A malformed snapshot in a stored line (not a dict of exactly `measured` and `pools`, a time that does not parse as UTC, a fraction outside 0 to 1, more than 8 pools) counts as absent; `load()` keeps accepting lines with or without these keys.

### Reader (P1)

New function `quota_rows(since=None, project=None)` in `ledger.py`. For every finished dispatch kept by `summary_rows`' exclusions it decides measured or one unmeasured reason, checked in this order:

| Reason | When |
| --- | --- |
| `no_snapshot` | the family is none, or `quota_start` or `quota_finish` is absent or malformed, or the primary pool is missing from either |
| `stale` | the start reading's `measured` is after the start's `ts` or more than 30 minutes before it, or its primary pool's `reset` is not after the start's `ts` |
| `no_later_reading` | the finish reading's `measured` is not after the start's `ts`, or is after the finish's `ts` |
| `window_reset` | the two primary-pool `reset` times differ by more than 120 seconds (the pool reset during the run) |
| `overlap` | another start on the same family and label has `ts` before the finish reading's `measured`, and either no finish or a finish `ts` after the start reading's `measured` |

A measured dispatch's drop is `round((start remaining - finish remaining) * 100, 1)` percentage points of its primary pool; a negative drop is kept, not clamped. Rows group measured dispatches by `family`, `pool` (the primary pool key), `model` and effort (as metric 1); each row: those keys, `pairs`, `median_pp` (`statistics.median`, one decimal), `small` (`pairs < 5`). The function returns:

```json
{"rows": [{"family": "claude", "pool": "session/5h", "model": "claude-opus-5-5", "effort": "medium",
           "pairs": 6, "median_pp": 3.5, "small": false}],
 "measured": 6,
 "unmeasured": {"no_snapshot": 20, "stale": 3, "no_later_reading": 9, "window_reset": 1, "overlap": 4}}
```

Rows sort by `pairs` descending, then the keys. The ledger's `summary` command prints it under a new `--quota` flag with the same options.

Most dispatches will be unmeasured: a later reading exists only when something read the pool during the run (a coordinator routing another dispatch, or the user running `quota_probe.py read`), and the ledger never starts one. Interactive use of the same install during the run, which the ledger cannot see, also lands in the drop. The overlap rule removes only what the ledger knows about. The page says both.

### Data (P4)

`refresh.py` `quota_spend_metrics(ledger, start)` copies `ledger.quota_rows(since=start.isoformat())` into `quota_spend` (guarded by `hasattr`), keeping at most 40 rows. `quota_spend` is `null` when `measured + sum(unmeasured)` is 0; `missing.quota_spend` then says `"no finished runs in this period"`.

### Page (P4)

Overview, a pane `quota per dispatch` in a new third band, right column. Horizontal bars of `median_pp` per `model · effort` (label above the bar on a phone), at most 8 rows by `pairs`; a small group is an outlined bar with `n<5`. Caption: `measured M of T finished runs`. Tooltip of a bar, at most 4 lines: pool, pairs, median drop, "drops overlap any interactive use of the same install". Tooltip of the caption: each unmeasured reason with its count. The disclosure gains a `quota per dispatch` table with every row and the unmeasured counts.

## Metric 3: merge gate outcomes

### Events (P0 schema, P2 writers)

| `event` | Fields | Written by |
| --- | --- | --- |
| `merge_gate` | `pr` (int, `_pr`), `passed` (bool), `reasons` (list), `kinds` (list), `mode` (`plain`, `independent`, `auto-merge`) | `merge_check.py`, once per run that reaches a verdict or `UNKNOWN` |
| `merge` | `pr` (int, `_pr`), `via` (`auto`, `owner`) | `auto_merge.py record` (`via=auto`) and the new `auto_merge.py merged` (`via=owner`) |

`fnl_metrics.py` gains:

- `BLOCK_REASONS = ("no-review", "rework-verdict", "independence", "fallback", "router-marker", "checks", "write-access", "merge-state", "unknown")`. `merge-state` is beyond the brief's list; owner decision 1, 01/12/2026.
- `MERGE_KINDS = ("code", "security", "docs", "ui")`, `GATE_MODES = ("plain", "independent", "auto-merge")`, `MERGE_VIA = ("auto", "owner")`.
- `_ordered_subset(values, allowed, high)`: true for a list of at most `high` distinct strings from `allowed`, in `allowed` order. `reasons` uses `(BLOCK_REASONS, 9)`, `kinds` uses `(MERGE_KINDS, 4)`.
- `_bool(v)`: `v is True or v is False`.
- `valid_gate_pairs(fields)`: `passed` is true exactly when `reasons` is empty. `build_event` and `valid_event` check it, like `valid_judge_pairs`.

A `merge_gate` event never holds the repository name, title, body, author, head, a path or line text. The repository appears only as the common `repo` code of the working folder, as for `review` events.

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
- `record_gate(number, passed, reasons, kinds, mode)`: imports `fnl_metrics` from its own folder and calls `fnl_metrics.record("merge_gate", fnl_metrics.command_sid(), os.getcwd(), pr=int(number), passed=passed, reasons=reasons, kinds=kinds, mode=mode)` inside `try`/`except Exception: pass`. It prints nothing.
- Call site in `main`: after the `MERGE OK` or `MERGE BLOCKED` line is printed, `record_gate(args.number, ok, [] if ok else gate_reasons(lines) or ["unknown"], <required kinds in MERGE_KINDS order, with docs dropped when code is present, as main computes>, mode)`; in the `UNKNOWN` branch, `record_gate(args.number, False, ["unknown"], [], mode)` when `args.number` is digits. `mode` is `auto-merge` with `--auto-merge`, else `independent` with `--independent`, else `plain`. `passed` is the gate's `ok`, not the auto-merge answer: `AUTO-MERGE NO` with `MERGE OK` is `passed: true`.
- No event for `--kinds`, `--lane` or `--ci-context` runs (they decide no merge, and hosted CI has no consent), nor for a usage error (exit 2 before the pull request is read).

### Writer in `auto_merge.py` (P2)

- `record`: after the merges log is written and before the chat line is returned, call the new `record_merge(number, "auto")`, which wraps `fnl_metrics.record("merge", command_sid(), os.getcwd(), pr=number, via=via)` in `try`/`except Exception: pass`.
- New command `merged --repo owner/name --pr <n> --head <sha>`: checks with the same `gh pr view --json state,headRefOid,mergeCommit` call that `record` uses (refactor that check into a new function `merged_at(repo, number, head)` that both call, raising `LookupError`), then calls `record_merge(number, "owner")` and prints `Recorded the merge of #<n>.` It writes nothing to `merges.jsonl` (that log is for auto-merges only). Exit 1 with `not recorded: GitHub does not show pull request #<n> merged at that head` when the check fails; exit 2 on bad arguments, like `record`. The session that merged on the owner's go runs it right after the merge (advisory, agent judgment; the Pull requests section of `skills/review-gate/SKILL.md` says so).

**Override** is derived, not stored: in `refresh.py`, a `merge` event is an override when the latest `merge_gate` event with the same `repo` code and `pr` and an earlier `ts` has `passed: false`, and unchecked when there is none. A merge on the owner's go after a `MERGE OK` is neither.

### Data (P4)

`refresh.py` `merge_gate_metrics(events, start)` over the period's events:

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
- `approve_to_merge`: for each `merge` event, the latest `review` event with the same `repo` and `pr`, `verdict` `APPROVE` and an earlier `ts`; minutes between them, as whole minutes rounded down; nearest-rank p50 and p90. Merges with no such review are left out of `n`. Review events are best effort (`usage-metrics.md`), and the tooltip says so.
- `merge_gate` is `null` when there are no `merge_gate` and no `merge` events; `missing.merge_gate` is then the consent or no-events reason, or `"no merge check recorded yet"`.

### Page (P4)

Overview, third band, left column, pane `merge gate`. A 12-week column chart of runs, each column split into passed (primary color) and blocked (the secondary brand color, as the router bar uses it), with a 2 px gap. Under it, horizontal bars of block reasons with a nonzero count (single primary color, value at the tip). Then one line: `approve -> merge p50 38m · p90 6h50m · overrides 2`. Tooltips, at most 4 lines each, never a repository label or hash: a column gives week, runs, passed, blocked; a reason bar gives its count and one fixed sentence that explains the reason; the line gives `n`, the unchecked count and "joins best-effort review events by repository code and pull request number". The disclosure gains a `merge gate` table.

## Metric 4: heavy-job queue

### Event (P0 schema, P3 writer)

| `event` | Fields | Written by |
| --- | --- | --- |
| `heavy_job` | `outcome`, `result`, `last_wait`, `wait_s`, `run_s`, `queue` | `heavy_run.py run`, once per run that passed argument validation |

| Field | Type and values |
| --- | --- |
| `outcome` | `ran`, `gave-up-memory`, `gave-up-timeout`, `denied` |
| `result` | `ok` (exit 0), `failed` (other exit), `stopped` (exit 124, maximum run time), `start-failed` (exit 127), `detached` (exit 64), `paused` (exit 77), `unsafe-lock` (exit 78), `gate` (denied by the heavy-job gate hook), `none` (gave up) |
| `last_wait` | the last reason the wrapper waited: `none` (started at once), `lock`, `load`, `memory`, `orphan` (a stopped wrapper's group still ran), `cap` (the cap ended before a late attempt) |
| `wait_s` | int, 0 to 86400: whole seconds from entry to start or give-up, capped |
| `run_s` | int 0 to 86400, or `null` unless `outcome` is `ran` |
| `queue` | int 0 to 99 (capped), or `null` when unknown: other wrappers waiting when this one enqueued |

Pairs that `valid_heavy_pairs(fields)` enforces: `ran` goes with `ok`, `failed`, `stopped` or `start-failed` and a non-null `run_s`; `denied` with `detached`, `paused`, `unsafe-lock` or `gate`, `wait_s` 0 and `last_wait` `none`; the two give-ups with `none` and a null `run_s`; `gave-up-memory` exactly when `last_wait` is `memory`. `fnl_metrics.py` gains `HEAVY_OUTCOMES`, `HEAVY_RESULTS`, `HEAVY_WAITS` with these values and `_count(v, high)` (an int, not a bool, from 0 to `high`).

The event never holds the label, the command, the executable name, the dispatch id, a path or the lock record.

`denied` covers refusals by `heavy_run.py` itself and, with `result` `gate`, denials by the heavy-job gate hook (owner decision 4, 01/12/2026; the gate's scoped exception in `CLAUDE.md` changes in this pull request). The hook records only when metrics consent is recorded, after it has decided to deny: one `heavy_job` event with `outcome` `denied`, `result` `gate`, `last_wait` `none`, `wait_s` 0, `run_s` and `queue` null, through `fnl_metrics.record` from its own folder inside `try`/`except Exception: pass`. Nothing from the command reaches the event; the denial message and the allow paths do not change, and a failed write never changes the answer.

### Writer in `heavy_run.py` (P3)

Both copies (`skills/checks/scripts/heavy_run.py`, `skills/delegate/scripts/heavy_run.py`) stay byte-identical.

- **Wait kind.** Where `resource_wait` and the loop in `run` set `reason`, set a parallel `wait_kind` from `HEAVY_WAITS` (`load`, `memory` for both free memory and the pressure/swap-out watch, `lock`, `orphan`, `cap`). Never classify by parsing the reason text. `resource_wait` returns `(reason, kind)` through a new function `resource_wait_kind(config, watch)`; `resource_wait` keeps its signature for the tests that patch it, and `run` calls the new one.
- **Queue tickets.** Right after `open_lock()` succeeds, `enqueue()` creates one empty file `heavy-waiting/<pid>` under `data_root.anchor_folder(create=True)` (folder mode 0700, no-follow, `O_CREAT | O_EXCL`, file mode 0600) and counts the other entries whose name is a decimal pid for which `os.kill(pid, 0)` succeeds or raises `PermissionError`; entries of dead pids are removed. More than 200 entries, or any error, gives `queue = None`. `dequeue()` removes the ticket when the wait ends (start, give-up or refusal), in a `finally`. No `ps`, `pgrep` or other program runs. A recycled pid can count a ghost waiter; accepted.
- **Recording.** New function `record_job(outcome, result, last_wait, wait_s, run_s, queue)` imports `fnl_metrics` from its own folder and calls `fnl_metrics.record("heavy_job", fnl_metrics.command_sid(), os.getcwd(), ...)` inside `try`/`except Exception: pass`, printing nothing. `run` calls it once on each return path after the argument checks: exit 64, 77 (both pause checks), 78, 75, 127, 124 and the command's own status. Exit 2 (bad usage) records nothing. Times come from `time.monotonic()`.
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

Now, a pane `heavy jobs, last 14 days` between `running now` and `repositories, last 24 h`. Fourteen daily columns of runs (primary color) with give-ups stacked on top in the secondary brand color and a 2 px gap; denials are a count in the tooltip, not a segment. Beside or under the chart, three figures: `wait p50 / p90`, `give-ups` (sum of both give-ups), `peak queue`. Times format as `12s`, `10m`, `1h05m`. Tooltip of a column, at most 5 lines: date, ran, gave up, denied, peak queue. Tooltip of the figures: "wait counts jobs that ran; queue counts other waiting wrappers when a job joined". The Now disclosure gains a `heavy jobs` table. The Now badge does not change.

## Page rules for all four panes (P4)

- Values reach the DOM only through `textContent` or attributes; the existing grep test for `innerHTML`, `outerHTML`, `insertAdjacentHTML` and `document.write` covers the new code.
- A missing block keeps its pane at full size with placeholder shapes and the `missing.<key>` reason, as every pane does now.
- Tooltip lines are built from numbers and fixed strings, at most the line counts above, each at most 80 characters.
- Phone width (below 560 px): bars put the label above the bar; heatmaps and tables scroll inside their own container; the page never scrolls sideways.
- No new fragment, storage key or remote resource. The five-second reload keeps the new tables' open state with the existing mechanism.
- `tests/fixtures/status-sample.json` gains the four blocks with synthetic values, so the reviewable preview shows every pane.

## Privacy text

`PRIVACY.md` gains the section "Dashboard metrics (from 0.3.5)" in this pull request (text there), and `docs/specs/usage-metrics.md` lists the three events in its event table. Summary: the ledger keeps the effort passed at dispatch and two copies of the dispatched install's cached quota fractions, reset and reading times; usage events record merge-check outcomes as fixed reasons and kinds with the pull request number, merges with the number and whether they were automatic, and heavy jobs as an outcome, wait, run time and queue count; nothing else, nothing sent.

## Tests

| Package | Module | Cases |
| --- | --- | --- |
| P0 | `tests/test_metrics.py` | each new event builds and validates; every enum rejects a foreign value; `reasons` and `kinds` reject duplicates, wrong order, non-lists and over-long lists; `passed` with reasons and blocked without reasons are rejected; a bool is not accepted as a count and a count is not accepted as a bool; `wait_s`, `run_s` and `queue` caps; each `valid_heavy_pairs` rule both ways; `command_sid` with a valid, an invalid and no session variable; `COPIES` lists the two new copies and the copies stay equal |
| P1 | `tests/test_ledger.py` | `--effort` accepted and stored, refused outside the enum, absent without the flag; `quota_snapshot` for a Claude default and a labelled install, Codex and an Antigravity pool by model, `None` for ZCode, a missing label, an unsafe or corrupt cache; `quota_probe.read_family` and `command` patched to raise are never called; `quota_finish` written at finish and never for `--retro`; old lines without the new keys still load; `scorecard_rows` grouping, level fallback from grade, `unset` effort, `small`, escalation by effort and by model, no escalation after 7 days or across tasks; `quota_rows` one fixture per unmeasured reason plus a measured pair, the 120-second reset tolerance, overlap with an open and a finished neighbour, a negative drop kept; `summary --scorecard --json` and `summary --quota --json` shapes |
| P2 | `tests/test_merge_check.py` | `gate_reasons` for each prefix in the table; a source scan finds every `"BLOCK ` literal in `merge_check.py` and asserts each maps to a reason other than `unknown`; one event per verdict run with the right `mode`, `kinds` and `passed`; `UNKNOWN` records `["unknown"]`; nothing for `--kinds`, `--lane`, `--ci-context`, a usage error or without consent; a recording failure leaves output and exit code unchanged |
| P2 | `tests/test_auto_merge.py` | `record` writes `merge` with `via=auto`; `merged` writes `via=owner` only when `gh` shows the head merged, never touches `merges.jsonl`, and refuses bad arguments; nothing without consent |
| P3 | `tests/test_heavy_run.py` | one event per exit path (0, other, 64, 77 at entry and with the lock, 78, 75 with memory and with load as the last wait, 124, 127) with the right `outcome`, `result`, `last_wait`; no event for exit 2; `queue` counts live tickets, removes dead ones, is `None` past 200 entries; the ticket is gone after start, give-up and refusal; the stored line holds no label, command or executable name; a recording failure keeps the exit status; the two copies stay equal |
| P4 | `tests/test_refresh.py` | each builder against a fixture store and ledger stub (hand-computed numbers); `nearest_rank`; override and unchecked inference; approve-to-merge join; the 12-week and 14-day alignment; `SESSIONLESS` events leave sessions, router coverage, activity and live counts unchanged; `null` and `missing` reasons; an older ledger without the new functions yields `null` |
| P4 | `tests/test_dashboard_page.py` | the four panes render from the sample fixture; small groups show `n<5` and no shade; empty states keep pane size; tooltips stay within their line limits; tables in both disclosures; the Now pane order; no new fragment or storage key; the unsafe-DOM grep still passes |

Run them as the Checks before committing section of `CLAUDE.md` says: `scripts/select_tests.py`, at most two modules per command.

## Docs that describe the product

| Surface | Change | Package |
| --- | --- | --- |
| `PRIVACY.md` | new section "Dashboard metrics (from 0.3.5)" | this pull request |
| `docs/specs/usage-metrics.md` | event table rows for `merge_gate`, `merge`, `heavy_job` | this pull request |
| `skills/delegate/references/route.md`, `loop.md` | pass `--effort` from the pick line; `app` and `none` omit it | P1 |
| `skills/help/references/skills/delegate.md` | `summary --scorecard`, `summary --quota` | P1 |
| `skills/review-gate/SKILL.md` (its Pull requests section), `skills/help/references/skills/review-gate.md` | run `auto_merge.py merged` after a merge on the owner's go; the gate records its outcome with consent | P2 |
| `skills/help/references/skills/checks.md` | `heavy_run.py` records wait, outcome and queue with consent | P3 |
| `skills/status/references/dashboard.md`, `skills/help/references/skills/status.md`, `skills/help/references/map.md` | the four panes and tables | P4 |
| `skills/help/references/troubleshooting.md` | "quota per dispatch shows mostly unmeasured" and why | P4 |
| `README.md` | `status` row, "Usage metrics" paragraph and host table (merge and heavy-job events are written by scripts on every host) | P4 |
| `skills/setup/references/check.md`, `skills/update/references/upgrades.json`, `docs/how-it-compares.md` | none: no hook, setup question or user step changes | none |
| `docs/diagrams/` | none: no diagram shows the dashboard's panes or these scripts' records | none |
| `CHANGELOG.md` | one `Unreleased` line per package | each package |

## Security review triggers

New writes of behavior data from scripts that agents run; a new read of the private quota cache from `ledger.py`; a new folder of ticket files in the anchor folder; list-valued event fields. The security review checks at least: enum and list validation in `build_event` and `valid_event`; that no label, command, path, title or repository name reaches an event or the ledger; ticket-file creation (no-follow, exclusive, modes, a symlinked folder refused) and removal of only decimal-named entries; that the ledger opens the cache only through `quota_probe`'s owner-checked reader and runs nothing; that every new write fails closed without changing exit codes; `data.js` escaping for the new blocks.

## Implementation split

P0 lands first (it is small); P1 needs nothing else and can start at once; P2, P3 and P4 start after P0 is merged (P4 can build its page against the fixture before that). Every package adds one `CHANGELOG.md` `Unreleased` line; a conflict there is resolved by keeping both lines.

| Package | Files it edits | Must not edit | Tests |
| --- | --- | --- | --- |
| **P0 schema** | `scripts/fnl_metrics.py` (constants, `_bool`, `_count`, `_ordered_subset`, the three `SCHEMA` entries, `valid_gate_pairs`, `valid_heavy_pairs`, `command_sid`) and its copies in `skills/{coding-router,status,update,review-gate}/scripts/`; new copies `skills/checks/scripts/fnl_metrics.py` and `skills/delegate/scripts/fnl_metrics.py` (both folders already hold `data_root.py`); `tests/test_metrics.py` (`COPIES`) | everything else | `tests/test_metrics.py` |
| **P1 ledger** (metrics 1 and 2 data) | `skills/delegate/scripts/ledger.py`: new `EFFORTS`, `EFFORT_RANK`, `quota_snapshot`, `valid_snapshot`, `scorecard_rows`, `quota_rows`, `print_scorecard_rows`, `print_quota_rows`; call sites only in `build_parser` (`--effort`, `--scorecard`, `--quota`), `cmd_start` (two keys), `finish_locked` (one key) and `cmd_summary` (two branches); `skills/delegate/references/route.md`, `loop.md`; `skills/help/references/skills/delegate.md` | `quota_probe.py`, `route_pick.py`, `summary_rows` and every other existing function body (the routing-resolver branch is editing `ledger.py`) | `tests/test_ledger.py` |
| **P2 merge gate** (metric 3 data) | `skills/review-gate/scripts/merge_check.py`: new `gate_reasons`, `record_gate`, call sites in `main` only; `skills/review-gate/scripts/auto_merge.py`: new `merged_at`, `record_merge`, the `merged` command, the call in `record`; `skills/review-gate/SKILL.md`; `skills/help/references/skills/review-gate.md` | `evaluate` and every other existing function body in `merge_check.py` (the routing-resolver branch is editing it); `fnl_metrics.py` | `tests/test_merge_check.py`, `tests/test_auto_merge.py` |
| **P3 heavy jobs** (metric 4 data) | `skills/checks/scripts/heavy_run.py` and the identical `skills/delegate/scripts/heavy_run.py`: new `resource_wait_kind`, `enqueue`, `dequeue`, `record_job`, the `wait_kind` assignments and return paths in `run`; `scripts/heavy_gate_hook.py`: one `record_denial()` called on the deny path only; `skills/help/references/skills/checks.md` | the gate installer; `fnl_metrics.py`; `ledger.py` | `tests/test_heavy_run.py`, `tests/test_heavy_gate_hook.py` |
| **P4 dashboard** (all four views) | `skills/status/scripts/refresh.py`: `SESSIONLESS`, `nearest_rank`, `scorecard_metrics`, `quota_spend_metrics`, `merge_gate_metrics`, `heavy_job_metrics`, the four keys and `missing` entries in `build`, the `SESSIONLESS` filter at the top of `build` and in `running_metrics`' live count; `skills/status/assets/dashboard.html` and `skills/status/assets/dashboard.js`; `tests/fixtures/status-sample.json`; `skills/status/references/dashboard.md`; `skills/help/references/skills/status.md`, `map.md`, `troubleshooting.md`; `README.md` | `ledger.py`, `merge_check.py`, `auto_merge.py`, `heavy_run.py`, `fnl_metrics.py` (it reads the shapes fixed above and stubs the ledger functions in its tests) | `tests/test_refresh.py`, `tests/test_dashboard_page.py` |

Each package's pull request carries `<!-- fnl-router depth=DEEP trigger=privacy -->` and gets the review kinds `merge_check.py --kinds` prints (code and security for every package; P4 also `ui`).

## Settled decisions (owner, 01/12/2026)

| # | Question | Decision |
| --- | --- | --- |
| 1 | Add `merge-state` to the block reasons? | Yes: GitHub's merge state (conflicts, behind) is its own reason. |
| 2 | Accept `app` and `none` as `--effort` values? | Yes: both are stored and kept apart from `unset`; neither is ranked. |
| 3 | Keep each pool's reset time in the quota snapshots? | Yes: without it a pool that reset during a run reads as negative or understated spend. |
| 4 | Count denials by the heavy-job gate hook as `denied`? | Yes, in 0.3.5: the gate's scoped exception in `CLAUDE.md` changes in this pull request so the hook may record one `heavy_job` event per denial under metrics consent, with nothing from the command. |
