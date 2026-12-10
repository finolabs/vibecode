# Integration-branch release flow

Status: draft for the owner's decisions (owner decision of 10/12/2026 to design the plugin around this flow). Spec only: no code, skill, `CLAUDE.md` or script changes land with it. Paths and line numbers are those of `dev/v0.4.0` at `2f28f1c9`; the branch for this spec was cut from there.

## 1. Why

In 0.4.0 the owner ran a release differently from the plugin's documented flow:

1. About ten feature pull requests merged into one **release branch**, `dev/v0.4.0`, each with its code, security and, where needed, UI review. Reviewers fixed their own blockers, merges rolled as soon as a pull request was reviewed, and hosted CI failures and `merge_check.py` `REWORK` lines were set aside by owner decision.
2. No test ran during implementation, review or merge.
3. One **test phase** on the release branch: the full suite, then a per-module rerun, because the full suite ran past `heavy_run.py`'s maximum run time. Failures were batched by cluster into test-fix branches and landed as one pull request.
4. Docs-only re-renders (diagrams) came last, then the release gate and the merge to `main`.

The owner's verdict (10/12/2026, recorded in Orrery): this flow is much faster and spends far fewer tokens than many small pull requests that each run tests on every review round. Tests ran once, on the integrated code, instead of once per review round per pull request; the review rounds that remained judged code, not test output.

The plugin today assumes the per-PR flow: targeted tests before every commit, a test receipt before a delegated run is accepted, hosted checks passing before every merge. Section 3 lists each such rule. This spec makes the integration-branch flow a first-class mode, keeps `main` exactly as protected as today, and says what to measure to confirm the claim.

## 2. The two flows

**Integration flow** (new): a release with several specs or pillars. A release branch `dev/vX.Y.Z` is cut from `main`; every **feature PR** targets it; tests run once in the test phase; one **release PR** takes the release branch into `main`.

**Per-PR flow** (today's): every pull request targets `main` and carries its own targeted tests and passing hosted checks.

| Situation | Flow |
| --- | --- |
| A release with two or more specs, pillars or units | integration |
| A single hotfix or patch release (one unit) | per-PR, into `main` or `release/X.Y` |
| An external contributor's pull request | per-PR; when a release branch is open, the maintainer may retarget it there after review |
| Docs-only work outside a release | per-PR (its review kind is `docs`; no tests apply) |
| A security fix to released code | per-PR, never parked behind a test phase |

The flow is a property of the pull request's **base**: a pull request whose base matches `dev/vX.Y.Z` (a SemVer core, no suffix) in a repository with the flow on is a feature PR; every other pull request, the release PR included, follows the per-PR rules unchanged.

Relation to existing units: `commit-messages` already lands a unit as one integration branch and one pull request (`skills/commit-messages/references/branches.md:11`), with tasks merged locally on sub-branches and no pull request per task (`skills/delegate/references/dispatch.md:17`). That stays: a unit's integration branch is a feature PR's head; the release branch is one level up and collects the units.

## 3. Inventory: what requires tests per pull request today

For each, the change in the integration flow: **relaxed** (on a feature PR into the release branch), **moved** (to the test phase) or **unchanged** (the release PR into `main` and the per-PR flow keep it).

### 3.1 Repository rules (`CLAUDE.md`)

| Where | Rule today | Integration flow |
| --- | --- | --- |
| `CLAUDE.md:120-125` "Checks before committing" | `select_tests.py --base origin/main` lists the touched modules; run them before committing; `check-references.py` passes; full suite in CI and before a release tag | Relaxed on feature PRs: `claude plugin validate .` and `check-references.py` still run (seconds, no lock); the module runs move to the test phase. Unchanged for the release PR and before the tag |
| `CLAUDE.md:84` "Reviews" and `review-gate` rule 7 | Review kinds from `merge_check.py --kinds` per pull request | Unchanged on every feature PR, the test-fix PR and the release PR (section 5) |
| `CLAUDE.md:104` "Review carry" | A carried review needs hosted checks passed on the final head, "with no local receipt in their place" | Relaxed on feature PRs: carry no longer waits on hosted checks. Unchanged on the release PR |
| `CLAUDE.md:108` "Review rounds" | A round's baseline and stop rule; a `REWORK` blocks until its ids are ruled on | Unchanged in structure. A reviewer who fixes its own blockers is section 5.3 |
| `CLAUDE.md:110` "Auto-merge" | `merge_check.py --auto-merge` must print `AUTO-MERGE OK` | Unchanged; on a feature PR that check uses the relaxed checks line below |

### 3.2 `verify` (the checks skill)

| Where | Rule today | Integration flow |
| --- | --- | --- |
| `skills/verify/SKILL.md:17` | Run targeted tests at checkpoints | Relaxed on feature PRs: a checkpoint is a diff read and a lint, no test run. Tests are still written (section 4.1) |
| `skills/verify/SKILL.md:18` | While fixing, rerun the failing class | Moved: applies to fixers in the test phase |
| `skills/verify/SKILL.md:19` | Full suite only when the owner asks; pull requests use targeted tests | Moved: turning the flow on is the owner's standing ask for one full suite per release, in the test phase |
| `skills/verify/SKILL.md:22` | Every local test runs through `heavy_run.py` | Unchanged; the test phase runs through it (section 4.2) |
| `skills/verify/SKILL.md:45`, `references/accepting.md:5` | A delegate's single local run and receipt are the acceptance evidence ("testing once per layer") | Moved: on a feature PR the layer is the release; acceptance is deferred (3.4) |
| `skills/verify/references/accepting.md:19` | `verify_claim.py` refuses full-suite discovery and caps each test at 300 seconds | Unchanged: the test phase does not use `verify_claim.py` for the suite; fixers use it for their cluster modules |

### 3.3 `review-gate` and `merge_check.py`

| Where | Rule today | Integration flow |
| --- | --- | --- |
| `skills/review-gate/SKILL.md:13` | After each story: review, fix and verify, then the next | Relaxed: "verify" on a feature PR is the diff read, not a test run |
| `skills/review-gate/SKILL.md:48-49` | Each runtime fix gets a regression test that fails without it; verify the fix | Relaxed: the regression test is written and reviewed; running it moves to the test phase |
| `merge_check.py:475` `checks()`, call at `:1138-1155` | Every hosted check on the head must pass (`need_success` adds at least one `SUCCESS`); a failed or pending check blocks | Relaxed on a feature PR: the line reads `ok    checks: deferred to the test phase (base dev/vX.Y.Z); hosted: <state>` and never blocks. Hosted state is still printed so a reviewer sees it. Unchanged for every other base |
| `merge_check.py:864` `local_receipt()`; `references/merge-check.md:11` | Lightweight CI's local-receipt mode requires a matching head receipt even when hosted checks pass | Relaxed on a feature PR: the receipt is not required. Unchanged on the release PR |
| `merge_check.py:892` `merge_tree_receipt()`; docstring `:56-63` | The merge-tree gate needs a `checks.py merge-tree` receipt for the current base and head | Relaxed on a feature PR (the test phase tests the merged tree for real). Unchanged on the release PR |
| `references/merge-check.md:23,35` | Every check on the head must have passed; GitHub must report the merge state | Relaxed for checks as above; the merge-state check (conflicts) stays |
| `merge_check.py:126-150` carry, `review_carry.py` | Carry needs hosted checks passed on the final head | Relaxed on a feature PR; unchanged on the release PR |
| `review_route.py:2-11` rounds and stops | Round baselines, the stop rule, the round cap | Unchanged |

### 3.4 `delegate`, `handoff` and the ledger

| Where | Rule today | Integration flow |
| --- | --- | --- |
| `skills/delegate/references/accept.md:3,8`; `ledger.py:694-712` `verified_head()` | `ledger.py finish --outcome accepted` refuses without a passing receipt for the checkout's current head | Relaxed on feature work: a new outcome path, `--verification deferred --release vX.Y.Z`, records the dispatch as accepted with verification owed to that release's test phase. The test phase closes every deferred dispatch of the release (section 4.6) |
| `accept.md:14`; `ledger.py:732-740` `--accept-unverified` | For work with nothing to check, with a reason | Unchanged and kept apart: deferred work has something to check, so it takes the deferred path |
| `skills/delegate/references/dispatch.md:17` | A task merges into its unit's branch after its own tests, rerunning targeted tests after each merge | Relaxed: local merges proceed after `verify`'s diff read; the reruns move to the test phase |
| `skills/handoff/references/brief-template.md:36-38` | "Tests to run": a Level 0 to 4 line, then exact targeted commands | Relaxed: a feature brief writes `Level: deferred (test phase vX.Y.Z)` and lists the test modules the change adds or touches, to be written, not run |
| `skills/handoff/scripts/brief_check.py:69` `test_level_ok()`, `:237` | Requires one `Level: 0` to `Level: 4` line | Change: also accept `Level: deferred (test phase vX.Y.Z)`, only when the brief's base is a release branch and the flow is on |
| `coding-router` "Work, then gate" | A behavior change starts from a genuine red | Relaxed on feature PRs: the red is written, observed in the test phase (decision D3) |

### 3.5 Hooks and limits

| Where | Rule today | Integration flow |
| --- | --- | --- |
| `scripts/proof_nudge.py:1-20`; `.claude-plugin/hooks.json:135-157` (Stop) | One line at the end of a turn that committed a head with no receipt | Relaxed: silent when the flow is on and the checkout's branch is neither the release branch itself nor `main`. Reading the project settings flag is one more local read, recorded in `docs/specs/proof-nudge.md` |
| `docs/specs/heavy-jobs.md:83`; `heavy_run.py:1086` | A job past its maximum run time (default 90 minutes, `heavy_jobs.limits.max_minutes`, 1..720) is stopped with exit 124 | Unchanged; the test phase shards the suite so each shard fits (section 4.2) |
| `.github/workflows/validate.yml:6,155-164` | Every pull request, any base, runs the full suite in four shards | Unchanged by this spec; decision D5 asks whether feature PRs keep it |

### 3.6 Release

| Where | Rule today | Integration flow |
| --- | --- | --- |
| `skills/versioning/SKILL.md:45` | Tag only after required CI and release gates pass on that exact commit | Unchanged |
| `skills/versioning/SKILL.md:25-28` | Drift review before the release; one pull request re-renders every listed diagram | Unchanged, placed after the test phase (section 4.7) |
| `skills/versioning/SKILL.md:32` | A release is two pull requests: the release, then the `-dev` bump | Unchanged; the release PR from the release branch is the first of them |

## 4. The test phase

### 4.1 Before it: tests are written, not run

Feature PRs still add and change tests: a regression test for each runtime fix, a test for each new behavior. Reviewers read them as code (`review-gate` "The impact set" includes covering tests). What moves is the run; section 3 is the full list of runs that move.

### 4.2 Who runs it and how

- **Owner of the phase**: the release coordinator, the session that cut the release branch. It runs the suite and dispatches fixers; it fixes a cluster itself only when `delegate` "Keep or hand off" keeps it.
- **Start**: when every feature PR of the release is merged into the release branch, or when the owner calls it. A feature PR that merges after the start gets a second, shorter pass over the modules it touches.
- **Hosted full suite first**: open the release PR as a draft at once. `validate.yml` runs the full suite in four shards on its head (`scripts/ci_shard.py`), in parallel, outside the local lock and the 90-minute cap. Its result is the authority for "green".
- **Local per-module runs** only to reproduce and cluster: `select_tests.py` lists modules; run them through `heavy_run.py`, at most two per command, as `CLAUDE.md:125` says. A run past the cap (exit 124) is split further and rerun in parts. In 0.4.0 the whole local suite in one command hit the cap; running by module removes that failure.
- **Hosted minutes out or hosted CI unavailable**: run the four shards locally, one at a time through `heavy_run.py run -- python3 scripts/ci_shard.py <n> 4`, each under the cap. Four passing shard receipts at one head count as one full run.

### 4.3 New or pre-existing

For each failing test, run its module at the release branch's merge base with `main` (a clean worktree at that commit):

- fails there too: **pre-existing**. Record it in the release record with the module and test name; it blocks the release PR only when the owner says so (decision D4).
- passes there: **new**. Find the feature PR that broke it: the release branch's first-parent history has one merge commit per feature PR, so `git bisect` over those merges takes about log2(N) runs of one module (four for ten pull requests).

### 4.4 Clusters

Group new failures into **clusters**, one fixer each:

1. Same module and the same failing assertion or exception class at the same top repository frame: one cluster.
2. Clusters bisected to the same feature PR whose modules overlap: merge them.
3. A cluster whose fix would touch files another cluster's fix touches: merge them (one writer per file set).

Each cluster gets a brief with the failing tests as its acceptance criteria, `Level: 1` or `Level: 2`, and the modules to run; `verify` applies in full to fixers.

### 4.5 Dispatch and the one test-fix PR

- Cut `test-fix/vX.Y.Z` from the release branch tip. Each fixer works on a sub-branch of it in its own worktree, up to the repository's parallel limit (`delegate`, default 3), each test through `heavy_run.py`.
- Accepting a fixer follows `delegate` in full: `verify_claim.py` and a passing receipt.
- Merge accepted sub-branches into `test-fix/vX.Y.Z` locally, one at a time, as `dispatch.md:17` does for units.
- Open **one** test-fix PR into the release branch. Its review kinds come from `merge_check.py --kinds` like any other pull request; it needs code and security whenever it changes code. Its checks line is the normal one, since it carries test evidence.
- After it merges, the hosted full suite reruns on the release branch head (the draft release PR picks it up).

### 4.6 Closing deferred dispatches

The green full run at the release head closes every dispatch accepted with `--verification deferred --release vX.Y.Z`: one `ledger.py` command records that head and run as their verification. An open deferred dispatch blocks the release PR (section 5.4).

### 4.7 Docs re-renders last

Diagram re-renders and other docs-only drift fixes (`versioning` drift review) land after the test-fix PR, as one docs-only pull request into the release branch. A render made earlier is redone whenever a fix changes what a diagram shows.

### 4.8 Green before the release PR leaves draft

All of these hold at one release branch head:

1. The hosted full suite passed (or four local shard receipts at that head).
2. `claude plugin validate .` and `check-references.py .` pass.
3. Every new failure is fixed; each pre-existing failure is recorded with the owner's disposition.
4. Every deferred dispatch of the release is closed.
5. The `versioning` drift review is done and its docs-only pull request merged.
6. The release PR's own `merge_check.py` passes with no relaxation (its base is `main`).

## 5. Guard rails

### 5.1 `main` keeps every gate

The release PR's base is `main`, so every rule of section 3 applies to it unchanged: hosted checks green on its head, local-receipt and merge-tree gates where on, carry only under its own rules, and the owner's go to merge (auto-merge applies to the release PR only when the owner turns it on for that release). A tag follows `versioning` (`SKILL.md:45`).

### 5.2 Reviews on every feature PR

Every feature PR and the test-fix PR get the review kinds `merge_check.py --kinds` computes, independence included (`merge_check.py --independent`). The flow relaxes the checks line and leaves every review line as it is. A security review runs on every feature PR whose kinds include it, from an independent family or under the existing same-family fallback rule, and is never moved to the release PR.

### 5.3 Reviewers who fix their own blockers

In 0.4.0 reviewers fixed the blockers they found, which made the fixing family an author family of that pull request (`CLAUDE.md` "Independence"), and the owner set aside the resulting `REWORK` lines. Designed instead:

- A reviewer that fixes its own blockers commits the fix on the feature PR's branch and binds it (`ledger.py bind-head`) like any author.
- A different family, or a higher model, posts the follow-up review that rules on the blocker ids (`CLAUDE.md` "Review rounds"). The review-rounds delta scope keeps it small.
- When no other family has quota, the owner may grant an exception for that pull request, as today; the release PR's coverage check (5.4) still sees the range.

### 5.4 Release PR coverage

The release PR's diff is the whole release, far past the 1,000-line split point (`review-gate` "The change"), and reviewing it whole again repeats every feature review. Instead `merge_check.py` gains a release mode for a base of `main` and a head of `dev/vX.Y.Z`: every non-merge commit in `main..head` must sit in the reviewed range of a merged pull request into the release branch with counted reviews of every kind its files need. Commits outside every such range (direct pushes, base merges that change code) need their own review. With full coverage, the release PR needs one `docs` review of the release record and changelog, plus code and security reviews of any uncovered range. The release mode also blocks on an open deferred dispatch of the release. Decision D2.

### 5.5 What the owner approves

1. Turning the flow on for a repository (`setup`, section 5.6).
2. Each release branch: its name and the specs or pillars it carries, recorded in the release record before the first feature PR.
3. The start of the test phase while a feature PR is still open.
4. The disposition of each pre-existing failure.
5. Any review exception, as today.
6. The release PR merge and the tag.

### 5.6 Switching it on

- **Setting**: one key in the repository's project settings file, `.finolabs/vibecode/settings.json` of the main checkout (the file auto-merge's project scope already uses, `docs/specs/auto-merge.md:32`): `"release_flow": "integration"` or `"per_pr"`; absent means `per_pr`. Every script that reads it (`merge_check.py`, `brief_check.py`, `ledger.py`, `proof_nudge.py`) reads it through `settings.py`, never through `host.md` (owner rule, 10/12/2026: every script-read setting lives in settings.json). An unreadable or unapproved file reads as `per_pr`, so a failure lands on the stricter flow.
- **Branch pattern**: fixed, `dev/v<MAJOR>.<MINOR>.<PATCH>`, and not configurable, so a repository cannot widen the relaxed set by naming.
- **`setup`**: one question in `/setup reviews` with a preview of the rules it relaxes and the ones it keeps (sections 3 and 5.1); the recommended answer is "integration" for a repository that ships multi-pillar releases. `setup` "Check" reports the value and any open release branch.
- **`help`**: a page in `skills/help/references/` for the flow, a line in `map.md`, and the skill pages of `verify`, `review-gate`, `delegate` and `versioning` pointing to it.
- **`update`**: an `upgrades.json` note for the release that ships it: "may act: turn on the integration flow with `/setup reviews`".
- **Rule text**: a paragraph under `CLAUDE.md` "Reviews" and a clause in "Checks before committing", merged before any code, as this repository does for every rule that changes a gate.

Draft rule text for `CLAUDE.md` "Reviews":

> Integration flow (owner decision, 10/12/2026; design in `docs/specs/integration-branch-flow.md`): when the repository's project settings record `"release_flow": "integration"`, a pull request whose base is `dev/vX.Y.Z` is a feature PR. Its review kinds, independence and rounds are those of any pull request. Its tests run in the release's test phase: `merge_check.py` prints its hosted checks and counts them as deferred, and requires no local receipt or merge-tree receipt for it. The release PR from `dev/vX.Y.Z` into `main` passes every gate in full, after a full suite green at its head and every deferred dispatch closed (enforcer: `merge_check.py`).

Draft clause for "Checks before committing":

> On a feature PR under the integration flow, run `claude plugin validate .` and `check-references.py`; the module runs belong to the release's test phase.

## 6. Measure

The claim to confirm next release: less wall time and fewer tokens per merged feature PR than the per-PR flow, with no more defects escaping to `main`.

| Measure | Source today | Gap |
| --- | --- | --- |
| Review rounds per pull request | `merge_gate.rounds`, `merge.review_attempts` (`fnl_metrics.py:166-176`) | none |
| Review tokens per pull request | `review.review_tokens`, summed by `review.pr` (`fnl_metrics.py:162-165`) | implementation tokens per dispatch are not events; read them from the ledger's dispatch records where they carry them, else add an optional `tokens` field to a dispatch event |
| Wall time per pull request | first event naming the `pr` to its `merge` event | events before the pull request exists carry no `pr`; take the `router` or `task` event of the same task id |
| Test time | `heavy_job.run_s`, `wait_s`, `pr` (`fnl_metrics.py:177-180`) | which flow and phase a run belongs to |
| Merge blocks | `merge_gate.reasons`, `passed` | none |
| Release wall time | release branch cut to the tag | not an event; take it from git (the branch's first commit and the tag) |
| Escaped defects | failures found in the test phase per feature PR; fixes after the tag | the test phase's cluster count lives in the release record, not an event |

One new optional field covers the gaps that matter: `flow` (`"integration"` or `"per_pr"`) on `merge_gate`, `merge` and `heavy_job`, plus `phase` (`"test"`) on `heavy_job`. Both are fixed words, metadata only, added through `SCHEMA` and `docs/specs/usage-metrics.md` with a `PRIVACY.md` update.

Baseline: the event files of the 0.3.x releases (per-PR flow) where metrics consent was on. Compare per merged feature PR: median wall time, median review rounds, total review and implementation tokens, and total `heavy_job.run_s`; then the release's wall time, the test phase's cluster count and the test-fix PR's size. Record the comparison in the next release record.

## 7. Open decisions

| # | Decision | Recommended answer |
| --- | --- | --- |
| D1 | Where the switch lives: the project settings file only, or also a user-scope default in `<data root>/settings.json` | Project settings only: the flow is a property of how a repository releases, and one place keeps one source of truth |
| D2 | Release PR reviews: coverage mode (5.4) or a whole re-review split by seam | Coverage mode, plus a docs review of the release record and code and security reviews of any uncovered range |
| D3 | Genuine red on feature PRs: observed before merge, or in the test phase | Test phase: the test is written and reviewed on the feature PR; a test claiming a fix that passes at the merge base in 4.3 is flagged as not red |
| D4 | Pre-existing failures: block the release PR, or record them with a disposition | Record with the owner's disposition per failure; a failure in a module the release touched blocks |
| D5 | The hosted full suite on every feature PR (`validate.yml` runs it on every pull request) | Keep it, informational only: it costs hosted minutes, not tokens, and an early red helps the test phase cluster; drop it per repository when minutes run out |
| D6 | Reviewer-fixed blockers: a second-family follow-up review (5.3), or the fixing reviewer's own follow-up counts on feature PRs because release coverage sees the range | Second-family follow-up: it keeps independence intact where it is checked |
| D7 | `Level: deferred` in briefs: a new token, or `Level: 0` with a reason | New token: it reads true in the brief and lets metrics tell deferred work from work with nothing to test |
