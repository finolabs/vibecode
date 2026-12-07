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
- **Q1 Project override:** A repository's approved project settings may override only `implement.*` and `plan` rows, only by reordering or removing candidates the user's file already has, never adding an install or touching `review.*`. Doctor shows the effective grid per repository, and the G4 guard covers the approved project file (`docs/specs/decision-matrix.md` §O Q1).
- **Q2 Effort ceiling:** The first-dispatch effort ceiling (capping at `medium` up to level 3) applies to default cells only. A cell the user confirmed runs at its stated effort with `reason-required` and one setup warning.
- **Q3 Codex effort vocabulary:** Map only effort words the installed CLI offers. `codex exec --help` in codex-cli 0.174.0 lists none, so the words are confirmed another way before they enter the catalog.
- **Q4 & Q9 Image generation:** Image generation goes to Antigravity first (the CLI's built-in image generator and the desktop app), then Codex, after a recorded live image run on the current `agy`. Antigravity desktop app uses `model: "app"` and `effort: "app"` with family `unknown`.
- **Q5 Committee default:** The default `committee` cell reproduces today's pair: the coordinator's family plus the advisor pick of another family. A user cell changes the candidates per seat, not the seats.
- **Q6 Evidence classes:** Resolved by part D2: one cohort source per row, highest class first, no averages and no pairwise comparisons.
- **Q7 `CLAUDE.md` wording:** The owner approves the new "Reviews" wording with pull request 2, before it merges.
- **Q8 Release target:** Ships in 0.4.0 together with `advisor.goal` as `docs/specs/decision-matrix.md` §O Q8 says, pointing to companion spec `docs/specs/advisor-goal-and-verify.md` (which retires the `navigator` agent).

#### Acceptance criteria
- [ ] Parity proof (J3): In state `legacy`, every answer equals the pinned baseline over the generated test set and named differential cases. Converted files in state `matrix` differ only in the five defined classes (J2); quota changes switch `when: "then"` slots as `then` did.
  - *Checked by:* the parity test the spec's part J3 defines, in CI.
- [ ] Guard and lint (G4): Outcome tests prove every consumer routes through the resolver; command builders take model and effort only from resolver lines; the guard covers the approved project file; `tests/test_decision_source.py` fails on any restated model ID, level-tied effort, or hardcoded routing order outside the allowlist.
  - *Checked by:* CI lint test (`test_decision_source.py`) and adapter boundary tests.
- [ ] End-to-end test (G5): Changing one cell per case in a test `decision-matrix.json` (the first candidate of `review.code` at level 3, separately of `implement.fix` at level 4, and separately of `advisor`) immediately propagates to each corresponding consumer (`review_route.py` row for review, `route_pick.py pick` and `ledger.py start` rank for implementation, and advisor picking for advisor); doctor grid (`decision_matrix.py show`) reflects each change when the writer lands in pull request 4.
  - *Checked by:* the end-to-end test defined in `docs/specs/decision-matrix.md` G5 (`tests/test_decision_matrix_e2e.py`), in CI.
- [ ] Migration and setup conversation (I2, J2, J4): Automated fixture tests prove observable outcomes: `matrix_setup.py convert` generates expected `decision-matrix.json` matching legacy digest without modifying `host.md`; `preview` issues a token binding the payload and `host.md` digest; `apply` requires an explicit yes and matching preview token, rejecting a stale preview; atomic write with backup; fault injection across crash points and invalid backups verifies rollback to backup or state `legacy`; doctor checks report expected status.
  - *Checked by:* Automated unit and fault-injection tests on fixture host configs in CI (pull request 4).
- [ ] Owner configuration verification and migration rehearsal: Rehearsal of `matrix_setup.py convert`, `preview`, `apply`, and `rollback` on a copy of the owner's real host configuration succeeds with matching preview token, unchanged `host.md`, and clean doctor output; then real dispatches match expected resolver outcomes while the converted matrix is active (before rollback or after reactivation), recorded before tagging in the verification table below using synthetic install aliases (`claudealt`, `codexalt`) without machine paths.
  - *Checked by:* Owner manual execution, recorded dispatch log, and completed verification table before tagging.

##### Owner real dispatch verification table

Each verification case states that its expected install alias, model and effort, together with the controlling eligibility and quota state, are written down before the case runs. Comparison runs while the converted matrix is active. Where `docs/specs/decision-matrix.md` §J3 defines a named case with exact outputs, the case points to it.

| Case | Parameters | Expected resolver outcome | Observed outcome | Result |
| --- | --- | --- | --- | --- |
| 1. Low-level implementation | `implement.fix` level 1 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `claudealt claude-sonnet-5-5 medium`, primary eligible, full quota, capped at `medium`) | to be recorded | pending |
| 2. High-level implementation | `implement.feature` level 4 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `claudealt claude-opus-5-5 medium`, primary eligible, full quota) | to be recorded | pending |
| 3. Code review | `review.code` level 3 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `codexalt gpt-6.2-sol medium`, independent candidate eligible, author is `claudealt`) | to be recorded | pending |
| 4. Security review | `review.security` level 3 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `codexalt gpt-6.2-sol medium`, independent candidate eligible, author is `claudealt`) | to be recorded | pending |
| 5. Standard advisor | `advisor` level 2 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `codexalt gpt-6.2-sol medium`, advisor candidate eligible, coordinator is `claudealt`) | to be recorded | pending |
| 6. Choose-mode advisor | `advisor.choose` level 4 | Expected alias, model, effort, eligibility and quota for `advisor.choose` at level 4, read from the owner's converted matrix and recorded before the run. The controlled retry follows the named case in `docs/specs/decision-matrix.md` §J3. | to be recorded | pending |
| 7. Planning | `plan` level 5 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `claudealt claude-opus-5-5 high`, plan candidate eligible, full quota) | to be recorded | pending |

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

Under the settled owner decisions of 08/12/2026 ("Base movement between rounds" and "Workflow-integrity control"), maker family and design reviews move to their own specs. Whether Pillar D ships in 0.4.0 or slips to a subsequent release is governed by open question O4. It lowers review cost for the other pillars, so it goes first. At the scope freeze, O4 decides whether the release holds for Pillar D or defers it to a later release.

#### Acceptance criteria
- [ ] If O4 holds the release, every acceptance criterion and test of `docs/specs/review-rounds.md` as merged (including the finding-id reconciliation tests) must pass before tagging, even when that is after the freeze; if O4 defers it, Pillar D ships in no part of 0.4.0.
  - *Checked by:* git history on `origin/main` and the automated test suite specified in `docs/specs/review-rounds.md` §12.

## Scope freeze

At the scope freeze date (to be decided, open question O3):
- Every pillar is evaluated against its acceptance criteria.
- **Core pillars required:** Pillars A, B, and C are required for 0.4.0 under the recorded owner scope (§§ "Why 0.4.0" and "Owner decisions"); if any of Pillars A, B, or C has not met all of its acceptance criteria, the release is held until all three are complete (they cannot be dropped).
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
- [ ] **README checklist:** Run the explicit README checklist of `plugin-packaging` (`references/readme.md` and `readme_check.py`) on the release branch; resolve each finding in the release PR or record why not in the release proposal, list the owner decisions the checklist leaves open in the proposal, and rerun the full checklist on the exact default-branch release commit (`skills/versioning/SKILL.md:25–26`).
- [ ] **Full test suite in CI:** `python3 -m unittest discover -s tests` passes completely on the exact default-branch commit (`skills/versioning/SKILL.md:40`, [CLAUDE.md](../../CLAUDE.md) "Checks before committing").
- [ ] **Flaky test resolution:** Known flaky tests fixed or quarantined under an explicit owner decision:
  - `update_check` hook test timing out at 3 s on CI.
  - `test_run_env` process/environment isolation bug.
- [ ] **Prose review:** Run `/writing-for-agents` and `skills/versioning/SKILL.md` over every skill, documentation file, and diagram source.
- [ ] **Drift review:** Complete the drift review table below, checking every surface listed in [CLAUDE.md](../../CLAUDE.md) "Versions" (its paragraph on docs that describe the product) for every pull request merged into 0.4.0.
- [ ] **Course check:** Run `/advisor goal` in place of the retired `navigator` agent against confirmed anchors (`Outcome` and criteria in `## Work tracking`, Spec Kit specs, and release criteria) to verify the branch is on course with zero unapproved drift (`docs/specs/advisor-goal-and-verify.md`).
- [ ] **Open source readiness:** `skills/open-source-review/SKILL.md` passes clean with no private paths, real names, or unapproved links.
- [ ] **Plugin validation:** `claude plugin validate .` passes with zero errors on the release commit.
- [ ] **Owner authorization:** Explicit owner authority to create, sign (where signing is configured), and push the annotated release tag `v0.4.0` on the exact default-branch commit (`skills/versioning/SKILL.md:39–40, 56`).

### Post-tag verification

Executed after creating and pushing the tag `v0.4.0` on the default branch (`skills/versioning/SKILL.md:39–40, 56`):

- [ ] **Tag creation and signing:** Annotated tag `v0.4.0` created and pushed on the exact release commit with message `Release v0.4.0` and short summary; signed where signing is configured (`skills/versioning/SKILL.md:39, 56`).
- [ ] **Authorized GitHub release:** With explicit owner authority, publish the GitHub release for `v0.4.0` with release body taken from the dated `[0.4.0]` changelog section (`skills/versioning/SKILL.md:49, 56`).
- [ ] **Three-host tag install verification:** Clean direct install from the published `v0.4.0` tag on Claude Code, Codex, and Antigravity, verifying each host loads the tagged release; direct tag installs run separately from the catalog upgrade.
- [ ] **Catalog follow-up and metadata sync:** With explicit owner authority, open the follow-up pull request in the catalog repository (`finolabs/plugins`), updating pinned tag `ref` to `v0.4.0` and syncing name, description, and keywords with default-branch manifests (`skills/versioning/SKILL.md:51`). Open separate follow-up PR on main bumping manifests to `0.4.1-dev` (`skills/versioning/SKILL.md:27`).
- [ ] **Real upgrade verification:** Verified real upgrade from `v0.3.7` to `v0.4.0` via `/update`. The real upgrade proof runs only after the GitHub release (`skills/update/references/onboarding.md:28–32` and `hosts.md:9, 22`). Antigravity's official upgrade proof may run once the GitHub release is published, without waiting for the catalog pull request, and on Claude Code and Codex the proof stays pending until the owner-authorized catalog pull request lands. Verifies that `skills/update/references/upgrades.json` entry is presented and applied.
- [ ] **Session wrap:** Invoke `tidy` to record release decisions and lessons (`skills/versioning/SKILL.md:52`).

## Drift review

The drift walk is pending (to be checked at release for every pull request merged between v0.3.7 and v0.4.0 against the current files). One row per surface listed in [CLAUDE.md](../../CLAUDE.md) "Versions" (its paragraph on docs that describe the product):

| Surface | Result |
| --- | --- |
| README install commands | pending |
| README skill table | pending |
| README setup table | pending |
| README release section and documented release | pending |
| README image alt text | pending |
| Help pages for affected skills | pending |
| Other help pages | pending |
| `skills/help/references/map.md` | pending |
| `skills/help/references/tips.md` | pending |
| `skills/help/references/troubleshooting.md` | pending |
| `skills/setup/references/check.md` | pending |
| `skills/update/references/upgrades.json` | pending |
| `PRIVACY.md` | pending |
| `docs/how-it-compares.md` | pending |
| `docs/diagrams/` sources | pending |
| Specs index and linked specs | pending |
| Changelog | pending |
| Plugin manifests and catalog | pending |

## Owner decisions

- 08/12/2026: Version 0.4.0: The next release is 0.4.0, not 0.3.8, because breaking removals in `Unreleased` require a MINOR bump under phase-0 SemVer; the release ships three complete pillars with nothing half-shipped.
- 08/12/2026: The three pillars: A. Decision matrix (main change); B. Applying Anthropic's published vibe-coding lessons; C. Token cost of using the plugin; with pillar D (Review rounds, first slice) conditional: open question O4 decides at the scope freeze whether it holds the release or is deferred (see "Scope freeze", Pillar D disposition).
- 08/12/2026: Decision matrix answers Q1 to Q9:
  - Q1: Approved project settings may override only `implement.*` and `plan` rows by reordering or removing candidates, never adding an install or touching `review.*`; doctor shows the effective grid per repository, and guard covers the project file.
  - Q2: First-dispatch effort ceiling applies to default cells only; user-confirmed cells run at stated effort with `reason-required` and one setup warning.
  - Q3: Map only effort words the installed CLI offers.
  - Q4 & Q9: Image generation routes to Antigravity first (CLI image generator and desktop app), then Codex, after a recorded live run on current `agy`.
  - Q5: Committee default stays as today: the coordinator's family plus the advisor pick of another family.
  - Q6: Resolved by part D2 (one cohort source per row, highest class first, no averages or pairwise comparisons).
  - Q7: `CLAUDE.md` wording approved with pull request 2.
  - Q8: Decision matrix ships in 0.4.0 together with `advisor.goal` (`docs/specs/decision-matrix.md` §O, `docs/specs/advisor-goal-and-verify.md`).
- 08/12/2026: Token cost: first measure the baseline across session start and standard tasks on Claude Code, Codex, and Antigravity, then set owner targets in `docs/specs/token-budget.md`.

## Open questions

- **O1 Source of Anthropic lessons:** The specific document, post, or repository holding Anthropic's published vibe-coding lessons for Pillar B.
- **O2 Token targets:** The target token ceilings for session start and task execution, to be determined after Pillar C baseline measurements.
- **O3 Scope freeze date:** The exact calendar date for freezing scope and evaluating pillar completion.
- **O4 Review rounds inclusion:** Whether Pillar D (review rounds, PR 483) must ship in 0.4.0 or may slip to a subsequent minor or patch release.

## Known follow-ups

None yet beyond the gate items.
