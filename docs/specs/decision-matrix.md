# Decision matrix: one table for every helper, model and effort choice

Status: implemented; pull requests 2 to 4 landed for 0.4.0; the owner closed the remaining pull request 5 on 28/12/2026, with later routing rules in this spec covering the 5-hour preference and implementation and review quota thresholds.

This spec replaces, once its code lands, the routing parts of [assignment-matrix.md](assignment-matrix.md), [matrix-models.md](matrix-models.md) and [plan-kind.md](plan-kind.md), and the per-line choice of [higher-model-reviews.md](higher-model-reviews.md) part F. It keeps the quota decision of [routing-resolver.md](routing-resolver.md), the review kinds of [review-kinds.md](review-kinds.md) and the install names of [codex-installs.md](codex-installs.md). The independence rules of [docs/rules/reviews.md](../rules/reviews.md) "Independence" keep their meaning; part E8 says which family a review counts for, and the owner approves the new wording together with pull request 2 before that pull request merges (owner decision 08/12/2026, Q7).

## A. Why

Which helper, model and effort a dispatch uses is decided in at least five places that drift apart (part C lists every one):

1. `## Assignment matrix` in the host config: per-helper lines with levels, work types, a model, `models` rules and roles. The only order is line order.
2. `MATRIX` in `run_choice.py` (kind, family, level to model and effort), copied by hand into `delegate` [`references/models.md`](../../skills/delegate/references/models.md) "Matrix" ("this table must match").
3. Constants in code: the first-dispatch effort ceiling, the Fable and Mythos level floor, the visual-work rule at level 3, the transcription rule, the planning order, `FORMS` in `review_route.py`.
4. Two entry scripts with their own filters: `route_pick.py`, and `review_route.py`, whose `review_states` filters review families by the matrix line's implementation levels and adds the higher-model logic.
5. Prose in `route.md`, `models.md`, `grade.md` and the `advisor` references that agents apply by judgment.

Observed failures (owner, 07/12/2026):

- A review-role holder is excluded from reviews of level 1-2 work because its implementation levels are 3-5 (`review_route.review_states`).
- A Claude install behind a model gateway is routed with model ids the gateway does not serve: where its line pins nothing for a kind, `run_choice.cell` prints the standard Claude id.
- The matrix cannot state a per-level order, a role-only helper, a gateway model id, or a fixed effort per helper.

## B. Owner decisions (07/12/2026)

Settled. Everything outside this part is a proposal.

1. **One source.** Every assignment of work to an install, model and effort comes from one decision table. Reaching this is the goal of the spec.
2. **A method, not a matrix.** The product ships a way to build a matrix, never one person's matrix. The rows are product-defined and the same for every user. The columns are per user: the installs that user has set up. The cells (which install, model and effort take a row, in what order) differ per user. The owner's own installs (suffixed install names, pools, labels) are input for the worked example only and never become product defaults. Routing choices for the standard families (`claude`, `codex`, `antigravity`) learned from the owner's ledger may become product defaults when the owner decides so, named by family and model only (owner decision 09/12/2026, replacing the wording of 07/12/2026).
3. **Rows.** Implementation is keyed by shape and level. Shapes: `mechanical` (renames, bumps, applying a known pattern), `feature` (new behaviour in a known architecture; the default), `fix` (a bug with a reproducer: reasoning-heavy, short output), `migrate` (refactors, migrations, bulk tests: volume), `design` (architecture, algorithms, concurrency, security, data model). UI work is a modifier that swaps the Claude candidate's Sonnet for Opus at the same effort, not a shape. Other rows: `plan`, `review.code`, `review.security`, `review.docs`, `review.ui`, `advisor`, `advisor.goal`, `advisor.choose`, `committee`, `judge`, `mechanical` (re-post, relay), `image`. `judge` is always the host's small model: a product rule, not a row users fill. Shape and level stay separate axes, and the domain `--work-type` (frontend, design, image-generation, ...) stays apart from shape. The spec may refine the list with reasons.
4. **Scope.** The table covers every place the plugin picks a helper, a model or an effort. Roles are not a separate mechanism: a role is the candidate list for that row.
5. **Method inputs.** The user's installs with their models and efforts; public evidence, weighed standardized harness above independent measurement above vendor-reported; the user's own ledger (`ledger.py summary --scorecard`), with a minimum sample before it overrides public evidence; the fixed rules (review independence by author family, the review kinds a pull request needs, no high effort for volume work, plan split at the top level).
6. **Rules the method applies.** Never high effort for volume shapes (`mechanical`, `migrate`). At the top level, planning is split from implementation: the `plan` row plans and the row's own cell executes. `--retry` raises effort one step on the same install, then moves up one model in the family, then goes to the next candidate. Each family has its own effort words from the catalog (normalized to the common scale `low` to `max` by the resolver); the catalog maps only words the installed CLI offers, so with Codex 0.174.0 setting effort through `-c model_reasoning_effort=<word>` it records no `light` word and uses the words `models.md` records (owner decision 08/12/2026, Q3).
7. **One resolver.** Exactly one module resolves a (work kind, shape, level) row into its ordered candidates. `route_pick.py`, `review_route.py`, `run_choice.py`, the advisor and committee pickers, the ledger's rank check, `setup` (recommend and preview) and doctor call it. None keeps its own table, filter or effort rule. After resolution the only filters are quota (with the spread between installs of a family from pull request 470), reachability, and the review independence rules of [docs/rules/reviews.md](../rules/reviews.md) "Independence" (author families, higher-model exception), which stay unchanged.
8. **Prose points, never restates.** Skill and reference text tells the agent to run the resolver and use what it prints; it never lists models, efforts or orders. Any table a user reads (the setup grid, the doctor view) is rendered from the resolver.
9. **A guard.** A test in `tests/`, run by CI, fails when a model id, an effort word tied to a level, or a routing order appears outside the resolver and its defaults file, with a short allowlist for docs that only describe the grammar.
10. **Acceptance.** Change one cell, and every consumer (pick, review route, advisor, ledger check, doctor) reflects it with no other edit; the code pull requests prove it with one end-to-end test.
11. **Defaults and parity.** The built-in table becomes the default the resolver uses where the matrix states nothing. A user who states nothing keeps today's routing exactly, with the `image` default change (Antigravity first once a live `agy` image run is recorded; until then Codex stays default) as the one conditional exception (owner decisions 08/12/2026, Q4 and Q9); the code pull request proves legacy parity stays exact and conversion parity respects J2. The duplicated copy in `models.md` is removed or generated.
12. **Storage.** The matrix is a separate JSON file, `decision-matrix.json`, in the data root next to `host.md`, on the user's machine. It has a `schema` version and is read only by the resolver. Only `setup` and `update` write it, through `matrix_setup.py`, with a preview, an explicit yes and a backup. `host.md` keeps install facts (paths, config folders, quota installs, posting), which live in the data root's `settings.json` once the install has converted ([settings-file.md](settings-file.md)). `## Assignment matrix` and its roles move into the JSON file, where a role is a row. Users never read the file: `setup` and doctor render the grid.
13. **Schema parts.** `pools` (same-family installs that share a column and are spread by quota); `rows` keyed by the fixed vocabulary (kind, shape, level range), each an ordered array of `{install, model, effort}` in preference order; a gateway model id for a `claude<suffix>` install (bounded charset, argv only, ranks as unknown for the higher-model rule); the level-5 plan reference; refusal of an unknown key, a level gap, or a model that does not belong to its install.
14. **Reviews.** A review role is the candidate list for that review kind; its holder reviews at every level, independent of its implementation levels.
15. **Migration.** On the first `setup` or `update` after the change, `matrix_setup.py` reads the old `## Assignment matrix` and its roles, converts them to `decision-matrix.json` and shows a preview. Only the user's yes writes the file, with a backup. Until then the resolver reads the old section exactly as today. Doctor reports a leftover `## Assignment matrix` after conversion. An `upgrades.json` note is added.
16. **The setup and update conversation.** In `setup`, and when `update` brings a new model or a changed rule, the agent builds the user's matrix with them: discover installs and quota, ask preferences (cost against quality, families to avoid for a kind of work), propose each row from the method with its evidence, and write only the cells the user confirms. It re-offers cells when the ledger has enough runs to change a recommendation.
17. **Model family for independence.** A Claude model run inside Antigravity counts as the Claude family for review independence. The family a review counts for is the family of the model that ran, not of the program that carried it.
18. **No implementation rule for any family** (owner, 07/12/2026; was Q10). "Antigravity does not implement" is only one user's preference in the worked example. The product sets no rule or default that keeps a family out of implementation rows; users decide their own rows.
19. **`update` writes through `setup`** (owner, 07/12/2026; was Q12, option a). `update` lists the drift and runs `setup`'s delegation step, which writes the matrix (part I1). [CLAUDE.md](../../CLAUDE.md) does not change.
20. **One citation for the worked example** (owner, 07/12/2026; was Q13). The example's cells need no per-cell research trace; one general citation for the example (part K1) is enough.
21. **First explicit pin per family** (owner, 07/12/2026; was Q11, option b). When a review row holds several `pin=explicit` candidates of one family, only the first explicit candidate of each family counts as that role's pin for the higher-model same-family exception; later ones are ordinary candidates. Since the owner decision of 18/12/2026, the pin is a routing fallback when no cross-family candidate for that kind and level is reachable with usable quota (E8).
22. **Review fallback is the row's own order** (owner, 07/12/2026). There is no separate fallback mechanism. When a review row's candidate cannot run, because a reading shows it out of quota or its dispatch fails with a quota or rate-limit error (for example an Antigravity UI review that hits a 429), the coordinator resolves again and takes the row's next candidate automatically, without asking the owner (part D5, "Candidate out at dispatch"). Since 30/12/2026 the live reply of that new resolve decides whether the candidate is still out.
23. **Candidate floor** (owner, 07/12/2026). Every row, for every kind of work, has at least 2 candidates and preferably 3, so that under an away lease the coordinator can always move to the next candidate without asking. A candidate may repeat an install with another model or effort, so one install can reach the floor. `setup` builds every row to at least 2, aiming for 3, and shows each row it cannot fill (part E10).

### Owner answers (08/12/2026)

Settled answers to open questions Q1 to Q9.

24. **Q1 Project override.** A repository's approved project settings may override only `implement.*` and `plan` rows, only by reordering or removing candidates the user's file already has. They never add an install and never touch `review.*`. Doctor shows the effective grid per repository, and the guard covers the project file. This ships in 0.4.0; it is not deferred. Settles repository project overrides; changes parts E2, E7, G1, G2, G4 and O.
25. **Q2 Effort ceiling.** The first-dispatch effort ceiling (capping at `medium` at levels 1–3 and at `high` at levels 4–5) applies to default cells only. A cell the user confirmed runs at its stated effort (bypassing the default ceiling) within the unchanged product rules of part F (no `high` on volume shapes, `xhigh` and `max` never a first pick) and keeps `reason-required`. Setup warns once when the user writes a cell that bypasses the default ceiling. Settles the effort ceiling; changes parts C (row 7), E6, I2, K and O.
26. **Q3 Codex effort vocabulary.** The catalog maps only effort words the installed CLI offers. `codex exec --help` on Codex 0.174.0 lists no effort words, because effort is set through `-c model_reasoning_effort=<word>`. The catalog therefore records no `light` word and uses the words `models.md` records. Settles the Codex effort vocabulary; changes parts B6, E3 and O.
27. **Q4 `image` row default.** Image generation goes to Antigravity first, then Codex. Antigravity covers both the `agy` CLI's built-in image generator and the desktop app (`app`). The Antigravity candidate takes effect only after a recorded live image run on the current `agy`. Until that record exists, the default `image` row stays Codex, so parity holds. The change of the default once that record exists is the one intended parity difference, named in J2 and J3. Settles the `image` row default; changes parts E6, J2, J3 and O.
28. **Q5 Committee default.** The default `committee` cell reproduces today's pair: the coordinator's family plus the advisor pick of another family. A user cell changes the candidates per seat, not the seats themselves. Settles the committee default; changes parts E3a, E6 and O.
29. **Q6 Evidence classes.** Resolved by part D2: one cohort source per row, highest class first, no averages and no pairwise comparisons. Settles evidence class handling; changes parts D2 and O.
30. **Q7 `CLAUDE.md` wording.** The [CLAUDE.md](../../CLAUDE.md) "Reviews" wording is approved together with pull request 2 before it merges, as recommended. Settles review rule wording approval; changes intro line 5, parts E8, L (pull request 2) and O.
31. **Q8 Release target.** The decision matrix ships in 0.4.0 together with `advisor.goal` ([advisor-goal-and-verify.md](advisor-goal-and-verify.md)), since both change the routing vocabulary; pull requests 1 to 3 may merge before it, as recommended. Settles the release target; changes the status line, parts L, M and O.
32. **Q9 `image` and `app` cells.** Antigravity image generation covers the desktop app (`app`) alongside the CLI; a candidate with `model: "app"` and `effort: "app"` is allowed for Antigravity only, as today's `app` model, with `family` `unknown`. Settles the `app` candidate specification; changes parts E3, J2, J3 and O.
33. **A named advisor wins in ordinary advice** (owner, 08/12/2026). In ordinary advisor mode (the `advisor` row), an install the user names (`--named`) wins even when it is the coordinator's family, as the `advisor` procedure says ("An agent the user names wins"). Choose mode (`advisor.choose`, under an away lease) and the committee's other seat still require a family other than the coordinator's, so a named install of the coordinator's family is dropped there with `coordinator family`. Changes parts F and G2.
34. **Mechanical level 5** (owner, 08/12/2026). At level 5 the `mechanical` row borrows only the level-4 cell's models and efforts. Install eligibility (an install's `levels`) is checked against the real requested level 5, as today's `run_choice.py` does, for every candidate, explicit cells included. A legacy section whose level-5 `mechanical` answer differs from its level-4 answer in a way the four-level schema cannot represent (a pin that changes at level 5, or an install that covers level 5 but not level 4) is reported `not converted: mechanical level 5` (part J2) and keeps the legacy reader. Changes parts E1 and J2.
35. **The `plan` holder keeps its line's levels** (owner, 08/12/2026). Conversion puts the `plan` role holder first among the eligible candidates of the `plan` row, at the levels its line covers, as today's code does; only review role holders are widened across levels (decision B14). Changes part J2.

### Owner decisions (09/12/2026)

36. **A review dispatch names its kind** (owner, 09/12/2026). `ledger.py start --kind review` requires `--review-kind` (`code`, `security`, `docs`, `ui` or `both`) and refuses without it, where it used to default to `code`. The ledger data of 25/11 to 09/12/2026 held 218 review dispatches with no kind recorded, so reviews of other kinds could not be told apart from code reviews. Every other start kind is unchanged.

Review routing defaults learned from the owner's ledger (25/11/2026 to 09/12/2026: 2,586 dispatches, about 1,500 reviews). Evidence as the owner read it: Astra costs about four times Sol, and about 150 Sol reviews ran at levels 4-5; Claude Fable reviewed Claude Opus work 15 times, all accepted, while Codex had about 100 quota failures and 311 quota fallbacks; Antigravity UI review acceptance was 63% for Neon at `high`, 40% for Carbon at `medium` and 17% for the default model and the desktop app, with 11 rejections (small samples). Each decision below stands on its own; decision B2 (09/12/2026 wording) allows them as product defaults. Enforcer for every one: the defaults file and the resolver (script).

37. **Codex review pin at level 5.** The Codex default of `review.code` and `review.security` at level 5 is `gpt-6.2-astra` (its effort is decision 41's); levels 1-4 are unchanged. It also counts as the Codex review pin (`pin=explicit`, the first explicit Codex candidate under decision B21), so the higher-model exception can apply when Codex is an author family. In force by owner decision 10/12/2026, through the wording of [docs/rules/reviews.md](../rules/reviews.md) "Routing follows the review roles": "a default or fallback candidate never supplies a role pin, except a product default row the owner marked as a review pin, which counts as `pin=explicit` for this rule". The mark is the defaults file's top-level `review_pins` key (kind, family, level and the cell's model; part E6); `check` refuses that key and every candidate `pin` other than `default` in a user's file, so a user's matrix cannot forge it. It applies to product default cells and to matching saved candidates marked `"pin": "default"` (states `none` and `matrix`). The legacy reader keeps only the role holder's explicit pin. **Replaced in part by decision 46.**
38. **Claude Fable as a review candidate at levels 4-5.** The Claude default of `review.code` and `review.security` at levels 4 and 5 is `claude-fable-5-2` (effort per decision 41), as the fallback when Codex is out of quota; the Fable floor (level 4 and above, part F) already holds. The owner placed it after the Codex and Antigravity candidates. **Open (not in force):** a default cell holds one candidate per family in `installs` order (part E6) and `review_route.py` takes fallback families in its fixed family order, so this order needs a design for a per-row default family order before it can apply.
39. **`review.ui` on Antigravity Neon, and no desktop transport for reviews.** The Antigravity default of `review.ui` is `gemini-4-neon` at every level, at `high` where the first-dispatch ceiling allows it (levels 4-5) and at `medium` below (levels 1-3, part E6), replacing Hydrogen at levels 1-2 and Carbon at levels 4-5. No review row runs on the Antigravity desktop transport (`app`): `review_route.py` prints the headless form for an Antigravity review, whose model the resolver names; in the legacy reader an `app` pin on a review kind is replaced by the row's default model (as an excluded pin is), and in a confirmed matrix an `app` candidate on a `review.*` row is dropped `no desktop review`. The `image` row's `app` use is unchanged. Replaces the owner decision of 28/11/2026 that Antigravity reviews through the desktop transport.
40. **`review.ui` takes Codex next** (Antigravity often runs out of quota; Codex reads and generates images well). The Codex default of `review.ui` is `gpt-6.2-sol` at `medium` at levels 1-3, `gpt-6.2-sol` at `high` at level 4 and `gpt-6.2-astra` at level 5 (effort per decision 41), covering every Codex install through the normal family candidates; quota decides as usual, so with Antigravity out or unverified Codex takes the row. The owner placed Codex right after Antigravity in this cell; that order is open as in decision 38.
41. **Astra and Fable at `medium`** (Astra is about as strong as Fable, so `medium` is enough for both). Wherever the product defaults pick `gpt-6.2-astra` or `claude-fable-5-2` they run at `medium`: every row of the defaults file (the `implement` shapes, `plan`, `advisor` and `advisor.goal`, `review.code`, `review.security`, `review.ui`), the level-5 choose tuple of `advisor.choose` (part J2) and the committee's coordinator seat at levels 4-5 (part E3a), through the catalog's `default_effort` of these two models. This replaces every `high` paired with either model in the defaults, including the `high` that decisions 37 and 40 first named. Other models keep their efforts. A cell the user confirmed keeps its stated effort. **Replaced in part by decision 46.**
42. **Recorded parity break** (decision B11). The owner's yes of 09/12/2026 breaks parity for the rows and cells of decisions 37 to 41 only. The legacy reader and the defaults produce the new values; the pinned baseline (part J3) is re-pinned for exactly these cells (`tests/decision_matrix_fixture.py` `REPINNED`, checked by reversing each edit to the pinned blob), and every other row keeps exact parity. Part J2 lists the changed cells.
43. **GPT-6.3 Astra is the Codex frontier model** (owner decision, 12/12/2026). `gpt-6.3-astra`, released 11/12/2026, replaces `gpt-6.2-astra` in every product default cell, the level-5 review pins of decision 37 and the ladder, at the same `medium` effort (decision 41). `gpt-6.2-astra` stays in the catalog, so a matrix that names it keeps working. The earlier decisions and examples here keep the id they were written with. No benchmark row is added: BenchLM had no coding score for the new model when read on 12/12/2026. A Codex install that does not list the model yet needs a Codex CLI update, or a cell that names `gpt-6.2-astra`.
44. **Gemini Helium is the Antigravity strong model** (owner decision, 19/12/2026). `gemini-helium`, released 18/12/2026 as the faster, cheaper successor that matches Hydrogen's top score, replaces `gemini-4-hydrogen` in the family's `strong` default and in every product default cell that names it, at the same effort: the `implement` cells at levels 1-3 (`low`, `medium`, `medium`), `code-review` and `plan` and `advisor` at levels 1-2 (`medium`, `medium` each), `docs-review` at levels 1-4 (`low`, `low`, `medium`, `high`) and `mechanical` at every level (`low`, `low`, `medium`, `medium`, `medium`). It is ranked level with Hydrogen on the ladder (rank 1, tied), below Neon and Carbon. `gemini-4-hydrogen` stays in the catalog and served (`agy` 1.6.1 still offers it), so a matrix that names it keeps working; a pinned Hydrogen cell keeps its tier. The earlier decisions and examples here keep the id they were written with. The owner's yes breaks parity for exactly these cells: the pinned baseline (part J3) is re-pinned for them (`tests/decision_matrix_fixture.py` `REPINNED`, checked by reversing each edit to the pinned blob), and every other cell keeps exact parity. **Replaced in part by decision 46.**
45. **Claude Opus and Sonnet 5.6 become the Claude defaults** (owner decision, 23/12/2026). The new models replace their 5.5 counterparts at the same effort in the Claude family defaults, the `visual` and built-in `ui` rules, and 31 product cells (`implement` at levels 2-5, `code-review` and `security-review` at levels 1-3, `docs-review` and `mechanical` at levels 3-5, and every level of `ui-review`, `advisor`, and `plan`). The advice rows inherit the same defaults. Each 5.6 model ties its 5.5 counterpart on the ladder. Saved pins and saved UI rules can continue to name 5.5. The owner approved the parity break for these defaults only. The pinned baseline (part J3) records the changes in `REPINNED`, which the parity test reverses to verify the pinned blob.
46. **Product default cells for 0.4.4** (owner decision, 26/12/2026). The owner approved these model and effort changes.

    | Kind | Family | Levels | Before | From 0.4.4 |
    | --- | --- | --- | --- | --- |
    | `implement` (all shapes) | Codex | 2 | `gpt-6.2-sol` low | `gpt-6.1-terra` medium |
    | `security-review` | Codex | 5 | `gpt-6.3-astra` medium | `gpt-6.2-sol` high |
    | `mechanical` | Codex | 1–2 | `gpt-6-luna` low | `gpt-6-luna` medium |
    | `implement` (all shapes) | Antigravity | 1 | `gemini-helium` low | `gemini-helium` medium |
    | `docs-review` | Antigravity | 1–2 | `gemini-helium` low | `gemini-helium` medium |
    | `mechanical` | Antigravity | 1–2 | `gemini-helium` low | `gemini-helium` medium |

    GPT-6.3 Astra declined both security reviews it was given. This replaces decision 37's Codex level-5 security-review model and pin, and decision 41's effort for that cell. Remove the security-review entry from `review_pins`. The Codex level-5 code-review pin stays. The owner cited public coding benchmarks where Luna and Helium score far lower at low effort and remain cheap at medium. This replaces decision 44's low efforts for the Helium cells above. The owner cited CursorBench 4.1 for the Codex level-2 implementation change: Terra medium scored 43.6 and Sol low scored 38.4 at a similar price. Re-pin only these nine cells as in decision 42. The update preserves each user's saved matrix and its explicit cells. Cells that inherit product defaults use the updated values.

## C. Inventory: every place that decides or states a helper, model or effort

Searched: `skills/`, `scripts/`, `agents/`, `hooks/`, `docs/`, `rules/`, `.github/`, the three plugin manifests and the two catalogs (07/12/2026, at `d3aee94a`; rows 39 to 49 added at `be23abf4` after the design review). The manifests and catalogs state no model or effort order; the Codex manifest states the host-small-only judge rule (row 29). Copies kept identical by the CI copy groups (`.github/workflows/validate.yml`, step "Copies of shared skill files match"; `tests/test_shared_copies.py`) count as one place.

"Row" means the decision becomes a row of the table. "Column rule" means a fact or rule about an install or a model that the resolver applies to every row. "Product rule" means a rule the user cannot change (part F). "Pointer" means the text is replaced by an instruction to run the resolver. "Reader" means the code reads the old section or table for something other than routing and must move to a resolver query before the old authority is retired (part G2, gate in part L).

| # | Where (file, function or section) | What it decides today | Becomes |
| --- | --- | --- | --- |
| 1 | Host config `## Assignment matrix`; parsed by `assignments.parse`, `choose_model`, `render` (copies in `scripts/`, `skills/{checks,delegate,review-gate,setup,tidy}/scripts/`) | Install order, levels per install, `works on`, `model`, `models` rules with `then`, roles, `Judge`, `Consent` | `decision-matrix.json` (part E). Line order becomes `installs` order; levels become the install's default levels (part E4); a pin becomes cells; roles become rows; `Judge` is dropped (retired); `Consent` moves to the file. `assignments.py` stays as the legacy reader (part J1) |
| 2 | `run_choice.MATRIX`, `cell`, `_row` (copies in `scripts/`, `skills/delegate/scripts/`, `skills/review-gate/scripts/`) | Model and effort per kind, family and level | Default rows in the defaults file (part E6) |
| 3 | `delegate` [`references/models.md`](../../skills/delegate/references/models.md) "Matrix" | Hand copy of item 2 | Generated from the defaults file (part G3); hand edits fail CI |
| 4 | `run_choice.VISUAL_TYPES` and the level-3 branch of `cell` | Visual work on Claude takes Opus medium at level 3 | Default `ui` modifier (part E5) |
| 5 | Transcription branch of `run_choice.cell` | Codex transcription: Terra low to level 3, Sol medium from 4 | Default `media` modifier (Proposed P4) |
| 6 | `run_choice.EXCLUDED`, the Luna test in `choice` | Models never routed; Luna only for mechanical work | Column rule in the defaults catalog: `unavailable` (product rule) and `dominated` (default) (Proposed P3); Luna's restriction stays a product rule |
| 7 | `run_choice.capped`, `EFFORTS`, `TOP` | First-dispatch ceiling (medium to level 3, high at 4-5), retry step, top effort per family, Carbon's top `high` | Ceiling: applies to default cells only (medium at levels 1-3, high at 4-5); confirmed cells run at stated effort within product rules with `reason-required` and one setup warning when bypassing the default ceiling (owner decision 08/12/2026, Q2). Top effort per model: column rule in the catalog. Retry: resolver (part D5) |
| 8 | `run_choice.LEVEL_FLOOR`, `below_floor` | Fable from level 4, Mythos at 5, on Claude installs | Product rule (part F), data in the catalog |
| 9 | `run_choice.FRONTIER` and the `reason-required` flag | Which models and efforts need a stated reason | Column rule: each catalog model has a tier; the flag stays a product rule |
| 10 | `run_choice.choice` Antigravity branches (`app`, `default`, suffix added, orchestrators' `planner` effort) | How an Antigravity model id carries its effort | Column rule: per-family effort encoding in the catalog (part E3) |
| 11 | `run_choice.runs` sort, `route_pick.pick` order | Line order; `plan` holder first; review holder first only when its line pins the review's model | Row order (the candidate list itself) |
| 12 | `run_choice.install_labels`, `quota_pool`; `assignments.pool` | Quota labels per install; Antigravity pool per model | Labels: install fact (stays). Pool per model: column rule in the catalog |
| 13 | `route_pick.py` (and pull request 470's `spread`, `five_hours_left`, `open_counts`) | Candidate lines, author-family drop, twin spread by 5-hour quota | Thin caller of the resolver; spread applies to a `pools` entry (part E2) |
| 14 | `review_route.review_states`, `effective_kind`, `review_pools`, `route.choose`, `higher` | Review families filtered by line levels; ui and docs fall back to the code route; holder and higher-model run | Review rows; the level filter is gone (decision B14); independence filtering stays in `review_route.py` but reads the resolved rows and the family fields of part E8 |
| 15 | `review_route.FORMS` | Claude `agent`, Codex `headless`, Antigravity `desktop`, ZCode `headless` | Column rule: the transport follows the candidate (Antigravity model `app` is the desktop transport, a named model is headless) |
| 16 | `review_route.MODEL_RANKS`, `MODEL_ID`, `model_rank`, `named_rank` | Model ladder per family, for the higher-model rule | Catalog ladder (column rule); the rule stays in `review_route.py` and `merge_check.py` |
| 17 | `review_route.one_run` | Whether code and security share one run | Unchanged logic over resolved candidates |
| 18 | `merge_check.py` (`skills/review-gate/scripts/`) `out_families` through `review_pools` and the matrix agents | Which installs and pools the fallback evidence reads | Reads the `potential` query (part G1) at every level, docs and ui with their code route |
| 19 | `route_task.py` `MATRIX`, `RETRY_EFFORT`, `CODE_ORDER` | Grade to tier, effort, budget, run form; capability order | Effort and order: resolver. Budget and run form stay (they are not model choices) |
| 20 | `delegate` [`references/grade.md`](../../skills/delegate/references/grade.md) "Decision matrix" and "Model and effort fit the work" | Tier and effort per grade, prose | Pointer; budget and run form stay |
| 21 | `delegate` `references/route.md` steps 1, 2, 3 and 5, "Planning phases", "Reviews", and step 2's untyped retry (rerun `pick` without `--type` on `no preference`) | Tier, preference, capability order, effort, the domain fallback | Pointer; the untyped retry becomes the resolver's `--type` fallback (part E1), printed as `why=type-fallback` |
| 22 | `delegate` [`references/models.md`](../../skills/delegate/references/models.md) "Tiers", "Strength overrides", capability order, escalation, exclusions, the agent sections' lineups | Tiers, overrides, orders, lineups | Generated from the catalog (part G3); strength overrides become rows or modifiers (Proposed P5) |
| 23 | `delegate` [`references/dispatch.md`](../../skills/delegate/references/dispatch.md) "Quota fallback" | Move up a tier needs the user's yes | Product rule for a retry's model step and for the next candidate of a non-review row outside an away lease; text points to the resolver for the next candidate. It never applies to the next candidate of a review row (decision B22) or to any row's next candidate under an away lease (decision B23) |
| 24 | `delegate` [`references/host-template.md`](../../skills/delegate/references/host-template.md) "Effort preference"; `setup/scripts/checkup.py` (optional section) | A user-wide effort override | Converted into cells at migration (Proposed P6) |
| 25 | `advisor` [`SKILL.md`](../../skills/advisor/SKILL.md) "Picking the advisor" | Advisor role holder, else first other-family pick, else contrast; tier by difficulty | Rows `advisor`, `advisor.goal`; the holder converts to the rows' first candidate (part J2); the other-family filter stays a product rule |
| 26 | `advisor` `references/choose.md` | Choose-mode advisor: other family in the lease's Hosts, own command-line program (never a subagent), read-only runner, strong tier at least, medium, high only when very complex | Row `advisor.choose`; the lease's Hosts, the other family, the read-only runner and the strong-tier minimum are product rules the resolver applies from `--lease-hosts` (part F) |
| 27 | `advisor` `references/committee.md` | Two members of different families, one of the coordinator's; seat replacement by another family when one is out; a third member only after two rounds and the user's yes | Row `committee` (seats, part E3); the coordinator seat and the replacement rule are product rules |
| 28 | `agents/navigator.md`, `agents/reviewer.md`, `agents/security-reviewer.md` frontmatter `model: inherit`, `effort: medium` | Claude Code subagent defaults | Cannot be a row (part H) |
| 29 | `judge.py` (`configured_judge`, `judge_source`); `checks` `references/judgments.md`; `tidy` `references/context-pressure.md`; the Codex manifest's judge note | Judge is the small host model on the fast tier | Row `judge`, product rule, answered as `host-managed` (part G1) |
| 30 | `review-gate` `references/reviewers.md` | Reviewer commands take the model and effort `route_pick.py` prints | Pointer (already one; vocabulary updated) |
| 31 | `delegate` `references/agents/*.md` command forms | Where the model and effort go in each command | Stays (command grammar, not a choice); allowlisted |
| 32 | `setup/scripts/model_table.py`, `matrix_setup.recommend`, `agent_scan.py` (scan proposes tier-table ids) | Family ranking for recommendations, proposed model ids | Read the catalog through the resolver |
| 33 | `setup` `references/matrix.md`, `references/features/roles.md` | The interview and its examples | Rewritten for the conversation (part I); examples rendered or synthetic |
| 34 | `ledger.py start` rank (`route_pick.answer`, `rank`), `--pick-kind`, the effort choices | The preferred-order rank of a dispatch | Resolver query and rank |
| 35 | `help` `references/map.md`, `references/skills/delegate.md`, `references/skills/review-gate.md` | Effort and model mentions | Pointer |
| 36 | `update` `references/upgrades.json` | One note naming a model | Unchanged (a dated record); the new note of part J |
| 37 | [docs/rules/reviews.md](../rules/reviews.md) "Higher-model exception" (model ladder, Fable and Mythos levels) | Owner-approved rule text | Stays; a test checks it against the catalog (part G4) |
| 38 | `evals/*/prompt.md` (three files) | Fixture prompts naming models | Allowlisted fixtures |
| 39 | `scripts/session_start.py` `present_families`, `roles_words`, `assignments_line` | Present families from the matrix's agents; the roles line; the "Assignments: n agents set" line | Reader: `decision_matrix.py summary` (families with a candidate, the first candidate's family per review and advice row, the source state of part E7); the session-start lines keep their closed words |
| 40 | `review_config.py` `review_families`, `read_roles`, `matrix_agents`, `matrix_state`, `usable` | Which families may review; role holders; matrix state | Reader: `potential --row review.*` for review families; `summary` for state; `read_posting` stays (an install fact) |
| 41 | `ledger.py` `matrix_models`, `label_warnings` | Warns when a model label is not one the matrix lists | Reader: `configured --models` (every model any row or default can print) |
| 42 | `ledger.py` `display_model` (imports `route_pick.MATRIX`, `ORCHESTRATOR_*`, `SUFFIX`) | Which stored model ids the scorecard shows by name; others become `other` | Reader: the catalog's model list through `decision_matrix.py`; the `route_pick.MATRIX` re-export stays until this reader moves (a deleted re-export would turn every scorecard model into `other`) |
| 43 | `ledger.py` quota pool lookup (`assignments.pool`) | Model to Antigravity quota pool | Catalog column rule (row 12) through the resolver |
| 44 | `skills/setup/scripts/upgrade_state.py` `matrix`, `roles-retired`, `levels-retired`, `levels` | Whether past migrations count as done, by reading the old section | Reader: a converted, active `decision-matrix.json` also counts as done for these steps; a new `decision-matrix` step (part J5) |
| 45 | `delegate` [`references/parallel-dispatch.md`](../../skills/delegate/references/parallel-dispatch.md) "Choose one install per family" | First eligible matrix line per family after role precedence (owner decision, 08/12/2026). `run_choice.py` and `route_pick.py` resolve the order and survivor set. | Pointer to the resolver’s order and pool rule. |
| 46 | `afk` `references/decide.md` rung 2 | The host's small model for the evaluation table | `host-managed` answer of `judge` (part G1); stays outside selection |
| 47 | `afk.py` `MODEL` (`--model` on decision records) | The model id grammar on away records | Evidence id type of part E9 |
| 48 | `merge_check.py` `MARKER_MODEL`; `ledger.py` `model_id` | The model id grammar on markers and ledger records | Evidence id type of part E9 |
| 49 | `review_route.py` evidence family (`AGENT_FAMILY`, `ledger_family`; review lines 309-316, 389-411, 589-609 at `be23abf4`) | The family a ledger dispatch counts for: the runner's family | The evidence family of part E8: requested at `ledger.py start`, credited at finish only from the model the host reports as run (or, for the family alone, a single-family transport), never from the requested model or a program version |

## D. The method: how a cell's candidates are derived

The method runs in `matrix_setup.py propose` (part I), never at dispatch time. At dispatch the resolver only reads cells and defaults.

### D1. Inputs

- **Installs.** From `host.md` (or, once converted, the settings file's `agents` area once the install has converted ([settings-file.md](settings-file.md))): `## Agents on this machine` (present families, allowed models, `unverified` models), `## Coordinators and reach`, the quota installs, and every `claude<suffix>` and `codex<suffix>` install. A model an install does not list as allowed is never proposed. A gateway install proposes only its own listed ids.
- **Efforts.** The family's own effort words from the catalog (part E3).
- **Quota.** `quota_probe.py status`: which installs have plan limits, and their weekly floors. It shapes the proposal (a pool of two Codex accounts can carry volume rows), never the cell's order at dispatch, where the live filter decides.
- **User preferences.** Asked once (part I2): cost against quality on a three-step scale (`economical`, `balanced`, `best`), and families to avoid per row.
- **Public evidence.** The dated evidence table the plugin ships with its catalog (part K1). The method reads only local or shipped evidence: it adds no probe, no endpoint and no automatic transfer of evidence.
- **The user's ledger.** `ledger.py summary --scorecard` by install, model, effort and row.

### D2. Steps for one cell (row, level range)

1. **Eligible candidates.** Every (install, model, effort) the install serves, minus the product rules of part F (unavailable models, level floors, volume-shape effort limit, Luna restriction) and the user's avoided families.
2. **One cohort source per row.** The method never compares candidates pair by pair (pairwise "highest class covering both" can form a cycle). For each row it picks one *cohort source*: the single benchmark of the highest evidence class that covers the most eligible candidates for that row; a tie goes to the newer reading, then to the benchmark name. Classes, highest first:
   1. *Standardized harness*: a public harness with a fixed scaffold, run by a party other than the vendor, with per-task results published.
   2. *Independent measurement*: third-party runs or aggregates without per-task results.
   3. *Vendor-reported*: the provider's own numbers, also on a public benchmark.
   Candidates the cohort source covers are sorted by its score alone, highest first, into tie groups: a new group starts at the first candidate whose score is at least the tie margin (Proposed P1) below the current group's first member, so the result is a total order of groups and never a cycle. Candidates it does not cover are not placed against the others: the proposal lists them after a line `incomparable: <candidates>` and the user places them. With no source covering two or more candidates, the row is proposed in `installs` order marked `no evidence`, and the user decides. Classes are never averaged.
3. **Ledger override, for the claim it measures.** The ledger measures first-pass acceptance and completion, not finding quality. For `implement.*` and `plan` rows the override is cohort-wide, never pairwise: only when every candidate of the row has the minimum sample in the user's ledger for this row (Proposed P2), the candidates are sorted by the accepted-first-time rate into tie groups by the rule of step 2 with the P2 margin, and the evidence order of step 2 holds within each group. With any candidate below the sample, the ledger reorders nothing. For `review.*`, `advisor*` and `committee` rows the ledger never reorders by quality: a candidate whose completion rate (finished without a quota or tool failure) is below the P2 margin of the row's best is marked `unreliable`, and the user decides. Otherwise the ledger is shown beside the evidence and decides nothing.
4. **Preference on ties.** A lower tier is not known to cost less, so cost decides only where the catalog records a cost class for both candidates: under `economical` and `balanced` the lower cost class first, under `best` the higher ladder rank first (within one family) and the lower effort as the cheaper. Where the cost or rank is unknown, the tie keeps `installs` order and says `tie, cost unknown`.
5. **Fixed rules.** Apply part F after every expansion (part D6): effort limits for volume shapes; at level 5 every `implement.*` row takes a plan reference (part E4); `review.*` rows place at least one family other than the coordinator's first, so that the common case (the coordinator's family wrote the change) has an independent reviewer without falling back; the committee seats span distinct families.
6. **Order.** At least two candidates per proposed cell, three where the eligible set allows, at most four (decision B23, Proposed P9; part E10); a list the user confirms has no maximum (owner decision, 18/12/2026). The proposal states, for each candidate, the evidence line behind its place, or `incomparable`, `no evidence` or `user preference`.

The method never writes: its result is a proposal the user confirms cell by cell (part I).

### D3. Shape and level are set by the work, not the table

The coordinator sets the level (`grade.md`, 1 to 5) and the shape (part E1) per task, by agent judgment, and passes both to the resolver and to `ledger.py start`. A task with no shape stated is `feature`.

### D4. Effort words

Each family's words map onto one common scale, `low`, `medium`, `high`, `xhigh`, `max` (part E3). Cells store the family's own word; the resolver prints the family's word for the command and the common word for the ledger (`--effort`), so the scorecard compares families on one scale.

### D5. Retry: a stable sequence from a stable origin

`--retry` (decision B6) follows a sequence the resolver can recompute without state.

**Origin.** Every first answer prints `origin=<row>:<level>:<12 hex>`: the row key, the exact level asked (never a range key), and the first 12 hex of the SHA-256 of the effective routing inputs: the row key, the exact level, `--ui`, the `--type` after any type fallback, `--coordinator`, `--lease-hosts`, `--named`, `--authors`, `--third`, and the effective matrix (the file's bytes, or the legacy section's normalized text, plus the defaults file's version). Quota is not an input, because S is built before quota. Each runnable line prints its `step=<phase>.c<i>.m<j>.e<k>` (phase `plan` or `run`, then candidate, model step, effort step), so a level-5 plan and its run on the same install never share a step id. The caller passes back the run that fell short with the same routing flags as the first call: `--retry-from <origin> <step> <install> <model> <effort>`, the last three being the tuple that ran (a gateway id as its argv form).

**Sequence.** The resolver expands the cell (part D6) into its candidate list C, before quota, author and reachability filters, and builds the sequence S:

1. For candidate `c1`: the cell's effort, then one effort step up at a time, up to the candidate's cap: the model's top effort in the catalog, `medium` for volume shapes, `xhigh` only after `high`, never `max` on a retry.
2. Then one model step: the next model up the family's ladder that the same install serves (allowed in `host.md` or, once converted, the settings file, not unavailable, not below its level floor at this level), at the cell's effort under the same cap. A step that raises the tier is marked `needs-yes` (moving up a tier needs the user's yes, [`dispatch.md`](../../skills/delegate/references/dispatch.md) "Quota fallback").
3. Then `c2`, from its first effort step, and so on.

For a level-5 `implement.*` row there is one sequence per phase: S_plan from the `plan` row's candidates and S_run from the `run` list. A step's phase names its sequence, and a retry walks only that sequence: a failed execution never moves to a planner, and a failed plan never moves to an executor. On an `advisor.choose` row each generated step is first normalized by part J2's eligibility rule, which runs before this duplicate check (part J2 says how). A tuple (install, model, effort) already earlier in the same phase's sequence is skipped, so a cell that repeats an install (a legacy `then`, a second model on one install) never runs the same tuple twice. A pool entry is one candidate: its member is chosen by quota at its first step, and its effort and model steps stay on the member named in `--retry-from`. Reordering a pool's members by quota never changes S. `mechanical` is never escalated (today's rule).

**Outcomes.** The resolver prints exactly one of: the next step's line with its `step=` id (after quota, author and reachability filters, which may skip steps with `drop` lines); `retry exhausted` when S has no step left; `no eligible candidate` when steps remain but every one is filtered, with the `drop` lines. A step skipped because a cap holds prints `capped <rule>` beside the next line. The resolver recomputes the origin from the current inputs and checks that the step names that exact tuple in the recomputed S. When the origin differs (the user changed a cell, or a routing input changed between the runs) or the step does not name that tuple, the cursor is stale: the resolver prints `retry origin changed`, builds fresh from the current inputs only the sequence of the phase the passed step names, removes from that sequence every step whose (install, model, effort) equals the passed tuple, and answers from its first remaining step, marked `why=retry-fresh`; the other phase's sequence is neither built nor filtered, so a tuple shared by planner and executor stays in the phase that did not fail. When the passed step's phase cannot be read, or the fresh inputs no longer have that phase (the row is no longer a level-5 plan cell), the answer is `retry origin changed; restart` and nothing else: the coordinator resolves the task again without `--retry-from`. Tests cover a level-5 plan and run on one install, each retried, a changed origin, and a stale execution cursor with a valid existing plan whose tuple is also the failed execution's: the answer is a `run.` step other than that tuple, never a `plan.` line.

**Candidate out at dispatch.** After a dispatch that ends on a quota or rate-limit error, or a start that `ledger.py` refuses for quota, the caller resolves again without `--out`: the resolver asks for quota live and that reply alone decides, so an install whose window has reopened is offered again. A dispatch that failed for another cause is passed as `--out failed:<install>:<model>:<cause>`, repeatable for every candidate that failed so in this step. The cause is `unreachable`, `login`, `sandbox`, `permission`, `launch` or `environment`. Every other value is refused, a quota cause and the earlier `dispatch:<install>:<model>` form included, because that form could carry a quota verdict into a later resolve. The resolver drops each with `drop <install>: failed at dispatch (<cause>)` and answers the next candidate. It keeps no state, so the caller's list is how the exclusion survives a later resolve in the same step. What an earlier reading showed is never passed (owner decision, 30/12/2026, replacing the `reading` source of decision B22). This is not a retry: no effort or model step is taken. For a review row, and for any row under an away lease, the coordinator takes that next candidate without asking (decisions B22, B23); for other rows outside a lease, a next candidate of a higher tier than one passed with `--out` keeps the `needs-yes` mark (consumer row 23). After a quota error the resolver does not know the candidate that ran, so the coordinator compares the tiers itself and asks before moving up (advisory, agent judgment).

**Before conversion.** With the legacy reader (part E7, state `legacy`), `--retry` keeps today's single effort step so that parity holds; the sequence above applies only to a confirmed matrix. Enforcer: the resolver prints the step (script); the coordinator passes it (advisory, agent judgment).

### D6. Expansion order

Every answer, first dispatch and retry, default cell and explicit cell alike, goes through the same steps in this order, so no entry path skips a rule:

1. `{ "as": ... }` alias resolved (one hop) and `{ "default": true }` ranges filled from the defaults (part E6).
2. Level 5 `implement.*`: the plan reference resolved to the `plan` row at level 5, and the executor list kept separate (part E4).
3. Modifiers (`ui`, `media`) applied to each candidate.
4. Pools kept as one entry; each member's model and effort validated against the member (part E2).
5. Product rules of part F checked on every candidate: level floor, volume-shape cap, unavailable models, Luna, first-pick efforts. A candidate that breaks one is dropped with its rule (`drop <install>: <rule>`), never silently changed, except the volume-shape cap, which lowers the effort to the cap and prints `capped volume`. On an `advisor.choose` row, part J2's eligibility rule normalizes every candidate here, and on a retry every generated step of D5 before its duplicate check.
6. Then the dispatch filters: quota (with the pool spread), reachability, the lease's Hosts where the row needs them, and for review rows the independence filter of part E8.

## E. Schema of `decision-matrix.json`

Location: `<data root>/decision-matrix.json`, owner-only (mode 0600), beside `host.md`. Written only by `matrix_setup.py apply` and `convert` (part I4, J2). Read only by the resolver. Size cap 64 KiB. JSON with no repeated key (the reader refuses one, as `quota_probe` does).

### E1. Row vocabulary (product-defined, the same for every user)

| Key | What | Level axis |
| --- | --- | --- |
| `implement.mechanical` | Renames, bumps, applying a known pattern | 1-5 |
| `implement.feature` | New behaviour in a known architecture; the default shape | 1-5 |
| `implement.fix` | A bug with a reproducer | 1-5 |
| `implement.migrate` | Refactors, migrations, bulk tests | 1-5 |
| `implement.design` | Architecture, algorithms, concurrency, security, data model | 1-5 |
| `plan` | Spec Kit planning phases and the plan of every level-5 `implement.*` cell | 1-5 |
| `review.code`, `review.security`, `review.docs`, `review.ui` | The four review kinds of `review-kinds.md` | 1-5 (the reviewed work's level) |
| `advisor` | One second opinion | 1-5 (the question's difficulty) |
| `advisor.goal` | `/advisor goal` (replaces navigator in 0.4.0) | 1-5 |
| `advisor.choose` | The choose mode under an away lease | 1-5 |
| `committee` | Committee seats | none (one cell) |
| `mechanical` | Re-posting a review, relays, ledger chores | 1-4 (at level 5 the level-4 cell gives the models and efforts, as today; install `levels` are checked against the real level 5; owner decision 08/12/2026, answer 34) |
| `image` | Image generation | none (one cell) |
| `judge` | The small host model; product rule, not writable | none |

Refinements proposed with reasons (Proposed P5): `implement.prose` for documentation and copy with no code change, because today's capability order differs for it (`models.md`: Codex first); and no `video`, `three-d` or `transcription` rows, because those are domains that filter installs (`works_on`), not kinds of work.

Old `--kind` words map onto keys: `implement` to `implement.<shape>` (default `feature`), `code-review` to `review.code`, `security-review` to `review.security`, `docs-review` to `review.docs`, `ui-review` to `review.ui`, `navigator` to `advisor.goal`, the rest unchanged (Proposed P7 for how long the old words stay accepted).

Modifiers (not rows): `ui` (decision B3) and, proposed, `media` (P4). The domain `--work-type` stays a filter on candidates whose install lists the type in `works_on`, and applies only to `implement.*` rows, as today. A cell may also hold domain-specific candidate lists (part E4, `types`), which is how a legacy `models` rule with a type selector converts without loss. When the type filter leaves no candidate, the resolver answers the untyped cell and prints `why=type-fallback` (today's advice in `route.md` to run `pick` again without `--type`, made a resolver rule).

### E2. Top level

```json
{
  "schema": 1,
  "consent": "2026-12-07",
  "source": { "legacy_digest": "<64 hex or null>", "converted": "2026-12-07" },
  "installs": { "<install>": { ... } },
  "pools": { "<pool>": ["<install>", "<install>"] },
  "modifiers": { "ui": { ... } },
  "rows": { "<row key>": { "<levels>": <cell> } }
}
```

- `schema`: the integer `1`. A larger number is the state `unsupported` (part E7); a smaller one is converted by `matrix_setup.py` only, with a preview.
- `consent`: the date the user confirmed the file, `YYYY-MM-DD`, a real date not in the future.
- `source`: written by `convert` and `apply`. `legacy_digest` is the SHA-256 of the normalized `## Assignment matrix` section the file was converted from, or `null` when there was none; the resolver compares it with the section in `host.md` (part E7).
- `installs`: the columns, in the order used where the file states no row (part E6). Keys follow today's install grammar (`claude`, `codex`, `antigravity`, `zcode`, `claude<suffix>`, `codex<suffix>`, `zcode<suffix>`; `codexdefault` reserved). Each install must be recorded in `host.md` (or, once converted, in the settings file's `agents` area once the install has converted ([settings-file.md](settings-file.md))); one that is not is reported by doctor and offers nothing.
- `pools`: named groups of installs that share a column. A cell may name a pool where it names an install. Members share one family and one kind (all gateway installs or none), at most 4, and an install belongs to at most one pool. Pool names `[a-z][a-z0-9-]{0,23}`, never equal to an install name. At resolution each member is checked against the cell's model and effort before any quota ordering: a member that does not serve that model or effort is dropped for this cell with `drop <install>: model not served`; a pool left empty drops the candidate. The remaining members are ordered by pull request 470's rule (most 5-hour quota left, then fewer open dispatches, then the order in the pool); an exact tie keeps the pool order. Conversion creates a pool only where today's picker, at the pinned parity baseline (part J3), already spreads the same installs; elsewhere legacy order stays a fixed order of single installs. Since the owner decision of 08/12/2026 (first eligible install per family) today's picker spreads nowhere, so conversion writes no pool (coordinator decision 09/12/2026 under B11, with the baseline re-pinned in part J3; the owner may override).
- `modifiers`: user-stated modifier rules (part E5); absent means the defaults.
- `rows`: only the rows the user confirmed; an absent row uses the defaults.

Unknown keys at any level are refused, and so is the whole file.

### E2a. Repository project override (approved project settings)

A repository's approved project settings file (`.finolabs/vibecode/settings.json` of the main checkout, shared by linked worktrees; `project_store.settings_state` is `approved`, decision B24 / Q1) may carry a `decision-matrix` object overriding rows for that repository. Within this approved `decision-matrix` section, an override may override only `implement.*` and `plan` rows, and only by reordering or removing candidate tuples the user's `decision-matrix.json` already has for those rows and levels. It never adds an install or candidate tuple not in the user's file, never touches forbidden rows (`review.*`, advice, committee, judge, mechanical, or image rows), and allows no routing facts outside the approved `decision-matrix` section. An override that violates these rules is refused and ignored, and doctor flags it (part E7).

### E3. Installs, models and efforts

```json
"installs": {
  "claude":      { "levels": [1, 5], "works_on": ["frontend"] },
  "claudegw":    { "levels": [1, 5], "gateway": ["vendor-large-1", "vendor-small-1"], "local": true },
  "codex":       { "levels": [1, 5] },
  "codexwork":   { "levels": [1, 5] },
  "antigravity": { "levels": [1, 5], "works_on": ["image-generation"] }
}
```

- `levels`: the install's default level range, used only for rows the file does not state and for `{ "default": true }` ranges (part E6); never for review rows (decision B14).
- `works_on`: domain work types (today's closed list), at most four.
- `gateway` (only on a `claude<suffix>` install): the model ids the gateway serves, 1 to 8. A gateway install takes no default cell: it is a candidate only where a row names it. Ids follow part E9.
- `local`: optional boolean allowed only with `gateway`. Set it to `true` when the install serves a model on this machine. Routing skips an occupied local gateway and the ledger enforces one open dispatch per local gateway across projects. With the key absent or `false`, the gateway uses regular project and family slots. Setup previews name the local gateways, and conversion preserves the key on retained installs.

A **candidate** is one object:

```json
{ "install": "codex", "model": "gpt-6.2-sol", "effort": "medium" }
{ "pool": "codex-accounts", "model": "gpt-6.2-sol", "effort": "medium" }
{ "install": "antigravity", "model": "gemini-4-neon", "effort": "medium", "when": "then" }
```

- Exactly one of `install` and `pool`.
- `model`: a model the install serves: listed as allowed for its family in `host.md` (`## Agents on this machine`; once converted, the settings file's `agents` area once the install has converted ([settings-file.md](settings-file.md))) and present in the catalog, or one of the install's `gateway` ids. Antigravity also takes `app` (the desktop transport, the app's own model) and `default`. A model of another family is refused (a Claude id on a Codex install), except the models a family serves through its own provider pool, which the catalog lists (Antigravity's Claude and GPT models); part E8 says which family such a run counts for.
- `effort`: one of the family's own words in the catalog. Antigravity's effort is the model suffix; the cell names the base id (`gemini-4-neon`) and the effort word, and the resolver forms the id. An orchestrator takes `effort: "planner"`. ZCode takes `effort: "none"`. `app` takes `effort: "app"` with `family: "unknown"` (Antigravity desktop app; owner decisions 08/12/2026, Q4 and Q9).
- `pin` (optional, only `"default"`, written only by `convert`): the candidate came from a legacy role holder whose line pinned no model, so it supplies no saved pin for part E8's role-pin rule. A matching product review pin still applies for the same kind, family, level and model. `apply` preserves the field only on an unchanged candidate in the same row, level range and candidate list.
- `when` (optional, only `"then"`, written only by `convert`): the candidate and the one before it, on the same install, form one slot with today's legacy `then` rule (`run_choice.runs`): the slot offers the first option whose pool is eligible. When both are out, it shows the first option and reports `below weekly floor` if both options are under their weekly floors, or `out of quota` if a different window excludes either option. `apply` preserves the field only when both candidates of the slot are unchanged and stay together in the same row, level range and candidate list.

Only `convert` writes the row-level `holder` on `advisor` and `advisor.choose`. Its value is the advisor role holder's install alias or `null` when no line holds the role. `apply` accepts the field only when it repeats the row's current value. The schema refuses this field without a conversion date and legacy digest. Candidate `pin` still records model provenance (E8).

A **committee** cell is `{ "coordinator": <candidate per family>, "seats": [<candidate>...], "third": [<candidate>...] }`: see part E3a.

The **catalog** (defaults file, part E6) holds per family: model ids with tier, ladder rank, top effort, quota pool, cost class where known, and context size; the model family of every id a family serves through its provider pool; the family's effort words with their common-scale value (mapping only words the installed CLI offers: `codex exec --help` on Codex 0.174.0 lists no effort words because effort is set through `-c model_reasoning_effort=<word>`, so the catalog records no `light` word and uses the words `models.md` records: `low`, `medium`, `high`, `xhigh`, `max`, `ultra`; owner decision 08/12/2026, Q3); the command encoding (flag, config key or model suffix); per transport, whether it runs one model family only (part E8); unavailable and dominated models; level floors. The catalog marks no family unable to implement (decision B18).

### E3a. Committee cell

The committee keeps `committee.md`'s composition: one member of the coordinator's family and one of another family; a third only when the two still disagree after two rounds and the user agrees. A custom cell configures the candidates per seat, not the seats themselves (decision B28 / Q5). The default cell follows today's advisor pick order (part E6).

- `coordinator`: an object keyed by family, each value one candidate of that family (the seat the coordinator's family takes, whichever family coordinates).
- `seats`: the ordered candidates for the other seat, of any families; at dispatch the resolver drops those of the coordinator's family and takes the first that passes the filters. When it is out of quota or unreachable, the next one of a family other than the coordinator's takes the seat (today's replacement rule); with none left the answer is `committee unavailable: one family` and the coordinator runs a single advisor.
- `third` (optional): candidates for the conditional third seat, of a family neither seated member has. The resolver prints them only with `--third`.

### E4. Rows, level ranges and the plan reference

```json
"rows": {
  "implement.feature": {
    "1-2": [ { "install": "claude", "model": "claude-sonnet-5-5", "effort": "medium" },
             { "install": "codex",  "model": "gpt-6.1-terra",     "effort": "medium" } ],
    "3":   { "default": true },
    "4":   [ ... ],
    "5":   { "plan": true, "run": [ ... ] }
  },
  "implement.design": { "1-2": { "as": "implement.feature" }, "3": [ ... ], "4": [ ... ], "5": { "plan": true, "advisor": true, "run": [ ... ] } },
  "implement.mechanical": { "1-4": [ ... ], "5": { "plan": true, "run": [ ... ] } }
}
```

- A row's keys are level ranges `L` or `L-H` that together cover the row's axis exactly once. A gap or an overlap refuses the file. A row without a level axis has the single key `"all"`.
- A cell is one of: an ordered array of candidates (a list the user confirms has no maximum, owner decision 18/12/2026; `propose` offers at most four, part D step 6); `{ "as": "<row key>" }` (the same levels of another row; one hop, no chain, never into `judge`, `plan` or a level-5 cell); `{ "default": true }` (the defaults for this range, which is how a converted row keeps levels no pin covered); `{ "types": { "<work type>": [<candidate>...], "*": [<candidate>...] } }` (domain lists, `*` for untyped work; only `implement.*`); or, for `implement.*` rows, `{ "plan": true, "advisor"?: true, "run": <cell> }`.
- **Level 5 plans, always.** Decision B6: every `implement.*` row at level 5 resolves to a plan step and an execution step. In a stated row the level-5 cell must be a `plan` cell; `plan` is always `true`, a reference to the `plan` row at the same level, never an inline planner. A level-5 `{ "as": ... }` or `{ "default": true }` is refused, because each would hide the split. Default level-5 cells (part E6) and every `as` target the coordinator reaches at level 5 resolve the same way: the resolver prints the `plan` row's line first, then the `run` list. The plan and the execution are separate dispatches (they may use the same install). `"advisor": true` adds a check of the plan by the `advisor` row at the same level before the run. A `plan` cell at a lower level is allowed.
- A candidate may repeat an install with another model or effort; a legacy `then` becomes the next candidate on the same install with `when: "then"`.

### E5. Modifiers

`ui` applies to `implement.*` and `plan` when the caller passes `--ui` (or a work type in today's visual list: frontend, design, video, three-d). Its rule is a model substitution per family, stated as `{ "claude": { "from": "claude-sonnet-5-5", "to": "claude-opus-5-5" }, "levels": "1-5" }`; the effort stays. A substitution the install does not serve leaves the candidate unchanged and prints `why=ui-not-served`. The default `ui` modifier is today's rule (Claude Opus at medium at level 3 only), so parity holds. The worked example states one user's own `ui` modifier (Sonnet to Opus at every level).

### E6. Defaults

The defaults file `matrix_defaults.json` ships beside the resolver (one copy per skill folder that carries the resolver, in one CI copy group). It holds the catalog (E3), default rows and `review_pins`, the default cells the owner marked as a review pin (decision 37; read only from this file). For every row the user's file does not state, the default cell at a level is: each install in `installs` order whose `levels` cover the level and that is not a gateway, with the default model and effort of its family for that row and level, filtered by `works_on` when a work type is given. Default rows equal today's `MATRIX`: all five `implement.*` shapes take today's `implement` cells; `review.*`, `plan`, `advisor`, `advisor.goal` (today's `navigator`) and `mechanical` take theirs; `advisor.choose` takes, for each such install, its family's choose tuple and then the choose-mode eligibility rule of part J2, never today's ordinary `advisor` cells (today's `MATRIX` has no choose kind), so a confirmed matrix that omits the row gives a level-1 Codex candidate `codex gpt-6.2-sol medium`, not Terra dropped `below strong`; `committee` takes today's pair as [`skills/advisor/references/committee.md`](../../skills/advisor/references/committee.md) "Composition" describes it: the coordinator's-family seat follows that procedure (a frontier model at a high reasoning setting for a stuck problem, a strong model for a medium planning problem), and the other seat follows today's advisor pick order at the question's difficulty level as [`skills/advisor/SKILL.md`](../../skills/advisor/SKILL.md) "Picking the advisor" describes it (an eligible `advisor` role holder of another family first, then the other-family candidates of the `advisor` row, then the contrast rule; Q5); `image` goes to Antigravity first (the `agy` CLI's built-in image generator and the desktop app `app`), then Codex, taking effect only after a recorded live image run on the current `agy`; until that record exists, the default `image` row stays Codex for parity (owner decisions 08/12/2026, Q4 and Q9). The first-dispatch effort ceiling (capping at `medium` at levels 1–3 and at `high` at levels 4–5) applies only to default cells (owner decision 08/12/2026, Q2); a cell the user confirmed runs at its stated effort within the unchanged product rules of part F (no `high` on volume shapes, `xhigh` and `max` never a first pick), keeps `reason-required` when above `medium`, and setup warns once when written if it bypasses the default ceiling.

In a confirmed matrix (state `matrix`, part E7), default cells pass through the same expansion as explicit cells (part D6), so the fixed rules hold on them: a volume shape's default `high` is capped to `medium`, and a level-5 default cell plans first. These are the conversion changes of part J2; the legacy reader keeps today's answers.

### E7. Source states and refusal

The resolver decides its source once per call and prints it as `source=<state>` on its first line:

| State | When | Routing |
| --- | --- | --- |
| `matrix` | `decision-matrix.json` passes `check`, and `host.md` has no `## Assignment matrix` or one whose normalized digest equals `source.legacy_digest` | The file and the defaults, with every rule of part D6 |
| `legacy` | No file, and `## Assignment matrix` present | The legacy reader: today's answers exactly (part J1) |
| `legacy-newer` | The file and a `## Assignment matrix` whose digest differs from `source.legacy_digest` (the section was edited after conversion, by the user or an older plugin) | The legacy reader, with `matrix stale: the assignment matrix changed after conversion` once; doctor offers to convert again |
| `invalid` | The file fails `check` | With a `## Assignment matrix` present: the legacy reader and `matrix invalid: <class>` once. Without one: no route, `matrix invalid: <class>; no route, run /setup delegation` |
| `unsupported` | The file's `schema` is larger than this version knows | With a `## Assignment matrix` present: the legacy reader and `matrix written by a newer version` once. Without one: no route, `matrix written by a newer version; update the plugin` |
| `none` | Neither file nor section | `no preference: use the strength table`, as today; after pull request 3 the strength table's place is taken by the default rows, so the answer is the defaults with `source=none` |

An `invalid` or `unsupported` file never falls through to the strength table: that would drop the user's exclusions and gateway constraints silently. "No route" is an explicit answer the coordinator must report; it starts nothing.

`check` fails, with one fixed class word, on: invalid JSON, a repeated key, the size cap passed, an unknown key, an unknown row key, a level gap or overlap, an `as` chain, cycle or forbidden target, a level-5 `implement.*` cell that is not a `plan` cell, an inline planner, a candidate whose install is not in `installs` or whose pool is not in `pools`, a model the install does not serve, an effort word the family does not have, a pool across families or kinds, a committee whose `coordinator` entry has a candidate of another family, a `judge` row, a `when` on a first candidate or across installs, a `types` key outside the closed list, or a file that is a symlink, not owned by the user, or group- or world-writable. Classes are fixed words; no class repeats the rejected text. Doctor shows the class with the fix `/setup delegation`. A cell naming a model the catalog marks unavailable is not a refusal: the candidate is dropped with `drop <install>: model unavailable`, and doctor offers the update conversation.

When resolving within a repository whose approved project settings file (`.finolabs/vibecode/settings.json`, `project_store.settings_state` approved, decision B24 / Q1) contains a `decision-matrix` section, the resolver applies that section as a per-repository override to `implement.*` and `plan` rows. Within that approved section, the override may only reorder or remove candidate tuples already present in the user's matrix for those rows and levels. It may never add an install or candidate tuple, may never touch forbidden rows (`review.*`, advice, committee, judge, mechanical, or image rows), and allows no routing facts outside that section. If the override attempts to add an install or candidate tuple, touch any forbidden row outside `implement.*` and `plan`, include routing facts outside the approved section, or fail validation, it is rejected with `project override invalid: <class>`, ignored by the resolver (falling back to the user's matrix), and flagged by doctor.

### E8. Install, transport and model family

Each resolved candidate carries five fields, and every consumer reads them instead of guessing a family from the install name:

- `install`: the column (`claude`, `codexwork`, `antigravity`, ...).
- `transport`: how the run starts: `agent` (a host subagent), `headless` (the family's command-line program) or `desktop` (Antigravity's app).
- `quota`: the transport family whose program and account run it and whose quota pools it spends (`claude`, `codex`, `antigravity`, `zcode`). Quota filters, the pool spread and the fallback evidence read this.
- `family`: the model family of the model that runs: from the catalog for a named model (a Claude id served by Antigravity is `claude`, decision B17; a GPT id served by Antigravity is `codex`); `unknown` for `app`, `default`, ZCode `none` and every gateway id the catalog does not list.
- `pin`: `explicit` when the candidate comes from a cell the user confirmed (not through `as`, `default` or a modifier), `default` when it comes from the defaults, `fallback` when it comes from another row's route (a docs or ui review taking the code route).

How the review rules read them:

- **Author families.** `review_route.py` and `merge_check.py` take the author families from trusted range evidence only: the ledger's bindings of every commit in the reviewed range (`ledger.py bind-head`, implementation finishes with `--head`), as today. A binding records both `quota` and the evidence family of its dispatch (below); both count as author families. A binding whose `family` is `unknown` makes the author set incomplete for higher-model ranks (it counts as an author model not recorded). The resolver gets this as `--authors <family>=<model or unknown>[,...]`, one entry per author family, from a new ledger subcommand `authors` that reads the bindings of a commit range, never as one `--author-model`.
- **Independence.** A review counts for the evidence family of its dispatch (below), which the candidate's `family` predicts. A review whose evidence family is `unknown` never counts as independent and never as a higher model: an opaque `app`, `default` or gateway model proves nothing from its transport. The marker's second line names that `family` (`Reviewer: <family>`), and the ledger dispatch that recorded the marker must carry the same `family`, at the reviewed head, as today.
- **Selected is not answered.** The candidate's model is what the coordinator asked for; it never becomes merge evidence by itself. `ledger.py start` records the requested model and family. At finish the ledger fixes the dispatch's evidence model and evidence family:
  - **Observed.** Where the host reports the model that answered (Claude Code's result JSON, Codex's session log), the finish record stores it as `actual_model` (a new option of the ledger's `finish`), and the evidence model and family are those of `actual_model`, whatever was requested.
  - **Requested is never enough.** Without an observed model, the requested model is never the evidence model, whatever the command line, the program version or an earlier verification shows: the same program version can run under accounts or provider configurations with different model access, and one that silently substitutes another model while reporting none would otherwise be credited. The argv test of part G4 item 2 proves only where the model goes on the command line.
  - **Single-family transport.** Otherwise the evidence model is `unknown`. The evidence family is still the transport's family when the catalog marks the transport as running only its own family's models (a non-gateway Claude or Codex program); on any other transport (Antigravity, a host-managed subagent, a gateway) it is `unknown` too.
  An `unknown` evidence model never counts as a higher model; an `unknown` evidence family never counts as independent. A known evidence family with an `unknown` evidence model (the single-family case) counts for independence by family only and never as a higher model. `merge_check.py` accepts a marker only when its `Reviewer: <family>` and, when it names one, its `model=` equal the evidence family and evidence model of the dispatch that recorded it. Tests cover a missing actual model, an actual model that differs from the requested one (the actual counts, and a marker naming the requested model is refused), a program that accepts the requested argv, runs another model and reports no actual id (evidence model `unknown`, and on a multi-family transport evidence family `unknown`), an unreported substitution on the same program version under different access (two dispatches of one version requesting one model, one account serving it and one silently running another, neither reporting an actual id: both get evidence model `unknown`, and on a multi-family transport evidence family `unknown`, so the version earns neither run any credit), a single-family run with no actual id (family counts, model `unknown`), and each transport kind. This changes today's answer for a transport that can run several families: an Antigravity review counts as independent only once its run reports the model. Pull request 2 lists that change with the Q7 wording approved by the owner before merge (owner decision 08/12/2026).
- **Higher model.** Unchanged: the reviewing model must rank above every model of each author family as the bindings record them; with an author model not recorded, only Claude Fable and Mythos count unless one of them wrote part of the change; the level floors stay.
- **Explicit role pin.** [docs/rules/reviews.md](../rules/reviews.md) "Routing follows the review roles" keeps a review in an author's family only when its qualifying higher-model role pin would run and no candidate outside the author families is reachable with usable quota for that review kind and level (owner decision, 18/12/2026). A candidate counts as that pin only with `pin=explicit`, and only the first `pin=explicit` candidate of each family in the row (decision B21); later explicit candidates of that family are ordinary candidates, and a `default` or `fallback` candidate never keeps a same-family review. Exception (decision 37, owner decision 10/12/2026): a default cell the owner marked as a review pin in the defaults file (`review_pins`; Codex `gpt-6.3-astra` of `review.code` at level 5 under decision 46) resolves as `pin=explicit`; reached through another row's route it is `fallback` as usual.
- **Fallback evidence.** `decision_matrix.py potential --row review.<kind>` lists every (install, pool, model) the rows could route at any level, before quota, author and reachability filters, with docs and ui adding their code route. `merge_check.py out_families` reads it for every install and every applicable pool, as today across all levels; the merge check asks the programs of the other families for their quota itself ([quota-on-demand.md](quota-on-demand.md)).

### E9. Model ids on evidence surfaces

One bounded id type serves every evidence surface (ledger `--model`, marker `model=`, `afk.py log --model`, usage events): `[A-Za-z0-9][A-Za-z0-9._:-]{0,79}`, today's grammar. Catalog ids fit it. A gateway id may be wider (Proposed P8: up to 96 characters, slash allowed) and travels only as one argv element to its program, never through a shell. On every evidence surface a gateway id is replaced by a stable opaque key, `gw-<install>-<first 12 hex of the SHA-256 of the id>`, which fits the bounded type, ranks as unknown and keeps the id itself out of metrics and public text. A gateway id that equals a catalog id still gets the opaque key and still ranks as unknown: gateway identity is never taken from a name collision. Tests cover one gateway id from selection through dispatch argv, ledger start and finish, a review marker and an away decision record.

### E10. Candidate floor

Decision B23: every candidate list has at least 2 candidates, 3 preferred. The count is taken on the configured list (part D6 steps 1 to 5, so `default` ranges and `as` targets count what they expand to; a `when: "then"` slot counts as its two candidates), per range and per `types` list, for the `plan` row and the `run` list of a level-5 cell separately, and for the committee's `seats`; the committee's `coordinator` entry is one candidate per family by composition and is not counted. `judge` is host-managed and not counted. The count is of configured candidates, never a promise that an alternate is runnable: both members of a `then` slot, or two candidates on one install, can be out together. When every candidate of a list is filtered at dispatch, the answer is `no eligible candidate` with its `drop` lines, and the coordinator reports that and starts nothing.

- **Severity: a warning, not `invalid`.** `check` passes a file with a thin list and reports `thin row <row> <levels>`; `summary` carries the count and doctor shows it with the fix `/setup delegation`. It is not a refusal because some installs cannot reach two candidates (one install whose family offers one model and one effort, such as ZCode or the desktop `app`), and an `invalid` file without a legacy section would leave the user with no route at all (part E7).
- **Setup.** `propose` builds every list to at least 2, aiming for 3, repeating an install with another model or effort where the eligible set allows. `preview` lists each list it could not fill, with the reason, and `apply` writes such a list only with that shown in the preview the user said yes to.
- **Conversion.** `convert` adds no candidate, because each added candidate would be a routing change outside part J2's classes. Its preview lists every thin list with the candidates `propose` would add; the user accepts them through `apply` after conversion, as a separate preview.

## F. Product rules (stay outside the table)

| Rule | Why it is not a cell | Enforcer |
| --- | --- | --- |
| Review independence by author family and the higher-model exception ([docs/rules/reviews.md](../rules/reviews.md)), counted by model family (part E8) | Owner-approved merge rule; routing must not loosen it | `review_route.py` on resolved rows; `merge_check.py --independent` |
| The review kinds a pull request needs | Computed from the changed files | `merge_check.py --kinds` |
| Level 5 plans first: the `plan` row plans, the row's `run` list executes, as separate dispatches | Owner decision B6 | Resolver on every entry path (part D6); `check` refuses a level-5 cell without it |
| Fable from level 4, Mythos at level 5, on Claude installs | Owner decision 03/12/2026 in [Higher-model exception](../rules/reviews.md#higher-model-exception) | Resolver drops the candidate (`why=below-level-pin`), also as a retry's model step; `matrix_setup.py` refuses to write such a cell |
| No `high` or above for `implement.mechanical`, `implement.migrate` and `mechanical` | Owner decision B6 | Resolver caps after expansion and at every retry step; `matrix_setup.py` refuses the cell |
| `xhigh` and `max` never a first pick | Owner direction 01/12/2026 | Resolver; `matrix_setup.py` refuses the cell |
| Luna only for mechanical work; Codex `ultra` and Claude `ultracode` never | Silent tool failures; self-delegation | Catalog flags; resolver |
| Unavailable models (removed by the provider, not selectable, not a diff reviewer) | Facts, not preferences | Catalog; resolver drops |
| `judge` is the host's small model | Owner decision 26/11/2026 | Resolver answers `host-managed judge` (part G1); the file may not state it; `judge.py check-host`, `check-table` validate the answer locally, outside selection |
| `advisor`: a family other than the coordinator's, unless the user named the install (ordinary advice only; owner decision 08/12/2026, answer 33) | Contrast is the point of advice; the user's statement wins | Resolver filters with `--coordinator`; choose mode and the committee's other seat drop a named install of the coordinator's family |
| `advisor.choose`: a family among the lease's Hosts and not the coordinator's, through its own command-line program (never a subagent), a read-only runner, a strong-tier model at least | `choose.md`; the lease limits who may decide | Resolver filters with `--lease-hosts` and applies the choose-mode eligibility rule of part J2 to every candidate's final tuple; the runner's read-only arguments and `afk.py check` stay outside selection |
| Committee: a coordinator-family seat, another family's seat, replacement by another family, the third seat only on the user's yes | `committee.md` | Resolver (part E3a); the user's yes is advisory |
| New runs use the first eligible install per family in matrix order after role precedence (owner decision, 08/12/2026) | [`parallel-dispatch.md`](../../skills/delegate/references/parallel-dispatch.md) "Choose one install per family", owner decision 07/12/2026 | Resolver's order: the spread runs over the members of a pool a cell names, a cell naming one install keeps that install, and conversion makes a pool exactly where today's lines spread, which is nowhere (part E2). In every state an install of a family an earlier candidate of the list already holds is dropped `earlier eligible install of the same family`; the members of one pool candidate stay in their spread order, a repeated install is not another install, gateway installs count apart from their family's own program, and the advice stages keep their own order (coordinator decision 09/12/2026 under B11; the owner may override); advisory for the coordinator |
| Prefer a 5-hour window among equally eligible installs (owner decision, 16/12/2026) | [Choose one install per family](../../skills/delegate/references/parallel-dispatch.md#choose-one-install-per-family) | After role precedence and eligibility checks, compare installs of the same family, gateway status, model, effort and level band. Pool members and explicit review-role pins are excluded. Promote an install with a 5-hour group at or above 10% remaining and quota state `ok` over one without a 5-hour group, only with a live reading of both in the same command. Otherwise keep the printed order. The promoted line adds `5h-window-first` to `why=` and the other install keeps the usual drop reason. |
| Implementation and review rows drop installs below their threshold | Weekly floor for a weekly window when set, otherwise `quota_probe.reserve` (default 5%) | Resolver in every state (owner decision, 18/12/2026) |
| Base merges (`route_pick.py pick --kind base-merge --author <family>`): the author family's candidates of the `mechanical` row at the lowest level each install serves, ignoring pins, retries and level bands for eligibility, then taking the first eligible install of the family with the same 5-hour preference among equals | A routing rule for one chore, not a user preference | Resolver (coordinator decision 09/12/2026 under B11; the owner may override) |
| Moving up a tier on a retry's model step, or to a higher-tier next candidate of a non-review row outside an away lease, needs the user's yes; a review row's next candidate, and any row's next candidate under a lease, need none (decisions B22, B23) | Spending authority; the row order is one the user confirmed | Resolver marks `needs-yes`; agent judgment (advisory), as today |
| A `reason-required` mark on a frontier model or an effort above `medium` | Cost transparency | Resolver prints it; stating the reason is advisory |
| Quota filters, weekly floor | One quota decision (`routing-resolver.md`) | `quota_probe.quota_state` |
| Launch authorization | `afk.py check`, `delegate_env.py`, the host's own permissions | Outside selection: the resolver never grants a run |

## G. One resolver, enforced

### G1. The module

`decision_matrix.py` is the one module. It is pure apart from reading its inputs: the canonical `host.md`, `decision-matrix.json`, `matrix_defaults.json` beside it, the live quota replies, the ledger's open dispatches (for pool spread), and the repository's approved project settings when resolving within a repository (decision B24 / Q1). It makes no network call; with the quota probe on it runs the usage commands of the installs it considers, through `quota_probe.py`. Byte-identical copies live in `scripts/` and in each skill folder whose scripts call it (`delegate`, `review-gate`, `setup`; `checks` and `tidy` if they still need it), in one CI copy group with `matrix_defaults.json`; the copies are one source because CI fails when they differ.

Typed results. Every command answers one of four kinds, named on its first line:

- `configured`: the candidates the source states for a row, after part D6 steps 1 to 5 and before the dispatch filters (setup, doctor, the ledger's label check, the fallback evidence).
- `runnable`: dispatches after every filter, each with the fields of part E8, `effort` (family word), `scale` (common word), `step`, `why` and flags (`reason-required`, `needs-yes`, `capped <rule>`).
- `rank`: the position of a recorded (install, model, effort) in a row's configured list, for the ledger.
- `host-managed`: the host picks and the plugin sets nothing (the judge, a Claude Code subagent's frontmatter, the desktop transport's own model); the line says which, and no consumer treats it as proof that a model or effort ran.

Commands:

```text
decision_matrix.py resolve --row <key> [--level <1-5>] [--ui] [--type <work type>] [--repo <path>]
    [--authors <family>=<model|unknown>[,...]] [--coordinator <family>] [--lease-hosts <family>[,...]]
    [--named <install>] [--third] [--retry-from <origin> <step> <install> <model> <effort>] [--out failed:<install>:<model>:<cause>]...
decision_matrix.py configured --row <key> [--level <1-5>] | --models
decision_matrix.py potential --row <review key>
decision_matrix.py rank --row <key> --level <1-5> --install <install> --model <id> --effort <word>
decision_matrix.py summary | check | show [--repo <path>] | defaults | render-models
```

`resolve` prints the source state and origin, then the resolved candidates in order, one per line, then one `drop <install>: <reason>` line per dropped candidate:

```text
runnable source=matrix origin=implement.fix:4:3f9a1c0b7e21
claude claude-opus-5-5 effort=high scale=high transport=agent quota=claude family=claude pin=explicit step=run.c1.m0.e0 why=matrix-row,level-4 reason-required
codexwork gpt-6.2-astra effort=medium scale=medium transport=headless quota=codex family=codex pin=explicit step=run.c2.m0.e0 why=matrix-row,pool-spread
drop codex: out of quota
```

The resolver and its A2 consumers preserve the trailing `self` marker only for the exact coordinator install, never for a family match alone.

For a level-5 `implement.*` row it prints the `plan` row's lines first, their step ids starting `plan.`, then the run lines, starting `run.`. `summary` gives the session-start and review-config readers their closed facts (source state, families with a candidate, the first family per review and advice row). Coordinator decision 09/12/2026: it also gives the count of agent lines, or of a confirmed file's installs (`agents <n>`, `agents none` when the source does not route), the families with such a line or install (`lined`), the install family of each review and advice row's first candidate, which in state `legacy` is the role holder's family and is printed only for a role a line holds (`role <row> <family>`), and the judge word (`judge`); `review_config.py` and `session_start.py` read these facts in process (`closed_facts`), passing the source `load_source` gives, and a caller holding only a host text gets the source that text alone decides, so it reads no file. `show` renders the grid for setup and doctor (including the effective grid per repository, decision B24 / Q1); `render-models` the generated part of `models.md`.

`route_pick.py pick` keeps its arguments and output format and becomes a caller of `resolve`, so existing prose and the ledger keep working; it gains `--shape`, `--ui` and the new kinds. `run_choice.py` keeps the functions others import (`runs`, `options`, `choice`, `install_labels`) as thin wrappers, and `route_pick.MATRIX` stays as a re-export, until the last reader of part G2 moves; then both go.

### G2. Consumers and readers

Each must move to a resolver query before the old authority (the legacy reader as a routing source, `run_choice.MATRIX`, the `route_pick.MATRIX` re-export) is retired (part L, gate after pull request 4).

| Consumer | Calls |
| --- | --- |
| `route_pick.py pick` | `resolve` |
| `review_route.py` (`route`, `review_states`, `review_pools`, `effective_kind`, `higher`) | `resolve --row review.* --authors ...`; independence and one-run logic over the E8 fields |
| `merge_check.py` `out_families` and the independence check | `potential`; the ledger's `family` field (E8); bindings unchanged |
| `ledger.py start` rank, `summary --scorecard` | `rank`; the row key, shape, `quota` and `family` recorded with the dispatch |
| `ledger.py` `label_warnings`, `display_model`, quota pool | `configured --models`; the catalog's model list; the catalog's pool column |
| The ledger's new `authors` subcommand (a commit range) | Reads bindings only; feeds `--authors` |
| `scripts/session_start.py` | `summary` |
| `review_config.py` (`review_families`, `read_roles`, `matrix_state`, `matrix_agents`) | `potential`, `summary` |
| `upgrade_state.py` | `summary` (source state) for the past migration steps and the new `decision-matrix` step |
| `advisor` picking | `resolve --row advisor --coordinator <family>` (and `advisor.goal`), with `--named <install>` when the user named an advisor, which the resolver puts before every row candidate under the same filters, as `SKILL.md` step 1, except the coordinator-family filter: in ordinary advice a named install wins even when it is the coordinator's family ("An agent the user names wins"; owner decision 08/12/2026, answer 33), while choose mode and the committee's other seat still drop it; for the `advisor` row in state `legacy`, the resolver then puts the `advisor` role holder, then today's `pick --kind advisor` order, then the contrast rule, each dropped with its reason when ineligible (part J1) |
| `advisor` choose mode | `resolve --row advisor.choose --coordinator <family> --lease-hosts <hosts from the lease>`, with `--named <install>` when the user named an agent for the decision or lease, put first under the same filters (`choose.md` step 1). Choose mode has its own precedence, never the ordinary advice order: after the named agent, in state `legacy` the `advisor` role holder, then the contrast rule, as `choose.md` orders them, with no `pick --kind advisor` step between them; in state `matrix` the `advisor.choose` row, which conversion fills in that same order (part J2). In both states every candidate, whatever path produced it (the named agent, the holder pinned or not, a contrast, converted or explicit cell, or a default cell of a missing row), takes its model and effort from the choose tuple of part J2 where no cell states them, and its final (install, model, effort) then passes the one choose-mode eligibility rule of part J2, never the ordinary `advisor` defaults |
| `advisor` committee | `resolve --row committee --coordinator <family> [--third]`; in state `legacy`, the other seat follows the `advisor` picking order above |
| `afk` `references/decide.md` rung 2 | `resolve --row judge` (`host-managed`) |
| `route_task.py` | Tier from the resolved first candidate; budget and run form stay |
| `judge.py`, `checks` judgments, `tidy` boundary question | `resolve --row judge` (`host-managed`); local validation stays in `judge.py` |
| `matrix_setup.py` (recommend, propose, preview, apply, convert, rollback, drift) | the method (part D) and `show` |
| `setup` doctor (`checkup.py`, `references/check.md`) | `check`, `summary`, `show` (shows effective grid per repository, decision B24 / Q1) |
| `agent_scan.py`, `model_table.py` | the catalog |
| Prose: `route.md` step 2 (untyped retry), [`parallel-dispatch.md`](../../skills/delegate/references/parallel-dispatch.md) "Choose one install per family", `advisor` `SKILL.md`, `choose.md`, `committee.md`, `afk` `decide.md` | Pointers to the commands above |

Coordinator decisions 09/12/2026 (spec pull request 2, run T1b):

- `route_pick.py pick` answers from the resolver in every source state: state `matrix` through the resolver's first answer (a level-5 `implement.*` row prints its plan lines first; `--retry` answers one line pointing to `resolve --retry-from`, because a confirmed matrix retries by step), `invalid` and `unsupported` without a usable legacy section with the resolver's no-route line, and otherwise the legacy reader followed by the source's note. Base merges keep the legacy reader in every state.
- `review_route.py` reads the resolver in every state. In state `legacy` it keeps line levels for reviews (parity, decision B11). In state `matrix` a review role is its row: the install family of the row's first candidate at the level holds the role at every level (AC4, decision B14); a family reviews only through its candidates in the row; an install whose candidate's model family is an author family or `unknown` is no independent reviewer (part E8); and for each author family only its first `pin=explicit` candidate of the row for that kind and level is the role pin, tested after selection (it must be what that family would run at the level after the quota and reach filters), so a later explicit, default or fallback candidate never keeps a same-family review (decision B21).
- `route_task.py` held its own tier and effort table and a family order; it now takes `--tier` and `--effort` from the resolved first candidate and keeps only budget and run form, still reading no file.
- The adapter test of the matrix below feeds a resolved line into each family's documented headless command form and checks that `delegate_env.py` passes the model and effort where the form puts them and refuses a model the line did not name; no new command builder.

Required review and acceptance matrix (in the pull request that migrates the reader): for each reader above, a test per case of absent source (`none`), each other source state of E7, an ineligible candidate (unavailable, below floor, volume cap), a lease constraint (choose mode with one host, with none), and the adapter's actual output (the command line `delegate_env.py` builds from the resolved line, checked for model and effort placement). The doctor grid is a rendering of the configured matrix; it is never proof that a host ran the requested model or effort.

### G3. Prose points, never restates

After the change, `route.md` steps 1, 2 and 5, `grade.md`'s effort column and prose, [`models.md`](../../skills/delegate/references/models.md) "Matrix", "Tiers" table, "Escalation", "Exclusions" and "Strength overrides", the `advisor` references, `parallel-dispatch.md`'s order sentences, [`host-template.md`](../../skills/delegate/references/host-template.md) "Effort preference", and the help pages say one thing: run `decision_matrix.py resolve` (or `route_pick.py pick`) and use what it prints. The parts of `models.md` that list lineups, tiers and efforts become a generated block between two fixed marker lines, rendered by `decision_matrix.py render-models` from the catalog; the recheck commands and source links stay as prose. A CI test fails when the committed block differs from the render. Enforcer: the resolver's outcome tests (G4) first, then the lint and the review gate.

### G4. Proof that the resolver decides, and the lint

The primary proof is behavioural, not textual:

1. **Outcome tests.** Every consumer of part G2 is tested through the resolver: the G5 end-to-end test, the reader matrix of part G2, and a test that every answer with no matrix, no match or an invalid source ends in a resolver-owned route or an explicit no-route line, never in prose such as "use the strength table" that names no resolver output.
2. **Adapter boundary.** The command builders (`delegate_env.py` and the agent command forms) take the model and effort only from a resolver line; a test feeds a resolver line and checks the argv. It proves placement only, never that the host ran that model (part E8, "Requested is never enough").

The lint, `tests/test_decision_source.py`, run by CI in the normal suite, is a second line that catches restated facts. It scans every tracked file under `skills/`, `scripts/`, `agents/`, `hooks/`, `rules/`, `.github/`, `docs/`, the three plugin manifests, the two catalogs and the root Markdown files, except the allowlist, and fails on:

1. **A model id**: any id the catalog lists, and the generic family patterns (`claude-(haiku|sonnet|opus|fable|mythos)-[0-9]`, `gpt-[0-9]`, `gemini-[0-9]`, `gemini-pro-orchestrator`).
2. **An effort tied to a level**: an effort word (`low`, `medium`, `high`, `xhigh`, `max`, and every family word in the catalog) within the same sentence or table row as a level (`level [1-5]`, `levels [1-5]-[1-5]`, `L[1-5]`, a grade word `easy` to `ultra hard`), or a Markdown table with a level column and effort words in its cells.
3. **A routing order**: two or more family or install names joined by `then`, `>`, `before` or an ordinal list in one sentence (`Claude Code, then Codex`), or the phrase `capability order` followed by names.

The lint cannot see an order encoded as a sort key, an imported list or a synonym; that is what the outcome tests cover. The guard also covers repository approved project settings files: within the approved `decision-matrix` section, it accepts only valid reordering or removal of candidate tuples already present in the user's `decision-matrix.json` for `implement.*` and `plan` rows, while refusing any new tuples, changes to forbidden rows (`review.*`, advice, committee, judge, mechanical, image), and any routing facts outside that approved section; across the rest of the project settings file it fails if a model id, level-tied effort, or routing order appears anywhere (decision B24 / Q1).

Allowlist (each entry with its reason and class in the test; a new entry is a reviewed change):

- the resolver, its defaults file and their copies;
- the generated block of `models.md` (checked by G3 instead);
- `docs/specs/**`, `docs/metrics/**` and `CHANGELOG.md` (dated design and release records, and dated usage measurements);
- [docs/rules/reviews.md](../rules/reviews.md) (owner-approved rule text; a second test checks that its model ladder and the Fable and Mythos levels equal the catalog's);
- grammar examples, each named by file and line pattern: `delegate` `references/agents/*.md` command forms (a match must be inside a placeholder or a recheck command), `delegate` `references/ledger.md`'s example lines, `review-gate` `references/reviewers.md`'s marker grammar;
- the Codex manifest's judge note (a product rule, not an order);
- `PRIVACY.md` (describes the Codex compaction nudge's local input boundary);
- `tests/**`, `evals/**` (fixtures);
- `skills/update/references/upgrades.json` (dated notes).

Each allowlist class has a positive fixture (a line it must accept) and a negative fixture (a near miss it must reject). The test prints each hit as `<path>:<line>: <pattern class>`, never the matched text beyond 60 characters. The lint lands in the same pull request as the source cleanup it checks (pull request 3).

### G5. The end-to-end test

`tests/test_decision_matrix_e2e.py`: a temporary data root with `host.md` (three standard installs and one extra Codex install), synthetic quota replies and a `decision-matrix.json`. The test changes one cell (the first candidate of `review.code` at level 3, and separately of `implement.fix` at level 4) and asserts, with no other edit, that `route_pick.py pick`, `review_route.py`'s row, the advisor pick (for an `advisor` cell change), `ledger.py start`'s recorded rank and the doctor grid (`decision_matrix.py show`) all reflect it. The matrix file is placed by the test itself, since no writer exists before pull request 4. It lands with the consumers (pull request 2) and gains the doctor assertion in pull request 4. Coordinator decision 09/12/2026: with the writer already on the integration branch, the test lands with the doctor assertion, and the extra Codex install is out of quota in its reply so the reply is read; it asserts `route_pick.py pick`, `review_route.py`'s row and the doctor grid now, and the advisor pick and `ledger.py start`'s rank are added by the tasks that move those readers.

## H. Decisions that cannot be a row or a column rule

| Decision | Where | Why not |
| --- | --- | --- |
| `model: inherit` and `effort: medium` in `agents/reviewer.md`, `security-reviewer.md`, `navigator.md` | Claude Code agent frontmatter | The host reads it statically when it starts the subagent; the plugin cannot set it per dispatch. The dispatch passes the resolved model where the host's subagent call accepts one (advisory); doctor warns when the frontmatter effort differs from the resolved Claude effort of `review.code` at level 3. The resolver answers a subagent candidate as `host-managed` for effort |
| Antigravity desktop runs the app's own model | Host behaviour | No model flag on that transport; the cell can only say `app`, whose `family` is `unknown` (part E8) |
| ZCode's model and effort | ZCode settings | No per-dispatch flag; the cell records the user's choice only |
| The level and the shape of a task | `grade.md`, `coding-router` depth | They are the row's key, set by agent judgment per task |
| The user names an agent or a model | `route.md` | The user's statement wins over any table, by design |
| The coordinator's own model and effort | The host session | The plugin never sets the session it runs in |
| Budget and run form (`route_task.py`) | `grade.md` | Not a model or effort choice |
| Quota thresholds, weekly floors, live replies | `quota_probe.py` | Filters after resolution (decision B7) |

## I. The setup and update conversation

### I1. When

- `/setup delegation` (first setup, or the user asks);
- `update`, when the new version's catalog adds or removes a model, or changes a product rule or a default cell that the user's file relies on (`matrix_setup.py drift` lists them);
- when `status` or `update` finds that the ledger now meets the minimum sample for a cell and would change its recommendation (`matrix_setup.py drift --ledger`; offered at most once per cell per 30 days). No hook offers or writes.

Writer authority. [CLAUDE.md](../../CLAUDE.md) says the data root's configuration is changed only by `setup`. So `update` never writes the matrix itself: it lists the drift and runs the `setup` delegation step (`/setup delegation`), whose `matrix_setup.py` previews and writes under `setup`'s authority. Decision B12's "`setup` and `update` write it" is met by that call (decision B19); the `CLAUDE.md` wording does not change.

### I2. Steps

1. **Discover** (`matrix_setup.py discover`): installs from `host.md` (or the converted settings file), their allowed models and gateway ids, quota installs and their current state. If `## Agents on this machine` is missing or stale, stop and suggest `/setup scan` first.
2. **Ask preferences**, one question each: cost against quality (`economical`, `balanced` recommended, `best`); families to avoid, per row group (implementation, reviews, advice); whether two same-family installs should share work as a pool.
3. **Propose** (`matrix_setup.py propose --prefs <file>`): the method of part D gives each row's cells with one evidence line per candidate. The agent shows one row group at a time as a rendered grid, never the JSON: implementation (five shapes by level), then plan, then reviews, then advice and committee, then mechanical and image.
4. **Discuss and adjust**: the user changes a cell or accepts a group. A change the product rules of part F refuse (such as no `high` or above for volume shapes, and `xhigh` and `max` never a first pick) is refused with the rule's name. The first-dispatch effort ceiling on default cells (capping at `medium` at levels 1–3, and at `high` at levels 4–5) does not apply to explicit cells; when the user sets an explicit cell with an effort that bypasses that default ceiling (such as `high` for levels 1–3), `matrix_setup.py` warns once that the default ceiling is bypassed (the cell runs at its stated effort within the fixed product restrictions and keeps `reason-required`, decision B25 / Q2).
5. **Approve and preview**: Read back the edited grid and ask for approval. After Yes, `matrix_setup.py preview --cells <file>` prints the grid that would be written, the diff against the current file or the converted old section, and the parity note for any row that changes today's routing. The preview's token is the SHA-256 of the exact bytes to be written together with the digest of the `host.md` it was computed against.
6. **Write** (`matrix_setup.py apply --cells <file> --yes <token>`): only when the preview matches the approved edits and the recomputed token still matches (a `host.md` edited since the preview refuses with `preview stale`). It takes the `setup` lock, keeps a backup of any previous file (`decision-matrix.json.bak-<timestamp>`, at most 5), writes a temporary file in the data root, flushes it, checks it with `check`, and renames it over the target. A crash at any point leaves either the old file or the new one, each valid. A row the user did not confirm stays absent and uses the defaults.

Enforcers: `matrix_setup.py` refuses to write without a matching preview token, refuses product-rule violations and invalid files (script). The order of the conversation and its questions are advisory (agent judgment).

## J. Migration and parity

### J1. Before conversion (the legacy reader)

With source state `legacy` (part E7), the resolver's legacy reader parses `## Assignment matrix` with today's parser and builds the rows exactly as `run_choice.runs` does today, including roles (the `advisor` holder first for the `advisor` and `advisor.choose` rows and the committee's other seat, as the `advisor` references order it today, and dropped with its reason when ineligible, so the next pick takes the place: the ordinary `pick --kind advisor` order for `advisor` and the committee, the contrast rule directly for `advisor.choose`, each choose-mode pick with the choose tuple of part J2), `models` rules with domain selectors, `then` transitions on live quota (first eligible option), line levels for reviews, the visual and transcription rules, today's single-step `--retry`, and today's bare level-5 cells. None of the fixed-rule deltas of part J2 applies. Routing does not change until the user converts.

### J2. Conversion

`matrix_setup.py convert`, offered by the first `setup` or `update` (through `setup`, part I1) after the change. It compiles the legacy section without reading live quota:

- `installs` in line order; each line's levels and `works on`.
- For every (row, level) where a line's `model` or a `models` rule applies, the full candidate list today's `runs` would offer at first dispatch at that level, as an explicit cell, so pins keep their place and their capped effort. Each line's candidates are compiled from every option `run_choice.options` offers before quota is read (the primary and, on a family the legacy reader honours, its `then` alternative), never from the one option `runs` picks: the alternative becomes the next candidate on the same install with `when: "then"`, which keeps the legacy predicate and order (part E3). A `models` rule with a work-type selector becomes a `types` cell (`frontend`, the other listed types, and `*` for untyped work), so different pins for frontend and untyped work at one level survive.
- Levels where no pin applies become `{ "default": true }` ranges, so a stated row still covers its axis once.
- Reconversion keeps the filed gateway IDs of each install still listed in the assignment matrix. Converted rows omit candidates that name a model the gateway does not serve.
- Roles: the `plan` holder becomes the first candidate among the eligible candidates of the `plan` row at the levels its line covers, as today's code does (owner decision 08/12/2026, answer 35); only review role holders are widened across levels: a review role holder becomes the first candidate of its `review.*` row at every level (decision B14), with the pinned model when its line pins one and the default model otherwise. Converted role cells are `pin=explicit` only where the line pinned the model; otherwise the candidate is written with `"pin": "default"`, so only a matching owner-marked default can supply a role pin under part E8 (a schema field `convert` alone may write).
- On converted advice rows, `holder` restores the legacy stages. Ordinary advice and the default committee try the named install, the holder and surviving pick lines, report the independent pick's drops in line order, then try contrast. Direct attempts retain their effective primary pin even outside the line's pick levels. Choose mode tries only the named install, the holder and present non-coordinator contrast families in catalog order, then applies eligibility. Hand-authored rows omit `holder` and use their configured order.
- **Choose tuple and choose-mode eligibility.** `choose.md` sets the model and effort of every choose-mode pick, never the ordinary advice table. In the legacy reader, in conversion and in state `matrix` alike:
  - *Choose tuple* (the model and effort of a candidate no cell states): for a family at level L, the model of the family's ordinary `advisor` default at L (the first, where the default names two) at `medium`; at level 5 the default's frontier model at `high`. The holder takes its line's pinned model when the line pins one, else the choose tuple's model, with the choose tuple's effort. A `--named` install (part G2) takes the row's candidates on that install in row order when the row has any, and otherwise the choose tuple of its family. The default cells of a missing `advisor.choose` row take the choose tuple (part E6).
  - *Eligibility rule* (one rule, applied by the resolver to the final (install, model, effort) of every `advisor.choose` candidate after its path produced it: named, holder pinned or not, contrast, converted or explicit cell, or default cell). Model: a model below the family's strong tier is raised to the family's lowest strong-tier model the install serves (Codex Terra at levels 1-2 becomes `gpt-6.2-sol`, `why=choose-strong`); the rule never raises a model above that, so a strong pin stays strong; a family with no strong or frontier model the install serves is dropped `below strong`. Effort: `medium`, the default; `high` only at level 5 (the very complex decision of `choose.md`) on a frontier model, printed with `reason-required`. Any other effort becomes `medium` (`why=choose-effort`), a `high` on a strong model included, and `xhigh` and `max` never pass. So a level-5 holder pinned to Codex Sol dispatches `codex gpt-6.2-sol medium`, never Sol at `high`, while a level-5 holder pinned to a frontier model keeps `high` with the reason. The part F filters (family, lease Hosts) apply as on every row. On a retry the rule runs on each step part D5 generates, before the sequence's duplicate check and cursor: S and its step ids are built from the normalized tuples, a step the rule drops leaves S, and a step it turns into a tuple already earlier in its phase's sequence is skipped. So a choose-mode retry never dispatches an ineligible tuple (such as Sol at `high`) and never runs again the tuple that just failed: it advances to the next distinct eligible tuple, or answers `retry exhausted`.
- `Judge` is dropped (retired); `Consent` becomes `consent`.
- A host-config "Effort preference" is shown and offered as explicit cells (P6).

**What cannot convert.** When the section holds anything the schema cannot express exactly (a selector form outside the closed lists, more than 8 lines for one cell, a pool membership that today's picker treats differently from part E2's rule, a `then` whose legacy answer the `when: "then"` slot does not reproduce for every combination of ready, below a weekly floor and below the machine threshold on its two options, or a `mechanical` level-5 answer that the level-4 cell filtered by the installs' real level-5 eligibility does not reproduce, reported `not converted: mechanical level 5`, owner decision 08/12/2026, answer 34), `convert` writes nothing and the preview lists each case as `not converted: <class>`. The user stays on the legacy reader, fully supported, until they change the section or accept the listed loss explicitly.

Changed 12/12/2026 after real use, replacing the 09/12/2026 `pool holder` refusal. A twin is an install of the holder's family whose line matches apart from roles. At levels the legacy lines cover, conversion puts each `plan` or review twin directly after the holder as an ordinary candidate with the holder's model and effort, in legacy assignment order. The review holder alone is widened across levels, and its explicit role pin applies only to the holder. If this placement would change the order of the holder and its twins among eligible installs, `convert` reports `not converted: role twin order` with the holder, the twin and the review row. Putting the holder first and its twins directly after it in the assignment matrix makes that review order representable.

**Expected changes**, all listed in the preview by class with each affected (row, level):

1. Review holders now review at every level (decision B14).
2. A review role holder's place, and its twins' place directly after it, no longer depends on whether its line pins the review's model (twins added 12/12/2026 after real use); whether it may keep a same-family review still does (part E8).
3. Level-5 `implement.*` cells plan first (decision B6).
4. Volume shapes are capped at `medium` (decision B6).
5. `--retry` follows part D5.
6. Default `image` row: routes to Antigravity first, then Codex, once a live image run on the current `agy` is recorded (covering both the `agy` CLI's built-in image generator and the desktop app `app`); until that record exists, the default stays Codex for parity. This change of default once the record exists is the one intended parity difference in default routing (owner decisions 08/12/2026, Q4 and Q9).

**Recorded break, owner decision 09/12/2026** (decisions 37 to 42). Not a conversion class: the legacy reader and the defaults both carry it, so a converted file and the legacy reader still agree (except the decision-37 default-cell pin, which only the defaults carry: a converted file that leaves the Codex level-5 review cell to the defaults reads it as `pin=explicit`, the legacy reader as the holder's pin only), and both differ from the pinned baseline only in these cells (family, level: before → after):

| Row | Cell |
| --- | --- |
| `implement.*` (every shape), `plan`, `advisor`, `advisor.goal` | Codex L5: Astra `high` → Astra `medium` |
| `review.code`, `review.security` | Claude L4: Opus `medium` → Fable `medium`; Claude L5: Opus `high` → Fable `medium`; Codex L5: Astra `high` → Astra `medium`; Codex L5 default cell: `pin=default` → `pin=explicit` (decision 37, owner decision 10/12/2026; default cells only, so the legacy reader and the pinned baseline are unchanged) |
| `review.ui` | Codex L1-3: Terra `medium` → Sol `medium`; Codex L5: Sol `high` → Astra `medium`; Antigravity L1-2: Hydrogen `medium` → Neon `medium`; Antigravity L4-5: Carbon `high` → Neon `high` |
| `advisor.choose` | Codex L5 choose tuple: Astra `high` → Astra `medium` |
| `committee` | Codex coordinator seat, L4-5: Astra `high` → Astra `medium` |
| Every `review.*` row | An Antigravity `app` pin → the row's default model on the headless transport (legacy reader); an `app` candidate → dropped `no desktop review` (confirmed matrix); `review_route.py` form for Antigravity: `desktop` → `headless` |

**Recorded break, owner decision 26/12/2026** (decision 46). The legacy reader and the defaults use the nine updated cells. The Codex level-5 security-review default resolves with `pin=default` after removal of its mark.

**Write.** `convert` writes only `decision-matrix.json`, by the procedure of part I2 step 6, with `source.legacy_digest` set to the converted section's digest. It does not touch `host.md`: the section stays in place, so an older plugin version on this machine, or a mixed install across hosts, keeps reading it, and the new resolver ignores it while the digest matches (state `matrix`). There is no two-file write, so there is no half-converted state.

### J3. Parity proof

Two separate proofs, both in pull request 1, both against a pinned baseline: the `main` commit pull request 1 starts from. If pull request 470 (twin spread) has merged by then, the baseline includes it; if not, the baseline is the commit before it, and 470's spread is a listed change of its own pull request, not of this one.

Re-pinned on 09/12/2026 to the `main` commit spec pull request 2 starts from (`ca32290f`), because routing changed on `main` after pull request 1's baseline (`41e46dee`): the owner decision of 08/12/2026 (first eligible install per family, no spread), `no eligible runner` for a valid query with no survivor, base merges, the `self` marker and a five-line cap without the moved holder's sixth line. Decision B11 ("a user who states nothing keeps today's routing exactly") ranks above the pinned commit, so the legacy reader follows today's code and both proofs run against the new baseline (coordinator decision 09/12/2026 under B11; the owner may override).

The 18/12/2026 quota decision re-pins eligibility at 5%, machine threshold overrides, weekly-floor drops in implementation and review, `then` switches and review-role twins.

1. **Legacy-reader parity.** The resolver in state `legacy` against the scripts at the baseline: equal answers (lines, order, `why`, drops) for every kind and level, over the generated set of `higher-model-reviews.md` F6 (at least 1,500 hosts) and, as required coverage beyond random generation, named differential cases for: domain selectors (frontend and untyped pins at one level), pin provenance (pinned and unpinned role holders), `then` transitions (each option eligible, below a weekly floor or below the machine threshold, including both options out and the resulting drop reason), the `advisor` role holder in advice, choose mode and the committee (a holder that is not the first line, and the same holder made ineligible by family, lease Hosts and quota), a choose-mode fixture whose holder the lease excludes and where the ordinary `pick --kind advisor` order and the contrast rule pick different eligible families (choose mode must take the contrast pick in both states), a low-level Codex contrast (level 1, the holder ineligible, Codex the only eligible contrast family: both states dispatch `codex gpt-6.2-sol medium`, never Terra dropped `below strong`), a user-named agent in advice and choose mode, eligible and ineligible, a named install absent from the converted `advisor.choose` row (its choose tuple in both states), and a level-5 `advisor` holder pinned to a strong-tier model (Codex Sol, the holder eligible: both states dispatch `codex gpt-6.2-sol medium`, never Sol at `high`), each choose-mode case asserting the dispatched install, model and effort, not only the family, absent levels, line order, quota changes, weekly floors, one or two author families, the invalid-matrix answers. The legacy side of the advisor cases is the procedure the `advisor` references describe at the baseline, composed from `route_pick.py` and the role read.
2. **Conversion parity.** For the same set and cases, the converted file resolved in state `matrix` against the legacy reader: answers differ only in the six classes of J2 and the Codex level-5 code-review product pin of decisions 37 and 46 (the five structural changes plus the `image` row default change once a live `agy` image run is recorded, which is the one intended parity difference), each difference listed by class. Then quota changes after conversion (a primary pool falling below its threshold and recovering) must switch `when: "then"` slots exactly as the legacy reader switches `then`. One named case runs in state `matrix` only, on a confirmed matrix that omits `advisor.choose`: at level 1, with Codex the only eligible family, the default path dispatches `codex gpt-6.2-sol medium`, never Terra dropped `below strong`; it asserts the install, model and effort. One named retry case runs in state `matrix` only, on a confirmed level-4 `advisor.choose` row whose first candidate is Codex Sol at `medium`: after that tuple failed, `--retry-from` answers the next distinct eligible tuple in the row (never Sol at `high`, never Sol at `medium` again), and on a row with no distinct eligible tuple left it answers `retry exhausted`; both assert the answer's install, model and effort or outcome.

Re-pinned again on 09/12/2026 for the owner's recorded break (decisions 37 to 42) and for nothing else: `tests/fixtures/parity-baseline/run_choice.py.baseline` carries exactly the edits `tests/decision_matrix_fixture.py` lists in `REPINNED` (the review, `plan`, `advisor` and `implement` cells of part J2's break table, and the `app` pin on review kinds), and the advice procedure in `tests/decision_matrix_baseline.py` takes the catalog's Astra and Fable effort for the level-5 choose tuple and the committee seat. A test reverses each edit and checks the pinned blob, so both proofs still show exact parity for every other row and cell.

Decision 46 re-pins exactly the nine cells listed in its table. The reversible edits in `REPINNED` preserve the original blob check.

The generated host count alone is not coverage: the pull request lists each named case with its result.

### J4. Activation, rollback and cleanup

- **Activation** is per machine and per user: a confirmed file in state `matrix`. No code path writes a file before pull request 4.
- **Rollback**: `matrix_setup.py rollback` (offered by doctor and by `/setup delegation`) needs the user's yes on a preview, like `apply`, and validates its target before it publishes anything:
  - **To a backup.** The chosen backup must pass `check` and resolve to state `matrix` against the current `host.md` (its `legacy_digest` matching the section there, or the section gone). The current file is first copied to a new backup, written to a temporary file and renamed into place, so the backup is published atomically; then the chosen backup's bytes are written to a temporary file, flushed, checked and renamed over the active file. The active file is never moved away first, so a crash at any step leaves the old file or the restored one, each valid.
  - **To no file.** Allowed only while `host.md` holds an `## Assignment matrix` that the legacy reader accepts as usable, checked under the `setup` lock just before the change. The current file is copied to a backup as above, then removed, and the legacy section rules again (state `legacy`).
  - **Neither.** With no valid backup and no usable legacy section (after `retire-legacy`), rollback refuses with `no rollback target` and changes nothing; the fix is `/setup delegation`.
  Fault injection covers a crash at each step, a backup that fails `check`, a missing backup, and every case after `retire-legacy`.
- **Cleanup** of `## Assignment matrix` from `host.md` is a separate, later step (`matrix_setup.py retire-legacy`), offered only from the release after the one that ships conversion, only in state `matrix`, with a preview, a yes and a backup of `host.md`, written atomically. A crash before or after it leaves a usable state: the file in state `matrix` with or without the section. Doctor reports a leftover section beside a matching file as information, not as a fault, until cleanup is offered.

### J5. Update note and migration step

`skills/update/references/upgrades.json` gains `0.4.0/decision-matrix`: "Routing can now read `decision-matrix.json`. Run `/setup delegation` to convert your assignment matrix; until then routing reads it as before." Action: may. `upgrade_state.py` gains a `decision-matrix` step (open while the state is `legacy`, done in state `matrix`), and its `matrix`, `roles-retired`, `levels-retired` and `levels` steps count a file in state `matrix` as done, so a completed past migration is not reopened when the section is later removed.

## K. Sample data (replace with your own)

### K1. Sample evidence table, read 07/12/2026

**Sample.** These figures are dated, partial and supplied for the worked example; a user's setup replaces them with the evidence its catalog carries. This table is the example's one general citation (decision B20); the shipped catalog records its own sources.

| Benchmark | Class | Source, date | Opus 5.5 medium | Opus 5.5 high | Rows it informs (sample mapping, assumption) |
| --- | --- | --- | --- | --- | --- |
| Terminal-Bench 4.0 | vendor-reported | Anthropic launch charts as cited by Apidog, read 07/12/2026 | 57.6 | 64.2 | `implement.fix`, `implement.migrate` |
| FrontierCode 1.1 | vendor-reported | same | 54.6 | 54.0 | `implement.feature`, `implement.design` |
| CursorBench 4.0 | vendor-reported | same | 52.5 | 56.0 | `implement.feature`, `implement.fix` |

On all three, Sonnet 5.5 at high scores below Opus 5.5 at medium (same source; the Sonnet figures are not recorded here).

| Model | BenchLM coding score (independent measurement, 06/12/2026) |
| --- | --- |
| Codex Astra | 88.3 |
| Claude Opus 5.5 | 88.1 |
| Claude Sonnet 5.5 | 86.3 |
| Codex Sol | 80.9 |
| Codex Terra 6.1 | 80.1 |

No standardized-harness entry is in the sample. No per-model evidence for reviews, advice or image work is in it.

What the sample supports (inference): `high` on Opus pays on terminal-heavy and repair work (+6.6, +3.5) and not on FrontierCode (-0.6, a tie under P1); Sonnet at high never beats Opus at medium, so no Sonnet `high` cell; Sonnet is 1.8 points below Opus (a tie under P1), so the cheaper Sonnet takes volume and low-level rows; Astra and Opus tie at the top; Sol and Terra tie (0.8), so Terra takes cheap rows and Sol takes reasoning-heavy `fix` cells. The Terra figure is for 6.1 only.

### K2. Worked example (sample: one user's matrix, not a default)

Installs: `claude`, `codex`, `antigravity`. Read each cell as `install model effort`, `>` meaning "then". Model words are short names for catalog ids. Each cell is labelled: **S** supported by the K1 sample, **I** inferred from it, **P** user preference with no evidence claimed. Cells carry no per-cell research trace (decision B20); every review, advice, committee and image cell is **P**. Every list in the example meets the candidate floor of part E10 (two candidates, three where this user's choices give three).

| Row | L1-2 | L3 | L4 | L5 |
| --- | --- | --- | --- | --- |
| implement.mechanical | claude sonnet medium > codex terra low (I) | claude sonnet medium > codex terra medium (I) | claude sonnet medium > codex sol medium (I) | plan, then claude sonnet medium > codex sol medium (I) |
| implement.feature | claude sonnet medium > codex terra medium (I) | claude opus medium > codex sol medium (I) | claude opus medium > codex astra medium (S) | plan, then claude opus medium > codex astra medium (I) |
| implement.fix | claude sonnet medium > codex sol medium (I) | claude opus medium > codex sol medium (I) | claude opus high > codex astra medium (S) | plan, then claude opus high > codex astra medium (I) |
| implement.migrate | claude sonnet medium > codex terra medium (I) | claude sonnet medium > codex sol medium (I) | plan, then claude sonnet medium > codex sol medium (P) | plan, then claude sonnet medium > codex sol medium (P) |
| implement.design | as feature | claude opus medium > codex astra medium (I) | claude opus high > codex astra medium (I) | plan with advisor, then claude opus medium > codex astra medium (P) |

Every effort above is within today's first-dispatch ceiling, which under owner decision 08/12/2026 (Q2) applies to default cells while confirmed cells run at their stated effort. This user chose to keep Antigravity out of implementation rows (P): a preference of this example, not a product rule (decision B18); another user may put Antigravity in any row. UI modifier in this example: the `claude` candidate's Sonnet becomes Opus at the same effort, at every level (P).

Other rows (all **P**, pending evidence):

| Row | Cell |
| --- | --- |
| plan | L1-3: claude opus medium > codex sol medium; L4-5: claude opus high > codex astra medium |
| review.code, review.security | L1-3: codex sol medium > antigravity neon medium > claude opus medium; L4-5: codex astra medium > antigravity neon medium > claude fable medium (owner decisions 09/12/2026, 37, 38 and 41) |
| review.docs | codex sol medium > claude sonnet medium |
| review.ui | L1-3: antigravity neon high > codex sol medium > claude opus medium; L4: antigravity neon high > codex sol high > claude opus medium; L5: antigravity neon high > codex astra medium > claude opus medium (owner decisions 09/12/2026, 39 to 41; a confirmed cell runs at its stated effort, part E6) |
| advisor, advisor.goal | codex astra medium > claude opus medium |
| advisor.choose | codex sol medium > antigravity neon medium > claude opus medium |
| committee | coordinator seat, by the coordinator's family: claude opus medium / codex astra medium / antigravity neon medium; other seat: codex astra medium > claude opus medium > antigravity neon medium; no third seat stated |
| mechanical | codex terra low > claude haiku low |
| image | codex default model (today's override) > antigravity app |
| judge | fixed: the host's small model (`host-managed`), not stated in the file |

Resolution examples:

- **Claude authored, level 3, code review.** The bindings record `claude` with Opus (quota and family `claude`). `codex sol medium` first, then `antigravity neon medium` (family `antigravity`, credited only when the run reports its model, part E8). Had `codex sol medium` failed with a rate-limit error, the coordinator would resolve again and, with Codex out in the live reply, take `antigravity neon medium` without asking (decision B22); `claude opus medium` is dropped as the author's family: it is `pin=explicit`, but Opus does not rank above the author's Opus.
- **Two author families, level 4, code review.** The bindings record `claude` with Sonnet and `codex` with Sol. `codex astra medium` is the first explicit Codex candidate and Astra ranks above Sol. `antigravity neon medium` goes first when reachable with usable quota. Otherwise Astra takes the review, marked `assigned-higher-model`. If Astra is unavailable, the qualifying `claude fable medium` pin can take the review (Fable above Sonnet). With a missing Codex author model, only the Fable pin qualifies.
- **Higher model rejected.** A Claude-authored change whose bindings record Opus, reviewed by a `claudegw` gateway id: the id has no rank (part E9), so the review never counts as higher, and its `family` is `unknown`, so it never counts as independent.

The same example as JSON (excerpt; pull request 1 adds the complete file as a fixture that `check` must pass):

```json
{
  "schema": 1,
  "consent": "2026-12-07",
  "source": { "legacy_digest": null, "converted": null },
  "installs": { "claude": { "levels": [1, 5] }, "codex": { "levels": [1, 5] }, "antigravity": { "levels": [1, 5] } },
  "pools": {},
  "modifiers": { "ui": { "claude": { "from": "claude-sonnet-5-5", "to": "claude-opus-5-5" }, "levels": "1-5" } },
  "rows": {
    "implement.fix": {
      "1-2": [ { "install": "claude", "model": "claude-sonnet-5-5", "effort": "medium" },
               { "install": "codex", "model": "gpt-6.2-sol", "effort": "medium" } ],
      "3":   [ { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" },
               { "install": "codex", "model": "gpt-6.2-sol", "effort": "medium" } ],
      "4":   [ { "install": "claude", "model": "claude-opus-5-5", "effort": "high" },
               { "install": "codex", "model": "gpt-6.2-astra", "effort": "medium" } ],
      "5":   { "plan": true,
               "run": [ { "install": "claude", "model": "claude-opus-5-5", "effort": "high" },
                        { "install": "codex", "model": "gpt-6.2-astra", "effort": "medium" } ] }
    },
    "implement.design": { "1-2": { "as": "implement.feature" }, "3": [ ... ], "4": [ ... ],
                          "5": { "plan": true, "advisor": true, "run": [ ... ] } },
    "review.ui": { "1-3": [ { "install": "antigravity", "model": "gemini-4-neon", "effort": "high" },
                            { "install": "codex", "model": "gpt-6.2-sol", "effort": "medium" },
                            { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" } ],
                   "4": [ ... ], "5": [ ... ] },
    "committee": { "all": { "coordinator": { "claude": { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" },
                                             "codex": { "install": "codex", "model": "gpt-6.2-astra", "effort": "medium" },
                                             "antigravity": { "install": "antigravity", "model": "gemini-4-neon", "effort": "medium" } },
                            "seats": [ { "install": "codex", "model": "gpt-6.2-astra", "effort": "medium" },
                                       { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" },
                                       { "install": "antigravity", "model": "gemini-4-neon", "effort": "medium" } ] } },
    "image": { "all": [ { "install": "codex", "model": "default", "effort": "medium" },
                        { "install": "antigravity", "model": "app", "effort": "app" } ] }
  }
}
```

The `[ ... ]` placeholders mark the excerpt only. `codex` with model `default` needs the catalog to accept `default` for Codex as it does for Antigravity (Q4); under owner decisions 08/12/2026 (Q4 and Q9), default `image` routing moves to Antigravity first once a live image run on the current `agy` is recorded.

## L. Plan of pull requests

Each pull request carries its tests, runs the test modules `select_tests.py` lists and `check-references.py`, and states the behaviour it may change. All are code (instruction files or scripts), so each needs code and security reviews. Each updates, in the same pull request, every product and privacy surface its user-visible change touches ([docs/rules/conventions.md](../rules/conventions.md) "Docs that describe the product").

1. **Dark resolver, schema and parity.** `decision_matrix.py` (resolve, configured, potential, rank, summary, check, show, defaults), `matrix_defaults.json` generated once from today's `MATRIX` and constants, the legacy reader, the JSON reader with the source states and refusal classes of part E7, the CI copy group. Tests: schema refusals (one per class), source states, effort normalization, the retry sequence (capped, exhausted, no eligible, origin changed, repeated install, pool reorder), pool validation and ordering, the expansion order of part D6 on every entry path (default, explicit, alias, modifier, pool, retry), and both parity proofs of J3 against the pinned baseline. Behaviour change: none (no consumer calls it). Note (09/12/2026): the baseline was re-pinned in spec pull request 2 to that pull request's base, and the legacy reader moved with it (part J3; coordinator decision under B11, the owner may override).
2. **Consumers and readers on the resolver, legacy state only.** Every row of part G2's table and its reader tests, the ledger's new `authors` subcommand, the `quota`, `family` and `actual_model` ledger fields, the evidence id type of part E9, `--shape` and `--ui`, the G5 end-to-end test (with a test-placed file). The resolver reads a JSON file only in tests: no writer exists yet, so users stay in state `legacy` or `none`. Behaviour change: none for routing (parity test); for merge evidence, the families of part E8 (a review whose evidence family is `unknown` no longer counts as independent). If the new ledger fields reach a usage event, `SCHEMA` in `scripts/fnl_metrics.py`, `docs/specs/usage-metrics.md` and `PRIVACY.md` change here. Approved together with pull request 2 before it merges: the updated [CLAUDE.md](../../CLAUDE.md) "Reviews" wording (owner decision 08/12/2026, Q7, with decision B21's first-explicit-pin rule), which updates the enforcers that read families.
3. **Guard and pointers.** `tests/test_decision_source.py` with its fixtures, the outcome tests of G4, the generated block of `models.md` with its render check, pointer prose in `route.md`, `grade.md`, `models.md`, `parallel-dispatch.md`, `advisor` `SKILL.md` and references, `afk` `decide.md`, `host-template.md`, `review-gate` `references/reviewers.md`, the help pages these touch. Behaviour change: routing is unchanged except the `image` default, which moves to Antigravity first for users with no matrix or legacy section once a live `agy` image run is recorded (part E6, Q4 and Q9).
4. **Activate the writer.** Only after pull requests 1 to 3 have merged and a compatibility check passes: an older plugin reading a converted machine (section intact, routes as before), a newer schema read by this version (state `unsupported` with the section), and fault injection on `apply`, `convert` and `rollback` (a crash before and after rename, a `host.md` edited after preview, a concurrent `setup`). Then `matrix_setup.py` discover, propose, preview, apply, convert, rollback, drift; `setup` `references/matrix.md` and `features/roles.md`; doctor checks and grid in `checkup.py` and `references/check.md`; `upgrades.json` note and `upgrade_state.py` step; the doctor assertion in G5; and the product docs this makes visible: `README.md`, `skills/help/references/map.md`, `tips.md`, `troubleshooting.md`, the `delegate` and `setup` help pages, `docs/how-it-compares.md` and the `docs/diagrams/` sources. Behaviour change: setup offers conversion and writes `decision-matrix.json` after the user's yes; `host.md` is not changed.
5. **Retire the old authority.** In the release after pull request 4's. Gate: every reader of part G2 is on the resolver (a test fails while any import of `run_choice.MATRIX`, `route_pick.MATRIX` or `assignments.choose_model` remains outside the legacy reader). Then remove the wrappers and the re-export, add `matrix_setup.py retire-legacy` (part J4) with its docs and the rollback fault injection after it (part J4, "Rollback"), and set the status lines of the superseded specs. Behaviour change: cleanup of the section becomes available, on the user's yes.

## M. Acceptance criteria

- [ ] AC1 One module answers every (row, shape, level) query; every consumer and reader of part G2 calls it, and none holds a model table, a level filter or an effort rule of its own (the outcome tests of G4 pass, the lint passes, code review confirms).
- [ ] AC2 In state `legacy`, every answer equals the pinned baseline's over the J3 generated set and named cases.
- [ ] AC3 After conversion, answers differ only in the classes J2 lists (the five structural changes, plus the conditional `image` row default change in force only after a recorded live `agy` image run, which is the one intended parity difference), a `when: "then"` slot switches with quota as legacy `then` does, including when neither option is eligible, and the `advisor` role holder keeps its place and its fallthrough, in choose mode by the choose-mode order and choose tuple of part J2 (a low-level Codex contrast dispatches Sol at `medium`, a named install absent from the row gets its choose tuple, and a level-5 holder pinned to Codex Sol dispatches Sol at `medium`, never `high`); the choose-mode eligibility rule of part J2 holds on every final choose-mode tuple, and a confirmed matrix that omits `advisor.choose` dispatches `codex gpt-6.2-sol medium` for a level-1 Codex default candidate; a choose-mode retry after Codex Sol at `medium` failed advances to the next distinct eligible tuple, never Sol at `high` or Sol at `medium` again, and reports `retry exhausted` when none remains.
- [ ] AC4 A review-role holder whose implementation levels are 3-5 reviews level 1-2 work.
- [ ] AC5 A gateway install is offered only the ids its entry lists; a review by one never counts as a higher model or as independent, and its id never appears on an evidence surface. Only a gateway marked `"local": true` has a machine-wide slot.
- [ ] AC6 Every source state and refusal class of E7 has a test; an invalid or newer file never routes through the strength table, and doctor shows the class.
- [ ] AC7 The G5 end-to-end test passes: one cell changed, every consumer reflects it.
- [ ] AC8 `models.md`'s generated block equals `render-models`; no hand copy of the table remains.
- [ ] AC9 `matrix_setup.py apply`, `convert` and `rollback` write nothing without a matching preview token, keep a backup published atomically, and leave a valid, usable configuration after a crash at any step; `rollback` refuses without a valid backup or a usable legacy section, also after `retire-legacy`; conversion never changes `host.md`.
- [ ] AC10 `--retry-from` follows D5, never escalates a volume shape above its cap, and ends in one of its named outcomes.
- [ ] AC11 Every level-5 `implement.*` answer in state `matrix`, by default, explicit cell or alias, prints a plan line from the `plan` row before its run lines.
- [ ] AC12 A Claude model run through Antigravity whose run reports that model is recorded and counted as family `claude` for independence. A run whose model is not reported has evidence model `unknown`, whatever its argv or program version, and never earns a higher rank; its evidence family is the transport's family only on a transport the catalog marks single-family (a non-gateway Claude or Codex program), where it counts for independence, and `unknown` on every other transport (an `app` run, Antigravity, a gateway), where it earns neither. A silent substitution with no actual id never yields the requested model as evidence, also on a program version where another account ran the requested model.
- [ ] AC13 `--retry-from` identifies one step by exact level, phase, routing inputs and tuple; a level-5 plan and run on one install retry separately, each within its own phase, and a stale cursor answers `retry origin changed` with the failed tuple excluded from its own phase only (a stale execution cursor never returns a planner, also when the planner and the executor share a tuple), or `retry origin changed; restart` when its phase is gone.
- [ ] AC14 A candidate whose dispatch failed for a cause other than quota, passed with `--out failed:<install>:<model>:<cause>`, is out for the rest of the step with its cause in the drop line, also across a later resolve. A quota cause and the earlier `dispatch:` and `reading:` forms are refused, and the live reply alone decides quota. The next candidate of a review row needs no yes.
- [ ] AC15 `check` reports every list below two candidates as `thin row`, `propose` fills lists to two where the eligible set allows, and conversion adds no candidate.

## N. Proposed (agent proposals; the owner decides)

| # | Proposal | Recommendation | Cost |
| --- | --- | --- | --- |
| P1 | Tie margin for evidence | 2 points on a 100-point scale | A fixed number; benchmarks with other scales need a per-benchmark margin in the catalog |
| P2 | Ledger minimum sample | 20 finished dispatches per candidate per row within 90 days, and a 15-point difference in the measured rate | Most users will not reach it for rare rows; those stay on public evidence |
| P3 | Split exclusions | `unavailable` stays a product rule; `dominated` becomes a default the user may override with an explicit cell | One more catalog flag |
| P4 | `media` modifier | Today's transcription rule becomes a default modifier for `--type transcription` | One more modifier to explain |
| P5 | Row list refinements | Add `implement.prose`; keep video, three-d and transcription as domains | A sixth shape for the coordinator to choose |
| P6 | "Effort preference" in `host.md` | Converted to explicit cells at conversion, then removed | The preview grows for users who set it |
| P7 | Old `--kind` words | Accepted as aliases for one minor release, with a one-line notice; the ledger records the new keys and `summary` maps old records | Two vocabularies for one release |
| P8 | Gateway id charset | `[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}` for argv only; the opaque key of part E9 on every evidence surface | Two forms of one id; tests cover the round trip |
| P9 | Candidates per cell | `propose` offers at most 4; a list the user confirms has no maximum (owner decision, 18/12/2026) | A confirmed list can be longer than setup proposes |

## O. Owner questions (answered 08/12/2026)

- **Q1 Project override.** Answered 08/12/2026: see part B; approved project settings may override only `implement.*` and `plan` rows by reordering or removing existing candidates without adding installs or touching `review.*`, doctor shows the effective grid per repository, the guard covers the project file, and this ships in 0.4.0.
- **Q2 Effort ceiling.** Answered 08/12/2026: see part B; the first-dispatch effort ceiling (capping at `medium` at levels 1–3 and at `high` at levels 4–5) applies to default cells only, while confirmed cells run at their stated effort within the unchanged product rules of part F (no `high` on volume shapes, `xhigh` and `max` never a first pick), keeping `reason-required` and triggering one setup warning when bypassing the default ceiling.
- **Q3 Codex `light`.** Answered 08/12/2026: see part B; the catalog maps only effort words the installed CLI offers, so with Codex 0.174.0 setting effort through `-c model_reasoning_effort=<word>` and listing none under `codex exec --help`, the catalog records no `light` word and uses the words `models.md` records.
- **Q4 `image` default.** Answered 08/12/2026: see part B; image generation goes to Antigravity first (CLI generator and desktop app), then Codex, taking effect once a live image run on the current `agy` is recorded, while the default row stays Codex until then for parity as the one intended parity difference.
- **Q5 Committee default.** Answered 08/12/2026: see part B; the default `committee` cell reproduces today's pair of the coordinator's family plus the advisor pick of another family, and user cells configure candidates per seat rather than the seats themselves.
- **Q6 Evidence classes.** Answered 08/12/2026: see part B; resolved by part D2 using one cohort source per row, highest class first, without averages or pairwise comparisons.
- **Q7 `CLAUDE.md` wording.** Answered 08/12/2026: see part B; the owner approves the new "Reviews" wording together with pull request 2 before it merges.
- **Q8 Release.** Answered 08/12/2026: see part B; the decision matrix ships in 0.4.0 together with `advisor.goal`.
- **Q9 `image` and `app` cells.** Answered 08/12/2026: see part B; candidates with `model: "app"` and `effort: "app"` are allowed for Antigravity only, with `family` `unknown`.
