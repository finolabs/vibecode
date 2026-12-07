# Release 0.4.0: scope

Status: draft; scope set by owner decisions 08/12/2026; not yet tagged.

## Why 0.4.0

The next release is 0.4.0, not 0.3.8 (owner decision 08/12/2026). In `CHANGELOG.md` `Unreleased`, breaking changes have accumulated: the removal of the older aliases `ask`, `brb`, `gtg` and `session-hygiene`, and the removal of the `pause` and `restore-point` skills (pull request 468). Under `skills/versioning/SKILL.md` phase-0 rules (`0.y.z`), a breaking change bumps MINOR; compatible changes bump PATCH. The development branch was bumped to `0.4.0-dev`. To deliver a coherent, high-confidence release rather than an incremental patch with broken references, the owner decided that 0.4.0 ships three complete pillars with nothing half-shipped.

## Already merged

The following pull requests have merged into `origin/main` since v0.3.7:

| Pull request | Change |
| --- | --- |
| 463 | Start `0.3.8-dev` on the default branch and record v0.3.7 as released. |
| 464 | Introduce five test levels (0 to 4) in `checks` with brief lint warnings for level 3 and above, and pin companion skill install commands to release tags. |
| 465 | Keep the test level lint linear and its wording consistent across references and tests. |
| 466 | Name the product and what it does in the README header, with links to documentation and the site. |
| 467 | Measure the session-start note against an empty account (~2,400 tokens; 15 skill descriptions, 3 agents, session-start note) with a CI test. |
| 468 | Remove older aliases (`ask`, `brb`, `gtg`, `session-hygiene`) and skills (`pause`, `restore-point`), list skills in two groups, and start `0.4.0-dev`. |
| 469 | Record BenchLM scores (06/12/2026), keep Claude Code first in the code capability order, and add an example assignment matrix diagram to the README. |
| 470 | Spread new runs across a family's installs based on 5-hour quota and open dispatches in the ledger. |
| 471 | Record the run-name gate rule and spec: delegated runs must carry the ledger label in Bash descriptions and log file names. |
| 472 | Replace real install names with synthetic ones (`claudealt`, `claudelite`, `codexalt`, `codexspare`) and enforce with `check-references.py` using SHA-256 digests. |
| 473 | Design specification for one decision matrix (`docs/specs/decision-matrix.md`): unified resolver, catalog, and per-user configuration for helper, model, and effort choices. |
| 475 | Add a worked assignment matrix example (`docs/assignment-matrix-example.md`) and link it from the README. |

Pull request 474 (review rounds spec) is open and being reworked; its inclusion is planned under Pillar D.

## Pillars

The release is structured around three core pillars, plus one conditional candidate that lowers review costs across all work.

### A. Decision matrix (the release's main change)

Unified routing: replace hardcoded model tables, disparate level filters, and fragmented role lookups with one resolver and one per-user `decision-matrix.json`, as specified in `docs/specs/decision-matrix.md`. The code lands in the sequence of pull requests defined in that spec:
1. Dark resolver, schema and parity tests.
2. Consumers and readers on the resolver (legacy state).
3. Guard and pointer cleanup (`tests/test_decision_source.py`).
4. Activate the writer (`matrix_setup.py`, doctor checks, docs).
(Pull request 5, retiring the old authority, is deferred to the release after 0.4.0).

#### Owner answers to open questions (08/12/2026)
- **Q1 Project override:** A repository's approved project settings may override only `implement.*` and `plan` rows, only by reordering or removing candidates the user's file already has, never adding an install or touching `review.*`. Doctor shows the effective grid per repository.
- **Q2 Effort ceiling:** The first-dispatch effort ceiling (capping at `medium` up to level 3) applies to default cells only. A cell the user confirmed runs at its stated effort with `reason-required` and one setup warning.
- **Q3 Codex effort vocabulary:** Map only effort words the installed CLI offers. `codex exec --help` in codex-cli 0.174.0 lists none, so the words are confirmed another way before they enter the catalog.
- **Q4 & Q9 Image generation:** Image generation goes to Antigravity first (the CLI's built-in image generator and the desktop app), then Codex, after a recorded live image run on the current `agy`. Antigravity desktop app uses `model: "app"` and `effort: "app"` with family `unknown`.
- **Q5 Committee default:** The default `committee` cell reproduces today's pair: the coordinator's family plus the advisor pick of another family. A user cell changes the candidates per seat, not the seats.
- **Q6 Evidence classes:** Resolved by part D2: one cohort source per row, highest class first, no averages and no pairwise comparisons.
- **Q7 `CLAUDE.md` wording:** The owner approves the new "Reviews" wording with pull request 2, before it merges.
- **Q8 Release target:** Ships in 0.4.0.

#### Acceptance criteria
- [ ] Parity proof (J3): In state `legacy`, every answer equals the pinned baseline over the generated test set and named differential cases. Converted files in state `matrix` differ only in the five defined classes (J2); quota changes switch `when: "then"` slots as `then` did.
  - *Checked by:* the parity test the spec's part J3 defines, in CI.
- [ ] Guard and lint (G4): Outcome tests prove every consumer routes through the resolver; command builders take model and effort only from resolver lines; `tests/test_decision_source.py` fails on any restated model ID, level-tied effort, or hardcoded routing order outside the allowlist.
  - *Checked by:* CI lint test (`test_decision_source.py`) and adapter boundary tests.
- [ ] End-to-end test (G5): Changing one cell per case in a test `decision-matrix.json` (the first candidate of `review.code` at level 3, separately of `implement.fix` at level 4, and separately of `advisor`) immediately propagates to each corresponding consumer (`review_route.py` row for review, `route_pick.py pick` and `ledger.py start` rank for implementation, and advisor picking for advisor); doctor grid (`decision_matrix.py show`) reflects each change when the writer lands in pull request 4.
  - *Checked by:* the end-to-end test defined in `docs/specs/decision-matrix.md` G5 (`tests/test_decision_matrix_e2e.py`), in CI.
- [ ] Migration and setup conversation (I2, J2, J4): Automated fixture tests prove observable outcomes: `matrix_setup.py convert` generates expected `decision-matrix.json` matching legacy digest without modifying `host.md`; `preview` issues a token binding the payload and `host.md` digest; `apply` requires an explicit yes and matching preview token, rejecting a stale preview; atomic write with backup; fault injection across crash points and invalid backups verifies rollback to backup or state `legacy`; doctor checks report expected status.
  - *Checked by:* Automated unit and fault-injection tests on fixture host configs in CI (pull request 4).
- [ ] Owner configuration verification and migration rehearsal: Rehearsal of `matrix_setup.py convert`, `preview`, `apply`, and `rollback` on a copy of the owner's real host configuration succeeds with matching preview token, unchanged `host.md`, and clean doctor output; then real dispatches on the converted matrix match expected resolver outcomes, recorded before tagging in the verification table below without real install names or machine paths.
  - *Checked by:* Owner manual execution, recorded dispatch log, and completed verification table before tagging.

##### Owner real dispatch verification table

| Case | Parameters | Expected resolver outcome | Observed outcome | Result |
| --- | --- | --- | --- | --- |
| 1. Low-level implementation | `implement.fix` level 1 or 2 | Primary implementation candidate (install, model, capped effort) | to be recorded | pending |
| 2. High-level implementation | `implement.feature` level 4 | Frontier or strong candidate with expected effort | to be recorded | pending |
| 3. Code review | `review.code` level 3 | Review role holder or independent candidate | to be recorded | pending |
| 4. Security review | `review.security` level 3 | Security reviewer or independent candidate | to be recorded | pending |
| 5. Standard advisor | `advisor` level 2 | Advisor role holder (or eligible contrast family) | to be recorded | pending |
| 6. Choose-mode advisor | `advisor.choose` level 4 | Strong-tier candidate with choose tuple (`medium` effort) | to be recorded | pending |
| 7. Planning | `plan` level 5 | Plan role holder or frontier planning candidate | to be recorded | pending |

### B. Applying Anthropic's published vibe-coding lessons

Translate Anthropic's published engineering lessons on agentic workflows and vibe-coding into concrete, enforceable repository practices.

- **Source:** To be named by the owner (open question O1).
- **Method:** A gap analysis table in `docs/specs/vibe-coding-lessons.md`, structured with one row per lesson:
  1. The lesson statement.
  2. The existing rule and its named enforcer, if one exists.
  3. The change needed to close the gap.
- **Enforcer rule:** Only changes with an explicit, named enforcer enter the release: a host setting, a hook, the review gate, or agent judgment explicitly marked advisory. Unenforced rules are excluded.

#### Acceptance criteria
- [ ] Every lesson from the owner-specified source is evaluated in `docs/specs/vibe-coding-lessons.md`.
  - *Checked by:* Review against source document.
- [ ] Every adopted rule specifies its exact enforcer (host setting, hook, review gate, or advisory agent judgment).
  - *Checked by:* the review gate on each pull request that adopts a rule.
- [ ] Required hook, script, or documentation changes are implemented with corresponding automated tests.
  - *Checked by:* CI test suite and `merge_check.py`.

### C. Token cost of using the plugin

Measure the token overhead introduced by the plugin across host environments and establish CI-enforced budget ceilings.

- **Principle:** First measure, then set the target (owner decision 08/12/2026).
- **Baseline measurement:**
  - What loads at session start on Claude Code, Codex, and Antigravity: skill descriptions, agent definitions, session-start notes, and hook stdout, counted the way the existing session-start measurement of pull request 467 counts.
  - What loads during typical task lifecycles: a small bug fix, a delegated code review, and a release pass (skill instructions and references loaded into context).
- **Target setting:** The owner sets maximum token allowances for session start and common tasks based on baseline data.
- **Specification:** Documented in `docs/specs/token-budget.md`.

#### Acceptance criteria
- [ ] Baseline token counts documented for Claude Code, Codex, and Antigravity at session start and during typical tasks.
  - *Checked by:* Benchmark script and measurement record in `docs/specs/token-budget.md`.
- [ ] Owner-approved budget targets established and recorded in the spec.
  - *Checked by:* Owner sign-off on `docs/specs/token-budget.md`.
- [ ] CI test implemented (e.g. `tests/test_token_budget.py`) that fails if any monitored surface or task exceeds its token ceiling.
  - *Checked by:* Automated CI test run.

### D. Review rounds, first slice

This section defines the first slice against the revised spec that must land, not the current branch text of pull request 474 (which predates the 08/12/2026 decisions: §2 lacks decision H, and §§7–8 and 14 still include maker family and design reviews, now deferred to separate specs). Under the settled owner decisions of 08/12/2026: the review gate is a workflow-integrity control and forgery by a process running as the user is out of scope (decision H); after an established first whole review, the relaxed threshold where only Critical and High findings block applies only to narrowed subsequent rounds with a proved baseline, while round 1 and any later whole review retain the round-1 bar (any confirmed finding blocks); security `NEEDS-VALIDATION` findings remain blocking in every round; a later round may review only the change since a baseline that passes the same check as the final marker, else it is a whole review (any base movement means a whole review); a fired per-kind stop stays in force and is shown clearly, without blocking auto-merge; and blocking findings carry IDs that `post_review.py` and `merge_check.py` both reconcile. Maker family and design reviews move to their own specs.

- **Condition:** In 0.4.0 only if its spec merges and its code passes before the scope freeze. It lowers review cost for the other pillars, so it goes first.

#### Acceptance criteria
- [ ] The spec merges to main before the scope freeze.
  - *Checked by:* git history on `origin/main`.
- [ ] Sticky stop display on plateau: Round counts `6 → 4 → 4` trigger and print the per-kind stop at the second `4`; a counted same-head `APPROVE` (an answered approval on the same head commit) continues to display the sticky stop notice in `review_route.py` without adding a merge block in `merge_check.py` (distinguishing an unanswered same-head approval, where `REWORK` remains effective, from a counted approval).
  - *Checked by:* tests of `review_route.py` and `merge_check.py`.
- [ ] Finding ID reconciliation and machine checks: Automated machine checks validate counts and marker linkage (`post_review.py` compares declared finding counts against distinct cited IDs and confirms cited IDs are present; `merge_check.py` confirms comment linkage, answered comment presence, and that an `APPROVE` rules every cited open ID), while ruling on the substance of each open finding remains the reviewer's judgment; an `APPROVE` that fails machine checks or leaves open IDs unruled does not count in `merge_check.py`.
  - *Checked by:* tests of both scripts.
- [ ] A baseline that fails the deciding mode's check, or a base merge, gives a whole review at round 1's threshold.
  - *Checked by:* tests of the packet builder.

## Scope freeze

At the scope freeze date (to be decided, open question O3):
- Every pillar is evaluated against its acceptance criteria.
- **Core pillars required:** Pillars A, B, and C are required for 0.4.0 under the recorded owner scope (lines 7 and 168–169); if any of Pillars A, B, or C has not met all of its acceptance criteria, the release is held until all three are complete (they cannot be dropped).
- **No partial shipment invariant:** No pillar ships in part; every included pillar must satisfy all of its acceptance criteria in full.
- **Pillar D disposition:** Pillar D (review rounds) is conditional: if its spec or code is not complete at the freeze, it does not ship in part; open question O4 decides whether Pillar D holds the release or slips to a subsequent release (O4 is not resolved here). If Pillar D slips, this record is updated to document that it was deferred.

## Release gate

The release gate is split into pre-tag checks on the exact default-branch release commit and post-tag verification of installs from the actual tag (`skills/versioning/SKILL.md:39–40, 56`).

### Pre-tag release gate

Must be completely satisfied on the exact default-branch release commit before tagging `v0.4.0`:

- [ ] **Release pull request:** A dedicated release pull request implements the release steps from `skills/versioning/SKILL.md:27, 34, 46–50` and [CLAUDE.md](../../CLAUDE.md) "Versions":
  - Synchronizes the three plugin manifests (`.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, `.antigravity-plugin/plugin.json`) to top-level version `0.4.0`.
  - Moves all accumulated entries in `CHANGELOG.md` `Unreleased` under a dated `[0.4.0] - YYYY-MM-DD` heading.
  - Writes the `0.4.0` upgrade entry in `skills/update/references/upgrades.json`.
  - Satisfies all pre-commit checks per [CLAUDE.md](../../CLAUDE.md) "Checks before committing": `claude plugin validate .` passes; any changed skill description passes trigger checks; `skills/open-source-review/SKILL.md` passes clean; and touched tests pass via `scripts/select_tests.py` and `scripts/check-references.py`.
  - The subsequent bump to `0.4.1-dev` is kept as a separate follow-up pull request after tagging.
- [ ] **README checklist:** Run the explicit README checklist of `plugin-packaging` (`references/readme.md` and `readme_check.py`) on the release branch; resolve each finding in the release PR or record why not in the release proposal (`skills/versioning/SKILL.md:25–26`).
- [ ] **Full test suite in CI:** `python3 -m unittest discover -s tests` passes completely on the exact default-branch commit (`skills/versioning/SKILL.md:40`, [CLAUDE.md](../../CLAUDE.md) "Checks before committing").
- [ ] **Flaky test resolution:** Known flaky tests fixed or quarantined under an explicit owner decision:
  - `update_check` hook test timing out at 3 s on CI.
  - `test_run_env` process/environment isolation bug.
- [ ] **Prose review:** Run `/writing-for-agents` and `skills/versioning/SKILL.md` over every skill, documentation file, and diagram source.
- [ ] **Drift review:** Complete the drift review table below, checking every surface listed in [CLAUDE.md](../../CLAUDE.md) "Versions" (its paragraph on docs that describe the product) for every pull request merged into 0.4.0.
- [ ] **Navigator check:** Run `navigator` against confirmed anchors (`Outcome` and criteria in `## Work tracking`, Spec Kit specs, and release criteria) to verify the branch is on course with zero unapproved drift.
- [ ] **Open source readiness:** `skills/open-source-review/SKILL.md` passes clean with no private paths, real names, or unapproved links.
- [ ] **Plugin validation:** `claude plugin validate .` passes with zero errors on the release commit.
- [ ] **Owner authorization:** Explicit owner authority to create and push the annotated release tag `v0.4.0` on the exact default-branch commit (`skills/versioning/SKILL.md:40, 56`).

### Post-tag verification

Executed immediately after creating and pushing the annotated tag `v0.4.0` on the default branch:

- [ ] **Tag creation and summary:** Annotated tag `v0.4.0` created on the exact release commit with message `Release v0.4.0` and short summary (`skills/versioning/SKILL.md:39`).
- [ ] **README checklist rerun:** Rerun `readme_check.py` on the exact tagged commit (`skills/versioning/SKILL.md:26`).
- [ ] **Three-host install verification:** Clean install from the published `v0.4.0` tag on Claude Code, Codex, and Antigravity, verifying each host loads the tagged release.
- [ ] **Real upgrade verification:** Verified real upgrade from `v0.3.7` to `v0.4.0` using the published tag release artifact on at least one host via `/update` (or host-specific update procedure), verifying that the `skills/update/references/upgrades.json` entry is presented and applied.
- [ ] **Follow-up actions:** Open separate follow-up PR bumping manifests to `0.4.1-dev`; with explicit owner authority open catalog PR updating pinned tag ref to `v0.4.0`; and invoke `tidy` to record release decisions and lessons (`skills/versioning/SKILL.md:27, 51–52`).

## Drift review

Checked every pull request merged between v0.3.7 and v0.4.0 against the current files. One row per surface listed in [CLAUDE.md](../../CLAUDE.md) "Versions" (its paragraph on docs that describe the product):

| Surface | Result |
| --- | --- |
| README install commands | to do at release |
| README skill table | to do at release |
| README setup table | to do at release |
| README release section and documented release | to do at release |
| README image alt text and diagram sources | to do at release |
| Help pages for affected skills | to do at release |
| Other help pages | to do at release |
| `skills/help/references/map.md` | to do at release |
| `skills/help/references/tips.md` and `troubleshooting.md` | to do at release |
| `skills/setup/references/check.md` | to do at release |
| `skills/update/references/upgrades.json` | to do at release |
| `PRIVACY.md` | to do at release |
| `docs/how-it-compares.md` | to do at release |
| `docs/diagrams/` sources | to do at release |
| Specs index and linked specs | to do at release |
| Changelog | to do at release |
| Plugin manifests and catalog | to do at release |

## Owner decisions

- 08/12/2026: Version 0.4.0: The next release is 0.4.0, not 0.3.8, because breaking removals in `Unreleased` require a MINOR bump under phase-0 SemVer; the release ships three complete pillars with nothing half-shipped.
- 08/12/2026: The three pillars: A. Decision matrix (main change); B. Applying Anthropic's published vibe-coding lessons; C. Token cost of using the plugin; with pillar D (Review rounds, first slice) conditionally included if ready before scope freeze.
- 08/12/2026: Decision matrix answers Q1 to Q9:
  - Q1: Approved project settings may override only `implement.*` and `plan` rows by reordering or removing candidates, never adding an install or touching `review.*`; doctor shows the effective grid per repository.
  - Q2: First-dispatch effort ceiling applies to default cells only; user-confirmed cells run at stated effort with `reason-required` and one setup warning.
  - Q3: Map only effort words the installed CLI offers.
  - Q4 & Q9: Image generation routes to Antigravity first (CLI image generator and desktop app), then Codex, after a recorded live run on current `agy`.
  - Q5: Committee default stays as today: the coordinator's family plus the advisor pick of another family.
  - Q6: Resolved by part D2 (one cohort source per row, highest class first, no averages or pairwise comparisons).
  - Q7: `CLAUDE.md` wording approved with pull request 2.
  - Q8: Decision matrix ships in 0.4.0.
- 08/12/2026: Token cost: first measure the baseline across session start and standard tasks on Claude Code, Codex, and Antigravity, then set owner targets in `docs/specs/token-budget.md`.

## Open questions

- **O1 Source of Anthropic lessons:** The specific document, post, or repository holding Anthropic's published vibe-coding lessons for Pillar B.
- **O2 Token targets:** The target token ceilings for session start and task execution, to be determined after Pillar C baseline measurements.
- **O3 Scope freeze date:** The exact calendar date for freezing scope and evaluating pillar completion.
- **O4 Review rounds inclusion:** Whether Pillar D (review rounds, PR 474) must ship in 0.4.0 or may slip to a subsequent minor or patch release.

## Known follow-ups

None yet beyond the gate items.
