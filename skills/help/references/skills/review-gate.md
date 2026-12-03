# review-gate

Typed by the user, or loaded by the agent when the task matches.

**What it does.** Gates work on an independent code review: after each user story or increment, and before every pull request merges, where the reviews its changed files need are posted on the pull request: a code and a security review for code and instruction files, one docs review for a docs-only change, and a UI review beside them for UI files. Every finding gets a disposition, and every runtime fix gets a regression test.

**When to use it.** A story is committed, a pull request is about to merge, review findings arrive and need a disposition, or you are deciding whether a fix needs re-review.

**Type:** Claude Code `/finolabs-vibecode:review-gate` or `/review-gate`; Codex `$review-gate`; Antigravity `/review-gate`.

## Tips

- The reviewer is a fresh context, preferably another model family; `review_route.py` picks it from local state.
- Each review's second line names its family (`Reviewer: <family> model=<model>`), and its dispatch is finished `accepted` with `--head` and one `--review-url` per comment it posted: `merge_check.py --independent` counts a marker only when a dispatch of the family it names recorded that marker's own comment (same-family fallback markers too, inside and outside a lease), never the family routing would pick now.
- A higher model may review a lower model of its own family: Opus a change Sonnet wrote, Fable or Mythos a change Opus wrote, Astra a change Sol wrote. A session then records its model with `ledger.py bind-head --model <model id>`. Reviews still go to another family by default: ask for the higher model when you want it. On Claude Code, Fable is used only for hard work (levels 4 and 5) and Mythos only for the hardest (level 5).
- A finding blocks if it breaks an acceptance criterion, a constitution principle or a scoped rule, or is a regression. Security CRITICAL, HIGH and NEEDS-VALIDATION always block. Other findings go under `### Deferrable`; a review with only Deferrable findings approves.
- A push after a review makes that review stale, unless it only merged the base branch and changed nothing of the pull request: then `merge_check.py` counts the earlier review once hosted checks pass on the new head. Keeping both sides' `CHANGELOG.md` entries is fine; any other edit in the merge, or a code file both sides changed, needs a new review. The reviewers cover the delta and its impact set, confirm closure of earlier findings and post for the new head.
- `merge_check.py` exits 0 when the merge may go ahead, 1 when something blocks it and 2 when it cannot tell.
- Rework briefs give every finding a disposition, with at most five fix-now items by default. Revert or narrow a mechanism added in an earlier round when a finding is inside it.
- Route with `review_route.py --pr <n> --repo <owner/name>` to stop at the `Rework limit` (default 2). A blocked merge then shows `checkpoint due` and routing resumes when the owner sets `--owner-scope delta` or `--owner-scope bar`. The `coding-router` Checkpoint separately stops a third patch of the same invariant.
- Reviews can route to Codex, Antigravity (through the `agybird` desktop app, which posts its own markers with `post_review.py --body-stdin` under the `Turbo` or `Auto` preset; a relay is only the fallback) or ZCode; outside an away lease a same-family security review counts when you recorded that fallback in `/setup roles` or when you approve it for that pull request.
- A relayed review is posted with `post_review.py`'s relay options, so the relay is counted on the `/status` dashboard (metadata only, with metrics consent).
- Auto-merge (`/setup auto-merge`, off by default, at user or project scope; project wins): `merge_check.py --auto-merge` prints `AUTO-MERGE OK` when the check passes from that repository's checkout with independent reviews or the recorded fallback, at least one hosted check concluding `SUCCESS`, the complete changed-file list and the setting on, and then the coordinator or the authoring session merges without asking, records the merge with `auto_merge.py record` and posts one line. Every pull request that passes is eligible; your host's own permission prompts still apply.
- After a merge on your go, the session that merged runs `auto_merge.py merged --repo <owner/name> --pr <n>` from that repository's checkout. With metrics consent it records the merge (`via=owner`, as reported, nothing looked up), the merge check records its outcome (passed or the block reasons, review kinds and mode) and `auto_merge.py record` records `via=auto`, for the `/status` dashboard; metadata only, and only from a checkout whose origin is `--repo`.
- `merge_check.py --kinds` prints the kinds a pull request needs and why; the agent may add a kind with the router line's `add=`, never remove one. A change confined to root documents, version bumps, catalog pins or post-release records gets one docs review.
