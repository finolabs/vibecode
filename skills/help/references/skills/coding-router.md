# coding-router

Loaded by the agent when coding work starts; you can also type it.

**What it does.** The entry point for coding work in any repository. It inspects the goal and sources, picks the workflow path (Spec Kit, mattpocock/skills, obra/superpowers, or none), sets the depth (MIN, NORMAL, DEEP), and names the review and security gates and the proof the work needs.

**When to use it.** Starting, resuming or redirecting an implementation, bug fix, refactor or feature, or brainstorming an idea that leads to code.

**Type:** Claude Code `/finolabs-vibecode:coding-router` or `/coding-router`; Codex `$coding-router`; Antigravity `/coding-router`.

## Tips

- Depth sets the ceremony: MIN for a bounded, reversible seam; DEEP for sensitive boundaries, unknown consumers or irreversible effects.
- A pull request body carries one marker line with the depth and trigger and, when an extra review is needed, `add=<kind>`; a repository that adopted `review-gate` blocks the merge without it.
- After two failed corrections of the same invariant it stops before a third and runs a read-only architecture checkpoint.
- On an over signal (planning with no new evidence, hunks or follow-ups no criterion needs, redundant tests) the agent stops adding work and asks `/advisor goal` whether the next step is needed for a criterion; the answer is `continue`, `narrow` or `stop`, and you choose. Before calling a story, spec or release done, it asks the completeness question and checks each planned item against evidence or a dated deferral.
- Before planning a version, read its release scale. The coordinator handles `release_stage.py` advisories with one decision across the signals and acts within the agreed outcome. It asks you when the cut changes the outcome or one of your decisions.
- A coordinator action matrix says what the agent does without asking, what it proposes and waits on, what it hands off and what it does not do; all advisory.
- A spike proves feasibility. Hardening gets its own task unless an acceptance criterion calls for it.
- Before changing what a view shows, map the data to the existing model and renderer in five lines. Reuse the renderer. For a requested effect, ask what it should express before building.
- Use the smallest workflow that handles the observed failures. Keep deterministic validation in code.
- Before adopting an orchestration layer, compare it with the current simple route on the same observable outcome tied to an acceptance criterion. Defer it without a baseline and observed improvement (advisory, agent judgment).
- Under Delegation mode `auto`, the host writes specs and ordinary Markdown (including plans and tasks), routes work and accepts on receipts. Delegate long documents, code, tests, reviews and fixes. Follow `delegate` "Keep or hand off" before any write, including shell writes, or creating a branch or worktree. The router receipt points there before code reads.
- Before branching or opening a pull request, identify the unit (a spec phase or the workflow equivalent). Join its open integration branch or open one draft pull request for the unit.
- On Claude Code with the probe on, a typed `/delegate` is the owner's quota exception for the install they allow that turn.
- A request that is only a review goes to `review-gate`.
- While `release-branch` is on and a release branch `dev/vX.Y.Z` is open, the router holds the order of a version: each full unit gets its content reviews, each Light unit defaults to a build or syntax check, then the full suite including end-to-end tests once every unit is merged, a version review pass for the kinds from `merge_check.py --kinds`, focused fix reviews where earlier approvals qualify, then the pull request into the default branch. Its table names the stage and next action. The router guides the order, and the review and merge gates enforce the evidence each stage needs. A hotfix, a release of one unit and a repository without a release branch keep all reviews and tests on their own pull request, and a stricter repository rule stays.
- In this plugin repository, run `scripts/drift_check.py` at `version-test` before marking the release pull request ready. Resolve the rows in the version’s single drift review table.
- In a Spec Kit repository, a `specify workflow run` drives the phases under the same rules: the depth gate still decides whether `tasks` runs (the direct path is taken by hand after `plan`), each review gate verdict is yours to give, the host runs specify and clarify and writes ordinary planning artifacts, any handed-off planning phases use the `plan` route, and each agent a run starts is recorded and reviewed like a delegated run.
