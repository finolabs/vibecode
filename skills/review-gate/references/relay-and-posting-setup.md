# Relay and posting setup

Detail behind `SKILL.md` "Cannot post and relay". The wrapper interface is in [routing-and-posting.md](routing-and-posting.md) "Post".

## Posting path

Each reviewer posts its whole report as one comment through `post_review.py`. This is the only intended posting path for every family. The wrapper allows only `gh pr comment` and `gh pr view`, binding the repository to the checkout's GitHub remote.

## Cannot post

A reviewer that cannot post returns its finished comment, marker included, plus exactly one line `cannot-post: <reason>`: `no-cli`, `no-network`, `no-auth`, `no-permission` or `other`. Relay at most once per review run, under the existing `CLAUDE.md` and repository relay approval (advisory, agent judgment). What counts as approval, attribution, posting setup and identity verification: the sections below.

`post_review.py` emits those fixed reasons for posting failures; the reviewer uses them for missing host capabilities too (advisory, agent judgment). Explain the missing capability and direct the user to `setup`; do not make relay the steady state.

## Relay

A general right to post does not authorize a relay. An approval counts only when its scope and date are committed in the agent context file on the default branch; host settings, memory and uncommitted text do not count. A committed standing relay may cover security reviews only while an away lease is live, when its text says so (afk has one mode since 0.3.3; a line that still names `open` mode or Merge yes reads as "while an away lease is live"); `/setup instructions` offers that line. Where approval is missing, return the comment to the owner and leave the merge pending. Preserve the report, verdict and marker; the relay attribution on the second line names the reviewer, coordinator and approval record. Relay through the same wrapper with `--relay-reviewer FAMILY --relayed-by FAMILY --relay-authority RECORD` (families `claude`, `codex`, `antigravity`, `zcode`; record `standing-code` for the standing code-review relay, `lease-security` for a security review under a live away lease, `owner-pr` for the owner's yes on that pull request), and report the relay once to the owner (advisory, agent judgment). The wrapper refuses a relay whose reviewer is the relaying family, whose record does not cover the marker's kind, whose second line does not say it was relayed, or a `lease-security` relay without a live away lease; after the observed post it leaves one relay receipt through `record.py`, only with metrics consent, and `status` counts it. The record is a declared label: only the live lease is checked. The coordinator enforces the once-per-run limit and passes the relay options, with the body path written out, on every relay (advisory); the wrapper grants no relay authority.

## Posting setup

Only `setup` writes `## Review posting`, after the user's neutral Yes or No and the shown setup step. Codex uses the existing sandbox `gh` login or approved credential injection of a repository-scoped, expiring fine-grained token; the plugin never reads, stores or searches for a token. Such a token may also approve, dismiss, close or edit a pull request; explain this residual risk and that public-repository comments are public. Antigravity on the `agy -p` fallback gets a remembered allow-rule for the exact wrapper argv, never `gh` or a wildcard. Antigravity on the `agybird` desktop transport (owner decision, 28/11/2026) runs in the app under the `Turbo` or `Auto` preset, which runs commands without asking, and posts its own markers with `post_review.py <PR> --body-brief <file name>`, which reads the report it wrote in its workspace's `.finolabs/briefs/`, never raw `gh`, which would bypass the markers; the preset is the user's and setup never changes it. Record `yes` only after one real self-post verified as below; a relay is the fallback when it returns `cannot-post`, never the design. Setup and these consent rules are advisory (agent judgment); host permission rules enforce the grant.

Before recording `yes`, the coordinator calls `post_review.posting_verified(comments, expected_identity, expected_marker)` with the family's exact marker and the identity the user expected, after observing the comment on the intended PR. The pure function requires both; a marker posted by a coordinator does not verify the reviewer's identity. A configured permission or enabled setting is not proof. Reading the PR, associating the marker with the family and calling the function before setup writes are advisory (agent judgment); the function enforces the supplied evidence check.

## Adoption

Where the repository has not adopted it, ask the user once whether to add that line (`setup` writes it) before posting. It grants no authority to merge, which stays with the owner unless auto-merge is on ([merge-check.md](merge-check.md) "Auto-merge").
