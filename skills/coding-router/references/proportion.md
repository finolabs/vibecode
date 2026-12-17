# Proportion

Apply before planning or building. Enforcer for these rules: agent judgment (advisory).

## Release scale

Read the scale before planning. An instruction file or constitution that already states it wins. Otherwise use the approved project `release-scale` shown by `project_progress.py settings --show release`. If it is missing, propose the smallest scale that fits the repository and keep working. Use repository facts and earlier answers. Setup asks for facts it cannot infer.

Write five lines once in the version plan or release record and copy them into each implementation and review brief:

- Users and load now and expected for this release, in bands such as under 100 users.
- Stage: trial, internal use, public or critical.
- Cost of a failure: cheap to undo, costs money or time, or loses data or trust.
- Simple answer that is enough at this scale.
- Revisit when: the threshold or event when that answer stops being enough.

Defer any plan step, hunk or finding that matters only above this scale, with the same revisit condition. Reviewers rate against the brief's scale. Security, privacy, data-loss protections and owner rules always set the floor. For the automatic advisories, see [version-flow.md](version-flow.md).

## Other proportion rules

- **Spikes.** Prove feasibility. Give production hardening (timeouts, limits, rollback and policy beyond safety) its own task unless an acceptance criterion names it.
- **Map before you build.** Before changing what a view shows, write a five-line note mapping the new data to the existing model and renderer. Reuse the renderer and change only the data.
- **Ask what an effect means.** When the user names an effect ("it has no motion yet"), ask what it should express before building it. Use `shape` to settle the decision.
- **Smallest workflow.** Use the smallest workflow that handles the observed failures. Keep deterministic validation in code.
- **Evidence for a new orchestration layer.** Before adopting one, compare the current simple route and the proposed layer on the same observable outcome tied to an acceptance criterion. Record the baseline and the observed improvement. If either is missing, defer the layer and keep the current route. Advisory (agent judgment).
- **Test scope.** Set the test level first (`verify` `references/proportion.md`), in the plan and in each brief. Cover changed behavior and, from level 2, its traced consumers, once per new behavior or fixed defect. Test directly where possible. Run at checkpoints (the end of a seam or after a fix). While fixing a failure, rerun only that test, then the targeted set once, within the `verify` proportion limits. The full suite stays the owner's call.
