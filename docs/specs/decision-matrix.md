# Decision matrix: one table for every helper, model and effort choice

Status: draft, spec only (no code); owner decisions 07/12/2026; proposed for 0.4.0. The parts marked "Proposed" and the "Open questions" wait for the owner.

This spec replaces, once its code lands, the routing parts of [assignment-matrix.md](assignment-matrix.md), [matrix-models.md](matrix-models.md) and [plan-kind.md](plan-kind.md), and the per-line choice of [higher-model-reviews.md](higher-model-reviews.md) part F. It keeps the quota decision of [routing-resolver.md](routing-resolver.md), the review kinds of [review-kinds.md](review-kinds.md), the install names of [codex-installs.md](codex-installs.md) and the independence rules of [CLAUDE.md](../../CLAUDE.md) "Reviews" unchanged.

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
2. **A method, not a matrix.** The product ships a way to build a matrix, never one person's matrix. The rows are product-defined and the same for every user. The columns are per user: the installs that user has set up. The cells (which install, model and effort take a row, in what order) differ per user. The owner's own choices are input for the worked example only and never become product defaults.
3. **Rows.** Implementation is keyed by shape and level. Shapes: `mechanical` (renames, bumps, applying a known pattern), `feature` (new behaviour in a known architecture; the default), `fix` (a bug with a reproducer: reasoning-heavy, short output), `migrate` (refactors, migrations, bulk tests: volume), `design` (architecture, algorithms, concurrency, security, data model). UI work is a modifier that swaps the Claude candidate's Sonnet for Opus at the same effort, not a shape. Other rows: `plan`, `review.code`, `review.security`, `review.docs`, `review.ui`, `advisor`, `advisor.goal`, `advisor.choose`, `committee`, `judge`, `mechanical` (re-post, relay), `image`. `judge` is always the host's small model: a product rule, not a row users fill. Shape and level stay separate axes, and the domain `--work-type` (frontend, design, image-generation, ...) stays apart from shape. The spec may refine the list with reasons.
4. **Scope.** The table covers every place the plugin picks a helper, a model or an effort. Roles are not a separate mechanism: a role is the candidate list for that row.
5. **Method inputs.** The user's installs with their models and efforts; public evidence, weighed standardized harness above independent measurement above vendor-reported; the user's own ledger (`ledger.py summary --scorecard`), with a minimum sample before it overrides public evidence; the fixed rules (review independence by author family, the review kinds a pull request needs, no high effort for volume work, plan split at the top level).
6. **Rules the method applies.** Never high effort for volume shapes (`mechanical`, `migrate`). At the top level, planning is split from implementation: the `plan` row plans and the row's own cell executes. `--retry` raises effort one step on the same install, then moves up one model in the family, then goes to the next candidate. Each family has its own effort words (for example Codex `light` is about `low`), normalized by the resolver.
7. **One resolver.** Exactly one module resolves a (work kind, shape, level) row into its ordered candidates. `route_pick.py`, `review_route.py`, `run_choice.py`, the advisor and committee pickers, the ledger's rank check, `setup` (recommend and preview) and doctor call it. None keeps its own table, filter or effort rule. After resolution the only filters are quota (with the spread between installs of a family from pull request 470), reachability, and the review independence rules of [CLAUDE.md](../../CLAUDE.md) "Reviews" (author families, higher-model exception), which stay unchanged.
8. **Prose points, never restates.** Skill and reference text tells the agent to run the resolver and use what it prints; it never lists models, efforts or orders. Any table a user reads (the setup grid, the doctor view) is rendered from the resolver.
9. **A guard.** A test in `tests/`, run by CI, fails when a model id, an effort word tied to a level, or a routing order appears outside the resolver and its defaults file, with a short allowlist for docs that only describe the grammar.
10. **Acceptance.** Change one cell, and every consumer (pick, review route, advisor, ledger check, doctor) reflects it with no other edit; the code pull requests prove it with one end-to-end test.
11. **Defaults and parity.** The built-in table becomes the default the resolver uses where the matrix states nothing. A user who states nothing keeps today's routing exactly; the code pull request proves parity. The duplicated copy in `models.md` is removed or generated.
12. **Storage.** The matrix is a separate JSON file, `decision-matrix.json`, in the data root next to `host.md`, on the user's machine. It has a `schema` version and is read only by the resolver. Only `setup` and `update` write it, through `matrix_setup.py`, with a preview, an explicit yes and a backup. `host.md` keeps install facts (paths, config folders, quota installs, posting). `## Assignment matrix` and its roles move into the JSON file, where a role is a row. Users never read the file: `setup` and doctor render the grid.
13. **Schema parts.** `pools` (same-family installs that share a column and are spread by quota); `rows` keyed by the fixed vocabulary (kind, shape, level range), each an ordered array of `{install, model, effort}` in preference order; a gateway model id for a `claude<suffix>` install (bounded charset, argv only, ranks as unknown for the higher-model rule); the level-5 plan reference; refusal of an unknown key, a level gap, or a model that does not belong to its install.
14. **Reviews.** A review role is the candidate list for that review kind; its holder reviews at every level, independent of its implementation levels.
15. **Migration.** On the first `setup` or `update` after the change, `matrix_setup.py` reads the old `## Assignment matrix` and its roles, converts them to `decision-matrix.json` and shows a preview. Only the user's yes writes the file, with a backup. Until then the resolver reads the old section exactly as today. Doctor reports a leftover `## Assignment matrix` after conversion. An `upgrades.json` note is added.
16. **The setup and update conversation.** In `setup`, and when `update` brings a new model or a changed rule, the agent builds the user's matrix with them: discover installs and quota, ask preferences (cost against quality, families to avoid for a kind of work), propose each row from the method with its evidence, and write only the cells the user confirms. It re-offers cells when the ledger has enough runs to change a recommendation.

## C. Inventory: every place that decides or states a helper, model or effort

Searched: `skills/`, `scripts/`, `agents/`, `hooks/`, `docs/`, the three plugin manifests and the two catalogs (07/12/2026, at `d3aee94a`). The manifests and catalogs state none. Copies kept identical by the CI copy groups (`.github/workflows/validate.yml`, step "Copies of shared skill files match"; `tests/test_shared_copies.py`) count as one place.

"Row" means the decision becomes a row of the table. "Column rule" means a fact or rule about an install or a model that the resolver applies to every row. "Product rule" means a rule the user cannot change (part F). "Pointer" means the text is replaced by an instruction to run the resolver.

| # | Where (file, function or section) | What it decides today | Becomes |
| --- | --- | --- | --- |
| 1 | Host config `## Assignment matrix`; parsed by `assignments.parse`, `choose_model`, `render` (copies in `scripts/`, `skills/{checks,delegate,review-gate,setup,tidy}/scripts/`) | Install order, levels per install, `works on`, `model`, `models` rules with `then`, roles, `Judge`, `Consent` | `decision-matrix.json` (part E). Line order becomes `installs` order; levels become the install's default levels (part E4); a pin becomes cells; roles become rows; `Judge` is dropped (retired); `Consent` moves to the file. `assignments.py` stays only as the migration reader |
| 2 | `run_choice.MATRIX`, `cell`, `_row` (copies in `scripts/`, `skills/delegate/scripts/`, `skills/review-gate/scripts/`) | Model and effort per kind, family and level | Default rows in the defaults file (part E6) |
| 3 | `delegate` [`references/models.md`](../../skills/delegate/references/models.md) "Matrix" | Hand copy of item 2 | Generated from the defaults file (part G3); hand edits fail CI |
| 4 | `run_choice.VISUAL_TYPES` and the level-3 branch of `cell` | Visual work on Claude takes Opus medium at level 3 | Default `ui` modifier (part E5) |
| 5 | Transcription branch of `run_choice.cell` | Codex transcription: Terra low to level 3, Sol medium from 4 | Default `media` modifier (Proposed P4) |
| 6 | `run_choice.EXCLUDED`, the Luna test in `choice` | Models never routed; Luna only for mechanical work | Column rule in the defaults catalog: `unavailable` (product rule) and `dominated` (default) (Proposed P3); Luna's restriction stays a product rule |
| 7 | `run_choice.capped`, `EFFORTS`, `TOP` | First-dispatch ceiling (medium to level 3, high at 4-5), retry step, top effort per family, Carbon's top `high` | Ceiling: default (Open question Q2). Top effort per model: column rule in the catalog. Retry: resolver (part D5) |
| 8 | `run_choice.LEVEL_FLOOR`, `below_floor` | Fable from level 4, Mythos at 5, on Claude installs | Product rule (part F), data in the catalog |
| 9 | `run_choice.FRONTIER` and the `reason-required` flag | Which models and efforts need a stated reason | Column rule: each catalog model has a tier; the flag stays a product rule |
| 10 | `run_choice.choice` Antigravity branches (`app`, `default`, suffix added, orchestrators' `planner` effort) | How an Antigravity model id carries its effort | Column rule: per-family effort encoding in the catalog (part E3) |
| 11 | `run_choice.runs` sort, `route_pick.pick` order | Line order; `plan` holder first; review holder first only when its line pins the review's model | Row order (the candidate list itself) |
| 12 | `run_choice.install_labels`, `quota_pool`; `assignments.pool` | Quota labels per install; Antigravity pool per model | Labels: install fact (stays). Pool per model: column rule in the catalog |
| 13 | `route_pick.py` (and pull request 470's `spread`, `five_hours_left`, `open_counts`) | Candidate lines, author-family drop, twin spread by 5-hour quota | Thin caller of the resolver; spread applies to a `pools` entry (part E2) |
| 14 | `review_route.review_states`, `effective_kind`, `review_pools`, `route.choose`, `higher` | Review families filtered by line levels; ui and docs fall back to the code route; holder and higher-model run | Review rows; the level filter is gone (decision B14); independence filtering stays in `review_route.py` but reads the resolved rows |
| 15 | `review_route.FORMS` | Claude `agent`, Codex `headless`, Antigravity `desktop`, ZCode `headless` | Column rule: the form follows the candidate (Antigravity model `app` is the desktop transport, a named model is headless) |
| 16 | `review_route.MODEL_RANKS`, `MODEL_ID`, `model_rank`, `named_rank` | Model ladder per family, for the higher-model rule | Catalog ladder (column rule); the rule stays in `review_route.py` and `merge_check.py` |
| 17 | `review_route.one_run` | Whether code and security share one run | Unchanged logic over resolved candidates |
| 18 | `merge_check.py` (`skills/review-gate/scripts/`) through `review_pools` | Which pools the fallback evidence reads | Reads the resolved review rows at every level |
| 19 | `route_task.py` `MATRIX`, `RETRY_EFFORT`, `CODE_ORDER` | Grade to tier, effort, budget, run form; capability order | Effort and order: resolver. Budget and run form stay (they are not model choices) |
| 20 | `delegate` [`references/grade.md`](../../skills/delegate/references/grade.md) "Decision matrix" and "Model and effort fit the work" | Tier and effort per grade, prose | Pointer; budget and run form stay |
| 21 | `delegate` `references/route.md` steps 1, 2, 3 and 5, "Planning phases", "Reviews" | Tier, preference, capability order, effort | Pointer |
| 22 | `delegate` [`references/models.md`](../../skills/delegate/references/models.md) "Tiers", "Strength overrides", capability order, escalation, exclusions, the agent sections' lineups | Tiers, overrides, orders, lineups | Generated from the catalog (part G3); strength overrides become rows or modifiers (Proposed P5) |
| 23 | `delegate` [`references/dispatch.md`](../../skills/delegate/references/dispatch.md) "Quota fallback" | Move up a tier needs the user's yes | Product rule; text points to the resolver for the next candidate |
| 24 | `delegate` [`references/host-template.md`](../../skills/delegate/references/host-template.md) "Effort preference"; `setup/scripts/checkup.py` (optional section) | A user-wide effort override | Converted into cells at migration (Proposed P6) |
| 25 | `advisor` [`SKILL.md`](../../skills/advisor/SKILL.md) "Picking the advisor" | Advisor role holder, else first other-family pick, else contrast; tier by difficulty | Rows `advisor`, `advisor.goal`; the other-family filter stays a product rule |
| 26 | `advisor` `references/choose.md` | Choose-mode advisor: other family in the lease's Hosts, strong or frontier, medium, high only when very complex | Row `advisor.choose`; the lease-host and other-family filters stay product rules |
| 27 | `advisor` `references/committee.md` | Two members of different families, one of the coordinator's; high reasoning, frontier when stuck | Row `committee` (seats, part E3) |
| 28 | `agents/navigator.md`, `agents/reviewer.md`, `agents/security-reviewer.md` frontmatter `model: inherit`, `effort: medium` | Claude Code subagent defaults | Cannot be a row (part H) |
| 29 | `judge.py` (`configured_judge`, `judge_source`); `checks` `references/judgments.md`; `tidy` `references/context-pressure.md` | Judge is the small host model on the fast tier | Row `judge`, product rule, resolved from the catalog's fast tier of the host family |
| 30 | `review-gate` `references/reviewers.md` | Reviewer commands take the model and effort `route_pick.py` prints | Pointer (already one; vocabulary updated) |
| 31 | `delegate` `references/agents/*.md` command forms | Where the model and effort go in each command | Stays (command grammar, not a choice); allowlisted |
| 32 | `setup/scripts/model_table.py`, `matrix_setup.recommend`, `agent_scan.py` (scan proposes tier-table ids) | Family ranking for recommendations, proposed model ids | Read the catalog through the resolver |
| 33 | `setup` `references/matrix.md`, `references/features/roles.md` | The interview and its examples | Rewritten for the conversation (part I); examples rendered or synthetic |
| 34 | `ledger.py start` rank (`route_pick.answer`, `rank`), `--pick-kind`, the effort choices | The preferred-order rank of a dispatch | Resolver query and rank |
| 35 | `help` `references/map.md`, `references/skills/delegate.md`, `references/skills/review-gate.md` | Effort and model mentions | Pointer |
| 36 | `update` `references/upgrades.json` | One note naming a model | Unchanged (a dated record); the new note of part J |
| 37 | [CLAUDE.md](../../CLAUDE.md) "Reviews" (model ladder, Fable and Mythos levels) | Owner-approved rule text | Stays; a test checks it against the catalog (part G4) |
| 38 | `evals/*/prompt.md` (three files) | Fixture prompts naming models | Allowlisted fixtures |

## D. The method: how a cell's candidates are derived

The method runs in `matrix_setup.py propose` (part I), never at dispatch time. At dispatch the resolver only reads cells and defaults.

### D1. Inputs

- **Installs.** From `host.md`: `## Agents on this machine` (present families, allowed models, `unverified` models), `## Coordinators and reach`, the quota installs, and every `claude<suffix>` and `codex<suffix>` install. A model an install does not list as allowed is never proposed. A gateway install proposes only its own listed ids.
- **Efforts.** The family's own effort words from the catalog (part E3).
- **Quota.** `quota_probe.py status`: which installs have plan limits, and their weekly floors. It shapes the proposal (a pool of two Codex accounts can carry volume rows), never the cell's order at dispatch, where the live filter decides.
- **User preferences.** Asked once (part I2): cost against quality on a three-step scale (`economical`, `balanced`, `best`), and families to avoid per row.
- **Public evidence.** The dated evidence table (part K1).
- **The user's ledger.** `ledger.py summary --scorecard` by install, model, effort and row.

### D2. Steps for one cell (row, level range)

1. **Eligible candidates.** Every (install, model, effort) the install serves, minus the product rules of part F (unavailable models, level floors, volume-shape effort limit, Luna restriction) and the user's avoided families.
2. **Evidence rank.** Compare candidates with the evidence that covers this row (part K1 maps benchmarks to rows). The highest evidence class that covers both candidates decides; a lower class only breaks a tie or fills a gap where no higher class covers them. Classes are never averaged together. Classes, highest first:
   1. *Standardized harness*: a public harness with a fixed scaffold, run by a party other than the vendor, with per-task results published.
   2. *Independent measurement*: third-party runs or aggregates without per-task results.
   3. *Vendor-reported*: the provider's own numbers, also on a public benchmark.
   A difference below the tie margin counts as a tie (Proposed P1: 2 points on a 100-point scale).
3. **Ledger override.** When both compared candidates have at least the minimum sample in the user's ledger for this row (Proposed P2: 20 finished dispatches each, within the last 90 days), the ledger's accepted-first-time rate decides instead of public evidence, if it differs by at least 15 points. Otherwise the ledger is shown beside the evidence and decides nothing.
4. **Preference.** Ties go to the cheaper candidate under `economical` and `balanced`, to the stronger under `best`. Cheaper means a lower tier model, then a lower effort.
5. **Fixed rules.** Apply part F: effort limits for volume shapes; at level 5, `implement.*` rows take a plan reference (part E4); `review.*` rows place at least one family other than the coordinator's first, so that the common case (the coordinator's family wrote the change) has an independent reviewer without falling back; the committee seats span distinct families.
6. **Order.** At most four candidates per cell (Proposed: enough for two families with two installs each). The proposal states, for each candidate, the evidence line behind its place.

The method never writes: its result is a proposal the user confirms cell by cell (part I).

### D3. Shape and level are set by the work, not the table

The coordinator sets the level (`grade.md`, 1 to 5) and the shape (part E1) per task, by agent judgment, and passes both to the resolver and to `ledger.py start`. A task with no shape stated is `feature`.

### D4. Effort words

Each family's words map onto one common scale, `low`, `medium`, `high`, `xhigh`, `max` (part E3). Cells store the family's own word; the resolver prints the family's word for the command and the common word for the ledger (`--effort`), so the scorecard compares families on one scale.

### D5. Retry

`--retry` (decision B6) takes the candidate that fell short and returns the next one:

1. the same install and model, one effort step up, up to the model's top effort in the catalog (`xhigh` only after `high`);
2. then the next model up the family's ladder on the same install, at the cell's effort;
3. then the cell's next candidate.

Product rules still hold: `mechanical` and `implement.mechanical` are never escalated (today's rule), `implement.migrate` never goes above `medium`, and moving up a tier still needs the user's yes as [`dispatch.md`](../../skills/delegate/references/dispatch.md) "Quota fallback" says. Enforcer: the resolver prints the step; the coordinator passes it (advisory, agent judgment). The caller names the run that fell short (`--retry-from <install> <model> <effort>`), because the resolver keeps no state.

## E. Schema of `decision-matrix.json`

Location: `<data root>/decision-matrix.json`, owner-only (mode 0600), beside `host.md`. Written only by `matrix_setup.py apply` (part I4). Read only by the resolver. Size cap 64 KiB. JSON with no repeated key (the reader refuses one, as `quota_probe` does).

### E1. Row vocabulary (product-defined, the same for every user)

| Key | What | Level axis |
| --- | --- | --- |
| `implement.mechanical` | Renames, bumps, applying a known pattern | 1-5 |
| `implement.feature` | New behaviour in a known architecture; the default shape | 1-5 |
| `implement.fix` | A bug with a reproducer | 1-5 |
| `implement.migrate` | Refactors, migrations, bulk tests | 1-5 |
| `implement.design` | Architecture, algorithms, concurrency, security, data model | 1-5 |
| `plan` | Spec Kit planning phases and any plan a level-5 cell refers to | 1-5 |
| `review.code`, `review.security`, `review.docs`, `review.ui` | The four review kinds of `review-kinds.md` | 1-5 (the reviewed work's level) |
| `advisor` | One second opinion | 1-5 (the question's difficulty) |
| `advisor.goal` | `/advisor goal` (replaces navigator in 0.4.0) | 1-5 |
| `advisor.choose` | The choose mode under an away lease | 1-5 |
| `committee` | Committee seats | none (one cell) |
| `mechanical` | Re-posting a review, relays, ledger chores | 1-4 (5 reads as 4, as today) |
| `image` | Image generation | none (one cell) |
| `judge` | The small host model; product rule, not writable | none |

Refinements proposed with reasons (Proposed P5): `implement.prose` for documentation and copy with no code change, because today's capability order differs for it (`models.md`: Codex first); and no `video`, `three-d` or `transcription` rows, because those are domains that filter installs (`works_on`), not kinds of work.

Old `--kind` words map onto keys: `implement` to `implement.<shape>` (default `feature`), `code-review` to `review.code`, `security-review` to `review.security`, `docs-review` to `review.docs`, `ui-review` to `review.ui`, `navigator` to `advisor.goal`, the rest unchanged (Proposed P7 for how long the old words stay accepted).

Modifiers (not rows): `ui` (decision B3) and, proposed, `media` (P4). The domain `--work-type` stays a filter on candidates whose install lists the type in `works_on`, and applies only to `implement.*` rows, as today.

### E2. Top level

```json
{
  "schema": 1,
  "consent": "2026-12-07",
  "installs": { "<install>": { ... } },
  "pools": { "<pool>": ["<install>", "<install>"] },
  "modifiers": { "ui": { ... } },
  "rows": { "<row key>": { "<levels>": <cell> } }
}
```

- `schema`: the integer `1`. A larger number is refused with "written by a newer version"; a smaller one is converted by `matrix_setup.py` only, with a preview.
- `consent`: the date the user confirmed the file, `YYYY-MM-DD`, a real date not in the future.
- `installs`: the columns, in the order used where the file states no row (part E6). Keys follow today's install grammar (`claude`, `codex`, `antigravity`, `zcode`, `claude<suffix>`, `codex<suffix>`, `zcode<suffix>`; `codexdefault` reserved). Each install must be recorded in `host.md`; one that is not is reported by doctor and offers nothing.
- `pools`: named groups of installs of one family that share a column. A cell may name a pool where it names an install; the resolver orders the pool's members by pull request 470's rule (most 5-hour quota left, then fewer open dispatches, then the order in the pool). Pool names `[a-z][a-z0-9-]{0,23}`, never equal to an install name; an install belongs to at most one pool; at most 4 members, all of one family.
- `modifiers`: user-stated modifier rules (part E5); absent means the defaults.
- `rows`: only the rows the user confirmed; an absent row uses the defaults.

Unknown keys at any level are refused, and so is the whole file.

### E3. Installs, models and efforts

```json
"installs": {
  "claude":      { "levels": [1, 5], "works_on": ["frontend"] },
  "claudegw":    { "levels": [1, 5], "gateway": ["vendor-large-1", "vendor-small-1"] },
  "codex":       { "levels": [1, 5] },
  "codexwork":   { "levels": [1, 5] },
  "antigravity": { "levels": [1, 5], "works_on": ["image-generation"] }
}
```

- `levels`: the install's default level range, used only for rows the file does not state (part E6); never for review rows (decision B14).
- `works_on`: domain work types (today's closed list), at most four.
- `gateway` (only on a `claude<suffix>` install): the model ids the gateway serves, 1 to 8. A gateway install takes no default cell: it is a candidate only where a row names it. Its ids match `[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}` (Proposed P8), are passed to the program only as one argv element, never through a shell, and are printed only as the second word of a resolver line. A gateway id has no rank: the higher-model rule never counts a review by it, and as an author's model it counts as not recorded ([CLAUDE.md](../../CLAUDE.md) "Reviews", "Independence").

A **candidate** is one object:

```json
{ "install": "codex", "model": "gpt-6.2-sol", "effort": "medium" }
{ "pool": "codex-accounts", "model": "gpt-6.2-sol", "effort": "medium" }
```

- Exactly one of `install` and `pool`.
- `model`: a model the install serves: listed as allowed for its family in `host.md` (`## Agents on this machine`) and present in the catalog, or one of the install's `gateway` ids. Antigravity also takes `app` (the desktop transport, the app's own model; form `desktop`) and `default`. A model of another family is refused (a Claude id on a Codex install), except the models a family serves through its own provider pool, which the catalog lists (Antigravity's Claude and GPT models).
- `effort`: one of the family's own words in the catalog. Antigravity's effort is the model suffix; the cell names the base id (`gemini-4-neon`) and the effort word, and the resolver forms the id. An orchestrator takes `effort: "planner"`. ZCode takes `effort: "none"`.

A **committee** cell is `{ "seats": [<candidate>, <candidate>, <candidate>?] }`: the first two seats sit; the third joins only under `committee.md`'s rule (still split after two rounds and the user agrees). Seats are of distinct families.

The **catalog** (defaults file, part E6) holds per family: model ids with tier, ladder rank, top effort, quota pool and context size; the family's effort words with their common-scale value (for example a Codex `light` maps to `low` if the CLI offers it, Q3); the command encoding (flag, config key or model suffix); unavailable and dominated models; level floors.

### E4. Rows, level ranges and the plan reference

```json
"rows": {
  "implement.feature": {
    "1-2": [ { "install": "claude", "model": "claude-sonnet-5-5", "effort": "medium" },
             { "install": "codex",  "model": "gpt-6.1-terra",     "effort": "medium" } ],
    "3":   [ ... ],
    "4":   [ ... ],
    "5":   { "plan": [ { "install": "claude", "model": "claude-opus-5-5", "effort": "high" } ],
             "run":  [ ... ] }
  },
  "implement.design": { "1-2": { "as": "implement.feature" }, "3": [ ... ], "4": [ ... ], "5": { ... } },
  "implement.mechanical": { "1-2": [ ... ], "3": [ ... ], "4-5": [ ... ] }
}
```

- A row's keys are level ranges `L` or `L-H` that together cover the row's axis exactly once. A gap or an overlap refuses the file. A row without a level axis has the single key `"all"`.
- A cell is an ordered array of 1 to 4 candidates, or `{ "as": "<row key>" }` (the same levels of another row; one hop, no chain, never into `judge`), or, for `implement.*` rows, `{ "plan": <plan>, "run": [<candidate>...] }`.
- `<plan>` is `true` (the `plan` row at this level plans), or an array of candidates (this cell's own planner), optionally with `"advisor": true` (the plan is checked by the `advisor` row before the run). Decision B6 requires a plan at the top level: every `implement.*` row the user states at level 5 must carry `plan`; a file without it is refused. A plan at a lower level is allowed (the worked example plans `implement.migrate` from level 4).
- A candidate may repeat an install with another model or effort (today's Antigravity `then` becomes the next candidate on the same install).

### E5. Modifiers

`ui` applies to `implement.*` and `plan` when the caller passes `--ui` (or a work type in today's visual list: frontend, design, video, three-d). Its rule is a model substitution per family, stated as `{ "claude": { "from": "claude-sonnet-5-5", "to": "claude-opus-5-5" }, "levels": "1-5" }`; the effort stays. The default `ui` modifier is today's rule (Claude Opus at medium at level 3 only), so parity holds. The worked example states the owner's own `ui` modifier (Sonnet to Opus at every level).

### E6. Defaults

The defaults file `matrix_defaults.json` ships beside the resolver (one copy per skill folder that carries the resolver, in one CI copy group). It holds the catalog (E3) and default rows. For every row the user's file does not state, the default cell at a level is: each install in `installs` order whose `levels` cover the level and that is not a gateway, with the default model and effort of its family for that row and level, filtered by `works_on` when a work type is given. Default rows equal today's `MATRIX`: all five `implement.*` shapes take today's `implement` cells; `review.*`, `plan`, `advisor`, `advisor.goal` (today's `navigator`) and `mechanical` take theirs; `advisor.choose` takes today's `advisor` cells; `committee` takes today's pair (the coordinator's family and the first other family by capability order, at the advisor level-5 cells); `image` takes today's strength override (Codex). The default ceiling applies only to default cells (Q2).

A user with today's `## Assignment matrix` and no JSON file routes exactly as today, because the resolver reads the old section through the migration reader and builds the same rows (part J1).

### E7. Refusal

The resolver refuses the whole file, prints `matrix invalid: <class>` once, and answers as with no matrix (`no preference: use the strength table`, today's invalid-matrix answer), when any of these holds: invalid JSON, a repeated key, the size cap passed, an unknown key, a schema it does not know, an unknown row key, a level gap or overlap, an `as` chain or cycle, a level-5 `implement.*` cell without a plan, a candidate whose install is not in `installs` or whose pool is not in `pools`, a model the install does not serve, an effort word the family does not have, a pool across families, a committee with two seats of one family, a `judge` row, or a file that is a symlink, not owned by the user, or group- or world-writable. Classes are fixed words; no class repeats the rejected text. Doctor shows the class with the fix `/setup delegation`. A cell naming a model the catalog marks unavailable is not a refusal: the candidate is dropped with `drop <install>: model unavailable`, and doctor offers the update conversation.

## F. Product rules (stay outside the table)

| Rule | Why it is not a cell | Enforcer |
| --- | --- | --- |
| Review independence by author family and the higher-model exception ([CLAUDE.md](../../CLAUDE.md) "Reviews") | Owner-approved merge rule; routing must not loosen it | `review_route.py` on resolved rows; `merge_check.py --independent` |
| The review kinds a pull request needs | Computed from the changed files | `merge_check.py --kinds` |
| Fable from level 4, Mythos at level 5, on Claude installs | Owner decision 03/12/2026 in `CLAUDE.md` | Resolver drops the candidate (`why=below-level-pin`); `matrix_setup.py` refuses to write such a cell |
| No `high` or above for `implement.mechanical`, `implement.migrate` and `mechanical` | Owner decision B6 | Resolver caps; `matrix_setup.py` refuses the cell |
| `xhigh` and `max` never a first pick | Owner direction 01/12/2026 | Resolver; `matrix_setup.py` refuses the cell |
| Luna only for mechanical work; Codex `ultra` and Claude `ultracode` never | Silent tool failures; self-delegation | Catalog flags; resolver |
| Unavailable models (removed by the provider, not selectable, not a diff reviewer) | Facts, not preferences | Catalog; resolver drops |
| `judge` is the host's small model | Owner decision 26/11/2026 | Resolver answers `judge` from the catalog's fast tier of the host family; the file may not state it |
| `advisor`, `advisor.choose` and committee seats: a family other than the coordinator's for the advisor; the lease's Hosts for choose mode; distinct families for seats | Contrast is the point of advice | Resolver filters at dispatch; `matrix_setup.py` refuses a committee cell with repeated families |
| Moving up a tier on quota fallback needs the user's yes | Spending authority | Agent judgment (advisory), as today |
| A `reason-required` mark on a frontier model or an effort above `medium` | Cost transparency | Resolver prints it; stating the reason is advisory |
| Quota filters, weekly floor, rate-limit markers | One quota decision (`routing-resolver.md`) | `quota_probe.quota_state` |

## G. One resolver, enforced

### G1. The module

`decision_matrix.py` is the one module. It is pure apart from reading its inputs: the canonical `host.md`, `decision-matrix.json`, `matrix_defaults.json` beside it, the cached quota status and the ledger's open dispatches (for pool spread). It runs no program and makes no network call. Byte-identical copies live in `scripts/` and in each skill folder whose scripts call it (`delegate`, `review-gate`, `setup`; `checks` and `tidy` if they still need it), in one CI copy group with `matrix_defaults.json`; the copies are one source because CI fails when they differ.

Command (the one agents run):

```text
decision_matrix.py resolve --row <key> [--level <1-5>] [--ui] [--type <work type>]
    [--author <family>[,<family>]] [--author-model <id>] [--coordinator <family>]
    [--retry-from <install> <model> <effort>]
```

It prints the resolved candidates in order, one per line, then one `drop <install>: <reason>` line per dropped candidate:

```text
claude claude-opus-5-5 effort=medium scale=medium why=matrix-row,level-4 reason-required
codexwork gpt-6.2-astra effort=medium scale=medium why=matrix-row,pool-spread
drop codex: out of quota
```

For a cell with a plan reference it prints a `plan` line first. Other commands: `check` (validate the file, print the refusal class or `ok`), `show` (the grid for setup and doctor), `defaults` (the default grid), `render-models` (the generated part of `models.md`), `rank --row ... --install ... --model ...` (the ledger's rank).

`route_pick.py pick` keeps its arguments and output format and becomes a caller of `resolve`, so existing prose and the ledger keep working; it gains `--shape`, `--ui` and the new kinds. `run_choice.py` keeps the functions others import (`runs`, `options`, `choice`, `install_labels`) as thin wrappers until its last caller moves, then is removed.

### G2. Consumers

| Consumer | Calls |
| --- | --- |
| `route_pick.py pick` | `resolve` |
| `review_route.py` (`route`, `review_states`, `review_pools`, `effective_kind`) | resolved `review.*` rows; independence and one-run logic unchanged |
| `merge_check.py` fallback evidence | `review_pools` over resolved rows at every level |
| `advisor` picking, choose mode, committee | `route_pick.py pick --kind advisor`, `advisor.goal`, `advisor.choose`, `committee` |
| `ledger.py start` rank, `summary --scorecard` | `rank`; the row key and shape recorded with the dispatch |
| `route_task.py` | Tier from the resolved first candidate; budget and run form stay |
| `judge.py`, `checks` judgments, `tidy` boundary question | `resolve --row judge` |
| `matrix_setup.py` (recommend, propose, preview, apply, convert, drift) | the method (part D) and `show` |
| `setup` doctor (`checkup.py`, `references/check.md`) | `check`, `show` |
| `agent_scan.py`, `model_table.py` | the catalog |

### G3. Prose points, never restates

After the change, `route.md` steps 1, 2 and 5, `grade.md`'s effort column and prose, [`models.md`](../../skills/delegate/references/models.md) "Matrix", "Tiers" table, "Escalation", "Exclusions" and "Strength overrides", the `advisor` references, [`host-template.md`](../../skills/delegate/references/host-template.md) "Effort preference", and the help pages say one thing: run `decision_matrix.py resolve` (or `route_pick.py pick`) and use what it prints. The parts of `models.md` that list lineups, tiers and efforts become a generated block between two fixed marker lines, rendered by `decision_matrix.py render-models` from the catalog; the recheck commands and source links stay as prose. A CI test fails when the committed block differs from the render. Enforcer: the guard test (G4) and the review gate.

### G4. The guard test

`tests/test_decision_source.py`, run by CI in the normal suite. It scans every tracked file under `skills/`, `scripts/`, `agents/`, `hooks/`, `docs/` and the root Markdown files, except the allowlist, and fails on:

1. **A model id**: any id the catalog lists, and the generic family patterns (`claude-(haiku|sonnet|opus|fable|mythos)-[0-9]`, `gpt-[0-9]`, `gemini-[0-9]`, `gemini-pro-orchestrator`).
2. **An effort tied to a level**: an effort word (`low`, `medium`, `high`, `xhigh`, `max`, and every family word in the catalog) within the same sentence or table row as a level (`level [1-5]`, `levels [1-5]-[1-5]`, `L[1-5]`, a grade word `easy` to `ultra hard`), or a Markdown table with a level column and effort words in its cells.
3. **A routing order**: two or more family or install names joined by `then`, `>`, `before` or an ordinal list in one sentence (`Claude Code, then Codex`), or the phrase `capability order` followed by names.

Allowlist (each entry with its reason in the test; a new entry is a reviewed change):

- the resolver, its defaults file and their copies;
- the generated block of `models.md` (checked by G3 instead);
- `docs/specs/**` and `CHANGELOG.md` (dated design and release records);
- [CLAUDE.md](../../CLAUDE.md) "Reviews" (owner-approved rule text; a second test checks that its model ladder and the Fable and Mythos levels equal the catalog's);
- `delegate` `references/agents/*.md` command forms (grammar with placeholders: a match there must be inside a placeholder or a recheck command);
- `PRIVACY.md` (describes the compaction nudge's model id pattern, not a choice);
- `tests/**`, `evals/**` (fixtures);
- `skills/update/references/upgrades.json` (dated notes).

The test prints each hit as `<path>:<line>: <pattern class>`, never the matched text beyond 60 characters.

### G5. The end-to-end test

`tests/test_decision_matrix_e2e.py`: a temporary data root with `host.md` (three standard installs and one extra Codex install), a quota cache and a `decision-matrix.json`. The test changes one cell (the first candidate of `review.code` at level 3, and separately of `implement.fix` at level 4) and asserts, with no other edit, that `route_pick.py pick`, `review_route.py`'s row, the advisor pick (for an `advisor` cell change), `ledger.py start`'s recorded rank and the doctor grid (`decision_matrix.py show`) all reflect it. It lands with the consumers (pull request 2) and gains the doctor assertion in pull request 4.

## H. Decisions that cannot be a row or a column rule

| Decision | Where | Why not |
| --- | --- | --- |
| `model: inherit` and `effort: medium` in `agents/reviewer.md`, `security-reviewer.md`, `navigator.md` | Claude Code agent frontmatter | The host reads it statically when it starts the subagent; the plugin cannot set it per dispatch. The dispatch passes the resolved model where the host's subagent call accepts one (advisory); doctor warns when the frontmatter effort differs from the resolved Claude effort of `review.code` at level 3 |
| Antigravity desktop runs the app's own model | Host behaviour | No model flag on that transport; the cell can only say `app` |
| ZCode's model and effort | ZCode settings | No per-dispatch flag; the cell records the user's choice only |
| The level and the shape of a task | `grade.md`, `coding-router` depth | They are the row's key, set by agent judgment per task |
| The user names an agent or a model | `route.md` | The user's statement wins over any table, by design |
| The coordinator's own model and effort | The host session | The plugin never sets the session it runs in |
| Budget and run form (`route_task.py`) | `grade.md` | Not a model or effort choice |
| Quota thresholds, weekly floors, markers | `quota_probe.py` | Filters after resolution (decision B7) |

## I. The setup and update conversation

### I1. When

- `/setup delegation` (first setup, or the user asks);
- `update`, when the new version's catalog adds or removes a model, or changes a product rule or a default cell that the user's file relies on (`matrix_setup.py drift` lists them);
- when `status` or `update` finds that the ledger now meets the minimum sample for a cell and would change its recommendation (`matrix_setup.py drift --ledger`; offered at most once per cell per 30 days). No hook offers or writes.

### I2. Steps

1. **Discover** (`matrix_setup.py discover`): installs from `host.md`, their allowed models and gateway ids, quota installs and their current state. If `## Agents on this machine` is missing or stale, stop and suggest `/setup scan` first.
2. **Ask preferences**, one question each: cost against quality (`economical`, `balanced` recommended, `best`); families to avoid, per row group (implementation, reviews, advice); whether two same-family installs should share work as a pool.
3. **Propose** (`matrix_setup.py propose --prefs <file>`): the method of part D gives each row's cells with one evidence line per candidate. The agent shows one row group at a time as a rendered grid, never the JSON: implementation (five shapes by level), then plan, then reviews, then advice and committee, then mechanical and image.
4. **Discuss and adjust**: the user changes a cell or accepts a group. A change the product rules refuse is refused with the rule's name.
5. **Preview** (`matrix_setup.py preview --cells <file>`): the grid that would be written, the diff against the current file or the converted old section, and the parity note for any row that changes today's routing.
6. **Write** (`matrix_setup.py apply --cells <file> --yes <token>`): only after the user's explicit yes to that preview. It writes atomically under a lock, keeps a backup (`decision-matrix.json.bak-<timestamp>`, at most 5), and writes only the rows the user confirmed; a row the user did not confirm stays absent and uses the defaults.

Enforcers: `matrix_setup.py` refuses to write without the preview token, refuses product-rule violations and invalid files (script). The order of the conversation and its questions are advisory (agent judgment).

## J. Migration and parity

### J1. Before conversion

The resolver's migration reader parses `## Assignment matrix` with today's parser and builds the rows exactly as `run_choice.runs` does today, including roles, `models` rules, `then`, line levels for reviews and the visual and transcription rules. Routing does not change until the user converts.

### J2. Conversion

`matrix_setup.py convert`, offered by the first `setup` or `update` after the change:

- `installs` in line order; each line's levels and `works on`.
- For every (row, level) where a line's `model` or a `models` rule applies, the full candidate list today's `runs` prints at first dispatch at that level is written as an explicit cell, so pins keep their place and their capped effort. Rows and levels where no pin applies stay absent and use the defaults, which reproduce today's answer.
- Roles: the `plan` holder becomes the first candidate of the `plan` row at every level; a review role holder becomes the first candidate of its `review.*` row at every level (decision B14), with the pinned model when its line pins one and the default model otherwise.
- `Judge` is dropped (retired); `Consent` becomes `consent`.
- A host-config "Effort preference" is shown and offered as explicit cells (P6).

The preview lists every answer that changes. The only expected changes are: review holders now review at every level (decision B14); a review role holder's place in the list no longer depends on whether its line pins the review's model. After the user's yes, the file is written with a backup of `host.md`, and `## Assignment matrix` is removed from `host.md` in the same write; if that removal fails, the JSON is not written either.

Doctor reports a leftover `## Assignment matrix` beside a valid JSON file (the resolver reads only the JSON then) with the fix `/setup delegation`.

### J3. Parity proof

The resolver pull request runs the F6 method of `higher-model-reviews.md`: over at least 1,500 generated hosts (installs, levels, roles, pins, presence, quota, weekly floors, one or two author families), every kind and level, the answers of the scripts at the base commit and of the resolver reading the old section must be equal. After conversion, the same set must differ only in the expected changes of J2. The differences are listed by class in the pull request. A user with neither a section nor a file gets `no preference: use the strength table`, as today.

### J4. Update note

`skills/update/references/upgrades.json` gains `0.4.0/decision-matrix`: "Routing now reads `decision-matrix.json`. Run `/setup delegation` to convert your assignment matrix; until then routing reads it as before." Action: may.

## K. Sample data (replace with your own)

### K1. Sample evidence table, read 07/12/2026

**Sample.** These figures are dated, partial and supplied for the worked example; a user's setup replaces them with the evidence its catalog carries. Source URLs are to be recorded when the evidence study lands.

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

No standardized-harness entry is in the sample. No per-model evidence for reviews, advice or image work is in it: those cells below are "sample, pending evidence".

What the sample supports (inference): `high` on Opus pays on terminal-heavy and repair work (+6.6, +3.5) and not on FrontierCode (-0.6, a tie under P1); Sonnet at high never beats Opus at medium, so no Sonnet `high` cell; Sonnet is 1.8 points below Opus (a tie under P1), so the cheaper Sonnet takes volume and low-level rows; Astra and Opus tie at the top; Sol and Terra tie (0.8), so Terra takes cheap rows and Sol takes reasoning-heavy `fix` cells.

### K2. Worked example (sample: one user's matrix, not a default)

Installs: `claude`, `codex`, `antigravity`. In this example Antigravity takes no implementation row. Read each cell as `install model effort`, `>` meaning "then" and `+` meaning "seat beside". Model words are short names for catalog ids.

| Row | L1-2 | L3 | L4 | L5 |
| --- | --- | --- | --- | --- |
| implement.mechanical | claude sonnet medium > codex terra light | claude sonnet medium > codex terra medium | claude sonnet medium > codex sol medium | as L4 |
| implement.feature | claude sonnet medium > codex terra medium | claude opus medium > codex sol medium | claude opus medium > codex astra medium | plan (claude opus high), then claude opus medium > codex astra high |
| implement.fix | claude sonnet medium > codex sol medium | claude opus medium > codex sol high | claude opus high > codex astra medium | plan (claude opus high), then claude opus medium > codex astra high |
| implement.migrate | claude sonnet medium > codex terra medium | claude sonnet medium > codex sol medium | plan (claude opus medium), then claude sonnet medium > codex sol medium | as L4 |
| implement.design | as feature | claude opus medium > codex astra medium | claude opus high > codex astra high | plan (claude opus high, with an advisor), then claude opus medium > codex astra high |

UI modifier in this example: the `claude` candidate's Sonnet becomes Opus at the same effort, at every level.

Other rows (sample, pending evidence):

| Row | Cell |
| --- | --- |
| review.code, review.security, review.docs | L1-3: codex sol medium > antigravity neon medium > claude opus medium; L4-5: codex astra medium > antigravity neon medium > claude opus medium |
| review.ui | antigravity carbon medium > claude opus medium |
| advisor, advisor.goal | codex astra medium > claude opus medium |
| committee | claude opus medium + codex astra high + antigravity neon medium |
| image | antigravity |

At dispatch the resolver drops the author's families from review rows unless the higher-model exception applies: a Claude-authored change at level 3 gets `codex sol medium`, then `antigravity neon medium`; `claude opus medium` is dropped as the author's family.

The same example as JSON (excerpt):

```json
{
  "schema": 1,
  "consent": "2026-12-07",
  "installs": { "claude": { "levels": [1, 5] }, "codex": { "levels": [1, 5] }, "antigravity": { "levels": [1, 5] } },
  "pools": {},
  "modifiers": { "ui": { "claude": { "from": "claude-sonnet-5-5", "to": "claude-opus-5-5" }, "levels": "1-5" } },
  "rows": {
    "implement.fix": {
      "1-2": [ { "install": "claude", "model": "claude-sonnet-5-5", "effort": "medium" },
               { "install": "codex", "model": "gpt-6.2-sol", "effort": "medium" } ],
      "3":   [ { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" },
               { "install": "codex", "model": "gpt-6.2-sol", "effort": "high" } ],
      "4":   [ { "install": "claude", "model": "claude-opus-5-5", "effort": "high" },
               { "install": "codex", "model": "gpt-6.2-astra", "effort": "medium" } ],
      "5":   { "plan": [ { "install": "claude", "model": "claude-opus-5-5", "effort": "high" } ],
               "run":  [ { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" },
                         { "install": "codex", "model": "gpt-6.2-astra", "effort": "high" } ] }
    },
    "implement.design": { "1-2": { "as": "implement.feature" } },
    "review.ui": { "1-5": [ { "install": "antigravity", "model": "gemini-4-carbon", "effort": "medium" },
                            { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" } ] },
    "committee": { "all": { "seats": [ { "install": "claude", "model": "claude-opus-5-5", "effort": "medium" },
                                       { "install": "codex", "model": "gpt-6.2-astra", "effort": "high" },
                                       { "install": "antigravity", "model": "gemini-4-neon", "effort": "medium" } ] } }
  }
}
```

Two notes on the example. `codex sol high` at L3 of `implement.fix` is above today's first-dispatch ceiling (medium up to level 3); it stands only if the ceiling becomes a default (Q2). `codex terra light` needs a `light` word in the Codex catalog (Q3). The example's `image` cell names only an install; in the schema it needs a model (`app` for Antigravity's desktop transport, Q9).

## L. Plan of pull requests

Each pull request carries its tests, runs the test modules `select_tests.py` lists and `check-references.py`, and states the behaviour it may change. All are code (instruction files or scripts), so each needs code and security reviews.

1. **Resolver, schema and parity.** `decision_matrix.py` (resolve, check, show, defaults, rank), `matrix_defaults.json` generated once from today's `MATRIX` and constants, the migration reader of the old section, the JSON reader and refusal classes, the CI copy group. Tests: schema refusals (one per E7 class), effort normalization, retry steps, pool ordering (with pull request 470 merged first, its spread moves here), and the J3 parity run against the base scripts. Behaviour change: none (no consumer calls it yet).
2. **Consumers on the resolver.** `route_pick.py`, `review_route.py`, `run_choice.py` (wrappers, then removed), `merge_check.py` pools, `ledger.py` rank and the row and shape fields, `route_task.py`, `judge.py` row, advisor and committee picks (`--kind advisor.goal`, `advisor.choose`, `committee`), `--shape` and `--ui`. The G5 end-to-end test. Behaviour change: none while the old section is in force (parity test), except the review level filter when a JSON file exists (decision B14). Needs owner-approved `CLAUDE.md` wording where "Reviews" says "whose line pins" and names `route_pick.py` as the enforcer of the Fable and Mythos levels (meaning unchanged: "whose row names that model").
3. **Guard test and pointers.** `tests/test_decision_source.py`, the generated block of `models.md` with its render check, pointer prose in `route.md`, `grade.md`, `models.md`, `advisor` `SKILL.md` and references, `host-template.md`, `review-gate` `references/reviewers.md`, the help pages. Behaviour change: none (text only, but instruction files).
4. **Setup and update conversation.** `matrix_setup.py` discover, propose, preview, apply, convert, drift; `setup` `references/matrix.md` and `features/roles.md`; doctor checks and grid in `checkup.py` and `references/check.md`; `upgrades.json` note; the doctor assertion in G5. Behaviour change: setup writes `decision-matrix.json`; conversion removes `## Assignment matrix` after the user's yes. If a ledger shape field reaches a usage event, `SCHEMA`, `docs/specs/usage-metrics.md` and `PRIVACY.md` change in this pull request.
5. **Product docs.** `README.md`, `skills/help/references/map.md`, `tips.md`, `troubleshooting.md`, the `delegate` and `setup` help pages, `docs/how-it-compares.md`, `docs/diagrams/` sources, and the status lines of the superseded specs. Behaviour change: none.

## M. Acceptance criteria

- [ ] AC1 One module answers every (row, shape, level) query; `route_pick.py`, `review_route.py`, `merge_check.py`, `ledger.py`, `route_task.py`, `judge.py`, the advisor and committee picks, `matrix_setup.py` and doctor call it, and none holds a model table, a level filter or an effort rule of its own (G4 passes, code review confirms).
- [ ] AC2 With today's `## Assignment matrix` and no JSON file, every answer equals today's over the J3 generated set.
- [ ] AC3 After conversion, answers differ only in the classes J2 lists.
- [ ] AC4 A review-role holder whose implementation levels are 3-5 reviews level 1-2 work.
- [ ] AC5 A gateway install is offered only the ids its entry lists, and a review by one of them never counts as a higher model.
- [ ] AC6 Every E7 refusal class has a test; a refused file routes as no matrix and doctor shows the class.
- [ ] AC7 The G5 end-to-end test passes: one cell changed, every consumer reflects it.
- [ ] AC8 `models.md`'s generated block equals `render-models`; no hand copy of the table remains.
- [ ] AC9 `matrix_setup.py apply` writes nothing without the preview token and keeps a backup; conversion leaves either both files changed or neither.
- [ ] AC10 `--retry-from` follows D5 and never escalates a volume shape above its limit.

## N. Proposed (agent proposals; the owner decides)

| # | Proposal | Recommendation | Cost |
| --- | --- | --- | --- |
| P1 | Tie margin for evidence | 2 points on a 100-point scale | A fixed number; benchmarks with other scales need a per-benchmark margin in the catalog |
| P2 | Ledger minimum sample | 20 finished dispatches per candidate per row within 90 days, and a 15-point difference in accepted-first-time rate | Most users will not reach it for rare rows; those stay on public evidence |
| P3 | Split exclusions | `unavailable` stays a product rule; `dominated` becomes a default the user may override with an explicit cell | One more catalog flag |
| P4 | `media` modifier | Today's transcription rule becomes a default modifier for `--type transcription` | One more modifier to explain |
| P5 | Row list refinements | Add `implement.prose`; keep video, three-d and transcription as domains | A sixth shape for the coordinator to choose |
| P6 | "Effort preference" in `host.md` | Converted to explicit cells at conversion, then removed | The preview grows for users who set it |
| P7 | Old `--kind` words | Accepted as aliases for one minor release, with a one-line notice; the ledger records the new keys and `summary` maps old records | Two vocabularies for one release |
| P8 | Gateway id charset | `[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}` | Wider than today's model grammar; safe because argv only |
| P9 | Candidates per cell | At most 4 | A fifth install is reached only through a pool |

## O. Open questions for the owner

- **Q1 Project override.** May a repository's approved project settings override some rows? Recommendation: not in 0.4.0. If later, only `implement.*` and `plan` rows, and only reorder or remove candidates the user's file already has, never add an install or touch `review.*`. Cost: a second source; doctor must show the effective grid per repository, and the guard must cover the project file.
- **Q2 Effort ceiling.** The worked example puts `codex sol high` at L3 of `implement.fix`, above today's first-dispatch ceiling (owner direction 01/12/2026). Recommendation: the ceiling becomes a default that applies to default cells only; a cell the user confirmed runs at its stated effort, keeps `reason-required`, and setup warns once when the user writes it. Cost: a user can spend more than today's ceiling allows. Alternative: keep the ceiling as a product rule and change the example cell to `medium`.
- **Q3 Codex `light`.** `models.md` (checked 04/11/2026) lists Codex efforts `low` to `max` and `ultra`; `light` is not recorded. Recommendation: confirm with the current `codex exec --help`; if it is absent, the example reads `low`, and the catalog maps only words the CLI offers.
- **Q4 `image` default.** Today's strength override sends image generation to Codex (Antigravity's image model cannot be selected in `agy`); the example names Antigravity. Recommendation: the default stays Codex for parity; the example's cell is valid only with model `app` on the desktop transport (Q9).
- **Q5 Committee default.** Today the pair is the coordinator's family plus the advisor pick of another family. Recommendation: the default `committee` cell reproduces that; a user cell fixes the seats.
- **Q6 Evidence classes.** Lexicographic (a higher class decides where it covers both candidates) rather than weighted averages. Recommendation: lexicographic, because the classes measure different things and an average hides which one decided.
- **Q7 `CLAUDE.md` wording.** The rule texts name `route_pick.py` and "whose line pins"; pull request 2 needs owner-approved wording with the same meaning. Recommendation: approve the wording with pull request 2, not before.
- **Q8 Release.** Recommendation: 0.4.0 with `advisor.goal`, since both change the routing vocabulary; pull requests 1 and 2 can merge before it, because they change nothing until a JSON file exists.
- **Q9 `image` and `app` cells.** Recommendation: allow a candidate with `model: "app"` and no effort (`effort: "app"`) for Antigravity only, as today's `app` model.
