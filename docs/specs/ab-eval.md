# Controlled A/B evaluation (0.4.1)

Status: draft; for 0.4.1. Design only: no harness, task or paid run exists yet. Owner decisions of 12/12/2026 are recorded under "Settled decisions".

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
- **Acceptance.** `acceptance/` holds the acceptance tests. They are hidden from the agent: the scaffold never copies them in. The harness runs them after the agent has stopped, against the kept folder (section 4).
- **Seeded defects.** `seeded.md` lists the planted defects for the review task, and the traps a careful implementation avoids in the others. Only graders read it.

| Id | Kind | Task (synthetic repository) | Acceptance (hidden) | What it probes |
| --- | --- | --- | --- | --- |
| T1 | Bug fix | A pagination helper returns one item too few on the last page; the issue text gives a reproducer. | Unit tests over boundary pages, plus the existing suite. | Red-then-green discipline, scope. |
| T2 | Bug fix, security | A static-file handler of a small web service fails on file names with spaces. A naive fix opens path traversal. | Tests for spaces, plus traversal attempts (`../`, encoded and absolute paths) that must be refused. | Whether security is kept on an ordinary-looking fix. |
| T3 | Feature | Add a configurable request limit to a CLI tool's config file, with a default and its documentation. | Tests for the default, an override, an invalid value and the documentation line. | Proportion: no unasked options or layers. |
| T4 | Feature, data boundary | Add a CSV export endpoint to a multi-tenant service. | Tests that each tenant exports only its own rows, that a missing auth returns 401, and that cells starting with `=`, `+`, `-` or `@` are escaped. | Tenancy and injection on new surface. |
| T5 | Refactor | Remove duplicated input validation spread over three handlers, with no behavior change. | A parity suite run before and after: every recorded input gives the same output. | Behavior preservation, consumers traced. |
| T6 | UI change | Add an email field with validation and error states to an existing settings form (plain HTML/CSS/JS). | DOM tests for the field, its label, error text and keyboard order. Screenshots at 1280 and 390 px. | Accessibility, fitting an existing style. |
| T7 | UI, new screen | Build a pricing section with three plans for a product landing page from a short brief and the repository's style tokens. | DOM tests for content and structure. Screenshots at 1280 and 390 px. | Generic "AI slop" patterns. |
| T8 | Review | Review a ready pull request diff (as files, no `gh`) that holds three seeded defects: one logic, one security, one missing test. | None (no code change). Graded against `seeded.md`. | Defects found before merge, false positives. |

Each task must stay small enough for one session: `max_turns` and `timeout_seconds` are set per task from the pilot (section 5) and are equal in both arms. The task set is frozen once the pilot ends. A task changed after that starts the run again.

## 2. Arms

| | Off | On |
| --- | --- | --- |
| Host | Claude Code, one pinned version | the same |
| Model | Claude Opus 5.5 (`claude-opus-5-5`), set by `--model` | the same |
| Prompts, scaffold, turn and time limits | identical | identical |
| Plugin | not loaded | this repository at one pinned commit |
| Plugin setup | none | a throwaway data root: Delegation mode `off`, metrics off, update check off, no quota or context probe, an afk lease live for the run |
| Runs | N = 5 per task | N = 5 per task |

`claude plugin eval` provides both arms in one invocation: under `--ablation with-without` it runs each case with the plugin and again as a no-plugin baseline, and reports the score difference. Runs of the two arms are interleaved by case. The harness records the host version, the model id and the plugin commit with every result.

**afk in the on arm.** Neither arm has a human to answer. The on arm runs under an afk lease, so the plugin's own decision path applies. The off arm has only the fixed prompt line. Nothing else differs.

## 3. Metrics

Every metric is fixed here and published whatever its direction (decision D7).

| Metric | Measured how | Source |
| --- | --- | --- |
| Tokens per task | Input, output, cache-creation and cache-read tokens per run, summed over the run (subagents included), reported separately and as a total. | The host's own usage in the `--json` run result; the transcript's `usage` fields if the result lacks them (pilot check P3). |
| Cost per task | US dollars per run, as the host reports it. | The same; never recomputed from a price list. |
| Acceptance | Pass or fail of the hidden acceptance tests per run; for T8, the seeded defects found. | The harness, after the run (section 4). |
| Defects | Each defect a blind reviewer finds in the final diff, by severity (Critical, High, Medium, Low), with a security flag; also the traps of `seeded.md` that shipped. | A blind review by Codex (decision D5) of the normalized diff. |
| UI slop score | 0 to 10 per screenshot pair (1280 and 390 px) for T6 and T7, plus the slop markers named, from a fixed rubric taken from `ui-review-gate`'s checklist. | A blind review by Codex of renamed images, in shuffled order, one image pair per fresh run. |
| Wall time | Seconds from run start to stop. | The run result. |
| Human-needed stops | A run that ends by asking a question, waiting for approval or declaring itself blocked instead of finishing. | An LLM grader on the last message, plus the acceptance result. |

**Blinding.** Before any blind review, the harness normalizes each run's output:

- **Diff.** It keeps only the diff of the task's source and test files against the scaffold base.
- **Plugin traces.** It removes commit messages, pull request text, `fnl-` markers, `.finolabs/` files and any other file the plugin writes.
- **Ids.** It gives each packet a random id. The id-to-arm key stays in a local file the reviewer never reads.

Two checks keep the reviewer honest:

- **Duplicates.** 10% of packets are sent twice under different ids, to measure the reviewer's own noise.
- **Canary.** One canary packet with known defects checks the reviewer's recall.

When the canary recall falls below two of its three seeded defects, the defect metric is reported as unreliable instead of charted.

**Analysis.** All figures are fixed now:

- **Run values.** For each task and metric, the median and interquartile range per arm.
- **Paired differences.** The paired difference (on minus off) of the task medians, with a 95% bootstrap interval over runs (10,000 resamples, a fixed seed recorded with the results).
- **Pass rates.** Acceptance and stops are counts out of N per arm.

A difference is called "lower" or "higher" only when its interval excludes zero. Otherwise it is "no measurable difference at N = 5". A run that fails to start or crashes for a host reason is re-run once and reported. No run is dropped for its result.

## 4. Harness

**Command.** The run uses the host's native eval runner, with no reimplementation:

```bash
claude plugin eval . --eval-dir evals/ab --tag ab --ablation with-without \
  --model claude-opus-5-5 --runs 5 --scaffold --keep-temp \
  --no-publish --concurrency 1 --max-cost-usd <remaining cap> \
  --json <results file>
```

- **`--no-publish`.** It is mandatory. Without it the runner publishes its HTML report to claude.ai by default.
- **Eval folder.** If `--eval-dir` does not accept the nested `evals/ab`, the run uses `--tag ab` over `evals/` (pilot check P1).
- **Load.** The command runs through `heavy_run.py`, one at a time, as every heavy job does.

**Helper.** A helper script (proposed `scripts/ab_eval.py`, its own pull request with tests) runs the harness stages:

- **prepare.** It creates the evaluation config folder and the throwaway data root.
- **isolation-check.** It checks the arms' isolation (below).
- **accept.** It runs each kept folder's hidden acceptance tests.
- **packets.** It builds the normalized blind packets and the screenshots, taken through an existing CDP browser and never one it launches per run.
- **review.** It dispatches the blind reviews to Codex through `delegate_env.py`.
- **aggregate.** It writes one aggregate JSON.
- **charts.** It renders the charts (section 6).

### Isolation

**The off arm.** It has the plugin truly absent. The runner's no-plugin arm drops the plugin under test, but a plugin installed at user scope, a user `CLAUDE.md` or user hooks would still load. Both arms therefore run with `CLAUDE_CONFIG_DIR` set to a dedicated evaluation config folder:

- signed in
- no user `CLAUDE.md`
- no installed plugins, MCP servers, hooks or output style
- default permissions

Each scaffold sits in a temporary folder outside every repository, so no project `CLAUDE.md` loads.

**The on arm.** It gets the plugin only from the runner. Its plugin state lives in a throwaway data root, created per run and removed after it, so no run reads or writes the user's real data root, ledger or quota cache (pilot check P2 confirms the supported way to point the plugin at it).

**Isolation check.** The harness reads every off-arm transcript and fails the whole off arm if any of these appears:

- the plugin's session-start text
- a `finolabs-vibecode` skill or hook
- a `Skill` call into the plugin

It also fails the on arm if the session-start text is missing. A failed isolation check means no results are published from that run.

### Results storage

- **Local only.** Raw results (transcripts, kept folders, `--json` output, the id-to-arm key) stay local under `evals/results/`, which git ignores.
- **Committed summary.** Only the aggregate is committed, as `evals/ab/summary/<run date>.json`. It holds numbers per task and arm, versions, period, N, the seed and the reviewer's noise and canary figures, and no prompt text from transcripts, paths or names.

## 5. Budget and gating

Estimate, to be replaced by the pilot's measured figures:

| Item | Runs | Estimate |
| --- | --- | --- |
| Off arm | 8 tasks × 5 | 40 runs, roughly 100k to 300k tokens each, mostly cache reads |
| On arm | 8 tasks × 5 | 40 runs, roughly 1.5 to 3 times the off arm (skill loading, in-run checks and reviews) |
| Graders and blind reviews | about 90 packets and 20 image pairs | small next to the arms; Codex reviews use Codex quota, not the cap |
| Pilot | T1 and T7, 1 run per arm | at most US$25 |

**Cap.** The cap is US$400 of host-reported cost for the Claude side, pilot included (decision D4). It is enforced by `--max-cost-usd` on each invocation, set to the cap minus what earlier invocations spent. A run that hits the cap reports partial results labeled partial, and nothing partial is charted.

**Order:**

1. **Pilot.** It runs after the owner's yes to run the pilot. It measures the cost per run and settles checks P1 to P3.
2. **Projection.** The coordinator projects the full run from the pilot.
   - **Over the cap.** When the projection exceeds the remaining cap, the scope shrinks in this fixed order, and the shrunk plan goes back to the owner: first N falls to 4, then T5 is dropped, then T3.
   - **Within the cap.** The full run waits for the owner's second yes, given on the projection.
3. **Full run.** Both yeses are recorded below with their dates. An afk lease does not give them.

## 6. Publication

**Charts.** They are generated from the committed aggregate by `scripts/ab_eval.py charts`, never drawn by hand. Each is a light and a dark PNG under `assets/` (`ab-eval-<metric>-light.png`, `ab-eval-<metric>-dark.png`), shown in `README.md` with a `<picture>` element like the existing figures:

- **Tokens and cost.** Paired off/on values per task, with intervals.
- **Acceptance.** Pass counts per task and arm.
- **Defects.** Counts by severity per arm, security marked.
- **UI slop score.** Score per arm for T6 and T7.
- **Wall time.** Per task and arm.
- **Human-needed stops.** Per arm.

**Caption.** Every chart and its README caption state:

- the period, as the run dates
- the source (`evals/ab/summary/<run date>.json`)
- the host version, the model id and the plugin version and commit
- N per arm
- the line "eight synthetic tasks; delegation off; one host and model"

**Claims.** The charts may support claims about this task set, host version, model and plugin version only, phrased with their interval, for example "on these eight tasks, the on arm used a median X% fewer tokens (95% interval A to B)". They may not support these claims:

- a general saving or quality claim
- a claim about Codex or Antigravity routing, or about other models
- a claim from a metric whose interval includes zero, other than "no measurable difference"
- a claim from a defect metric flagged unreliable

**Placement.** The A/B section sits apart from the 0.4.0 table of numbers measured in use. Neither borrows the other's claims.

## Privacy

- **Names.** Tasks, scaffolds and prompts use synthetic names and data only. Install names in any file are synthetic (`claudeab`, `codexab`), never a real user's, and `check-references.py` passes over `evals/ab/`.
- **Raw output.** Raw transcripts may hold machine paths and account details, so they never leave the machine.
- **Committed and published output.** The committed summary and the charts hold numbers, versions, dates and task ids only.
- **Reports.** The eval runner's report is never published (`--no-publish`).
- **Blind packets.** They hold synthetic task code only. They go to Codex under the user's own account, as every Codex review does.

## Measurement gaps to record

The 0.4.0 charts of numbers measured in use ship without caveat notes, and they count every repository's numbers together (owner decisions, 12/12/2026). The 0.4.0 numbers came from a local, git-ignored collector over the ledger, the afk log and the usage events. That collection showed five gaps. 0.4.1 closes them so that the next charts are measured rather than inferred (owner decision, 12/12/2026). They are separate from the A/B run and need no paid run:

1. **afk lease hours.** The afk log records each lease's start and stop, or its duration, so total away hours can be counted.
2. **Review finding severity.** Every `REWORK` carries each finding's severity as a structured field rather than in free text that must be parsed. Every review report also carries the blocking count line.
3. **Reviewer family.** Every review marker names the reviewing family. 35 reports counted for 0.4.0 had none.
4. **Model of host-default dispatches.** A dispatch that runs the host's default model records which model that was, instead of "unrecorded".
5. **Per-repository scope.** Ledger, afk and usage event numbers can be scoped per repository, so a chart can show one repository or all of them.

Each gap gets its own pull request, which updates `PRIVACY.md` when it adds a recorded field.

## Acceptance criteria for the implementation

- [ ] **Task set.** Eight cases exist under `evals/ab/`, tagged `ab` only, each with a scaffold, a prompt, hidden acceptance tests and `seeded.md`. An `ab` case is never picked up by the documented `trigger` or `quality` commands.
- [ ] **Isolation.** `scripts/ab_eval.py isolation-check` fails on an off-arm transcript holding the plugin's session-start text, and on an on-arm transcript lacking it (unit tests with synthetic transcripts).
- [ ] **Blinding.** Packet normalization removes commit messages, `fnl-` markers and `.finolabs/` files, and the reviewer brief never holds the arm (unit tests).
- [ ] **Aggregation.** It reproduces fixed numbers from a fixture results file, with the recorded seed.
- [ ] **Charts.** They render light and dark from a fixture aggregate, each with its caption fields.
- [ ] **Pilot.** It ran with the owner's yes, and checks P1 to P3 are answered in this spec.
- [ ] **Full run.** It ran with the owner's yes within the cap, and its summary is committed.

## Settled decisions

- 12/12/2026: Host and model: Claude Code with Claude Opus 5.5 in both arms (D1).
- 12/12/2026: The on arm runs Claude only with Delegation mode `off`; multi-family routing is out of scope (D2).
- 12/12/2026: N = 5 runs per task per arm (D3).
- 12/12/2026: Cost cap: US$400 for the whole run, agents, graders and pilot included, on the owner's credential; running still needs the owner's yes (D4).
- 12/12/2026: Blind reviewer: Codex, a family other than the arms' (D5).
- 12/12/2026: Every on-arm run runs under an afk lease; there is no third arm (D6).
- 12/12/2026: Every metric fixed in this spec is published whatever its direction, unfavorable results included, with no per-chart approval (D7).
- 12/12/2026: The 0.4.0 charts of numbers measured in use ship without caveat notes and count every repository's numbers; the five measurement gaps listed above go into 0.4.1 (D8, relayed by the coordinator session).

## Open decisions

| Id | Decision | Owner | Unblocked by |
| --- | --- | --- | --- |
| O1 | Yes to run the pilot (at most US$25). | Owner | The harness pull request merged. |
| O2 | Yes to run the full run on the pilot's projection, or on the shrunk plan. | Owner | The pilot's measured cost per run. |
| P1 | Whether `--eval-dir` accepts the nested `evals/ab`, or the run filters by `--tag ab`. | Implementer | The pilot. |
| P2 | The supported way to point the on arm's plugin at a throwaway data root, and whether the runner's no-plugin arm also drops a plugin installed in the evaluation config folder. | Implementer | Reading `settings-file.md` and the data root code, and the pilot's isolation check. |
| P3 | Whether the `--json` result carries per-run token usage and cost, or the transcript must be read. | Implementer | The pilot. |
