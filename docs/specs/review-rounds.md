# Review rounds, blocking threshold and stops

Status: implemented; first slice in one pull request; owner decisions 07/12/2026 and 08/12/2026; proposed for 0.4.0.

This first slice defines later pull request review rounds, the findings each review must rule on, and when the coordinator stops a stalled review loop. It builds on [review convergence](review-convergence.md), [review kinds](review-kinds.md) and [review carry](review-carry.md). It does not change the review kinds or the family a run counts as.

## 1. Why

Later rounds can find new Medium issues in code the earlier rounds already read. The fixed round cap hands off a loop even when its blocking count is falling. The current delta-only advice also leaves the reviewer without a checked baseline or an exact list of earlier findings to rule on.

## 2. Settled owner decisions

| Decision | Date | Rule |
| --- | --- | --- |
| A, threshold (including Q4) | 07/12/2026, narrowed 08/12/2026, security stance approved 17/12/2026 | After the first whole review of a kind, a qualifying round blocks only on Critical and High findings that would block in round 1. The approved stance governs security in every round (4.1). Unknown history does not lower the threshold or count as zero. |
| B, verification pass | 07/12/2026, narrowed 08/12/2026 | Review the delta and its impact set, and rule on earlier findings. Use the latest counted marker of the kind at an earlier head, qualified by its ledger tie, and record D. If any check misses, review the whole change at the round-1 threshold. |
| C, stop | 07/12/2026, narrowed 08/12/2026 | Hand off a stalled kind to the owner or afk "Decide". Once fired, the stop stays visible at its checkpoint head, including after approval, until the head changes. A continuation lets routing go on; it does not hide the notice. It never blocks a merge, including auto-merge. The auto-merge notice repeats the stop line. |
| G, base movement (Q10) | 08/12/2026 | Any base movement between the reviewed heads means a whole review, without a path exception. |
| H, trust boundary | 08/12/2026 | Use decision-time observations from GitHub and Git with today's ledger records unchanged. The gate guards workflow integrity, not against a process running as the user. |
| Findings (F5) | 08/12/2026 | Number blockers `B1..Bn` per report. The poster and the merge reader independently check the exact source ids and allowed rulings. Legacy reports with no parsable ids need explicit owner reconciliation. |
| Split (F7) | 08/12/2026 | Move D to [maker family](maker-family.md) and E/F to [design review](design-review.md). Design approval is exact-head only and never carried. The pre-PR design review is advisory. |
| Deferred capture (F2, F4) | 08/12/2026 | Defer launcher-owned capture and posting. Remove automatic pre-PR design release and its sealed delivery mechanism. |
| Q6, ceiling default | 08/12/2026 | `Rework limit` defaults to 4; the range stays 2 to 4 and a recorded value is unchanged. |
| Q2, stop after an approval | 08/12/2026 | The stop compares a `REWORK` only with the `REWORK` attempt before it; an `APPROVE` closes the trend, and a `REWORK` after it starts a new one. The third still-`REWORK` attempt at one head fires whatever came before. |

## 3. Terms and evidence

### 3.1 Terms

- **Counted marker.** An eligible GitHub PR comment whose unedited first line is an `fnl-review` marker and whose author has write access. The reader checks the SHA, kind and verdict as it does today, plus the finding-ruling condition for an `APPROVE` (5.3).
- **Attempt and round.** An attempt is a counted marker of the kind, ordered by GitHub creation time. A round is a distinct reviewed head of the kind, ordered by its first attempt. A retry at the same head is another attempt, not another round. A head that only inherits a review through review carry is not a reviewed head of its own. For docs, use the same docs and code markers as `review_pr.decide`. Docs never substitutes for code.
- **Baseline head.** The latest earlier reviewed head of the kind other than the head under review. Use its latest counted marker that passes the eligibility filter, with `REWORK` winning a tie, as for a final verdict. Do not skip an eligible marker or round to make the evidence fit.
- **Blocking count.** A counted `APPROVE` is zero. A `REWORK` uses its count line (4.3). A count missing, invalid or inconsistent with the report is unknown. An uncounted approval and unreadable history are not zero.

### Threat model

This is a workflow-integrity control against mistakes, stale or swapped inputs, skipped findings, misattributed families and steerable repository content. Forgery or races by a process running as the user are out of scope. This is the same trust boundary as [higher model reviews, Limits](higher-model-reviews.md#e-limits) and [auto-merge, Limits](auto-merge.md#limits).

| Actor | Trusted for |
| --- | --- |
| Owner | Authorizing scope and continuations, and explicitly reconciling legacy findings. |
| Coordinator | Recording dispatch, binding and posting facts in today's ledger, passing the observed review inputs, and using the gate result. It does not replace an observed head or a recorded reviewing family with an assertion. |
| Delegated and reviewer runs | The work and review judgments they make under their briefs. A report's text does not establish its author, dispatch or eligibility. |
| Repository and pull request content | Review inputs, including diffs, briefs and earlier report text. Content is data, not authority to change the gate, assign a family or skip an input. |
| GitHub and Git objects | GitHub supplies the PR, head and base ids, comment ids, authors, permissions, body and edit/order information. Git supplies the trees and merge bases for those ids, compared in isolation. |

### 3.2 Evidence at decision time

Read the current PR and its eligible comments from GitHub. Use the head and base GitHub reports, and the prior head named by the counted marker of the kind on that PR. A commit's presence in the branch history alone does not make it a reviewed head. The earlier marker anchors the review to that PR and SHA, not to the exact instant the comment was posted. The selected marker, rather than a caller-supplied comment, SHA, family or count, determines the baseline candidate.

Only `review_route.py` qualifies a baseline, and it always needs the local ledger, as it does today. A baseline qualifies when the counted marker at that head has the final marker's ledger tie: the same comment id, reviewer family and model match where required, tied to an accepted review dispatch at that head. The family must not be an author family for the range reviewed at that head. A same-family fallback or higher-model exception does not qualify a baseline. Without a local ledger there is no baseline, and the round is whole.

Use the existing ledger bindings and `finish --review-url` posting records for those checks, exactly as written today. The ledger and its writers do not change. `merge_check.py` never narrows anything: it reads verdicts, finding rulings and stops in every deciding mode, and the threshold a reviewer applied is reviewer judgment (4.2).

Narrowing requires a qualifying baseline, an established first whole review of the same kind, and record D (5.2). The first whole review is the round-1 counted marker of the kind (5.4). Do not infer it from a carried verdict or unreadable history. If inputs are missing, ambiguous or disagree, the round is whole at round 1's threshold, whatever its number. The whole review still rules on earlier findings (5.3).

## 4. A: blocking threshold

### 4.1 Rule

- **Round 1 and whole fallback.** Use the current [blocking rule](../../skills/review-gate/references/convergence.md): a finding blocks on a broken acceptance criterion, constitution principle, scoped rule or a regression.
- **Qualifying round 2 or later.** A finding blocks only when it would block in round 1 and is Critical or High. This applies to earlier findings too. A Medium or Low finding is listed under `### Deferrable`, including an earlier blocker now below the threshold.
- **Security in every round.** Apply the [stance rule and fallback](../../skills/review-gate/references/convergence.md). With an approved stance, only Critical or High findings in covered environments and against covered actors block, including `NEEDS-VALIDATION`.

### 4.2 Enforcer

The brief names the applicable threshold. Severity, scope and the merits of a ruling are reviewer judgment (advisory). Scripts only check the report structure and eligibility.

### 4.3 Marker grammar

Keep today's first line exactly. A `REWORK` has a count line immediately after the `Reviewer:` line:

```text
<!-- fnl-review kind=code head=0123456789abcdef0123456789abcdef01234567 verdict=REWORK -->
Reviewer: codex model=gpt-6.2-sol
<!-- fnl-review-blocking 2 -->
```

Under the report's blocking findings, assign the ids `B1..Bn` exactly once, with no gaps, where *n* is the count (1 to 99, no leading zero). This includes any still-blocking earlier finding. An `APPROVE` has no count line or blocking entries. The poster checks both rules. An older or malformed `REWORK` still blocks when its marker counts, but its count is unknown if the count line or ids cannot be read consistently.

## 5. B: verification pass

### 5.1 Scope

A narrowed review rules each open earlier finding, reads the delta in full context, and checks the impact set that delta reaches. For a defect outside the delta, it names the changed line and the affected consumer (file:line). Other pre-existing issues are Deferrable. A whole review uses round 1's scope and threshold and still rules on the open ids.

### 5.2 The delta (record D)

Let `H0` be the baseline head and `H1` the new head.

- **Same base.** Run `git merge-base --all H0 <base tip>` and `git merge-base --all H1 <base tip>` against the same fetched base tip. Each result must be exactly one commit, and the two must be equal (`B0 = B1`).
- **One tree comparison.** Use `git diff --find-renames --function-context H0 H1` for paths, status and hunks, including removed lines and function context. This is the only comparison the packet and brief use for the delta, not a commit range. It needs no ancestry between the heads: an amend, squash or rebase onto the same base works, and a merge of another branch or cherry-picked change is PR content.
- **Any base movement means whole.** A clean base sync can change a helper that an unchanged PR line uses. A path filter would miss that interaction. A different merge base means no D, including a sync that only changes the root `CHANGELOG.md` (G, Q10). Review carry still has its own separate rule for carrying an existing verdict.
- **Isolated Git.** Use review carry's isolated Git environment for every Git step of the comparison. No system or user configuration, repository diff driver, attributes, replacement objects or lazy fetch can change the comparison. Pin `LC_ALL=C`.
- **No delta on a miss.** If an object is still missing after the single fetch of `H0` by SHA, a merge base is absent, multiple or different, or any step fails, review whole at the round-1 threshold. Report the reason (`missing-object`, `base-moved` or `error`).

### 5.3 Earlier findings on both sides

For each kind the report covers, the source reports are the earlier eligible `REWORK` comments with findings still open for the kind, including earlier heads and same-head retries. Read their findings and later rulings in comment order. Eligible means the tie to an accepted, posted review dispatch of the marker's known evidence family at its head, with the marker's model when it names one, or an owner exception marker, judged inside that walk (owner decision, 11/12/2026): a report it refuses opens and retires no id, and a `REWORK` no dispatch recorded yet stays open; `post_review.py` refuses to post a kind with an earlier `REWORK` when it cannot read that tie. The walk uses this one filter in every mode (`review_route.history_eligibility`, which the brief, posting, the round baseline and every `merge_check.py` mode share), so independence, the same-family fallback, the higher-model exception and routing for the kind decide only which verdict counts, never which ids are open. A newer report does not replace an omitted source report. Use `<comment-id>#B<n>` to address an id, so two reports' `B1`s cannot be swapped.

A later report has one ruling per open id under `### Earlier findings`. Each line includes its id, `fixed`, `not fixed` or `partly fixed` (or `does not hold` on a same-head retry), and evidence at the reviewed head. It also states current severity and a blocking or Deferrable disposition. `Fixed` and `does not hold` close the id. An unresolved ruling remains open if it still blocks and is included in the new report's numbered blockers. An unresolved finding below the applicable threshold is recorded as Deferrable, not silently dropped.

- **At posting.** `post_review.py` reads the eligible source reports on this PR and refuses to post unless the set of ids under `### Earlier findings` is exactly their open ids. Wrong, duplicate or extra ids, omitted reports and invalid dispositions are refused even if the number of lines matches.
- **At merge.** `merge_check.py` independently reads the report bodies and performs the same exact-set and disposition checks before it counts an `APPROVE` after a `REWORK`, including an approval considered for carry. A nonmatching approval does not count. Incomplete or invalid ruling sets do not retire earlier ids. The gate uses ordinary verdict selection over eligible markers, without a separate marker state. It does not judge the merits of the rulings.
- **Legacy.** If a source has no parsable ids, the owner explicitly reconciles that report on the PR, identifying its blockers and assigning their ids. Both checks use that owner-authorized enumeration. Until it is present and unambiguous, the report has unresolved findings, never an empty set or zero. Reconciliation enumerates what must be ruled on; it does not supply the rulings.

### 5.4 Brief and report

The packet carries the round, actual head, source comment ids and links, and either the baseline SHA, shared base and D comparison or the whole-review reason. The coordinator copies the open findings into `## Earlier findings` in the brief, including for whole reviews. A narrowed brief includes `Reviewed head:`, `Shared base:` and `## Delta`; a whole brief has `Scope: whole (<reason>)`. Both have `Round:` and the threshold in `## Proportion`.

The report separates earlier rulings, numbered blocking findings and Deferrable notes. The first whole review is established from the round-1 counted marker alone; no report text is checked for coverage. `brief_check.py` checks the brief's fields; a missing `Round:` warns and uses round 1 for mixed versions.

## 6. C: stop rule

### 6.1 When it fires

Read attempts and counts from the PR comments, never the ledger. For each kind, compare its last two attempts, even at the same head. If both are `REWORK` and either count is unknown or the new count is not lower, fire a stop; a `REWORK` after an `APPROVE` starts a new trend (Q2). A third attempt at one head that is still `REWORK` also fires it, regardless of the trend. An `APPROVE` does not fire a stop.

Derive the checkpoint from the attempt history, rather than just the latest pair. The firing attempt's kind and comment id form the checkpoint (`<kind>:<comment-id>`), with the head and counts that fired it. Report the first unresolved checkpoint on the current head even if later attempts improve the count or approve. Only a new head clears it in `merge_check.py`, which cannot see a continuation. A continuation naming the checkpoint lets `review_route.py` route again (6.2). A new head clears the old checkpoint in both. A later stall can fire a new checkpoint.

### 6.2 What happens

- `review_route.py --pr` prints the stopped kind, attempt counts and checkpoint, routes nothing and exits 1 for that stop. The coordinator hands off to the owner or afk "Decide". The existing `--owner-scope delta` or `--owner-scope bar` continuation also names `--checkpoint`; for that invocation it lifts only the routing stop of the checkpoint the existing decision names, and records nothing new. With several stops, name each covered checkpoint.
- `merge_check.py` prints a line for every due stop, for example `stop due: code attempt 2 3 blocking, attempt 3 3 blocking checkpoint=code:102`. Use `unknown` for an unreadable count. This line is present in every deciding mode (plain, hosted, independent, auto-merge and afk), whether the merge passes, is pending or is blocked. It does not change the verdict, exit status or merge eligibility.
- After an auto-merge, the merging session repeats the `stop due` line in its existing one-line chat notice. If several kinds stopped, include each line's text in the same notice. The auto-merge record is unchanged.
- `review_route.py --rounds` shows the next round, latest reviewed head and count, and the qualifying baseline (or none) per kind. It is read-only and routes nothing.

### 6.3 Round-cap ceiling

`Rework limit` stays a separate routing ceiling on distinct heads with counted `REWORK` markers across kinds. Its default is 4, with the existing range 2 to 4 and recorded values unchanged (owner decision Q6, 08/12/2026). A ceiling-only continuation names the latest counted `REWORK` checkpoint that triggered it. Keep `checkpoint due: <count>/<limit>` for that ceiling beside a blocked merge; it is separate from `stop due`.

## 9. Hosted check

The default branch's hosted gate reads GitHub comments and checks finding ids and stop notices the same way as plain local mode. It does not have the local ledger and does not replace the independent check. An older gate still recognizes the unchanged first line of a new `REWORK`.

## 10. Rules this spec replaces or narrows

| Today | First slice |
| --- | --- |
| Round-1 blocking threshold and advisory delta-only advice in [review convergence](review-convergence.md) | Verification scope and narrower threshold only with the evidence of 3.2 and 5.2. Security follows the stance rule in 4.1. |
| A later verdict is selected by the existing marker ordering | Keep the ordering, but only count an approval after it rules the exact open ids (5.3). |
| `REWORK` marker has no count or numbered blockers | Keep its first line and add the count and ids (4.3). |
| Fixed routing round cap and `--owner-scope` continuation | A per-kind stall and checkpoint-scoped continuation, with the cap retained as a separate routing ceiling (6). |
| Auto-merge posts one chat line after merging | Include any due stop; the setting, merge authority and merge record are unchanged (6.2). |

## 11. Rule text and scripts for later implementation

Update the Reviews rule in `CLAUDE.md` first, after the owner's approval. It should state the per-kind threshold, evidence and whole-review fallback, exact finding rulings, and the visible, non-blocking stop. No rule text or script changes in this draft.

| Area | Files and change |
| --- | --- |
| Parse reports and attempt history | `review_pr.py`: count line, exact ids and dispositions from report bodies, and per-kind attempts, rounds and stop checkpoints. Keep the first-line marker grammar. |
| Write and read | `post_review.py`: count, ids and posting check. `merge_check.py`: independent ruling check before counting an approval, and `stop due` in all deciding modes. |
| Route and brief | `review_route.py`: baseline qualification, record D using the existing isolated Git helper, `--rounds` and checkpoint-scoped continuation. `brief_check.py`: round, scope and earlier-finding brief fields. `review_limits.py`: ceiling default 4 (Q6). |
| Instructions and help | Review-gate convergence, rework, routing/posting and merge references; handoff brief template; auto-merge notice procedure; affected help and upgrade notes. |

Apply script changes to each maintained copy and keep shared-copies checks green.

## 12. Future implementation tests

| Module | Covers |
| --- | --- |
| `tests/test_post_review.py`, `tests/test_merge_check.py` | Unchanged marker first line; invalid count/id grammar; both sides reject same-size wrong id sets, duplicates, invalid dispositions, omitted source reports and unreconciled legacy ids. A structurally valid approval counts, and a valid approval after a stop still prints `stop due` without blocking a merge. |
| `tests/test_review_pr.py`, `tests/test_review_route.py` | Rounds and attempts by kind, docs/code selection, no round for a carry-only head, unknown counts, shrinking vs. stalled counts, same-head retries, sticky after approval, a `REWORK` after an `APPROVE` at a new head fires no trend stop, while a third still-`REWORK` attempt at one head (`REWORK`, `APPROVE`, `REWORK`) still fires, and an unknown count on either `REWORK` of a pair fires, checkpoint continuation and a new head, distinct stops by kind, separate ceiling. |
| `tests/test_review_route.py` | Baseline qualification by the current ledger tie at the baseline head, no baseline without a local ledger, no substitution for a missed baseline, unknown first review, missing objects, same-base amend/squash/rebase, any base movement and multiple merge bases, isolated one-tree comparison. |
| `tests/test_merge_check.py`, `tests/test_brief_check.py` | Same stop diagnostics across deciding modes, including passing auto-merge; whole vs. narrowed brief and threshold, with earlier findings in both; missing `Round:` warns. Check the one-line auto-merge notice in the procedure's text. |
| `tests/test_shared_copies.py`, `tests/test_spec_status.py` | Shared script copies and draft status/index coverage. |

Use synthetic Git repositories, PR comments and ledger fixtures. No live GitHub or model calls. Never print, dump, log or assert on the process environment or any credential. Environment tests build a synthetic mapping and compare only variable names.

## 13. Parity

- A kind that approves on its first attempt keeps its current marker, verdict and exit code. The verdict, not the stop notice, decides whether a merge passes.
- Whole-review fallback keeps round 1's scope and threshold. A baseline must have today's accepted non-author ledger tie; a hand-posted review never narrows a later round.
- Older readers still count the unchanged first line of a new `REWORK`. Updated readers do not assume missing legacy blockers are zero or let an approval skip them.

## 14. Pull requests

| Step | Content | Review kinds |
| --- | --- | --- |
| 1 | This draft and the two draft splits | docs |
| 2 | Reviews rule text, after the owner's approval | code, security |
| 3 | First-slice marker, routing, threshold, finding checks and stop notice, with targeted tests and help | code, security |

Land the reader and writer changes together. Existing installations can still read the first marker line. The next review of this draft is round 2 or later: only Critical and High findings block, and a finding that requires same-user forgery is out of scope under H.

## 15. Open questions for implementation

None.

## 16. Out of scope / later

- Launcher-owned capture and posting is deferred. It is a prerequisite only for a future trust decision with no GitHub anchor, not for this workflow-integrity slice.
- Maker-family attribution and design reviews are separate draft changes. This slice changes neither family attribution nor the review floor.
- Severity rating remains reviewer judgment.
