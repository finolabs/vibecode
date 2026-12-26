# Fewer names: `advisor goal`, `verify`, and the unused skills and old names leave

Status: accepted; owner decisions 05/12/2026 and 09/12/2026 in part B; for 0.4.0.

## Goal and acceptance
- [ ] AC1 `/advisor goal` (and a plain question such as "are we still on track for the goal?") runs the course check the navigator agent ran: `nav_state.py collect`, a screened judge payload, `check-report`, and the same report schema.
- [ ] AC2 No `agents/navigator.md` ships; the three manifests, `agents/openai.yaml` and `check-references.py` list two agents (`reviewer`, `security-reviewer`).
- [ ] AC3 The assignment matrix has no `navigator` role. A matrix line that still names `navigator` is read as `advisor` and reported once as retired; the matrix stays valid.
- [ ] AC4 The skill `checks` is renamed `verify` (folder, `name`, every reference); `/setup checks` becomes `/setup verify`. No `checks` skill or alias ships.
- [ ] AC5 Stored data keeps its names: `.finolabs/vibecode/checks.json`, `state/checks-approved`, `state/checks-receipts` and the other `checks-*` state folders, and receipts written before the upgrade still count.
- [ ] AC6 No `restore-point`, `pause`, `ask`, `brb`, `gtg` or `session-hygiene` skill ships; `check-references.py` and `tests/test_manifests.py` refuse each removed name, as they refuse the `fnl-` names.
- [ ] AC7 `heavy_run.py` behaves as before: `pause.py` and the pause state it reads stay.
- [ ] AC8 `README.md` and `help` list skills in two groups: the ones a user types and the ones agents use on their own.
- [ ] AC9 An upgrade note in `upgrades.json` for each removed or renamed name gives its replacement or says it has none; `/setup doctor` lists old names it finds in instruction files.
- [ ] AC10 Every surface in the "Docs that describe the product" list that these changes touch is updated in the same pull request.
- [ ] AC11 `coding-router` lists the over signals of part I and, on one of them, sends the host to `/advisor goal` with the proportion question before more work; the advisor's answer is `continue`, `narrow` or `stop`, and the user (or afk "Decide" under a lease) chooses.
- [ ] AC12 The goal report names `proportion` (work, diff, tests or follow-ups larger than the goal and its criteria need) as a sixth drift kind in its explanation, and renders `continue`, `narrow` or `stop` as its recommended option with the cost; the report schema and `check-report` are unchanged.
- [ ] AC13 `review_route.py` adds one advisory line naming the `/advisor goal` proportion check to its two routing refusals: the round cap (`round cap: <n>/<limit>`) and the per-kind stop of the review rounds rule (pull request 530). Output, routing, exit status and the owner's continuation are otherwise unchanged, and `merge_check.py`'s `stop due:` line does not change.
- [ ] AC14 `coding-router` states the coordinator action matrix of part I.7: what the host does without asking, what it proposes and then waits on, and what it leaves to a runner, a script or nobody, each row with its enforcer; a row the measured data does not support says so.
- [ ] AC15 `delegate_env.py`, after it has appended the `ended` line for a child it started under a dispatch id, starts `event_drain.py` once in shadow mode, detached, with no stream inherited and without waiting for it. The script reads only local evidence (part I.8) and appends one line (time, run id, the bound head or `unknown`, one of `record`, `route` or `escalate`, and a fixed reason word; a second call for the same run id appends nothing) to a file in the data root's private state. It holds no command text, output or content, never records a ledger outcome, never wakes, blocks or answers for the host, makes no network call, and changes neither the wrapper's exit status, output nor timing.

## A. Why

The plugin ships 26 skills and 3 agents, listed side by side. Users mix up the ones that sound alike (`advisor`, the `navigator` agent, `afk` "Decide"), forget what others do, and see names that no one uses. `checks` reads as "run the tests", while the skill is the proof step before anyone says work is done: choosing the test level, running it, reading the output and accepting delegated runs.

Use on one machine (Claude Code transcripts in the default and one extra config folder, November to 05/12/2026: sessions that invoked the skill through the Skill tool or a typed command, or called the agent; one user, so a signal, not a census):

| Name | Sessions | Last |
| --- | --- | --- |
| `reviewer` agent | 68 | 05/12/2026 |
| `security-reviewer` agent | 63 | 05/12/2026 |
| `afk` | 26 | 05/12/2026 |
| `advisor`, `versioning` | 18 each | 05/12/2026 |
| `commit-messages` | 13 | 05/12/2026 |
| `navigator` agent | 4 | 28/11/2026 |
| `plugin-packaging`, `open-source-review`, `ask` | 4 each | 05/12/2026 |
| `session-hygiene` | 4 | 26/11/2026 |
| `shape` | 1 | 05/12/2026 |
| `restore-point`, `pause`, `brb`, `gtg` | 0 | never |

The navigator and the advisor are the same act (another model reads the situation, read-only, and reports; the user decides) with a different question: "what should we do?" against "are we drifting from the goal?". The assignment matrix already routes them alike: `run_choice.py` sets `MATRIX["navigator"] = MATRIX["advisor"]`. An agent file also runs only on Claude Code, while the `navigator` role points at any family. "Decide" is not something a user invokes: it runs inside a live afk lease.

## B. Settled decisions (owner, 05/12/2026)

| # | Question | Decision | Not taken |
| --- | --- | --- | --- |
| 1 | Keep the navigator as its own name? | No: fold it into `advisor` as a mode | Keep the agent; make it a separate skill |
| 2 | Name of the mode | `goal` (`/advisor goal`); a plain question about staying on track also selects it | `course`, `drift`, `on-track`, `goals` |
| 3 | `reviewer` and `security-reviewer` | Keep both | Remove them |
| 4 | New name for `checks` | `verify`, and `/setup verify` | `proof`; keeping `checks` |
| 5 | "Decide" | Unchanged; the docs describe it only as a step inside `afk` | A user-facing command |
| 6 | Old names kept as aliases (`ask`, `brb`, `gtg`, `session-hygiene`) | Remove all; no alias for `checks` either | Keep them as thin user-only aliases |
| 7 | `restore-point` and `pause` | Remove both skills | Keep them |
| 8 | `shape` | Keep: it interviews the user, the advisor asks another model, and `coding-router` uses it to clarify requirements | Fold it into `advisor`; remove it |
| 9 | Merge `commit-messages`, `versioning`, `plugin-packaging`, `open-source-review` | No: agents invoke each in its own context, and each installs alone through skills.sh | One release skill |
| 10 | How users find skills | `README.md` and `help` list the skills a user types apart from the ones agents use | One flat list |
| 11 | Version | `0.4.0`: in phase 0 these breaking changes bump MINOR (`versioning`), carrying the 0.3.8 test levels with them | Ship as 0.3.8 |
| 12 | `judge.py`'s `navigator` site | Renamed `goal`, same limits | Folded into the `advisor` site |
| 13 | Script names in the renamed folder | Kept (`checks.py`, `checks_setup.py`, `verify_claim.py`, `heavy_run.py`): they name the stored checks list, and other tools call them by path | Renamed to `verify*.py` |
| 14 | Guard against overthinking, overengineering and overtesting (owner, 09/12/2026) | The goal check becomes a `coding-router` route: on an over signal the host asks `/advisor goal` a proportion question before it spends more | A new agent or skill; a hook that counts tokens or edits |
| 15 | How the over signals are enforced (owner, 09/12/2026) | Advisory (agent judgment), except one script trigger where the data already exists: `review_route.py`'s round cap and stop due | Script detectors for diff size, plan length or test count |
| 16 | Cut the coordinator's own cost (owner, 09/12/2026) | Record the coordinator action matrix in `coding-router`, and run an event drain in shadow mode at the end of each delegated run; suppressing any host turn waits for a later owner decision on the shadow results | A permission-mode change; suppressing events in 0.4.0; a hook that wakes, blocks or counts the host's turns |

## C. Part 1: `advisor goal`

1. `skills/advisor/references/goal.md` holds the navigator procedure: inputs (anchors file, `--since`, `--repo`, `--project`), the five drift kinds, the four steps and the output schema, carried over from `agents/navigator.md` with the stale sentence about `judge.py` "from the verification package" removed.
2. `SKILL.md` gains one routing line beside the committee and choose lines: load `references/goal.md` for `goal`, or when the question asks whether the work is on track for its goal or criteria. Its `description` adds that trigger (a trigger check per "Checks before committing").
3. The check runs read-only as the advisor does: routed to the matrix's `advisor` helper of another family, else a fresh subagent of the host. The host's hard tool denial (`disallowedTools`) is lost; read-only stays advisory, as for every advisor run, and a run inside the shared sandbox keeps writes to its worktree.
4. `nav_state.py` moves into `skills/advisor/scripts/` (the skill must be self-contained) with `judge.py`, which other skills already copy; CI's copy check covers the new copies. `tests/test_nav_state.py` follows the move.
5. The report may still list up to three options with costs: in this mode they are the advisor's recommendation, and the user decides.
6. `versioning`'s pre-release drift review and `coding-router`'s story close point to `/advisor goal` where they named the navigator.

## D. Part 2: the navigator role and agent leave

1. `ROLES` in every copy of `assignments.py` drops `navigator`; a line naming it is read as `advisor` and reported once as retired, like `Judge: jev` in 0.3.4. `matrix_setup.py` stops asking for it. `review_config.py` and `session_start.py` stop printing "navigator".
2. `run_choice.py` drops its `navigator` alias row; `judge.py`'s `navigator` site becomes `goal` (decision 12).
3. `agents/navigator.md` is deleted; manifests, `openai.yaml`, `check-references.py` and `tests/test_manifests.py` list two agents.
4. Usage metrics: `AGENTS` in `fnl_metrics.py` drops `navigator`; events already recorded keep the value, and the dashboard still reads them. `SCHEMA`, `docs/specs/usage-metrics.md` and `PRIVACY.md` change only by removing the name from the allowed list, with no new field.

## E. Part 3: `checks` becomes `verify`

1. `git mv skills/checks skills/verify`; `name: verify`; every reference to the skill (`checks` in backticks, `skills/checks/`, `$checks`, `finolabs-vibecode:checks`) becomes `verify` across skills, hooks' printed text, the README, help, specs that describe current behavior, CI and tests. Released records (`CHANGELOG.md` entries under released versions, `release-*.md`) keep the old name.
2. `/setup checks` becomes `/setup verify`: `skills/setup/references/features/checks.md` moves to `verify.md`, and the menu, `setup_features.py` and doctor follow.
3. Script names inside the folder stay (decision 13). Data names stay (AC5).
4. A path recorded outside the repository (a user's host config or instructions naming `skills/checks/scripts/...`) breaks; the upgrade note and `/setup doctor` say so.

## F. Part 4: unused skills and old names leave

1. Delete `skills/restore-point/` (with `restore_point.py` and `tests/test_restore_point.py`) and `skills/pause/`. `pause.py` stays in `delegate` and `verify`, because `heavy_run.py` reads the pause state; with no skill to set it, the state can still be written by `pause.py` itself, and the help map says so.
2. Delete the alias folders `skills/ask/`, `skills/brb/`, `skills/gtg/` and `skills/session-hygiene/`, and their help pages (`skills/help/references/skills/gtg.md` and the others).
3. `USER_ONLY` in `session_start.py` and the skill lists in every copy of `fnl_metrics.py` drop the removed names; events already recorded keep them, and the dashboard still reads them.
4. `check-references.py` and `tests/test_manifests.py` add the removed names to the refused list.

## G. Part 5: two groups in the docs

1. `README.md`'s skill table and `help`'s contents split into **Skills you type** (`setup`, `update`, `status`, `help`, `afk`, `advisor`, `shape`, `tidy`, `handoff`, `brief-review`) and **Skills agents use on their own** (the rest). The grouping is documentation only; no skill's invocation changes.
2. `docs/diagrams/skills-architecture-*.html` drop the removed names and the navigator.

## I. Part 6: the proportion check (decisions 14 and 15)

Case behind it (09/12/2026): a version-support update of about 190 lines of code grew through 12 review rounds that fixed every finding, then proposed a follow-up chain (one pull request of +516 lines for a risk unchanged from the base), whose session opened another session. The owner stopped the chain. The rules in `coding-router` "Proportion" and "Checkpoint" existed and were self-applied; nothing sent the host to a second reader.

1. **Over signals.** `coding-router` gains a short list beside "Checkpoint: stop repeated local fixes" (which keeps its own stop conditions):
   - Thinking: repeated planning, exploring or questions that produce no new evidence or decision; a plan that adds steps no criterion or required proof needs.
   - Engineering: hunks, hardening or docs that trace to no criterion; a review round spent fixing `### Deferrable` findings no one authorized; a follow-up proposed for a risk that was there before the change or is only theoretical; a task session that starts another session the router did not direct. A large diff is not a signal by itself.
   - Testing: redundant proof: tests above the level `verify` chose, a second test of the same boundary, or a rerun with no new question. Several cases that prove different boundaries, and the final scoped run, are not signals.
2. **The check.** On a signal the host stops adding work and runs `/advisor goal` with the proportion question: given the goal, its acceptance criteria, the diff summary (`git diff --stat` against the base and the core files) and the plan or open follow-ups, is the next step needed for a criterion? The run follows part C.3 (another family, read-only, the advisor's routing at level 2 unless the work is higher) and costs one short run.
3. **The answer.** `continue` (the work traces to a criterion), `narrow` (named hunks, tests or follow-ups to drop or defer) or `stop` (the goal is met; record what waits for a real failure). The user decides, or afk "Decide" under a lease; the host never widens the work on the advisor's word alone.
4. **Drift kind.** `references/goal.md` adds a sixth drift kind, `proportion`, to the five carried over from the navigator. The report schema, `nav_state.py` and `check-report` stay as they are: the judgment and its context go in the report's explanation, and the answer is the recommended option with its cost. Work with no collected ref yet (a plan, a pending test, an uncommitted diff) is described in the explanation; the run stays advisory and read-only, with C.3's fallback to a fresh subagent of the host.
5. **Script trigger.** `review_route.py` adds one advisory line naming the proportion check to its two routing refusals: the round cap and the per-kind stop of the review rounds rule (pull request 530). Nothing else changes: not the output otherwise, routing, exit status or the owner's continuation, and not `merge_check.py`'s informational `stop due:` line (decision 15). The host reads the line and runs the check by judgment. Enforcers stay as they are: the router's signals are advisory (agent judgment), and no hook or counter is added.
6. **Docs.** T6 walks the [docs/rules/conventions.md](../rules/conventions.md) "Docs that describe the product" list against what ships and updates the surfaces it touches; at least `coding-router` (the signals and the route), `skills/advisor/references/goal.md`, `help` (map and the `advisor`, `coding-router` and `review-gate` pages), the `review-gate` convergence and rework references, the README paths that summarize them and the lifecycle diagram source.

7. **The coordinator action matrix (decision 16).** Case behind it (09/12/2026): an analysis of 847 turns of one coordinator session over three days, weighting cached input at 0.1, cache writes at 1.25 and output at 5; every share below is of that whole weighted cost. By what woke the turn: events (a background run or subagent finishing, a pull request's CI or review monitor) 53%, the owner 40%, the rest compaction resumes and loop wakes. By the kind of work, on a separate axis: starting work nobody asked for 0.3%, so a gate on initiative alone saves little; the cost sat in work the host did itself: setup and turn administration (15%), reading code broadly (6%), writing fixes and resolving conflicts (5%), diagnosing CI and tests (4%) and handling log scans and redaction (3%); 18% could not be classified from the summary and is not claimed as savings. `coding-router` gains the matrix beside "Proportion". It works inside the existing routing and authority rules and never replaces them: Delegation mode and `delegate` "Keep or hand off" (the first cross-family offer under `suggest`, no offers under `manual`, work that needs the coordinator's context stays), the merge gate, and the steps the router or `delegate` already require (the `/advisor goal` proportion check of I.2, the acceptance scan and the scan at `ledger.py finish`) are never a row to skip or propose:

   | Class | Rule | Enforcer |
   | --- | --- | --- |
   | Do | Within the assignment and the existing routing rules: dispatch assigned work and in-scope reviews; accept a result after reading it, record it once and report one line on what changed; route a clear `REWORK`; on the no-ask path of auto-merge, merge only on `AUTO-MERGE OK` at the exact head (the owner-authorized path is unchanged); answer a child session from a recorded decision; save the handover at the compaction threshold; answer the owner's question. | Agent judgment, advisory; `merge_check.py` for merges |
   | Propose, then wait | A session, pull request or spec outside the assigned work; growing the scope; an advisor or committee nobody asked for and no rule requires; an owner-only choice; a change to shared settings. | Agent judgment, advisory. A host permission rule that asks before `start_session` or a pull request is created is the user's to add; the plugin recommends it in the docs and never writes it |
   | Hand off | Where `delegate` "Keep or hand off" allows a handoff: broad code reading, writing fixes, resolving conflicts and diagnosing a failing test go to a runner with the failing gate and head; benchmark or source research goes to a cheaper runner, and the host synthesizes when asked. | Agent judgment, advisory (`delegate` "Keep or hand off") |
   | Do not do | Wake on a timer only to see whether work finished; reopen a child's transcript or event list when its note answers the question; repeat a check or a ledger write on an unchanged head beyond the steps the rules already require; review again an accepted head with no new head, missing evidence or conflicting evidence. | Agent judgment, advisory throughout 0.4.0, whatever part I.8's shadow lines show |

   Measured in the analysis: dispatch, accept, merge, reply from a decision, propose a session, hand off reading and fixing, no timer wakes, no transcript pickup. Every other action in the matrix (the handover, research by a cheaper runner, shared settings, re-review) is reasoned, not measured.
8. **The event drain, shadow mode (decision 16).** `event_drain.py` lives in `skills/delegate/scripts/`. Invocation: only after `delegate_env.py` has appended the `ended` line for a dispatch that carries an id, it starts the drain once, best-effort and detached, with stdin, stdout and stderr on the null device, and returns without waiting, so the host's completion, output, timing and the dispatch reservation are unchanged; with no dispatch id, or when the `ended` append failed, it starts nothing. Because the host runs the worker and its sibling imports with the wrapper's rights, the drain never runs a file the child could have written (security reviews of pull request 541): before the child starts, the wrapper copies the worker's folder (the worker, the modules beside it and its data file) into a new owner-only `state/drain-<random>` folder under the data root, which no run's grant covers; with the shared sandbox on, a copy that lies inside any folder the run's actual policy lets it write, compared by file identity, is dropped. After the child exits it runs the drain only from that copy, with `python -I`; with no copy it starts nothing. The worker removes its copy when it ends, and the wrapper removes it when no drain starts. No grant is rebuilt after the child exits. A start that fails is ignored and does not change the wrapper's exit status or output. Evidence: local only, from the ledger and the log. It reads that id's `start` and `ended` records, the head the ledger already binds for the dispatch (a queued or bound head; else `unknown`, never the checkout's HEAD or a fetched pull request head), and the fixed status word `log_scan.py scan` returns for the run's log (`no_findings`, `findings` or `not_scanned`), never its printed detail and never the runner's output. Verdicts, decided only from that evidence: `escalate` with reason `failed` for a non-zero exit, a timeout or `load_guard`, with `scan` for `findings`, and with `missing-evidence` when a record or the log is missing or unreadable or the scan returns `not_scanned` (an empty log included), unless a failure already decided the verdict; `route` with `review-done` for a review dispatch that exited 0 with `no_findings` (a candidate: the host still reads the comment and decides); `record` with `run-done` for any other dispatch that exited 0 with `no_findings`. When a line for that run id already exists the drain appends nothing. `merge-ready` is not written in 0.4.0: before `ledger.py finish` no local evidence shows it. The drain makes no network call, starts no `merge_check.py`, never writes the ledger, and the owner rule that an outcome is recorded only after reading the run's output stands. The file is `state/event-drain.jsonl` under the data root, owner-only, at most 2,000 lines (the oldest dropped); it is local operational state apart from the consent-gated usage metrics, and deleting the file removes it. Pull request CI and review events come from the host app, not from the plugin, and stay out of scope. After a period of shadow lines, a runner compares them with the ledger and the pull request history (which turns the host actually spent on each event); only with that comparison does the owner decide whether any verdict may settle an event without a host turn. A failure in the drain writes nothing. Enforcer: the script for what it writes; the matrix stays advisory.

## H. Rules this touches

No scoped exception changes. The [docs/rules/conventions.md](../rules/conventions.md) "Skill and agent names" line on agent names ("The agents lose the prefix too (`reviewer`, `security-reviewer`, `navigator`)") drops `navigator` with a dated note; its "Agent skills" block says `verify` where it says `checks`. Both edits are instruction-file changes and need code and security reviews.

## Plan

Three pull requests, in order, each with its docs (AC10), upgrade notes and targeted tests:

1. Parts 4 and 5: removals and the two-group docs (deletions, smallest risk).
2. Part 3: `verify` (mechanical and widest).
3. Parts 1, 2 and 6: the navigator into `advisor goal`, the proportion check, the coordinator action matrix and the event drain in shadow mode. The `review_route.py` line lands after the review rounds code (pull request 530) merges, since both change that script.

## Tasks
### US1 fewer skills
- [ ] T1 Delete `restore-point`, `pause` and the four aliases; refuse the names; metrics lists; upgrade notes.
- [ ] T2 Split the README and help skill lists into two groups; update the diagrams.
### US2 verify
- [ ] T3 Move the skill and setup feature, update references, CI and tests; upgrade note.
### US3 advisor goal
- [ ] T4 Add `references/goal.md`, move `nav_state.py`, route and describe the mode.
- [ ] T5 Retire the agent and the role with the read-as-advisor fallback; metrics list; upgrade note.
- [ ] T6 Add the over signals and the proportion route to `coding-router`, the `proportion` drift kind to `goal.md`, and the advisory line on `review_route.py`'s two routing refusals, with tests that assert the line and unchanged behavior on those two paths; docs per I.6 and AC10.
  - [ ] T6.1 Add the coordinator action matrix (I.7) to `coding-router` and point `delegate` "Keep or hand off" to it; docs per AC10 (at least the `coding-router` and `delegate` help pages and the map).
  - [ ] T6.2 Add `event_drain.py` and its start at child exit in `delegate_env.py` (I.8), with tests: one line per run with only the AC15 fields; each verdict from a fixture with the scanner's real statuses (`no_findings`, `findings`, `not_scanned`), `missing-evidence` from a missing record, a missing log and a `not_scanned` empty log, and a second call that leaves one row; no start without a dispatch id or after a failed `ended` append; a slow or noisy drain, and a drain that fails to start, change neither the wrapper's exit status, output nor completion time; no ledger write. Docs per AC10: `PRIVACY.md` and the `delegate` help page name the shadow file, say it is local state apart from metrics and how to remove it.

## Evidence
Pending.
