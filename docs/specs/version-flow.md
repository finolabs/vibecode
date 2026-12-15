# Version flow: one order from unit to release

Status: settled by owner decision, 15/12/2026 (the table and the four points below). It replaces, for a repository that uses a release branch, the ready point of `review-scope.md` I1, the rule that a unit pull request needs a security review, and the review of the release pull request's whole diff. R2 of the same spec (coverage by unit reviews) is built here.

## Goal

A version is built from several unit pull requests. Each is reviewed for code at once, so faults are fixed while the change is small and branches do not drift apart. Tests run after every unit is merged. Security is reviewed once, on the tested version. Then the version goes to the default branch.

The order is a routing rule, so `coding-router` owns it. Text alone does not hold an order, so scripts decide the stage and refuse a step that comes too early, and hooks remind.

## When it applies

The matching checkout has `release-branch` on, and an open release branch `dev/v<MAJOR>.<MINOR>.<PATCH>` exists. An approved project value overrides the user's default. An unreadable or unapproved project setting leaves the ordinary gate in place. Everywhere else the rules stand as they were:

- A **hotfix**, a release of one unit and a repository without a release branch: the pull request into the default branch carries the code review, the tests and the security review itself.
- A **stricter repository rule** stays until its owner changes it. A repository that wants a security review on every unit writes it in its scoped instructions, and the agent adds `add=security` to the router marker (adding it is advisory, agent judgment; once added, `merge_check.py` requires it).

## Stages

`coding-router` `references/version-flow.md` holds this table. Other skills keep how to do their own step and do not restate the order.

| Stage | Recognised by | Next action | Not done here |
| --- | --- | --- | --- |
| `build` | a unit of the version is still a draft or unmerged work | finish it; its delegate runs its own targeted tests once | full suite, security review |
| `unit-review` | a ready pull request into the release branch has no counted `APPROVE` for code (docs or UI by content) | one review of each kind its content needs | full suite, security review |
| `unit-merge` | it has them | merge on the owner's go or under auto-merge | another review or test round |
| `version-test` | every unit is merged; no clean full run at the release branch head | open the release pull request as a draft; run the full suite once | security review |
| `test-fix` | the last run at the head has new failures, or a fix pull request is open | one fix pull request per cause; its code review covers the fix only; after the merge rerun the failed and affected modules | security review, review of the rest |
| `version-security` | the full suite is clean at the head; no counted security verdict | mark the release pull request ready; one security review of the whole version | code review of covered commits |
| `security-fix` | the security review has open findings | a fix pull request as in `test-fix`; the next security round covers only the fix and the open finding ids | a new whole review |
| `release` | coverage, full suite and security review all hold at the head | merge the release pull request on the owner's go; tag per `versioning` | |
| `unknown` | evidence is missing, unreadable or contradicts itself | the reason is printed; settle it first | any step that depends on it |

**Reruns.** Inside a fix loop only the failed and affected modules run. When the code changed after the last full run, the full suite runs once more at the last head, before the release.

## Scripts

### `release_stage.py` (new, `review-gate`)

`release_stage.py [--repo <owner/name>] [--json]` prints the stage, the next action and what is missing, one line each. It uses the checkout origin when `--repo` is omitted and requires an effective `release-branch` setting of on. It finds the branch from open pull requests and local release refs. The host CLI reads pull requests through `merge_check.py`'s helpers. The same review and test checks read posted reviews, batch receipts and hosted checks. It fetches no Git objects. An open fix pull request is recognized by `test-fix/<version>` or `security-fix/<version>`, with an optional slash and suffix.

It saves the last answer in the private state folder, `state/release-stage/<repository code>.json`: stage, head, version, time, counts. No title, path, finding text or branch name other than the version. Hooks read only that file.

Two release branches open at once, a missing object, an unreadable setting or a failed read gives `unknown` with a fixed reason. If tests are still unproven, a missing receipt folder gives `unknown`. An existing store with no batch at the current head gives `version-test`.

### `review_route.py`

With `--pr` it reads the base branch.

- A pull request into the release branch: `security` is refused unless the router marker adds it. The refusal names the stage and the next action.
- The release pull request: `security` is refused while units are open or the full suite is unproven at its head. `code` is refused while the unit reviews cover every commit. When it routes code, it lists the uncovered commit IDs on stderr as the review scope.

### `merge_check.py`

Both modes hold only when the checkout's `origin` is the repository named and its effective `release-branch` setting is on. The release pull request must come from that repository. Other pull requests use the ordinary gate.

- **Unit mode** (base is a release branch): needs code or docs by content, plus UI by content and any added review kinds. Code serves docs as in the ordinary gate. The line `security: at the version` reports the default for units. A router marker with `add=security` still requires it. Hosted checks must pass when present. Review carry and auto-merge still require a hosted success.
- **Version mode** (head is a release branch, base is the default branch):
  1. **Coverage.** Every non-merge commit in `base..head` lies in the reviewed range of a merged unit pull request into that release branch. Its landing merge pins the unit's base and landed head. The ordinary review carry rules determine which earlier heads count. Squashes and rebases that replace commits leave them uncovered. A merge commit counts when its tree is the clean one `git merge-tree` computes, or differs only in the root `CHANGELOG.md` with both sides' entries kept. The gate lists every uncovered commit by short ID. A code approval at the release head covers the shortfall.
  2. **Tests.** All units have merged. The newest batch receipt at the head covers every test module and shows no new failure, or hosted checks establish a clean run where `hosted-ci` is on. The merge gate's own status does not count as test evidence.
  3. **Security.** A counted security review at the head.

  Changed files come from local Git, not from the host's comparison, which stops at 300 files. `--independent` and `--auto-merge` apply to each unit review that coverage counts, so one same-family review in the version turns auto-merge off for it.
- **Changelog.** `review_carry.py` reads an `Unreleased` section whose entries stand outside a `###` group, so a base merge that only joins changelog entries keeps its reviews.

### Security review in parts

The coordinator can split security review by pillar on one head. Each part's marker has `part=<i>/<n>` on its second line, with `1 <= i <= n <= 99`. The latest eligible security marker selects a whole review or the part count. For parts, the gate requires the latest eligible verdict for each part of that set to be `APPROVE` at that head and names any missing part. Parts follow the same finding and posting rules, including comment IDs. A part alone cannot establish a whole-review baseline for a narrowed round. The last part also reads what crosses the parts.

### Tests, briefs and continuous integration

- `select_tests.py --all` prints every test module for the release branch.
- `heavy_run.py run --batch` over the full list on any branch other than the release branch prints one note that the full suite belongs to the version test stage (advisory). It still runs.
- `review_brief.py` writes `Stage: <stage>`, and for a fix pull request limits the scope to the fix. `brief_check.py` refuses a review brief whose kinds do not fit its stage.
- Hosted CI of this repository: a pull request into a release branch runs the light checks; the test shards run on a pull request into the default branch. The required check passes without shards only when the base is a release branch.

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
2. `release_stage.py` names each stage from fixtures, and gives `unknown` for two release branches, a missing receipt folder and an unreadable setting.
3. `review_route.py` refuses a security review on a unit pull request and an early one on the release pull request, and allows both with `add=security` and after a clean run.
4. `merge_check.py` unit mode passes with a code review alone and still blocks on a missing docs or UI review, a `REWORK` and a failed hosted check. A pull request into a branch that only looks like a release branch, or with the effective setting off, gets today's rules.
5. Version mode blocks on one uncovered commit, a conflict resolution outside the changelog, a missing full run, a run at an older head and a missing security part. It passes above 300 changed files.
6. A hotfix and a pull request into the default branch from any other branch need code, security and tests as today.
7. Each hook prints nothing on a missing or malformed stage file.
8. No skill other than `coding-router` states the order. Size limits hold: the table is a reference that the router loads only for release branch work.

## Pull requests

| Unit | Content |
| --- | --- |
| A | this spec, the `CLAUDE.md` rule, the router reference and the trimmed skill texts, help, setup text, upgrade note |
| B | `release_stage.py`, unit and version mode in `merge_check.py`, the changelog fix, `review_route.py`, security parts |
| C | `select_tests.py --all`, the `heavy_run.py` note, briefs, hooks, CI |

B lands before C. Version 0.4.1 itself is released through this flow.
