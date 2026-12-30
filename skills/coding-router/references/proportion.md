# Proportion

Apply before planning or building (advisory, agent judgment).

## Release scale

Read the scale before planning. A repository instruction file or constitution that already states it wins. Use the approved project scale or, where the project states none, the user's instructions. If missing, propose the smallest scale that fits the repository and keep working.

Write the scale once in the version plan or release record and copy it into each implementation and review brief:

- Users and load now and expected for this release, in bands such as under 100 users.
- Stage: trial, internal use, public or critical.
- Cost of a failure: cheap to undo, costs money or time, or loses data or trust.
- Simple answer that is enough at this scale.
- Revisit when the answer stops being enough.
- Review stance in three lines: supported systems and tool versions, actors the product defends against, and risks the owner accepts.

Defer any plan step, hunk or finding that matters only above this scale, with the same revisit condition. Data-loss and exposure protections and the owner's rules apply at every scale. See `review-gate` `references/convergence.md` for stance and security, and [version-flow.md](version-flow.md) for advisories.

## Other proportion rules

- **Spikes.** Prove feasibility. Give production hardening (timeouts, limits, rollback and policy beyond safety) its own task unless an acceptance criterion names it.
- **Map before you build.** Before changing what a view shows, write a five-line note mapping the new data to the existing model and renderer. Name the one decision the view serves and what it leaves out. Reuse the renderer and change only the data.
- **Ask what an effect means.** When the user names an effect ("it has no motion yet"), ask what it should express before building it. Use `shape` to settle the decision.
- **Smallest workflow.** Use the smallest workflow that handles the observed failures. Keep deterministic validation in code.
- **Evidence for a new orchestration layer.** Before adopting one, compare the current simple route and the proposed layer on the same observable outcome tied to an acceptance criterion. Record the baseline and the observed improvement. If either is missing, defer the layer and keep the current route. Advisory (agent judgment).
- **Test scope.** Set the test level first (`verify` `references/proportion.md`), in the plan and in each brief. Cover changed behavior and, from level 2, its traced consumers, once per new behavior or fixed defect. Test directly where possible. Run at checkpoints (the end of a seam or after a fix). While fixing a failure, rerun only that test, then the targeted set once, within the `verify` proportion limits. The full suite stays the owner's call.
