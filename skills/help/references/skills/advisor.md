# advisor

Typed by the user, or proposed by the agent, which waits for your yes.

**What it does.** Gets one second opinion from another model family, or convenes a committee of two contrasting families for root-cause analysis and a plan. Both are read-only: the advisor reads and judges, you stay the decider.

**When to use it.** Before a risky design or fix that cannot be undone or changes a contract, when you want to know what another model thinks, or when work is stuck or looping on failed fixes.

**Type:** Claude Code `/finolabs-vibecode:advisor` or `/advisor`; Codex `$advisor`; Antigravity `/advisor`. Arguments: `<question>`; name an agent in it ("ask codex …") to pick the advisor.

## Tips

- Each run spends quota, so the agent proposes one and waits; asking for it yourself needs no proposal.
- The agent you name in the question is the advisor; otherwise the skill takes the first candidate `decision_matrix.py resolve --row advisor` prints, which keeps a family other than the one you run on first (change the candidates with `/setup delegation`). A committee takes its two seats from `resolve --row committee`.
- You get the advisor's verdict and the agent's own recommendation, with where they agree and differ.
- It needs `delegate` installed beside it; when that is missing it tells you how to add it and stops.
