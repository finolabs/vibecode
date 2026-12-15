# Owner exceptions in the hosted merge check

Status: draft; spec only (no code).

Owner decision, 15/12/2026. The required `merge-check` status on `main` must count owner exceptions.
Today the workflow token supplies no owner identity. A pull request that needs an exception cannot pass that status, even for a manual merge.
The GitHub ruleset, required context and publisher identity stay as configured.

## Issuer source

| Source | What the workflow can read | Who changes it and what happens on an organization repository |
| --- | --- | --- |
| Default-branch file (recommended) | The check job already has `contents: read` and checks out the default branch. Its `pull-requests: read` can read comments. | Only changes landed on the base repository's default branch take effect. The owner approves the initial account and any rotation. One named user can issue exceptions in an organization repository. Other administrators and organization members have no issuer authority. [Contents API](https://docs.github.com/en/rest/repos/contents) · [Issue comments API](https://docs.github.com/en/rest/issues/comments) |
| Repository Actions variable | Actions provides it through `vars`, without a token API call. The context also includes organization and environment variables. | GitHub documents repository collaborators for personal repositories and write access for organization repositories. Organization variables can also be shared across repositories. A writer could change the issuer without landing a change on the default branch. [Variables](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-variables) · [Contexts](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#vars-context) |
| Repository admin via the API | The collaborator permission endpoint supports installation tokens with metadata read. | Repository and organization access managers change the effective role. Repo, team, organization and enterprise grants can all confer it. Every effective admin would qualify, including other admins in an organization. [Collaborator permission API](https://docs.github.com/en/rest/collaborators/collaborators#get-repository-permissions-for-a-user) |

Store one positive decimal GitHub user ID in `.github/merge-check-owner` on the base repository's default branch.
Use the comment author's GitHub user ID. An account keeps its authority across login spelling changes.
Read the issuer file as a regular file at the trusted commit. Missing, unreadable, malformed or ambiguous identity blocks any review relying on it.
Use no fallback issuer for this hosted policy. An ordinary review can still pass under the ordinary rules.

## Trust and status

- **Comment author.** A writer or another admin can post a marker. It has no grant authority unless GitHub identifies the author as the configured account.
  No script can tell an exception posted by an agent using the owner's login from one posted by the owner. Only the owner personally posts grants.
- **Workflow and fork.** Run the status publisher, script and issuer file from the base repository's trusted default branch.
  Read pull request and fork objects and comments as data. Never check out or execute their code or consume their artifacts in the status job.
  Keep the existing fork review requirements and the error for two open default-branch pull requests sharing one head.
- **Status publisher.** GitHub documents that manual dispatch can use another ref, and a required status can be bound to a GitHub App.
  A branch check inside editable workflow code cannot make that code trusted. Remove the branch-selectable manual entry from the publisher.
  A writer's ordinary pull request comment can request a recheck through the default-branch workflow.
  Verify that the current ruleset and Actions policy restrict who can publish an accepted `merge-check` status.
  If an untrusted workflow or writer can publish it, hold rollout and report the existing trust gap.
  [Workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch) · [Required status rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging)
- **Edits and deletion.** Read current comments on the same pull request. Reject an edited, deleted or unverifiable grant and apply the existing unedited rule to the review.
  Recheck on grant or deciding review edits and deletions, including moderation and changes in author association.
  Before posting success, reread the exact grant and review used, the issuer file and the existing pull request state.
  A changed snapshot yields pending. An unreadable snapshot yields error. The next run evaluates revocation as a blocker.
  A commit status updates asynchronously. An old success can still be visible before that run. The owner must run the local check immediately before merging at the pinned head.
- **Parity.** For a default-branch pull request with this workflow, local tools read the same issuer file from the base repository's current default branch through GitHub.
  Resolve the workflow and issuer at the same commit. If policy detection fails, block a review that relies on an exception.
  A local branch, fork, working tree or environment value cannot authorize a grant.
  Local tools also require the user's host CLI account to match the configured ID. Outside this hosted policy, use the existing host CLI login rule.
  Print the source revision and the specific reason for every exception refusal, including an unreadable source or a local CLI mismatch.
  On a local block after hosted success, identify the differing evidence or gate, such as comment changes, dispatch proof, local receipts or independence.
  If the exception passes locally but the required status is absent, pending or failed, print that status reason and hold the merge.

## Draft rule text

**draft, not yet approved**. The following blocks are the full replacement texts.

### Replace the Owner exceptions paragraph in [CLAUDE.md](../../CLAUDE.md)

> **Owner exceptions.** When `review_route.py` finds no independent reviewer with quota for a kind, give the owner two choices.
> Wait until the earliest readable quota reset or grant an exception for this pull request. Do not propose a shared settings edit.
> The owner posts one unedited pull request comment with the marker in [part D](review-scope.md#d-owner-exceptions-instead-of-host-edits).
> It names one kind, the current head and one reviewer family, including an author family.
> For a GitHub pull request into the default branch with the hosted merge check, both checks use the account ID in
> `.github/merge-check-owner` on the base repository's trusted default branch. Local tools also match the user's own host CLI account.
> Elsewhere use only the login reported by the user's own host CLI. An unreadable or mismatched identity grants nothing.
> Route and record the review for the named kind, head and family. The review marker must name the grant's comment ID.
> A review under an exception counts only as an owner exception at that head. It never counts as independent, carries, or becomes a review rounds baseline.
> A new head needs a new exception and a fresh review. A new exception can never restore an earlier review.
> The hosted status can pass with an exception. It prints that dispatch is unverified. The owner checks the recorded dispatch locally and merges by hand at the checked head.
> The away and auto-merge gates refuse the merge and write no away receipt. Auto-merge prints `AUTO-MERGE NO`.
> Enforcers are `review_route.py`, `ledger.py`, `post_review.py` and `merge_check.py`. The choice offered to the owner is advisory.

### Replace all of part D in [review-scope.md](review-scope.md)

> ## D. Owner exceptions instead of host edits
>
> ### D1. Rule
>
> 1. When no independent reviewer with quota can take a kind, ask the owner to wait until the earliest readable quota reset or grant an exception for this pull request. These are the only choices. Do not offer a host config, assignment matrix or other shared settings edit.
> 2. The owner personally posts one unedited comment on that pull request. Its first line is `<!-- fnl-exception kind=<kind> head=<sha> reviewer=<family> -->`. It covers the one named kind, full current head and family. The family may be an author family. An edited or deleted comment grants nothing.
> 3. Route that kind to the named family. The ledger accepts a dispatch only for that pull request, kind, head and family, and records the grant comment ID. Post the review for that kind alone. Its marker's second line is `Reviewer: <family> model=<id> exception=<comment-id>`. The grant must precede the review.
> 4. The review is never independent, carried or a review rounds baseline. When the ledger records an exception, a marker with a missing or different grant ID counts for nothing. After any head change, including a clean base merge, require a new grant and a fresh review. A new grant never restores an old review.
> 5. When all other applicable gates pass, a counted exception can satisfy the hosted check for its kind. An excepted code review covers code only. The owner runs the local check with the recorded dispatch immediately before merging by hand at the checked head. Away and auto-merge refuse with `MERGE OWNER ONLY`, write no away receipt, and auto-merge also prints `AUTO-MERGE NO`.
>
> ### D2. Enforcer
>
> `review_route.py`, `ledger.py`, `post_review.py` and `merge_check.py` use the owner policy in [Hosted owner exceptions](hosted-exceptions.md#issuer-source). Rule 1 is advisory.
> With the hosted workflow installed, default-branch pull requests use the base repository's trusted issuer file. Local tools also match the account from the user's own host CLI. Elsewhere, only that CLI login sets the issuer. If the applicable identity cannot be read, no exception counts.
> Both checks verify the current comment ID, author, unedited state, literal kind, head and reviewer family. They apply the normal review rules and print the source revision and any refusal reason. Forks use the base repository's policy.
> The hosted check uses the existing hosted checks, excluding its own status. It does not consume local receipts.
> It can verify GitHub-visible comments and author identity. It cannot verify which reviewer ran, the route selected, or the dispatch and posting records in the local ledger. It cannot detect a missing exception field using ledger provenance.
> For each counted exception, it prints `ok    <kind> review: owner exception <id> at <head-prefix>; local dispatch not verified`.
> On an otherwise passing exception-backed result it exits 0 for the hosted status, prints `MERGE OWNER ONLY`, and posts success with the description `Owner exception counted; owner merges by hand`. The local check blocks an exception-backed merge if its dispatch or posting tie is missing or mismatched and prints why.
>
> ### D3. Acceptance
>
> - No grant leaves routing and ordinary review checks in force. One live grant from the configured account and a matching fresh approval count for the named kind at the exact head. An author-family grant still counts only as an exception.
> - Another writer or admin, unreadable identity, wrong kind, head or family, and edited or deleted grants cannot authorize a review. A pull request cannot change its own issuer or hosted check, including from a fork.
> - A new grant alone, including after a clean base merge, cannot restore an old review. The hosted status can pass with a new review. Local dispatch refusal, stale or missing hosted status, and the away and auto-merge refusals print their reasons.

Changes against today's text

- Authorize the hosted run from a named user ID on the trusted default branch. Bind local hosted-policy checks to the same source as well as the host CLI account.
- Replace the hosted refusal note with a conditional success, a manual-only verdict and an explicit dispatch limit. Require the local dispatch and posting tie for an exception-backed merge.
- Spell out comment revocation, the literal kind limit and the requirement for a fresh review. The current docs gate can accept a code marker under a code exception. The draft requires a docs grant and docs marker when docs is the required kind.
- Recheck through the trusted comment trigger in place of the branch-selectable manual dispatch.
- Revise [the hosted status reference](../../skills/review-gate/references/hosted-merge-status.md) with the rule changes when implemented.

## Open decisions and live checks

- **Issuer and rotation.** Approve one owner account ID through a reviewed default-branch change. Recheck open exception-backed heads after a rotation before any manual merge. Require fresh grants and reviews under the new account.
- **Activation.** Approve the GitHub-visible proof and the final local ledger check as the rollout boundary. Hold rollout until the status publisher checks below pass under the existing settings.
- **Unverified ruleset and Actions policy.** Read the live ruleset and Actions settings for the effective `main` requirement, bypass list, expected status source and permissions on untrusted refs. Inspect the latest run's event, workflow ref and commit status publisher. An app name alone does not identify a workflow.
- **Unverified token and event behavior.** In an approved disposable organization repository, use the job's existing permissions to read the issuer file, a comment's user ID, edit metadata and collaborator permissions. Check one fork run and one moderator edit or delete. Observe recheck delivery, association, and pending or failed status replacing success. Confirm that only the trusted publisher's status satisfies the requirement. [Comment edit fields](https://docs.github.com/en/graphql/reference/issues#issuecomment)

## Implementation units

1. Shared issuer lookup and literal grant validation in `review_pr.py`, with local routing, dispatch and posting consumers. Test modules `tests.test_review_pr`, `tests.test_review_route`, `tests.test_ledger`, `tests.test_post_review`.
2. Hosted and local verdicts and reasons in `merge_check.py`. Cover exact kind, head and family, revocation, missing ledger tie, no carry, away and auto-merge. Test modules `tests.test_merge_check`, `tests.test_merge_check_auto`.
3. Workflow provenance, comment rechecks and status publication. Cover a fork, a changed snapshot, read failure and a shared head. Test module `tests.test_merge_check_workflow`.
