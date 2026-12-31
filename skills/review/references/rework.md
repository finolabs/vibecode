# Rework rounds

Read this when a review round ends with blocking findings. See [convergence.md](convergence.md) for dispositions and the checkpoint for a single invariant.

Read attempts from the pull request's comments: an attempt is a counted marker of one kind (an unedited first-line `fnl-review` marker by an author with write access; an `APPROVE` that does not rule the open ids is no attempt), in creation order. A `REWORK` carries its blocking count (`<!-- fnl-review-blocking <n> -->`, [routing-and-posting.md](routing-and-posting.md) "Post").

**Stop.** A kind stops when its last two attempts are both `REWORK` and either count is unknown or the later one is not lower, or when a third attempt at one head is still `REWORK`, whatever came before it. A `REWORK` after an `APPROVE` starts a new trend. The checkpoint is `<kind>:<comment id>` of the attempt that fired it. Enforcer: `review_route.py`, `merge_check.py`.

- `review_route.py --pr <n> --repo <owner/name>` prints `stop: <kind> attempt <i> <count> blocking, attempt <j> <count> blocking checkpoint=<kind>:<comment id>` (`unknown` for an unreadable count), routes nothing and exits 1. After it, one advisory line names the `/advisor goal` proportion check (`coding-router` "Over signals"); the host runs it by judgment.
- `merge_check.py` prints the same text as `stop due: ...` in every deciding mode, for the first stop at the current head of each kind reviewed on the pull request, required or not, even after a later approval. It never changes the verdict, the exit status or auto-merge.
- Only a new head clears a stop.

**Ceiling.** `rework_limit` in the `reviews` area of the machine settings (`Rework limit` under `## Reviews` before conversion) (default 4, range 2 to 4; a recorded value is unchanged) is a separate ceiling: the number of distinct heads with a counted `REWORK` across kinds. At the limit, `review_route.py` prints `round cap: <count>/<limit> checkpoint=<kind>:<comment id>`, the latest counted `REWORK`, then the same advisory line naming the `/advisor goal` proportion check, and exits 1; a blocked merge at or above it prints `checkpoint due: <count>/<limit>`.

**Continue.** Give the owner the stopped kinds, their counts and each remaining blocking finding with its evidence. Continue only after the owner settles the scope by restricting the review to the delta or raising the bar for what blocks, then route with `--owner-scope delta` or `--owner-scope bar` and one `--checkpoint <kind>:<comment id>` per stop and ceiling the decision covers; the route line of a kind whose current stop a named checkpoint lifted ends in `-scope=delta` or `-scope=bar` (every line when it lifted the ceiling), and a checkpoint that names no current stop or ceiling changes no line. A stop or ceiling no `--checkpoint` names still holds. The continuation records nothing, and a later stall fires a new checkpoint.

During a live `afk` lease, this hand-off goes through `afk` "Decide" instead of waiting for the owner.

**Legacy reports.** A `REWORK` with no readable count line or blocker ids leaves its findings unresolved: `post_review.py` refuses every later report of that kind and `merge_check.py` counts no later `APPROVE` until the owner reconciles it on the pull request with an unedited comment whose first line is `<!-- fnl-review-reconcile source=<comment id> blocking=<n> -->`, followed by `- B1: <finding>` to `- B<n>: <finding>`, one per blocker (n 1 to 99). The reconciliation numbers the findings; the next report rules on them, and it counts only for reports posted after it, so an earlier `APPROVE` stays uncounted. Two reconciliations of one source that assign any id a different finding leave it unresolved. Only the owner writes it: the scripts count it only from an author with the repository's admin role, never from write access alone, and check the format; a process running as the owner's login is outside what they can tell apart (trust boundary H).

`ledger.py finish` requires a `--reason` when recording more rounds than the limit.

## Cross-cutting findings

A finding is cross-cutting when its invariant is shared by code outside the diff. Enforcer: reviewer and coordinator judgment (advisory); the review gate still blocks as usual, `brief_check.py` checks no field, and no remote issue is opened without separate authority.

In the first round, the coordinator:

1. Opens one local work item: the shared boundary, the known consumers, an owner, the ordering against other work and a link to the finding. In `auto`, use a decision note for the coordinator's record and delegate any task-list edit. The item and the finding link each other, and the finding's disposition in the brief or report links the item.
2. Reuses that item on a repeated sighting, adding the new consumer and link instead of opening another. The round count, stop and checkpoint above are unchanged.
3. Keeps a pull request that introduces or worsens the defect blocked (`REWORK`) until the shared fix lands and is verified, or the pull request removes its dependency on the boundary and the gate approves that head. A finding the pull request only exposes, or that stays inside one changed consumer, follows [Findings](code.md#findings). Splitting is not a waiver.

Examples (synthetic):

- **Shared finding.** `[HIGH] hooks/a.sh:12` — the launch form of the new hook A resolves the interpreter through `PATH`. Cross-cutting: invariant "hooks never resolve interpreters through `PATH`"; evidence: this diff adds the line; siblings: hook B and hook C use the same form; the pull request introduces it for A. The coordinator opens one item (boundary: hook launch form; consumers: A, B, C; owner: the platform lane; order: before A merges; link: the finding). A stays `REWORK` until the shared fix lands or A drops the form; B and C are not patched in this pull request.
- **PR-local finding.** `[MEDIUM] cli/export.py:40` — the new export writes without checking the target is a regular file. No other code writes through this path, so it is not cross-cutting: it stays in the pull request and takes the usual disposition.
- **Repeated sighting.** A later pull request adds hook D with the same launch form. The reviewer labels it `cross-cutting` and points to the existing item; the coordinator adds D and the finding link to it instead of opening a second item. D stays blocked while it introduces the form and the item is open; the round count is unchanged.
