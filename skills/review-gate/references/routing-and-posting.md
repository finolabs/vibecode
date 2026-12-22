# Routing and posting interface

If role or posting settings need diagnosis, see [Host sections](routing-diagnostics.md#host-sections).

## Route

```text
python3 -I <skill folder>/scripts/review_route.py --base <base ref> [--kind <kinds>] [--lane] [--security-trigger] [--level <1-5>] [--coordinator <family>] [--pr <n> --repo <owner/name> [--owner-scope delta|bar --checkpoint <kind>:<comment id> ...]]
```

Enforcer: `review_route.py`. Run in the checkout being reviewed with the reviewed base ref. `--kind` takes one of `code`, `security`, `docs` and `ui`, a comma list of them, or `both` (code and security, the default): pass every kind `merge_check.py --kinds` prints in one call, such as `--kind code,security,ui`, and `--level` with the reviewed work's level (advisory, agent judgment). Separate calls can name different families for one fallback, and without a level no review stays with a higher model of the author's family. A head is bound to a family in the local ledger in one of two ways: the coordinator finishes an implementation dispatch with `ledger.py finish <id> --head <head SHA>` (the family is copied from the start record), or the session that committed runs `ledger.py bind-head --agent <agent> --model <full model id>` in its checkout after its last commit (a desktop or local task session, which has no dispatch). The router checks local Git objects for `base..HEAD`, including packed objects and linked worktrees. It runs the [review carry walk](merge-check.md#review-carry) for authorship even before the first review. Verified base merges at the top contribute no bindings or trailers. The first head below them must be bound, or the current head must be bound if none qualify. Each counted commit except a merge commit needs at least one `Co-Authored-By` trailer, and every counted co-author line must be a recognized trailer of a family bound to a counted commit, so a pull request that two families wrote routes away from both, except to a higher model that holds the review's role ("Selection" below). Claude model suffixes are accepted. Missing base, an unbound head, missing trailers or a trailer of a family with no binding in the range exit 2: no reviewer is picked from untrusted trailers alone. Old task or project labels are insufficient (docs/specs/routing-resolver.md).

For PR routing, use `--pr <n> --repo <owner/name>` and a full `--base` SHA from the worktree at the PR head. The router reads [review stops and the round cap](rework.md) through `gh` and exits 2 if it cannot establish the count, including when the comment page is full.

Before briefing a review of a later head, run `review_route.py --kind <kinds> --pr <n> --repo <owner/name> --rounds` in the checkout. It routes nothing and prints, per kind, `round <kind>: next=<round> latest=<head> count=<blocking> baseline=<sha|none> base=<sha|none> scope=narrowed|whole:<reason>`, then one `open <kind>: <comment id>#B<k> <comment URL>` line per open earlier finding and one `unresolved <kind>: ...` line per report that needs the owner's reconciliation ([rework.md](rework.md)). Add `--diff --full` to print the complete delta of each narrowed kind (`delta <kind>: <baseline>..<head>`, then one `git diff --find-renames --function-context` between the two heads). It exits 0 when everything could be read, else 2. Copy the scope and open findings into the brief ([convergence.md](convergence.md)).

Refresh due quota readings via `delegate` before routing (advisory, agent judgment). Before routing to an author family, run `quota_probe.py read --family <family>` for each other present family. `merge_check.py` uses live evidence and starts no reading. The user's quota statement wins (advisory, agent judgment). If a role, quota or fallback is disputed, read [Routing diagnostics](routing-diagnostics.md).

Selection, for each kind: try a valid independent assignment, then reachable independent families with quota in resolver order (posting `yes` breaks fallback ties). Only when every cross-family candidate for that kind and level is unreachable or out of quota, try the author family's qualifying higher-model role pin ([reviewers.md](reviewers.md) "Who reviews"). Otherwise one available author family must cover all kinds that stay with the authors, including higher-model reviews. Its reachable install must cover `--level` and have quota (docs and UI count as code here). If none can, presence is unknown, or no family is available, the router exits 2 with an error and no route.

One `family form reason` line per kind in code, security, docs, ui order. Forms are `agent` for Claude and `headless` for Codex, ZCode and Antigravity (`agy -p` with a named model). Reasons start with `assigned`, `assigned-higher-model`, `capability` or `same-family`; `-one-run-two-comments` and `-one-run-three-comments` describe one run that posts one comment per kind, and the rows end with one `dispatch <family> review-kind=<kinds>` line per such run. An `assigned-higher-model` line goes on with the run it stands for, `<install> <model> effort=<effort>`: dispatch exactly that, in a fresh context (advisory, agent judgment). `--kind docs` and `--kind ui` print one line for that kind's role owner, else the code route; `--lane` is an alias of `--kind docs`. With `--pr`, a draft pull request routes nothing: the one line `draft: ...` and exit 1. `subagent <family> model=<id>` picks an in-session review. See Review assignment exceptions in the delegate route guide. A counted owner exception at the current head (merge-check.md "Owner exceptions") takes its kind to the family it names, only where the route would otherwise stay with the authors or find no family; the reason is `owner-exception-<comment id>`, an author family included. Exit 0 means routed; exit 1 with `--security-trigger` and `same-family` means stop for the user's decision; exit 2 means invalid input or unavailable evidence. Do not dispatch after exits 1 or 2 (advisory, agent judgment).

`merge_check.py --kinds` lists needed kinds. Running it before routing is advisory. A `dispatch <family> review-kind=<kinds>` line combines the named kinds in one run, with one comment per kind (review-scope.md I6). Run the printed higher-model tuple or the lead kind’s `route_pick.py pick` tuple (security, else code, else docs). Without a shared dispatch line, route each kind separately. UI, host subagent and owner-exception reviews run separately.

Record the requested review kinds with `ledger.py start --kind review --review-kind <kinds> --author <family>` at the reviewed level: one kind, or for a shared run the `review-kind=` value of its `dispatch` line (`both` stays code and security). The ledger refuses a list the route does not share, checks the review assignment and the install and model for the lead kind before writing, and records the kinds as the start's `review_kinds`. For a review in a separate worktree, pass that worktree as `--checkout <path>` on the start so `tidy` can match its instance at cleanup (advisory, agent judgment).

## Packet

Enforcer: `review_route.build_packet(checkout, base, head, criteria, decisions, known_consumers)`. Call when briefing. It resolves full OIDs and computes per-file additions/removals, binary changes and mode changes from local Git trees and blobs. This is the local-object equivalent of the packet's `git diff --stat`; it runs no subprocess. Unsupported or oversized objects fail closed. The return value contains `base`, `head`, `diff_stat`, `known_consumers`, `acceptance_criteria` and `decisions`. Criteria, decisions and starting consumers come from the coordinator, never inferred by the script. Keep it in the review brief; no packet content enters an event or receipt (advisory, agent judgment).

Add test results, requested coverage, the hard budget and the triggered security-audit requirement before dispatch. Follow the `handoff` brief template for `## Proportion` and `## Out of scope` ([convergence.md](convergence.md)). Use one-shot runs (`codex exec review --ephemeral`, `claude -p --no-session-persistence`). A re-review on the new head carries `Round:`, its scope (`Scope: whole (<reason>)`, or `Reviewed head:`, `Shared base:` and `## Delta` from `--rounds --diff --full`) and `## Earlier findings` with every open id (advisory, agent judgment; `brief_check.py` checks the fields). Reading that diff and tracing its consumers remain the reviewer's work.

## Post

Enforcer: `post_review.py`. In the authorized checkout:

```text
python3 -I <skill folder>/scripts/post_review.py 31
```

This creates an owner-only run folder under the canonical data root and an empty `body.md`, and prints that absolute filename. Fill the created file with the finished report. A read-only reviewer that cannot create or fill the file returns `cannot-post: no-permission` with its report; do not broaden its tools silently (advisory, agent judgment). Then:

```text
python3 -I <skill folder>/scripts/post_review.py 31 --body-file <created body.md>
```

Only the PR number is positional. Options: `--body-file`, `--body-stdin`, `--body-brief`, the three relay options and `--dispatch <id>`. The script derives the repository from the checkout's `origin` GitHub remote; `--repo`, `--web`, `--edit-last` and abbreviated flags are rejected. GitHub SSH and HTTPS remotes are accepted; other hosts and credential-bearing URLs are refused. See [Posting safeguards](posting-safeguards.md) if diagnosing remote or sandbox refusal.

The body must be a regular owner-only file, at most 64 KiB, inside its private run folder. Descriptor traversal refuses symlinks and resolved-path escapes. Its exact first line must be:

```text
<!-- fnl-review kind=code head=0123456789abcdef0123456789abcdef01234567 verdict=APPROVE -->
```

`kind` is `code`, `security`, `docs` or `ui`, the head is forty hex digits, and the verdict is `APPROVE` or `REWORK`; `post_review.py` refuses the retired ` lane=yes` suffix and a relayed `kind=docs` or `kind=ui` comment (the relay receipt records code and security only).

One report may carry several kinds (`docs/specs/review-scope.md` I6): every line that is exactly a review marker starts the next comment, so a code, security and docs report posts as one comment per kind, each starting with its own marker, all at one head. Kinds may not repeat, a `kind=ui` report and a relay post alone, and every comment is checked, round rulings included per kind, before the first is posted. A review under an owner exception (`exception=` on the second line) posts its one kind alone. Each comment counts as posted only once the pull request shows it unedited, under the login the host CLI reports (`gh api user`) and with the comment id its write returned (when the write prints no id, the unedited comment under that login with exactly that text); a matching comment from another account never counts, and without that login nothing is posted. Two runs of one draft never post at once: the second is refused while the first holds the draft. Before each later comment the script reconciles it with the latest read, skipping it when it is already there, and checks it again against that head and round history. When it stops part way, it prints which kinds were posted, which one was sent but not verified, and which were not posted, and keeps the draft: rerun the same command, which skips every comment the pull request already holds, so none is posted twice. In worker mode (the dispatch's own id), or with `--dispatch <id>`, `post_review.py` refuses a marker whose own kind the review dispatch was not routed for (a code-routed dispatch posts no docs marker; a malformed kind list refuses every marker) and, for a dispatch started under an owner exception, any marker that does not name that exception; a coordinator posting without a dispatch id is not checked for routed kinds here, and `merge_check.py --independent` is then the enforcer. Beyond that first line only the review-round structure is read:

```text
<!-- fnl-review kind=code head=<head> verdict=REWORK -->
Reviewer: <family> model=<model>
<!-- fnl-review-blocking 2 -->
### Earlier findings
- <comment id>#B1: not fixed; High; blocking; <evidence at the reviewed head>
### Blocking findings
- B1: <finding>
- B2: <finding>
### Deferrable
- <finding>
```

- A `REWORK` has the count line (1 to 99) as its third line and lists exactly `- B1: <finding>` to `- B<n>: <finding>` under `### Blocking findings`, a still-blocking earlier finding included, so its count is at least the number of earlier findings it rules blocking; every top-level list item there (up to three leading spaces, any marker, a tab after the marker) must be such a numbered, non-empty finding written at the start of its line; detail nested under a finding is not an item. An `APPROVE` has no count line and no list item under `### Blocking findings` (write `None.` as plain text if you keep the heading).
- For a code or security part, add `part=i/n` to the reviewer line. A same-head retry rules on the earlier findings of its own part and on open findings from earlier heads. Open findings from sibling parts stay with those parts.
- `### Earlier findings` has one ruling per open earlier id of the kind on this pull request (`--rounds` lists them), as `- <comment id>#B<k>: <ruling>; <severity>; <disposition>; <evidence>`: ruling `fixed`, `not fixed`, `partly fixed`, or `does not hold` on a same-head retry; severity `Critical`, `High`, `Medium` or `Low`; disposition `blocking` or `deferrable`. With no open id the section may be left out. An id ruled `not fixed` or `partly fixed` with `blocking` stays open, so the next report rules on it again; an `APPROVE` may not rule one that way.
- `post_review.py` reads the pull request's comments and its commenters' write access, and refuses (exit 2, `refused: <fixed reason>`) a malformed count line or id list, a ruling set that is not exactly the open ids (wrong, duplicate, extra or missing ids, an invalid ruling, or `does not hold` at another head), 100 or more comments, and any report of a kind with an unreconciled legacy `REWORK` ([rework.md](rework.md)).

Whether a ruling is right is reviewer judgment (advisory). A comment in a public repository is public. Keep report content out of telemetry (advisory, agent judgment).

Exit 0 means prepared or observed posted; exit 1 prints exactly `cannot-post: no-cli|no-network|no-auth|no-permission|other`, choosing one reason; exit 2 refuses invalid input. After an uncertain post, do not retry automatically: inspect the PR first (advisory, agent judgment). The wrapper stores no token, host setting or event; its only receipt is the relay receipt below. After observing a successful post, it deletes that run's `body.md` and folder. Failed or unobserved posts retain the private draft for manual inspection and deletion; there is no automatic retry. The draft is report content, not a metadata receipt. `posting_verified` requires explicit unedited-comment evidence and rejects a second-line relay attribution, including when reviewer and coordinator share a login.

Enforcer: the coordinator’s relay policy (advisory, agent judgment for reporting once); `post_review.py` and the metrics schema for the relay receipt. On every relay, pass `--relay-reviewer FAMILY --relayed-by FAMILY --relay-authority standing-code|lease-security|owner-pr` with the body path written out ([relay-and-posting-setup.md](relay-and-posting-setup.md) "Relay"); after the observed post the wrapper leaves one relay receipt through `record.py`, only with metrics consent. A cannot-post report may be relayed only once per run when the repository's existing approval authorizes that kind of relay. Explain the exact missing capability and the `setup` repair to the user. Relay never verifies the reviewer's own posting identity and never becomes the normal path. The wrapper grants no posting or relay authority; posting requires the Agent skills posting clause and approved host permissions. Relay requires separate approval.
