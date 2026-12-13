# advisor

Typed by the user, or proposed by the agent, which waits for your yes.

**What it does.** Gets one second opinion from another model family, convenes a committee of two contrasting families for root-cause analysis and a plan, or checks whether the work is on course for its goal (`/advisor goal`). All are read-only: the advisor reads and judges, you stay the decider.

**When to use it.** Before a risky design or fix that cannot be undone or changes a contract, when you want to know what another model thinks, when work is stuck or looping on failed fixes, and with `goal` when you ask whether the work is still on track, a story closes, a release is being prepared, or work grows past what its goal needs.

**Type:** Claude Code `/finolabs-vibecode:advisor` or `/advisor`; Codex `$advisor`; Antigravity `/advisor`. Arguments: `<question>`; name an agent in it ("ask codex …") to pick the advisor.

## Tips

- In a delegated run, the worker asks no advisor: `route_pick.py` and `ledger.py start` refuse there, so it reports the question to its coordinator.
- Each run spends quota, so the agent proposes one and waits; asking for it yourself needs no proposal.
- The agent you name in the question is the advisor; otherwise the skill takes the first candidate `decision_matrix.py resolve --row advisor` prints, which keeps a family other than the one you run on first (change the candidates with `/setup delegation`). A committee takes its two seats from `resolve --row committee`.
- You get the advisor's verdict and the agent's own recommendation, with where they agree and differ.
- Before a story or spec is called done, and when you prepare a release with or without a spec, agents ask `/advisor goal` its completeness question: each planned item is met with evidence, not met, or deferred by you.
- `/advisor goal` is the course check: it collects the confirmed anchors with `nav_state.py`, has each criterion judged, and reports drift with up to three options and their costs. Asked the proportion question (`coding-router` sends it on an over signal), it answers `continue`, `narrow` or `stop`; you choose.
- It needs `delegate` installed beside it; when that is missing it tells you how to add it and stops.
