# Posting setup

Detail behind [Cannot post](pull-requests.md#cannot-post). The wrapper interface is in [routing-and-posting.md](routing-and-posting.md) "Post".

## Posting path

Each reviewer posts its whole report as one comment through `post_review.py`. This is the only intended posting path for every family. The wrapper allows only `gh pr comment` and `gh pr view`, binding the repository to the checkout's GitHub remote.

## Cannot post

A reviewer that cannot post returns its finished comment, marker included, plus exactly one line `cannot-post: <reason>`: `no-cli`, `no-network`, `no-auth`, `no-permission` or `other`.

`post_review.py` emits those fixed reasons for posting failures; the reviewer uses them for missing host capabilities too (advisory, agent judgment). Explain the missing capability and direct the user to `setup`.

## A run that ends without its post

The family that wrote a review posts it. Nobody posts for another family, and the owner is not asked to allow it. When a review run ends without its comment on the pull request:

1. Look at the pull request first: a post reported as uncertain may have landed.
2. Start one short run of the same family, as a new review dispatch for the same kinds. Its brief names the finished report. The run reads that report, adds the marker for the reviewed head and posts it with `post_review.py`.
3. When that run fails too, or the family is out of quota, route the review to the next eligible family with `review_route.py`.

Advisory (agent judgment). Scripts hold the edges: `delegate_env.py` refuses a review run in the shared sandbox that lacks the flags it needs to post, `post_review.py` refuses a report whose second line says it is relayed, and `merge_check.py` does not count such a comment.

## Posting setup

`/setup project` writes the review posting setting, after the user's neutral Yes or No, or the one yes of the Default setup, and the shown setup step. Codex uses the existing sandbox `gh` login or approved credential injection of a repository-scoped, expiring fine-grained token; the plugin never reads, stores or searches for a token. Such a token may also approve, dismiss, close or edit a pull request; explain this residual risk and that public-repository comments are public. Antigravity reviews run on `agy -p`. It gets a remembered allow-rule for the exact wrapper argv, with no raw `gh` or wildcard, and posts its markers with `post_review.py <PR> --body-brief <file name>` from its worktree's `.finolabs/briefs/`. Record `yes` only after one real self-post verified as below. A family whose accepted review in the local ledger has a posted comment also counts as `yes`, whatever the setting still says; a recorded `no` stays (script). Setup and these consent rules are advisory (agent judgment); host permission rules enforce the grant.

Before recording `yes`, the coordinator calls `post_review.posting_verified(comments, expected_identity, expected_marker)` with the family's exact marker and the identity the user expected, after observing the comment on the intended PR. The pure function requires both; a marker posted by a coordinator does not verify the reviewer's identity. A configured permission or enabled setting is not proof. Reading the PR, associating the marker with the family and calling the function before setup writes are advisory (agent judgment); the function enforces the supplied evidence check.

The Agent skills posting clause grants standing authority to post. If it is absent, use the review posting grant in `/setup project` before posting. Gate adoption and merge authority are separate.
