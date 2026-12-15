# Version flow: the order from unit to release

Use this when `release-branch` is on and a release branch `dev/vX.Y.Z` is open. It decides which review, test and merge comes when. The other skills say how to do each step. Following the order is agent judgment, advisory. `review-gate`'s `review_route.py` refuses a review that comes too early, and its `merge_check.py` checks what a merge needs.

Before you review, test or merge, run `release_stage.py` of `review-gate` from the repository. It prints the stage, the next action and what is missing. Without the script, find the stage in the table from the open pull requests, their reviews and the last full run.

| Stage | You are here when | Do next | Leave for later |
| --- | --- | --- | --- |
| `build` | a unit is a draft or unmerged work | finish it; its delegate runs its own targeted tests once | full suite, security review |
| `unit-review` | a ready unit pull request has no approved review | one code review (docs or UI by content) | full suite, security review |
| `unit-merge` | it is approved | merge on the owner's go or under auto-merge | another review or test round |
| `version-test` | every unit is merged | open the release pull request as a draft; run the full suite once on the release branch | security review |
| `test-fix` | the run has new failures | one fix pull request per cause; review only the fix; merge; rerun the failed and affected modules | security review |
| `version-security` | the full suite is clean at the head | mark the release pull request ready; one security review of the whole version, in parts by pillar | code review of covered commits |
| `security-fix` | that review has open findings | fix as in `test-fix`; the next round covers only the fix and the open findings | a new whole review |
| `release` | every commit is covered by a code review, and the full suite and the security review hold at the head | merge the release pull request on the owner's go; tag (`versioning`) | |
| `unknown` | evidence is missing or contradicts itself | settle the printed reason first | every step that depends on it |

- **Asked for a step that comes later.** Say which stage the version is in and what comes first, then do that. The owner may still ask for the step itself.
- **Reruns.** If code changed after the last full run, run the full suite once more at the last head before the release.
- **Hotfix, a release of one unit, or no release branch.** The pull request into the default branch carries the code review, the tests and the security review itself.
- **Stricter repository rule.** It stays until its owner changes it. Where a repository wants a security review on every unit, add `add=security` to the router marker ([pr-marker.md](pr-marker.md)).
- **A unit that crosses a sensitive boundary** keeps its `security-review-gate` threat notes in the pull request, so the version's security review starts from them.
