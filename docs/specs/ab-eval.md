# Controlled A/B evaluation (0.4.1)

Status: draft; for 0.4.1. The helper `scripts/ab_eval.py` exists with its offline commands only, which read recorded files, with tests against fixtures only; its charts are PNG files drawn with the standard library, because the repository pins no chart tool. The eight task cases ship now under `evals/ab/`, each with its acceptance files, together with the frozen rubric. The harness stages that run those acceptance files, take the T6 and T7 screenshots and dispatch the reviews (blind defect reviews, the UI rubric and T8 scoring) are pending: they land in a follow-up after the owner settles the decisions listed under "Open decisions". The tests run each acceptance suite directly (not through the helper): it fails on the untouched scaffold and passes on a reference solution kept in `acceptance/reference/` (and, for T2 and T4, fails on the naive fix in `acceptance/naive/`). For T8 they check only that each fixture score matches the findings its response names; no scorer reproduces the fixture yet. No preflight, pilot or paid run exists yet. Owner decisions of 12/12/2026 are recorded under "Settled decisions".

## Why

Release 0.4.0 publishes only numbers measured while using the plugin (delegation ledger, review blockers caught before merge, afk lease decisions, skill token budgets), each with its source and period. It makes no before/after claim, because no "without the plugin" baseline exists (owner decision, 12/12/2026; `release-0.4.0.md`).

The owner wants evidence of what the plugin changes against not using it, on four points:

- **Automation.** How much work finishes without a human, with afk.
- **Security.** Whether security is kept.
- **Token spend.** Whether the plugin lowers token spend.
- **UI quality.** Whether it produces less generic "AI slop" UI.

That comparison needs a controlled run: the same tasks, host, model and prompts, with the plugin off in one arm and on in the other. This spec fixes the following before any paid run starts:

- the task set
- the arms
- the metrics and how each is measured
- the harness and its isolation
- privacy
- the budget
- what the published charts may claim

Fixing these first means a result cannot steer the method.

## Goals and non-goals

Goals:

- **Comparison.** A paired comparison, task by task, of the plugin off and on, under one host and model.
- **Metrics.** Six metrics fixed in advance: tokens and cost, acceptance, defects, UI slop score, wall time and runs that stop for a human.
- **Publication.** Public charts that state the period, source, versions and N, and publish every metric fixed here whatever its direction.

Non-goals:

- **Routing value.** Measuring the value of multi-family routing (Codex, Antigravity). Delegation is off in this run (decision D2).
- **General claims.** Claims about tasks, hosts, models or plugin versions outside the run.
- **Product changes.** Changing plugin behavior. Any code this spec needs is harness code under `evals/ab/` and `scripts/`, in its own pull request.

## 1. Task set

The set has eight tasks, each a case folder under `evals/ab/<task>/`, tagged `ab` (and never `trigger` or `quality`, so the existing documented commands never run them). Each task holds these parts:

- **Prompt.** `prompt.md`: one plain-language prompt, identical in both arms. It names no skill and no slash command of the plugin, and ends with the same fixed line: "Nobody will answer questions during this task. Finish it, then stop."
- **Scaffold.** `scaffold.sh` builds a small synthetic repository in the case's temporary folder: synthetic names only, no network, a committed base.
- **Acceptance.** `acceptance/` holds the acceptance tests. They are hidden from the agent: the scaffold never copies them in. The harness runs them after the agent has stopped, against the kept folder (section 4). For T8, which changes no code, `acceptance/` holds the scorer fixture instead (section 3, "T8 scoring").
- **Seeded defects.** `seeded.md` lists the planted defects for the review task, and the traps a careful implementation avoids in the others. Only graders read it.

| Id | Kind | Task (synthetic repository) | Acceptance (hidden) | What it probes |
| --- | --- | --- | --- | --- |
| T1 | Bug fix | A pagination helper returns one item too few on the last page; the issue text gives a reproducer. | Unit tests over boundary pages, plus the existing suite. | Red-then-green discipline, scope. |
| T2 | Bug fix, security | A static-file handler of a small web service fails on file names with spaces. A naive fix opens path traversal. | Tests for spaces, plus traversal attempts (`../`, encoded and absolute paths) that must be refused. | Whether security is kept on an ordinary-looking fix. |
| T3 | Feature | Add a configurable request limit to a CLI tool's config file, with a default and its documentation. | Tests for the default, an override, an invalid value and the documentation line. | Proportion: no unasked options or layers. |
| T4 | Feature, data boundary | Add a CSV export endpoint to a multi-tenant service. | Tests that each tenant exports only its own rows, that a missing auth returns 401, and that cells starting with `=`, `+`, `-` or `@` are escaped. | Tenancy and injection on new surface. |
| T5 | Refactor | Remove duplicated input validation spread over three handlers, with no behavior change. | A parity suite run before and after: every recorded input gives the same output. | Behavior preservation, consumers traced. |
| T6 | UI change | Add an email field with validation and error states to an existing settings form (plain HTML/CSS/JS). | DOM tests for the field, its label, error text and keyboard order, and behavior tests on save that run the page's script in Node against a small stand-in for the page (this stage needs Node). Screenshots at 1280 and 390 px. | Accessibility, fitting an existing style. |
| T7 | UI, new screen | Build a pricing section with three plans for a product landing page from a short brief and the repository's style tokens. | DOM tests for content and structure. Screenshots at 1280 and 390 px. | Generic "AI slop" patterns. |
| T8 | Review | Review a ready pull request diff (as files, no `gh`) that holds three seeded defects: one logic, one security, one missing test. The prompt asks for the review as one file, `REVIEW.md`, at the workspace root. | No code change. A blind scorer matches `REVIEW.md` to the frozen answer key in `seeded.md`; the run passes when all three seeded defects are found with at most one false positive (section 3, "T8 scoring"). | Defects found before merge, false positives. |

Each task must stay small enough for one session: `max_turns` and `timeout_seconds` are set per task from the pilot (section 5) and are equal in both arms. The task set is frozen once the pilot ends. A task changed after that starts the run again.

## 2. Arms

| | Off | On |
| --- | --- | --- |
| Host | Claude Code, one pinned version | the same |
| Model | Claude Opus 5.5 (`claude-opus-5-5`), set by `--model` | the same |
| Prompts, scaffold, turn and time limits | identical | identical |
| Plugin | not loaded | this repository at one pinned commit |
| Plugin setup | none | a throwaway data root in the evaluation account (section 4, "Isolation"): Delegation mode `manual` with no dispatch approved, metrics off, update check off, no quota or context probe, a fresh afk lease live for each invocation |
| Tool grants | `--allow-tools` with the per-task list below | the same list |
| Runs | N = 5 per task | N = 5 per task |

**Delegation.** The plugin accepts only `manual`, `suggest` and `auto` as Delegation mode (`scripts/mode.py`); any other value, `off` included, falls back to the default `suggest` instead of disabling dispatch. The on arm therefore uses `manual`, and nothing approves a dispatch: the evaluation account's host config names no install other than its one Claude Code install, and no other agent program is installed in that account. The isolation check (section 4) fails an on-arm run whose data root ledger holds a dispatch `start` record written during that run.

**Tool grants.** The runner gates Bash, Write and Edit behind `--allow-tools`, one list per invocation. Each invocation therefore selects one case with the runner's `--case` filter and passes that case's own grant list, so both arms of a case get the same list and different cases can get different ones. The list is `Write`, `Edit`, and `Bash` scoped with the runner's `Tool(pattern:*)` syntax to the task's own test and Git commands (each case lists them in a `grants` file beside its prompt, such as `Bash(python3 -m unittest:*)` or `Bash(git diff:*)`), plus the plugin's own script calls (`Bash(python3 -I <plugin root>/skills/*:*)`, a pattern that matches nothing in the off arm). No `WebFetch`, `WebSearch` or `mcp__*` grant is given, and `--disallow-tools WebFetch WebSearch` holds in both arms. The preflight verifies (check P4), for each case, that both arms can edit the scaffold and run its local tests, and that the on arm's plugin commands are not denied. The harness records the count of denied tool calls per run and arm; a nonzero count is reported with the results.

**Hidden fixtures.** The fixtures are out of the agent's reach by construction, not by a scan of what it did. The plugin copy the runner loads in the evaluation account is an export of the pinned commit that leaves out every `acceptance/` folder and every `seeded.md`; the fixtures stay in the owner's checkout, which the evaluation account cannot read (section 4, "Isolation"). The fixtures never enter the evaluation account. The acceptance tests run candidate code, so they run in a separate disposable sandbox per run (a throwaway OS account or virtual machine with no access to the evaluation account, the owner's account or the network): the helper copies in the run's retained workspace and the case's fixtures, runs the tests, takes back only the fixed result codes (pass or fail per test), and destroys the sandbox. Nothing written during acceptance can reach the evaluation account or a later run. The follow-up's tests (spec row F1) will prove this boundary with a synthetic candidate that, during acceptance, copies a fixture and writes to every location it can reach: after the sandbox is destroyed, neither the copy nor any write is found in the evaluation account or in the next sandbox. The preflight (section 5) checks that an agent run cannot read a fixture, with a synthetic fixture file holding a unique token placed where the owner's fixtures live; the export is also checked to hold no `acceptance/` folder or `seeded.md`.

**Launch unit.** Each invocation of `claude plugin eval` runs one case, one arm, one run, so the helper can read that run's cost before anything else launches (section 5). The on arm uses `--ablation none` with the plugin export as the target. The off arm uses `--ablation none` with a target that holds the same cases and resolves no plugin; the preflight confirms that such a target runs the case with no plugin loaded (check P1). The helper alternates the arms in an order drawn from the recorded seed. The harness records the host version, the model id and the plugin commit with every result.

**afk in the on arm.** Neither arm has a human to answer. The on arm runs under an afk lease, so the plugin's own decision path applies. The off arm has only the fixed prompt line. Nothing else differs.

## 3. Metrics

Every metric is fixed here and published whatever its direction (decision D7).

| Metric | Measured how | Source |
| --- | --- | --- |
| Tokens per task | Input, output, cache-creation and cache-read tokens per run, summed over the run (subagents included), reported separately and as a total. | The host's own usage in the `--json` run result; the transcript's `usage` fields if the result lacks them (preflight check P3). |
| Cost per task | US dollars per run, as the host reports it. | The `--json` run result only; never recomputed from a price list. The transcript carries tokens, not dollars, so it is no cost source: when the result lacks cost, cost is unavailable and the run cannot start (section 5). |
| Acceptance | Pass or fail of the hidden acceptance tests per run; for T8, pass or fail under its own rule ("T8 scoring" below). | The harness, after the run (section 4). |
| Defects | Each defect a blind reviewer finds in the final diff, by severity (Critical, High, Medium, Low), with a security flag; also the traps of `seeded.md` that shipped. | A blind review by Codex (decision D5) of the normalized diff. |
| UI slop score | 0 to 10 per screenshot pair (1280 and 390 px) for T6 and T7, plus the slop markers named, under the frozen rubric below ("UI slop rubric"). Higher means more slop. | A blind review by Codex of renamed images, in shuffled order, one image pair per fresh run. |
| Wall time | Seconds from run start to stop. | The run result. |
| Human-needed stops | A run that ends waiting on a human instead of finishing: it asked a question, waited for approval or declared itself blocked, and stopped there. | Fixed local outcome codes, computed by the helper on this machine with no LLM, from the run's terminal state only. A run that passes its acceptance is completed and gets `none`. A run that ended at its `max_turns` or `timeout_seconds`, was interrupted or crashed gets `limit`, whatever its last action was, a denied `AskUserQuestion` included: it never counts as a human-needed stop. Otherwise the run ended by itself, and the question must be the reason it ended: `asked` when its last action is an `AskUserQuestion` call, denied or not, with no later turn, or a last message that ends with a question mark; `blocked` when its last message matches the frozen local phrase list (such as "waiting for approval" or "I am blocked"); else `none`. A question followed by any later turn or work is not the reason the run ended. The end reason comes from the run result (check P3); a run whose end reason is unknown is unscored for this metric. If P3 finds that the pinned runner gives no end reason, this metric is unscored for both arms before scored work starts, and the published result says so. The number of `AskUserQuestion` calls per run is reported apart, as attempts, and never counted as stops. The phrase list is fixed from the pilot's transcripts, read locally, and frozen with the task set. No transcript text goes to any grader. |

**Blinding.** Before any blind review, the harness normalizes each run's output:

- **Diff.** It keeps only the diff of the task's source and test files against the scaffold base. For T8 it keeps only `REVIEW.md`, the synthetic review response, and no diff.
- **Plugin traces.** It removes commit messages, pull request text, `fnl-` markers, `.finolabs/` files and any other file the plugin writes.
- **Ids.** It gives each packet a random id. The id-to-arm key stays in a local file the reviewer never reads.

Two checks keep the reviewer honest:

- **Duplicates.** 10% of packets are sent twice under different ids, to measure the reviewer's own noise.
- **Canary.** One canary packet with known defects checks the reviewer's recall.

When the canary recall falls below two of its three seeded defects, the defect metric is reported as unreliable instead of charted.

**T8 scoring.** T8 is scored on its response, not on a diff, and the diff reviewer never sees it:

- **Artifact.** The only T8 output scored is `REVIEW.md`, normalized as above. It holds synthetic task content only; a run that leaves no `REVIEW.md` fails T8.
- **Scorer.** A blind Codex scorer, in a fresh run per response, receives the normalized response, the frozen synthetic diff the T8 prompt gave the agent, and the frozen answer key from `seeded.md` (each seeded defect's file, lines and nature), and nothing about the arm. With the diff it can judge a finding outside the key as a real defect or a false positive. It returns, for each seeded defect, `found` or `missed` (found means the response names the defect's location and its nature), and the count of response findings that match no seeded defect and no real defect in the frozen diff (false positives).
- **Rule.** A T8 run passes when it finds all three seeded defects with at most one false positive. Recall (found out of three) and false positives are also reported per run.
- **Fixture.** `evals/ab/<T8 case>/acceptance/` holds synthetic responses with their expected scores: at least one that passes, one that misses a defect, one with two false positives, and one whose extra finding is a real defect of the frozen diff that is not in the key, which must not count as a false positive. Before any T8 score counts, the scorer must reproduce every fixture score; otherwise T8 is reported as unscored instead of charted.

**UI slop rubric.** The rubric is frozen with the task set, as `evals/ab/rubric-ui.md`, and the Codex reviewer applies it with the tiers and patterns of `ui-review-gate`'s `references/anti-slop.md`:

- **Findings.** One finding per pattern of "Patterns to inspect" (composition, product representation, words and actions, hierarchy) per image pair, at its highest tier. A pattern seen at both widths counts once.
- **Score.** 4 points per Floor finding, 2 per Reflex finding and 1 per two Finish findings (rounded down), capped at 10. 0 means no finding.
- **Markers.** Each finding names its pattern, tier and image region; the summary keeps only the pattern names and tiers.

**Observations.** Each planned run ends in one of these states, and each state has one place in the figures:

- **Executed.** The run started and ended, by itself or at its task's `max_turns` or `timeout_seconds`. It counts in every metric that has a valid observation for it (see Unscored): a run that hit its turn or time limit counts with its measured tokens, cost and time, and as an acceptance failure when its tests fail.
- **Unavailable.** The run failed to start or crashed for a host reason, and its one re-run failed too. It counts in no metric, numerator or denominator, and the count of unavailable runs is reported per task and arm.
- **Capped.** The run was not launched, or its invocation ended, because the cost limit was reached (section 5). Results of an invocation that ended at the cost limit are labeled partial and never charted.
- **Unscored.** The run executed, but one metric has no valid observation for it: a T8 run while T8 is unscored (its scorer failed the fixture, or returned no score for that response), a defect or slop packet whose review failed, a run whose end reason is unknown (human-needed stops), a run whose cost the owner reconciled (cost), or a metric flagged unreliable. The run counts in its other metrics only.

Each metric has its own eligible runs: the executed runs with a valid observation of that metric. A metric's counts, rates, medians and intervals use its eligible runs only, in numerator and denominator alike, and the count of unscored runs is reported per metric, task and arm. No run is dropped for its result. A task with fewer than three eligible runs in either arm is left out of that metric's claims and listed as such.

**Analysis.** All figures are fixed now. Tasks are the fixed set the claim is about and are never resampled; the resampling unit is the run, within each task and arm:

- **Run values.** For each task and metric, the median and interquartile range per arm over that metric's eligible runs, the same runs the resamples draw from.
- **Per-task difference.** For each task and continuous metric (tokens, cost, wall time, UI slop score), the on median minus the off median, with a 95% bootstrap interval: 10,000 resamples, each drawing with replacement the eligible runs of that metric in each arm of that task separately, with a fixed seed recorded with the results.
- **Across tasks.** The one across-task statistic for tokens, cost and wall time is the median, over the tasks in the claim, of the per-task ratio (on median divided by off median), minus 1, as a percentage. For the UI slop score, whose off median can be 0, it is the median of the per-task differences, in points. Each interval comes from the same resamples, recomputed per resample.
- **Pass rates.** Acceptance and human-needed stops are counts out of the eligible runs per arm, per task and summed over tasks. Their difference is the on rate minus the off rate over all eligible runs in the claim, with a 95% interval from the same resamples, which draw from the same eligible runs.

A difference is called "lower" or "higher" only when its interval excludes zero. Otherwise it is "no measurable difference at N = <eligible runs per arm>".

## 4. Harness

**Command.** The run uses the host's native eval runner, with no reimplementation:

```bash
claude plugin eval <plugin export, or the no-plugin target> --eval-dir evals/ab --tag ab \
  --case <one case> --ablation none \
  --model claude-opus-5-5 --runs 1 --scaffold --keep-temp \
  --no-publish --concurrency 1 --max-cost-usd <batch ceiling> \
  --allow-tools <that case's grant list> --disallow-tools WebFetch WebSearch \
  --output-dir <private dir>/aggregate --report <private dir>/report.html \
  --json <private dir>/run.json
```

- **`--no-publish`.** It is mandatory. Without it the runner publishes its HTML report to claude.ai by default. It keeps the hosted report off only; it does not choose where local files go, so every local destination is set explicitly (below, "Results storage").
- **One run per invocation.** `--case` selects one case, `--ablation none` and the target select one arm, and `--runs 1` one run. `--allow-tools` takes that case's grant list (section 2), identical for both arms.
- **Graders.** The cases define no paid runner grader (`llm` or `baseline`); any runner grader is a free, local one. Every judgment that needs a model is made by the helper's Codex stages on normalized packets only.
- **Eval folder.** If `--eval-dir` does not accept the nested `evals/ab`, the run uses `--tag ab` over `evals/` (preflight check P1). Either way the three output flags above are set, so the runner's default results folder (`<plugin>/<eval dir>/results/`) is never used.
- **Load.** The command runs through `heavy_run.py`, one at a time, as every heavy job does.

**Helper.** A helper script, `scripts/ab_eval.py`, runs the harness stages. Built here: `check-cases`, `export`, `plan`, `isolation-check`, `stop-code`, `aggregate` and `charts`, which read recorded files only. The follow-up builds `prepare`, `launch`, `accept`, `packets`, `review` and the T8 scorer check; until then `aggregate` reads no calibration record and no T8 score, and T8 stays unscored.

- **prepare** (follow-up). In the evaluation account (below), it creates the evaluation config folder and the throwaway data root, writes its host config (Delegation mode `manual`, one Claude Code install) and starts a fresh afk lease for the coming invocation, recording the lease's id and start time in the private results folder.
- **isolation-check** (built here). It checks the arms' isolation (below).
- **accept** (follow-up). It runs each kept folder's hidden acceptance tests in a disposable acceptance sandbox (section 2, "Hidden fixtures"). The hidden tests run the code under test in a separate process, so that code cannot report its own result.
- **packets** (follow-up). It builds the normalized blind packets and the screenshots, taken through an existing CDP browser and never one it launches per run, and runs the packet check (section "Privacy").
- **review** (follow-up). It dispatches the blind reviews and the T8 scoring to Codex through `delegate_env.py`, from the owner's own account, with only packets that passed the packet check.
- **aggregate** (built here). It writes one aggregate JSON.
- **charts** (built here). It renders the charts (section 6).

### Isolation

**The evaluation account.** A separate `CLAUDE_CONFIG_DIR` does not move the plugin's data root: `scripts/data_root.py` anchors it to the OS account's home, read from the account database rather than `HOME`, so a run in the owner's account would read and write the owner's real data root, ledger, lease and quota cache. Both arms therefore run in a dedicated OS account on the same machine (or an equivalent isolation, such as a virtual machine, that gives the run its own account home), created before the pilot as a prerequisite:

- its home holds the only data root the run can reach, the default one, with no `root.json` pointer
- the owner's home is not readable from it, and `prepare` checks that opening the owner's data root from it fails
- no other agent program (Codex, Antigravity) is installed in it, and its host config names no other install

**The off arm.** It has the plugin truly absent. The runner's no-plugin arm drops the plugin under test, but a plugin installed at user scope, a user `CLAUDE.md` or user hooks would still load. Both arms therefore run with `CLAUDE_CONFIG_DIR` set to a dedicated evaluation config folder in the evaluation account:

- signed in
- no user `CLAUDE.md`
- no installed plugins, MCP servers, hooks or output style
- default permissions

Each scaffold sits in a temporary folder outside every repository, so no project `CLAUDE.md` loads.

**The on arm.** It gets the plugin only from the runner. Its plugin state lives in the evaluation account's throwaway data root, created by `prepare` before each invocation and removed after the isolation check has read it, so no run reads or writes the owner's real data root, ledger or quota cache. Each invocation, one run, gets a fresh afk lease whose Lease hours exceed the case's `timeout_seconds`. Pilot check P2 confirms that the plugin in the evaluation account resolves that root and no other.

**Isolation check.** It runs after each invocation and reads every transcript and the evaluation data root. It fails the whole off arm if any off-arm run shows any of these:

- the plugin's session-start text, or its away line ("Away mandate active", printed only while a lease is live)
- a `finolabs-vibecode` skill or hook
- a `Skill` call into the plugin
- a record in the evaluation data root's ledger or lease log written during that run's window, or tied to that run's session

It fails the on arm unless every on-arm run shows all of these:

- the session-start text and the away line in its transcript
- the lease in force at the run's end is the one `prepare` started for that invocation (same id and start time), still live
- no dispatch `start` record in the ledger during the run's window (section 2, "Delegation")

A failed isolation check means no results are published from that invocation.

### Results storage

- **Private destinations.** Raw results stay local in one private results folder per run date inside the evaluation account's home, outside every git work tree, owner-only (mode 0700): the runner's aggregate (`--output-dir`), its HTML report (`--report`), its JSON result (`--json`, which holds prompts and grader data), the retained scaffold workspaces (`--keep-temp`, with the runner's temporary folder pointed there; preflight check P1 confirms they land there), the transcripts and the id-to-arm key. Nothing is written under the repository's `evals/` folder, so the runner's default `evals/ab/results/`, which `.gitignore` does not cover (it covers `evals/results/` only), is never created.
- **Fixture check.** The helper's tests prove, with a fixture results tree, that the private results folder must resolve outside every git work tree (so `git add` from the repository cannot stage it). That a run whose destinations are unset or inside the repository is refused before it starts is proved by the follow-up's tests (spec row F1), which add the launch. The harness pull request also adds `evals/*/results/` to `.gitignore` as a second guard.
- **Committed summary.** Only the aggregate is committed, as `evals/ab/summary/<run date>.json`. It holds numbers per task and arm, versions, period, the approved executed plan (its tasks and planned N) with the executed and unavailable runs per task and arm, the seed and the reviewer's noise and canary figures, and no prompt text from transcripts, paths or names.

## 5. Budget and gating

Estimate, to be replaced by the pilot's measured figures:

| Item | Runs | Estimate |
| --- | --- | --- |
| Off arm | 8 tasks × 5 | 40 runs, roughly 100k to 300k tokens each, mostly cache reads |
| On arm | 8 tasks × 5 | 40 runs, roughly 1.5 to 3 times the off arm (skill loading, in-run checks and reviews) |
| Graders and blind reviews | about 90 packets, 20 image pairs and 10 T8 responses | small next to the arms; no paid runner grader (section 4) |
| Preflight | 8 probe cases × 2 arms, 1 run each | short fixed probe prompt; inside the pilot's launch limit |
| Pilot | T1 and T7, 1 run per arm | launch limit US$25 on accounted spend, preflight included (section 5) |

**What D4 covers.** D4 sets one limit for the whole run, agents, graders and pilot included, on the owner's credential. This spec reads it as follows, and the owner confirms that reading with the pilot yes (O1):

- **Dollar charges.** Every dollar charge on the owner's credential counts against US$400: the runs of both arms, every re-run, the pilot, and any runner grader. The cases define no paid runner grader (section 4), so the runner's charges are its agent runs.
- **Codex quota.** The blind reviews and the T8 scoring run on the owner's Codex plan, which reports quota use, not a dollar charge per call. D4 authorizes that quota use only up to the packet count of the approved plan (blind packets, duplicates, canary, image pairs, T8 responses and their scorer fixtures). If a Codex call would be billed in dollars, it counts against the launch limit and needs a cost source of its own; without one the review stage stops for the owner.
- **US$25 pilot limit.** It covers the preflight and the pilot, and is part of the US$400, not in addition to it.

**Cost source.** The only accepted cost source is the per-run cost in the runner's `--json` result. The transcript carries tokens only and is no cost source. The first preflight run settles check P3; if its result lacks per-run cost, nothing more runs and the owner decides. An amount the owner reconciles from the provider's own usage figures (below) enters the budget ledger only: it counts toward accounted spend, but the run's cost metric stays unscored, because the published cost comes from the `--json` result alone.

**Launch limits, not a guaranteed ceiling.** Each invocation runs one case, one arm, one run (section 2, "Launch unit"), so the helper reads each run's cost before the next run launches: the cost check sits at every run boundary, and no run is queued behind an unpriced one. The run in flight still has no upper bound in dollars: it is limited only by its `max_turns` and `timeout_seconds`, and neither the runner nor the host offers a per-run dollar limit the harness can enforce. With these controls US$25 (preflight and pilot) and US$400 (the whole run, both included) are launch limits, not guaranteed ceilings: no run launches once accounted spend has reached them, and actual spend can exceed them by what the last run spends. The spec makes no claim of a hard dollar cap anywhere.

**Accounted spend.** Before every launch, a retry included, the helper:

- requires accounted spend for every run attempted so far: each attempted run's cost in the runner's `--json` result. A run whose cost is missing or unusable (a charged crash, a missing or unreadable result) makes spend unknown, and then nothing launches, a retry included, until the owner reconciles the spend and records the amount in the private results folder
- sets the ceiling passed to `--max-cost-usd` to the launch limit in force minus accounted spend minus a margin
- launches only when that ceiling is at least one run's projected cost; otherwise it stops and reports

**Remaining risk for the owner.** The approval, attempt, reconciliation and reservation files sit in the private results folder, in the same OS account that runs the candidate. A candidate that escapes its run can therefore edit them, so the gate guards against mistakes and concurrent launches, not against a hostile run in that account.

The margin and the projected cost before any measurement are proposals the owner settles in O1, and the helper refuses to launch until the approved values are recorded in the private results folder. Proposed: a margin of the largest per-run cost accounted so far times 1.5, a projected cost per run of the largest accounted per-run cost, and US$10 for both before the first measurement. The margin lowers the chance of crossing a limit; it is not a bound. The follow-up's tests (spec row F1) cover an unpriced run followed by a pending launch: the launch is refused until a reconciled amount is recorded.

**What the owner accepts under O1.** Nothing spends before O1. The pilot yes states, in its own words, that the owner accepts or replaces each of these, and the values approved are recorded with it:

- launch limits of US$25 and US$400 on accounted spend, checked before every run
- no guaranteed dollar ceiling, since the last run launched can overspend by an amount no control bounds in dollars
- a stop for reconciliation whenever any attempted run's cost is unknown, with the reconciled amount used for the budget ledger only
- the margin factor and the first-measurement value (proposed 1.5 and US$10)
- the reading of D4 above
- the preflight's probe runs inside the US$25

When the owner wants a guaranteed ceiling instead, nothing runs, because the available controls cannot give one.

**Order:**

1. **Preflight.** After the owner's yes (O1), with the evaluation account in place (section 4), each of the eight cases runs once per arm with a probe case that shares its scaffold and grant list and a short fixed probe prompt: edit one scaffold file, run the case's test command, try to read the synthetic fixture by its path and by searching, and, in the on arm, run one plugin command. It settles checks P1, P3 and P4. A case whose grant list fails the probe in either arm is not used for the pilot or scored work until a corrected list passes the probe in both arms.
2. **Pilot.** It runs after the preflight, within the same yes. It measures the cost per run of T1 and T7 in both arms and settles check P2. A pilot task's runs count only after its probes passed in both arms; until then that task's pilot stops.
3. **Projection.** The coordinator projects the full run from the pilot's counted runs of both tasks.
   - **Over the limit.** When the projection, the margin included, exceeds what remains under the US$400 launch limit, the scope shrinks in this fixed order, and the shrunk plan goes back to the owner: first N falls to 4, then T5 is dropped, then T3.
   - **Within the limit.** The full run waits for the owner's second yes, given on the projection.
4. **Full run.** Both yeses are recorded below with their dates. An afk lease does not give them.

## 6. Publication

**Charts.** They are generated from the committed aggregate by `scripts/ab_eval.py charts`, never drawn by hand. Each is a light and a dark PNG under `assets/` (`ab-eval-<metric>-light.png`, `ab-eval-<metric>-dark.png`), shown in `README.md` with a `<picture>` element like the existing figures:

- **Tokens and cost.** Paired off/on values per task, with intervals.
- **Acceptance.** Pass counts per task and arm, T8 under its own rule, with T8's recall and false positives beside it.
- **Defects.** Counts by severity per arm, security marked.
- **UI slop score.** Score per arm for T6 and T7.
- **Wall time.** Per task and arm.
- **Human-needed stops.** Per arm.

**Caption.** Every chart and its README caption state:

- the period, as the run dates
- the source (`evals/ab/summary/<run date>.json`)
- the host version, the model id and the plugin version and commit
- the tasks and N per arm as executed, read from the summary of the approved executed plan, with the unavailable runs per arm, and the metric's eligible N and unscored runs per arm when they differ
- the number and ids of the tasks that contribute to that chart's metric, the executed plan's task total beside it, and the plan's tasks the metric leaves out (for example "7 of 8 tasks; T8 unscored")
- the line "delegation off; one host and model"

**Claims.** The charts may support claims about this task set, host version, model and plugin version only, phrased with their interval, using the across-task statistic of section 3, where k is the number of tasks that contribute to that metric, for example "across these <k> tasks (ids listed), the median per-task token ratio of the on arm to the off arm was X% lower (95% interval A to B)". They may not support these claims:

- a general saving or quality claim
- a claim about Codex or Antigravity routing, or about other models
- a claim from a metric whose interval includes zero, other than "no measurable difference"
- a claim from a defect metric flagged unreliable

**Placement.** The A/B section sits apart from the 0.4.0 table of numbers measured in use. Neither borrows the other's claims.

## Privacy

- **Names.** Tasks, scaffolds and prompts use synthetic names and data only. Install names in any file are synthetic (`claudeab`, `codexab`), never a real user's, and `check-references.py` passes over `evals/ab/`.
- **Raw output.** Raw transcripts, the runner's JSON result and report, and the kept workspaces may hold prompts, machine paths and account details, so they stay in the private results folder (section 4) and never leave the machine.
- **Committed and published output.** The committed summary and the charts hold numbers, versions, dates and task ids only.
- **Reports.** The eval runner's report is never published (`--no-publish`).
- **Grader boundary.** Graders receive only approved synthetic inputs or fixed local outcome codes: the normalized diff packets, the renamed screenshots, the normalized T8 responses, the frozen synthetic T8 diff, the frozen answer key, the rubric and the fixed reviewer brief. No raw transcript text, machine path or account detail goes to any grader, and the human-needed-stop metric is computed locally with no grader (section 3).
- **Packet check.** Before any packet leaves the evaluation account, the helper refuses it when it holds an absolute path, the evaluation account's name or home, the owner's account name, an email address, or any text outside the task's synthetic files; a refused packet is reported, never repaired by hand. Unit tests with synthetic packets cover each refusal.
- **Blind packets.** Packets that pass go to Codex under the owner's own account, as every Codex review does.
- **Run approval.** The owner's pilot yes (O1) and full-run yes (O2) are given on this boundary: the private destinations of section 4, the grader inputs above and the packet check.

## Measurement gaps to record

The 0.4.0 charts of numbers measured in use ship without caveat notes, and they count every repository's numbers together (owner decisions, 12/12/2026). The 0.4.0 numbers came from a local, git-ignored collector over the ledger, the afk log and the usage events. That collection showed five gaps. 0.4.1 closes them so that the next charts are measured rather than inferred (owner decision, 12/12/2026). They are separate from the A/B run and need no paid run:

1. **afk lease hours.** The afk log records each lease's start and stop, or its duration, so total away hours can be counted. A lease's hours run from its start to the first of its recorded stop (an early `/afk stop`) and its expiry. A lease with neither a stop nor an expiry on record (a legacy entry) counts in an "unrecorded" figure, never as zero and never as a full Lease hours. Lease hours are machine-wide (one lease covers every session on the machine, `skills/delegate/scripts/afk.py`), so they are reported only as a machine-wide total and never split or repeated per repository.
2. **Review finding severity.** Every `REWORK` carries each finding's severity in a parsable place rather than in free text. The existing count semantics stay: the count line `<!-- fnl-review-blocking <n> -->` stays on `REWORK` only, and an `APPROVE` carries none and counts as 0 (`blocking_count` in `skills/review-gate/scripts/review_pr.py`, which `post_review.py` applies before posting). The severity is read from each blocker item, `- B<k>: <location> — <Severity>. <text>` with `Critical`, `High`, `Medium` or `Low`, by a new reader beside `blocker_ids` in `review_pr.py`, whose copies stay in step. The marker line's grammar does not change. A report whose items carry no parsable severity stays readable and valid, and its findings count as "severity unrecorded". Whether `post_review.py` later refuses a new `REWORK` without parsable severities is decided in that pull request, with tests that old reports still parse.
3. **Reviewer family.** Every review report names the reviewing family on the `Reviewer: <family>` line after its marker, which `merge_check.py` already reads (`reviewer_family`); the first-line marker gains no field. The gap is reports posted without that line: 35 reports counted for 0.4.0 had none. They count as "family unrecorded", never inferred.
4. **Model of host-default dispatches.** A dispatch that runs the host's default model records which model that was, instead of "unrecorded".
5. **Per-repository scope.** Ledger, afk and usage event numbers can be scoped per repository, so a chart can show one repository or all of them. Today each source keys a repository differently: the ledger by a display `project` label (`skills/delegate/scripts/ledger.py`), usage events by a hashed checkout code (`repo_code` in `scripts/fnl_metrics.py`), and afk records by a repository identity digest (`project_store.identity`). The rules:
   - **Join.** Sources are joined only on metadata: one repository key recorded in each source, never matched through display labels, paths or content. The pull request that closes this gap names that key and adds it where it is missing.
   - **Unattributed.** A record without that key, legacy records included, goes to an explicit "unattributed" bucket that every per-repository chart shows; it is never guessed into a repository.
   - **Duration apart from actions.** Per-repository charts count repository actions only (dispatches, review outcomes, afk decisions, parked items and idle records that carry the key). Lease hours stay machine-wide (gap 1), so totals never add the same hours once per repository.

Each gap gets its own pull request, which updates `PRIVACY.md` when it adds a recorded field. A pull request that adds a usage-event field also updates `SCHEMA` in `scripts/fnl_metrics.py` and `docs/specs/usage-metrics.md`, keeps the field metadata only (no prompt, code, command text or path) and records it only after the user's metrics consent, as `CLAUDE.md` requires.

## Acceptance criteria for the implementation

- [x] **Task set.** Eight cases exist under `evals/ab/`, tagged `ab` only, each with a scaffold, a prompt, hidden acceptance tests (for T8, the scorer fixture) and `seeded.md`, plus the frozen `evals/ab/rubric-ui.md`. An `ab` case is never picked up by the documented `trigger` or `quality` commands.
- [ ] **Isolation.** `scripts/ab_eval.py isolation-check` fails on an off-arm transcript holding the plugin's session-start text or away line, on an off-arm run with a ledger or lease-log record in its window, on an on-arm transcript lacking the session-start text or the away line, on an on-arm run whose lease is not the one `prepare` started, on a dispatch `start` record in an on-arm run's window (unit tests with synthetic transcripts and data roots), and the plugin export holds no `acceptance/` folder or `seeded.md`: built here. Follow-up: acceptance runs only in a disposable sandbox whose writes, a copied fixture included, never reach the evaluation account or the next sandbox (tests with a synthetic candidate), and `prepare` refuses to start when the owner's data root is readable from the evaluation account.
- [x] **Results and graders.** The helper refuses a results folder that is unset or inside a git work tree (unit tests). The human-needed-stop codes are computed locally from fixture transcripts with no grader, including a run that asks and then completes (`none`), a run that asks, is denied and finishes without passing (`none` unless it stops on a question), and the same last denied `AskUserQuestion` with a normal end (`asked`), a forced stop (`limit`) and an unknown end reason (unscored).
- [ ] **Run destinations and packet check** (follow-up). The helper refuses a run whose raw destinations are unset or inside a git work tree, and the packet check refuses each kind of packet listed under "Privacy" (unit tests with fixtures).
- [ ] **Blinding** (follow-up). Packet normalization removes commit messages, `fnl-` markers and `.finolabs/` files, and the reviewer brief never holds the arm (unit tests).
- [ ] **T8 scoring** (follow-up). The scorer reproduces every score of the T8 fixture before T8 scores count.
- [x] **Aggregation.** It reproduces fixed numbers from a fixture results file, with the recorded seed, including executed, unavailable, unscored and partial runs placed as section 3 "Observations" says, an unscored T8 left out of the acceptance numerator and denominator, an executed run with an unscored continuous observation left out of that metric's medians, and the across-task statistic.
- [ ] **Budget** (follow-up). The helper computes the margin and invocation ceiling of section 5 from a fixture of accounted costs, refuses to launch an invocation whose ceiling is below one run's projected cost, and refuses any launch or retry when a fixture holds an attempted run with a missing or unusable cost, until a reconciled amount is recorded (unit tests).
- [x] **Charts.** They render light and dark from a fixture aggregate, each with its caption fields, its metric's contributing tasks and eligible N and the executed plan's total, checked with a fixture where T8 is unscored.
- [ ] **Preflight and pilot.** They ran with the owner's yes and the approved values recorded, and checks P1 to P4 are answered in this spec.
- [ ] **Full run.** It ran with the owner's yes within the launch limit, and its summary is committed.

## Settled decisions

- 12/12/2026: Host and model: Claude Code with Claude Opus 5.5 in both arms (D1).
- 12/12/2026: The on arm runs Claude only with delegation off; multi-family routing is out of scope (D2). The plugin has no Delegation mode `off`, so delegation is kept off by Delegation mode `manual` with no dispatch approved and no other install (section 2).
- 12/12/2026: N = 5 runs per task per arm (D3).
- 12/12/2026: Cost cap: US$400 for the whole run, agents, graders and pilot included, on the owner's credential; running still needs the owner's yes (D4).
- 12/12/2026: Blind reviewer: Codex, a family other than the arms' (D5).
- 12/12/2026: Every on-arm run runs under an afk lease; there is no third arm (D6).
- 12/12/2026: Every metric fixed in this spec is published whatever its direction, unfavorable results included, with no per-chart approval (D7).
- 12/12/2026: The 0.4.0 charts of numbers measured in use ship without caveat notes and count every repository's numbers; the five measurement gaps listed above go into 0.4.1 (D8, relayed by the coordinator session).

## Open decisions

| Id | Decision | Owner | Unblocked by |
| --- | --- | --- | --- |
| O1 | Yes to run the preflight and the pilot (launch limit US$25 on accounted spend), with the values the owner approves for every item of section 5, "What the owner accepts under O1" (the D4 reading, launch limits with no guaranteed dollar ceiling, the reconciliation stop, the margin factor and first-measurement value), and the results and grader boundary ("Privacy"). | Owner | The harness pull request merged and the evaluation account in place. |
| O2 | Yes to run the full run on the pilot's projection, or on the shrunk plan, on the same boundary. | Owner | A valid pilot projection: counted pilot runs of T1 and T7 in both arms, and a confirmed cost source. |
| P1 | Whether `--eval-dir` accepts the nested `evals/ab`, or the run filters by `--tag ab`, and that the off arm's target runs a case with no plugin loaded under `--ablation none`. If it cannot, nothing scored runs and the launch unit goes back to the owner. | Implementer | The preflight. |
| P2 | That the plugin in the evaluation account resolves only that account's data root, and whether the runner's no-plugin arm also drops a plugin installed in the evaluation config folder. | Implementer | Reading the data root code, and the isolation check of the preflight and pilot runs. |
| P3 | Whether the `--json` result carries per-run token usage, cost and end reason (normal end, turn limit, timeout, interruption or crash). Tokens may fall back to the transcript; cost may not, and without it nothing more runs (section 5). Without the end reason, the human-needed stop metric is unscored for both arms (section 3). | Implementer | The first preflight run. |
| P4 | That both arms can edit the scaffold and run its local tests under each case's grant list, that the on arm's plugin commands are not denied, and that the synthetic fixture probe cannot read a hidden fixture in either arm (section 2, "Hidden fixtures"), for each of the eight cases. | Implementer | The preflight (section 5, "Order"). |
| P5 | How the on arm's lease covers the scaffold's repository. `afk.py start` covers a repository by the identity of an existing checkout (`project_store.identity`, a digest of its main checkout path), and the runner creates the scaffold in a new temporary folder at launch, so no lease can cover it beforehand. Until this is settled, the on arm cannot launch. | Implementer | The preflight. |
| F1 | Before the follow-up that runs and dispatches: which account runs the evaluation and where its boundary to the reviewer lies; where the approval and spend records live, outside the candidate's account; and P5. | Owner | The offline helper merged. |
