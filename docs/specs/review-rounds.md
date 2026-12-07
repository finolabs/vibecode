# Review rounds, blocking threshold, model families and design reviews

Status: draft; spec only (no code); owner decisions 07/12/2026; proposed for 0.4.0.

This spec changes how a pull request's later review rounds work, when a loop stops, which family a review or an author counts as, and when a spec or plan gets a review of its own before tasks. It builds on [review-convergence.md](review-convergence.md) (what blocks, the round cap), [review-kinds.md](review-kinds.md) (the floor of review kinds), [higher-model-reviews.md](higher-model-reviews.md) (model ranks inside a family), [review-carry.md](review-carry.md) (reviews kept over base merges) and [routing-resolver.md](routing-resolver.md) (author families and posting records). Part 10 names every rule it replaces or narrows.

## 1. Why

- **Later rounds repeat round 1.** Since 0.3.5 a finding blocks only when it breaks an acceptance criterion, a scoped rule or is a regression, but a re-review still applies that test to everything it reads, at every severity. Each round can find a new Medium finding in code the earlier rounds already read, so the loops [review-convergence.md](review-convergence.md) measured (up to 21 rounds on one pull request) are only cut by the round cap, which hands every second REWORK to the owner whatever the trend.
- **Re-review is loosely defined.** "Delta-only re-review" is one advisory line ([convergence.md](../../skills/review-gate/references/convergence.md)); the packet has no field for the earlier findings or the reviewed head, so a reviewer cannot rule on what it found before.
- **Family is read from the install.** `review_route.ledger_family` maps a ledger agent to a family, so a Claude model that Antigravity ran counts as `antigravity`. A Claude-written change reviewed by Claude through Antigravity passes `merge_check.py --independent` today.
- **Specs reach the default branch with one docs review.** A spec is Markdown, so [review-kinds.md](review-kinds.md) gives it `kind=docs`: accuracy, links and generic content. Nobody independent checks the design itself (feasibility, consumers, migration, parity) before tasks are cut from it.

## 2. Owner decisions (07/12/2026; settled)

| # | Decision |
| --- | --- |
| A | **Blocking threshold.** From review round 2 of a pull request on, only Critical and High findings block a merge (verdict `REWORK`). Medium and Low findings become non-blocking notes that the reviewer still lists. Round 1 is unchanged. |
| B | **Verification pass.** Every round after the first is a verification pass over the diff since the last reviewed head: it rules each earlier finding fixed, not fixed or partly fixed with file:line evidence, and reports new defects only inside that diff or where the diff breaks a named consumer outside it. Pre-existing issues are non-blocking notes. |
| C | **Stop rule.** When the number of blocking findings does not fall between two consecutive rounds, the coordinator stops and takes the pull request to the owner, or under an away lease to afk "Decide". |
| D | **Model family, not host.** A model counts by its maker's family for review independence, whatever install launched it: a Claude model run inside Antigravity is the Claude family. Quota and transport stay per install. |
| E | **Design review of specs and plans.** No cross-family review for every spec. At depth MIN or NORMAL, or level 1 to 3, Spec Kit's own commands are enough (`speckit-analyze` required before `speckit-tasks`). At depth DEEP, or level 4 or 5, one cross-family design review of the spec and plan runs after `speckit-plan` and `speckit-analyze` and before `speckit-tasks`. It reuses `advisor` in a review mode with a fixed checklist, is recorded as `--kind review --pick-kind plan`, and its later rounds follow A, B and C. Its model and effort come from the routing table's plan row. In the Spec Kit adapter it is advisory; where specs reach the default branch through pull requests, `merge_check.py` requires a `kind=design` review when a spec file is added or changed and the router marker says `depth=DEEP`. |

## 3. Terms

All of these are read from the pull request's comments the way `merge_check.py` reads them today: a **counted marker** is a comment whose unedited first line is an `fnl-review` marker and whose author has write access.

- **Round.** Rounds are counted per review kind. The reviewed heads of a kind are the heads with at least one counted marker of that kind, ordered by their earliest such marker; round *n* of the kind is the *n*-th. A head that only inherits a review through [review carry](review-carry.md) has no marker of its own and is not a round.
  - Why per kind and not per pull request: a kind that is first required at a later head (a UI file added in the third push, a `kind=design` review added after the depth rose to DEEP) has had no full review yet, and a verification pass (B) needs an earlier review of the same kind to verify. Decision A's "round 2 of a pull request" is read as round 2 of each kind; for the usual pull request, whose kinds are all reviewed at the first reviewed head, the two readings agree.
- **Last reviewed head** of a kind: the head of its latest round.
- **Blocking count** of a round: read from the latest counted marker of that kind at that head (on a tie, `REWORK` wins and then the higher count). `APPROVE` is 0. `REWORK` is the marker's `blocking=<n>` (part 4.3). A `REWORK` without that field, posted before this change, is **unknown**.
- **Maker family** of a run: the family whose model it ran (part 7.1). The **install family** is the family of the program that launched it (`ledger.py` `--agent`, a matrix line's install).

## 4. A: blocking threshold

### 4.1 Rule

- **Round 1** of a kind: unchanged. A finding blocks when it breaks an acceptance criterion, a constitution principle or a scoped rule, or is a regression; security CRITICAL, HIGH and NEEDS-VALIDATION always block (the blocking rule of [convergence.md](../../skills/review-gate/references/convergence.md)).
- **Round 2 on**: a finding blocks only when it would block under the round-1 test **and** its severity is Critical or High. Reading A as narrowing the round-1 test, not replacing it, is deliberate: a High finding that breaks no criterion, rule or behavior is Deferrable in round 1, and blocking it in round 2 would raise the bar exactly where the decision lowers it.
- This applies to earlier findings too. An earlier blocking finding rated Medium that a later round rules not fixed becomes a non-blocking note.
- Medium and Low findings, and every pre-existing issue (B), are listed under `### Deferrable`, the heading reviewers already use for non-blocking findings. A review whose only findings are there uses `verdict=APPROVE`.
- Severity stays the reviewer's call, on the scale reviewers already use (Critical, High, Medium, Low); this spec does not redefine it. Every finding in a report names one of the four.
- Security NEEDS-VALIDATION from round 2 on: open question Q4. Until the owner answers, it blocks in every round as today.

### 4.2 Enforcer

Agent judgment for which findings block (advisory): no script can rate severity. The brief carries the rule: every review brief's `## Proportion` states the round and the threshold that applies to it (part 5.4). `post_review.py` checks only that the marker is consistent (4.3).

### 4.3 Marker grammar

The first line gains one field, allowed only on `REWORK`:

```text
<!-- fnl-review kind=code head=0123456789abcdef0123456789abcdef01234567 verdict=REWORK blocking=2 -->
<!-- fnl-review kind=code head=0123456789abcdef0123456789abcdef01234567 verdict=APPROVE -->
```

- `blocking=<n>`: the number of blocking findings in the report, 1 to 99, no leading zero.
- `post_review.py` refuses a new `REWORK` marker without it and an `APPROVE` marker with it. `kind=` also takes `design` (part 8).
- `review_pr.MARKER` (the three copies the shared-copies test keeps equal) parses the field as optional, so a marker posted before this change still counts as a verdict; its count is unknown (part 6.2).
- An `APPROVE` marker is unchanged, so a pull request that converges in round 1 posts the same markers as today (part 13).

## 5. B: verification pass

### 5.1 Scope

A review of round 2 or later covers:

1. **Earlier findings.** Every finding of the last round of that kind, each ruled `fixed`, `not fixed` or `partly fixed`, with file:line evidence at the new head. Findings of rounds before the last were ruled in the last round and are not repeated unless the last round ruled them not fixed.
2. **The delta.** The change of the pull request's own diff since the last reviewed head (5.2), read in full context like round 1 ring 1.
3. **Named consumers.** A defect outside the delta is reported only when the delta breaks it, and the report names both the consumer (file:line) and the changed line that breaks it.

Everything else, including a defect that was already there at the last reviewed head, is a pre-existing issue and goes under `### Deferrable`. The impact-set ring of round 1 ([reviewers.md](../../skills/review-gate/references/reviewers.md) "Impact set") applies to a later round only through item 3.

### 5.2 The delta

The delta is where the pull request's own diff at the new head differs from its diff at the last reviewed head, so a base merge between the two adds nothing to it:

- When the last reviewed head is an ancestor of the new head, the delta is `git diff <last reviewed head> <new head>` minus the paths and hunks that the base merges in between brought in. Those merges are the ones [review carry](review-carry.md) part C walks; a merge it would refuse (an edited merge, a shared file) is part of the delta.
- When it is not an ancestor (a rebase or force push), the delta is the difference between the two pull-request diffs, merge base to last reviewed head and merge base to new head (`git range-diff` semantics). When the last reviewed head's objects are gone, no delta can be built: the round is reviewed whole, like round 1, but A's threshold still applies, because the round number does not change.

### 5.3 Packet

`review_route.build_packet` gains two optional arguments, `since` (the last reviewed head) and `earlier` (the comment ids of the counted markers of that kind at that head). With `since` it returns, beside today's fields:

| Field | Content |
| --- | --- |
| `round` | the round number of the review about to run (computed by the coordinator from 6.1's reader, never by the reviewer) |
| `since` | the last reviewed head, full SHA |
| `delta_range` | `<since>..<head>`, and `rebased: true` when `since` is not an ancestor |
| `delta_stat` | per-file additions and removals of the delta (5.2), from local objects like `diff_stat` |
| `earlier` | the earlier marker comment ids, each with its URL |

The script reads Git objects only, as today; it does not read comment bodies. The brief carries the earlier findings themselves, copied from those comments, under `## Earlier findings`, numbered as the earlier report numbered them; a report numbers its findings `F1`, `F2`, ... so that a later round can cite `<comment id>#F2`. The earlier report is data for the reviewer, like the diff.

### 5.4 Brief and report

- **Brief.** A review brief carries `Round: <n>` in `## Task`. From round 2 on it also carries `Reviewed head:`, `Diff range:` and `## Earlier findings`, and its `## Proportion` states the round-2 threshold. `brief_check.py` reports `rule_8_verification` when `Round:` is 2 or more and one of these is missing; a review brief with no `Round:` line gets `warning rule_8_round` and is read as round 1 (a refusal would break briefs that pass today; part 15, last paragraph).
- **Report.** From round 2 on: `### Earlier findings` (one line per finding: id, ruling, evidence), `### New findings` (only items 2 and 3 of 5.1), `### Deferrable`, then the coverage line as today, stated over the delta.
- Enforcers: `brief_check.py` for the brief's lines; agent judgment for the reviewer's scope (advisory).

## 6. C: stop rule

### 6.1 Reading the counts

Counts are read from the markers on the pull request (4.3), not from the ledger:

- The pull request is the shared record that `review_route.py --pr`, `merge_check.py` and the hosted `merge-check` status already read, on any machine. The ledger is local to the machine that dispatched; a review posted from another machine, or relayed, has no local record of its findings.
- A marker is checked for eligibility (unedited, writer) exactly as for its verdict, so a count cannot come from a comment that would not count as a verdict.
- The ledger gains no field.

One reader serves both scripts: `review_pr.review_rounds(comments, can_write)` returns, per kind, the ordered rounds with head, verdict and blocking count (an integer or unknown). It lives in `review_pr.py`, so all three copies carry it.

### 6.2 When it fires

For each kind requested, with at least two rounds, let *p* and *q* be the counts of its last two rounds. The stop rule fires when the last round is `REWORK` and *q* is unknown, *p* is unknown, or *q* ≥ *p*. A last round of `APPROVE` (*q* = 0) never fires it.

- Unknown stops: a count the scripts cannot read is not evidence that the loop converges, and only pull requests with a `REWORK` posted before this change can meet it.
- The rule compares counts, not findings: three findings fixed and three new ones in the delta do not fall, and that is the case the decision sends to the owner.
- A round after an `APPROVE` (*p* = 0) with any blocking finding fires it. That follows the decision as written; Q2 asks whether it should.

### 6.3 What happens

- `review_route.py <args> --pr <n> --repo <owner/name>` prints `stop: <kind> round <n-1> <p> blocking, round <n> <q> blocking` (with `unknown` for a missing count), routes nothing and exits 1, as at the round cap. `--owner-scope delta|bar` continues, with the same meaning and the same requirement that the owner's decision is recorded first (the owner's own words, or an afk "Decide" record). `delta` now means "continue with verification passes"; `bar` means the owner changed what blocks, in the record.
- `merge_check.py` prints `stop due: <kind> round <n-1> <p>, round <n> <q>` beside a blocked merge, from the same reader. Like `checkpoint due`, it does not change the answer: a `REWORK` already blocks.
- `review_route.py --pr <n> --repo <owner/name> --rounds [--kind <kinds>]` prints one line per kind, `round <kind> next=<n> last=<40 hex|none> blocking=<n|unknown|none>`, routes nothing and exits 0 (2 when the comments cannot be read). The coordinator takes the packet's `round` and `since` from it.
- Under a live away lease the hand-off goes through afk "Decide" ([rework.md](../../skills/review-gate/references/rework.md)), unchanged.

### 6.4 The round cap and "checkpoint due"

Narrowed, not removed and not kept as is:

- **Not kept as is.** With `Rework limit` at its default of 2, the cap fires after the second `REWORK` head, which is the first moment the stop rule can fire. Every pull request that reaches a second `REWORK` would go to the owner, whether its count fell or not, and decision C would never let a converging loop continue.
- **Not removed.** A falling count still allows a long loop: each round's delta can bring new findings, and a count that falls by one per round from nine runs nine rounds. The cap bounds that, and a user who recorded a limit keeps a meaning for it.
- **Narrowed.** The stop rule is the primary stop; `Rework limit` stays as the ceiling on `REWORK` rounds, counted as today (distinct heads with a counted `REWORK` marker, across kinds). Its default rises from 2 to 4, the highest value `review_limits.py` accepts today; the accepted range stays 2 to 4. A recorded value is kept. Q6 offers the alternatives.
- `checkpoint due: <count>/<limit>` keeps its form and its trigger (count at or above the limit, beside a blocked merge). `stop due` is a separate line, so a reader can tell a ceiling from a stalled count.
- Enforcer: `review_route.py --pr` for both stops (it routes nothing); the coordinator running it before every round with `--pr` stays advisory, as today.

## 7. D: model family, not host

### 7.1 Maker family

One function, `review_route.maker_family(agent, model)`, decides it:

| Model id | Maker family |
| --- | --- |
| starts with `claude-` | `claude` |
| starts with `gpt-` | `codex` |
| starts with `gemini-` | `antigravity` |
| `app`, `default`, empty, or any other id (a gateway id, a ZCode model) | the install family of `agent`, as `ledger_family` gives it today |

- The last row keeps today's answer wherever the model is unknown. The one case where that can be wrong is Antigravity's desktop transport, which records `--model app` because the app picks the model: Q5.
- `MODEL_RANKS` and `higher_model` are keyed by family already and now receive the maker family, so a Claude Fable run through Antigravity is a higher model over a Claude Opus author under the same conditions as a Fable run through Claude Code.

### 7.2 Effects

| Where | Today | After |
| --- | --- | --- |
| Ledger | `agent` and `model` per dispatch and binding | unchanged: no new field; the family is derived when read |
| `review_route.bindings`, `bound_heads`, `author_evidence` | family from the binding's `agent` | maker family of the binding's agent and model; the author families are maker families |
| Commit trailers | each `Co-Authored-By` must name a bound family | each must name the maker family **or** the install family of a binding in the range (an Antigravity-run Claude session may sign `Antigravity`); trailers still never add an author family on their own |
| `review_route.posted_reviews`, `posted_reviewers` | keyed by `(comment id, install family)` | keyed by `(comment id, maker family)` |
| Marker second line | `Reviewer: <family>` names the install family | names the maker family; when it differs from the dispatch's install family, the line must also carry `model=<full id>`, equal to the dispatch's model, or `merge_check.py --independent` does not count it. An optional ` via=<install family>` is for people and is never read as evidence |
| `merge_check.py --independent` | `tied` looks up the install family | looks up the maker family; independence compares maker families |
| Same-family fallback | `fallback_line(family)`; other present families shown out by live readings | the fallback line names the maker family; another maker family counts as out only when every install that would run a model of that maker for the review is out (a Claude install's `week-all`, an Antigravity line's `claude-gpt` pool when it would run a Claude model) |
| `run_choice.runs` | each run has `family` (the install's) | each run keeps `family` (install: quota pool, transport, form, reachability) and gains `maker` |
| `review_route.route` | candidates, author drop and fallback by `family` | independence, author drop, the higher-model exception and the fallback family by `maker`; quota, reachability and form by install |
| Router output row | `family form reason`; an `assigned-higher-model` row appends `<install> <model> effort=<e>` | the first field is the maker family; a row whose run's install family differs from it appends `<install> <model> effort=<e>` the same way, and its form is the install's pinned-model form (`headless` for Antigravity, since the desktop transport takes no model) |
| `route_pick.py pick --author` | drops runs of the author's install family | drops runs whose maker family is the author's, unless `reviews_own_family` keeps them |
| Ledger scorecard (`ledger.py summary --scorecard`) | groups by install family | unchanged: it measures installs |

The routing table's other users (advisor contrast, committee seats) are out of scope: decision D names review independence.

### 7.3 Enforcers

`merge_check.py --independent` (counting) and `review_route.py` (routing); dispatching the install, model and effort a row names stays advisory.

## 8. E: design review of specs and plans

### 8.1 When it runs

| Depth and level | Before `speckit-tasks` |
| --- | --- |
| MIN or NORMAL, and level 1 to 3 | Spec Kit's own commands; `speckit-analyze` is required (see Q1) |
| DEEP, or level 4 or 5 | `speckit-plan`, `speckit-analyze`, then one cross-family design review of the spec and plan; findings go back into the spec or plan through their owning phase; then `speckit-tasks` |

- When the Spec Kit depth gate takes the direct path (no `speckit-tasks`), the design review still runs at DEEP or level 4 or 5, before implementation starts.
- Outside Spec Kit, the same review runs on a spec a pull request adds or changes, by the rule in 8.5.

**Conflict to settle (Q1).** The `speckit-analyze` skill that Spec Kit 1.4.5 installs states it "MUST run only after `/speckit-tasks`" and aborts without `tasks.md` (its prerequisite script runs with `--require-tasks`). "Analyze before tasks" cannot run on that version as written. Until the owner answers Q1, the Spec Kit adapter change (part 11.2, row E) follows option (a) of Q1 and marks the order as pending.

### 8.2 The review mode of `advisor`

A new reference, `skills/advisor/references/design-review.md`, beside `choose.md`; `SKILL.md` gains one pointer line, as for the choose mode.

- **Not a proposal.** At DEEP or level 4 or 5 the review is a gate step, like a code review: the coordinator dispatches it without the advisor's "propose and wait for the user's yes", which this mode narrows.
- **Packet.** `spec.md`, `plan.md` and the plan's other artifacts that exist (research, data model, contracts), the `speckit-analyze` report when one exists, the constitution, the acceptance criteria, the router's depth, trigger and level, and the consumers the coordinator already knows. Outside Spec Kit: the spec file and the files it names.
- **Checklist (fixed).** Each item is answered, with "nothing found" allowed:
  1. **Feasibility.** Can the plan be built as written with the named tools, hosts and limits?
  2. **Consumers.** Every consumer of what changes (callers, files, formats, hooks, other skills, hosted checks, users' saved settings) is named and handled.
  3. **Migration and rollback.** Stored state, formats and contracts move safely: crash-safe at every step, readable by the previous and the next version side by side (mixed versions), and with a rollback that the plan names.
  4. **Parity.** A user who changes nothing sees no change, or the spec says what changes for them and why.
  5. **Owner questions.** What only the owner can settle, each with options.
- **Blocking in round 1.** A finding blocks when it shows that the plan as written cannot meet an acceptance criterion, a constitution principle or a scoped rule; misses a consumer of what it changes; changes stored state, a format or a contract without a crash-safe, mixed-version migration and a rollback; or changes behavior for users who change nothing without the spec saying so. From round 2 on, A, B and C apply as for any kind.
- **Owner questions are not findings.** They go under `### Owner questions`; the coordinator takes them to the owner (or afk "Decide") before `speckit-tasks`. A verdict of `APPROVE` with open owner questions is allowed: the review judges the design, the owner settles the choices.
- **Read-only.** The briefing's closing line keeps "Do NOT edit, create, or delete any files", with one exception named in it: filling the body file that `post_review.py` creates and running the posting command, when a pull request exists.

### 8.3 Routing, model and effort

- **Family.** `review_route.py --base <base ref> --kind design --level <n>` takes the candidates of the plan row (today `run_choice.runs` for `plan`, the same lines `route_pick.py pick --kind plan` prints; once the decision-matrix spec of a sibling pull request, `decision-matrix.md`, lands, its row for plan reviews), drops every run whose maker family (part 7) is an author family, and picks the first that is reachable, takes the level and has quota. Its row is `<maker family> <form> plan-row <install> <model> effort=<effort>`.
- `--level` is required with `design`: the plan row is chosen by level. Without it the router exits 2.
- No higher-model exception and no same-family fallback: the decision says cross-family (Q7). When no other family can run it, the router exits 2 and names `design` on stderr; with other kinds in the same call it prints nothing, as for any call it cannot route whole, so the coordinator routes the other kinds alone and takes the design review to the owner.
- **Model and effort** are the ones the row prints. The rule text never names a model or an effort.
- **Ledger.** `ledger.py start --kind review --pick-kind plan --agent <agent> --model <model> --effort <effort> ...`; `finish --outcome accepted --head <commit holding the reviewed spec and plan>`, with `--review-url` for each posted comment when a pull request exists. No new ledger field: `--pick-kind plan` already exists.

### 8.4 Spec Kit adapter (advisory)

In a Spec Kit repository the design review is agent judgment (advisory): nothing reads Spec Kit's phase state. Rounds still follow A, B and C, counted by the coordinator from the reports, since there may be no pull request yet; the reviewed head of a round is the commit the coordinator made of the spec and plan before dispatch.

### 8.5 Pull requests: `kind=design`

Where specs reach the default branch through pull requests, `merge_check.py` adds `design` to the floor when both hold:

1. a file is added, modified or renamed (to) a **spec path**: `docs/specs/*.md` except `docs/specs/index.md` and `docs/specs/release-*.md` (the index and release records are bookkeeping, not designs), or a Spec Kit feature's `specs/*/spec.md` or `specs/*/plan.md`; and
2. the pull request body has one valid router marker with `depth=DEEP`, and the repository adopted the gate (the same condition under which `add=` counts today).

Otherwise the floor is unchanged: a spec pull request at MIN or NORMAL keeps its single docs review. The router marker's `add=` also accepts `design`, so an agent can add the review at any depth, never remove it.

- **Kinds line.** `kinds: docs design (DEEP spec: docs/specs/x.md)`; `KIND_ORDER` becomes code, security, docs, ui, design.
- **Docs stays.** A docs-only spec pull request at DEEP needs `kind=docs` and `kind=design`: the docs review checks accuracy, links and generic content, the design review the checklist. A design marker never stands in for another kind, and no other kind stands in for it.
- **Marker.** `<!-- fnl-review kind=design head=<sha> verdict=APPROVE|REWORK[ blocking=<n>] -->`, second line `Reviewer: <maker family> model=<full id>`; the model is required for this kind.
- **Independence.** With `--independent`, a design marker counts only when its family is none of the author families (maker families, part 7) and the ledger holds its posting record at the head, with the same model. `--fallback-family` never covers it; under an away lease the lease's fallback does not cover it either.
- **Carry.** A design review carries over base merges like any other kind ([review-carry.md](review-carry.md)).
- **Posting.** `post_review.py` accepts `kind=design` and refuses a relayed one, as for docs and UI (the relay receipt records code and security only).
- **Metrics.** `fnl_metrics.MERGE_KINDS` gains `design`, so the `merge_gate` event's kinds and the auto-merge record can name it. That is a new value in a closed field: `docs/specs/usage-metrics.md` and `PRIVACY.md` (where they list the kinds) change in the same pull request. The metrics hook records no review event for a design marker, as for docs and UI.

Enforcer: `merge_check.py` for the floor and the marker; agent judgment for the review's content (advisory).

## 9. Hosted check

The hosted `merge-check` status reads the router marker, the changed files and the comments, so it computes the `design` kind and the `stop due` line the same way. It has no ledger, so it proves neither independence nor maker families, as today ([merge-check.md](../../skills/review-gate/references/merge-check.md)).

## 10. Rules this spec replaces or narrows

| Rule today | Where | Change |
| --- | --- | --- |
| What blocks: AC, scoped rule, regression; security CRITICAL, HIGH and NEEDS-VALIDATION always | [review-convergence.md](review-convergence.md) decision 1; [SKILL.md](../../skills/review-gate/SKILL.md) "Findings"; the blocking rule of [convergence.md](../../skills/review-gate/references/convergence.md) | **Narrowed** from round 2 on: also Critical or High (part 4). NEEDS-VALIDATION pending Q4 |
| "Delta-only re-review" | `convergence.md`; [review-convergence.md](review-convergence.md) part A | **Replaced** by the verification pass (part 5) |
| "reviewers review the new head (the change since the last review, plus the impact set it reaches)" | [SKILL.md](../../skills/review-gate/SKILL.md) "Pull requests", rule 2 | **Narrowed**: the impact set only through a named consumer (5.1) |
| "A re-review is a new one-shot run ... whose brief carries the earlier findings" | [reviewers.md](../../skills/review-gate/references/reviewers.md) "Engines per family"; [routing-and-posting.md](../../skills/review-gate/references/routing-and-posting.md) "Packet" | **Extended**: packet fields, `## Earlier findings`, numbered findings (5.3, 5.4) |
| Round cap: `Rework limit` default 2 stops routing | [review-convergence.md](review-convergence.md) decision 2 and B2; `rework.md`; `review_limits.SETTINGS` | **Narrowed** to a ceiling, default 4; the stop rule is the primary stop (6.4) |
| `checkpoint due: <count>/<limit>` | `merge_check.py`; `merge-check.md` | **Kept**; `stop due` added beside it |
| Marker grammar: kinds `code`, `security`, `docs`, `ui`; verdicts `APPROVE`, `REWORK` | [review-kinds.md](review-kinds.md) "Markers"; `review_pr.MARKER`; [routing-and-posting.md](../../skills/review-gate/references/routing-and-posting.md) "Post" | **Widened**: `kind=design`, `blocking=<n>` on `REWORK` |
| Author families from the binding's agent; reviewer family from the dispatch's agent | [routing-resolver.md](routing-resolver.md) decisions 8 and 9; the Independence paragraph of [CLAUDE.md](../../CLAUDE.md) "Reviews"; `review_route.ledger_family` | **Replaced** by the maker family (part 7) |
| "Every marker's second line names the reviewing family first" | [reviewers.md](../../skills/review-gate/references/reviewers.md) "Engines per family" | **Narrowed**: the maker family, with `model=` when the install differs |
| Fallback evidence: every other present family out | the same-family security fallback paragraph of [CLAUDE.md](../../CLAUDE.md) "Reviews"; [reviewers.md](../../skills/review-gate/references/reviewers.md) "Same family" | **Narrowed** to maker families, each out on every install that would run its models |
| Floor computed from the changed files only | [review-kinds.md](review-kinds.md) decision 1; [CLAUDE.md](../../CLAUDE.md) "Reviews" | **Widened**: `design` also depends on the router marker's depth (8.5) |
| Router row `family form reason` | [routing-and-posting.md](../../skills/review-gate/references/routing-and-posting.md) "Route", its output paragraph | **Extended**: maker family first, install and model appended when the install differs; `design` rows |
| Clarify, checklist and analyze "for real ambiguity or where ... required" | [speckit.md](../../skills/coding-router/references/workflows/speckit.md) "Steps" | **Narrowed**: analyze required (placement per Q1) |
| Direct path "runs no separate analyze or converge step" | [speckit.md](../../skills/coding-router/references/workflows/speckit.md) "Spec Kit depth gate" | **Narrowed**: at DEEP or level 4 or 5 the design review runs before the direct path |
| Advisor: "Propose an advisor and wait for the user's yes" | [advisor SKILL.md](../../skills/advisor/SKILL.md) "When to run" | **Narrowed**: not for the review mode at DEEP or level 4 or 5 (8.2) |
| `MERGE_KINDS = code, security, docs, ui` | `fnl_metrics.py`; `usage-metrics.md` | **Widened** with `design` |

## 11. Rule text and files

### 11.1 Text for the Reviews section of `CLAUDE.md` (for the owner's approval)

In the paragraph that opens "Pull requests follow `review-gate`", the sentence "`merge_check.py` computes a floor from the changed files, and the agent may add kinds through the router marker's `add=` suffix but never remove one." becomes:

> `merge_check.py` computes a floor from the changed files and, for the design kind, the router marker's depth, and the agent may add kinds through the router marker's `add=` suffix but never remove one.

After that paragraph, a new paragraph:

> Design reviews (owner decision, 07/12/2026; design in `docs/specs/review-rounds.md`): a pull request that adds or changes a spec file (`docs/specs/*.md` other than the index and release records, or a Spec Kit feature's `spec.md` or `plan.md`) and whose router marker says `depth=DEEP` also needs a `kind=design` review: one cross-family review of the design against a fixed checklist (feasibility, every consumer of what changes, crash-safe migration and rollback across mixed versions, parity for users who change nothing, questions only the owner can settle), run by `advisor` in its review mode on the model and effort the routing table gives plan reviews. It counts only from a family that is none of the author families, with its posting record and the model it names; neither the higher-model exception nor a same-family fallback covers it. At other depths a spec pull request keeps its single docs review (enforcer: `merge_check.py`). In a Spec Kit repository the same review runs before `speckit-tasks` at depth DEEP or level 4 or 5 (advisory, agent judgment).

After "Review carry", a new paragraph:

> Review rounds (owner decisions, 07/12/2026; design in `docs/specs/review-rounds.md`): a pull request's rounds are counted per review kind, one per head that received a counted marker of that kind. From round 2 on, a review is a verification pass over the pull request's change since that kind's last reviewed head: it rules each earlier finding fixed, not fixed or partly fixed with file and line evidence, and reports new defects only inside that change or where the change breaks a consumer it names; pre-existing issues are notes. From round 2 on, a finding blocks only when it is Critical or High and would block in round 1 (a security NEEDS-VALIDATION item still blocks); Medium and Low findings are listed as notes (advisory, agent judgment; `post_review.py` requires a `REWORK` marker to carry its `blocking=` count). When a kind's blocking count does not fall from one round to the next, the coordinator stops and takes the pull request to the owner, or under an away lease to afk "Decide"; `Rework limit` stays as the ceiling on `REWORK` rounds (enforcer: `review_route.py --pr`, reading the markers).

In "Independence", "and every co-author trailer, a merge commit's included, names a family inside that set." becomes "and every co-author trailer, a merge commit's included, names a family inside that set or the install family of a binding in the range.", and after that sentence comes a new one:

> A family is the maker of the model that ran, whatever install launched it: a Claude model run inside Antigravity counts as `claude`, and a run whose model names no known maker counts as its install's family; quota and transport stay per install (owner decision, 07/12/2026; enforcers: `merge_check.py --independent`, `review_route.py`).

In "Same-family security fallback", "every other present review family is shown out of quota by a live reading" becomes:

> every other present review family is shown out of quota by a live reading on every install that would run that family's models for the review

### 11.2 Files each part changes

| Part | Files |
| --- | --- |
| A, B, C | `skills/review-gate/SKILL.md` (pointer lines in its findings and pull request rules only; it is at its size limit); `references/convergence.md` (blocking by round, verification pass); `references/rework.md` (stop rule, ceiling, `--rounds`); `references/merge-check.md` (`stop due`); `references/routing-and-posting.md` (`--rounds`, packet fields, marker grammar); `references/reviewers.md` (packet, re-review); `review_pr.py` (`MARKER`, `review_rounds`); `post_review.py` (`blocking=`); `merge_check.py` (`stop due`); `review_route.py` (stop rule, `--rounds`, `build_packet` `since` and `earlier`); `review_limits.py` (default 4); `brief_check.py` (`rule_8_verification`, `warning rule_8_round`); `skills/handoff/references/brief-template.md` (`Round:`, `## Earlier findings`) |
| D | `review_route.py` (`maker_family`, bindings, posted reviews, routing, output rows); `run_choice.py` (`maker`); `route_pick.py` (`--author` by maker); `merge_check.py` (`tied`, `reviewer_family`, fallback evidence); `review-gate` `references/reviewers.md` and `routing-and-posting.md`; `delegate` `references/agents/antigravity.md` (a Claude model run through Antigravity is reviewed and counted as Claude) |
| E | `merge_check.py` (spec paths, `design` floor, `KIND_ORDER`, marker); `review_pr.py` (`kind=design`); `post_review.py`; `review_route.py` (`--kind design`, `plan-row`); `fnl_metrics.py` (`MERGE_KINDS`); `scripts/metrics_hook.py` (ignores design markers); `skills/advisor/SKILL.md` (pointer) and `references/design-review.md` (new); `skills/coding-router/references/workflows/speckit.md` (its steps and depth gate); `skills/coding-router/references/pr-marker.md` (`add=design`); `review-gate` `references/merge-check.md` (the review kinds table and a design paragraph) |
| All | `CLAUDE.md` (11.1, after the owner's yes); `skills/help/references/skills/review-gate.md`, `advisor.md`, `coding-router.md`; `skills/help/references/map.md`; `README.md` where it lists review kinds; `skills/update/references/upgrades.json` (notes: the new default ceiling, the `blocking=` field for reviewers' own scripts, `kind=design`); `docs/specs/usage-metrics.md` and `PRIVACY.md` (the `design` kind value only; nothing else stored changes); `CHANGELOG.md` |

`PRIVACY.md` changes only for the new kind value: the blocking count is part of a public pull request comment, which the plugin already reads and does not store; the ledger gains no field; maker families are derived when read.

Every script named here changes in each of its copies, which `tests/test_shared_copies.py` keeps equal: `review_route.py`, `run_choice.py` and `review_pr.py` in `scripts/`, `skills/delegate/scripts/` and `skills/review-gate/scripts/`; `post_review.py` and `brief_check.py` in `scripts/` and their skill folder; `review_limits.py` in `scripts/` and the `delegate`, `handoff`, `review-gate` and `setup` skill folders.

## 12. Tests by module

| Module | Covers |
| --- | --- |
| `tests/test_post_review.py` | `REWORK` without `blocking=` refused; `APPROVE` with it refused; `blocking=0`, `blocking=100` and a leading zero refused; `kind=design` accepted; a relayed `kind=design` refused |
| `tests/test_merge_check.py` | old `REWORK` markers still count; `stop due` printed when the count does not fall, with an unknown count, and not when it falls or the last round approves; `checkpoint due` at the new default of 4 and at a recorded 2 |
| `tests/test_merge_check_kinds.py` | `design` added for a DEEP spec change; not for NORMAL or MIN; not for `docs/specs/index.md` or a release record alone; `specs/001-x/plan.md` counts; a removed spec does not; `add=design` at NORMAL; spec plus a script gives code, security and design; not adopted: no `design` |
| `tests/test_merge_check_independent.py` | maker family: an Antigravity dispatch with `claude-opus-5-5` reviewing a Claude-authored change does not count; with `gemini-*` it does; with `app` it counts as Antigravity (pending Q5); a maker-family marker without `model=` does not count when the install differs; a Claude Fable run through Antigravity over an Opus author counts as a higher model; a design marker from an author family never counts, a higher model included |
| `tests/test_merge_check_fallback.py` | the fallback names the maker family; another maker family is not out while an Antigravity line that would run its model has quota; `--fallback-family` and a live lease never cover `kind=design` |
| `tests/test_review_carry.py` | a carried head is not a round; a design review carries |
| `tests/test_review_route.py` | stop rule: counts 2 then 2, 2 then 3, unknown then 1, 0 then 1 exit 1 with the `stop:` line; 3 then 1 routes; `--owner-scope delta` routes past it; `--rounds` lines; `build_packet` `since` with a base merge in between (the merge's paths are not in `delta_stat`) and after a rebase (`rebased: true`); bindings and trailers by maker family (an `Antigravity` trailer on a binding that ran a Claude model is accepted, and the author family is `claude`); routing drops an Antigravity line that would run a Claude model when Claude wrote the change, and its row names the install and model with form `headless`; `--kind design` picks the first non-author plan-row run, needs `--level`, and exits 2 with no independent family |
| `tests/test_route_pick.py` | `--author claude` drops an Antigravity run of a Claude model and keeps its Gemini run |
| `tests/test_brief_check.py` | `rule_8_verification` for a round-2 brief missing `Reviewed head:`, `Diff range:` or `## Earlier findings`; `warning rule_8_round` without `Round:`; a round-1 brief unchanged |
| `tests/test_metrics.py`, `tests/test_metrics_hook.py` | `design` accepted in `merge_gate` kinds; the hook records nothing for a design marker and still parses `blocking=` markers |
| `tests/test_shared_copies.py` | the copies of `review_pr.py`, `run_choice.py`, `review_route.py` and `post_review.py` stay equal (existing groups) |
| `tests/test_advisor_choose.py` (pattern) | a new `tests/test_advisor_design_review.py`: the reference exists, names the five checklist items and the posting exception, and `SKILL.md` points to it |
| `tests/test_spec_status.py` | this spec's status line and index row |

Fixtures use synthetic repositories, comments and ledgers; no test calls GitHub or a model.

## 13. Parity

- **Converged in round 1.** A pull request whose required kinds all approve at the first reviewed head, that is not a DEEP spec change, and whose authors and reviewers ran models of their own install's family sees no change: the same kinds, markers (`APPROVE` carries no new field), verdict lines and exit codes, no `stop due` and no new line from the router.
- **Maker equals install.** Every Claude Code, Codex and Gemini-on-Antigravity run maps to the family it maps to today, and the `app` and `default` models keep their install's family; routing rows and evidence differ only for runs of another maker's model.
- **Spec pull requests below DEEP** keep their single docs review.
- **Recorded `Rework limit`** values are kept; only the default changes.
- **In flight at upgrade.** A pull request with an old `REWORK` marker stops at its next `REWORK` round (unknown count, 6.2), once; the owner's `--owner-scope` continues it.

## 14. Pull requests

| # | Content | Review kinds |
| --- | --- | --- |
| 1 | This spec | docs |
| 2 | `CLAUDE.md` text of 11.1, after the owner's yes | code, security |
| 3 | Part D, with its tests | code, security |
| 4 | Parts A, B, C: marker grammar, `post_review.py`, the stop rule, `--rounds`, the packet, `brief_check.py`, `review-gate` and `handoff` text, help | code, security |
| 5 | Part E: `kind=design`, `--kind design`, the advisor's review mode, the Spec Kit adapter, metrics kind value, `PRIVACY.md` and `usage-metrics.md`, help | code, security |

Part D lands before E, because design independence compares maker families. Each code pull request waits for pull request 2 and records its line under `Unreleased`. Part 4's marker grammar lands in the same pull request as its `post_review.py` refusal, so no reviewer is told to post a field the parser does not read.

## 15. Open questions

Only what decisions A to E leave open. Each names the spec's default until the owner answers.

- **Q1. Where `speckit-analyze` runs.** Spec Kit 1.4.5's analyze requires `tasks.md`. (a) Design review after `speckit-plan`, before `speckit-tasks`, as decided; analyze stays required, after `speckit-tasks` and before implementation, where Spec Kit runs it, and the direct path has none (default). (b) `speckit-tasks`, then analyze, then the design review, before implementation: the review sees tasks, but tasks may be cut again after its findings. (c) A spec-and-plan analysis by the coordinator before tasks, outside Spec Kit's command: the plugin would then own an analysis Spec Kit already ships.
- **Q2. Stop after an approval.** A round with blocking findings that follows an `APPROVE` (new work pushed after approval) fires the stop rule as written. (a) Keep (default). (b) Compare only rounds that follow a `REWORK`, so a new finding after an approval starts a new sequence; the ceiling still bounds it.
- **Q3. Threshold after an approval.** The same case for A: new work pushed after round 1 approved is held to the round-2 bar, so a Medium defect in it does not block. (a) Keep (default). (b) Round 2's bar applies only after a `REWORK`; after an `APPROVE`, the delta is reviewed at round 1's bar.
- **Q4. Security NEEDS-VALIDATION from round 2.** It is not a severity. (a) It keeps blocking in every round (default; the stricter reading). (b) It blocks only when the reviewer rates its potential impact Critical or High.
- **Q5. Antigravity's desktop model.** `--model app` names no maker, and the app may run a Claude model. (a) Count it as Antigravity, as today, with the brief telling the reviewer to set the app to a Gemini model (default; advisory). (b) The reviewer states the model the app ran on the marker's `model=`, and the maker of that model decides (self-reported, the same trust as the ledger's models). (c) An `app` review counts as no family, so only the CLI transport with a named model can give an independent review from Antigravity.
- **Q6. The ceiling.** (a) Default 4, range 2 to 4 (default). (b) Keep default 2: the stop rule then only adds the reason to a stop the cap already makes. (c) Remove the cap, so only C stops; a falling count is bounded by the round-1 count plus what each delta adds.
- **Q7. When no other family can review a design.** (a) No fallback and no higher-model exception: the owner, or afk "Decide", settles it (default; "cross-family"). (b) The higher-model exception counts for design too. (c) The recorded same-family fallback covers design like the other kinds.
- **Q8. Level in the pull request.** `merge_check.py` sees the depth, not the level, so a level 4 or 5 spec at NORMAL depth is advisory only. (a) Keep (default). (b) The router marker gains an optional `level=<1-5>` and level 4 or 5 also adds `design`.
- **Q9. Spec paths.** (a) The fixed list in 8.5 (default). (b) A repository names its spec paths in its approved project settings file, read like the auto-merge setting.

Not open: a review brief without `Round:` gets a warning, not a refusal, in 0.4.0, as the test-level line did (the test levels of [review-convergence.md](review-convergence.md)); the refusal can come in the next MINOR release.

## 16. Out of scope

- How reviewers assign severity (unchanged since [review-convergence.md](review-convergence.md)).
- Maker families for the advisor's contrast and the committee's seats.
- A design review of every spec at every depth.
- Changes to the decision-matrix rows themselves; this spec only names which row a design review reads.
