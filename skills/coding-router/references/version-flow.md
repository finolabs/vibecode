# Version flow: the order from unit to release

Use this when `release-branch` is on and a release branch `dev/vX.Y.Z` is open. It decides which review, test and merge comes when. Other skills say how to do each step. Following the order is advisory (agent judgment).

Before you review, test or merge, run `release_stage.py` of `review-gate` from the repository. It prints the stage, the next action and what is missing.

On each new release branch, confirm the five lines through `/setup release` and put them in the version plan or release record. See [proportion.md](proportion.md) for the source and fallback.

Copy numeric plan data into the pull request bodies as standalone lines. Use `Planned units: N` on the release pull request, or carry that same agreed count in the unit pull requests until it opens. Use `Planned changed lines: N` and `Planned test modules: N` on a unit when those counts are known. For tests required by the repository, use `Repository-required extra modules: N` for the planned modules outside the affected set that the repository requires. For a fix tested over a smaller delta, add `Test plan base: <full commit SHA>` from the unit's history.

With an approved scale, the command prints `over:` lines for a unit past the PR size limit, a test plan at least five modules over and more than twice the selected count after required extras, a release past its planned unit count or a unit past its planned size. It also suggests one pair of open units that share a directory or the same root file and together fit the size limit. The unit count uses open pulls and standard GitHub pull request merge commits from the release branch's first-parent history. Evidence it cannot read stays quiet. See the version-flow spec for the details.

When one or more signals appear, use the router's short `/advisor goal` check once for them together. Take a proportion decision of continue, narrow or stop and act within the agreed outcome. Ask the owner only when the cut changes the outcome or one of the owner's decisions. The advisories do not change the release stage or block a merge, commit or session.

In `auto`, the host routes the version test, reviews and fixes to delegates and reads the evidence. See `delegate` "Keep or hand off" for the host role (advisory, agent judgment).

Read the table from the top and take the first row that matches.

| Stage | You are here when | Do next | Leave for later |
| --- | --- | --- | --- |
| `security-fix` | an open security finding has no merged fix, and every part of the review that found it has ruled | one fix pull request per cause, with a code review of the fix only; merge; rerun the affected modules. Then `version-test` before the next security round | a new whole review |
| `test-fix` | the last test run has new failures, or a test-fix pull request is open | one fix pull request per cause, with a code review of the fix only; merge; rerun the failed and affected modules | security review |
| `build` | a unit of the version is a draft or not in a pull request yet | finish it and run the checks its unit policy asks for | full suite, security review |
| `unit-review` | a ready unit lacks an approved review it needs or has open findings under Light | get the reviews due and resolve open findings | full suite, security review |
| `unit-merge` | a ready unit has all reviews it needs | merge a Full unit on the owner's go or under auto-merge. Merge a light unit on `LIGHT UNIT MERGE OK` | repeating a passing check |
| `version-test` | every unit is merged and no clean full run holds at the head | open the release pull request as a draft if there is none; run the full suite once on the release branch | security review |
| `version-security` | the full run is clean at the head and no security approval covers it, or a part has not ruled yet | mark the release pull request ready; one security review of the whole version, in parts by pillar; let every part rule before you merge a fix. After a merged security fix, use `review_route.py --rounds`. With a baseline, review only the fix and the open findings. With no baseline, review the whole version | code review of covered commits |
| `release` | every commit is covered by a code review, and the full run and the security approval hold at the head | merge the release pull request on the owner's go; tag (`versioning`) | |
| `unknown` | evidence is missing or contradicts itself | settle that first | every step that depends on it |

- **Asked for a step that comes later.** Say which stage the version is in and what comes first, then do that. The owner may still ask for the step itself.
- **Default review briefs.** Put Critical and High under blocking and record Medium and Low as deferrable. Keep required security validation and stricter repository floors.
- **Light units.** Read the level with `merge_check.py --kinds`. Tiny (up to 50 code lines) needs a build or syntax check. Small (51 to 500) needs the writer's affected existing tests once. Large (more than 500 or a sensitive path) also needs the reviews due, with security at the version unless explicitly added. Use the approved check list with its local receipt, a `heavy_run.py run --batch` receipt for affected Python tests, or the hosted checks. With no matching test, run the build or syntax check and report “not tested”. Add review kinds with the router marker. Raise the level with `Unit review level: Small` or `Unit review level: Large` in the pull request body.
- **Merge evidence.** Run the merge check again immediately before merging and pin the merge to the printed head. A Full unit merges on the owner's go or under auto-merge. A light unit can merge on `LIGHT UNIT MERGE OK` when a receipt or a passed hosted check and every required independent review match that head. The release pull request waits for the owner's go. If a light unit landed without review, code review covers those commits at the same release head as the security pass.
- **Reruns.** A fix loop reruns only the failed and affected modules. If code changed after the last full run, the full suite runs once more at the last head, which is `version-test` again. A security approval that covers the fix still holds then.
- **Hotfix, a release of one unit, or no release branch.** The pull request into the default branch carries the code review, the tests and the security review itself.
- **Stricter repository rule.** It stays until its owner changes it. Where a repository wants a security review on every unit, add `add=security` to the router marker ([pr-marker.md](pr-marker.md)).
- **A unit that crosses a sensitive boundary** keeps its `security-review-gate` threat notes in the pull request, so the version's security review starts from them.
