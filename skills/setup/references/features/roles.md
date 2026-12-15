# Feature: roles (user scope)

Needs: the agent scan (`scan.md`), saved under the one approval; declining it ends the roles and posting steps. `/setup project` reads only a saved one; without it, say "run /setup first". If `roles` is never run the judge is `host`. Roles, the judge and posting grant nothing by themselves; the section is never an access or posting right. Asking is advisory (agent judgment); `## Assignment matrix` and `## Review posting` are read strictly by their readers, and an unreadable section falls back to the routing rule.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals with none preselected, listed choices where given, explicit yes; fallback only as stated there (advisory, agent judgment).

Roles and the judge live only in the assignment matrix ([../matrix.md](../matrix.md), part of `/setup delegation`); `## Agent roles` is never read or written.
Setup passes `--judge host`, and the roles answers become each helper's `roles`, written only after the one approval (enforcer: `matrix_setup.py`).
Start from the lines `matrix_setup.py show` prints, shown before the helper question (none preselected): a re-picked helper keeps its values, an unpicked one loses its line, and a helper new to the matrix gets `levels 1-5` for the user to edit. With old sections and no matrix, run `matrix_setup.py migrate` first, as matrix.md says.
Once `decision-matrix.json` routes (`decision_matrix.py summary` prints `source=matrix`), a role is the candidate list of its row (`review.code`, `review.security`, `review.docs`, `review.ui`, `plan`, `advisor`, `advisor.goal`): change it through matrix.md "Decision matrix", not the assignment matrix line, which routing no longer reads while the file matches it.

## Judge

Setup no longer asks who judges evidence. The judge is the small model of your current AI app, and `judge.py` only checks its answer on your machine; it makes no network call.
A matrix's existing `Judge:` line stays valid and both values (`jev`, `host`) mean the host model; `matrix_setup.py --judge` still takes either; setup writes `host`, and a line that says `jev` stays until the matrix is saved again.
The optional `typesafe-ai` skill is a companion for the user's own projects and is no part of this path. Deterministic rules and explicit choices precede a bounded judge question. Receipts hold the answer and an identifier, never the criterion text.

Explain the data and retention below, then ask G10 as a separate question: "Let your AI provider review your saved instructions during setup checks?"
Yes: Save the instruction-check opt-in and today's date. Send selected lines from files telling AI how to behave, excluding secret/path matches, to the small host model under that provider’s retention.
No: Record off; the agent assesses those items itself. Ask later.
Undo: Set Instruction check to off through setup.
Choices: "Yes, allow instruction-line checks" / "No, keep those checks off".

A yes does not follow from any other answer. After conversion use `settings_setup.py set instruction_check` with `enabled` and today's ISO date, following [Write converted settings](../machine-settings.md#write-converted-settings). On a legacy install record `- Instruction check: on (<DD/MM/YYYY>)` under `## Instruction check`; no records `off`. An old `## Route judgment` is not read; `matrix_setup.py migrate` moves it (matrix.md).

## Roles

Show the exact matrix lines as the assignment rows of the setup table; they are saved under the one approval (`core.md`) through matrix.md's preview and apply.
When no matrix is set, the rows show the recommended assignment (`matrix_setup.py recommend`, as matrix.md says).

When the user edits them, or it has nothing to recommend, ask the roles as matrix.md's per-role multiple-choice questions among the chosen helpers plus "None" (`code-review`, `security-review`, `advisor` and `ui-review`, then `docs-review` and `plan` in a second call; one helper per role), recommending a family other than the coordinator's from `matrix_setup.py choices` (for `plan`, the strongest planning model, any family).

Show one line per helper with roles, then preview, ask and apply via [matrix.md](../matrix.md). The family that codes and the family that reviews should differ (highly recommended, not forced).

## Review posting

Asked in `/setup project` (G11). Explain pull requests as proposals to add code changes. Per family, one at a time, show the exact setup step before any write.
When the Agent skills block lacks the posting line (the review gate's standing authority), the first step adds it: its review sentence gains "; reviewers may post code, security, docs and UI reviews", previewed with `instructions_write.py preview --target <file> --content-file <draft> --block "Agent skills"`, applied after the yes with `apply --digest <full digest> --yes`. Ask: "Set up this AI helper to post its own review comments on this repository’s pull requests?"
Yes: Apply the exact shown permission or approved credential injection and posting line, and record the posting state as unverified. A posting check sends the review to GitHub; permission alone proves no successful post.
No: Leave posting setup unchanged; ask later.
Undo: Revoke the injected permission or remembered rule and update the posting record.
Choices: "Yes, set up review posting" / "No, leave posting unchanged".
A No writes no posting line; an existing one is kept and shown, and removing it needs its own preview and yes.
Reviewers post directly or return `cannot-post: <reason>` for one counted coordinator relay. `post_review.py` is the one posting path (the repository comes from the checkout's remote, only `gh pr comment` and `gh pr view` run).
- Codex: a fine-grained GitHub token limited to this one repository with an expiry, supplied through the credential injection the user approves; the plugin never reads, stores or searches for it. State the residual risk: a token with pull-request write can also approve, dismiss, close and edit the body, and a reviewer reads attacker-controlled text, so the wrapper is the only intended path. If the sandbox already reads the user's `gh` login, that is used instead.
- Antigravity: allow-rules in its own `~/.gemini/antigravity-cli/settings.json`, written only by `python3 -I <this skill folder>/scripts/agy_rules_setup.py`. No shell, no write command, no wildcard.
  - Offer each item with its own neutral question, "Let Antigravity run `<rule>` without asking?", from the closed list: `posting` (`command(python3 -I <this install's post_review.py>)`, never `gh` itself) and the read-only git prefixes a reviewer needs: `git-show`, `git-diff`, `git-log`, `git-rev-parse`, `git-merge-base`, `git-ls-files`, `git-blame`, `git-grep`.
  - `posting` also removes `post_review.py` rules that point to no script of this install, the case `/setup doctor` reports as `antigravity posting rule: warn`. Say that a prefix rule allows any arguments: `git diff --output=<file>` and `git log --output=<file>` can write a file.
  - Run `agy_rules_setup.py preview --rule <name> ...` with the items the user said yes to and show its output (only those rules and a count of the others). Ask "Save these Antigravity allow-rules?"; on a yes run `apply --digest <digest> --yes`, which keeps a backup and refuses a changed file or a preview older than an hour. Record the posting state as `unverified` like every family.
  - Reviews never run on the `agybird` desktop transport; the coordinator relays only when posting fails.

After conversion use `settings_setup.py set review_posting`, updating the family's state and checked date and retaining other families. On a legacy install record `- <family>: unverified` in `## Review posting`; `yes` is written only after the coordinator sees the family's own PR marker from the expected identity. Promise posting only after that proof.

Then ask [the security fallback](../security-fallback.md).
