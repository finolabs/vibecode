# Version flow: the order from unit to release

Use this when `release-branch` is on and a release branch `dev/vX.Y.Z` is open. It decides which review, test and merge comes when. Other skills say how to do each step. Following the order is advisory (agent judgment).

Before you review, test or merge, run `release_stage.py` of `review-gate` from the repository. It prints the stage, the next action and what is missing.

On each new release branch, confirm the scale and stance through `/setup release` and put them in the version plan or release record. See [proportion.md](proportion.md) for the source and fallback.

Copy numeric plan data into the pull request bodies as standalone lines. Use `Planned units: N` on the release pull request, or carry that same agreed count in the unit pull requests until it opens. Use `Planned changed lines: N` and `Planned test modules: N` on a unit when those counts are known. For tests required by the repository, use `Repository-required extra modules: N` for the planned modules outside the affected set that the repository requires. For a fix tested over a smaller delta, add `Test plan base: <full commit SHA>` from the unit's history.

With an approved scale, the command prints `over:` lines for a unit past the PR size limit, a test plan at least five modules over and more than twice the selected count after required extras, a release past its planned unit count or a unit past its planned size. It also suggests one pair of open units that share a directory or the same root file and together fit the size limit. The unit count uses open pulls and standard GitHub pull request merge commits from the release branch's first-parent history. Evidence it cannot read stays quiet. See the version-flow spec for the details.

When one or more signals appear, use the router's short `/advisor goal` check once for them together. Take a proportion decision of continue, narrow or stop and act within the agreed outcome. Ask the owner only when the cut changes the outcome or one of the owner's decisions. The advisories do not change the release stage or block a merge, commit or session.

In `auto`, the host routes the version test, reviews and fixes to delegates and reads the evidence. See `delegate` "Keep or hand off" for the host role (advisory, agent judgment).

Read the table from the top and take the first row that matches.

| Stage | You are here when | Do next | Leave for later |
| --- | --- | --- | --- |
| `security-fix` | a blocking security finding has no merged fix, and every part of the review that found it has ruled | one fix pull request per cause, with a code review of the fix only; merge; rerun the affected modules. Then `version-test` before the next security round | a new whole review |
| `test-fix` | the last test run has new failures, or a test-fix pull request is open | one fix pull request per cause, with a code review of the fix only; merge; rerun the failed and affected modules | security review |
| `build` | a unit of the version is a draft or not in a pull request yet | finish it and have the writer run the tests of the change once | full suite, security review |
| `unit-review` | a ready unit lacks an approved review it needs or has open findings under Light | get the reviews due and resolve open findings | full suite, security review |
| `unit-merge` | a ready unit has all reviews it needs | merge a Full unit on the owner's go or under auto-merge. Merge a light unit on `LIGHT UNIT MERGE OK` | repeating a passing check |
| `version-test` | every unit is merged and no clean full run holds at the head | open the release pull request as a draft if there is none; run the full suite with its end-to-end tests on the release branch. Before marking the release pull request ready in this repository, run `python3 scripts/drift_check.py --base <previous-tag> --record docs/specs/release-X.Y.Z.md` and fill every reported row in the version’s single `Place` / `Result` table. The release pull request’s `checks` job enforces this repository’s drift review | version review |
| `version-security` | the full run is clean at the head and the version review is due | mark the release pull request ready. Use `merge_check.py --kinds` for the version's review kinds and split by pillar if needed. Let every part rule before merging a fix. Use `review_route.py --rounds` after a fix to read each baseline and review the delta and open findings where it qualifies | code review of covered commits |
| `release` | every commit is covered by a code review, and the full run and the security approval hold at the head | run the merge gate for every required kind. When it passes, merge on the owner's go and tag (`versioning`) | |
| `unknown` | evidence is missing or contradicts itself | settle that first | every step that depends on it |

- **Asked for a step that comes later.** Say which stage the version is in and what comes first, then do that. The owner may still ask for the step itself.
- **Default review briefs.** Include the scale and stance. Apply review convergence in `review-gate` `references/convergence.md` and stricter repository rules.
- **Grouped units.** Writers test their changes once during implementation. A clean merge and passing build or syntax check let a unit merge without owner approval. Add `Unit review level: Large` on owner request to bring review due by content forward. The coordinator routes the version review after the full suite.
- **Merge evidence.** Run the merge check again immediately before merging and pin the merge to the printed head. A Full unit merges on the owner's go or under auto-merge. A light unit can merge on `LIGHT UNIT MERGE OK` when a receipt or a passed hosted check and every required independent review match that head. The release pull request waits for the owner's go. If a light unit landed without review, code review covers those commits at the same release head as the security pass.
- **Reruns.** Review each fix. An independent, recorded code approval at an earlier ancestor covers its commits while that reviewed head still contains the current base and no later code `REWORK` supersedes it. After a fix only the failed and affected modules rerun, and once every fix is merged the full suite runs once more at the final head before `main` (owner decision, 20/12/2026).
- **Hotfix, a release of one unit, or no release branch.** The pull request into the default branch carries the code review, the tests and the security review itself.
- **Stricter repository rule.** It stays until its owner changes it. Where a repository wants a security review on every unit, add `add=security` to the router marker ([pr-marker.md](pr-marker.md)).
- **A unit that crosses a sensitive boundary** keeps its `security-review-gate` threat notes in the pull request, so the version's security review starts from them.
