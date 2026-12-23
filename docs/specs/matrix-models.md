# Models per kind of work in the assignment matrix

Status: implemented; in 0.3.0 (PR 285): `models` rules, `route_pick.py --kind`, `review_route.py --level`, per-pool quota; live-host routing remains unverified.

This document extends [assignment-matrix.md](assignment-matrix.md) ("The section", "Routing query"). Where they disagree, this document wins.

## Why

The matrix gives each agent one model for all its work. On 14/11/2026 Antigravity offers three families of models with different strengths, and the owner wants each used for its own work. Today that preference can only be written as prose in the host config, which no script reads.

## Owner decisions (14/11/2026)

1. Antigravity models by work:
   - `gemini-4-hydrogen-*`: design and video work at level 4 or above, first choice there although it also codes well;
   - `gemini-4-argon-*`: code at level 4 or above;
   - `gemini-3.8-flash-*`: work at levels 3 to 4, code reviews included;
   - security reviews: `gemini-4-argon-high` first, `gemini-3.8-flash-high` only when Argon is out of quota.
2. The matrix carries these rules, so routing prints the model for each dispatch.
3. Ship it in the next release after 0.2.6 (0.2.6 is already published).

## The field

An agent line may add one `models` field after `model`:

```
- <agent>: levels L-H[; works on <type>, ...][; model <id>][; models <rule> | <rule> ...][; roles <role>, ...]
<rule> = <id>[ then <id>] for <selector>[, <selector>]...
<selector> = <kind> | <type> | levels L-H
<kind> = implement | code-review | security-review | navigator | advisor
```

The kinds are the matrix's role names (`assignments.py` `ROLES`) plus `implement`, so a rule and a role use the same word.

Example (the owner's rules):

```
- antigravity: levels 1-5; works on design, video, image-generation, transcription; models gemini-4-argon-high then gemini-3.8-flash-high for security-review | gemini-4-hydrogen-high for design, video, three-d, image-generation, levels 4-5 | gemini-4-argon-high for implement, levels 4-5 | gemini-3.8-flash-high for code-review | gemini-3.8-flash-high for levels 3-4; roles security-review, navigator
```

- Rules are read in order and the first rule whose selectors all match the dispatch wins. Selectors of different sorts in one rule must all match (`implement, levels 4-5` = implement at level 4 or 5); several selectors of the same sort match any of them (`design, video` = either type). A rule with a type selector never matches a dispatch that has no type, and a rule with no kind selector matches only `implement`, so a level-only rule never picks a model for a review, a navigator or an advisor run.
- `models` only chooses among the agent's own models; it never makes an agent a candidate. Which agents are candidates stays with `works on` (types), `levels` and `roles`, as today.
- No rule matches: the line's `model`, else the agent's default.
- At most 8 rules per line; each id follows the existing model rule (letters, digits, dot and dash, at most 64); at most one `then` per rule.
- A kind, type or level range outside the closed lists, a bad model id, a rule without `for`, an empty rule or selector, a second `models` field, a ninth rule or a second `then` is a parse problem like any other: the matrix is invalid as a whole, as [assignment-matrix.md](assignment-matrix.md) "Reading and migration" says (roles and judge unset, `show` and `checkup.py` give the reason). There is no partly valid line: the other fields of that line are kept only in memory for `show`'s reason, never for routing.
- `assignments.py render` writes the field back in the same form, so a parsed line renders unchanged; `matrix_setup.py show` lists the rules under the agent's row, one per line, in order.
- A model not among the allowed models of `## Agents on this machine` is shown as unverified, as today.

## Quota and the fallback

`then` names a fallback used only when the first model's pool is out of quota in the cached reading.

- Pools come from the cached Antigravity reading (`quota_probe.py` `parse_agy`): an id starting `gemini-4-argon-` reads the `argon` pool, any other `gemini-` id (Hydrogen and Flash included) the `gemini` pool, a `claude-` or `gpt-` id the `claude-gpt` pool, and any other id the `other` pool. A pool is out of quota by the rule `review_route.py` `blocked_families` uses today (under 10% remaining with a reset still ahead, reading measured no later than now with every group reset still ahead); a missing or stale reading is unverified and keeps the first model.
- The model finally chosen must pass the same check: when the winning rule's model is out of quota and it has no `then`, or its `then` model is out of quota too, or the line's `model` chosen when no rule matched is out of quota, the agent is dropped as `out of quota`. A live family rate-limit marker drops the agent whatever its pools say.
- Other families have one reading for the whole install, so `then` on their lines never applies (the agent is dropped as out of quota instead); `show` notes this.
- Quota is judged on the model a dispatch would use, not on the whole line. For an Antigravity line with `models` rules, `route_pick.py` drops the agent when the model chosen for that dispatch (after `then`) is out, as above; `review_route.py` `blocked_families` treats Antigravity as out for a review kind (`code-review` or `security-review`) when the model the line chooses for that kind, and its `then`, are out (at the level `review_route.py --level` names, an optional flag; without it a rule with a level range never matches), so another family takes that review. When the chosen model is `default` (no rule matched and no `model`), every Antigravity pool must pass, as today. Without `models` rules, behavior is unchanged.

## Routing

- `route_pick.py pick` gains `--kind` (the closed list above, default `implement`), and `--type` becomes optional: with a type, the candidates are the agents that work on it, as today; without one, every agent line is a candidate, then filtered by level, reach, quota and author as today. A kind never filters candidates: roles keep choosing who reviews, navigates or advises (through `review_route.py` and the matrix), and `--kind` only chooses the model each candidate would use for that kind.
- Each survivor prints as `<agent> <model>` or `<agent> default`, with one more word, `quota-fallback`, when `then` applied. The model is always the second word, and `ledger.py start --model` gets only that word; a `quota-fallback` dispatch says so in its `ledger.py finish --note` (advisory, agent judgment: the coordinator passes it unchanged).
- Reviews: `review_route.py` still chooses the family and form, unchanged apart from the quota reading above and its optional `--level`. To choose the model, the coordinator then runs `route_pick.py pick --kind code-review` or `--kind security-review` with the level and reads the line of the chosen family, which is always printed when that family passes the level, reach and quota filters, whether it holds the role or was a capability or same-family fallback (advisory, agent judgment).
- Enforcer: `assignments.py` for the grammar, `route_pick.py` for the choice (script); using the printed model is advisory (agent judgment).

## Setup

`/setup delegation` asks, per agent, after the model question: "Should <agent> use different models for different kinds of work?" With yes, it asks for each rule in plain words (which model, for which kinds, types or levels, and a fallback when out of quota), reads them back as the line above and writes them with the existing digest-bound yes. It never fills in rules the user did not give.

## Acceptance

1. The owner's example parses, and `assignments.py render` writes it back unchanged; `matrix_setup.py show` lists its five rules in order (tests).
2. `route_pick.py pick --kind security-review --level 3` prints `antigravity gemini-4-argon-high`, and `antigravity gemini-3.8-flash-high quota-fallback` when the cached `argon` pool is out of quota while `gemini` is not (tests).
3. `--kind implement --level 4` gives Argon; `--kind advisor --level 3` on a line with only kindless rules gives the line's `model` or `default`, never a rule's model; `--kind code-review --level 3` prints a family that holds no review role; `--type design --level 4` gives Hydrogen; `--kind code-review --level 2` gives Flash; `--level 2` with no type and no matching rule gives the line's `model` or `default`; `pick` without `--type` runs (tests).
4. A bad kind, type, level range or model id, a rule without `for`, an empty rule or selector, a second `models` field, a ninth rule or a second `then` makes the matrix invalid with that reason, and `route_pick.py` and `review_route.py` then do not route (tests).
5. With the owner's example line: a depleted `argon` pool alone leaves Antigravity routable for code review (Flash) and for security review (its `then`, Flash); a depleted `gemini` pool alone moves code review to another family and leaves security review on Argon; both depleted, or a live rate-limit marker, drops it; a `default` choice with any depleted pool drops it; without rules, behavior is unchanged (tests).
6. `/setup delegation` asks the new question and its read-back matches the written line (test of the reference text).
7. `docs/specs/assignment-matrix.md` points here; `help`'s map and `CHANGELOG.md` describe the field.

## Open

- Whether other families (Claude, Codex) need the same rules now; the grammar allows it on any line.

## Settled

- Hydrogen (owner, 14/11/2026): design and video work first, at level 4 or above; it codes well, but code at level 4 or above goes to Argon.
- Helium (owner, 19/12/2026): `gemini-helium`, released 18/12/2026, replaces Hydrogen wherever the product defaults name the family's strong model, at the same efforts, and ranks level with it; Hydrogen stays served, so a rule or matrix that names it still works. Decision 44 of [decision-matrix.md](decision-matrix.md) names the cells.
- Claude 5.6 (owner, 23/12/2026) supplies the Claude strong and frontier defaults at the existing efforts. Sonnet and Opus 5.5 remain served at the same ranks. The benchmark evidence still covers the 5.5 models. See decision 45 of [decision-matrix.md](decision-matrix.md).
