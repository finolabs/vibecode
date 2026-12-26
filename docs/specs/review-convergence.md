# Review convergence and proportion

Status: implemented; in 0.3.5 (428 to 434); owner decisions 02/12/2026; the `CLAUDE.md` load-guard rule (part D) approved by the owner as written on 02/12/2026; ships in 0.3.5; the test levels of 04/12/2026 are implemented for 0.3.8.

## Why

Review loops in the owner's projects did not converge. Rework rounds per pull request:

| Pull request | Rework rounds |
| --- | --- |
| This repository, pull request 418 | 21 |
| Repository A, map work 023 | 12 |
| Repository B, item 005 | 10 |
| Repository C, Spike A | 4–5 per pull request |

Each round added a mechanism (a decoder, a retry, a probe), and that mechanism produced the next round's findings. Every one of these loops stopped only when the owner settled the scope by hand ("review only the delta", "raise the bar").

The plugin already holds the parts:
- `Rework limit: 2` in the host config;
- the `coding-router` Checkpoint ("after two failed corrections, stop");
- `coding-router` "Proportion".

All three are advice and none fired. `review-gate` lets every MEDIUM block a merge.

Verification also ran out of proportion:
- A rework brief asked for a timing test "under CPU contention". The run started 40 busy loops and the load average reached 140.
- On 02/12/2026 a test run of another project drove the load average to 395 and killed the shared browser service.
- Smaller cases: three-browser passes, an hour of full suites after a 20-minute UI change, and receipts deleted by a run at another head.

Sources:
- the owner's rules for Repository C (a note in the owner's knowledge base);
- the owner's lessons pack (02/12/2026);
- the two 0.3.6 items the owner approved on 01/12/2026: the convergence rule and the property test for a class of inputs;
- the owner's decisions of 02/12/2026 (recorded in the owner's knowledge base).

The 17/12/2026 owner decision supersedes the security threshold below. See the [current blocking rule](../../skills/review-gate/references/convergence.md).

## Decisions settled (owner, 02/12/2026)

1. **What blocks.** A review finding blocks a merge only when it does one of these:
   - breaks an acceptance criterion of the work;
   - breaks a constitution principle or a rule of `CLAUDE.md`, `AGENTS.md` or another scoped instruction;
   - is a regression.

   Every other finding is **Deferrable**, whatever its severity. Two kinds always block:
   - a security finding of CRITICAL or HIGH;
   - a security NEEDS-VALIDATION item.

   This replaces "CRITICAL, HIGH and MEDIUM block".
2. **Round cap.** When a pull request's REWORK rounds reach the recorded `Rework limit` (default 2), `review_route.py` refuses to route another review of that pull request unless the owner settles scope with `--owner-scope delta` or `--owner-scope bar`. Under an away lease the decision goes through afk "Decide".
3. **Load guard.** The load guard ships in 0.3.5 as the scoped exception [Load guard](../rules/exceptions.md#load-guard) (part D). It is opt-in; the owner approved its text on 02/12/2026.
4. **Scope of 0.3.5.** The rest of this spec ships in 0.3.5, together with the small follow-ups in part F. The tag waits.

## A. Rules (text in skills; advisory unless part B or C enforces them)

### `review-gate`: convergence

This section goes in a new `references/convergence.md`, because `SKILL.md` is at its size limit. `SKILL.md` keeps a three-line pointer and the new "Blocking" sentence.

- **Blocking** follows decision 1. A reviewer writes Deferrable findings under `### Deferrable`. A review whose only findings are Deferrable uses `verdict=APPROVE`.
- **Dispositions.** The coordinator gives every finding a disposition in the rework brief:
  - fix now;
  - defer, naming the task or follow-up that owns it;
  - reject, with a reason.

  A brief carries at most five fix-now items (`Fix-now cap`, default 5).
- **No new layer.** A finding inside a mechanism that an earlier round added is fixed by reverting it or narrowing its scope, never by adding a layer.
- **Two failed patches.** After two failed patches of one invariant, replace the mechanism with the smallest design that can be checked. A third patch is not allowed. This is the `coding-router` Checkpoint, and it stays advisory: it counts failed patches of one invariant. The round cap (B2) counts REWORK rounds per pull request, a different and coarser count, and it is the part that stops a loop mechanically.
- **Delta-only re-review.** A re-review covers the delta since the last reviewed head and confirms that the earlier findings are closed. Findings outside the delta are follow-ups.
- **Briefs repeat the rules.** Every rework and review brief carries a `## Proportion` section that repeats the blocking rule, the no-new-layer rule and the test limits. Worktrees, Codex and headless runs do not load local instruction files, so the brief is how the rules reach them (B1).

### `checks`: proportion

- **Test count.** Tests cover each fixed defect or new behavior once.
- **No artificial load.** No artificial CPU or memory load, no stress tools, no parallel repeat runs. One file runs at most ten times, in sequence. Timing tests become deterministic through signals, injected clocks or events, never through contention.
- **A class of inputs.** When a fixed bug belongs to a class of inputs (a numeric boundary, a format family), its regression test sweeps the class as one property test instead of testing one point (owner, 01/12/2026).
- **UI iteration.** Serve the build and run at most one targeted check. Full suites run once, after the owner approves the look.
- **Browsers.** One browser, unless the change depends on the browser engine.
- **Fixtures.** Fixtures use personal scale (about 1,000 items). Larger scales run only when the owner asks.
- **A wait that gives up is not a test result.** Report it as "no test ran" (B4).

### `checks`: test levels (owner decision, 04/12/2026; for 0.3.8)

The rules above bound how tests run while code is written. None made an agent judge how much testing to propose. On 04/12/2026 a coordinator put 39 paid evals (20 to 38 USD) and a manual trial before a release. Asked whether they were needed, it cut them to 3 single runs for about 3 USD: it could judge, but nothing had asked it to before it proposed.

- `skills/checks/references/proportion.md` (section "Test levels") holds the five levels and their rules, for tests, evals, real runs and trials alike. The agent takes the lowest level that answers an open question.
- The session-start text names the step, because a proposal is often made in a session that is not coding.
- `brief_check.py` expects one `Level: <0 to 4>` line in `## Tests to run`, and `Question:`, `Cost:` and `Stop:` from level 3 up. Otherwise it prints `warning rule_7_test_level` and still exits 0: refusing briefs that passed before would be a breaking change, so a refusal waits for a MINOR release.
- Enforcer: the script for the brief's lines; agent judgment for the level itself and for a proposal in conversation (advisory). No hook reads what an agent proposes.

### `coding-router`

The new text goes in `references/proportion.md`; `SKILL.md` is at its size limit.

- **Spikes.** A spike proves feasibility. Production hardening (timeouts, limits, rollback, policy beyond safety) goes to its own task unless an acceptance criterion names it.
- **Map before you build.** Before changing what a view shows, write a five-line note that maps the new data onto the existing model and renderer. Reuse the renderer and change only the data.
- **Ask what it means.** When a request names an effect ("it has no motion yet"), ask what the effect should express before building it.
- **Smallest workflow.** Use the smallest workflow that handles the observed failures. Deterministic validation stays in code.

### `handoff` brief template

- A rework brief gets `## Dispositions` and `## Proportion`.
- A review brief gets `## Proportion`.
- Both get `## Out of scope`, where hardening and deferred items are named.

### `setup` and `tidy`

- **Configuration is local by default.** Plugin and agent configuration goes to the data root or untracked local files. A tracked file is used only when the owner names it.

## B. Mechanisms (enforced by scripts)

### B1. `brief_check.py` (`handoff`)

- A brief whose first heading or file name marks it as a rework brief (`rework`) must contain:
  - `## Dispositions`, with at most `Fix-now cap` items under fix now;
  - `## Proportion`.
- A review brief (`review`) must contain `## Proportion`.
- A missing section, or too many fix-now items, is an error with a rule id (`rule_5_dispositions`, `rule_6_proportion`).
- `delegate` already runs `brief_check.py` before a dispatch, so a failing brief is not dispatched (advisory where a host skips the step).

### B2. Round counter (`review-gate` `review_route.py`, `merge_check.py`)

- **Counting.** The rounds of a pull request are the distinct heads at which a posted `fnl-review` marker has `verdict=REWORK`. They are read from the pull request's comments, as `merge_check.py` reads them now. Only markers that `merge_check.py` would count are eligible: the author has write access and the comment is unedited. A fixture with an ineligible marker shows that it does not count.
- **At the limit.** When the count has reached `Rework limit`:
  - `review_route.py <args> --pr <n> --repo <owner/name>` prints `round cap: <count>/<limit>` and exits 1;
  - with `--owner-scope delta|bar` it routes, and its output line names the scope; the flag carries a decision the owner made and that was recorded where the workflow records it (the owner's own words in chat, or an afk "Decide" record), since a flag alone names no actor;
  - `merge_check.py` prints a `checkpoint due` line beside a blocked merge.
- **Without `--pr`.** `review_route.py` behaves as it does today, so the first review of a branch with no pull request still routes.
- **Ledger.** `ledger.py finish` already records `--rework-rounds`; nothing new.

### B3. Artificial load (`heavy_run.py`, the heavy-job gate)

`heavy_run.py run` refuses, with exit 2 and the fixed message `artificial load is not allowed (checks "Proportion")`, a command whose words show:
- a busy loop: `while(true)`, `while (true)`, `for(;;)` or `while :` inside an `-e`, `-c` or `--eval` argument of `node`, `python`, `python3`, `perl`, `ruby`, `bash`, `sh` or `zsh`;
- a stress tool: `stress`, `stress-ng`, `yes`, `cpuburn`;
- a run of `seq N` with N above 10 that wraps a test command.

`heavy_run.py` is the authority for these refusals and reads the argv it receives, after shell expansion. The detectable forms are: an interpreter's `-e`, `-c` or `--eval` argument containing a busy loop; a stress tool as the program; and a `bash -c`, `sh -c` or `zsh -c` script that wraps a test command in `seq N` with N above 10 or in a `while` loop. Other spellings are not detected and stay advisory.

The heavy-job gate's built-in list gains the same detectable forms only where its plain-word parser can classify the command (no command substitution or unquoted parentheses). When the owner configured `- Heavy command:` patterns, they replace the built-in list as today, and the new forms are not added. `heavy_run.py`'s refusal applies either way. On Claude Code a matched command is denied unless it runs through `heavy_run.py`, which then refuses it. Fixtures cover each detectable form at both entry points. This changes only what the exception [Heavy-job gate](../rules/exceptions.md#heavy-job-gate) already lets the gate match.

### B4. Script fixes

- **`heavy_run.py`.** Every give-up message starts with `no test ran:` and names the gate that stopped the run (load, memory pressure, wait cap).
- **Memory pressure.** A memory-pressure `warning` stops a run only when free memory is also below `Memory minimum`. A `critical` level always stops it.
- **Receipts in `checks.py`.** The receipt is kept per head (`receipts/<head>.json`). A run writes only its own head's receipt and never removes the receipt of a head it did not run, except through retention: when more than 20 receipts exist, the oldest by write time is pruned. A reader at a head whose receipt was pruned finds none and reports that the checks need a run, as it does today with no receipt. Writer and readers keep the repository and check-list binding that `checks_list.py` enforces today, and `merge_check.py`'s receipt reader follows the per-head layout.
- **Effective limits.** `/setup doctor` gains a `limits` block. It prints each effective limit with its source: the heavy load limit, the memory minimum, the wait cap, the rework limit, the fix-now cap, the parallel limit and the load guard state. Each source is a host config line, a project settings file or a built-in default. When a repository's check command runs through a wrapper that holds its own gate (a script that names `uptime`, `sysctl vm.loadavg` or a load number), the block prints a warning.

### B5. Load guard (new scoped exception; text for `CLAUDE.md` below)

`delegate_env.py` runs a delegated child in its own process group. While the child runs, the guard polls the one-minute load average every 15 seconds. When the load average stays above `Load guard limit` (default 4 × the number of CPU cores) for `Load guard minutes` (default 3), the guard acts only if the child's process group is the largest contributor. That is decided by summing the `%cpu` of the group's processes from one `ps` call under the exception-three rules: fixed argv, owner-checked path, 2-second limit, output cap. When both hold, it:
1. sends SIGTERM to that process group;
2. sends SIGKILL 10 seconds later;
3. records `ended` with exit `load_guard`.

The `ended` record accepts this one string beside the integer exit codes: `delegate_env.py` writes it, `ledger.py` validates it as a closed value, and `scripts/open_dispatch_nudge.py` and every other reader of `ended` treat it as an ended run. Numeric exits keep today's handling. PR 5 carries these producer and reader changes with a test that the saved event reads back as ended.

The child is launched in its own session, so its process group id is its own pid. The guard keeps that id valid through the grace period and cancels escalation when the group has exited or its identity cannot be established. A deterministic lifecycle test shows that the delayed SIGKILL cannot reach another group and that hard-cap wrappers already in use still work.

The guard is off unless `setup` turned it on, records nothing else, sends nothing anywhere, and touches no process outside the group that `delegate_env.py` started.

## C. Metrics

- The dispatch ledger's `rework_rounds` already feeds the dashboard scorecard.
- `merge_check.py`'s `merge_gate` event gains one closed field, `rounds`: the B2 count, capped at 20. It goes through `SCHEMA` in `fnl_metrics.py`, `docs/specs/usage-metrics.md` and `PRIVACY.md`.
- The dashboard's merge-gate pane shows rounds per pull request: median and p90.

## D. `CLAUDE.md` text (approved by the owner, 02/12/2026)

> - Thirteenth scoped exception, the seventh that may stop work (owner decision, 02/12/2026; design in `docs/specs/review-convergence.md` part B5): the opt-in load guard in `delegate_env.py`.
>   - **Opt-in.** It is off unless the user turned it on in `setup`, with a consent question of its own and a shown preview, recorded as `Load guard: on` in `## Heavy jobs` of the canonical host config. If that cannot be resolved, it is off.
>   - **Process group.** It runs only around a child that `delegate_env.py` itself starts, in that child's own process group.
>   - **Readings.** It reads the one-minute load average every 15 seconds and the core count once.
>   - **The `ps` call.** It runs `ps` at most once per check, under these rules: fixed argv, an absolute root-owned path, no shell, an allowlisted environment, a 2-second limit and a 256 KiB cap. It keeps only the group's summed `%cpu` and the largest other group's sum.
>   - **When it acts.** Only when the load average has stayed above `Load guard limit` (default 4 × cores) for `Load guard minutes` (default 3), and the child's group is the largest contributor. It then sends SIGTERM to that group, then SIGKILL after 10 seconds, and records the dispatch's `ended` line with exit `load_guard`.
>   - **What it never does.** It never signals any other process, never reads command lines, arguments, paths or environment values, stores nothing else and sends nothing anywhere.
>   - **Errors.** On any error it stops watching and lets the child run.
>   - **Off switches.** `FNL_LOAD_GUARD=off` disables it. `--remove` in `setup` takes the line out.
>   - **Coverage.** It covers every family that `delegate_env.py` launches, on macOS and Linux.
>   - **Privacy.** `PRIVACY.md` (section "Load guard") carries this text.
>   - No code for it lands before this rule is merged.

## E. Pull requests

| # | Content | Review kinds |
| --- | --- | --- |
| 1 | This spec, the `CLAUDE.md` exception (D), and the "Load guard" section of [PRIVACY.md](../../PRIVACY.md) | code, security (`CLAUDE.md` counts as instruction) |
| 2 | Part A text: `review-gate`, `checks`, `coding-router`, `handoff` and `setup` references; help pages; map; README rows | code, security |
| 3 | B1, B2: `brief_check.py`, the round counter and the `merge_check.py` line, with their tests | code, security |
| 4 | B3, B4: `heavy_run.py` refusals and messages, the heavy-gate list, memory pressure, per-head receipts, the doctor limits block | code, security |
| 5 | B5 load guard and its `setup` question, after PR 1 merges | code, security |
| 6 | C metrics field and the dashboard figure | code, security, ui |
| 7 | F small follow-ups | code, security |

Each pull request updates `CHANGELOG.md` under `[0.3.5]` and adds a row to `release-0.3.5.md`. `upgrades.json` gets notes for the round cap, the blocking rule and the load guard.

## F. Small follow-ups folded into 0.3.5

- **Codex trailers.** `review_route.py` `TRAILER` accepts `Co-Authored-By: Codex (<model>) <address>`. On 02/12/2026 that trailer made routing fail twice: once on PR 421, and once on the release pull request, which had to be recommitted.
- **`ledger.py finish --accept-unverified`.** On a review dispatch it keeps `--review-url`, so it records `review_posted` and `review_comments`.
- **`README.md`.** Remove the stray space in `` ` lane=yes` ``.
- **`docs/specs/index.md`.** The auto-merge row drops "merge waits for the owner's go".
- **`test_heavy_run`.** Covers a known nonzero run duration.
- **Setup help.** The `codex/alt=20` example's threshold text matches 20%.

## Acceptance

- `brief_check.py` reports these errors:
  - a rework brief without Dispositions or Proportion;
  - six fix-now items;
  - a review brief without Proportion.

  A rework brief with five fix-now items passes.
- `review_route.py --pr` handles the round cap:
  - with two REWORK heads and limit 2, it exits 1 with `round cap: 2/2`;
  - with `--owner-scope delta`, it routes;
  - without `--pr`, it behaves as before.
- `heavy_run.py run` refuses the busy-loop and stress fixtures with exit 2, and accepts `python3 -m unittest tests.test_x`.
- A give-up prints `no test ran:`. A memory-pressure warning with free memory above the minimum does not stop a run.
- Receipts:
  - a `checks.py` run at head B keeps head A's receipt;
  - a reader at head A reads A's receipt.
- The doctor limits block prints each limit with its source. A repository wrapper fixture (`uptime` inside the check script) triggers the warning.
- Load guard, tested with a fake load reader and a child that sleeps:
  - after the window, it terminates the child's group and records `load_guard`;
  - it does nothing when another group is the largest;
  - it does nothing when it is off or on any error.
- Tests use synthetic commands and fake readers; no test creates real load.

## Out of scope

- Changing how reviewers assign severity.
- A guard for processes that `delegate_env.py` did not start.
- Windows.
