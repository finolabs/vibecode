# Review rounds, blocking threshold, model families and design reviews

Status: draft; spec only (no code); owner decisions 07/12/2026; proposed for 0.4.0.

This spec changes how a pull request's later review rounds work, when a loop stops, which family a review or an author counts as, and when a spec or plan gets a review of its own before tasks. It builds on [review-convergence.md](review-convergence.md) (what blocks, the round cap), [review-kinds.md](review-kinds.md) (the floor of review kinds), [higher-model-reviews.md](higher-model-reviews.md) (model ranks inside a family), [review-carry.md](review-carry.md) (reviews kept over base merges) and [routing-resolver.md](routing-resolver.md) (author families and posting records). Part 3.2 is the one place that says what evidence lets the gate trust less than a full review; part 10 names every rule the spec replaces or narrows.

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
| F | **Where `speckit-analyze` runs** (Q1, owner's answer (a), 07/12/2026). The design review runs after `speckit-plan` and before `speckit-tasks`. `speckit-analyze` stays required and runs after `speckit-tasks`, before implementation, where Spec Kit 1.4.5 places it (its analyze aborts without `tasks.md`); the direct path has none. This replaces E's "`speckit-analyze` required before `speckit-tasks`" and its "after `speckit-plan` and `speckit-analyze`". |

## 3. Terms and the evidence model

### 3.1 Terms

All of these are read from the pull request's comments the way `merge_check.py` reads them today: a **counted marker** is a comment whose unedited first line is an `fnl-review` marker and whose author has write access.

- **Markers of a kind.** For `code`, `security`, `ui` and `design`, the counted markers of that kind. For `docs`, the markers `merge_check.docs_verdict` reads: the docs and the code markers, because a code review covers docs, carry included. A code marker is a docs round and a docs baseline; a docs marker is never a code round or a code baseline.
- **Attempt.** Each counted marker of a kind is one attempt of that kind, ordered by its creation time. Several attempts can share a head.
- **Round.** Rounds are counted per review kind. The reviewed heads of a kind are the heads with at least one attempt of that kind, ordered by their earliest attempt; round *n* of the kind is the *n*-th. A head that only inherits a review through [review carry](review-carry.md) has no marker of its own and is not a round.
  - Why per kind and not per pull request: a kind that is first required at a later head (a UI file added in the third push, a `kind=design` review added after the depth rose to DEEP) has had no full review yet, and a verification pass (B) needs an earlier review of the same kind to verify. Decision A's "round 2 of a pull request" is read as round 2 of each kind; for the usual pull request, whose kinds are all reviewed at the first reviewed head, the two readings agree.
- **Last reviewed head** of a kind: the head of its latest round. For a review about to run, the **baseline head** is the head of the kind's latest round at another head than the one it reviews.
- **Blocking count** of an attempt: `APPROVE` is 0; `REWORK` is the count on the marker's blocking line (part 4.3). A `REWORK` without that line is **unknown**, whether it was posted before this change or by an older writer after it. The count of a round is that of its latest attempt (on a tie, `REWORK` wins and then the higher count).
- **Effective marker** of a kind at a head: the one counted marker `merge_check.verdicts` selects there, the latest, and on a tie the `REWORK` (for docs, the one `docs_verdict` selects).
- **Proved baseline** of a kind: the effective marker at the baseline head, when the evidence of 3.2 holds for it. Only a proved baseline lowers the review bar (A) or the scope (B). Rounds, attempts and counts that are not proved still feed the stop rule (C), which only hands a pull request to the owner.
- **Maker family** of a run: the family whose model it ran (part 7.1). The **install family** is the family of the program that launched it (`ledger.py` `--agent`, a matrix line's install).
- **Mechanical base sync.** A merge commit that review carry's own check (`review_carry.previous_head`; [review-carry.md](review-carry.md) part C, all four conditions) proves to be the merge Git computes of the pull request's previous head and a commit already in the base. Every other commit of a range, every other merge included, is a **content-bearing commit**: someone or something chose what it holds.

### 3.2 Evidence model

Three things in this spec accept less than the full procedure: a **narrowed round** (A's threshold and B's scope), a review counted as **independent** of the authors (part 7), and a **local design approval** that releases work before a pull request exists (8.4). All three rest on the four records below. This part alone says what they are and what their absence means; every other part names a record by its letter and says how a script produces and reads it. Where another part seems to ask for less, this part governs.

**What a record must be.**

- **Bound.** It names exact objects by id: full commit ids, a tree id, a comment id, a dispatch id, a SHA-256 digest. A record names every other record it relies on.
- **Complete.** It covers every object in its scope: every content-bearing commit of the range, the whole tree, the effective marker. A record of part of the scope proves nothing about the rest.
- **Observed.** Where a plugin script can observe the fact itself (a posted comment, the pull request's head, a tree id, a digest, a Git comparison), the script records what it observed. An option value stands only for what no script can observe, which is the model a session ran; the local ledger records that as today ([routing-resolver.md](routing-resolver.md) decisions 7 to 9).
- **Never evidence:** a SHA or URL passed as an option where a script could have observed it, a commit trailer, what a comment or report says about itself, and anything inferred from history (membership in a commit list, the number of parents, order).

**The four records.**

| | Record | Proves | Made of, all bound together | Produced in |
| --- | --- | --- | --- | --- |
| **M** | Maker evidence | which maker families wrote a range | for the reviewed head and **every content-bearing commit** of the range, at least one ledger binding of that exact commit with a full model id of a known maker, and no binding of it with an unknown maker left uncorrected; only a mechanical base sync that is not the reviewed head needs none | 7.1 |
| **R** | Review receipt | that the effective review of a kind was posted on this pull request while a given commit was its head | the receipt `post_review.py` wrote for the exact comment it created (repository, pull request, comment id, kind, verdict, count, the head it observed before and after posting), the accepted review dispatch whose posting record names that comment, and that dispatch's `--head`, the three agreeing on repository, comment and head | 6.1 |
| **D** | Proved delta | that the pull request's change since the baseline is exactly one comparison's output, and that nothing the base brought can interact with it | the baseline head and the new head with the same single merge base against the fetched base tip, and one tree comparison of the two heads | 5.2 |
| **S** | Design record | that one exact packet was reviewed and approved locally | the tree id of the reviewed snapshot, the SHA-256 of the brief and of the report, the verdict and count, all stored by `ledger.py` on the accepted dispatch that produced the report; rechecked against the working tree at release | 8.4 |

**What each trust needs.**

| Trust | Needs |
| --- | --- |
| A review counted as independent | M over the reviewed range, and the reviewer's own dispatch recording a full model id of a known maker that is none of M's families (or the higher-model exception, never for `design`) |
| A narrowed round | R for the effective marker of the kind at the baseline head (3.1), D between that head and the new one, and, wherever the merge decision needs independence, that marker counted as independent |
| A local design approval | S for the latest attempt, and M over the snapshot's range with the reviewer outside it |

**One default.** When any piece is missing, ambiguous, unbound, unreadable or in disagreement with another, the trust is not given, and the full procedure runs:

- the round is a full round-1 review, with round 1's scope and round 1's threshold, whatever its number;
- the review is not counted as independent;
- the design approval is not counted, and a new design review runs.

There is no partial credit: no fallback to an older marker, an older round or a weaker record, and no use of the part of a record that did check out. The default never refuses to route and is never an error of its own; it costs a fuller review. The stop rule (C) is the one reader of unproved counts, because it can only hand a pull request to the owner.

## 4. A: blocking threshold

### 4.1 Rule

- **Round 1** of a kind, and every later round that is not a narrowed round (3.2): unchanged. A finding blocks when it breaks an acceptance criterion, a constitution principle or a scoped rule, or is a regression; security CRITICAL, HIGH and NEEDS-VALIDATION always block (the blocking rule of [convergence.md](../../skills/review-gate/references/convergence.md)).
- **Round 2 on, as a narrowed round** (3.2): a finding blocks only when it would block under the round-1 test **and** its severity is Critical or High. Reading A as narrowing the round-1 test, not replacing it, is deliberate: a High finding that breaks no criterion, rule or behavior is Deferrable in round 1, and blocking it in round 2 would raise the bar exactly where the decision lowers it.
- This applies to earlier findings too. An earlier blocking finding rated Medium that a later round rules not fixed becomes a non-blocking note.
- Medium and Low findings, and every pre-existing issue (B), are listed under `### Deferrable`, the heading reviewers already use for non-blocking findings. A review whose only findings are there uses `verdict=APPROVE`.
- Severity stays the reviewer's call, on the scale reviewers already use (Critical, High, Medium, Low); this spec does not redefine it. Every finding in a report names one of the four.
- Security NEEDS-VALIDATION keeps blocking in every round (Q4, settled in part 15). It is not a severity, and a missing validation cannot establish that a lower severity is safe, so this rule takes precedence over the Deferrable rule above and over the general Deferrable rule of [convergence.md](../../skills/review-gate/references/convergence.md).

### 4.2 Enforcer

Agent judgment for which findings block (advisory): no script can rate severity. The brief carries the rule: every review brief's `## Proportion` states the round and the threshold that applies to it (part 5.4). `post_review.py` checks only that the marker is consistent (4.3).

### 4.3 Marker grammar

The first line keeps today's grammar exactly, so every reader already installed, and the hosted gate on the default branch, still parses a new `REWORK` and lets it block. The count goes on a line of its own, the third, after the `Reviewer:` line, allowed only under a `REWORK` marker:

```text
<!-- fnl-review kind=code head=0123456789abcdef0123456789abcdef01234567 verdict=REWORK -->
Reviewer: codex model=gpt-6.2-sol
<!-- fnl-review-blocking 2 -->
```

- The count: the number of blocking findings in the report, carried-forward blockers included (5.4), 1 to 99, no leading zero.
- `post_review.py` refuses a new `REWORK` comment without the count line and an `APPROVE` comment with one. `kind=` also takes `design` (part 8).
- `review_pr.MARKER` (the three copies the shared-copies test keeps equal) is unchanged apart from `design`; a new function in `review_pr.py` reads the count line of an eligible comment. A `REWORK` without it, posted before this change or by an older writer after it, still counts as a verdict, with an unknown count (part 6.2). The comment is unedited, so the count is as fixed as the verdict.
- An old reader does not see `kind=design` and ignores such a marker. That is safe, because an old reader does not require `design` either: the design requirement holds only where a reader of this change decides (the hosted gate once merged, and local plugins once updated); `upgrades.json` says so.
- An `APPROVE` marker is unchanged, so a pull request that converges in round 1 posts the same markers as today (part 13).

## 5. B: verification pass

### 5.1 Scope

A review of round 2 or later that is a narrowed round (3.2: records R and D, and independence where the merge decision needs it) covers the three items below. Any other round is reviewed whole, with round 1's scope and threshold (3.2, the one default).

1. **Earlier findings.** Every finding of the baseline round of that kind, each ruled `fixed`, `not fixed` or `partly fixed`, with file:line evidence at the new head. A finding ruled `not fixed` or `partly fixed` is carried forward to every later round until it is ruled `fixed`, under its original id, with its current severity and its blocking disposition under 4.1; findings ruled `fixed` are not repeated.
2. **The delta.** The pull request's change since the baseline head (5.2), read in full context like round 1 ring 1.
3. **Named consumers.** A defect outside the delta is reported only when the delta breaks it, and the report names both the consumer (file:line) and the changed line that breaks it.

Everything else, including a defect that was already there at the baseline head, is a pre-existing issue and goes under `### Deferrable`. The impact-set ring of round 1 ([reviewers.md](../../skills/review-gate/references/reviewers.md) "Impact set") applies to a later round only through item 3.

### 5.2 The delta (record D)

This part says how record D of 3.2 is produced. The delta is the difference between the baseline head `H0` and the new head `H1`, and it is proved only when the pull request took in nothing from the base between the two.

- **Same base.** `B0 = git merge-base --all H0 <base tip>` and `B1 = git merge-base --all H1 <base tip>`, both against the same fetched base tip. Record D needs each to be exactly one commit and `B0 = B1`: the new head holds no base commit that the baseline head did not hold.
- **Comparison.** With the same base, the pull request's own change at each head is that head against `B0`, so the change between the rounds is `git diff --find-renames --function-context H0 H1`: its paths with their status (added, modified, deleted, renamed) and its hunks, removed lines included, each with the whole enclosing function, so the reviewer can trace the consumers of a removed or changed name. This one comparison is the authority; the packet and the brief carry its output, never a commit range. It compares trees, so an amend, a squash, a force push or a rebase onto the same base commit needs no ancestry between `H0` and `H1`, and a merge of another branch, or a base commit picked by hand, shows up in it as the pull request's content.
- **Why any base movement refuses.** When `B1` differs from `B0` (a base merge, a rebase onto a newer base), the base brought changes that the baseline review never read against this pull request, and no check short of a review can show them harmless. Two cases show it: base and pull request change different hunks of one file and merge cleanly; or the base tightens a helper's precondition in one file while the pull request's unchanged call, in another file or another folder, still assumes the old one. In both, a replayed comparison is empty and no changed line names the broken consumer. A rule by file, folder or package would catch the first and miss the second, because the plugin cannot compute what a changed line depends on in every language. So the rule has no classes and no exceptions, the root `CHANGELOG.md` included: base movement between the two heads means no record D (`base-moved`).
- **What that costs, and how to avoid it.** A pull request that merges the base between two rounds gets a whole review for that round. A coordinator that wants verification passes syncs the base only when it must, and otherwise after the approval, where [review carry](review-carry.md) keeps the review over a mechanical base sync with its own, separate proof.
- **Isolated Git.** Every Git step of this part runs in review carry's isolated Git environment (`review_carry.py`: no system or global configuration, no attributes, no replace objects, no lazy fetch, `LC_ALL=C`), so a local diff driver, text conversion or rename limit cannot change the delta.
- **No record D.** When `H0`, `B0` or `B1` is missing after one fetch of `H0` by SHA (`missing-object`), when either head has more than one merge base or the two differ (`base-moved`), or when any step fails (`error`), the default of 3.2 applies: the round is reviewed whole, with round 1's scope and threshold.

### 5.3 Packet

`review_route.build_packet` gains two optional arguments, `since` (the proved baseline head, 6.1) and `earlier` (the comment ids of the baseline's effective marker, of the reports that carry its open findings and of any earlier attempt at the new head itself). With `since` it returns, beside today's fields:

| Field | Content |
| --- | --- |
| `round` | the round number of the review about to run (computed by the coordinator from 6.1's reader, never by the reviewer) |
| `since`, `shared_base` | `H0` and the one merge base `B0 = B1` (5.2), full SHAs, beside today's head |
| `delta` | `proved` or `none` with a reason (`missing-object`, `base-moved`, `error`); with `none` the fields below are absent and the round is reviewed whole |
| `delta_files` | each path of the comparison of 5.2 with its status |
| `delta_stat` | per-file additions and removals of the same comparison |
| `earlier` | the earlier marker comment ids, each with its URL |

The script reads Git objects only, as today; it does not read comment bodies. The brief carries the comparison's hunks under `## Delta` and the earlier findings themselves, copied from those comments, under `## Earlier findings`; a report numbers its findings `F1`, `F2`, ... so that a later round can cite `<comment id>#F2`, and a carried finding keeps the id it was first given. A legacy report without ids gets them in the brief, `<comment id>#L1`, `#L2`, ... in the order its findings appear, and later rounds cite those. The earlier report is data for the reviewer, like the diff. A whole review that follows an earlier review of the kind (no record R, or no record D) still gets `## Earlier findings`, copied from the effective marker's report at the baseline head, so that review's open findings are ruled and none is dropped; they are judged at round 1's threshold, and the packet has no `since`.

### 5.4 Brief and report

- **Brief.** A review brief carries `Round: <n>` in `## Task`. For a narrowed round (3.2) it also carries `Reviewed head:` (`H0`), `Shared base:` (`B0`), `## Delta` and `## Earlier findings`, and its `## Proportion` states the round-2 threshold; for any other round it carries `Scope: whole (<reason>)` and round 1's threshold, with `## Earlier findings` when an earlier review of the kind exists (5.3). `brief_check.py` reports `rule_8_verification` when `Round:` is 2 or more and neither set is complete; a review brief with no `Round:` line gets `warning rule_8_round` and is read as round 1 (a refusal would break briefs that pass today; part 15, last paragraph).
- **Report.** Whenever the brief carries `## Earlier findings`: `### Earlier findings` (one line per finding: id, ruling, evidence, current severity, blocking or not; the blocking ones count toward the marker's count), `### New findings` (in a narrowed round only items 2 and 3 of 5.1), `### Deferrable`, then the coverage line as today, stated over the delta or, for a whole review, over the whole change.
- Enforcers: `brief_check.py` for the brief's lines; agent judgment for the reviewer's scope (advisory).

## 6. C: stop rule

### 6.1 Reading the counts

Counts are read from the markers on the pull request (4.3), not from the ledger:

- The pull request is the shared record that `review_route.py --pr`, `merge_check.py` and the hosted `merge-check` status already read, on any machine. The ledger is local to the machine that dispatched; a review posted from another machine, or relayed, has no local record of its findings.
- A marker is checked for eligibility (unedited, writer) exactly as for its verdict, so a count cannot come from a comment that would not count as a verdict.
- The ledger gains no field for counts. Its posting record gains the fields of record R below, copied from the wrapper's receipt.

One reader serves both scripts: `review_pr.review_rounds(comments, can_write)` returns, per kind (with docs read as 3.1 says), the ordered attempts and rounds with head, verdict and blocking count (an integer or unknown). It lives in `review_pr.py`, so all three copies carry it. Its output is stop telemetry: it decides when to hand a pull request to the owner, never that a review may read less.

**Proved baseline (record R).** The bar (A) and the scope (B) are lowered only for a narrowed round (3.2), which `review_route.py` decides when it builds the packet. This part says how record R is produced and read; 3.2 says what it must hold.

- **The receipt.** After `post_review.py` has posted, it identifies the comment it created by the id in the URL the posting call returned, reads the pull request again, and requires that the comment of that id carries the identical body and that the head is the one it read before posting and the one the marker names (it already refuses to post when the head differs from the marker's). Only then it writes one receipt in the data root's private `state/review-posting` folder, named by the comment id: a digest of the repository's `owner/name`, the pull request number, the comment id, the kind, the verdict, the blocking count, the observed head, the SHA-256 of the body and the time. It holds no text of the review. A post it cannot read back that way leaves no receipt, and the post itself stands.
- **The dispatch.** `ledger.py finish --review-url <url>` takes no head from the coordinator. For each URL it opens the receipt of that comment id itself and copies the receipt's fields into the posting record only when the receipt's repository and pull request are the URL's and its head equals the dispatch's `--head`. Otherwise the posting record is written as today, without them: it still ties the marker to the dispatch for the independence check, and it is not record R.
- **The marker.** Record R is asked of one marker only: the effective marker of the kind at the baseline head (3.1), which `review_route.py` selects before it looks at any record, as `merge_check.py` selects a verdict before it checks independence. It holds when the posting record of an accepted review dispatch at that head carries the receipt's fields, and the receipt's comment id, kind and verdict are that marker's and its head is that head.
- **No fallback.** When the effective marker has no record R (a review posted from another machine, by hand, through an older wrapper, or before this change), there is no baseline, whoever wrote the marker. An older marker at the same head, or an earlier round, is never taken in its place, even when its own record is complete: a later `REWORK` without a record would otherwise be skipped, its findings with it, and the threshold lowered over it.
- **Independence.** Wherever the merge decision needs independence, the baseline's marker must also count as independent, by the same check `merge_check.py --independent` applies (3.2; for `design`, 8.5).

With no proved baseline the packet has no `since`, and the round is reviewed whole, with round 1's scope and threshold, whatever its round number; its brief still carries the earlier findings (5.3).

### 6.2 When it fires

For each kind requested, with at least two attempts, let *p* and *q* be the counts of its last two attempts, at the same head or not. The stop rule fires when the last attempt is `REWORK` and *q* is unknown, *p* is unknown, or *q* ≥ *p*. A last attempt of `APPROVE` (*q* = 0) never fires it.

- Same-head attempts: a second review at the same head, after the coordinator disputed findings, is an attempt like any other, so a repeated `REWORK` whose count does not fall stops. Apart from the counts, after a third attempt of a kind at one head whose latest attempt is `REWORK`, the rule fires whatever the count (`stop: <kind> head <sha> attempt 3 checkpoint=<kind>:<comment id>`), and again after each later `REWORK` attempt at that head; a latest `APPROVE` never fires it, since the ceiling (6.4) counts heads and cannot see them.
- Unknown stops: a count the scripts cannot read is not evidence that the loop converges. A `REWORK` posted before this change, or by an older writer after it, meets it.
- The rule compares counts, not findings: three findings fixed and three new ones in the delta do not fall, and that is the case the decision sends to the owner.
- An attempt after an `APPROVE` (*p* = 0) with any blocking finding fires it. That follows the decision as written; Q2 asks whether it should.

### 6.3 What happens

- `review_route.py <args> --pr <n> --repo <owner/name>` prints `stop: <kind> attempt <m-1> <p> blocking, attempt <m> <q> blocking checkpoint=<kind>:<comment id>` (with `unknown` for a missing count; the comment id is the last attempt's marker), routes nothing and exits 1, as at the round cap. `--owner-scope delta|bar --checkpoint <kind>:<comment id>` continues, with the same meaning and the same requirement that the owner's decision, naming that checkpoint, is recorded first (the owner's own words, or an afk "Decide" record). `delta` now means "continue with verification passes"; `bar` means the owner changed what blocks, in the record.
- The ceiling (6.4) counts `REWORK` heads across kinds, so a requested kind can be stopped by it without a `REWORK` of its own. A ceiling stop's checkpoint is therefore the pull request's latest counted `REWORK` marker, of whatever kind, `<that marker's kind>:<comment id>`; one exists whenever the ceiling is reached. When several kinds stop in one call, the router prints one `stop:` line per kind, and a continuation names each checkpoint it covers (`--checkpoint` repeated); a kind whose checkpoint it does not name stays stopped.
- A continuation covers only the stop at its checkpoint. With any other checkpoint, or none, the router still exits 1. A second stall after a continuation (the next attempt's count does not fall below the checkpoint's) fires again with a new checkpoint and needs a new decision.
- `merge_check.py` prints `stop due: <kind> attempt <m-1> <p>, attempt <m> <q>` beside a blocked merge, from the same reader. Like `checkpoint due`, it does not change the answer: a `REWORK` already blocks.
- `review_route.py --pr <n> --repo <owner/name> --rounds [--kind <kinds>]` prints one line per kind, `round <kind> next=<n> last=<40 hex|none> blocking=<n|unknown|none> baseline=<40 hex|none>`, routes nothing and exits 0 (2 when the comments cannot be read). `last` is the last reviewed head (telemetry); `baseline` is the proved baseline of 6.1. The coordinator takes the packet's `round` and `since` from it, `since` only from `baseline`.
- Under a live away lease the hand-off goes through afk "Decide" ([rework.md](../../skills/review-gate/references/rework.md)), unchanged.

### 6.4 The round cap and "checkpoint due"

Narrowed, not removed and not kept as is:

- **Not kept as is.** With `Rework limit` at its default of 2, the cap fires after the second `REWORK` head, which is the first moment the stop rule can fire. Every pull request that reaches a second `REWORK` would go to the owner, whether its count fell or not, and decision C would never let a converging loop continue.
- **Not removed.** A falling count still allows a long loop: each round's delta can bring new findings, and a count that falls by one per round from nine runs nine rounds. The cap bounds that, and a user who recorded a limit keeps a meaning for it.
- **Narrowed.** The stop rule is the primary stop; `Rework limit` stays as the ceiling on `REWORK` rounds, counted as today (distinct heads with a counted `REWORK` marker, across kinds). Its default rises from 2 to 4, the highest value `review_limits.py` accepts today; the accepted range stays 2 to 4. A recorded value is kept. Q6 offers the alternatives. Attempts at one head, which the ceiling does not count, are bounded by 6.2's third-attempt stop.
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
| `app`, `default`, empty, or any other id (a gateway id, a ZCode model) | **unknown** |

- **A known maker** is a full model id with one of the three prefixes, recorded by the dispatch or binding itself (`ledger.py start --model`, `bind-head --model`, or the implementation dispatch's model). The install never stands in for it: this spec records no transport that is guaranteed to run only its own maker's models, and adding one needs an owner decision that names the install and why it cannot reach another maker.
- **Unknown fails closed** (Q5, settled as (c) in part 15), by the default of 3.2. A review whose dispatch records an unknown maker is never an independent review and has no model rank. The plain merge check, which does not ask for independence, still counts such a review's verdict, except for `design` (8.5).
- **Record M: every content-bearing commit.** This is how record M of 3.2 is produced and read. Today only the reviewed head must be bound, and a merge needs nothing, so work can enter a range without a maker. Two cases: an unbound first commit that a Claude model wrote through Antigravity and signed `Antigravity`, followed by a bound Gemini commit; and a merge whose conflict a Claude model resolved by hand, followed by a bound Gemini commit. Both leave `antigravity` as the only author family, and a Claude review would count. So, wherever independence is required, every content-bearing commit of the reviewed range (3.1) is bound: an implementation dispatch whose finish `--head` is that commit and that recorded a known maker, or a `bind-head --model` run in a checkout of that commit. Merges are not exempt by their parent count. The only commit that needs no binding is a mechanical base sync that is not the reviewed head (the head is always bound, as today, so whoever made the last merge is an author), and `review_route.author_evidence` proves that with review carry's own function, in its isolated Git environment; a merge it cannot prove (another branch, an edited merge, a conflict outside the changelog, an unreadable object, an error) is content-bearing. A coordinator whose run made several commits binds each (a later `bind-head` at each older commit, from a detached checkout of it, is enough).
- **Corrections name what they correct.** A binding with an unknown maker stays in force until a correction of that one record: `ledger.py bind-head --model <full id>` with its new option `--corrects <record>`, run at the same commit, where `<record>` is the dispatch id of an implementation dispatch or the `ts` of a `bind-head` line of that commit. `ledger.py` refuses a `<record>` that matches no binding of that commit, or more than one. Any other binding, however complete, corrects nothing: a known binding by one contributor never clears another contributor's unknown one, and a commit with one uncorrected unknown binding has no record M. A correction never removes a known binding, and every known binding of a commit in the range stays an author family.
- **Trailers per commit.** Every content-bearing commit carries at least one `Co-Authored-By` trailer, and each of its trailers is checked against that commit's own bindings (their maker or install families), never against another commit's. A mechanical base sync that is not bound needs none, and one it carries names an author family of the range, as today. Trailers stay corroboration: they never add a family and never stand in for a binding.
- **Routing.** A run that will record its full model id (a pinned model, or a host that reports the model it ran) may be routed to a review. A transport that cannot report it, such as Antigravity's desktop transport, which records `--model app` because the app picks the model, is not offered for a review; its line is routed through its headless form when the line pins a model, else skipped.
- `MODEL_RANKS` and `higher_model` are keyed by family already and now receive the maker family, so a Claude Fable run through Antigravity is a higher model over a Claude Opus author under the same conditions as a Fable run through Claude Code.

### 7.2 Effects

| Where | Today | After |
| --- | --- | --- |
| Ledger | `agent` and `model` per dispatch and binding | no field for the family, which is derived when read; a correcting `bind-head` line also names the record it corrects (7.1) |
| `review_route.bindings`, `bound_heads`, `author_evidence` | family from the binding's `agent`; only the head must be bound; a merge is told by its parent count | maker family of the binding's agent and model; the author families are maker families; record M (3.2): the head and every content-bearing commit in the range bound with a known maker, a mechanical base sync told by review carry's check |
| Commit trailers | each `Co-Authored-By` must name a family bound anywhere in the range; a merge needs none | a content-bearing commit's, merges included, must name the maker family **or** the install family of a binding of that same commit (an Antigravity-run Claude session may sign `Antigravity`), and it carries at least one; a mechanical base sync's, an author family of the range; trailers still never add an author family on their own |
| `review_route.posted_reviews`, `posted_reviewers` | keyed by `(comment id, install family)` | keyed by `(comment id, maker family)` |
| Marker second line | `Reviewer: <family>` names the install family | names the maker family; when it differs from the dispatch's install family, the line must also carry `model=<full id>`, equal to the dispatch's model, or `merge_check.py --independent` does not count it. An optional ` via=<install family>` is for people and is never read as evidence |
| `merge_check.py --independent` | `tied` looks up the install family | looks up the maker family; independence compares maker families |
| Same-family fallback | `fallback_line(family)`; other present families shown out by live readings | the fallback line names the maker family; another maker family counts as out only when every install that would run a model of that maker for the review is out (a Claude install's `week-all`, an Antigravity line's `claude-gpt` pool when it would run a Claude model). Readings stay per install family (`quota_probe.py read --family <install family>`): the coordinator reads, and `merge_check.py --fallback-family` checks, every install family with a line that could run that maker's models, at every level and on the code route too for a docs or UI review, as [routing-resolver.md](routing-resolver.md) decision 12 requires |
| `run_choice.runs` | each run has `family` (the install's) | each run keeps `family` (install: quota pool, transport, form, reachability) and gains `maker` |
| `review_route.route` | candidates, author drop and fallback by `family` | independence, author drop, the higher-model exception and the fallback family by `maker`; quota, reachability and form by install |
| Router output row | `family form reason`; an `assigned-higher-model` row appends `<install> <model> effort=<e>` | the first field is the maker family; a row whose run's install family differs from it appends `<install> <model> effort=<e>` the same way, and its form is the install's pinned-model form (`headless` for Antigravity, since the desktop transport takes no model) |
| `route_pick.py pick --author` | drops runs of the author's install family; `reviews_own_family` re-derives the rank family from the install (`route_pick.py` lines 56 to 63) | drops runs whose maker family is the author's, unless `reviews_own_family` keeps them; `reviews_own_family` receives the run's resolved maker family and ranks within it, never re-deriving it from the install |
| Ledger scorecard (`ledger.py summary --scorecard`) | groups by install family | unchanged: it measures installs |

The routing table's other users (advisor contrast, committee seats) are out of scope: decision D names review independence.

### 7.3 Enforcers

`merge_check.py --independent` (counting) and `review_route.py` (routing); dispatching the install, model and effort a row names stays advisory.

## 8. E: design review of specs and plans

### 8.1 When it runs

| Depth and level | Before `speckit-tasks` |
| --- | --- |
| MIN or NORMAL, and level 1 to 3 | Spec Kit's own commands |
| DEEP, or level 4 or 5 | `speckit-plan`, then one cross-family design review of the spec and plan; findings go back into the spec or plan through their owning phase; then `speckit-tasks` |

At every depth `speckit-analyze` is required after `speckit-tasks` and before implementation (decision F); the direct path has none.

- When the Spec Kit depth gate takes the direct path (no `speckit-tasks`), the design review still runs at DEEP or level 4 or 5, before implementation starts, and releases it as 8.4 says.
- Outside Spec Kit, the same review runs on a spec a pull request adds or changes, by the rule in 8.5.

**Why analyze follows tasks (decision F).** The `speckit-analyze` skill that Spec Kit 1.4.5 installs states it "MUST run only after `/speckit-tasks`" and aborts without `tasks.md` (its prerequisite script runs with `--require-tasks`), so "analyze before tasks" cannot run on that version. The owner chose option (a) of Q1 on 07/12/2026.

### 8.2 The review mode of `advisor`

A new reference, `skills/advisor/references/design-review.md`, beside `choose.md`; `SKILL.md` gains one pointer line, as for the choose mode.

- **Not a proposal.** At DEEP or level 4 or 5 the review is a gate step, like a code review: the coordinator dispatches it without the advisor's "propose and wait for the user's yes", which this mode narrows.
- **Packet.** `spec.md`, `plan.md` and the plan's other artifacts that exist (research, data model, contracts), the constitution, the acceptance criteria, the router's depth, trigger and level, and the consumers the coordinator already knows. Outside Spec Kit: the spec file and the files it names.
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
- **Can post.** When a pull request exists, only a run that can post its own comment is a candidate, since a design review cannot be relayed (8.5); a run that can review but not post is skipped for `design`, not routed and relayed.
- No higher-model exception and no same-family fallback: the decision says cross-family (Q7). When no other family can run it, the router exits 2 and names `design` on stderr; with other kinds in the same call it prints nothing, as for any call it cannot route whole, so the coordinator routes the other kinds alone and takes the design review to the owner.
- **Model and effort** are the ones the row prints. The rule text never names a model or an effort.
- **Ledger.** `ledger.py start --kind review --pick-kind plan --agent <agent> --model <model> --effort <effort> ...`; `finish --outcome accepted --head <commit holding the reviewed spec and plan>`, with `--review-url` for each posted comment when a pull request exists, or with the options of 8.4 before one exists. `--pick-kind plan` already exists; the only new ledger fields are those of records R (6.1) and S (8.4).

### 8.4 Spec Kit adapter and the local design record (record S)

Before a pull request exists the design review has no marker, so its approval rests on record S of 3.2, and this part says how that record is produced and read. Nothing reads Spec Kit's phase state, and running the commands below is agent judgment (advisory); what an approval counts for is decided by `ledger.py`, never by the coordinator's reading of a report.

- **Snapshot.** Before each attempt the coordinator commits everything the review will read and leaves the working tree clean: nothing modified, staged, or untracked and not ignored. `S` is that commit and `S^{tree}` its tree id. The tree is the whole tree, so the spec, the plan, every companion artifact (research, data model, contracts), a tracked constitution and the code the design refers to are all inside it.
- **Brief.** Every input that is not a tracked file of `S` is written into the brief, so that the brief's digest binds it: the router's depth, trigger and level, the consumers the coordinator knows, the owner's earlier answers, a constitution kept outside the repository. The reviewer reads the tree of `S` and the brief, nothing else.
- **Files.** Each attempt keeps three files in the main checkout's git-ignored `.finolabs/design/<dispatch id>/`: `brief.md`, `report.md` and, after a stop, `decision.md`. The report opens with the lines a pull request marker would carry: `<!-- fnl-review kind=design head=<S> verdict=APPROVE|REWORK -->`, `Reviewer: <maker family> model=<full id>`, the count line of 4.3 under a `REWORK`, then `Dispatch: <id>`.
- **Record.** `ledger.py finish <id> --outcome accepted --head <S>` with its two new options, `--design-report <report>` and `--design-brief <brief>`, writes record S. `ledger.py` reads `S^{tree}` from the checkout itself, computes the SHA-256 of both files, and takes the verdict and the count from the report's opening lines. It refuses unless the dispatch is `--kind review --pick-kind plan` with a known maker, the report's head is `S`, its `Dispatch:` is this id and its model is the dispatch's, and the checkout's `HEAD` is `S` with a clean working tree, so an edit made while the review ran leaves no record. It stores the tree id, the two digests, the verdict and the count on the finish line: no path and no text. An attempt finished without these options has no record S.
- **Attempts of one design.** The attempts of a design are the dispatches with a record S that share the ledger's project and task label; the coordinator keeps one label for a design through all its attempts. They are ordered by dispatch start, and a round is a distinct tree id. Nothing here follows Git ancestry or reads a report for its state, so an amended or rebased branch, or a lost report, loses no attempt, count or stop.
- **State.** A new `ledger.py` command, `design-state --project <name> --task <label> --base <base ref>`, is the one reader, and prints one line:
  - `design: approved dispatch=<id> tree=<tree id>` only when all of these hold: the latest attempt's record S says `APPROVE`; the checkout's `HEAD^{tree}` is the recorded tree and the working tree is clean, as `git status --porcelain` reports it; `report.md` and `brief.md` of that dispatch exist with the recorded digests; record M holds over `<base ref>..HEAD` and the reviewer's maker family is none of its families; and no stop is open.
  - `design: stop checkpoint=design:<dispatch id>` when 6.2 fires over the records' counts and that dispatch's `decision.md` does not exist.
  - `design: review (<reason>)` in every other case, with the first reason that applies: `none`, `rework`, `dirty`, `tree-changed`, `report-missing`, `report-changed`, `brief-changed`, `makers`, `error`.
- **Release.** The gate before `speckit-tasks`, or before implementation on the direct path, is released only when `design-state`, run immediately before, prints `approved`, the brief's inputs from outside the tree still hold (the router's current depth, trigger and level are the brief's, and no consumer or owner answer it lists has changed), and the report's owner questions are answered. Any other line, or a changed input, means a new design review at a new snapshot (3.2, the one default). That covers a plan edit not yet committed (`dirty`), a commit after `S` that changes any tracked file, a companion artifact or the constitution included (`tree-changed`), and a report edited after the fact (`report-changed`). Committing a fix does not restore the approval: the tree is then another tree.
- **Later rounds.** A second or later round is narrowed only under 3.2's rule, with record S standing where record R stands on a pull request: the baseline is the latest attempt at another tree, its record S complete and its report present with the recorded digest; record D is computed between that attempt's `S` and the new one (5.2); and record M holds. Otherwise the round is a whole review, and its brief still carries the earlier findings when the earlier report can be read. A, B and C then apply, with counts taken from the records.
- **Stall.** At `design: stop` the coordinator stops before `speckit-tasks` and takes the checkpoint to the owner (or afk "Decide"). The owner's decision goes into that dispatch's `decision.md`: the owner's own words, or the afk "Decide" record, naming the checkpoint and `delta` or `bar`. That file is where a later coordinator finds it, and it is as advisory as `--owner-scope` is on a pull request. The next attempt's brief and report add `Continues: design:<dispatch id>`. A stop whose `decision.md` is missing stays a stop.
- **Resume.** A new coordinator runs `design-state` with the design's label and acts on its line; it rebuilds nothing by hand.
- **Pull request.** The local pass never counts as `kind=design`: 8.5 needs a marker posted directly on the pull request, with its posting record. When a pull request needs `design` under 8.5, its design review is a fresh direct review, round 1 of the kind on that pull request; the local reports go into its brief as context, never as its baseline (record R exists only for a posted marker). When 8.5 does not require `design`, the local pass is the only design review.

### 8.5 Pull requests: `kind=design`

Where specs reach the default branch through pull requests, `merge_check.py` adds `design` to the floor when both hold:

1. a file is added, modified or renamed (to) a **spec path**: `docs/specs/*.md` except `docs/specs/index.md` and `docs/specs/release-*.md` (the index and release records are bookkeeping, not designs), or a Spec Kit feature's `specs/*/spec.md` or `specs/*/plan.md`; and
2. the pull request body has one valid router marker with `depth=DEEP`, and the repository adopted the gate (the same condition under which `add=` counts today).

Otherwise the floor is unchanged: a spec pull request at MIN or NORMAL keeps its single docs review. The router marker's `add=` also accepts `design`, so an agent can add the review at any depth, never remove it.

- **Kinds line.** `kinds: docs design (DEEP spec: docs/specs/x.md)`; `KIND_ORDER` becomes code, security, docs, ui, design.
- **Docs stays.** A docs-only spec pull request at DEEP needs `kind=docs` and `kind=design`: the docs review checks accuracy, links and generic content, the design review the checklist. A design marker never stands in for another kind, and no other kind stands in for it.
- **Marker.** `<!-- fnl-review kind=design head=<sha> verdict=APPROVE|REWORK -->`, second line `Reviewer: <maker family> model=<full id>`, and under a `REWORK` the count line of 4.3; the model is required for this kind.
- **Independence, on every final local decision.** Whenever `merge_check.py` decides a merge that needs `design` (plain, as the owner-go and manual merge paths run it, `--independent` and `--auto-merge`), a design marker counts only when its maker family is known and none of the author families that record M proves (3.2; no record M, no design approval) and the local ledger holds its posting record at the head, with the same model. Without that record on the deciding machine the design kind is not met, even when the verdict is `APPROVE`. The higher-model exception never covers `design`, `--fallback-family` never covers it, and under an away lease the lease's fallback does not cover it either.
- **Beside a fallback.** When another kind of the same pull request counts through the recorded same-family fallback, the design marker is not one of the fallback's counted kinds: it keeps its own `Reviewer:` line and its own independence check above, and the fallback's rule that every counted kind carries the fallback line is read over the other kinds only.
- **Incomplete inventory.** When the changed-file list cannot be read whole, the floor that plain and hosted mode fall back to (code and security) also gets `design` when the router marker says `depth=DEEP` or names `add=design`, since the missing files may be specs; `--auto-merge` stays unknown, as today. `--kinds`, local and hosted mode compute it the same way.
- **Carry.** A design review carries over base merges like any other kind ([review-carry.md](review-carry.md)).
- **Posting.** `post_review.py` accepts `kind=design` and refuses a relayed one, as for docs and UI (the relay receipt records code and security only).
- **Metrics.** `fnl_metrics.MERGE_KINDS` gains `design`, so the `merge_gate` event's kinds and the auto-merge record can name it. That is a new value in a closed field: `docs/specs/usage-metrics.md` and `PRIVACY.md` (where they list the kinds) change in the same pull request. The metrics hook records no review event for a design marker, as for docs and UI.

Enforcer: `merge_check.py` for the floor and the marker; agent judgment for the review's content (advisory).

## 9. Hosted check

The hosted `merge-check` status reads the router marker, the changed files and the comments, so it computes the `design` kind and the `stop due` line the same way. It has no ledger, so it proves neither independence nor maker families, as today ([merge-check.md](../../skills/review-gate/references/merge-check.md)): for `design` it is verdict-only, and the final local decision (8.5) proves independence. It runs the default branch's copy of `merge_check.py`, so it reads the new count line only from the merge of pull request 4 (part 14); until then a new `REWORK` still blocks there, because the first line is unchanged (4.3).

## 10. Rules this spec replaces or narrows

| Rule today | Where | Change |
| --- | --- | --- |
| What blocks: AC, scoped rule, regression; security CRITICAL, HIGH and NEEDS-VALIDATION always | [review-convergence.md](review-convergence.md) decision 1; [SKILL.md](../../skills/review-gate/SKILL.md) "Findings"; the blocking rule of [convergence.md](../../skills/review-gate/references/convergence.md) | **Narrowed** from round 2 on: also Critical or High, only with a proved baseline (part 4). NEEDS-VALIDATION keeps blocking in every round and overrides the Deferrable rule (Q4, settled) |
| "Delta-only re-review" | `convergence.md`; [review-convergence.md](review-convergence.md) part A | **Replaced** by the verification pass, given only with the evidence of 3.2 (part 5) |
| "reviewers review the new head (the change since the last review, plus the impact set it reaches)" | [SKILL.md](../../skills/review-gate/SKILL.md) "Pull requests", rule 2 | **Narrowed**: the impact set only through a named consumer (5.1) |
| "A re-review is a new one-shot run ... whose brief carries the earlier findings" | [reviewers.md](../../skills/review-gate/references/reviewers.md) "Engines per family"; [routing-and-posting.md](../../skills/review-gate/references/routing-and-posting.md) "Packet" | **Extended**: packet fields, `## Earlier findings`, numbered findings (5.3, 5.4) |
| Round cap: `Rework limit` default 2 stops routing | [review-convergence.md](review-convergence.md) decision 2 and B2; `rework.md`; `review_limits.SETTINGS` | **Narrowed** to a ceiling, default 4; the stop rule is the primary stop (6.4) |
| `checkpoint due: <count>/<limit>` | `merge_check.py`; `merge-check.md` | **Kept**; `stop due` added beside it |
| `--owner-scope delta\|bar` continues past a stop | `rework.md`; `review_route.py` | **Narrowed**: it needs `--checkpoint` and covers only the stop at that checkpoint (6.3) |
| Marker grammar: kinds `code`, `security`, `docs`, `ui`; verdicts `APPROVE`, `REWORK` | [review-kinds.md](review-kinds.md) "Markers"; `review_pr.MARKER`; [routing-and-posting.md](../../skills/review-gate/references/routing-and-posting.md) "Post" | **Widened**: `kind=design`; a count line under a `REWORK` marker, the first line unchanged (4.3) |
| Author families from the binding's agent; reviewer family from the dispatch's agent | [routing-resolver.md](routing-resolver.md) decisions 8 and 9; the Independence paragraph of [CLAUDE.md](../../CLAUDE.md) "Reviews"; `review_route.ledger_family` | **Replaced** by the maker family; an unknown maker fails closed (part 7) |
| "The reviewed head itself must be bound"; every commit "except a merge commit" carries a trailer | [routing-resolver.md](routing-resolver.md) decision 8; the Independence paragraph of [CLAUDE.md](../../CLAUDE.md) "Reviews"; `review_route.author_evidence` | **Widened** to record M: the head and every content-bearing commit are bound with a known maker and carry a trailer of their own binding; only a mechanical base sync below the head, proved by review carry's check, is exempt (3.2, 7.1) |
| A posting record: the comment number of a URL the coordinator passes | [routing-resolver.md](routing-resolver.md) decision 9; `ledger.py finish --review-url` | **Kept** for independence; **extended** with the wrapper's receipt, which alone makes a baseline (record R; 3.2, 6.1) |
| Higher-model exception: "a review of any kind by an author family counts" | [higher-model-reviews.md](higher-model-reviews.md); the Independence paragraph of [CLAUDE.md](../../CLAUDE.md) "Reviews" | **Narrowed**: never for `design`, and never for an unknown maker (7.1, 8.5) |
| "Every marker's second line names the reviewing family first" | [reviewers.md](../../skills/review-gate/references/reviewers.md) "Engines per family" | **Narrowed**: the maker family, with `model=` when the install differs |
| Fallback evidence: every other present family out | the same-family security fallback paragraph of [CLAUDE.md](../../CLAUDE.md) "Reviews"; [reviewers.md](../../skills/review-gate/references/reviewers.md) "Same family" | **Narrowed** to maker families, each out on every install that would run its models; "every counted kind carries the fallback line" is read over the kinds other than `design` (8.5) |
| Floor computed from the changed files only | [review-kinds.md](review-kinds.md) decision 1; [CLAUDE.md](../../CLAUDE.md) "Reviews" | **Widened**: `design` also depends on the router marker's depth (8.5) |
| Router row `family form reason` | [routing-and-posting.md](../../skills/review-gate/references/routing-and-posting.md) "Route", its output paragraph | **Extended**: maker family first, install and model appended when the install differs; `design` rows |
| Clarify, checklist and analyze "for real ambiguity or where ... required" | [speckit.md](../../skills/coding-router/references/workflows/speckit.md) "Steps" | **Narrowed**: analyze required, after `speckit-tasks` (decision F) |
| Direct path "runs no separate analyze or converge step" | [speckit.md](../../skills/coding-router/references/workflows/speckit.md) "Spec Kit depth gate" | **Narrowed**: at DEEP or level 4 or 5 the design review runs before the direct path |
| Advisor: "Propose an advisor and wait for the user's yes" | [advisor SKILL.md](../../skills/advisor/SKILL.md) "When to run" | **Narrowed**: not for the review mode at DEEP or level 4 or 5 (8.2) |
| `MERGE_KINDS = code, security, docs, ui` | `fnl_metrics.py`; `usage-metrics.md` | **Widened** with `design` |

## 11. Rule text and files

### 11.1 Text for the Reviews section of `CLAUDE.md` (for the owner's approval)

In the paragraph that opens "Pull requests follow `review-gate`", the sentence "`merge_check.py` computes a floor from the changed files, and the agent may add kinds through the router marker's `add=` suffix but never remove one." becomes:

> `merge_check.py` computes a floor from the changed files and, for the design kind, the router marker's depth, and the agent may add kinds through the router marker's `add=` suffix but never remove one.

After that paragraph, a new paragraph:

> Design reviews (owner decision, 07/12/2026; design in `docs/specs/review-rounds.md`): a pull request that adds or changes a spec file (`docs/specs/*.md` other than the index and release records, or a Spec Kit feature's `spec.md` or `plan.md`) and whose router marker says `depth=DEEP` also needs a `kind=design` review: one cross-family review of the design against a fixed checklist (feasibility, every consumer of what changes, crash-safe migration and rollback across mixed versions, parity for users who change nothing, questions only the owner can settle), run by `advisor` in its review mode on the model and effort the routing table gives plan reviews. It counts only from a known maker family that is none of the author families, with its posting record in the local ledger and the model it names, on every merge decision that needs it, the owner's go included; neither the higher-model exception nor a same-family fallback covers it, and the hosted status reports only its verdict. At other depths a spec pull request keeps its single docs review (enforcer: `merge_check.py`). In a Spec Kit repository the same review runs before `speckit-tasks` at depth DEEP or level 4 or 5, and its approval holds only for the exact tree, brief and report that `ledger.py` recorded with its dispatch: any later change, committed or not, means a new design review (advisory, agent judgment; the `design-state` command of `ledger.py` prints the answer).

After "Review carry", a new paragraph:

> Review rounds (owner decisions, 07/12/2026; design in `docs/specs/review-rounds.md`): a pull request's rounds are counted per review kind, one per head that received a counted marker of that kind. From round 2 on, a review is a verification pass over the pull request's change since the last reviewed head only when the gate holds all the evidence for it: the posting wrapper's own receipt for the effective review of that kind at that head, bound to that review's accepted dispatch and to the head the wrapper observed; no base commit taken in since that head; and, where independence is required, that review counted as independent. When any of it is missing, ambiguous or unbound, the review is whole, as in round 1 and at round 1's threshold, and no older review stands in. A verification pass rules each earlier finding fixed, not fixed or partly fixed with file and line evidence, and reports new defects only inside that change or where the change breaks a consumer it names; pre-existing issues are notes. In a verification pass, a finding blocks only when it is Critical or High and would block in round 1 (a security NEEDS-VALIDATION item still blocks, whatever the Deferrable rule says); Medium and Low findings are listed as notes (advisory, agent judgment; `post_review.py` requires a `REWORK` comment to carry its blocking count on a line of its own). When a kind's blocking count does not fall from one review to the next, at the same head or not, or a third review of a kind at one head is again a `REWORK`, the coordinator stops and takes the pull request to the owner, or under an away lease to afk "Decide"; the owner's continuation names that stop's checkpoint and covers it alone; `Rework limit` stays as the ceiling on `REWORK` rounds (enforcer: `review_route.py --pr`, reading the markers).

In "Independence", the sentence "The reviewed head itself must be bound that way; every commit in the range except a merge commit carries at least one `Co-Authored-By` trailer, and every co-author trailer, a merge commit's included, names a family inside that set." becomes:

> The reviewed head and every other commit in the range must be bound that way, each with a full model id, except a merge below the head that the check itself proves to be a mechanical base sync, by review carry's comparison; a merge it cannot prove is bound like any other commit, and an unrecorded or unknown model on one binding is cleared only by a correction that names that binding. Every commit that must be bound carries at least one `Co-Authored-By` trailer, and each of its trailers names the maker or install family of a binding of that same commit; a base sync's trailer names a family inside that set.

In the same paragraph, the sentence "With an author's model not recorded, only Claude Fable and Mythos count, unless one of them is known to have written part of the change" is removed, since an unrecorded model now fails closed; and "a review of any kind by an author family counts" becomes "a review of any kind but design by an author family counts". After the trailer sentence comes a new one:

> A family is the maker of the model that ran, whatever install launched it: a Claude model run inside Antigravity counts as `claude`, and a run whose recorded model names no known maker never counts as independent, as reviewer or as author; quota and transport stay per install (owner decision, 07/12/2026; enforcers: `merge_check.py --independent`, `review_route.py`).

In "Same-family security fallback", "every other present review family is shown out of quota by a live reading" becomes:

> every other present review family is shown out of quota by a live reading on every install that would run that family's models for the review

### 11.2 Files each part changes

| Part | Files |
| --- | --- |
| A, B, C | `skills/review-gate/SKILL.md` (pointer lines in its findings and pull request rules only; it is at its size limit); `references/convergence.md` (blocking by round, verification pass); `references/rework.md` (stop rule, ceiling, `--rounds`); `references/merge-check.md` (`stop due`); `references/routing-and-posting.md` (`--rounds`, packet fields, marker grammar); `references/reviewers.md` (packet, re-review); `review_pr.py` (`MARKER`, `review_rounds`); `post_review.py` (the count line); `merge_check.py` (`stop due`); `review_route.py` (stop rule over attempts, `--checkpoint`, `--rounds`, the proved baseline, `build_packet` `since`, the pinned comparison and `earlier`); `review_limits.py` (default 4); `ledger.py` (`finish --review-url` copies the wrapper's receipt into the posting record); `post_review.py` (writes the receipt of 6.1 for the comment it created); `brief_check.py` (`rule_8_verification`, `warning rule_8_round`); `skills/handoff/references/brief-template.md` (`Round:`, `Shared base:`, `## Delta`, `## Earlier findings`) |
| D | `review_route.py` (`maker_family`, bindings, record M over content-bearing commits, posted reviews, routing, output rows); `review_carry.py` (its base-merge check reused for record M, so a copy joins `review_route.py` in `scripts/` and `skills/delegate/scripts/` as a new shared-copies group); `ledger.py` (`bind-head --corrects`); `run_choice.py` (`maker`); `route_pick.py` (`--author` by maker; `reviews_own_family` takes the maker); `merge_check.py` (`tied`, `reviewer_family`, fallback evidence); `review-gate` `references/reviewers.md` and `routing-and-posting.md` (its combined code and security dispatch keeps the pinned install and model when the row's first field becomes a maker); `delegate` `references/agents/antigravity.md` (a Claude model run through Antigravity is reviewed and counted as Claude); `afk` `references/merge-gate.md` (maker families; the higher-model exception never covers `design`) |
| E | `ledger.py` (`finish --design-report --design-brief`, `design-state`); `merge_check.py` (spec paths, `design` floor, `KIND_ORDER`, marker); `review_pr.py` (`kind=design`); `post_review.py`; `review_route.py` (`--kind design`, `plan-row`); `fnl_metrics.py` (`MERGE_KINDS`); `scripts/metrics_hook.py` (ignores design markers); `skills/advisor/SKILL.md` (pointer) and `references/design-review.md` (new); `skills/coding-router/references/workflows/speckit.md` (its steps and depth gate); `skills/coding-router/references/pr-marker.md` (`add=design`); `review-gate` `references/merge-check.md` (the review kinds table, a design paragraph, the ordinary owner-go and manual merge steps, which now need the design posting record, and the hosted rollout of 9); [review-gate SKILL.md](../../skills/review-gate/SKILL.md) "Pull requests", its merge step (pointer only); `auto_merge.py` (`--kinds` help and error text accept `design`) |
| All | `CLAUDE.md` (11.1, after the owner's yes); `skills/help/references/skills/review-gate.md`, `advisor.md`, `coding-router.md`; `skills/help/references/map.md`; `README.md` where it lists review kinds; `skills/update/references/upgrades.json` (notes: the new default ceiling, the count line for reviewers' own scripts, `kind=design` and that only updated readers require it, and that `app` or `default` model records no longer count as independent); `docs/specs/usage-metrics.md` and `PRIVACY.md` (the `design` kind value only; nothing else stored changes); `CHANGELOG.md` |

`PRIVACY.md` changes for the new kind value and for what records R and S store, none of it text of a review, a path or a name: the receipt in the private `state/review-posting` folder (a digest of the repository's `owner/name`, the pull request number, the comment id, the kind, the verdict, the blocking count, the observed head, the body's SHA-256 and the time), the same fields on the ledger's posting record, and on a design dispatch's finish line a tree id, two SHA-256 digests, the verdict and the count. Maker families are derived when read.

Every script named here changes in each of its copies, which `tests/test_shared_copies.py` keeps equal: `review_route.py`, `run_choice.py`, `review_pr.py` and, from part D, `review_carry.py` in `scripts/`, `skills/delegate/scripts/` and `skills/review-gate/scripts/`; `post_review.py` and `brief_check.py` in `scripts/` and their skill folder; `review_limits.py` in `scripts/` and the `delegate`, `handoff`, `review-gate` and `setup` skill folders.

## 12. Tests by module

| Module | Covers |
| --- | --- |
| `tests/test_post_review.py` | `REWORK` without the count line refused; `APPROVE` with it refused; counts 0, 100 and a leading zero refused; the first line of a new `REWORK` still matches today's `MARKER`; `kind=design` accepted; a relayed `kind=design` refused; a successful post writes one receipt for the comment it created, with the head it observed and no review text; no receipt when the created comment cannot be read back with the same body or the head moved; a second comment with an identical body does not get the receipt |
| `tests/test_merge_check.py` | old `REWORK` markers still count; mixed versions at one head: an `APPROVE` then a new `REWORK` with its count line block under both today's `MARKER` (a fixture copy) and the new reader; `stop due` printed when the count does not fall, with an unknown count, and not when it falls or the last round approves; `checkpoint due` at the new default of 4 and at a recorded 2 |
| `tests/test_merge_check_kinds.py` | `design` added for a DEEP spec change; not for NORMAL or MIN; not for `docs/specs/index.md` or a release record alone; `specs/001-x/plan.md` counts; a removed spec does not; `add=design` at NORMAL; spec plus a script gives code, security and design; not adopted: no `design`; an incomplete inventory at DEEP gives code, security and design in plain, hosted and `--kinds` mode and unknown under `--auto-merge` |
| `tests/test_merge_check_independent.py` | maker family: an Antigravity dispatch with `claude-opus-5-5` reviewing a Claude-authored change does not count; with `gemini-*` it does; an unknown reviewer record (`app`, `default`, a gateway id) never counts; an unknown author binding in the range makes no review count until `bind-head --model` records it (tested apart from the reviewer case); an unbound first commit written by a Claude model through Antigravity and signed `Antigravity`, followed by a bound Gemini commit, makes a Claude review not count; an unbound intermediate merge with a hand-resolved conflict, followed by a bound commit of another maker, makes no review count, and binding it makes its maker an author family; a mechanical base sync needs no binding, and a merge of another branch, or an edited base merge, does; a commit with one known and one unknown binding stays unproved after a second known binding and is restored only by `bind-head --corrects` naming the unknown one, which keeps the known bindings; a trailer that names another commit's install family is refused; a content-bearing merge without a trailer is refused; a maker-family marker without `model=` does not count when the install differs; a Claude Fable run through Antigravity over an Opus author counts as a higher model; a design marker from an author family never counts, a higher model included; plain mode (no `--independent`) refuses a design `APPROVE` without its local posting record or from an author family |
| `tests/test_merge_check_fallback.py` | the fallback names the maker family; another maker family is not out while an Antigravity line that would run its model has quota; `--fallback-family` and a live lease never cover `kind=design`; a code and security fallback beside an independent design review passes, and the design marker needs no fallback line |
| `tests/test_ledger.py` | `finish --review-url` copies a matching receipt into the posting record; with no receipt, a receipt of another repository or pull request, or a receipt whose head differs from `--head`, the posting record is written as today, without the receipt's fields; an older record reads as no receipt; `bind-head --corrects` refused for a record of another commit, for no match and for two matches; `finish --design-report --design-brief` stores the tree id, both digests, the verdict and the count, and refuses a report of another dispatch, head or model, a `HEAD` that is not `S` and a dirty working tree; `design-state`: `approved` at the recorded tree; `review` after an uncommitted plan edit (`dirty`), after a commit that changes a contract artifact or the constitution and leaves the spec and plan alone (`tree-changed`), with a missing or edited report or brief, with an unbound commit in the range (`makers`) and after a `REWORK`; `stop` when the count does not fall, kept after the branch is rebased and after the report is deleted, and lifted only by that dispatch's `decision.md` |
| `tests/test_review_carry.py` | a carried head is not a round; a design review carries |
| `tests/test_review_pr.py` (new) | `review_rounds`: attempts and rounds per kind, docs read with code markers as `docs_verdict` reads them, a code round never read from a docs marker |
| `tests/test_review_route.py` | stop rule: counts 2 then 2, 2 then 3, unknown then 1, 0 then 1 exit 1 with the `stop:` line; 3 then 1 routes; two `REWORK` attempts at one head with 2 then 2 stop; a third attempt at one head stops; `--owner-scope delta --checkpoint` routes past that stop only, a stale or missing checkpoint does not, and a second stall after the continuation stops again; a ceiling-only stop names the last `REWORK` marker as its checkpoint; two kinds stopping in one call print two `stop:` lines and a continuation naming one leaves the other stopped; `--rounds` lines; baseline (record R): a marker at a SHA outside the pull request, a marker at an intermediate commit of the first push that was never the head, a posting record whose head and URL the coordinator supplied with no wrapper receipt, a receipt for another comment with the same body, or a marker that is not independent where independence is required, gives no `since` and a whole review; an older marker with a complete record under a later `REWORK` at the same head that has none gives no `since`, and the whole review's brief names that `REWORK`'s comment for `## Earlier findings`; delta (record D): `build_packet` after an amend, a squash and a rebase onto the same base commit (the delta is the tree difference), with a merge of another branch (in the delta), with a missing `H0` (`missing-object`), with a clean base merge between the two heads, both where base and pull request changed different hunks of one file and where the base changed a helper in one folder and the pull request's unchanged call sits in another (`base-moved`, whole review), with a rebase onto a newer base and with two merge bases (`base-moved`); a local Git configuration (a diff driver, a rename limit) does not change the delta; a ceiling reached through one kind's `REWORK` heads stops another requested kind that has no `REWORK`, with the latest `REWORK` marker of the pull request as its checkpoint; a third attempt at one head that approves does not stop; bindings and trailers by maker family (an `Antigravity` trailer on a binding that ran a Claude model is accepted, and the author family is `claude`); routing drops an Antigravity line that would run a Claude model when Claude wrote the change, and its row names the install and model with form `headless`; `--kind design` picks the first non-author plan-row run, needs `--level`, and exits 2 with no independent family |
| `tests/test_route_pick.py` | `--author claude` drops an Antigravity run of a Claude model and keeps its Gemini run; a cross-install higher-model pin (an Antigravity line pinning a Claude Fable over an Opus author) is kept by `reviews_own_family`; a same-rank pin is refused |
| `tests/test_brief_check.py` | `rule_8_verification` for a round-2 brief with neither a complete verification set (`Reviewed head:`, `Shared base:`, `## Delta`, `## Earlier findings`) nor `Scope: whole`; `warning rule_8_round` without `Round:`; a round-1 brief unchanged |
| `tests/test_metrics.py`, `tests/test_metrics_hook.py` | `design` accepted in `merge_gate` kinds; the hook records nothing for a design marker and still parses `REWORK` comments with a count line |
| `tests/test_shared_copies.py` | the copies of `review_pr.py`, `run_choice.py`, `review_route.py` and `post_review.py` stay equal (existing groups), and those of `review_carry.py` (new group) |
| `tests/test_advisor_choose.py` (pattern) | a new `tests/test_advisor_design_review.py`: the reference exists, names the five checklist items and the posting exception, and `SKILL.md` points to it |
| `tests/test_spec_status.py` | this spec's status line and index row |

Fixtures use synthetic repositories, comments and ledgers; no test calls GitHub or a model.

## 13. Parity

- **Converged in round 1.** A pull request whose required kinds all approve at the first reviewed head, that is not a DEEP spec change, and whose authors and reviewers ran models of their own install's family sees no change: the same kinds, markers (`APPROVE` carries no new field), verdict lines and exit codes, no `stop due` and no new line from the router.
- **Maker equals install.** Every Claude Code, Codex and Gemini-on-Antigravity run whose record names its full model id maps to the family it maps to today; routing rows and evidence differ only for runs of another maker's model.
- **Unknown models change.** A review or binding recorded with `app`, `default`, an empty model or an id of no known maker no longer counts toward independence, and Antigravity's desktop transport is no longer offered for a review (7.1). Recording the full model id (`--model <id>`, `bind-head --model`) restores it; `upgrades.json` says so.
- **Merges and bindings change.** A pull request with an edited merge, a merge of another branch or any commit no binding covers no longer passes `--independent` until each such commit is bound with a full model id (7.1); a mechanical base sync needs nothing, as today.
- **Base merges between rounds.** A round that follows a base merge or a rebase onto a newer base is a whole review (5.2), as every round is today.
- **Spec pull requests below DEEP** keep their single docs review.
- **Recorded `Rework limit`** values are kept; only the default changes.
- **In flight at upgrade.** A pull request with an old `REWORK` marker stops at its next `REWORK` attempt (unknown count, 6.2), once; the owner's `--owner-scope` with that checkpoint continues it.
- **Mixed versions.** A new `REWORK` keeps today's first line, so an older local reader and the hosted gate before pull request 4 still block on it (4.3).

## 14. Pull requests

| # | Content | Review kinds |
| --- | --- | --- |
| 1 | This spec | docs |
| 2 | `CLAUDE.md` text of 11.1, after the owner's yes | code, security |
| 3 | Part D, with its tests | code, security |
| 4 | Parts A, B, C: marker grammar, `post_review.py`, the stop rule, `--rounds`, the packet, `brief_check.py`, `review-gate` and `handoff` text, help | code, security |
| 5 | Part E: `kind=design`, `--kind design`, the advisor's review mode, the Spec Kit adapter, metrics kind value, `PRIVACY.md` and `usage-metrics.md`, help | code, security |

Part D lands before E, because design independence compares maker families. Each code pull request waits for pull request 2 and records its line under `Unreleased`. Pull request 4 lands the count line's reader with its `post_review.py` requirement; since the first line is unchanged, a reader that does not know the count line still blocks on the `REWORK`, so no rollout order between installed readers is needed.

## 15. Open questions

Only what decisions A to F leave open. Each names the spec's default until the owner answers.

Settled:

- **Q1. Where `speckit-analyze` runs.** The owner chose (a) on 07/12/2026: decision F (part 2).
- **Q4. Security NEEDS-VALIDATION from round 2.** Settled as (a) after the round-1 docs review (07/12/2026): it keeps blocking in every round and takes precedence over the Deferrable rules (4.1), because a missing validation cannot establish that a lower severity is safe. The rejected option (b) let it block only when the reviewer rated its potential impact Critical or High.
- **Q5. Unknown models.** Settled as (c) after the round-1 docs review (07/12/2026), widened from Antigravity's `app` to every record that names no known maker, on the author's side as well as the reviewer's: such a record never counts wherever independence is required, and only a full model id, or a transport guarantee the owner records, gives maker evidence (7.1). The rejected options were (a) counting `app` as Antigravity with the brief asking for a Gemini model, and (b) taking the model the reviewer states on the marker.

Open:

- **Q2. Stop after an approval.** A round with blocking findings that follows an `APPROVE` (new work pushed after approval) fires the stop rule as written. (a) Keep (default). (b) Compare only rounds that follow a `REWORK`, so a new finding after an approval starts a new sequence; the ceiling still bounds it.
- **Q3. Threshold after an approval.** The same case for A: new work pushed after round 1 approved is held to the round-2 bar, so a Medium defect in it does not block. (a) Keep (default). (b) Round 2's bar applies only after a `REWORK`; after an `APPROVE`, the delta is reviewed at round 1's bar.
- **Q6. The ceiling.** (a) Default 4, range 2 to 4 (default). (b) Keep default 2: the stop rule then only adds the reason to a stop the cap already makes. (c) Remove the cap, so only C stops; a falling count is bounded by the round-1 count plus what each delta adds.
- **Q7. When no other family can review a design.** (a) No fallback and no higher-model exception: the owner, or afk "Decide", settles it (default; "cross-family"). (b) The higher-model exception counts for design too. (c) The recorded same-family fallback covers design like the other kinds.
- **Q8. Level in the pull request.** `merge_check.py` sees the depth, not the level, so a level 4 or 5 spec at NORMAL depth is advisory only. (a) Keep (default). (b) The router marker gains an optional `level=<1-5>` and level 4 or 5 also adds `design`.
- **Q9. Spec paths.** (a) The fixed list in 8.5 (default). (b) A repository names its spec paths in its approved project settings file, read like the auto-merge setting.
- **Q10. Base movement between rounds.** (a) Any base commit taken in since the baseline head means a whole review (default; 5.2). (b) A narrower rule by file or folder keeps more verification passes after a base merge, and misses a base change in another folder that the pull request's unchanged code depends on.

Not open: a review brief without `Round:` gets a warning, not a refusal, in 0.4.0, as the test-level line did (the test levels of [review-convergence.md](review-convergence.md)); the refusal can come in the next MINOR release.

## 16. Out of scope

- How reviewers assign severity (unchanged since [review-convergence.md](review-convergence.md)).
- Maker families for the advisor's contrast and the committee's seats.
- A design review of every spec at every depth.
- Changes to the decision-matrix rows themselves; this spec only names which row a design review reads.
