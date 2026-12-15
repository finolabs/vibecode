# Version flow: the order from unit to release

Use this when `release-branch` is on and a release branch `dev/vX.Y.Z` is open. It decides which review, test and merge comes when. Other skills say how to do each step. Following the order is advisory (agent judgment).

Before you review, test or merge, run `release_stage.py` of `review-gate` from the repository: it prints the stage, the next action and what is missing. Without that script, find the stage by hand from the open pull requests, their reviews and the last test run. Then `review_route.py` does not refuse an early review, and `merge_check.py` still asks for a security review on a unit pull request, and for a test receipt when `deferred-tests` is explicitly on: those lines alone do not stop the owner's go.

Read the table from the top and take the first row that matches.

| Stage | You are here when | Do next | Leave for later |
| --- | --- | --- | --- |
| `security-fix` | an open security finding has no merged fix, and every part of the review that found it has ruled | one fix pull request per cause, with a code review of the fix only; merge; rerun the affected modules. Then `version-test`, and a security round on only the fix and the open findings | a new whole review |
| `test-fix` | the last test run has new failures, or a test-fix pull request is open | one fix pull request per cause, with a code review of the fix only; merge; rerun the failed and affected modules | security review |
| `build` | a unit of the version is a draft or not in a pull request yet | finish it; its delegate runs its own targeted tests once | full suite, security review |
| `unit-review` | a ready unit pull request lacks an approved review its content needs | one code review (docs or UI by content) | full suite, security review |
| `unit-merge` | a reviewed unit pull request is open | merge on the owner's go or under auto-merge | another review or test round |
| `version-test` | every unit is merged and no clean full run holds at the head | open the release pull request as a draft if there is none; run the full suite once on the release branch | security review |
| `version-security` | the full run is clean at the head and no security approval covers it, or a part has not ruled yet | mark the release pull request ready; one security review of the whole version, in parts by pillar; let every part rule before you merge a fix. After a merged security fix, one round on only the fix and the open findings, where `review_route.py --rounds` finds a baseline | code review of covered commits |
| `release` | every commit is covered by a code review, and the full run and the security approval hold at the head | merge the release pull request on the owner's go; tag (`versioning`) | |
| `unknown` | evidence is missing or contradicts itself | settle that first | every step that depends on it |

- **Asked for a step that comes later.** Say which stage the version is in and what comes first, then do that. The owner may still ask for the step itself.
- **Reruns.** A fix loop reruns only the failed and affected modules. If code changed after the last full run, the full suite runs once more at the last head, which is `version-test` again. A security approval that covers the fix still holds then.
- **Hotfix, a release of one unit, or no release branch.** The pull request into the default branch carries the code review, the tests and the security review itself.
- **Stricter repository rule.** It stays until its owner changes it. Where a repository wants a security review on every unit, add `add=security` to the router marker ([pr-marker.md](pr-marker.md)).
- **A unit that crosses a sensitive boundary** keeps its `security-review-gate` threat notes in the pull request, so the version's security review starts from them.
