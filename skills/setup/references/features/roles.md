# Feature: roles (user scope)

Needs: the agent scan (`scan.md`), asked as its own consent; declining it ends the roles and posting steps. If `roles` is never run the judge is `host`. Every question uses neutral Yes and No (or the listed choices) with none preselected, as `interview.md` says. Roles, the judge and posting grant nothing by themselves; the section is never an access or posting right. Asking is advisory (agent judgment); `## Assignment matrix` and `## Review posting` are read strictly by their readers, and an unreadable section falls back to the routing rule.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals, explicit yes; fallback only as stated there (advisory, agent judgment).

Roles and the judge live only in the assignment matrix ([../matrix.md](../matrix.md), part of `/setup delegation`); `## Agent roles` is never read or written (owner decision, 13/11/2026).
Setup passes `--judge host`, and the roles answers become each helper's `roles`, written only after the matrix's own save question (enforcer: `matrix_setup.py`).
Start from the lines `matrix_setup.py show` prints, shown before the helper question (none preselected): a re-picked helper keeps its values, an unpicked one loses its line, and a helper new to the matrix gets `levels 1-5` for the user to edit. With old sections and no matrix, run `matrix_setup.py migrate` first, as matrix.md says. Once `decision-matrix.json` routes (`decision_matrix.py summary` prints `source=matrix`), a role is the candidate list of its row (`review.code`, `review.security`, `review.docs`, `review.ui`, `plan`, `advisor`, `advisor.goal`): change it through matrix.md "Decision matrix", not the assignment matrix line, which routing no longer reads while the file matches it.

## Judge

Setup no longer asks who judges evidence. The judge is the small model of your current AI app, and `judge.py` only checks its answer on your machine; it makes no network call. Jev (TypeSafe) was retired on 26/11/2026.
A matrix's existing `Judge:` line stays valid and both values (`jev`, `host`) mean the host model; `matrix_setup.py --judge` still takes either; setup writes `host`, and a line that says `jev` stays until the matrix is saved again.
The optional `typesafe-ai` skill is a companion for the user's own projects and is no part of this path. Deterministic rules and explicit choices precede a bounded judge question. Receipts hold the answer and an identifier, never the criterion text.

Ask a separate question: "Let your AI provider review your saved instructions during setup checks?"
Yes: Save the instruction-check opt-in and today's date. Send selected lines from files telling AI how to behave, excluding secret/path matches, to the small host model under that provider’s retention.
No: Record off; the agent assesses those items itself. Ask later.
Undo: Set Instruction check to off through setup.
Choices: "Yes, allow instruction-line checks" / "No, keep those checks off".

Say it sees the text of your private instruction files, apart from lines that look like secrets or machine paths, which are dropped; instruction checking uses the small host model, under the host provider's retention; judge grading is optional and the agent grades those items itself without it.
A yes does not follow from any other answer. After conversion use `settings_setup.py set instruction_check` with `enabled` and today's ISO date, following [core.md](../core.md). On a legacy install record `- Instruction check: on (<DD/MM/YYYY>)` under `## Instruction check`; no records `off`. An old `## Route judgment` is not read; `matrix_setup.py migrate` moves it (matrix.md).

## Roles

Show the exact matrix lines first, then ask: "Save which AI helpers review code, check safety and watch project progress?"
Yes: Carry the shown roles into the assignment matrix preview; the matrix's save question writes them in local host.md. Saving sends nothing; later tasks use the selected helpers’ providers. This grants no access or posting rights.
No: Leave assignments unchanged; ask later.
Undo: Restore or change these role lines through setup.
Choices: "Yes, save these assignments" / "No, keep current assignments".
When no matrix is set, offer the recommended assignment first (`matrix_setup.py recommend`, as matrix.md says).

On No, or when it has nothing to recommend, ask the roles as matrix.md's per-role multiple-choice questions among the chosen helpers plus "None" (`code-review`, `security-review`, `navigator`, `advisor`, then `ui-review`, `docs-review` and `plan` in a second call; one helper per role), recommending a family other than the coordinator's from `matrix_setup.py choices` (for `plan`, the strongest planning model, any family).

Then show one matrix line per helper with its roles, preview, ask and apply as [../matrix.md](../matrix.md) says. The family that codes and the family that reviews should differ (highly recommended, not forced).

## Review posting

Explain pull requests as proposals to add code changes. Per family, one at a time, show the exact setup step before any write and ask: "Set up this AI helper to post its own review comments on this repository’s pull requests?"
Yes: Apply the exact shown permission or approved credential injection, and record the posting state as unverified. A posting check sends the review to GitHub; permission alone proves no successful post.
No: Leave posting setup unchanged; ask later.
Undo: Revoke the injected permission or remembered rule and update the posting record.
Choices: "Yes, set up review posting" / "No, leave posting unchanged".
A review run posts its own comment when it can; otherwise it returns the comment with `cannot-post: <reason>` and the coordinator relays once, a counted fallback, never the steady state. `post_review.py` is the one posting path (the repository comes from the checkout's remote, only `gh pr comment` and `gh pr view` run).
- Codex: a fine-grained GitHub token limited to this one repository with an expiry, supplied through the credential injection the user approves; the plugin never reads, stores or searches for it. State the residual risk: a token with pull-request write can also approve, dismiss, close and edit the body, and a reviewer reads attacker-controlled text, so the wrapper is the only intended path. If the sandbox already reads the user's `gh` login, that is used instead.
- Antigravity: allow-rules in its own `~/.gemini/antigravity-cli/settings.json`, written only by `python3 -I <this skill folder>/scripts/agy_rules_setup.py` (owner decision, 28/11/2026: setup sets them up when it sets Antigravity up as a reviewer). No shell, no write command, no wildcard.
  - Offer each item with its own neutral question, "Let Antigravity run `<rule>` without asking?", from the closed list: `posting` (`command(python3 -I <this install's post_review.py>)`, never `gh` itself) and the read-only git prefixes a reviewer needs: `git-show`, `git-diff`, `git-log`, `git-rev-parse`, `git-merge-base`, `git-ls-files`, `git-blame`, `git-grep`.
  - `posting` also removes `post_review.py` rules that point to no script of this install, the case `/setup doctor` reports as `antigravity posting rule: warn`. Say that a prefix rule allows any arguments: `git diff --output=<file>` and `git log --output=<file>` can write a file.
  - Run `agy_rules_setup.py preview --rule <name> ...` with the items the user said yes to and show its output (only those rules and a count of the others). Ask "Save these Antigravity allow-rules?"; on a yes run `apply --digest <digest> --yes`, which keeps a backup and refuses a changed file or a preview older than an hour. Record the posting state as `unverified` like every family.
  - Reviews never run on the `agybird` desktop transport (owner decision 09/12/2026); the coordinator relays only when posting fails.

After conversion use `settings_setup.py set review_posting`, updating the family's state and checked date and retaining other families. On a legacy install record `- <family>: unverified` in `## Review posting`; `yes` is written only after the coordinator sees that family's own marker on a pull request from the expected identity, and enabling a setting does not count. Before `yes`, no family's posting is promised.

Then ask [the security fallback](../security-fallback.md).
