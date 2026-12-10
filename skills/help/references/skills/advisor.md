# advisor

Typed by the user, or proposed by the agent, which waits for your yes.

**What it does.** Gets one second opinion from another model family, convenes a committee of two contrasting families for root-cause analysis and a plan, or checks whether the work is on course for its goal (`/advisor goal`). All are read-only: the advisor reads and judges, you stay the decider.

**When to use it.** Before a risky design or fix that cannot be undone or changes a contract, when you want to know what another model thinks, when work is stuck or looping on failed fixes, and with `goal` when you ask whether the work is still on track, a story closes, a release is cut, or work grows past what its goal needs.

**Type:** Claude Code `/finolabs-vibecode:advisor` or `/advisor`; Codex `$advisor`; Antigravity `/advisor`. Arguments: `<question>`; name an agent in it ("ask codex …") to pick the advisor.

## Tips

- In a delegated run, the worker asks no advisor: `route_pick.py` and `ledger.py start` refuse there, so it reports the question to its coordinator.
- Each run spends quota, so the agent proposes one and waits; asking for it yourself needs no proposal.
- The agent you name in the question is the advisor; otherwise the skill tries the helper you gave the `advisor` role in the assignment matrix (`/setup delegation`) when it is of another family than the one you run on, then the matrix's ranked candidates from another family, then any family other than the one you run on.
- You get the advisor's verdict and the agent's own recommendation, with where they agree and differ.
- `/advisor goal` is the course check: it collects the confirmed anchors with `nav_state.py`, has each criterion judged, and reports drift with up to three options and their costs. Asked the proportion question (`coding-router` sends it on an over signal), it answers `continue`, `narrow` or `stop`; you choose.
- It needs `delegate` installed beside it; when that is missing it tells you how to add it and stops.
