# Version flow: one order from unit to release

Status: accepted; owner decision, 15/12/2026 (the table and the four points below). It replaces, for a repository that uses a release branch, the ready point of `review-scope.md` I1, the rule that a unit pull request needs a security review, and the review of the release pull request's whole diff. R2 of the same spec (coverage by unit reviews) is built here. The owner decision of 20/12/2026 groups Light units at the version.

## Goal

Writers can build units in parallel worktrees and pull requests, running the tests of each change once. Light units go straight to merge on a clean merge and a passing build or syntax check unless the body raises the level. Once all units land, run the full suite with its end-to-end tests, then review the version in one pass for code and security. Full units keep reviews by content. The release pull request goes to the default branch on the owner's go or under auto-merge.

The order is a routing rule, so `coding-router` owns it. Text alone does not hold an order, so scripts decide the stage and refuse a step that comes too early, and hooks remind.

## When it applies

The effective `release-branch` setting is on (the approved project settings, else the user's own default), and an open release branch `dev/v<MAJOR>.<MINOR>.<PATCH>` exists. Everywhere else the rules stand as they were:

- A **hotfix**, a release of one unit and a repository without a release branch: the pull request into the default branch carries the code review, the tests and the security review itself.
- A **stricter repository rule** stays until its owner changes it. A repository that wants a security review on every unit writes it in its scoped instructions, and the agent adds `add=security` to the router marker (adding it is advisory, agent judgment; once added, `merge_check.py` requires it).

## Stages

`coding-router` `references/version-flow.md` holds this table. Other skills keep how to do their own step and do not restate the order. The stages of a fix loop (`security-fix`, then `test-fix`) come first when several rows match, then the rows in the order below.

| Stage | Recognised by | Next action | Not done here |
| --- | --- | --- | --- |
| `build` | a unit of the version is a draft or not in a pull request yet | finish it; its delegate runs its own targeted tests once | full suite, security review |
| `unit-review` | a ready unit with reviews due lacks an approval | one review of each kind its content needs | full suite, security review |
| `unit-merge` | a ready unit has all reviews it needs | merge on `LIGHT UNIT MERGE OK`, or for Full units on the owner's go or under auto-merge | another review or test round |
| `version-test` | every unit is merged; the last run has no open failure and no clean full run holds at the release branch head | open the release pull request as a draft; run the full suite including end-to-end tests | version review |
| `test-fix` | the last run at the head has new failures, or a fix pull request is open | one fix pull request per cause; its code review covers the fix only; after the merge rerun the failed and affected modules | security review, review of the rest |
| `version-security` | the full suite is clean at the head; no counted security approval covers it, or a part of a split review has not ruled at the head yet | mark the release pull request ready; one code and security pass over the version, every part of a split before any fix is merged | code review of covered commits |
| `security-fix` | a blocking security finding has no merged fix, and the review that found it is complete at its head (a whole review, every part of the split, or a fix round) | a fix pull request as in `test-fix`; after the merge the stage is `version-test` again at the new head, and then the next security round covers only the fix and the open finding ids | a new whole review |
| `release` | coverage, full suite and security review all hold at the head | merge the release pull request on the owner's go or under auto-merge; tag per `versioning` | |
| `unknown` | evidence is missing, unreadable or contradicts itself | the reason is printed; settle it first | any step that depends on it |

**Fix rounds.** Review each fix. After a fix only the failed and affected modules rerun, and once every fix is merged the full suite runs once more at the final head before `main` (owner decision, 20/12/2026).

## Scripts

### `release_stage.py` (new, `review-gate`)

`release_stage.py [--repo <owner/name>] [--json]` prints the stage, the next action and what is missing, one line each. It reads the release branch, the open pull requests into it and the release pull request through the same host CLI calls `merge_check.py` uses, the posted review markers, the batch receipts of `heavy_run.py run --batch`, the receipts of `checks.py run` and, where `hosted-ci` is on, the hosted checks of the release pull request. It decides nothing new: which reviews count is `merge_check.py`'s answer, and whether the full run is clean at the head is the answer of its version mode ("Tests" below), the receipt of a full approved check list included. `review_route.py` asks the same function before it routes a security review.

The stage uses the head of the open release pull request, or the hosted release branch head when no release pull request is open. Unit base commits are used for each unit's own review evidence.

It saves the last answer in the private state folder, `state/release-stage/<repository code>.json`: stage, head, version, time, counts. No title, path, finding text or branch name other than the version. Hooks read only that file.

Two release branches open at once, a missing object, an unreadable setting or a failed read gives `unknown` with its reason.

### `review_route.py`

With `--pr` it reads the base branch.

- A Tiny light unit is routed to the version review. The owner can request early review with `Unit review level: Large`. The router also treats a light unit as Large if the latest counted verdict of any review kind is `REWORK`. Full units and version fixes follow their normal routes. Unit security is routed only when the router marker adds it.
- On the release pull request, every review waits for a clean full suite at its head. Routing defaults to the kinds the merge gate requires. An explicit `--kind` can select from that set. When code review is due, the router lists the commits still to review.

### `merge_check.py`

Both modes hold only when the checkout's `origin` is the repository named and its effective `release-branch` setting is on. Otherwise today's rules apply. When a pull request has a release branch as its base, or as its head in the same repository, and the default branch cannot be read, the check answers `UNKNOWN` (exit 2) in every form, `--auto-merge` and `--kinds` included. It never falls back to today's rules, which skip the release checks.

- **Unit mode** (base is a release branch): [Grouped units](setup-default.md#grouped-units) need a clean merge and passing build or syntax evidence. The kinds line explains a Large level. A counted `REWORK` keeps the level Large across body edits until a later counted `APPROVE` for that kind. Unreadable comments withhold the light policy. Full units need content reviews and passing reported checks. The line `security: at the version` says where that review is.
- **Version mode** (head is a release branch, base is the default branch):
  1. **Coverage.** A merged unit covers its non-merge commits with counted reviews of the kinds its files need, with security at the version. A merge commit counts when its tree is the one `git merge-tree` computes, or differs only in `CHANGELOG.md` with both sides' entries kept. A counted earlier code approval on the release pull request covers `base..reviewed head`, including reviewed merge resolutions. The reviewed head must be an ancestor of the current head and already contain the current base. Every part of a split must approve. The local ledger must tie the approvals to independent reviewers at the reviewed head, with the same family, model and kind checks as the independent gate. A later code `REWORK`, an owner exception, or missing evidence provides no earlier coverage. A counted code approval at the current head covers the remaining commits.
  2. **Tests.** A full run at the head with no new failure: the batch receipt over every test module, or passing hosted checks where `hosted-ci` is on. A matching local receipt of `checks.py run` at the head also counts when no batch receipt exists there. With local receipts enabled, every check of the approved list must run and either pass or be reported as failed before on the current base, including in repositories that use other test runners. For `--auto-merge` that receipt counts only as [auto-merge.md](auto-merge.md) says.
  3. **Review kinds.** Security needs a counted review at the current head through a whole review, a complete split or a qualifying fix round ("Version reviews in parts"). Code is due for gaps in coverage. The whole version's changed files supply the remaining kinds, including UI for diagrams. A valid router marker can add kinds. The merge check, `--kinds`, the router and the review brief use this set.

  Changed files come from local Git. `--independent` and `--auto-merge` apply to each unit review that coverage counts, so one same-family review in the version turns auto-merge off for it. Author evidence reuses parsed commit data within the existing object lookup budget and refuses when reading the range exceeds it.

  The local Git deadline starts with 120 seconds and renews at the start of each merged unit and after the last unit. If a local Git read runs out of time, the merge check reports `UNKNOWN` with the timeout reason.
- **Changelog.** `review_carry.py` reads an `Unreleased` section whose entries stand outside a `###` group, so a base merge that only joins changelog entries keeps its reviews.

### Version reviews in parts

A version is larger than one reviewer can read. The coordinator splits it by pillar on one head. A code or security part's marker has `part=<i>/<n>` on its second line. The kind counts when every part of one `n` has an `APPROVE` at that head; one `REWORK` blocks. A whole approval, including `part=1/1`, cannot replace an unfinished split of the same kind at that head. Findings keep the comment id and number they have today. The last part also reads what crosses the parts.

After a security fix the head moves, and the parts that approved do not run again. One **fix round** covers the version at the new head instead:

- **Base.** The earlier head where every part of one `n`, or one whole review, has a counted verdict, `APPROVE` or `REWORK`. Until every part has ruled there, the missing parts come first: no security fix is merged, since a merge moves the head and a part can no longer be posted at the old one, and there is no fix round.
- **Scope.** The difference between that head and the new one, whole and with its consumers, and every open finding id of every part. Code that did not change keeps the verdict it got at the base head.
- **Marker.** One security review with no `part=` field. It counts for the whole version when it approves at the new head and rules on exactly the open ids of all the parts.
- **Next rounds.** A fix round that ends in `REWORK` is itself the base of the next one.
- **When it does not apply.** The conditions are those of a later round in `review-rounds.md`: the same merge base at both heads, readable history, and a reviewer family that wrote none of it. If one fails, review the whole version again. Use `part=1/1` for a fresh whole review by one reviewer at a new head after an earlier split or `REWORK`, so the gate can tell it from a fix round. The fresh review still rules on earlier open findings.

`merge_check.py` and `review_route.py` check this; which code the reviewer read is reviewer judgment, advisory.

### Tests, briefs and continuous integration

- `select_tests.py --all` prints every test module for the release branch.
- `heavy_run.py run --batch` over the full list on any branch other than the release branch prints one note that the full suite belongs to the version test stage (advisory). It still runs.
- `review_brief.py` writes `Stage: <stage>`. For a code round with a counted release baseline, the brief and `review_route.py --rounds` use the delta from that reviewed head. Security uses its fix-round rules. `brief_check.py` accepts docs and UI alongside the other version review kinds.
- Hosted CI of this repository: a pull request into a release branch runs the light checks; the test shards run on a pull request into the default branch. The required check passes without shards only when the base is a release branch.

## Release scale and proportion

The host records the scale once per version and copies it into implementation and review briefs. The first five lines cover users and load now and expected, stage, failure cost, the simplest sufficient design and when to revisit it. The three stance lines cover supported systems and tool versions, actors the product defends against and risks the owner accepts. Defer above-scale work with the revisit condition and apply [review convergence](../../skills/review-gate/references/convergence.md) to security findings. Data-loss and exposure protections and the owner's rules apply at every scale.

`/setup project` proposes these lines from repository evidence and `/setup release` confirms them on each new release branch. Use a repository instruction file or constitution that states the scale and stance, or use the user's instructions where a project states neither. Skip the question when those sources supply both. Otherwise use the existing setup question and approve all eight together as `release-scale` in `.finolabs/vibecode/settings.json`. Five saved fields remain valid without a stance. Read the scale before planning and propose the smallest one that fits if it is unavailable. For a needed review, `review_brief.py` prints the approved scale and stance from the matching checkout or gives the no-stance guidance. The coordinator supplies the scale when it comes from instructions, the constitution or a proposal.

With an approved scale, `release_stage.py` evaluates these signals from local Git and the pull requests it already reads:

| Signal | Evidence |
| --- | --- |
| Oversized unit | Additions plus deletions since the unit's merge base exceed the existing `PR size limit`. |
| Excessive test plan | `Planned test modules: N`, less `Repository-required extra modules: N` if given, is at least five more and more than twice the number `select_tests.py` picks at the unit head. Count required extras only when selected modules do not already cover them. To check a fix plan, `Test plan base: <full SHA>` may name an ancestor on the unit's side of its merge base. |
| More units than planned | Open pulls and standard GitHub pull request merge commits on the first-parent release history, counted once by pull request number, exceed `Planned units: N`. Use the release pull request's count or, before it opens, a single agreed count among the open units that supply one. |
| Unit grew | Additions plus deletions exceed `Planned changed lines: N` on the unit pull request. |
| Small units overlap | Two open pulls share an immediate directory or a root file and their combined diff size fits the PR size limit. Suggest joining one such pair. |

Copy the plan measurements as standalone lines in the corresponding pull request body. A comparison stays quiet when it lacks evidence of overreach. A missing or unapproved scale silences all five comparisons.

The command prints one `over:` line per detected signal and includes an `over` array in JSON when it has signals. The saved stage and the gate verdicts do not depend on these advisories. The coordinator gets one proportion answer for the set (continue, narrow or stop) and acts within the agreed outcome. Ask the owner only when the cut changes that outcome or an owner decision.

## Hooks

Hooks remind and never deny. They make no network call. They read the saved stage, and print its age when it is older than an hour or its head is no longer the local release branch head.

| Hook | What it adds |
| --- | --- |
| `session_start.py` (Claude Code, Codex), after a compaction too | the stage and next action on the `Release flow:` line |
| `merge_notice_hook.py` (Claude Code) | after `gh pr merge`: run `release_stage.py` for what comes next |
| `proof_nudge.py` (Claude Code) | stays quiet about tests on a unit branch; asks for the full run on the release branch in `version-test` |

Codex has only the session-start line. Antigravity has no plugin hooks, so `rules/AGENTS.md` sends it to `release_stage.py`. The script refusals hold on all three hosts.

## Enforcers

| Rule | Enforcer |
| --- | --- |
| The order of the stages | agent judgment, advisory; the refusals below catch a step taken too early |
| Which stage it is | `release_stage.py` |
| Code review only on a unit pull request | `review_route.py`, `merge_check.py` |
| Full suite after the last unit merges | hosted CI, `merge_check.py` version mode |
| A fix review covers only the fix | `review_route.py`, `review_brief.py` |
| One security review after clean tests | `review_route.py`, `merge_check.py` version mode |
| Coverage before the default branch | `merge_check.py` version mode |
| Merges wait for the owner | unchanged: auto-merge rule, agent judgment |

## Acceptance

1. Asked to "review this PR", "run the tests" or "is it ready to release", an agent takes the table's next action at each stage. The same three requests in a repository without a release branch, and in one whose rules ask for a security review per pull request, follow that repository's rules.
2. `release_stage.py` names each stage from fixtures, stays at `version-security` while one part has a `REWORK` and another has not ruled, reaches `version-security` with a full approved check list receipt and hosted checks off, and gives `unknown` for two release branches, a missing receipt folder and an unreadable setting.
3. `review_route.py` refuses a security review on a unit pull request and an early one on the release pull request, and allows both with `add=security` and after a clean run.
4. `merge_check.py` unit mode passes with a code review alone and still blocks on a missing docs or UI review, a `REWORK` and a failed hosted check. A pull request into a branch that only looks like a release branch, or without the setting, gets today's rules.
5. Version mode blocks on one uncovered commit, a conflict resolution outside the changelog, a missing full run, a run at an older head and a missing security part. It passes above 300 changed files; with a fix round that rules on every open id over a complete set of parts, and blocks when a part never ruled at the base head or an id is left out; and with a full run of the approved check list at the head, hosted checks off.
6. A hotfix and a pull request into the default branch from any other branch need code, security and tests as today.
7. Each hook prints nothing on a missing or malformed stage file.
8. No skill other than `coding-router` states the order. Size limits hold: the table is a reference that the router loads only for release branch work.

## Pull requests

| Unit | Content |
| --- | --- |
| A | this spec, the `CLAUDE.md` rule, the router reference and the trimmed skill texts, help, setup text, upgrade note |
| B | `release_stage.py`, unit and version mode in `merge_check.py`, the changelog fix, `review_route.py`, code and security parts |
| C | `select_tests.py --all`, the `heavy_run.py` note, briefs, hooks, CI |

B lands before C. Version 0.4.1 itself is released through this flow.
