# Release 0.4.0: scope

Status: draft; scope and plan set by owner decisions 08/12/2026; not yet tagged.

## Why 0.4.0

The next release is 0.4.0, not 0.3.8 (owner decision 08/12/2026). The 0.4.0 changelog records these breaking changes: the removal of the older aliases `ask`, `brb`, `gtg` and `session-hygiene`, and the removal of the `pause` and `restore-point` skills (pull request 468). Under `skills/versioning/SKILL.md` phase-0 rules (`0.y.z`), a breaking change bumps MINOR; compatible changes bump PATCH. The development branch was bumped to `0.4.0-dev`. To deliver a coherent, high-confidence release rather than an incremental patch with broken references, the owner decided that 0.4.0 ships complete pillars with nothing half-shipped.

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
| 476 | Record this release scope (`docs/specs/release-0.4.0.md`). |
| 477 | Use the declared hook timeout in the update-check startup test. |
| 478 | Record the owner's answers Q1 to Q9 in the decision matrix spec. |
| 481 | Stop installed packages from shadowing the test fixtures, and isolate `tests/test_run_env.py` from the host configuration. |
| 482 | Measure the token baseline for Pillar C (`docs/specs/token-budget.md`). |
| 483 | Review rounds first slice spec (`docs/specs/review-rounds.md`), with maker family and design review split into draft specs of their own (Pillar D). |

## Pillars

The release is structured around six required pillars (owner decision 08/12/2026: Pillar D ships in 0.4.0; owner decision 08/12/2026: Pillar E ships in 0.4.0; owner decision 08/12/2026: Pillar F ships in 0.4.0).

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
- Owner configuration verification: real use replaces the standalone migration rehearsal (owner decision, 12/12/2026). Dispatch observations are recorded below.

##### Owner real dispatch verification table

Each verification case states that its expected install alias, model and effort, together with the controlling eligibility and quota state, are written down before the case runs. Comparison runs while the converted matrix is active. Where `docs/specs/decision-matrix.md` §J3 defines a named case with exact outputs, the case points to it. The 12–13 December repository ledger confirms accepted runs in cases 1 and 5–7. The pre-run quota and eligibility comparison remains open.

| Case | Parameters | Expected resolver outcome | Observed outcome | Result |
| --- | --- | --- | --- | --- |
| 1. Low-level implementation | `implement.fix` level 1 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `claudealt claude-sonnet-5-5 medium`, primary eligible, full quota, capped at `medium`) | Gateway install `claudealt`, `auto/coding:fast`, accepted in 11 turns and 122 seconds; 78 tests and a passing receipt at `2520c05e`. An earlier stale-brief run recorded an error with a notional spend cap. | accepted run recorded; pre-run quota and route comparison unverified |
| 2. High-level implementation | `implement.feature` level 4 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `claudealt claude-opus-5-5 medium`, primary eligible, full quota) | 11 accepted level-4 implementation runs used Codex at high effort. Their start records do not identify the feature shape. | exact case pending |
| 3. Code review | `review.code` level 3 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `codexalt gpt-6.2-sol medium`, independent candidate eligible, author is `claudealt`) | No accepted level-3 review in the 12–13 December repository ledger sample. | pending |
| 4. Security review | `review.security` level 3 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `codexalt gpt-6.2-sol medium`, independent candidate eligible, author is `claudealt`) | No accepted level-3 review in the 12–13 December repository ledger sample. | pending |
| 5. Standard advisor | `advisor` level 2 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `codexalt gpt-6.2-sol medium`, advisor candidate eligible, coordinator is `claudealt`) | Default `codex`, `gpt-6.1-terra`, medium, accepted. The reported model matches the start. | accepted run recorded |
| 6. Choose-mode advisor | `advisor.choose` level 4 | Expected alias, model, effort, eligibility and quota for `advisor.choose` at level 4, read from the owner's converted matrix and recorded before the run. The controlled retry follows the named case in `docs/specs/decision-matrix.md` §J3. | Default `codex`, `gpt-6.2-sol`, medium, accepted on the choose route. The reported model matches the start. | accepted run recorded; controlled retry unverified |
| 7. Planning | `plan` level 5 | Expected alias, model, effort, eligibility and quota recorded before run (e.g. `claudealt claude-opus-5-5 high`, plan candidate eligible, full quota) | Default `codex`, `gpt-6.2-sol`, high, accepted on the plan route. The reported model matches the start. | accepted run recorded |

### B. Applying Anthropic's published vibe-coding lessons

Translate Anthropic's published engineering lessons on agentic workflows and vibe-coding into concrete, enforceable repository practices.

- **Source:** Anthropic's own published Claude Code best-practices documentation and engineering posts on agentic coding; the coordinator names each page in the gap table (owner decision 08/12/2026: no owner-named source).
- **Method:** A gap analysis table in `docs/specs/vibe-coding-lessons.md`, structured with one row per lesson:
  1. The lesson statement.
  2. The existing rule and its named enforcer, if one exists.
  3. The change needed to close the gap.
- **Enforcer rule:** Only changes with an explicit, named enforcer enter the release: a host setting, a hook, the review gate, or agent judgment explicitly marked advisory. Unenforced rules are excluded.

#### Acceptance criteria
- [ ] Every lesson from the sources named in the gap table is evaluated in `docs/specs/vibe-coding-lessons.md`.
  - *Checked by:* #487 evaluates every lesson of its pinned source inventory (113 lesson IDs in 85 rows) in `docs/specs/vibe-coding-lessons.md`. The box stays open until the live-page re-sweep listed in "Known follow-ups" confirms the live pages add no lesson beyond that inventory.
- [x] Every adopted rule specifies its exact enforcer (host setting, hook, review gate, or advisory agent judgment).
  - *Checked by:* the review gate on each pull request that adopts a rule; each adopted item names its enforcer, approved by an independent review (#500, #501, #502, #504).
- [ ] Required hook, script, or documentation changes are implemented with corresponding automated tests.
  - *Checked by:* #500 ships unit tests (`tests/test_brief_check.py`, `tests/test_run_hygiene.py`), green in CI. The model evals of #501, #502 and #504 have not been run, so this box stays open until they pass.

### C. Token cost of using the plugin

Measure the token overhead introduced by the plugin across host environments and establish CI-enforced budget ceilings.

- **Principle:** First measure, then set the target (owner decision 08/12/2026).
- **Baseline measurement:**
  - What loads at session start on Claude Code, Codex, and Antigravity: skill descriptions, agent definitions, session-start notes, and hook stdout, counted the way the existing session-start measurement of pull request 467 counts.
  - What loads during typical task lifecycles: a small bug fix, a delegated code review, and a release pass (skill instructions and references loaded into context).
- **Target setting:** Each ceiling is the measured baseline plus 10% headroom (owner decision 08/12/2026); raising one is a visible number change in a pull request.
- **Specification:** Documented in `docs/specs/token-budget.md`.

#### Acceptance criteria
- [x] Baseline token counts documented for Claude Code, Codex, and Antigravity at session start and during typical tasks.
  - *Checked by:* the recorded tables in `docs/specs/token-budget.md` (Claude Code, Codex and Antigravity session-start subtotals and the three task scenarios), measured as characters ÷ 4; `tests/test_token_budget.py` applies the same counting method to enforce the ceilings.
- [x] Ceilings (baseline plus 10%) recorded in `docs/specs/token-budget.md`.
  - *Checked by:* the review gate on the pull request that adds them; `docs/specs/token-budget.md` records every baseline and its ceiling (the plus-10% rule, with the re-measured exceptions in "Targets"), and `tests/test_token_budget.py` asserts those ceilings.
- [x] CI test implemented (e.g. `tests/test_token_budget.py`) that fails if any monitored surface or task exceeds its token ceiling.
  - *Checked by:* Automated CI test run; `tests/test_token_budget.py` (#495, re-baselined in #495 and #512).

### D. Review rounds, first slice

Under the settled owner decisions of 08/12/2026 ("Base movement between rounds" and "Workflow-integrity control"), maker family and design reviews move to their own specs. Pillar D ships in 0.4.0 and holds the release until it is complete (owner decision 08/12/2026, answering O4). Its code changes `review_route.py` and `merge_check.py`, which Pillar A's second pull request also changes, so it starts after that pull request merges (see "Plan").

#### Acceptance criteria
- [ ] Every acceptance criterion and test of `docs/specs/review-rounds.md` as merged (including the finding-id reconciliation tests) passes before tagging.
  - *Checked by:* git history on `origin/main` and the automated test suite specified in `docs/specs/review-rounds.md` §12.

### E. Machine settings out of host.md

Machine-read configuration moves out of the canonical `host.md` into one schema-checked, versioned `settings.json` under the data root (owner decision 08/12/2026), as specified in `docs/specs/settings-file.md`. It moves existing keys only: no new setting or behaviour, and one new field, the time the quota settings last changed, which replaces the modification time of `host.md` as the reference for quota fallback evidence once converted. `## Assignment matrix` is not part of it: it moves to `decision-matrix.json` under Pillar A. The migration is one way (owner decision 08/12/2026): on the user's yes after a preview, `setup` moves the machine sections out of `host.md` into the settings file in one locked step, with a backup of `host.md` and any existing settings file, and leaves a fixed `## Machine settings` marker: `host.md` with the marker is written first and the data root's `settings.json` second, so a crash between the two leaves the install converted with every opt-in off, and every later settings write first restores a missing marker under the same lock, so the converted state never rests on the settings file alone; from then on the settings file is the only source, and a section that appears in `host.md` again is read by nothing and reported by doctor as stale. Conversion reproduces today's answers wherever the sections are unambiguous Markdown and one stored value expresses every view; anything else is reported `not converted` and the whole conversion writes nothing until the user fixes it. A missing, invalid or unsupported settings file, or an area absent from it, leaves its opt-ins and consents off; only an explicit rollback, whose preview names every consent key it would turn on, returns to `host.md`. There is no mixed-version support: an older plugin reads the converted `host.md` as not set up. The one exception (owner decision 08/12/2026, E7): an older plugin reads project progress on, its missing-section default, so the update note asks the user to update the plugin on every host before converting. 0.4.0 keeps the legacy parsing of `host.md` for installs that have not converted, and a new install starts with a prose-only `host.md`; retiring the legacy reader is deferred to the release after 0.4.0. The code lands in the sequence that spec's part 10 defines: a dark reader in legacy-only mode with parity tests; readers moved area by area, still reading `host.md` only; the `CLAUDE.md` and `PRIVACY.md` wording; activation with writers, conversion and the data-root relocation entry and lock; docs.

#### Acceptance criteria
- [ ] Parity proof: in state `legacy` every typed getter of `settings.py` returns the answer or exception class of the reader at baseline `e5cec10ec54d2daccfdc0655384c5fe80c1fb515`, for each of today's views, over every fixture host config (including `Fix-now cap: 1001`, a quota agent without a confirmed executable, 65 `Heavy command` lines, afk retired lines and the snapshot fence case), and after `convert` every getter in state `settings` returns the same answer while `host.md` keeps the marker and its other lines unchanged; a section a legacy reader rejects, whose boundaries the legacy reader and Markdown's fences or comments see differently, whose views no one stored value reproduces (including a weekly floor outside the executable view), or that would exceed the size cap, is reported `not converted: <area> <class>`, and the conversion writes nothing and leaves `host.md` byte-identical.
  - *Checked by:* `tests/test_settings_parity.py` in CI (`docs/specs/settings-file.md` part 8.3).
- [ ] Fail-closed after conversion: on a converted install, a missing, invalid or unsupported settings file, an area absent from it, or a lost `host.md` or marker never turns an opt-in or consent key on (on, converted, off, then each failure), and a moved section written back into `host.md` (on or off) changes no answer and is reported as stale; only a rollback whose preview names the key restores it; the baseline readers on a converted `host.md` answer every opt-in and consent key off. Each hook that reads a moved key keeps its present answer on a missing, unreadable, unsafe (mode other than 0600, judged on the descriptor read), oversized or invalid settings file, within its time bound, and adds no write or output; the quota hook's rate-limit marker, the heavy-job gate's denial event, the compaction stop's mark and the afk stop hook's session mark keep today's order and conditions on valid and error paths.
  - *Checked by:* `tests/test_settings_hooks.py` and `tests/test_settings_states.py` in CI.
- [ ] Conversion and writers: every write is one transaction under the data root lock with one preview whose token covers every byte it writes except the quota change time, which is set at apply at microsecond precision (a quota reading counts as fallback evidence only when measured strictly after it, tested with a reading taken while a preview waits and one earlier in the same second), and no write without a matching token; conversion backs up `host.md` and any existing settings file, writes `host.md` without the moved sections and with the marker first, then the settings file; every settings write restores a missing marker first; an update backs up the settings file first; with auto-merge on in `host.md`, a crash at each conversion step, then off set through the writer, then the settings file lost, reads auto-merge off, also when the marker was removed before the off write; rollback previews the answers it restores and refuses without a target; each file old or new after a crash at any step, and never an area answered from `host.md` after conversion; a live afk lease survives conversion (same settings digest and notices); a data-root move holds the source lock through pointer publication, keeps every effective setting and rollback target, and refuses a settings file the reader would refuse (mode other than 0600, wrong owner or type, symlink, content that fails `check`, also after a mode change since the preview), with concurrent-write and refused-file tests; Pillar A's discovery reads the same settings snapshot in both migration orders, and its preview token binds the effective settings it depends on, with a stale-preview test in both orders (`matrix_setup.py migrate` invalidates a conversion preview; a JSON-only matrix `apply` does not).
  - *Checked by:* `tests/test_settings_setup.py` fault injection, relocation and concurrent-write cases, the afk digest case of the parity test and the both-orders discovery and stale-preview tests, in CI.
- [ ] Rule text: the `CLAUDE.md` texts listed in `docs/specs/settings-file.md` part 9.1 are reworded with the owner's approval and the `PRIVACY.md` sections of part 9.2 updated before the JSON read path is turned on; until then readers run in legacy-only mode and never open the settings file.
  - *Checked by:* git history on `origin/main` (the rule pull request E3 merges before the activation pull request E4), the legacy-only test in CI and the review gate.
- Owner migration verification: real use replaces the standalone before-and-after rehearsal (owner decision, 12/12/2026). Synthetic conversion and rollback parity remain separate checks.
- [ ] Implementation checks: every item in `docs/specs/settings-file.md` part 13 ("Implementation checks") is closed by the pull request it names, with the test it names.
  - *Checked by:* the review gate on that pull request.

### F. Delegation throughput: routing from code and testing once per layer

Added by owner decision 08/12/2026, as an exception to "New work found on the way goes to the next release". Two findings of the 0.4.0 work itself slowed every delegated pull request: coordinators picked models by hand (Claude Fable at level 1 with `--reason user-choice`), and every test ran three times per pull request (the delegate, the coordinator again, then hosted CI) while `heavy_run.py` refused inside the shared sandbox, so delegates could not test at all.

- **F1 Routing from code.** The agent, install and model of every delegated run come from `route_pick.py` (reviews: `review_route.py`), never from the coordinator's own pick. The source of truth is `docs/specs/routing-resolver.md` decision 11 (owner decision, 08/12/2026, which replaced the advisory rank decision). Two checks are separate. First, unconditionally: `ledger.py start` requires `--level` on every start of every kind, with or without an assignment matrix, so a start without it is refused by the argument parser before any ledger write. Second, only with a usable assignment matrix: `ledger.py start` refuses, before any ledger write, a dispatch outside the routed survivors, a valid matrix with no eligible survivor and a failed routing query; a later survivor is accepted and recorded at its rank. With no assignment matrix there is no ranking, so a start that carries `--level` is allowed unranked (decision 11); an invalid matrix or an unreadable host config refuses. For a review, `ledger.py start` enforces two things from two sources: `review_route.py` assigns the reviewing family and, when a pinned higher model keeps the review, the exact install and model of that assignment; for every other review, `ledger.py` derives the effective review kind with `review_route.py` and checks the install and model against the survivors of `route_pick.py` for that kind. For every wrapper launch `delegate_env.py` requires an unused start named by `FNL_DISPATCH_ID` for the headless agent and its exact install, and checks the model where the runner takes one. `--reason user-choice` records a reason and overrides nothing (another model goes through the assignment matrix in `setup`). For new runs of a family, installs keep matrix line order, not the remaining 5-hour quota (the owner's one-install-per-family rule): `route_pick.py` offers the first eligible install in that order after plan and pinned review role precedence, so the role holder of a plan or of a review whose line pins a model goes first even when it is a later line.
- **F2 Testing once per layer.** A delegate writes a failing test first and turns it green on the modules it touches. The delegate's single local run and matching receipt are the acceptance evidence, and the coordinator does not rerun those tests locally. A spec's integrated check (the owner rehearsals, the verification table) runs once after its last pull request lands. Testing only at the end of a spec is not adopted: defects in a stacked pull request can propagate. The 09/12/2026 [throughput decision](review-merge-throughput.md) replaces the 08/12/2026 hosted-evidence requirement for Pillar F. Hosted CI is optional and never required by Lightweight CI. Existing forge protections are separate and unchanged. F2 leaves `merge_check.py` unchanged; the throughput implementation separately wires its exact-head and merge-tree receipt handling. Every local test run goes through the heavy-job lock, which serialises runs machine-wide under the load limit; a running review or delegated run no longer blocks a test by itself. Light targeted tests go through the lock too. The lock covers local runs only: the hosted CI command is unchanged. F2 changes these live surfaces. Code: the launch path in `skills/checks/scripts/checks.py` that runs a light stored check through `run_light` outside the lock, which instead runs it through the lock; and the receipt path, so that the delegate's own run writes the verification receipt that `ledger.py finish` checks at acceptance, keyed to the exact dispatch, checkout and current head, which `ledger.py` keeps checking as it does today. That run takes one of two paths. With an approved check list, the delegate runs `checks.py run --dispatch <id>` on the clean committed checkout with the whole approved list. With no approved check list, the delegate runs the brief's tests itself through `skills/checks/scripts/verify_claim.py`, which F2 changes to launch each brief test through the heavy-job lock instead of directly, and the `verify` receipt it writes through `record.py` is the evidence (`record.py` writes receipts and runs no test). On both paths the coordinator's `verify_claim.py` rerun is retired from acceptance: the coordinator reads the delegate's receipt and report and runs no test. Instructions that say otherwise: `rules/AGENTS.md`, the `session_start.py` text, `coding-router` part 4, `checks` "Accepting someone else's work" and its procedure in `skills/checks/references/accepting.md` (the coordinator's `verify_claim.py` run and "Without a list, `verify_claim.py` over the brief's tests writes it"), the light-check passage in `skills/checks/references/checks.md` (a light check "runs directly: it never waits for the lock", the output `(light, outside the heavy-job lock)` and the enforcer line "running only approved light checks outside it"), and its light-test text in `skills/checks/SKILL.md` (the stored-check line "light checks (outside the heavy-job lock)" and the "Heavy jobs" line "Light targeted runs may overlap and skip the lock and the load gate"), the light-test passage "A light targeted test ... skips the lock and the load gate" in the "Heavy-job lock" section of [`skills/delegate/references/dispatch.md`](../../skills/delegate/references/dispatch.md), `delegate` `references/accept.md`, and the "Test scope" and "Memory gates" entries in `docs/specs/heavy-jobs.md`, whose two passages F2 reverses: the coordinator that "starts no test while a review or delegated run it started is active" and then "runs its own checks" after accepting, and "Light targeted tests ... skip the lock and the load gate". [CLAUDE.md](../../CLAUDE.md) "Checks before committing" stays as it is: only the modules `select_tests.py` lists, at most two per command, and the full suite in CI and before a release tag.
- **F3 `heavy_run.py` inside the shared sandbox.** The lock reads memory pressure in a way the generated `srt` policy allows (or a fallback reading that never counts an unreadable reading as healthy for the heavy classes), and a plain two-module `unittest` command gets its own memory minimum sized from measured peak RSS; Docker, databases, browsers and builds keep `Memory minimum GB`. The kernel pressure state that the "Memory gates" entry of `docs/specs/heavy-jobs.md` names (`kern.memorystatus_vm_pressure_level`) stays the authoritative source: F3 lets the generated `srt` policy allow that same read. If an equivalent reading ships instead, the F3 pull request changes, in that spec, the "Memory gates" entry and the poll line that adds `sysctl -n kern.memorystatus_vm_pressure_level` to each poll, so that both name the new reading. Either way the heavy classes keep the rule that an unreadable pressure or swap-out reading waits and restarts the window and never counts as a pass, and the existing 60-second stability window is unchanged.
- **F4 Route by exact coordinator install.** Owner decision, 08/12/2026. Only the coordinator's exact install is its own host. Match both family and install: the default if the session sets no config folder, otherwise the install whose recorded Claude config folder or Codex home matches the session's. Every other install, including a named install of the coordinator's own family, is a dispatch: run `ledger.py start` with the picked agent, install and model, then run `delegate_env.py` for that install. `route_pick.py pick` appends `self` only to the matching candidate line. `--coordinator-install <label>` names a non-default coordinator install explicitly. Omit it for the coordinator family's default install. The picker takes the coordinator family recorded on this machine unless the caller passes `--coordinator <family>`; a caller whose session runs in another family passes that flag. The picker does not read environment variables to infer the install, and no other line or candidate ordering changes. A caller that cannot tell which install it runs as does not treat any line as `self`: it dispatches through `ledger.py start` and `delegate_env.py`. The picker and `skills/delegate/references/route.md` merged with #497. Outstanding F4 work: `skills/help/references/skills/delegate.md` explains the exact-install rule but does not yet tell the caller to pass `--coordinator <family>` when its session runs in another family, nor to never infer `self` for an install it cannot identify (omitting `--coordinator-install` still marks the default candidate); a docs pull request adds both.

#### Acceptance criteria
- [x] F1: a start without `--level` writes no ledger line and exits non-zero, both with a usable matrix and with no matrix; with a usable matrix, a start outside the routed survivors, with no eligible survivor or with routing failing writes no ledger line and exits non-zero; a later survivor is accepted at its rank; with no matrix a start with `--level` is accepted unranked, and with an invalid matrix it is refused; a review start of a family other than the one `review_route.py` assigns is refused, a pinned higher-model review start with another install or model is refused, and an unpinned review start whose install or model is outside the `route_pick.py` survivors of the effective kind is refused; `delegate_env.py` refuses an install or model mismatch and a missing or closed dispatch id for a covered run, while the quota and context probes still run; same-family installs keep line order, and a plan or pinned review role holder on a later line goes first.
  - *Checked by:* `tests/test_ledger.py`, `tests/test_route_pick.py`, `tests/test_delegate_env.py` in CI; the F1 pull request adds to `tests/test_ledger.py` a start without `--level` against a usable-matrix fixture (today's test at `tests/test_ledger.py` covers only the no-matrix case) and asserts no ledger line on each; the requirement holds whatever the matrix because `ledger.py`'s parser requires `--level` before any routing. The probes are not launched through `ledger.py start` or `delegate_env.py`, so they keep running with no dispatch id: the quota probe's entry point `skills/delegate/scripts/quota_probe.py read --family <family>` is checked by `tests/test_quota_on_demand.py`, and the context probe's entry point `skills/tidy/scripts/context_snapshot.py probe` by `tests/test_context_probe.py`, both in CI and unchanged.
- [x] F2: a light local test is admitted through the heavy-job lock: a light stored check run by `checks.py run` takes the lock (a held lock makes it wait and report the holder), and no launch path in `checks.py` runs a test outside it.
  - *Checked by:* `tests/test_checks.py` in CI.
- [x] F2: the delegate's single test run yields the receipt the coordinator accepts, on both paths. With an approved list: after one `checks.py run --dispatch <id>` on the clean committed delegated checkout, `ledger.py finish` accepts the dispatch. With no approved list: after one `verify_claim.py` run by the delegate over the brief's tests, `ledger.py finish` accepts the dispatch. On each path the test counts the test launches (one per listed check or brief test, none at acceptance) and asserts that each launch held the heavy-job lock; a missing receipt, a receipt of another dispatch or checkout, a receipt for an older head and a checkout changed since the run are each refused.
  - *Checked by:* `tests/test_ledger.py`, `tests/test_checks.py` and `tests/test_verify_claim.py` in CI.
- [x] F2: the listed instruction surfaces, `skills/verify/SKILL.md`, `skills/delegate/references/dispatch.md` and `docs/specs/heavy-jobs.md` included, match that behavior: no rerun of a delegate's tests before acceptance, no wait on an active review or delegated run before a test, no local test outside the lock; each spec's integrated check is named once, after its last pull request; the hosted CI command and the [CLAUDE.md](../../CLAUDE.md) targeted-test limits (listed modules only, two per command, the full suite in CI and before a tag) are unchanged.
  - *Checked by:* the review gate on the F2 pull request, against the two behavioral checks above. Ticked by the F2 implementation; the review gate confirms it.
- [x] F2: a matching local receipt proves the approved checks with no hosted run required and no coordinator rerun. Missing or non-matching local evidence is BLOCKED for Lightweight CI. Existing hosted check handling stays unchanged in F2.
  - *Checked by:* F2's `ledger.py finish` fixtures on both local receipt paths above, and the throughput spec's separate `merge_check.py` receipt fixtures. `tests/test_merge_check_hosted.py` remains unchanged in F2.
- [ ] F3: the two-module `unittest` memory minimum is derived from measured peak RSS: the pull request records the peak resident memory of representative two-module runs from this repository's test suite (how it was measured, the largest value, the margin added) and the threshold that follows from it, which lies below `Memory minimum GB`.
  - *Checked by:* the review gate on the F3 pull request, which compares the recorded measurement with the default it sets.
- [x] F3: with a synthetic free-memory reading between the new two-module minimum and `Memory minimum GB` and pressure otherwise healthy, `heavy_run.py` admits a two-module `unittest` command while a heavy-class command (Docker, database, browser or build) still waits; an unreadable reading still blocks the heavy classes.
  - *Checked by:* `tests/test_heavy_run.py` in CI.
- [ ] F3: release triage records delegated two-module and batch runs under `srt` on 12/12/2026. Record the `srt` version, exit status, admission line and memory class from the matching output before closing this check.
- [x] F4: With synthetic default and named installs, the picker marks only the exact coordinator install and moves the marker when the flag changes it. Tests verify the rest of the output stays byte-for-byte the same (`tests/test_route_pick.py`).
- [ ] F4: The delegate contracts and help distinguish keeping work from dispatching to a different install of the same family, tell the caller to pass `--coordinator <family>` when the session's family differs from the recorded one, and never infer `self` for an install the caller cannot identify.
  - *Checked by:* the review gate on the F4 help pull request, after it lands on `origin/main`, which confirms on both surfaces, `skills/delegate/references/route.md` and `skills/help/references/skills/delegate.md`, that they state the same three points in matching wording. Until then this criterion stays open: the merged help states the first point only.

### G. Coordinating host takeover

The owner approved user-directed takeover and multi-repository handoff on 12/12/2026. See [Coordinating host takeover](host-takeover.md) for milestone saves, the advisory holder record, save-all requests and selective takeover. Live host verification is pending. In real use on 12/12/2026, `ledger.py start` printed the low-quota save reminder, and the saved handover was read back with `latest`. A live takeover by another host remains unverified.

## Completion

There is no scope freeze date (owner decision 08/12/2026, answering O3). 0.4.0 ships when all six pillars and the separately scoped [review and merge throughput design](review-merge-throughput.md) meet their acceptance criteria. No pillar ships in part. The owner added throughput on 09/12/2026, with Lightweight CI and a local merge-tree preflight, no merge queue, and an off-by-default setup writer alongside the read-only doctor. New work found on the way goes to the next release.

## Plan

Five lanes run in parallel, within the delegation slots; heavy test runs still go one at a time through the heavy-job lock. Each pull request is written by one family and reviewed by another.

| Lane | Order | Waits on |
| --- | --- | --- |
| 1. Pillar A | A1 dark resolver, schema and parity tests; A2 consumers on the resolver; A3 guard and pointer cleanup; A4 the writer, doctor checks and docs | each step on the one before |
| 2. Pillars B and C | B1 gap table `docs/specs/vibe-coding-lessons.md`; B2 onward one small pull request per adopted gap; C `tests/test_token_budget.py` with the ceilings | B2 on B1; C on nothing |
| 3. Pillar D | D2 the Reviews rule text in `CLAUDE.md`; D3 the first-slice code with its tests and help | D2 on the owner's approval of its wording; D3 on D2 and A2 |
| 4. Pillar E | E1 dark reader `settings.py` in legacy-only mode, schema and parity tests; E2a, E2b, E2c readers moved area by area, still legacy-only; E3 the `CLAUDE.md` and `PRIVACY.md` wording; E4 activation: writers, one-way conversion, doctor, and the data-root relocation entry and source lock; E5 docs (`docs/specs/settings-file.md` part 10) | E2 on E1; E2c (agents, reach, review posting, reviews: `review_config.py`, `run_choice.py`, `review_route.py`, `session_start.py`, `matrix_setup.py`, `merge_check.py`) on A2, because both change those scripts; whichever of E2b, E2c and A4 merges last wires Pillar A's discovery inputs (installs, reach, quota installs) to the settings getters and binds their effective answers in A4's preview token; E3 on the owner's approval of its wording; E4 on E2, E3 and that wiring; E5 on E4 and A3 |
| 5. Pillar F | Merged inputs: F1 routing from code (#493) and F4 the exact coordinator install (#497). Remaining: F3 `heavy_run.py` in the shared sandbox; F2 the testing-once-per-layer changes; the F4 help update | F3 on nothing; F2 on F3, so a delegate can produce its own test receipt; the F4 help update on nothing |

The throughput work follows its [implementation order and proof](review-merge-throughput.md#implementation-order-and-proof), sharing the routing and F2 receipt seams and landing the scoped rule before the settings writer. It adds no dispatch capacity.

The owner's part: approve the [CLAUDE.md](../../CLAUDE.md) "Reviews" wording of A2 (Q7) and of D2, approve the rule wording of E3, record the Pillar A and Pillar E real-use evidence and fill the Pillar A verification table, and give the go to tag.

## Release gate

The release gate is split into pre-tag checks on the exact default-branch release commit and post-tag verification of installs from the actual tag (`skills/versioning/SKILL.md:39–40, 56`).

### F3. Unit test admission under the shared sandbox

The direct one- or two-module unittest form uses a 0.5 GiB free-memory floor by default. Discovery in any letter case uses heavy admission. Runtime enforcement replaces the acknowledged limitation that a repository can change the work behind a module name. The wrapper samples the child process group's total RSS at launch and every 15 seconds. A reading above `Unit test memory ceiling GB` (default 2 GiB), or an unreadable sample for a live group, stops the group with SIGTERM and SIGKILL after 10 seconds if needed. The wrapper exits 125 and names the ceiling. Both unit-tier limits come from the canonical `## Heavy jobs` section.

**Measurement attempt, 2026-12-08.** The prescribed outer wrapper waited 40 minutes to run `python3 -m unittest tests.test_heavy_run tests.test_checkup` on macOS and exited 75 before launch. Its last reading was 2.6 GiB free against its 4.0 GiB minimum. No peak RSS was measured. The 0.5 GiB floor and 2 GiB ceiling remain provisional pending a measured run. Completion of this pair under the generated sandbox remains open.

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
  - `update_check` hook test timing out at 3 s on CI (fix merged in pull request 477; confirm on CI).
  - `test_run_env` process/environment isolation bug (fix merged in pull request 481; confirm on CI).
- [ ] **Prose review:** Run `/writing-for-agents` and `skills/versioning/SKILL.md` over every skill, documentation file, and diagram source.
- [ ] **Drift review:** Complete the drift review table below, checking every surface listed in [CLAUDE.md](../../CLAUDE.md) "Versions" (its paragraph on docs that describe the product) for every pull request merged into 0.4.0.
- [ ] **Course check:** Run `/advisor goal` in place of the retired `navigator` agent against confirmed anchors (`Outcome` and criteria in `## Work tracking`, Spec Kit specs, and release criteria) to verify the branch is on course with zero unapproved drift (`docs/specs/advisor-goal-and-verify.md`), and answer its completeness question for every backlog item of this release: met with evidence, not met, or deferred by the owner (owner request, 12/12/2026). It runs last, on the final head, before the owner is asked to merge.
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

The drift walk was completed on 12/12/2026 against `dev/v0.4.0` at `1d910126`, for the 87 pull requests merged into the 0.4.0 line since v0.3.7 (463 to 562, every one of the 62 merged to `main` included), with the release bump in the same change. One row per surface listed in [CLAUDE.md](../../CLAUDE.md) "Versions" (its paragraph on docs that describe the product), plus the diagram sources under its paragraph on diagrams:

| Surface | Result |
| --- | --- |
| README install commands | Checked the Claude Code and Codex catalog commands and every tag pin; fixed: the Antigravity and skills.sh pins move from `v0.3.7` to `v0.4.0` (five places). The catalog commands are current; the catalog's own ref moves after the tag. |
| README skill table | Checked against the 20 skill folders (15 model-invoked, 5 user-only at that head, superseded by the second walk below), the removals and the `verify` rename (468, 541), `/advisor goal`, grid mode (545), review rounds and multi-kind posting (530, 552), worker mode (535) and the two groups; current. |
| README setup table | Checked the 11 features against `setup`'s argument hint and `references/features/` (`release` from 553, `verify` from 541); fixed: the setup commands line now names `/setup rollback` beside `/setup convert` (537, 549). |
| README release section and documented release | Fixed: added the Release 0.4.0 bullets (removals and rename, decision matrix, settings file, review evidence and rounds, tests once per layer, other changes) and set the documented release to 0.4.0 with `main` moving to `0.4.1-dev`. The "Measured in use" subsection is added in a separate change. |
| README image alt text | Checked every alt text; current except the request-to-merge alt ("picks an agent from the assignment matrix") and the two afk alts (no pre-lease check and interview, 522), which change with their diagrams in the diagram pull request (see the diagram row). |
| Help pages for affected skills | Checked the pages of every skill a merged pull request changed; fixed: `review-gate.md` now says a review dispatch finishes with `--actual-model` and counts for the reported model (529), and `update.md` names the 0.4.0 settings conversion offer (549). `verify`, `setup`, `ui-review-gate`, `afk`, `advisor`, `status`, `tidy`, `delegate`, `coding-router`, `handoff` and `commit-messages` are current. |
| Other help pages | Checked `start.md`, `contents.md`, `explain.md`, `plain-language.md` and `plain-terms.md` for removed or renamed names and the setup order; current. |
| `skills/help/references/map.md` | Checked that every script added since v0.3.7 is listed and that the removed names and their replacements are stated; current. |
| `skills/help/references/tips.md` | Checked for removed names, the conversion tip and the compaction bands; current. |
| `skills/help/references/troubleshooting.md` | Checked the settings, decision matrix, navigator retirement and review routing rows; current. |
| `skills/setup/references/check.md` | Checked the feature list, I14 names, worker mode and the hooks that run on their own; fixed: the auto gate and heavy-job gate reports now read the canonical machine settings (`settings.json` once converted, else `host.md`) instead of `host.md` only (537, 549). |
| `skills/update/references/upgrades.json` | The 0.4.0 entry was written by the feature pull requests (20 items); fixed: the auto gate note reads the canonical settings, the test level note points to `verify`, and one `0.4.0/stricter-dispatch` note covers enforced routing (493), `--actual-model` review evidence (529) and the worker brief rules (535). 21 items, all parsed; the release scenario stays within its token ceiling. |
| `PRIVACY.md` | Checked the sections for every new stored file (test batches and baselines, verification receipts, worker mode, hook launch, event drain, UI grid, light slots, settings backups, matrix drift offers); fixed: `checks.py merge-tree`'s private temporary folder and its `merge-<head>.json` receipt are now described (536). |
| `docs/how-it-compares.md` | Checked against the decision matrix, verify rename and afk start check; fixed: the scheduled runs line names the decision matrix and the machine settings beside the lease and the ledger. |
| `docs/diagrams/` sources | Open, for the release's diagram pull request (text read only, no render): `request-to-merge` (and its README alt) says the assignment matrix picks the agent, where the resolver over the decision matrix now does (529); `skills-architecture`'s setup box says "add: assignment matrix" and names neither `convert` nor `release` (537, 553); `afk-mechanism` and `away-decision-sequence` (and their alts) omit `/afk start`'s blocker check and interview before the lease (522). The later walks record additional open rows. |
| Specs index and linked specs | Checked that every spec is indexed with a valid status; fixed: the index rows of the decision matrix, settings file and review scope specs, and the settings file spec's own Status, no longer say "spec only" or "in review". Left: this record's Status stays draft until the tag, and its "Already merged" table covers 463 to 483 only (a scope record, not product drift). |
| Changelog | Fixed: `Unreleased` moved to `[0.4.0] - 2026-12-12` with an empty `Unreleased` and the compare links; stale entries corrected (the settings rule entry's "no behaviour change", `/setup checks` to `/setup verify`, light slots shown by `heavy_run.py status`, the decision matrix design entry's "spec only", the auto gate reading the canonical machine settings). |
| Plugin manifests and catalog | Fixed: the three manifests' top-level version is `0.4.0`. Descriptions match the Claude Code catalog entry (15 skills, 5 commands, about 2,300 tokens at that head, superseded by the second walk below); neither catalog pins a version here, and the `finolabs/plugins` ref moves to `v0.4.0` after the tag. |

### Status report drift (12/12/2026)

| Surface | Result |
| --- | --- |
| README skill and setup tables | Status reports repository progress in chat and can start when asked. Metrics setup covers consent, retention and the Antigravity hook. Project setup covers ledger and task-file settings. |
| README release section and image alt text | The release section describes the replacement. The old screenshot is unlinked, and the skills architecture alt no longer says commands refresh the dashboard. |
| Help pages, start, map, tips and troubleshooting | Status and the start page describe the chat report. The map lists the report reader and usage commands. Review help describes event recording, and troubleshooting covers missing report sources and missing usage events. The UI review tip describes product dashboards. |
| Setup Check and feature references | Describe the project progress preference, approved project settings and the remaining metrics consent and Antigravity hook. The snapshot and project label prompts are retired. |
| Privacy, security, contributing and comparison | Describe the read-only report and current usage recording, consent and purge. The load guard remains documented. |
| Upgrade notes and changelog | Describe the breaking removal, the new report and how to remove old files. |
| Specs index and earlier dashboard specs | Mark the page as removed in 0.4.0 while keeping the design record. |
| Plugin and Claude Code marketplace descriptions | Closed in this checkout. The three manifests and the Claude Code marketplace entry count 16 model-invoked skills and 4 user-only commands after the marketplace correction below. |
| [`skills-architecture-light.html`](../diagrams/skills-architecture-light.html) | Open for the diagram pull request. The `status` node shows Now and Overview tabs, repositories and quota pools. Show a repository progress report in chat and that the agent can start it. |
| [`skills-architecture-dark.html`](../diagrams/skills-architecture-dark.html) | Open for the diagram pull request. The `status` node has the same retired tabs and quota pools. Apply the same update for the dark variant. |

The [chat template](../../skills/status/references/report.md) and the [usage commands](../../skills/status/scripts/usage.py) are delivered by the companion implementation changes.

### Final drift (12/12/2026)

Reviewed the first-parent changes from `1d910126` through `42cfb29a` (pull requests 563–570 and the deferred-receipt correction). The table describes the checked-out release. Diagram rows are open for the diagram pull request. For each pair, apply the listed replacements to the diagram text, accessible description and any corresponding README alt text.

| Surface | Result |
| --- | --- |
| README install commands | Checked the Claude Code and Codex catalog commands and the Antigravity and skills.sh release pins. The release pins already name `v0.4.0`. Catalog publication is a separate release step. |
| README skill table | Checked the skill folders and invocation flags against the 16 model-invoked skills and 4 user-only commands. The `status` row already describes the chat report and automatic invocation on progress questions. |
| README setup table | Checked `scan`, `instructions`, `doctor`, `release`, project and metrics against the procedures and setup readers. The existing table covers the surviving features and the command list includes the separate setup actions. |
| README release section | Added the Codex frontier default and saved-list behavior in `/setup scan`, advice on closing work and preparing releases, the cross-install instruction check and the batch parallelism and default receipt rule. The measured-use text already states the sample starts on 1 November. The linked metrics table now labels dates covered, so W44's 1 November is understood as a partial week and W50 ends on 12 December. |
| README image alt text | Checked the published image references, including the measured-use chart and the removed dashboard. Alt text that describes a drifted diagram is listed below for the same pull request as its replacement render. |
| Help for `setup` | Checked that scan proposes model IDs for unconfirmed lists (or an explicit refresh), for user confirmation. Added other-install instruction findings and the default-versus-explicit deferred-receipt rule. |
| Help for `status` | Checked the chat report, missing sources, open PRs and dispatches, and separately confirmed purge against `status_report.py`, the report template and `usage.py`. The help already describes the replacement. |
| Help for `delegate` | Checked `run --batch`, `--jobs`, `--together` and serial heavy work. Corrected the light-slot count and load threshold to say they are defaults. |
| Help for `advisor` | Checked the distinction between proportion and completeness. Clarified that the release completeness question applies with or without a spec. |
| Help for `coding-router` | Replaced the generic milestone course check with the completeness question before closing a story, spec or release. |
| Help for `versioning` | Checked its backlog-first instruction against `versioning` and the advisor's evidence, dated deferrals and pre-tag decision. The help already names the release preparation trigger. |
| Help for `verify` | Checked checkpoint tests, ready-point batches and receipts. The reserved page still omits the default/no-receipt fallback and the distinction between light parallel and heavy serial batches. |
| Help for `review-gate` | Checked multi-kind posting, carry, failure summaries and deferred checks. The reserved page states the absent-key case. Where it describes hosted substitution, the condition applies to the deferred-receipt path. |
| Help for `update` | Checked its upgrade entry point and conversion offer. The 0.4.0 data file supplies the dashboard removal and purge guidance. |
| Help for `afk` and `handoff` | Updated the shared registry listing and the takeover survey to name the recorded host and install. |
| Other help pages | Checked start, contents, explain and plain-language/terms for the retired skills and dashboard. Start and contents already lead to the chat report. |
| `skills/help/references/map.md` | Checked report and usage commands, scan, setup paths and retired names. Fixed the batch work split and negative receipt evidence, and added the completeness triggers. |
| `skills/help/references/tips.md` | Added the story/spec and release completeness question beside the proportion question. The UI review example describes a product dashboard. |
| `skills/help/references/troubleshooting.md` | Added a remedy for the doctor row on other installs' instructions. The missing report and usage source rows already describe current behavior. |
| `skills/setup/references/check.md` | Checked the automatic hooks against the manifests, including removal of the dashboard refresh. The current auto gate also reads Bash for branch and worktree starts and skips Monitor. Corrected `heavy_jobs.gate.enabled`, listed the light limits and described the other-install instruction row. Checked the I14 current names and command-only matching against the scanner. |
| `skills/update/references/upgrades.json` | Checked the conversion, retired names, dashboard purge and deferred receipts. The reserved receipt note states the explicit-`on` rule. It could distinguish absent from explicit `off` when a head has a batch receipt. |
| `PRIVACY.md` | Checked the opt-in usage and separate purge, retired snapshot and project labels, report reads, batch outputs and baseline storage. Documented combined parallel results and worker batch negative evidence. Corrected the heavy-gate keys. |
| `docs/how-it-compares.md` | Checked routing, chat progress, verification and away behavior against the skills. Added ready-point and release proof, and corrected the current-queue idle rule for the away stop hook. |
| Plugin manifests and marketplaces | All three manifest versions are `0.4.0` and their descriptions match 16/4 and about 2,400 startup tokens. Matched the local Claude Code marketplace description to them. The local Codex marketplace has no count description. |
| Specs index and linked specs | Marked the chat report implemented, removed the stale code-pending qualifier from review scope and fixed its batch invocation. Updated the current level-5 review pin in the decision-matrix spec and the worker spec's distinction between batch negative evidence and reusable exact-command runs. |
| Changelog | Checked the published 0.4.0 entries for model defaults and quota parsing, chat status, instruction checks, advisor completeness and parallel batching. The reserved older batch entry still describes a single admission and lock without qualifying it as serial. |
| Deferred-test integration | Read `merge_check.py`'s default/no-receipt fall-through and the normal hosted/local checks path. Explicit `on` enters the deferred-receipt path; approved hosted CI can substitute, while failing or running hosted checks still hold it. The protected files stay with the companion change. |
| Shared repository registry | Updated the two specs, coordinator procedures, help map, privacy notice and 0.4.0 changelog for install labels and desktop messaging IDs. The registry is still an unpublished version 1, with no upgrade step. The diagrams do not describe the coordinator fields. |
| afk mechanism ([light](../diagrams/afk-mechanism-light.html), [dark](../diagrams/afk-mechanism-dark.html)) | Open. The setup boxes omit the registry. Start omits repository ticks and blocker preflight. Scope the lease, hooks and merge gate to ticked repositories. |
| Away decision sequence ([light](../diagrams/away-decision-sequence-light.html), [dark](../diagrams/away-decision-sequence-dark.html)) | Open. Start omits coordinator replies and the grouped interview before the lease. Show each queue and answers before its coordinator wakes, then the host goal and Claude Code loop. |
| [`request-to-merge-light.html`](../diagrams/request-to-merge-light.html) | Replace “assignment matrix picks the agent” with “resolver picks the install, model and effort” (decision matrix, with legacy assignment fallback). Replace “requires a passing receipt for head” / “else it goes back to implementer” with “checks worker proof for this head; sends missing required proof back”. Show deferred test evidence at the ready point and add “completeness check of the release backlog” before “tag and publish on your yes”. |
| [`request-to-merge-dark.html`](../diagrams/request-to-merge-dark.html) | Replace “assignment matrix picks the agent” with “resolver picks the install, model and effort”; replace the unconditional passing-receipt and return labels with “checks worker proof for this head; sends missing required proof back”, show deferred ready-point evidence and add the release backlog completeness check before the tag. |
| [`skills-architecture-light.html`](../diagrams/skills-architecture-light.html) | Move `status` out of “YOU TYPE THESE” into the skills that agents can also load. Replace “Now tab & overview” and “repos · quota pools” with “repository progress in chat” and “tasks · open PRs · delegated runs”. Replace “add: assignment matrix” with “delegation: decision matrix”; add “convert · release” to setup. Replace “contracts · tracking” with “contracts · tracking · other installs”; add “completeness at story/spec close and release preparation” to `advisor goal` and “light batches in parallel; heavy batches serial” to verification. |
| [`skills-architecture-dark.html`](../diagrams/skills-architecture-dark.html) | Move `status` out of “YOU TYPE THESE”; replace “Now tab & overview” and “repos · quota pools” with “repository progress in chat” and “tasks · open PRs · delegated runs”. Replace “add: assignment matrix” with “delegation: decision matrix”; add “convert · release” to setup and “other installs” to setup instructions. Add the completeness milestones to `advisor goal` and parallel light/serial heavy batches to verification. |
| [`settings-scopes-light.html`](../diagrams/settings-scopes-light.html) | In project `settings.json`, drop “label” and add “parallel-caps · auto-merge · deferred-tests · hosted-ci”. Replace “task choice · push and pull requests”, “merge · trusted authors · folders” and “limits · decide · deploy targets · skill repository” with “third-party instructions · default-branch guard”. Replace “a repository may set its own limits” with “a repository may override the two away guards”. Replace user-scope “afk choices + lease limits” with “away guards · apps · lease hours”. |
| [`settings-scopes-dark.html`](../diagrams/settings-scopes-dark.html) | Drop “label” from project settings; add “parallel-caps · auto-merge · deferred-tests · hosted-ci”. Replace the three old afk override lines with “third-party instructions · default-branch guard”, “a repository may set its own limits” with “a repository may override the two away guards”, and “afk choices + lease limits” with “away guards · apps · lease hours”. |
| [`task-lifecycle-light.html`](../diagrams/task-lifecycle-light.html) | Move “advisor goal check” from “Merged” to “Before closing the story or spec: completeness”; add “Before preparing a tag: release backlog completeness”, with or without a spec. Extend “targeted set” / “Proof” to show independent light modules in parallel, dependent modules together and deferred tests at the ready point or release branch. Preserve the existing proportion-check labels for review stops and the rework limit. |
| [`task-lifecycle-dark.html`](../diagrams/task-lifecycle-dark.html) | Move “advisor goal check” out of “Merged” to story/spec close and release preparation (completeness); show parallel light tests, dependent tests together and deferred ready-point/release tests in “Proof”. Keep the proportion-check labels on review stops and the rework limit. |
| [`delegation-sequence-light.html`](../diagrams/delegation-sequence-light.html) | Qualify “accept worker’s receipt, else back to implementer” and “no passing receipt at the head → refused” with the deferred acceptance path and ready-point batch. Replace “markers name the head” and the enforcement footer’s unconditional current-head rule with “approval at the head or eligible unchanged-base-merge carry”. In steps 12/14 say “post_review.py: post required kind(s)” and replace “both review the new head” with “required kinds rule on blockers; use a delta in qualifying later rounds”. |
| [`delegation-sequence-dark.html`](../diagrams/delegation-sequence-dark.html) | Add deferred acceptance and the ready-point batch to steps 7/8. Change “markers name the head” and the footer to “approval at the head or eligible unchanged-base-merge carry”. In steps 12/14 say “post_review.py: post required kind(s)”; replace “both review the new head” with blocker rulings and the qualifying delta round. |
| [`host-vs-vibecode-light.html`](../diagrams/host-vs-vibecode-light.html) | Replace “requires a passing receipt at the head” in `verify` with “checks head-bound evidence; deferred tests run at the ready point”. |
| [`host-vs-vibecode-dark.html`](../diagrams/host-vs-vibecode-dark.html) | Replace the `verify` label “requires a passing receipt at the head” with “checks head-bound evidence; deferred tests run at the ready point”. |
| Other diagram sources | Read both `assignment-matrix` variants (still valid as a legacy example) and both `session-health` variants. No change needed for this release delta. |

### Coordinating host takeover drift (12/12/2026)

| Surface | Result |
| --- | --- |
| `session-health` (light and dark) | Open for the diagram pull request. Add milestone and low-quota saves alongside the compaction loop, and show how a replacement host reads the handover and records the takeover. Update the matching README alt text with the renders. |
| `skills-architecture` (light and dark) | Open for the diagram pull request. Add coordinator takeover to the handoff node. |
| `session-health` and `skills-architecture` (light and dark), multi-repository handoff | Open for the diagram pull request. Show user-triggered save requests, the shared registry, and the read-only survey and user selection before takeover. |

### Delegated cleanup drift (12/12/2026)

| Surface | Result |
| --- | --- |
| `delegation-sequence` (light and dark) | Open for the diagram pull request. Show the coordinator following `tidy` cleanup after merge. `ledger.py` checks and removes eligible worktrees, and the coordinator archives eligible sessions and reports what stayed. Update the matching README alt text with the renders. |

### Rule reach, Bash auto gate and shared handoff drift (13/12/2026)

| Surface | Result |
| --- | --- |
| `request-to-merge` (both themes) | Open for the diagram pull request. Show the search for the unit's open integration branch and the keep-or-hand-off decision before the first write. |
| `task-lifecycle` (both themes) | Open for the diagram pull request. Show one keep-or-hand-off decision per task in auto mode and the search for the integration branch before the first write. |
| `delegation-sequence` (both themes) | Open for the diagram pull request. Show one draft pull request per unit before its tasks, local integration of task branches, and review at readiness. |
| `skills-architecture` (both themes) | Open for the diagram pull request. Show the shared `repositories.json` registry for afk and handoff, plus the read-only repository survey and selective takeover. |
| `host-vs-vibecode` (both themes) | Open for the diagram pull request. Show the opt-in Claude Code auto gate receiving file writes and lexical Bash branch/worktree starts. The per-task routing decision remains advisory. |
| README renders and alt text | Open for the diagram pull request. Replace the light and dark renders for the five diagrams above and update their README alt text alongside them. |

## Owner decisions

- 08/12/2026: Version 0.4.0: The next release is 0.4.0, not 0.3.8, because breaking removals in `Unreleased` require a MINOR bump under phase-0 SemVer; the release ships complete pillars with nothing half-shipped.
- 08/12/2026: The pillars: A. Decision matrix (main change); B. Applying Anthropic's published vibe-coding lessons; C. Token cost of using the plugin; D. Review rounds, first slice.
- 08/12/2026: Decision matrix answers Q1 to Q9:
  - Q1: Approved project settings may override only `implement.*` and `plan` rows by reordering or removing candidates, never adding an install or touching `review.*`; doctor shows the effective grid per repository, and guard covers the project file.
  - Q2: First-dispatch effort ceiling applies to default cells only; user-confirmed cells run at stated effort with `reason-required` and one setup warning.
  - Q3: Map only effort words the installed CLI offers.
  - Q4 & Q9: Image generation routes to Antigravity first (CLI image generator and desktop app), then Codex, after a recorded live run on current `agy`.
  - Q5: Committee default stays as today: the coordinator's family plus the advisor pick of another family.
  - Q6: Resolved by part D2 (one cohort source per row, highest class first, no averages or pairwise comparisons).
  - Q7: `CLAUDE.md` wording approved with pull request 2.
  - Q8: Decision matrix ships in 0.4.0 together with `advisor.goal` (`docs/specs/decision-matrix.md` §O, `docs/specs/advisor-goal-and-verify.md`).
- 08/12/2026: Token cost: first measure the baseline across session start and standard tasks on Claude Code, Codex, and Antigravity, then set targets in `docs/specs/token-budget.md` (settled by O2 below).

- 08/12/2026: Pillar E, machine settings out of `host.md`: machine-read configuration moves into a structured JSON file with a schema and a version, and `host.md` stays prose for the host agent only; it ships in 0.4.0, follows the migration pattern of the decision matrix (legacy reader, conversion after a preview and the user's yes that never edits `host.md` before a later retire step, parity proof per reader), and leaves `## Assignment matrix` to Pillar A's `decision-matrix.json` (`docs/specs/settings-file.md`).

- 08/12/2026: Pillar E migration is one way, replacing the clause above that conversion never edits `host.md` before a retire step: on the user's yes after a preview, `setup` moves the converted sections out of `host.md` into the data root's `settings.json` in one locked step with a backup of both files; the settings file is then the only source; no mixed-version support; a missing, invalid or unsupported settings file, or a converted area absent from it, means off for every opt-in and consent key; returning to `host.md` is only an explicit rollback whose preview names every consent key it would turn on; retiring the legacy reader stays for the release after 0.4.0 (`docs/specs/settings-file.md` decision E5).

- 08/12/2026: Pillar F joins 0.4.0 (owner, "làm luôn trong v0.4.0"): the agent and model of every delegated run come from code; tests run once per layer (the delegate's red-then-green run plus hosted CI, no coordinator rerun, one integrated check per spec; the hosted-evidence requirement was superseded on 09/12/2026) through the heavy-job lock, not blocked by a running review or delegated run; `heavy_run.py` works inside the shared sandbox.
- 09/12/2026: The owner adds [review and merge throughput](review-merge-throughput.md) to 0.4.0 and settles Q1–Q7. Lightweight CI counts local receipts without required hosted evidence and checks the merge-tree before the plugin merges where configured. The setup writer is off by default and requires the scoped rule before code.

- 08/12/2026, answering the open questions: O1, the coordinator takes Anthropic's own published Claude Code best-practices documentation and engineering posts as Pillar B's source; O2, each token ceiling is the baseline plus 10%; O3, no scope freeze date, the release ships when every pillar is complete; O4, Pillar D ships in 0.4.0 and holds the release.

- 12/12/2026: Security support for 0.3.x ends when 0.4.0 ships. Upgrade to 0.4.x.
- 12/12/2026: Real use replaces the standalone Pillar A and E migration rehearsals.

## Open questions

None.

## Known follow-ups

| Item | Release 0.4.0 disposition |
| --- | --- |
| Run-name gate | Rule and spec ship. The denying hook is deferred. |
| Bash auto gate | Ships. The release triage records a live Claude Code 2.1.346 check: a quoted command passed, a multiline start with redirection and a pipe was denied once, and the next start passed. Code Mode remains unverified. |
| Review scope I2 and I9 | Deferred verification debt and release coverage checks do not ship. The ready-point test receipt and its merge check ship. |
| Throughput parts C/D and F | The C/D pilots and unwired part F producers do not ship. Lightweight CI and opt-in local merge-tree checks ship. |
| Shared sandbox on Linux | Deferred until live policy proof. |
| Reused-session task trigger | No fresh session-start trigger for a task received by message. The per-task routing rule ships. |
| Machine settings over 256 KiB | Still refused. |

- Item G: trim `delegate/references/heavy-jobs.md`, `review-gate/references/convergence.md` and `ui-review-gate/SKILL.md` toward their earlier budgets, and re-measure drifted scenario baselines ("delegated code review" measures about 510 above its recorded total on main at 09/12/2026, 147 when #512 measured it; "small fix" about 79).
- `tests/test_token_budget.py`: compare startup handlers by count and matcher, not as a set; require `SCENARIOS` and `CONDITIONAL_CEILINGS` nonempty; return a synthetic account record instead of the real lookup; run the hook child with `-S`.
- The baseline reproduction instructions in `docs/specs/token-budget.md` (code review of #512): point its pinned-checkout instructions at the re-measured exceptions in "Targets".
- Pillar B evals: prompts may penalize a clarifying turn (#501), scaffolds do not isolate Git hooks (#501, #502), a stronger negative fixture for #502 (its negative case should implement the edge case but omit its proof), and `tests/test_eval_graders.py` does not catch a two-document `case.yaml`.
- `brief_check.py` accepts an unfilled bracket placeholder and lacks fenced marker and label tests (#500).
- Pillar B lessons: re-check the four named live pages for lessons added since the #487 inventory, for example deciding whether a hook failure should block the action.
- Pillar B evals: run the eval cases of #501, #502 and #504, and check the third B criterion when they pass.
- Hook launch: Codex, and any host without an exec-form hook launch, keeps a shell launch for its hooks as a recorded host limit (owner decision, 09/12/2026). Revisit when the host documents an argument-list launch.
- Review carry: shipped in #524, not deferred. `review_route.py` now walks verified base merges before the first verdict too, and a binding on such a merge is ignored. The newest non-exempt head still needs its own binding, as before.
- Review and merge throughput (`docs/specs/review-merge-throughput.md`, #513; on main, not yet on this branch): merge-queue support, extra review lanes and batching, and a new token collector are out of scope for 0.4.0, which ships Lightweight CI and a local merge-tree preflight where configured.
- Throughput part G writer: the opt-in setup writer for the up-to-date branch requirement and its `CLAUDE.md` rule move to after 0.4.0 (owner decision, 10/12/2026). 0.4.0 ships the read-only doctor and the BEHIND explanation in `merge_check.py` only; the writer stays unmerged on branch `claude/rt-g-branch-policy` (31c13578), and its rule must merge before it. Also open: the part F producers not wired in #542 (A split counts, C/D receipt and budget proof, G strict/BEHIND in `merge_check.py`, E admission wait, review token usage) and part A reviewer eval fixtures.
- Shared sandbox on Linux stays refused until a recorded Linux run proves the policy.
- Ledger: when `delegate` is installed, `/status` runs the read-only `ledger.py stale` preview on every report and keeps an empty preview silent.
- Ledger size: the open-dispatch nudge reads at most 4 MiB of the ledger and says nothing past it, and the run-name gate has the same 4 MiB limit specified in `CLAUDE.md`; read the ledger's tail or rotate it instead of raising each bound.
- A reused session that receives a new task by message gets no fresh session-start trigger; 0.4.0 fixes the routing text only.
- Low findings of the #506 code review, unresolved in the UI review gate files: `visual-evidence.md` allows "an accessible reference", which could read as permission to fetch a URL (suggested: a reference the user supplied), and an OS screenshot of a native app can capture unrelated windows (suggested: capture only the app window); `PRIVACY.md` does not say that captures go to the reviewing provider as model context; the help, `how-it-compares.md` and `check.md` surfaces were not stated as untouched in the PR.
