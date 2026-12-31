# Pull requests

`post_review.py` bounds posting and `merge_check.py` checks evidence. The coordinator runs the merge check.

Merge needs one `APPROVE` comment per required kind (rule 7) on the head or carried under rule 2:
- a **code review** by the directly routed code reviewer;
- a **security review** by the directly routed security reviewer; with no security trigger it still reviews and lists the trust paths it checked;
- a **docs review** (`kind=docs`), alone, for a docs-only pull request, by the `docs-review` role's owner, else the code reviewer: see [Docs review](docs.md); and a **UI review** (`kind=ui`) ([UI pull request rules](ui/pull-request.md)) when UI files change, beside the others.

1. Each reviewer uses only `post_review.py`, one comment per routed kind, each with its own marker ([routing-and-posting.md](routing-and-posting.md); [posting-setup.md](posting-setup.md) "Posting path"). The comment's first line is a marker the merge check reads: `<!-- fnl-review kind=code|security|docs|ui head=<full head SHA> verdict=APPROVE|REWORK -->`.
2. A push stales reviews. Review and post on the new head: delta and impact set if `review_route.py --rounds` qualifies a baseline, else the whole change ([convergence.md](convergence.md)). A base merge `merge_check.py` proves neutral needs no review or binding and adds no author family. Bind the last commit before it. No carry for `--fallback-family` or authors without write access ([merge-check.md](merge-check.md) "Review carry").
3. A `REWORK` verdict closes only through a new `APPROVE` comment that rules on each of its open blocker ids: after fixes, or after the reviewer accepts the dispositions in [Findings](code.md#findings) recorded in a reply. A stalled kind stops for the owner ([rework.md](rework.md)).
4. **Merge check**: before a merge run `python3 -I <this skill's folder>/scripts/merge_check.py <number> --repo <owner/name>`; exit 0: go, 1: blocked, 2: cannot tell (by hand: [merge-check.md](merge-check.md)). Under a live lease use only `afk`'s merge gate; else ask the owner unless a light unit has `LIGHT UNIT MERGE OK` or a non-light one `AUTO-MERGE OK` (`--auto-merge`). Merge pinned to that SHA, then this skill's `scripts/worktree_sweep.py list` (`commit-messages` "Branches"; advisory, agent judgment). After an owner-go merge: `auto_merge.py merged` (merge-check.md "Metrics").
5. **Batching**: several pull requests waiting at once share one packet and one pass per reviewer, one comment each, bound to its own head ([merge-check.md](merge-check.md) "Batching").
6. **Without the plugin's agents**: [merge-check.md](merge-check.md) "Other reviewers".
7. **Review kinds**: the script decides the floor, never an agent: `merge_check.py <number> --repo <owner/name> --kinds` prints them and why. Instruction files count as code; an unclassified file needs code and security. The agent may add kinds with the router marker's `add=` suffix, never remove one. Route them in one call: `review_route.py --base <base ref> --kind <kind>,<kind> --level <1-5>`. Classes: [merge-check.md](merge-check.md) "Review kinds".

## Cannot post
A reviewer that cannot post returns its report with `cannot-post: <reason>`. The coordinator follows [posting-setup.md](posting-setup.md#a-run-that-ends-without-its-post); nobody posts it for another family.
The agent context file's Agent skills clause “reviewers may post code, security, docs and UI reviews” grants standing authority to post. “Pull requests follow `review`” with finolabs-vibecode in that section only adopts the gate. Merge authority comes separately from the owner's go, auto-merge, or `LIGHT UNIT MERGE OK` at a light unit's head for the coordinator to merge it into the release branch ([merge-check.md](merge-check.md)).
