# Worker mode: a delegated run does its brief, the coordinator does the rest

Status: accepted; owner decision 09/12/2026. Part A (the signal, quiet hooks, the brief rules, the worker's own final verification, test receipts as its fallback and the tier rule in the accept docs) and part B (script refusals and skill lines) land in the same pull request. Review round 1 of that pull request changed the contract in places, each marked 10/12/2026.

## Why

A delegated worker should do only its brief's task; every gate, routing step, review and merge belongs to the coordinator. Text alone has not held this. User instruction files already carry the headless exception, yet 47 of 52 recent Codex implement runs loaded `coding-router`, because the plugin's session-start text tells every session to. In the same 52 logs (coordinator, 09/12/2026), 31 runs read `checks`, 9 read `review-gate`, 7 ran `merge_check.py` (31 times in all) and 13 ran `gh pr`. Each run called `heavy_run.py` a median of 7 times (at most 37), and the coordinator's accept step (`verify_claim.py`) then reran the same modules at the same head.

## Owner decision (09/12/2026)

- Delegated workers do only their brief's task. All coordination belongs to the coordinator.
- Enforce this in code wherever possible: a signal the plugin's own scripts read, quiet hooks in a worker, and refusals in coordinator-only scripts. Skill text is advisory where no script enforces it.
- The final rerun at accept is the duplicate to remove. Testing happens once per layer (`docs/specs/release-0.4.0.md` F2): the worker's own run and its receipt are the acceptance evidence, and the coordinator does not rerun.
- Primary and fallback (owner's coordinator, 09/12/2026): the worker runs `verify_claim.py` as its last step (A3a), and that receipt is the evidence. The `heavy_run.py` test receipt (A4) is the fallback for runs where that last step could not write. With pillar F2 merged (10/12/2026) the test receipt serves inside every `verify_claim.py` run instead, the worker's last step included (A4).
- No new denying hook.

## A1. The signal

`delegate_env.py` marks every child it launches as a worker. It sets two variables in the child's environment, on every family path (Claude Code, Codex, Antigravity including the desktop transport, and ZCode), with or without the shared sandbox:

- `FNL_DISPATCH_ID`: the dispatch id it validated against an open ledger start (`d` + 8 digits + `-` + 6 digits + `-` + 4 lowercase hex digits, the id `ledger.py start` writes).
- `FNL_RUN_ROLE=worker`: a fixed role marker.

Worker mode holds only when both are present, the role is exactly `worker` and the id matches the dispatch id format. Anything else (no id, an invalid id, no role, another role) is coordinator mode: today's behavior, unchanged.

Both names are in `run_env.BASE_NAMES`, the allowlist every child environment the plugin builds starts from, so they reach the hooks the child's host runs and every `heavy_run.py` the worker starts, and they survive the shared sandbox's desktop filter (which keeps only the base names). A host config row that names either variable in `## Delegate environment` is refused as a duplicate, as it already is for the other base names.

Desktop transport (10/12/2026): the Antigravity desktop transport drives an already-running app, so the two markers reach only its launcher, never the commands the app runs. Worker mode does not cover that transport: its runs keep today's behavior (no quiet hooks, no script refusals, no test receipts), and the coordinator gives them no receipt reuse; it verifies them as before. The markers stay on the launcher, where nothing reads them, so they are harmless. No new mechanism carries them into the app.

One shared helper, `run_env.worker_mode()`, decides. `run_env.py` is already copied beside every script that needs it; the copies stay identical (CI checks).

The signal is metadata the plugin's own scripts read. It is not a security boundary: a process running as the user can set or clear it.

## A2. Hooks in worker mode

- **Session start** (`session_start.py`, Claude Code and Codex) prints only this fixed line and nothing else: `Delegated run: follow the brief; skip coding-router; do not run merge_check.py or gh pr; the coordinator owns gates and reviews. In a delegated run, run every command in the foreground. Never start a background command or end your turn while one runs. Commit before you report.` No router reminder, user-only line, plugin state, quota, ledger, parallel slots, away or overlay text, checkout warning, session id, context counts, compaction title or handover. It never prints the dispatch id.
- **Compaction nudge** (`compact_nudge.py`, Codex) prints nothing. A worker's context is the coordinator's to manage through the budget and the brief.
- **Session title hook** (`session_title_hook.py`, Claude Code) prints nothing and leaves pending titles alone. The title request script refuses with exit 125.
- **Update notice** (`update_check.py` with no arguments, the session-start hook) prints nothing and starts no fetch worker. Its other commands (`status`, `whats-new`, `target` and the rest) are unchanged; a worker has no reason to run them.
- No hook blocks. Every one of them exits 0.

The other hooks keep today's behavior in part A. A child launched for Claude Code already gets `FNL_AFK_STOP=off`, `FNL_AFK_PERMIT=off` and `FNL_PROOF_NUDGE=off` (owner decision, 19/11/2026).

Antigravity session start is out of scope.

## A3. The brief rule

The brief template's "Constraints" carries: "A delegated run does not run `merge_check.py`, `gh pr` or post reviews; pushing and gates stay with the coordinator unless the brief says otherwise." `brief_check.py` requires it in "Constraints", as it requires the environment rule: a fixed text matched with whitespace collapsed, case and backticks ignored, from its start through "stay with the coordinator". A brief that is missing it is refused with `rule_1_worker`. A review brief says otherwise in its own task text (post your review with `post_review.py`) and keeps the line: the line's own "unless the brief says otherwise" covers it.

Foreground rule (owner's coordinator, 09/12/2026): "Constraints" also carries "In a delegated run, run every command in the foreground. Never start a background command or end your turn while one runs. Commit before you report." Twice a headless worker started its tests as background commands and ended its turn; the `-p` run then exited, the tests died with it and the changes stayed uncommitted. The worker-mode session line repeats the rule. `brief_check.py` requires the line in "Constraints" the same way as the worker rule (`rule_1_foreground`). Enforcer: `brief_check.py` for the line's presence in the brief; following it is agent judgment (advisory), because no hook denies a background command (see "No new denying hook").

Second rule (owner's coordinator, 09/12/2026): an implementation brief's "Tests to run" ends with one `verify_claim.py` run, last, at the worker's final committed head, with the JSON brief path and the full base SHA the brief gives; the worker reports its exit and PASS/FAIL lines. `brief_check.py` refuses a brief whose "Tests to run" names no `verify_claim.py` with `rule_8_final_verify`, except an advice or review brief (the word in its title or file name, and not a rework) and a brief at `Level: 0`. A rework brief is an implementation brief.

How the linter reads the final step (10/12/2026): only a line in "Tests to run" that is an instruction to run `verify_claim.py` counts, so a note not to run it never satisfies the rule. Inside a fenced block, any line that names it and is not a `#` comment counts as a command. Outside one, the clause that holds the mention (the text after the last `.`, `;`, `:`, `,`, `!` or `?` followed by a space before it) must say to run it (`run`, `runs` or a `python3` command) and hold no negation (`not`, `never`, `no`, `don't`, `without`, `skip`, `instead`). The advice, review and `Level: 0` exceptions stay, and a section whose first non-empty line starts with `None.` (the form of a brief that runs no test) needs no final step either.

## A3a. The worker's own verification is the primary evidence

The worker's last-step `verify_claim.py` writes the normal verification receipt for the dispatch and its final head through `record.py`. At accept, when the worker reports that run passed and the checkout's head has not moved, the coordinator reads the output and accepts; `ledger.py finish --outcome accepted` already refuses without a passing receipt for the checkout's current head (script-enforced), and nothing reruns.

Why this path is primary: it closes the gap where the evidence already lives, with one receipt format and one gate in `ledger.py finish`, and the worker that ran the tests already holds the JSON brief, the base and its own head. Coordinators kept running `verify_claim.py` after a worker only because briefs did not ask the worker to, and assembling a valid run afterwards (a full base SHA, the JSON brief, the requests file) was fiddly.

Desktop transport: worker mode does not cover it (A1). Its own run writes the receipt as pillar F2 says, with no test-receipt reuse (A4).

Shared sandbox (merged with pillar F2, 10/12/2026): the policy lets a wrapped run write the verification receipt file of its own dispatch in `state/verification` (`docs/specs/shared-sandbox.md`), so the worker's last step writes its receipt under the sandbox too. This spec does not widen the policy further; `state/test-receipts` stays outside it (A4).

## A4. Test receipts (reuse inside `verify_claim.py`)

With pillar F2 merged (10/12/2026), `verify_claim.py` launches each brief test through `heavy_run.py`, and the coordinator runs no test itself: when no verification receipt was written, the delegate reruns its own command or the coordinator sends the run back. Every `verify_claim.py` run, the worker's own last step included, reads the `heavy_run.py` test receipt before it launches a brief test and counts it instead of the launch when the conditions below hold. In the common case the worker's earlier targeted runs at its final head stand in for its last step's launches, so the tests run once. Under the shared sandbox this receipt cannot be written, so the last step launches the tests.

### What `heavy_run.py` writes

When `heavy_run.py run` runs a plain targeted unittest (the form `python3 -m unittest <module> [<module>]`, the one it already recognizes for its memory ceiling) in worker mode, it records one run in the dispatch's receipt. It needs no new option: the worker signal is the trigger. Outside worker mode, and for any other command, it writes nothing.

The receipt is `state/test-receipts/<dispatch id>.json` under the data root, in a private (0700) folder, written owner-only (0600) through `data_root.atomic_write` while it holds an exclusive lock on that folder. It holds only:

```json
{"v": 1, "writer": "heavy_run", "id": "d20261209-101500-a1b2",
 "runs": [{"head": "<40 or 64 hex>", "checkout_id": "<64 hex>", "at_top": true, "extra_env": false,
           "clean_before": true, "clean_after": true,
           "modules": ["tests.test_x", "tests.test_y"], "exit": 0,
           "passed": 41, "failed": 0, "skipped": 2, "time": 1765274100}]}
```

- `head` is the working folder's `HEAD` commit before the run. `clean_before` and `clean_after` are whether `git status --porcelain --untracked-files=all` printed nothing before and after the run; a `HEAD` that moved during the run makes `clean_after` false.
- `checkout_id` (10/12/2026) is the identity `record.checkout_identity` gives for the working folder: the SHA-256 of its top-level path, never the path. Reuse requires it to equal the verified checkout's identity, so a run in another worktree at the same commit does not count.
- `at_top` and `extra_env` (10/12/2026) say whether the run's working folder was the checkout's top level and whether `heavy_run.py run` passed any `--pass-env` name. Two booleans, never the folder, a name or a value. Reuse requires `at_top` true and `extra_env` false: `verify_claim.py` launches a brief test at the checkout's top level with the base environment, and a run from a nested folder or with an opt-in setting can import or behave differently under the same argv.
- `modules` are the module names from the command, which `heavy_run.py` already matches against a plain dotted-name pattern.
- `exit` is the command's exit code. `passed`, `failed` and `skipped` come from the unittest summary on the command's stderr: `failed` counts failures, errors and unexpected successes; `passed` is the tests run minus failed, skipped and expected failures. The summary must be one coherent pair (10/12/2026): the `Ran N tests` line and the status line (`OK`, `OK (...)` or `FAILED (...)`) right after the blank line unittest prints, with no other `Ran` or status line in the kept tail. No pair, more than one, or an extra status line (a cleanup printing a bare `OK` after the real summary) is ambiguous and recorded as a failed run.
- `time` is the Unix time the run ended. `writer` is always `heavy_run`.
- At most 32 runs are kept per dispatch, the oldest dropped first. A receipt file whose embedded dispatch id differs from the one being appended is never carried forward (10/12/2026): the append starts a fresh receipt for this dispatch.

No command output, no environment value and no path is stored. The module names are the same kind of identifier `select_tests.py` prints.

To read the summary, `heavy_run.py` passes the command's stderr through itself in that mode: every byte is copied to its own stderr as it arrives, and only the last 8 KiB are kept in memory to parse. A short or would-block write is retried until every byte is written or the sink is closed; a closed sink loses the copy, never the drain. The wrapper keeps its bounded lifecycle (10/12/2026): once the command's group is gone it gives the copy a grace of 10 seconds to drain. Past that (a process that left the group still holds the pipe, or a slow sink holds the copy) it closes the read end, returns the exit status it would have returned, and writes no receipt. It writes none either when the capture did not reach the end of the stream cleanly: an incomplete capture is never evidence.

Negative evidence (10/12/2026): a finished run whose summary cannot be parsed, including a setup error that reports zero tests run with an error, is recorded as a failed run (`passed` 0, `failed` 1), so a later failure at the same head always hides an earlier pass. A stopped run (maximum time or memory ceiling), a `HEAD` that cannot be read or an error collecting or writing the receipt leaves no entry. A batch can record a module that did not fully pass as negative evidence. A passing whole module in a standard batch is reusable for a whole-module brief command at the same clean checkout and head. The private pass record binds the module to the interpreter the batch launched. A failure to write never changes the command's exit code or output.

For non-batch runs the pipe in place of inherited stderr applies only to a plain unittest run in worker mode. Batch runs capture each module separately. That is acceptable because unittest's results and summary do not depend on a terminal: the same tests run and the same summary is printed whether stderr is a terminal or a pipe. Only presentation may differ (newer Python versions color the output only on a terminal).

### Shared sandbox

Under the shared sandbox (`docs/specs/shared-sandbox.md`), a wrapped child may write the data root's `logs/`, `state/review-posting`, the heavy-job lock folder and its own dispatch's verification receipt file. `state/test-receipts` is not among them, and this spec does not widen the policy: the write fails, nothing is recorded, and the worker's last step launches the tests.

### Reuse at accept

`verify_claim.py` reads the receipt before it runs the brief's tests. It counts the receipt as the verification evidence and runs no test only when all of these hold:

1. The receipt validates, names this dispatch and its `writer` is `heavy_run`.
2. The ledger holds exactly one `start` record for this dispatch and no `finish` record for it (an open start). It reads the ledger and never edits it.
3. The checkout's `HEAD` equals the head under verification, and the checkout is clean.
4. Every test command in the brief is exactly the form `heavy_run.py` records: `python3 -m unittest` followed only by module names (10/12/2026). Any other form reruns: `-I`, a path or versioned interpreter, another interpreter or an option is a different command whose result the receipt does not establish.
5. For every module those commands name, the latest recorded run at that head and in this checkout (`checkout_id`) that lists it ran at the top level with no extra environment name (`at_top`, `extra_env`; 10/12/2026), was clean before and after, exited 0, and passed in full: `failed` 0, `skipped` 0 and `passed` above 0 (10/12/2026). A skipped or partial run is not a pass.

When they hold, it prints `PASS test <n>: exit=0 receipt` for each command and writes the normal verification receipt through `record.py` with `tests` `passed`, as a rerun would. Otherwise it reruns exactly as today. A model's own report of its tests never counts.

### Trust model

This guards workflow integrity, not against a process running as the user. A worker could forge a receipt in the user's own data root, as it could forge any other local state; the same trust model as `docs/specs/review-rounds.md`. The receipt saves the duplicate rerun of a run that the coordinator's own script recorded; it never replaces a hosted check.

## A5. Tiers

Whoever accepts a dispatch owns its verification. A coordinator above that one (a session coordinator reporting to the main coordinator) checks the verification receipt and does not rerun the tests. `delegate` `references/accept.md` and `checks` `references/accepting.md` say so.

## B. Coordinator-only scripts and skill lines (this pull request)

### B1. Script refusals

In worker mode these refuse with one fixed message, `coordinator-only; report to the coordinator`, on stderr and exit code 125 (the code `delegate_env.py` already uses for a refused launch), before they read or write anything else:

- `ledger.py` `start`, `finish` and `bind-head`;
- a nested `delegate_env.py` (a worker never delegates further);
- `route_pick.py`, `review_route.py`, `merge_check.py`, `auto_merge.py`;
- `quota_probe.py read`;
- `context_snapshot.py probe`;
- `handover_state.py write`, `take`, `survey` and `check`;
- `afk.py`.

One helper beside `worker_mode()` in every `run_env.py` copy, `refuse_in_worker_mode()`, prints the message and exits; each script calls it once at its command-line entry (`main()` or the subcommand it refuses), never at import time, so a module another script imports keeps working. `ledger.py`'s other subcommands (`open`, `summary` and the rest), `quota_probe.py status`, `context_snapshot.py record` and `handover_state.py read` keep working in worker mode. `review-gate` and `tidy` gain a `run_env.py` copy, identical to the others and in the same CI copy group.

Exception: a review worker's `post_review.py` stays allowed. In worker mode it reads the local ledger the way `verify_claim.py` `open_start` does and runs only for an open review dispatch (10/12/2026): exactly one start record of `FNL_DISPATCH_ID`, of kind `review`, and no finish record. With any other kind, no start record, more than one, a finish (the coordinator closed the dispatch) or an unreadable ledger it refuses with the same message and code. `verify_claim.py` and `heavy_run.py` stay allowed and unchanged.

Settled decisions (coordinator, 10/12/2026):

- **Session coordinators.** A coordinator is never launched through `delegate_env.py`. A session coordinator is opened as a session of its own (`delegate` `references/coordinator-sessions.md`), so it never carries the worker signal and never meets a refusal. `delegate` `SKILL.md` states the same rule.
- **Shared seams with pull request 529.** `ledger.py` and `route_pick.py` change only by the smallest insertion (one import and one call) at a seam that is the same on `dev/v0.4.0` and on the branch of pull request 529, so the two merge without a conflict; see "Pull request notes".
- **Worker steps move to the coordinator.** The delegate, review-gate, checks and handoff procedures already give routing, ledger records, quota readings, merges and dispatch to the coordinator. Two places named no actor and now name it: `review-gate` `references/reviewers.md` (the coordinator, never the review run, closes a review dispatch with `ledger.py finish --review-url`) and `delegate` `references/ledger.md` (a run `delegate_env.py` launched does not bind its head; the coordinator records it with `finish --head`). A review worker posting through `post_review.py` stays.

### B2. Skill lines

`delegate`, `review-gate` (routing and posting), `tidy`, `afk`, `advisor` and `update` each get one line: "In a delegated run, do not run this skill; the coordinator does." Each names its enforcer: the script refusals for `delegate` (`ledger.py`, `route_pick.py`, `delegate_env.py`, `afk.py`), `review-gate` (`review_route.py`, `merge_check.py`, `auto_merge.py`; a review run still posts), `tidy` (`context_snapshot.py probe`, `quota_probe.py read`, `handover_state.py write`), `afk` (`afk.py`) and `advisor` (`route_pick.py`, `ledger.py start`); advisory (agent judgment) for `update`, where no script enforces.

### Tests in a worker run

A worker's tests inherit the worker signal through `heavy_run.py`, and many tests call a refusing entry in process (`route_pick.py`, `merge_check.py` and others call `main()`) or pass the inherited environment to a child. So that they pass in a worker run as in CI, the test package (`tests/__init__.py`) drops `FNL_RUN_ROLE` from its own process environment when it loads; a test that needs worker mode builds its own environment. `heavy_run.py` is unchanged and still writes the worker's receipt from its own environment.

### Pull request notes

The seams shared with pull request 529 (branch `claude/decision-matrix-consumers`, head `c2b01676`), unchanged on both branches:

| File | Function | Line on `dev/v0.4.0` | Line on the 529 branch | Insertion |
|---|---|---|---|---|
| `skills/delegate/scripts/ledger.py` | `main()`, after `args = build_parser().parse_args()` | 2228 | 2434 | when `args.func` is `cmd_start`, `cmd_finish` or `cmd_bind_head`: import and call `refuse_in_worker_mode()` |
| `skills/delegate/scripts/route_pick.py` | `main(argv=None)`, before `parser = build_parser()` | 177 | 233 | import and call `refuse_in_worker_mode()` |

## No new denying hook

A hook that denies, for example, a Bash call to `gh pr` would need a new scoped exception in `CLAUDE.md`. This spec adds none: the session-start line and the script refusals carry the rule.

## Tests

- `delegate_env.py`: every family path passes `FNL_DISPATCH_ID` and `FNL_RUN_ROLE` to the child (checked by variable name only); the allowlists carry `FNL_RUN_ROLE`.
- `session_start.py`: valid, invalid and absent signals; the worker line alone; the id value never echoed.
- `compact_nudge.py` and `update_check.py`: nothing printed in worker mode, exit 0.
- `heavy_run.py`: the receipt's exact fields, the checkout identity included, owner-only and atomic; nothing written outside worker mode; a write failure leaves exit code and output unchanged; a setup error that runs no test is recorded as a failed run; no receipt when the capture did not finish or outlived its grace, with the exit code kept; short, blocked and closed stderr writes; only one coherent summary parses; `at_top` and `extra_env` recorded as flags.
- `verify_claim.py`: a matching receipt accepted without a rerun; a rerun for a moved head, a dirty tree, a failed run, a missing module, another dispatch, no open start record, a receipt not written by `heavy_run.py`, a skipped, partial or later unparsed run, another checkout, a nested folder, extra environment names and a command not in the exact recorded form; a receipt of another dispatch is not carried forward.
- The refusals (`tests/test_worker_refusals.py`): each refusing entry exits 125 with the message in worker mode and does not refuse with another role, on a synthetic environment of `FNL_DISPATCH_ID`, `FNL_RUN_ROLE` and an empty temporary home that is also the account database's home; `post_review.py` runs in worker mode only for an open review dispatch (not closed, duplicated, missing or unreadable).
- `brief_check.py`: a brief without the worker rule or the foreground rule is refused; an implementation brief without a final `verify_claim.py` step is refused, and advice, review, level 0 and `None.` briefs are not; a negated or passing mention does not count, a fenced command does; the template passes.
