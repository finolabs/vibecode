# Routing resolver: one answer for quota, authorship and reviewer family

Status: draft; scope decided by the owner on 01/12/2026 (fix routing audit HIGH 2, 3 and 4 and the two items PR 415 deferred before tagging 0.3.5); the owner approved the `CLAUDE.md` text below on 01/12/2026 ("Duyệt cả A và B"), recorded in `CLAUDE.md` `## Reviews`.

## Why

A read-only audit of the setup → matrix → delegate → review → merge chain (01/12/2026, local file `.finolabs/research/routing-audit-2026-12-01.md`) found that `route_pick.py`, `review_route.py`, `merge_check.py`, `session_start.py` and `ledger.py` each decide quota, author family and reviewer family by their own rules. Three of its four HIGH findings remain after PR 416:

- **Quota (HIGH 2).** Review routing skips a family when any pool of every fresh install is below 10% (or below the user's weekly floor). The same-family fallback in `merge_check.py` counts a family as out only when *every* pool of every configured install is below 10%. Codex at 5h 79% / weekly 2% is skipped for dispatch, so the review goes same-family, and the same Codex still blocks that fallback: a dead end.
- **Authorship (HIGH 3).** `review_route.author_family` accepts only a ledger record whose `head` is the pull request head, from an implementation dispatch finished with `--head`, and one family across the whole range. Desktop and local task sessions write no such record, so the coordinator writes `ledger.py start --agent claude-session --kind implement` plus `finish --outcome deferred --retro --head <sha>` by hand for every pull request; a pull request with commits from two families never routes.
- **Merge independence (HIGH 4).** `merge_check.py --independent` pairs each posted verdict with the family routing *would pick now*. Quota recovery or a role change flips the verdict for an unchanged comment, and nothing ties the counted comment to the family that wrote it.
- **Deferred from PR 415.** Antigravity's desktop `app` model reads quota differently in `review_route.py` (pool `other`, never out) and `route_pick.py` (the whole family, out when any pool is out). `ledger.py start` ranks the dispatch with the default `implement` query and no author, not the query the coordinator ran.

## Decisions (owner-approved 01/12/2026)

| # | Decision | Recommendation |
| --- | --- | --- |
| 1 | Where the quota answer lives | `quota_probe.quota_state` (the module all six copies already share and CI keeps identical). Every consumer asks it; none parses pool lines itself. |
| 2 | When an install is out | A fresh reading (measured no later than now, every reset ahead and inside its window) with **any** pool the run spends below 10% (`OUT_PERCENT`). A window that is spent stops the run whatever the other window says. Status lines print the cached fraction's own decimal value rounded down to one decimal (9.6%, never 10%; exact decimal arithmetic on the stored value), so the decision compares the reading itself, not a display rounding, and the dashboard's floor flag compares the same value (round-2 and round-3 reviews of PR 418). |
| 3 | Which pools a run spends | Codex: every pool. Claude: `week-all` (unchanged from routing; `session` and `week-model` never exclude). Antigravity with a known model: that model's pool (`assignments.pool`). Antigravity's `app` model, an unset model or the `default` model: the pool is unknown, so the install is out only when **every** bucket of every pool is below 10% (several buckets can share a pool name), and `unknown` when some are. |
| 4 | When a family is out | A live rate-limit marker, or every expected install out. Expected installs: the canonical quota config's installs of that family when it records them, else the installs that have a status line, for routing and the merge check alike. Routing and the merge check read the same snapshot, which lists every agent the config records, confirmed or not (an enabled agent awaiting its confirmation is expected, never absent). The merge check reads strictly: a config that cannot be read, or quota state that cannot be read or has the wrong shape, refuses the fallback, never passes for a missing one, even when no other family is present. A live Claude "no plan limits" record of an install wins over a cached reading of the same install. A missing or stale reading is `unknown`, never out. The cache refuses a JSON object with a repeated key. The startup summary prints the same state (`ok`, `unverified`, `reserve`, `out`, or `limited` for a live marker), the percent only as display. |
| 5 | Weekly floor | Advisory and distinct from evidence: an install between 10% and its recorded floor on a weekly pool it spends is `reserve`. Implementation routing (`route_pick`) drops a reserve candidate as before; review routing uses a reserve family before the author's own family; fallback evidence needs `out`, so a reserve family is never evidence. The dead end of HIGH 2 cannot recur through the floor, because routing reaches same-family only when every other family is `out` by the same function the merge check uses. |
| 6 | Fallback evidence | `merge_check --independent --fallback-family` asks review routing's `review_states` for each reviewed kind: every present family other than the authors must be `out` for the model its review of that kind would run, at every level and with no level, because the merge check does not know the reviewed work's level; every required kind counts, `ui` included. Each kind is judged on the route it takes (`review_route.effective_kind`, which routing uses too): a `ui` or `docs` review whose role owner is missing, an author, out or reserve routes as a code review, so the code review's pools decide; otherwise its owner is reachable and no fallback is granted (round-2 review of PR 418). |
| 7 | Binding a head to a family | New `ledger.py bind-head --agent <agent> [--checkout <path>]` writes one `bind` line (time, the checkout's current `HEAD`, the agent, checkout identity digest, coordinator session digest). It is what a desktop or local task session runs after its last commit and before it opens or updates its pull request (`delegate` coordinator sessions). It reads the head with the bounded Git metadata and object readers review routing uses and starts no git process; those readers cap an offset-delta header at ten bytes, the pack folder's entries while listing them, each commit's parents (parsed once, unique) and the whole process's lookups at a byte budget that counts decompressed bytes too, past which they refuse. An implementation `finish --head` keeps binding as today. |
| 8 | Author families | Every family bound (decision 7, or an implementation finish with `--head`) to a commit inside `base..head`. The head itself must be bound. Every commit in the range except a merge commit (two or more parents, such as syncing the base branch in) must carry at least one `Co-Authored-By` trailer, and every commit's trailer families must lie inside that set (the merge exception: regression of PR 415, whose merges from main carried no trailer). Trailers alone never establish a family: every co-author line of every commit, merges included, must be a recognized trailer of a bound family, so an unsupported or malformed one refuses. Trailers are read only from the trailer block (the last paragraph after the subject, every line a trailer; a continuation line is part of its trailer's value); a co-author line in the body's prose is ignored, and a last paragraph mixing one with prose refuses. Only a well-formed record binds: a `bind` line with an ISO time and offset, its head and a known agent, or the only `finish` of an `implement` dispatch, written after a start that names the same agent. A ledger line that does not parse or repeats a key, or a malformed record holding a head inside the range, refuses: authorship is then uncertain. |
| 9 | Reviewer family of a counted review | The family named by the marker's second line (`Reviewer: <family>`, the first word, ASCII, one of the known families) **and** a posting record: an accepted `review` dispatch of that family in the local ledger whose `reviewed_head` is the marker's head and whose finish recorded `review_posted: true` and the marker's own comment number (`review_comments`, from each `--review-url`), with the dispatch's model equal to the marker's `model=` when both name one; one comment belongs to one dispatch, and the two models of the two-model rule need two dispatches (round-3 review of PR 418). A finish at that head that does not pair with one earlier review start, or repeats its dispatch's finish, makes the ledger corrupt; a pair counts only with the fields the writer writes (a non-empty id, ISO times with an offset, the finish not before its start, a known outcome). Both must agree, per counted marker of every required kind, `ui` included. A review is independent when that family is none of the author families. Routing's current pick is never evidence. |
| 10 | Same-family fallback and away lease | Unchanged in what they require, except decision 6's evidence and that `<family>` must be one of the author families. A fallback marker (`Reviewer: <family> (same family as the author; ...)`) still needs `--fallback-family`, and, outside a lease and under one, counts only with that family's posting record at the head (decision 9's record; round-2 review of PR 418). Under a lease, a marker without the fallback line counts only as decision 9 says (the family it names, with its posting record, none of the authors); the configured role no longer supplies a family, because the approved Independence text has no lease exception (security review of PR 418). |
| 11 | Ledger rank | `ledger.py start` takes the query the coordinator ran: `--pick-kind <route kind>` (default `implement` for `--kind implement`, `advisor` for `advise` and `committee`; a `review` start needs it or records no rank), `--author <family>`, `--work-type`, `--level`, `--retry`. It records `pick_query` (those inputs) and `pick_result` (the survivors' agent names, at most five), beside `pick_rank`. Without `--coordinator` the record says `claude` as before, while the query uses `route_pick.py`'s own default (the coordinator recorded on this machine), as the coordinator's own command does. |

## Rule text for `CLAUDE.md` (owner-approved 01/12/2026)

In `## Reviews`, the "Same-family security fallback" paragraph's evidence clause changes from

> every other present review family is positively out of quota by the evidence `merge_check.py` reads (a fresh reading (measured no later than now, with every group reset still ahead; owner decision, 19/11/2026) with every pool below the routing floor, or a live rate-limit marker; ...)

to

> every other present review family is positively out of quota by the shared quota decision (`quota_probe.quota_state`, the one routing uses; owner decision, 01/12/2026, `docs/specs/routing-resolver.md`): a live rate-limit marker, or a fresh reading (measured no later than now, with every group reset still ahead) of every expected install with a pool the family's review of that kind would spend below 10%; a family held back only by a weekly floor is a reserve, not out (...)

and a new paragraph follows it:

> Independence (owner decision, 01/12/2026; design in `docs/specs/routing-resolver.md`): `merge_check.py --independent` counts a review as independent when its marker's second line names the reviewing family (`Reviewer: <family>`), the local ledger holds an accepted review dispatch of that family at the reviewed head, and that family is none of the pull request's author families: every family bound to a commit in the reviewed range by an implementation finish with `--head` or by `ledger.py bind-head`, with every commit's `Co-Authored-By` trailers inside that set. Commit trailers alone never establish a family, and the family routing would pick now is never evidence (enforcer: `merge_check.py`).

Round 3 (owner-approved 01/12/2026, both edits word for word, relayed by the coordinator session): the fallback paragraph's marker clause becomes

> each marker's second line starts with the exact fallback reviewer line and the marker has its own posting record (an accepted review dispatch of that family at the reviewed head that recorded that marker's comment), two models of the family approve each kind through two such dispatches when an enforcer script or instruction file changed, and the coordinator discloses the fallback on the pull request (advisory: the gate does not check the disclosure);

and the Independence paragraph's ledger clause becomes "the local ledger holds an accepted review dispatch of that family at the reviewed head that recorded that marker's own comment (`ledger.py finish --review-url`, once per posted comment), with the model the marker names when both name one". The coordinator commits that text.

No scoped exception changes: the quota probe's commands, cadence and stored data are untouched, and the ledger stays local.

## Acceptance

- [ ] AC1 Codex reading 5h 79% / weekly 2% (fresh): `quota_state(..., "codex")` is `out`; review routing for a Claude author with Codex as the only other family picks `claude same-family`; `merge_check --fallback-family claude` with the recorded fallback grants the same-family review (fails on current main).
- [ ] AC2 Codex weekly 12% with a weekly floor of 20%: `reserve`; review routing picks Codex (`weekly-reserve`) before same-family; `route_pick` still drops it; fallback evidence refuses because Codex is not out.
- [ ] AC3 Antigravity `app`: with argon depleted and gemini fine, `route_pick` and `review_route` agree that it is not out (`unknown`), and with every pool depleted both say out (fails on current main for `review_route`).
- [ ] AC4 `ledger.py bind-head --agent claude-session` in a checkout writes one `bind` line with the current head; `author_families` returns `{"claude"}` for a range whose head it bound and whose commits carry Claude trailers, with no hand-written implement record (fails on current main).
- [ ] AC5 A range with Claude commits bound at an inner head and Codex commits bound at the head returns `{"claude", "codex"}`; a trailer of an unbound family refuses; an unbound head refuses.
- [ ] AC6 `merge_check --independent`: a marker `Reviewer: codex model=...` with an accepted Codex review dispatch at that head and authors `{"claude"}` passes; the same marker without the posting record blocks; a marker naming a family among the authors blocks; changing quota readings or roles between two runs does not change the verdict (fails on current main).
- [ ] AC7 A `ledger.py start` of a review dispatch at level 3 with `--pick-kind code-review --author claude` records `pick_query` with those inputs and the rank computed from that query, not `implement`.
- [ ] AC8 Shared copies stay identical (`validate.yml` copy groups), `check-references.py` and `claude plugin validate .` pass, and the targeted test modules pass.

## Plan

1. `quota_probe.py`: `OUT_PERCENT`, `CLAUDE_POOLS`, `install_state`, `quota_state`; copy to all six folders.
2. `review_route.py`: `blocked_families`, `model_blocked`, `review_blocked` call `quota_state`; new `review_states`; `app` maps to the unknown pool; `author_families` (decision 8) beside a thin `author_family`; `posted_reviewers(head)`; `route` accepts several authors and the reserve tier.
3. `route_pick.py`: reserve drops as `below weekly floor`; `app` and `default` already map to the unknown pool.
4. `merge_check.py`: `independent_families` returns the author families and the posting families at the head; `evaluate` reads the reviewer family from each counted marker; `out_families` and `fallback` use the shared states.
5. `ledger.py`: `bind-head`; `bind` lines skipped by `load`; `--pick-kind`, `--author`, `--retry`, `pick_query`, `pick_result`.
6. Docs per the root agent context file's "Docs that describe the product": `ledger.md`, `coordinator-sessions.md`, `review-gate` `reviewers.md`, help references, `CHANGELOG.md`, the spec index.

## Tasks

### US1
- [ ] T1 Shared quota decision and its tests
- [ ] T2 Review routing on the shared decision, reserve tier, `app` parity
- [ ] T3 `bind-head` and author families
- [ ] T4 Recorded reviewer family in `merge_check`
- [ ] T5 Ledger rank from the real query
- [ ] T6 Docs and changelog

## Evidence

Pending.
