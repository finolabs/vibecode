# Relay and posting setup

Detail behind `SKILL.md` "Cannot post and relay". The wrapper interface is in [routing-and-posting.md](routing-and-posting.md) "Post".

## Posting path

Each reviewer posts its whole report as one comment through `post_review.py`. This is the only intended posting path for every family. The wrapper allows only `gh pr comment` and `gh pr view`, binding the repository to the checkout's GitHub remote.

## Cannot post

A reviewer that cannot post returns its finished comment, marker included, plus exactly one line `cannot-post: <reason>`: `no-cli`, `no-network`, `no-auth`, `no-permission` or `other`. Relay at most once per review run, under the existing `CLAUDE.md` and repository relay approval (advisory, agent judgment). What counts as approval, attribution, posting setup and identity verification: the sections below.

`post_review.py` emits those fixed reasons for posting failures; the reviewer uses them for missing host capabilities too (advisory, agent judgment). Explain the missing capability and direct the user to `setup`; do not make relay the steady state.

## Relay

A relay needs a dated rule in the default branch's agent context file or the owner's approval for that pull request. A standing security relay applies while a live away lease covers the repository, including legacy wording naming open mode or Merge yes. `/setup instructions` offers the rule. When approval is missing, return the comment to the owner and leave the merge pending. Preserve the report, verdict and marker. The second line names the reviewer, coordinator and approval record. Use `--relay-reviewer FAMILY --relayed-by FAMILY --relay-authority RECORD` with families `claude`, `codex`, `antigravity` or `zcode`. Records are `standing-code`, `lease-security` and `owner-pr`. The wrapper checks distinct families, marker kind, the relay line and lease coverage for `lease-security`. After a confirmed post, it writes a relay receipt only with metrics consent. The coordinator verifies declared approval, passes the full body path, enforces once per run and reports to the owner (advisory, agent judgment).

## Posting setup

Only `setup` writes `## Review posting`, after the user's neutral Yes or No and the shown setup step. Codex uses the existing sandbox `gh` login or approved credential injection of a repository-scoped, expiring fine-grained token; the plugin never reads, stores or searches for a token. Such a token may also approve, dismiss, close or edit a pull request; explain this residual risk and that public-repository comments are public. Antigravity on the `agy -p` fallback gets a remembered allow-rule for the exact wrapper argv, never `gh` or a wildcard. Antigravity on the `agybird` desktop transport (owner decision, 28/11/2026) runs in the app under the `Turbo` or `Auto` preset, which runs commands without asking, and posts its own markers with `post_review.py <PR> --body-brief <file name>`, which reads the report it wrote in its workspace's `.finolabs/briefs/`, never raw `gh`, which would bypass the markers; the preset is the user's and setup never changes it. Record `yes` only after one real self-post verified as below; a relay is the fallback when it returns `cannot-post`, never the design. Setup and these consent rules are advisory (agent judgment); host permission rules enforce the grant.

Before recording `yes`, the coordinator calls `post_review.posting_verified(comments, expected_identity, expected_marker)` with the family's exact marker and the identity the user expected, after observing the comment on the intended PR. The pure function requires both; a marker posted by a coordinator does not verify the reviewer's identity. A configured permission or enabled setting is not proof. Reading the PR, associating the marker with the family and calling the function before setup writes are advisory (agent judgment); the function enforces the supplied evidence check.

## Adoption

Where the repository has not adopted it, ask the user once whether to add that line (`setup` writes it) before posting. It grants no authority to merge, which stays with the owner unless auto-merge is on ([merge-check.md](merge-check.md) "Auto-merge").
