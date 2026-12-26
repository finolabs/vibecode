# Owner exceptions count in the hosted merge check

Status: implemented; for 0.4.4, with synthetic GitHub answers; a live hosted run is unverified (owner decisions, 15/12/2026 and 26/12/2026). Replaces the draft of pull request 603.

## Why

`main` requires the hosted `merge-check` status. The workflow cannot read who the owner is, so it counts no owner exception, and a pull request that needs one cannot merge even by hand.

## Rules

1. `.github/merge-check-owner` on the default branch holds one GitHub user ID (decimal digits and a newline). It names the only account whose exceptions the hosted check counts.
2. The workflow reads that file, its script and its settings from the default branch, never from the pull request. It never runs or checks out code of the pull request.
3. A missing, malformed or unreadable file means that no exception counts, as today.
4. An exception counts when the comment's author has that ID, the comment is unedited and every existing check of the kind, head and family passes. The hosted check reads the comment and the review again right before it posts success; a change gives pending.
5. The hosted check cannot see the local ledger. It prints that the dispatch is unverified and posts success with "Owner exception counted; owner merges by hand".
6. Local tools, for a pull request into a default branch that holds the file, require both the host CLI login of today and that ID. Elsewhere nothing changes.
7. Auto-merge and the away gate still refuse a pull request that counts on an exception.
8. The manual start of the workflow goes away, because it can pick another branch. A comment on the pull request starts a recheck.

Known limit: someone with write access can add a workflow that posts a status of the same name. This is true today and does not change.

## Rule text for `CLAUDE.md`

In "Owner exceptions", after "If that login cannot be read, no exception counts.", add:

> When the default branch holds `.github/merge-check-owner`, which names one GitHub user ID, the comment author must also have that ID, and the hosted `merge-check` status then counts the exception (owner decision, 26/12/2026; design in `docs/specs/hosted-exceptions.md`). The hosted status cannot see the local ledger and says so, so the owner runs the local check right before merging by hand.

[Review scope](review-scope.md) part D and the `review-gate` skill's [hosted merge status](../../skills/review-gate/references/hosted-merge-status.md) say the same.

## Acceptance criteria

1. An exception by the named account with a matching review makes the hosted check pass for that kind at that head.
2. Another writer, an edited comment, a wrong kind, head or family, and a missing or malformed file each count for nothing, and the reason is printed.
3. A pull request that changes the file or the workflow, also from a fork, is judged by the default branch's versions.
4. Auto-merge and the away gate refuse. The local check still needs the recorded dispatch.
5. A repository without the file behaves as today.

## Implementation

- `review_pr.py` reads the file (`HEAD:.github/merge-check-owner`, so always the default branch), the comments and their authors' IDs in one GraphQL query, only when some comment is an exception marker. Every reader of a pull request goes through it: `merge_check.py`, `review_route.py`, `ledger.py`, `review_brief.py` and `post_review.py`. An exception comment that this read did not cover never counts.
- `merge_check.py --ci-context` prints `exception evidence <comment ids>:<digest>` and exits 4 when a review counts on an exception. The workflow then runs `--recheck <comment ids>:<digest>` as its last read before the status. The digest covers the ID, the head, base and state, and the text and author of the exception and of the review. Exit 0 posts success; a change or a failed read posts pending.
- Locally, a default branch without the file changes nothing. A malformed file, or a read that fails, counts no exception.

## Turn it on

The owner adds `.github/merge-check-owner` to the default branch, through a reviewed pull request, with their own user ID (`gh api user --jq .id`) and a newline. Removing the file turns it off.
