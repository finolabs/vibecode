# UI pull requests

A UI change also needs code and security reviews by default. Static diagram sources need a docs review alongside UI when the base declares `Diagram sources: static` ([Pull requests](../pull-requests.md), rule 7).

The run's result on a pull request is posted through `post_review.py` as a `kind=ui` marker, and `merge_check.py` blocks a pull request that changes UI files (rule 7), or whose router marker adds `ui`, until that marker approves the head (script). The changed files decide whether a UI verdict is required.

Who runs it: `review_route.py --kind ui` names the family that owns the `ui-review` role of the assignment matrix, when that family is present, available and not the author, or is the author's with a higher model pinned for `ui-review` (pass `--level`); otherwise it routes the UI review as a code review (script). On a pull request, route it in one call with the other kinds (`--kind code,security,ui`). The user assigns the role in `/setup delegation`. A `models` rule `for ui-review` chooses that family's model, and `route_pick.py --kind ui-review` takes it too.

**Advisory (agent judgment):** Assign the role to a family with a model strong at interpreting images. Confirm the routed reviewer can open the captures, including on the code-review fallback. A source-only reviewer cannot give a visual verdict.

**Receipt.** In a pull request, the gate's comment or the pull request body carries one receipt line:

```
ui-review: modes=<list> widths=<list> browser=<kind> axe=<ran|skipped: reason> grid=<on|pixels-only|unverified|n/a> blocking=<n> high=<n> medium=<n> low=<n>
```

Verify and give every finding a disposition under [Findings](../code.md#findings). Apply its blocking rule to the merge verdict at every severity. Put Deferrable findings, never an unanswered Reflex, under `### Deferrable` and approve when only those remain. Re-check fixes on the delta, with a regression check where behavior changes.
