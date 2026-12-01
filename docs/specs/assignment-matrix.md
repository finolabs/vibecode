# Assignment matrix: one section for levels, work types and roles (draft, scoped to release 0.2.3)

> 0.3.0 (owner decision, 14/11/2026): [matrix-models.md](matrix-models.md) adds models per kind of work; where they disagree, it wins.

Status: implemented; in release 0.2.3. Since 0.3.1 (owner decision, 15/11/2026) `## Agent levels` is no longer read either: the matrix is the only source of levels, and `matrix_setup.py migrate` is the only reader of both old sections.

## Why

Three questions about the same helpers live in three places: how hard a task each can take (`## Agent levels`), which
reviews and judgments each owns (`## Agent roles`), and, new, which kind of work suits each. The owner reads that as
one matrix, "who does what", and wants to set and see it once. On 2026-11-09 the owner also gave a first example of the
third kind: frontend code, design, video made with remotion, motion or hyperframes and 3D with three.js go to `claude` or
`claudework` on `claude-opus-5-5`; image generation goes to `antigravity` or `codex`, which are also preferred when
content must be transcribed from images, video or audio.

## Owner decisions (2026-11-09)

- One matrix, one stored section, replacing both `## Agent roles` and `## Agent levels` (the owner chose a new stored
  section over keeping three sections behind one setup flow).
- It is set at user scope in `/setup delegation`, which absorbs `/setup roles` for the assignments; `roles`
  keeps only review posting (the verified ability to post) until a later release folds it in.
- Until this exists, the owner's host config carries the work-type preference as one paragraph under `## Coordinators and
  reach`, read by agent judgment only.

## Decision analysis (owner request, 2026-11-09: agents must understand, use and follow it, and it must cost few tokens)

Measured on the owner's machine: the data is small (`## Agent roles` plus `## Agent levels` are 218 bytes; the matrix
with types and models is about 600 bytes, roughly 150 tokens). The cost is in the guidance around it: `route.md` is 9.8
KB, with `models.md` 6.2 KB, `entry.md` 2.0 KB and `grade.md` 1.9 KB, about 5k tokens a coordinator reads at each
dispatch decision, and still lets each agent derive a different answer from the same prose. Three ways to make the matrix
usable:

| Option | Understood and used correctly | Compliance | Tokens per decision | Cost to build |
| --- | --- | --- | --- | --- |
| A. One section, agents read it and `route.md` prose | each agent re-derives the order from text; drift between agents | none beyond judgment; no record of deviation | the whole prose plus the section | lowest |
| B. One section plus a table view in session start | sees the table, still derives the answer itself | none beyond judgment | about 150 tokens every session, used or not | low |
| C. One section, one parser, and a query command that returns the answer | one deterministic answer, same for every agent | the dispatch records the type and the ledger shows each deviation from the answer | one call, about 100 tokens | highest |

Recommended and adopted: C, because an advisory rule that is only prose is followed by whoever reads it carefully, and the
failure here (a task sent to an agent outside its range or type preference) is silent. C turns the prose into a computed
answer and makes deviation visible, without turning a preference into a block.

## The section

`## Assignment matrix` in the canonical host config. One header line, one judge line and one line per agent:

```
- Consent: yes (2026-11-09)
- Judge: jev
- <agent>: levels L-H[; works on <type>[, <type>]...][; model <id>][; roles <role>[, <role>]... | roles none]
```

- Agents: `claude`, `codex`, `antigravity` and extra Claude Code commands (the names the former `levels_setup.py` accepted).
- Levels: 1 to 5, low to high, `L` not above `H`, as in `agent-levels.md`.
- Types of work (closed list; a new type is a spec change): `frontend`, `design`, `video`, `three-d`, `image-generation`,
  `transcription`. When several agents list the same type, the earlier line is preferred.
- Model: one full model id (letters, digits, dot and dash, at most 64) that applies to the types on that line; `show`
  reports one that is not among the allowed models of `## Agents on this machine` as unverified.
- Roles: `code-review`, `security-review`, `navigator`; each role names at most one agent (as today), and `none` or an
  absent field means no role. `Judge` is `jev` or `host`, as today (`agent-roles.md` part I); by the owner decision of 26/11/2026 no procedure uses Jev any more, and once `judge.py` drops its Jev code both values will mean the host model, with `jev` reported once as retired.
- Everything else (the posting line of `## Review posting`, quota, the shell functions) stays where it is.

## Reading and migration

- One parser: `assignments.py`, a shared module copied into every skill that needs it (a new copy group checked in CI,
  as for `data_root.py`), is the only code that reads the section. Today's script readers are the three copies of
  `review_config.py` (plugin-level `scripts/`, `delegate`, `review-gate`) and the four copies of `judge.py`
  (plugin-level `scripts/`, `delegate`, `tidy`, `checks`), plus `checkup.py`; after this
  change `route_pick.py` and `matrix_setup.py` also import `assignments.py`, so there is one reading of the format. Levels
  have a setup reader today (`levels_setup.py` `parse` and `show`) but no computed routing reader, and types of work have
  no reader (`route.md` reads levels as advice); the new readers are `route_pick.py` and the ledger comparison, both
  through `assignments.py`.
- Precedence, with three distinct states and no line-by-line fallback:
  1. The matrix section is **absent**: no role is set and the judge is the host model; `## Agent roles` is never read
     (owner decision, 13/11/2026: legacy `## Agent roles` retired), and no level is set either: `## Agent levels` is never read for routing since 0.3.1 (owner decision, 15/11/2026).
  2. The matrix section is **present and valid**: it alone decides roles and judge. A role no agent line names is
     **unassigned** (no routed review for it); that is the way to clear an assignment, and a legacy line never
     resurrects it.
  3. The matrix section is **present but invalid** (an unknown agent, type, role or key, a duplicate role, an
     unreadable value): roles and judge are **unset**, reviews are not routed, `judge` falls to the host model, and `checkup.py` and
     `show` report the reason. A reader never mixes the two sources, and never falls back to the legacy sections
     because the matrix is damaged.
- Consent is not inherited. The `Consent:` line is the matrix's own: `matrix_setup.py migrate` shows the preview and asks
  for a new yes, and a matrix without a valid `Consent:` line is treated as absent for writing and as invalid for roles
  and judge. The judge call that `Judge: jev` with its own consent opts into is retired (owner decision, 26/11/2026;
  `CLAUDE.md`, fourth scoped exception, now a removal note): no procedure runs it, and its code in `judge.py` is removed
  in the pull request that follows, after which no matrix state makes the plugin call a judge endpoint.
- `## Agent levels` is no longer read from 0.3.1 (it stayed readable without a matrix until then; the old global ledger
  lines were removed in 0.2.5), and `## Agent roles` is no longer read from 0.2.6; `/setup doctor` reports either one without a matrix as
  `roles: missing` or `levels: missing`, and one beside a matrix in its legacy host settings row, with the fix `/setup delegation`. `matrix_setup.py migrate` previews the matrix built from the old sections and, after a yes, writes
  it with a backup and removes the old two in one atomic write. The mapping is explicit, not "lossless by backup":
  each `- code review|security review|navigator: <agent>` line becomes `roles code-review|security-review|navigator` on that agent's line (an agent
  named only in roles gets a line with the levels it had or, with none recorded, `levels 1-5` shown in the preview for the user to
  edit); `- judge: <value>` becomes `Judge: <value>`; the `## Agent levels` lines carry over unchanged; a legacy line that cannot be
  mapped (an agent the matrix does not accept, a role outside the list) is listed in the preview as dropped, and migration
  refuses to write while any dropped line remains unacknowledged by the user. The backup keeps the originals.
- A roles line read from the matrix is held to the same strictness as today (closed vocabulary, one agent per role, a
  value outside the list refused), because review routing and posting trust depend on it. The security review of the code
  pull request covers the three states, the consent rule and the dual read.

## One view

`matrix_setup.py show` prints the matrix as one table, which is what the owner asked for:

| Agent | Levels | Works on | Model | Roles |
| --- | --- | --- | --- | --- |
| claude | 1-5 | frontend, design, video, three-d | claude-opus-5-5 | none |
| claudework | 3-5 | frontend, design, video, three-d | claude-opus-5-5 | none |
| codex | 1-4 | image-generation, transcription | | security-review |
| antigravity | 1-3 | image-generation, transcription | | code-review, navigator |

and below it the judge, the posting line and anything unknown or unverified. `delegate` and `status` may quote
the same table. The session-start line keeps its current summary of roles.

## Writer

`matrix_setup.py` in `skills/setup/scripts/`, built like the former `levels_setup.py` (removed in 0.3.1): `validate`, `preview`, `apply` (backup,
SHA-256 digest, 60-minute expiry, section-only atomic write, symlink refusal), `show`, `migrate`, `candidates` (the
existing command listing extra Claude Code commands). It runs no command. `/setup delegation` asks once per
agent for levels, types, model and roles in one pass, shows the preview and writes only after a neutral yes.

## Routing query

Models per kind of work (the `models` field, `route_pick.py pick --kind`, and quota judged per Antigravity model pool) are specified in `docs/specs/matrix-models.md` (pull request 279), which wins where the two disagree.

`route_pick.py pick --type <type> --level <1-5> [--author <family>] [--coordinator <family>]` in `skills/delegate/scripts/` prints the ordered
candidates for a task, at most five lines, from the matrix and local state only: an agent whose levels do not contain the
level is dropped, an agent the host config marks unreachable from this coordinator is dropped, one whose cached quota
reading says out of quota is dropped, with `--author` the independent-review rule drops the author's own family, and
each survivor prints as `<agent> <model> effort=<level> why=<reason>[ reason-required][ quota-fallback]` in preference
order with the reason for every drop on one short line each. No answer (nothing survives or the matrix is missing) prints `no preference: use the strength table`. It runs no
program, reads no repository, makes no network call and prints no path. `route.md` replaces its prose on levels and
strength overrides with the command, so the coordinator reads the answer instead of the rules (advisory, agent
judgment, to run it before each dispatch; the script computes the answer exactly).

Model and effort per dispatch (owner decisions, 30/11/2026 and 01/12/2026; Fio approved the model and effort matrix on
01/12/2026): both are chosen from the work, never inherited from the coordinator's session or left at a high default,
and every shipped command form and agent definition passes them explicitly. `route_pick.py` holds the owner's matrix
(`MATRIX`, kept in step with the `delegate` capability map, section "Matrix"): for each kind (`implement`, the review
kinds, `navigator`, `advisor`, `plan`, and the route_pick-only `mechanical` for re-posts and chores), each family and each level
1-5, one model and one effort. A survivor prints that cell, with two exceptions: a model the matrix line pins (a
`model`, or a `models` rule for the kind, type and level) stays, so a pinned Opus for an install's main implementation
is valid, and only its effort comes from the cell, or from the model's own suffix (Antigravity's `-low` to `-xhigh`);
and a pinned model the capability map excludes (removed, not selectable, dominated, Luna outside mechanical work) is
replaced by the cell, marked `excluded-pin`. Claude Code frontend, design, video and 3D implementation at level 3 takes
Opus at `medium`, and Codex transcription takes Terra at `low` (Sol at `medium` from level 4). A family without a model
or effort flag (ZCode) prints its matrix model or `default` with `effort=none`, Antigravity's `model app` prints
`effort=app`, and an orchestrator prints `effort=planner`. `why=` names both sources (`matrix-model`,
`matrix-<kind>-<level>` or `excluded-pin,...`, then `level-<n>` or `model-suffix`); `reason-required` marks a
frontier-tier model or an effort of `high` or above, whose dispatch line and ledger label state the reason. `plan` has its
own row (owner decision, 01/12/2026: Opus from level 3 on Claude Code, because a spec error compounds into every later
step and planning is mostly input tokens). Effort ceiling (owner direction, 01/12/2026, governing any cell): a first
dispatch runs at `medium` at most up to level 3 and `high` at most at levels 4-5, for a cell and for a pinned suffix
alike (`why=` adds `capped`); `pick --retry`, after a run at the printed effort fell short, steps it up once, to `xhigh`
only after `high` (`why=` adds `retry`), and mechanical work never steps up. Quota is judged on the printed model (an
excluded pin's replacement or the cell), after a rule's `then` on Antigravity, in `route_pick.py` and in
`review_route.py`, whose Antigravity review cells all read the gemini pool. The ledger's ranking compares the dispatched
model with the printed one, so following the second word never puts a dispatch off the preferred set.

## Compliance and token cost

- Install identity: the ledger's `--agent` accepts only `claude`, `claude-session`, `codex`, `antigravity` and `subagent`,
  so `claudework` cannot be recorded as itself today. `ledger.py start` gains an optional `--install <name>` (the same
  name pattern as the matrix agents, local ledger only) recorded on the start line; the comparison uses the install when
  given and the agent otherwise, so a legitimate `claudework` dispatch compares as `claudework`.
- `ledger.py start` accepts `--work-type <type>` (the closed list, local ledger only) and `--level <1-5>`, the numeric
  level of the grade (the existing `--grade` names stay as they are). With both given it runs the same pick and records
  `pick_rank`: the 1-based position of the chosen install and model among the survivors, or 0 when it is not among them.
  It prints one line `off the preferred order: rank <n>` when the rank is above 1 and `off the preferred set: <reason>`
  when it is 0. Eligibility and preference are separate: always choosing the second-ranked agent shows as rank 2, not as
  compliant. It never refuses the dispatch: the coordinator or the user may have a reason, and a block would only push
  agents to omit the type.
- `ledger.py summary` shows, per agent, the share of dispatches at rank 1, at a lower rank and outside the set, counted only over the dispatches that recorded a `pick_rank` (an older dispatch or one started without a type and level has none and is left out of the denominator, never counted as outside the set), together with how many were left out, so an
  ignored preference is visible; `status` may show it. The enforcer of the choice stays agent judgment (advisory); the
  script enforces the computation and the record.
- Session start prints one fixed line, `Assignments: <n> agents set; dispatch with route_pick.py's model and effort`, about 20 tokens,
  instead of the roles summary only; the roles summary stays.
- Expected cost: about 100 tokens per decision instead of about 5k of reading, and 20 tokens per session. These are
  estimates from the sizes above; the code pull request measures them with the real files.

## Routing

Advisory (agent judgment), in `route.md`: for a task of a listed type the coordinator offers the listed agents first and
the listed model for that agent. A preference never overrides an agent's level range, quota, reachability, the review
independence rule or the user's explicit choice, and it never grants anything: a preferred agent out of quota or range
is skipped and the report says why.

## Settled and provisional

Settled by the owner: one stored section replacing the two old ones; setup in `/setup delegation`; review posting
stays in `/setup roles` for now; the interim paragraph in the host config.

Provisional (proposed by this design, pending the owner): the ledger records and warns but never refuses an off-order
dispatch; a model not allowed on this machine is kept and reported as unverified rather than refused.

## Open decisions

| Decision | Owner | What unblocks it |
| --- | --- | --- |
| Whether the six types are enough for a first release or `backend`, `data` or others are needed | owner | the owner's list |
| Whether an off-order dispatch should also require a short justification, as a new field distinct from the routing `--reason` enum | owner | a preference |
| Whether a model not allowed on this machine is refused after all | owner | a preference |

## Evidence

None yet. A build needs a red test per behavior: validation (agents, levels, types, model, roles, duplicates and limits),
preview and apply with digest and expiry, strict `show`, migration from the two old sections including their backup,
the dual read and its precedence in `review_config.py` and `judge.py` (every copy), `assignments.py` copies identical, `route_pick.py` drops and ordering, the ledger `--work-type` warning and summary, the `checkup.py` conflict report, and
a routing example in `route.md` that names the section, and a ledger test for `--install` and `pick_rank`.
