# Review carry: a base merge that changes nothing of the pull request keeps its reviews

Status: accepted; owner decisions 03/12/2026 (part B) and approval of both `CLAUDE.md` texts in part F; for 0.3.6. Built in 0.3.6 (part H).

## A. Why

A review counts only for the exact head it names. The ruleset on `main` requires an up-to-date branch, so each merge to `main` makes every other open pull request merge the base again, and that new head needs a new code and a new security review even when the pull request's own change is the same, byte for byte.

Measured on the repository's history (the last 45 merged pull requests on 03/12/2026, each base merge replayed with `git merge-tree`):

| Base merges | Count |
| --- | --- |
| All, in 26 pull requests | 59 |
| Equal to git's own merge, no conflict | 15 |
| A conflict in `CHANGELOG.md` alone, resolved by keeping both sides' entries (the rule in C3 accepts it) | 17 |
| A conflict in `CHANGELOG.md` alone that C3 refuses | 2 |
| Anything else (a conflict or an edit in another file) | 25 |

So 32 of 59 base merges (54%) asked for reviews of a change that had already been reviewed. In 13 of those 32, both sides had also changed the same code or instruction file in separate places; in 19 they had not.

## B. Settled decisions (owner, 03/12/2026)

| # | Question | Decision | Not taken |
| --- | --- | --- | --- |
| 1 | May a review carry over a base merge that passes part C? | Yes, the `CHANGELOG.md` case included | One review round per base merge |
| 2 | When both sides changed the same code or instruction file in separate places, does the review still carry? | No: that merge gets a new review (19 of 59 carry) | Green CI is enough (32 of 59 carry) |
| 3 | Who gets it? | Every user of `merge_check.py`, with no setting: the check proves the condition itself | Off until turned on in `/setup` |

## C. What is compared

The current head is H. The check walks back from H along first parents. A step C is a **base merge** only when all of C1 to C4 hold; the walk stops at the first commit that is not one, after at most 10 steps. The heads a review may name are H and the first parent of each base merge walked.

1. **Shape.** C has exactly two parents. The first is the pull request's previous head and is not already in the base. The second is the pull request's current base commit, as GitHub reports it, or an ancestor of it: code that has already passed this gate on its own way into the base. A merge of any other branch is never a base merge.
2. **Content.** The check computes the merge of the two parents itself with `git merge-tree --write-tree`, and C's tree must be the same tree, by object id. One different byte, file mode or file anywhere means someone edited the merge, and the walk stops. The only exception is C3.
3. **Changelog.** When the computed merge conflicts in the root `CHANGELOG.md` and nowhere else, every other root entry must still equal the computed tree's as git stores it (mode, name and object id), and the changelog must hold both sides' entries and nothing else. With O the merge base's file, A the first parent's, B the second parent's and M the merged one:
   - all four are regular files (mode 100644), UTF-8, at most 1 MiB, with exactly one `## [Unreleased]` line, and each `### ` group appears once in that section;
   - from the first `### ` heading onward, the section holds only groups, entries that start with `- `, their indented continuation lines and blank lines, which carry no meaning and are not compared; any other line refuses;
   - outside the section, A equals O (the pull request touched nothing else) and M equals B. The same comparisons apply to the lead before the first `### ` heading in `Unreleased`.
   - A keeps all of O's entries in order, so the pull request only added entries, and none of the added entries is in B;
   - in each group, M without the pull request's entries is exactly B's list, and M's remaining entries are exactly the pull request's, in their order;
   - M keeps B's `### ` headings, all of them and in order; any other heading holds an entry of the pull request.

   An entry edited, dropped, moved to another group or written during the merge refuses. When the base cut a release meanwhile, the pull request's entry must still sit under `## [Unreleased]`.
4. **Shared files** (decision 2). No file other than the root `CHANGELOG.md` was changed by both sides since their merge base, unless the review floor counts it as documentation: by its name (`path_class`, but never a `.txt` file, which can be a tool's input such as `requirements.txt`) and as a regular, non-executable file (mode 100644) in the merge base, both parents and C, wherever it exists there. Renames count under both names.

More than one merge base refuses: no single O exists.

## D. What a carried review counts for

- **Verdict.** For each kind the check takes the newest head of the walk that has any counted marker of that kind, and the latest verdict at that head. A `REWORK` on a newer head is never outvoted by an older head's `APPROVE`, whenever each was posted. The docs kind, which a code review also covers, takes the newest head that has a marker of either kind, then the latest of the two at that head.
- **CI on the final head.** A carried review counts only when the hosted checks passed on H with at least one `SUCCESS` besides this gate's own hosted status (`merge-check`), which tests nothing; pending, missing, skipped-only or a local receipt in their place blocks. This is the answer to a semantic conflict: text that merges cleanly but breaks together (a base change renames a function the pull request calls) must fail the suite on the merged tree, which is the tree that reaches `main`. Decision 2 adds a fresh review where the two changes meet in one file. What remains is a combination across different files that no test covers; that residual risk is what the owner accepts with decision 1. The check cannot know which hosted check is the test suite: as for a review at the exact head, the repository's required checks decide that, and a repository whose suite does not run on pull requests has no proof of the combination beyond decision 2. This repository requires `validate`, which waits for every test shard.
- **Independence.** The reviewer's dispatch, posted comment and model are looked up in the ledger at the head the marker names, with every other condition unchanged. Author families are computed over the whole range up to H, leaving out the base merges the walk proves (part I): such a merge counts toward no family, and H needs no binding when only such merges follow the last head of the walk, the newest commit that is not such a merge; that head must be bound, and a binding on one of the merges never stands in for it. Any other merge counts for whoever made it. As for any review, independence and binding are proved from the local ledger by `--independent` (which `--auto-merge` implies); the hosted status has no ledger and proves verdicts, checks and the marker only, so it never replaces that local run before the merge.
- **Never carried.** With `--fallback-family` (a same-family review is the weaker evidence), for an author without write access, and an owner's GitHub approval, which stays bound to the exact head. In the first two cases every merge also counts toward authorship, as before part I.
- **The merge** stays pinned to H (`--match-head-commit`). The line says what happened: `ok    code review: APPROVE (<time>) at <12 hex>, carried over 2 base merges`. When the walk stops, one line names the reason and the commit, with no file content.

## E. How it fails closed

A commit that does not qualify ends the walk. An error, in contrast, cancels it: nothing carries, not even over merges already proved. Any doubt means the review does not carry, and the check answers as it does today (`no counted verdict for this head`). That covers: git missing or older than 2.38, an object not in the local clone, a shallow history, a walk longer than 120 seconds in all, a working folder that is gone, an unreadable changelog, an unknown base commit.

The comparison reads objects only. It runs `git merge-tree`, `rev-list`, `rev-parse`, `merge-base`, `diff-tree`, `ls-tree` and `cat-file` with fixed argv and no shell, in a temporary bare repository that borrows the clone's objects, so no repository or user configuration, hook, merge driver, attribute, replace ref or graft takes part. Commit ids come from GitHub's answer and must be 40 hex digits. It fetches nothing.

The required hosted status `merge-check` must reach the same answer, or a carried review would never merge. `merge-check.yml` therefore gets the full history of the default branch and fetches the pull request's head as objects only (`refs/pull/<number>/head`); it still checks out and runs only the default branch's code. A repository whose workflow lacks that step keeps today's behavior.

## F. `CLAUDE.md` text (approved by the owner, 03/12/2026)

Under "Reviews", after "Independence":

> Review carry (owner decision, 03/12/2026; design in `docs/specs/review-carry.md`): a posted review also counts at a later head when every commit between the two is a base merge that changes nothing of the pull request: two parents, the second already in the pull request's base, and a tree equal to the one `merge_check.py` computes with `git merge-tree`. The one permitted difference is a conflict in the root `CHANGELOG.md` alone whose `Unreleased` section keeps both sides' entries and nothing else. It does not carry when both sides changed the same code or instruction file, when a newer head has a `REWORK`, with `--fallback-family`, or for an author without write access; an owner's approval stays bound to its head. The hosted checks must have passed on the final head, with no local receipt in their place, and the head must be bound. Any doubt means a new review (enforcer: `merge_check.py`).

Under "Checks before committing", in the `select_tests.py` line (this one is independent of the carry):

> While fixing, rerun only the failing test class, or the classes `select_tests.py` suggests; run the listed modules once when the fix is done (advisory, agent judgment).

## G. Alternatives considered

- **Stop requiring an up-to-date branch.** It removes the 15 clean merges but not the changelog conflicts, and CI would no longer run on the tree that reaches `main`.
- **A GitHub merge queue.** It tests the merged tree without changing the head, so it also removes the 15 clean merges. The 17 changelog conflicts would still need a merge commit, and the merge commands and gates would have to move to the queue.
- **One changelog file per pull request, joined at release.** It removes most conflicts, and changes how every contributor, the release steps and the tools that read `Unreleased` work. It can still be done later.
- **Compare the pull request's diff before and after (`patch-id`).** It ignores whitespace and does not prove what the merge put in the rest of the tree. Comparing whole trees does both.
- **A short delta review by a cheap model.** It still costs a dispatch, a post, a binding and a wait for each base merge.

## H. Work and proof

| Part | Change |
| --- | --- |
| `skills/review-gate/scripts/review_carry.py` (new) | the walk, the tree comparison, the changelog rule |
| `merge_check.py` | verdicts, posting records and the CI condition per carried head; added to the two-model enforcer list with the new script |
| `.github/workflows/merge-check.yml` | full history and the head's objects |
| `CLAUDE.md`, `review-gate` (`SKILL.md`, `merge-check.md`, `rework.md`), help pages, `map.md`, `CHANGELOG.md` | the rule and its limits |

Tests run on real synthetic git repositories. Carried: a clean merge; two in a row; both changelog entries kept, in the same group and in different groups; a release cut in the base. Refused, one test each: an extra edit in the merge, a mode change, a merge of an unrelated branch, an octopus merge, two merge bases, a changelog entry edited, dropped, moved, duplicated or added by the merge, a conflict in a second file, a shared code file, a `REWORK` on the newer head, pending or failed or skipped-only checks, a local receipt, `--fallback-family`, an outside author, an unbound head, a missing object, a repository configuration that defines a merge driver. The replay of part A runs once by hand on this repository's history, and the two refused changelog merges are read to confirm the refusal is right.

## I. Verified base merges and authorship (owner decision, 09/12/2026)

Until this decision, a base merge bound whoever made it as an author: a coordinator of another family could not sync a pull request's branch without spoiling the independence of its reviews, and every sync needed a dispatch of the author family to bind the new head. A merge that part C proves changes nothing of the pull request adds no content, so it carries no authorship.

- **Rule.** In review routing and with `--independent`, each base merge of the walk (every head it names except the last) counts toward no author family: neither a ledger binding of it nor its `Co-Authored-By` trailers add a family, whatever family made it. The last head of the walk (the newest commit that is not such a merge) must be bound in H's place, and a binding on one of the merges never stands in for it, so a head reached only through such merges after the last bound head needs no `ledger.py bind-head`. Doubtful bindings still refuse anywhere in the range. This authorship use of the walk applies before the first verdict and when every required review names H. It does not change whether a posted verdict carries.
- **Unchanged.** A merge the walk refuses, or one below an ordinary commit, counts for whoever made it, as before; a head that is such a merge must be bound. Non-merge commits keep their binding and trailer rules. A malformed binding of any commit in the range still refuses. In the merge check, with `--fallback-family` or for an author without write access there is no walk, so every merge counts as before. A `REWORK` on a newer head and an owner's approval behave as part D says.
- **One walk.** `merge_check.py` runs the walk once and uses it for both the author families and the carried reviews.
- **Consequence.** A coordinator may run `gh pr update-branch` or a local merge with no agent run, and a review by the coordinator's family stays independent when that family wrote nothing else in the range. When the only binding in the range is on a verified merge, no family is left and the check refuses: bind the head before the merge instead.

`CLAUDE.md` text (approved by the owner, 09/12/2026), appended to the "Review carry" paragraph:

> A base merge that this check accepts counts toward no author family and needs no binding (owner decision, 09/12/2026): whoever made it, and whatever its trailers name, it adds no family to the pull request's author families, and a head reached only through such merges after the last bound head needs no `ledger.py bind-head`. Any other merge commit counts for whoever made it, as before (enforcer: `merge_check.py`).

| Part | Change |
| --- | --- |
| `review_route.py` (all copies) | `author_evidence` runs the shared walk unless given its result or told to disable it. It leaves the walk's merges out of families, ranks and trailers, and requires a binding on the walk's last head |
| `merge_check.py` | shares one walk between independence and verdict carry when eligible, even before the first verdict |
| `CLAUDE.md`, `review-gate` (`SKILL.md`, `merge-check.md`), help page, `CHANGELOG.md` | the rule |
