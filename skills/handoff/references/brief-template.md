# Brief template

Use every heading that applies and write "none" where one is empty. Use `## Dispositions` for rework briefs and `## Proportion` and `## Out of scope` for review and rework briefs. Put `review` or `rework` in the file name or in a title above `## Task`. Drafting and checking the contents are advisory (agent judgment). Brief lint: `brief_check.py`.

For other subagents, copy the whole-file read rule into the prompt.

```
## Task
[Imperative description. Task IDs if the project tracks them. When the result is prose, its language and tone.]

## Checkout
[Absolute path, branch, base commit SHA, and the unit's integration branch. Say whether this run opens a pull request (normally no). "You are the only writer here. Do not push."]

## Context
[Why this task exists; the decisions it rests on.]

## Release scale
[Copy the scale and revisit condition into each release unit brief. Data-loss and exposure protections and the owner's rules apply at every scale. Include the approved stance in every review brief. Use the applicable instructions if they provide it. Without a stance, state that security NEEDS-VALIDATION still blocks.]

## Relevant files
- `path/to/file` — [what it is and why it matters]

## Current state
[What is done, what works, what does not. After an interrupted run: its captured state.]

## What was tried
- [Approach] — [why it failed or was abandoned]

## Waiting on
[Optional. What blocks the work and who unblocks it: a decision, an approval, a fix elsewhere.]

## Linked runs or sessions
[Optional. Other runs or sessions on this work: id, task, state, where its report is.]

## Acceptance criteria
- [ ] [Checkable criterion]

## Dispositions
the Rework only. Give each finding one disposition. List Fix now (at most the Fix-now cap, default five), Defer (name the task or follow-up), and Reject (give a reason). A `cross-cutting` finding's disposition links its local work item ([Findings section of `review`’s `references/code.md`).]

## Tests to run
Level: 1
[Level 0 to 4 from `verify` `references/proportion.md`, the lowest that fits. List exact targeted commands. Limit shared-sandbox unittest groups to two modules. From level 3 up, also one line each for `Question:` (what existing evidence does not answer), `Cost:` and `Stop:`.]
Last step, once, after your final commit: `python3 -I <verify skill folder>/scripts/verify_claim.py --brief <JSON brief path> --base <full base SHA> --head <your final full head SHA> --ledger-id <dispatch id> --checkout <checkout>`; report its exit and PASS/FAIL lines. [Omit for an advice or review brief or at level 0.]

## Proportion
[Review and rework only. Spell out the blocking rule, including security exceptions and the Deferrable verdict, the no-new-layer rule, and the test limits from `verify`. Carry these rules in the brief itself so the receiving run has them.]

## Delta
[Narrowed review only. The `review_route.py --rounds --diff --full` comparison between the reviewed head and the new head.]

## Earlier findings
[Review only. Each open id `<comment id>#B<k>` from `review_route.py --rounds`, with its link and finding, or "none".]

## Out of scope
[Review and rework only. Name the production hardening and deferred items outside this run.]

## Constraints
Read skills, references, briefs, handovers, host config and scoped instructions to the last line with the file-read tool in line ranges, never through a shell command or search excerpt.
- [Project rules that bind this task, quoted or pointed at by path]
- [Files the agent must leave alone. A Spec Kit implementation run ticks only its assigned IDs in `tasks.md` in its last commit.]
- The smallest change that meets the acceptance criteria: no extra abstraction, options, tests or scale work, and tests run only as the Tests to run says, at checkpoints (`coding-router` "Proportion").
- No secrets in code, commands or commits; never read env or credential files; never print, dump, log or assert on the process environment or any credential; tests build a synthetic environment and compare only variable names.
- A delegated run does not run `merge_check.py`, `gh pr` or post reviews; pushing and gates stay with the coordinator unless the brief says otherwise.
- In a delegated run, run every command in the foreground. Never start a background command or end your turn while one runs. Commit before you report.
- Write to no knowledge store, including native memory and file-backed stores. Put decisions and lessons in your report for the coordinator.
- [Commit format: atomic commits, subject line, trailers]

## Budget
[N minutes, from the `delegate` budget table. If the task cannot finish in time, stop, commit nothing broken, and report where it stands. Retry a failing step at most once, then report the failure.]

## Report
Base and new commit SHAs, the test output, uncommitted files, open points.
```

**Secrets and environments.** Run `python3 -I <this skill folder>/scripts/brief_check.py <brief>` before dispatch. This rule-1 lint requires the headings, the environment constraint and the worker constraint (`rule_1_worker`; a review brief keeps the line and says otherwise in its task), the foreground constraint (`rule_1_foreground`), and a final `verify_claim.py` step in an implementation brief's tests (`rule_8_final_verify`; not for advice, review or level 0), warns about missing verification options (`rule_8_verify_options`) and oversized JSON unittest groups (`rule_8_test_group`), and refuses rule-4 secret patterns. It prints rule IDs and lines. Pass the saved brief's absolute path to `--brief-file` in the family launch command in `delegate` “Agent contracts”, with `{brief}` as the child prompt.

**Multi-unit mechanical batches only.** Add these standalone lines outside code fences to the batch brief. Omit them for ordinary briefs, including individual pilot units.

```text
Batch: mechanical
Plan acknowledgment: [Who reviewed the plan and what they acknowledged. Record before the pilot.]
Pilot result and scale decision: [Observed pilot result and whether to proceed or stop. Record before fan-out.]
```

The pre-dispatch `brief_check.py` refuses a marked brief if either field has no text on its line (`rule_b3_plan_acknowledgment` or `rule_b3_pilot_and_scale`). The plan review, timing, pilot quality and scale decision are advisory (agent judgment). Fill the fields with actual evidence before using the batch brief to fan out.

**Review and rework briefs.** Mark the brief with `review` or `rework` in its first heading or file name and add `## Proportion` to avoid `rule_6_proportion`. For rework, add `## Dispositions` and list each immediate fix under `### Fix now` as a top-level list item. A missing section or more items than `Fix-now cap` under `## Reviews` in the host config (default 5) produces `rule_5_dispositions`.

**Review rounds.** A review brief (not rework) also has standalone lines, outside code fences, from `review_route.py --rounds`: `Round: <n>`, then either `Scope: whole (<reason>)` or, for a narrowed round from 2 on, `Reviewed head: <40-hex SHA>` and `Shared base: <40-hex SHA>` with `## Delta`; and `## Earlier findings` in both shapes. A brief for several kinds (as `review_brief.py` prints it) keeps one such record per kind, each under its own `### <kind>` heading (the scope lines under `## Scope`, `Round:` under `## Depth`, the delta under `## Delta`), and each kind's record is checked on its own. Name the round's threshold in `## Proportion`. A missing or invalid `Round:` prints `warning rule_8_round` and reads as round 1; a missing, mixed or incomplete scope prints `rule_8_scope` and a missing `## Earlier findings` `rule_8_earlier_findings`, both refused. A review brief without a `## Need` section prints `warning rule_9_need`, and one whose `## Budget` names no test-module count (such as `At most 4 test modules`) `warning rule_9_budget`; neither refuses it (`review_brief.py` prints both).

**Test level.** `## Tests to run` has exactly one line `Level: <0 to 4>`, outside code fences; levels 3 and 4 also need a filled `Question:`, `Cost:` and `Stop:` line there. Otherwise the lint prints `warning rule_7_test_level` and still accepts the brief; fix the line before dispatch (advisory). Whether the level fits the change is agent judgment (advisory).

**Unreadable briefs.** `rule_1_unreadable line=1` means the file could not be read safely: unreadable, invalid UTF-8, over 8 MiB, containing NUL, an unsupported escape, a C1 control or a Unicode format character (category Cf, including a zero-width joiner or BOM). One leading BOM is stripped before linting; any later BOM remains unreadable.
