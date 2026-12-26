# Feature: review-posting (project scope)

Needs: the agent scan (`scan.md`), saved under the one approval; declining it ends posting setup. `/setup project` reads only a saved scan. Without one, say "run /setup first".

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Follow [interview.md](../interview.md) for each approval in Advanced. The [Default setup](../default.md) covers the steps its screen shows with one yes, without a token.

Asked in `/setup project` (G11). Explain pull requests as proposals to add code changes. Per family, one at a time, show the exact setup step before any write.
The Agent skills posting clause is the review gate's standing authority to post. If absent, the first G11 approval adds it: its review sentence gains "; reviewers may post code, security, docs and UI reviews", previewed with `instructions_write.py preview --target <file> --content-file <draft> --block "Agent skills"`, applied after the yes with `apply --digest <full digest> --yes`. Ask: "Set up this AI helper to post its own review comments on this repository’s pull requests?"
Yes: Apply the exact shown permission or approved credential injection and posting line, and record the posting state as unverified. A posting check sends the review to GitHub; permission alone proves no successful post.
No: Leave posting setup unchanged; ask later.
Undo: Revoke the injected permission or remembered rule and update the posting record.
Choices: "Yes, set up review posting" / "No, leave posting unchanged".
A No writes no posting line; an existing one is kept and shown, and removing it needs its own preview and yes.
Reviewers post their own reviews, or return `cannot-post: <reason>`; nobody posts for another family. `post_review.py` is the one posting path (the repository comes from the checkout's remote, only `gh pr comment` and `gh pr view` run).
- Codex: a fine-grained GitHub token limited to this one repository with an expiry, supplied through the credential injection the user approves; the plugin never reads, stores or searches for it. State the residual risk: a token with pull-request write can also approve, dismiss, close and edit the body, and a reviewer reads attacker-controlled text, so the wrapper is the only intended path. If the sandbox already reads the user's `gh` login, that is used instead.
- Antigravity: allow-rules in its own `~/.gemini/antigravity-cli/settings.json`, written only by `python3 -I <this skill folder>/scripts/agy_rules_setup.py`. No shell, no write command, no wildcard.
  - Offer each item with its own neutral question, "Let Antigravity run `<rule>` without asking?", from the closed list: `posting` (`command(python3 -I <this install's post_review.py>)`, never `gh` itself) and the read-only git prefixes a reviewer needs: `git-show`, `git-diff`, `git-log`, `git-rev-parse`, `git-merge-base`, `git-ls-files`, `git-blame`, `git-grep`.
  - `posting` also removes `post_review.py` rules that point to no script of this install, the case `/setup doctor` reports as `antigravity posting rule: warn`. Say that a prefix rule allows any arguments: `git diff --output=<file>` and `git log --output=<file>` can write a file.
  - Run `agy_rules_setup.py preview --rule <name> ...` with the items the user said yes to and show its output (only those rules and a count of the others). Ask "Save these Antigravity allow-rules?"; on a yes run `apply --digest <digest> --yes`, which keeps a backup and refuses a changed file or a preview older than an hour. Record the posting state as `unverified` like every family.
  - Reviews never run on the `agybird` desktop transport.

After conversion use `settings_setup.py set review_posting`, updating the family's state and checked date and retaining other families. On a legacy install record `- <family>: unverified` in `## Review posting`; `yes` is written only after the coordinator sees the family's own PR marker from the expected identity. A family whose accepted review in the ledger has a posted comment also counts as `yes` wherever the state is shown, so never report it as `unverified`; a recorded `no` stays (script). Promise posting only after that proof.

Then ask G12, [the same-family security fallback](../security-fallback.md).
