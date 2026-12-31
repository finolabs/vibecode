# UI pull requests

A UI change also needs code and security reviews by default. Static diagram sources need a docs review alongside UI when the base declares `Diagram sources: static` ([Pull requests](../pull-requests.md), rule 7).

The run's result on a pull request is posted through `post_review.py` as a `kind=ui` marker, and `merge_check.py` blocks a pull request that changes UI files (rule 7), or whose router marker adds `ui`, until that marker approves the head (script). An old UI opt-in does not affect the floor.

Follow [UI reviewer routing](reviewer.md). Route the UI kind in one call with the other kinds (`--kind code,security,ui`).

**Receipt.** In a pull request, the gate's comment or the pull request body carries one receipt line:

```
ui-review: modes=<list> widths=<list> browser=<kind> axe=<ran|skipped: reason> grid=<on|pixels-only|unverified|n/a> blocking=<n> high=<n> medium=<n> low=<n>
```

Verify and give every finding a disposition under [Findings](../code.md#findings). Apply its blocking rule to the merge verdict at every severity. Put Deferrable findings, never an unanswered Reflex, under `### Deferrable` and approve when only those remain. Re-check fixes on the delta, with a regression check where behavior changes.
