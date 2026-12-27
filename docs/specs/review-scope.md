# Review scope: one pull request per spec, diagrams per release, owner exceptions, a generated review brief, and a release integration branch with deferred tests

Status: in progress; for 0.4.0; the spec and its code land in one pull request (part C0). Owner decision 09/12/2026 settles part B; owner decisions 09/12/2026 also settle parts C and D; owner decisions 09/12/2026 settle Q3 to Q6 in section G as recommended; owner decision 10/12/2026 settles Q7 as recommended: an exception may name the author's own family. The `CLAUDE.md` text of section F was approved on 09/12/2026 by a Codex advisor under the owner's delegation, with the changes recorded in `CLAUDE.md`, now `docs/rules/`, which governs where the two differ. Part I (a release integration branch and deferred tests at three test points) is settled by owner decision 10/12/2026; its code lands in later pull requests.

## A. Why

Two gaps cost review rounds on 09/12/2026.

1. **Diagram edits make feature pull requests pay for a UI review, again and again.** [Review carry](review-carry.md) keeps a posted verdict over a base merge only when the merge changes nothing of the pull request, with a `CHANGELOG.md` conflict as the one exception. When that fails, every kind the pull request needs starts again, including kinds whose files the merge never touched.
   - Pull request 509 changed two diagram sources (`docs/diagrams/delegation-sequence-dark.html` and `-light.html`), so it needed a UI review besides code and security. Its first UI review approved at head `79d4691d`.
   - A second base merge then conflicted in `skills/update/references/upgrades.json` and `skills/help/references/skills/setup.md`. Neither file is a diagram, and neither changes how a diagram renders.
   - The UI verdict was dropped with the others, and a second UI review at `5ffce5cd` checked the same two unchanged diagram files.
   - A first draft of this spec tried to carry the UI verdict alone over such merges. Four review rounds each found a new way a diagram's rendering could change without its own file changing. The proof cost more than the review it saves.
2. **Every review brief is written by hand.** The pieces exist, but no single tool puts them together for one review:
   - `merge_check.py` decides which kinds a pull request needs: the floor from the changed files plus the router marker's `add=`.
   - [Review rounds](review-rounds.md) decides how deep a later round goes and what blocks.
   - The gate skills (`review-gate`, `security-review-gate`, `ui-review-gate`) hold the criteria.
   - The coordinator writes each brief by hand: the scope, the test budget, the criteria and the open findings. On 09/12/2026 four review runs timed out before posting. Each had a different test budget, and three reviews were running tests at the same time against the shared test lock.

Spec Kit does not cover this. `/speckit-analyze` checks that the spec, plan and tasks agree. `/speckit-checklist` writes checklists for the quality of requirements. Neither decides whether a pull request needs a review, which kinds, at what depth or against which criteria. A published `code-review` skill reviews a diff against standards and a spec; it does not decide whether a review is needed or how deep it goes. This spec adds no review engine; it composes the plugin's own rules.

## B. Diagrams in one pull request per release

Owner decision, 09/12/2026: diagrams are redesigned against the repository all at once, in one pull request, instead of in each feature pull request. No per-kind carry is built.

### B1. Rule

1. **Feature pull requests leave diagrams alone.** A pull request that changes what a diagram shows leaves `docs/diagrams/` and the diagrams' published renders (the `assets/*.png` pairs `README.md` embeds) unchanged and adds one row to the release record's drift review: the diagram, and what in it no longer matches. Its review kinds then follow its own files, so it needs no UI review for a diagram.
2. **One diagram pull request per release.** Before the release tag, one pull request redesigns every diagram the drift review lists, against the repository at that time, and nothing else apart from the published renders of those diagrams (the `assets/*.png` pairs that `README.md` embeds) and the alt text and links that describe them. It needs the kinds its files need today: docs and UI for diagram sources (`merge_check.py`).
3. **One UI review, done once.** That pull request's UI review covers every redesigned diagram and its published renders in one pass. A base merge into it that conflicts outside `CHANGELOG.md` still needs new reviews under today's carry rule; since it changes only diagrams and their descriptions, such conflicts should be rare.
4. **The release waits for it.** The release gate in `versioning` lists an open drift row for a diagram as not done until the diagram pull request has merged or the owner defers the row.

### B2. Enforcer

- Rules 1, 2 and 4 are advisory (agent judgment, the review gate, and the release drift review). Question Q5 asks whether `merge_check.py` should also print a `note` line, never blocking, when a pull request other than the release's diagram pull request changes `docs/diagrams/`.
- Review kinds, independence and carry stay as `merge_check.py` enforces them today.

### B3. Acceptance

- **Feature pull request.** A pull request changing a skill a diagram shows, with a drift row and no diagram edit: `merge_check.py --kinds` prints no `ui`. A feature pull request that replaces one theme's published render alone (for example only the dark PNG of one diagram) breaks rule 1; the drift review and the review gate send it to the release's diagram pull request (advisory).
- **Diagram pull request.** The 0.4.0 diagram pull request changes only `docs/diagrams/`, the published renders of the diagrams it redesigns and the alt text and links that describe them; each light and dark render it embeds in `README.md` is regenerated from the reviewed source at its head, and the UI review checks each pair against its source; it closes every drift row it lists and merges with one docs and one UI review.

## C. One pull request per spec

Owner decision, 09/12/2026: a spec, or one pillar of a release, lands as one branch and one pull request with one round of reviews, however many tasks built it.

On 01–09/12/2026 the repository opened more than 100 pull requests, with a median of 9 changed files; 41 changed 5 files or fewer. Each paid the fixed cost of a code and a security review, CI, and a base merge after every other merge to `main`. The causes:
- one dispatch became one worktree, one branch and one pull request;
- a rule that no code lands before its rule is merged split each feature into a rule pull request and a code pull request;
- follow-ups and deferred findings opened new pull requests instead of joining an open one.

### C0. What counts as a spec

Owner decision, 09/12/2026: the unit of one branch and one pull request comes from the plan, whatever made it. Spec Kit has no such rule, so the host decides. The branch and the pull request are shaped at the start of the work, never by gathering finished work afterwards: the reviewer then gets one scope, set up front, that it can review in few rounds and few tokens.
- **With a plan.** The unit is the plan's top-level item that has acceptance criteria of its own: a Spec Kit spec, a phase of a plan–phase–task breakdown, a pillar of a release, or the equivalent in another workflow pack (`coding-router` "2. Pick the workflow path"). When it plans, the host fixes the units, creates each unit's integration branch and opens its draft pull request with the unit's tasks listed in the body, all before the first task starts.
- **Without a plan.** The host groups the tasks of one area itself, by the same test (tasks that land, are reviewed and could be reverted together share a branch), and it does so before the first task starts, as above.
- **No gathering afterwards.** Work that already landed on separate branches is not merged into one pull request after the fact to save a review; such branches keep their own pull requests.
- **Runners first, a session per unit.** Tasks run as background runners by default (headless `claude -p`, `codex exec`, `agy -p` through `delegate`), because a runner costs the host no context. A child session opens only for work the size of a whole unit, such as one spec, and that session runs its own tasks as runners too. This replaces "one app session per task" in [coordinator-sessions.md](../../skills/delegate/references/coordinator-sessions.md) and the open choice between "a fresh session or headless run" in [route.md](../../skills/delegate/references/route.md) (its load sharing item); the code pull request for this part changes both files.
- **Enforcer.** Advisory (agent judgment), carried by `coding-router`, `delegate` and `handoff`; no script reads the plan.

### C1. Rule

1. **An integration branch per spec.** When work on a spec starts, the coordinator creates one branch from `main` for it and opens its pull request as a draft at once, so CI runs while the work goes on.
2. **Tasks on sub-branches.** Each parallel task runs in its own worktree on a sub-branch cut from the integration branch, because two agents cannot share one working tree. When a task passes its own tests and `checks`, its sub-branch is merged into the integration branch locally. No pull request and no review per task. The ledger still binds each task's commits to the family that wrote them.
3. **One review, when ready.** The pull request is marked ready only when every task of the spec has landed on the integration branch. Reviews run on ready pull requests only, never on drafts. Fixes are new commits on the same branch; later rounds follow [review rounds](review-rounds.md).
   Inside a draft, each user story passes only its own `checks` and tests before the next story starts; there is no per-story review, posted or internal (owner decision, 09/12/2026). For work under part C this supersedes the per-story review gate in [review-gate](../../skills/review-gate/SKILL.md) and [coordinator-sessions.md](../../skills/delegate/references/coordinator-sessions.md); and the direct path of [speckit.md](../../skills/coding-router/references/workflows/speckit.md), whose story acceptance then takes `checks` and fresh targeted tests, with the posted reviews at the pull request's ready point; the code pull request for part C updates all three.
4. **One writing family per branch.** Every task of one integration branch is written by one model family, so another family can review it independently. A branch that two families wrote needs a third family or a higher model to review it ([docs/rules/reviews.md](../rules/reviews.md) "Independence").
4a. **Who integrates and binds.** The draft seed and every local integration merge, conflict resolutions included, are made by the writing family: by the coordinator when it is of that family, else by a run of that family. Each integration head is bound with `ledger.py bind-head` to that family, so a merge commit never adds another author family.
5. **Few base merges.** The writing family, as in rule 4a, merges `main` into the integration branch once, right before the pull request is marked ready, and again only when a merge conflict or a failing check needs it. A base merge that the review carry walk accepts counts toward no author family and needs no binding; any other base merge, such as one resolving a conflict outside `CHANGELOG.md`, is made and bound like rule 4a.
6. **Follow-ups join the open pull request.** A deferred finding or follow-up in the same area goes into the open integration branch of that area, not a new pull request.
7. **Size.** A pull request that would pass `PR size limit` changed lines (a new setting under `## Reviews`, default 1,500, owner question Q6) is split by pillar, not by task. The review brief lists the commits by task so the reviewer can read them in order.
8. **Rule and code together.** Where a `CLAUDE.md` rule says no code for it lands before the rule is merged, the rule and its code may land in the same pull request, when the owner approved that rule text before the pull request is marked ready.

### C2. Enforcer

- Rules 1, 2, 4a, 5, 6 and 7 and the no-per-story-review part of rule 3 are advisory (agent judgment), carried by `delegate` (dispatch from the integration branch, local integration), `commit-messages` "Branches" and `handoff`.
- Rule 3: `review_route.py` routes no review for a draft pull request (new); GitHub itself refuses to merge a draft.
- Rule 4: `review_route.py` and `merge_check.py` already compute author families from the ledger's bindings, and refuse an unbound head; they stay the enforcer of bindings and reviewer eligibility.
- Marking a pull request ready only when every task has landed is advisory (agent judgment), carried by `delegate` and `review-gate`; only the draft refusal is scripted.
- Rule 8 is the `CLAUDE.md` text in part F.

### C3. Acceptance

- **Draft.** `review_route.py --pr <n>` on a draft pull request routes nothing and says why.
- **Two tasks, one pull request.** Two tasks by one family, integrated locally, give one pull request whose author families are that family alone.
- **Two families.** A task by a second family on the same branch makes `review_route.py` route away from both.
- **Non-fast-forward integration.** Two parallel tasks by one family, the second merged with a merge commit (a conflict resolved in it), with that head bound to the same family: the author families stay that family alone. The same merge left unbound blocks routing.
- **Two stories in one draft.** On the Spec Kit direct path and on a coordinated spec, story A passes its `checks` and tests and story B starts with no review requested or awaited; both land, and the first review runs when the pull request is ready.

## D. Owner exceptions instead of host edits

Owner decision, 09/12/2026: when a review cannot be independent, the coordinator asks the owner to wait or to grant an exception for that one pull request. It never proposes editing the host config to get around the route.

On 09/12/2026 two coordinators hit this. One edited `host.md` for two UI reviews, with the owner's yes. Another offered the owner "edit `host.md` yourself" as the alternative to waiting. Both happened because the ledger refuses every reviewer the route did not pick, even with `--route-by user`, so editing the host config was the only way to make an exception.

### D1. Rule

1. **Two choices only.** When `review_route.py` finds no independent reviewer with quota for a kind (another family out of quota, or the same-family rule) and the [host subagent route](host-subagent-review.md) is unavailable, the coordinator asks the owner one question with two answers: wait until a named time (the earliest quota reset it can read), or grant an exception for this pull request. It does not offer to edit `host.md`, the assignment matrix or any other shared setting.
2. **The exception is one comment.** The owner grants it with one comment on the pull request whose first line is `<!-- fnl-exception kind=<kind> head=<sha> reviewer=<family> -->`, posted from the owner's own account: the account the user's own host CLI is logged into on the machine that runs the scripts (`gh api user` on GitHub, the equivalent on another forge); vibecode checks nothing more about who that is (owner decision, 09/12/2026). A comment by any other account, another admin included, is not an exception; when the logged-in account cannot be read, no exception counts. When the default branch holds `.github/merge-check-owner`, which names one GitHub user ID, the comment author must also have that ID (owner decision, 26/12/2026; [hosted exceptions](hosted-exceptions.md)). It covers that kind, that head and that reviewer family only. The named family may be an author family of the pull request (Q7, owner decision 10/12/2026).
3. **Routing and the ledger accept it.** `review_route.py --pr <n>` reads the exception and routes that kind to the named family. `ledger.py start` accepts that family for that pull request, kind and head, and records the exception comment's id.
4. **It never counts as independent.** The review marker's second line names the exception: `Reviewer: <family> model=<id> exception=<comment-id>`. `merge_check.py` counts the review as an owner exception, prints a line saying so, and never as an independent review; under `--independent` (the away merge gate) it prints `MERGE OWNER ONLY` instead of `MERGE OK` and records no away receipt, and under auto-merge it also prints `AUTO-MERGE NO`, so the owner merges it by hand. The ledger decides as well as the marker: a review whose dispatch recorded an exception counts only as that exception, so a marker that does not name it counts for nothing, and such a review is never a review rounds baseline.
5. **Bound to its head.** An exception covers only the head it names (owner decision, 09/12/2026). Review carry never extends it: after any new commit, a clean base merge included, a review made under it no longer counts. A new exception for the new head never restores that old review: it lets a fresh review run, whose ledger dispatch and marker name the new head, the kind, the family and the new exception's id, and that review still never auto-merges.

### D2. Enforcer

`review_route.py`, `ledger.py` and `merge_check.py` (script), reading only comments whose author equals the login the user's own host CLI reports on that machine, and failing closed when it cannot be read. Rule 1 is advisory (agent judgment). The hosted `merge-check` status runs under the workflow's token, which names no owner. It counts an exception only by the account `.github/merge-check-owner` on the default branch names, and without that file it counts none and says so in a `note` ([hosted exceptions](hosted-exceptions.md)). It cannot see the local ledger and says so, so the owner runs the local merge check right before merging by hand.

### D3. Acceptance

- **No exception.** The route refuses an out-of-route reviewer, as today.
- **Exception at the head.** The route and the ledger accept the named family for that kind; `merge_check.py` prints the exception line and `AUTO-MERGE NO`.
- **Clean base merge after an exception.** A base merge that review carry would accept follows an exception-backed approval: `merge_check.py` does not count the old approval at the new head, neither after the merge alone nor after a new exception alone; only a fresh review at the new head under the new exception counts, and it prints `AUTO-MERGE NO`.
- **Exception at an older head, or by another account.** Ignored; an exception by an admin who is not the logged-in account is ignored, also on an organization-owned repository, where the logged-in account is accepted.
- **Login unreadable.** The host CLI reports no login: every exception is ignored.
- **Owner file.** Into a default branch that holds the file, an exception by an account without its ID is ignored, and so is every exception when the file is malformed or cannot be read.
- **Author family (Q7, owner decision 10/12/2026).** An exception may name an author family; its review counts only as an owner exception at its head, never as independent, with `AUTO-MERGE NO`.

## E. A generated review brief

### E1. What it prints

`review_brief.py <PR> --repo <owner/name> --kind <K>[,<K>] --head <sha>` prints a brief in the reviewer brief format of `handoff` and `review-gate`. It reports the gate's existing decisions and does not change them. It has these sections, in this order:

1. **Need.** For each requested kind, one of:
   - `needed: <reason>`;
   - `not needed: <reason>`, only when the kind is not in the required set (the same selection `merge_check.py` makes: the floor plus the router marker's `add=`), or when a counted `APPROVE` holds at this head, carry included;
   - `covered by code`, for docs in a pull request whose required set has a code kind;
   - `stopped: <checkpoint>`, when review rounds' stop rule holds the kind at the current head, until the owner or afk "Decide" names a continuation or the head changes.

   A kind with a counted `REWORK` and a permitted retry is `needed`. The command exits non-zero only when every requested kind is `not needed` or `covered by code`.
2. **Scope.** The changed paths the kind covers at this head. For a later round it gives `Reviewed head:`, `Shared base:` and the delta D only when the round qualifies under the "Review rounds" rule: a baseline marker tied in the ledger to an accepted review dispatch by a family that is not an author family there, and review rounds 5.2's same merge base and isolated comparison. Otherwise it gives `Scope: whole (<reason>)`.
3. **Depth.** `Round:` and the blocking threshold under `## Depth`, as review rounds 4.1 states it:
   - round 1 and a whole later round: the gate's own blocking rule;
   - a qualifying later round: a finding blocks only when it would block in round 1 and is Critical or High;
   - security: the [stance threshold](../../skills/review-gate/references/convergence.md) in every round. Every needed brief prints the saved scale and stance if present, with one fallback line when the saved stance is absent.
4. **Criteria.** A checklist per kind, naming the reference of the gate that owns it rather than copying it.
   - `code`: `review-gate` `references/reviewers.md`.
   - `security`: `security-review-gate`, plus its triggers that the changed paths hit.
   - `ui`: `ui-review-gate`, narrowed to the file types in scope. For a diagram source:
     - open the captures `ui-review-gate` `references/visual-evidence.md` asks for, in both themes; with missing or wrong images the visual verdict is BLOCKED, and what source alone shows is reported apart;
     - the dark and light files carry the same content;
     - labels fit their boxes, and contrast holds in both themes;
     - the markup is valid.
   - `docs`: the docs match the code and the other docs they describe.
5. **Earlier findings.** The open ids each report must rule on, per review rounds 5.3, with comment links.
6. **Budget.**
   - At most `Review test modules` test modules (a new setting under `## Reviews`, default 4), run only through `heavy_run.py`, at most two per command.
   - Name the modules not run.
   - Write and post the comments before any optional checking.
7. **Fixed rules.** The text every review brief carries today:
   - read only; never print the environment or any credential; no CI logs;
   - per kind, the marker line and the `Reviewer:` line with the routed model, and for a `REWORK` the third line `<!-- fnl-review-blocking <n> -->` with blockers numbered `B1..Bn`;
   - the head check before posting;
   - one comment per kind.

The coordinator adds one paragraph of its own: what the pull request changes and where a reviewer should look first.

For one part of a code or security review, add `--part <i>/<n> --paths <path>...` and request one kind. The brief names the part and its paths, includes `part=<i>/<n>` on the reviewer line, and supplies the handoff fields checked by `brief_check.py`.

### E2. Enforcer

- The script reports what the gate scripts decide. Using it is advisory (agent judgment).
- `brief_check.py` keeps checking the fields it checks today and warns when a review brief lacks the `Need:` or budget section.
- `review_route.py` and `merge_check.py` stay the enforcers of who reviews and what counts.

### E3. Acceptance

- **Kind not required.** A brief for `ui` on a pull request whose required set has no `ui`: `not needed: not in the required set`.
- **Same-head retry.** A `REWORK` of kind `code` at this head, with a retry permitted: `needed`, with its open ids under earlier findings.
- **Stop.** A kind under review rounds' stop rule: `stopped:` with the checkpoint.
- **Qualifying security round.** The brief applies the same stance threshold as a whole security review.
- **No eligible baseline.** The same merge base, but the baseline review was by an author family: `Scope: whole`.
- **Mixed pull request.** Code and docs changed: docs is `covered by code`.
- **Budget.** Every printed brief carries the test budget.

## F. Rule text for `CLAUDE.md` (approved 09/12/2026)

The drafts below were approved with editorial changes (an advisor of another model family, under the owner's delegation, 09/12/2026); the approved paragraphs, on diagrams, one pull request per spec and owner exceptions, are in [docs/rules/reviews.md](../rules/reviews.md) and [docs/rules/conventions.md](../rules/conventions.md) and govern.

Three additions. In "Docs that describe the product", the list loses "and the `docs/diagrams/` sources", and this sentence follows the list:

> The `docs/diagrams/` sources are the exception (owner decision, 09/12/2026; design in `docs/specs/review-scope.md`): a pull request that changes what a diagram shows leaves the diagram and its published renders unchanged and records the drift in the release record's drift review, and one pull request per release redesigns every diagram that drifted, against the repository at that time, together with the published renders the README embeds, with its own docs and UI reviews, before the release is tagged (enforcer: review gate and agent judgment, advisory).

In "Reviews", after the first paragraph:

> One pull request per spec (owner decision, 09/12/2026; design in `docs/specs/review-scope.md` part C): a spec or a release pillar lands as one integration branch and one pull request (the unit is the plan's top-level item with acceptance criteria of its own, whatever workflow made the plan, fixed by the host when it plans; without a plan the host groups tasks of one area; either way the branch and its draft pull request exist before the first task starts, never gathered from finished work); parallel tasks work on sub-branches that the writing family merges into it locally and binds, without a pull request or review each; inside a draft each story passes only its own checks and tests, with no review requested or awaited; reviews run once the pull request leaves draft, and a branch keeps one writing family, so every integration or base merge the carry walk does not accept is made and bound by that family. Where a rule in this file says no code for it lands before the rule is merged, the rule and its code may land in the same pull request when the owner approved that rule text before the pull request leaves draft (enforcer: `review_route.py` for drafts; the rest is agent judgment, advisory).

In "Reviews", after "Independence":

> Owner exceptions (owner decision, 09/12/2026; design in `docs/specs/review-scope.md` part D): when no independent reviewer with quota exists for a kind, the coordinator asks the owner to wait until a named time or to grant an exception for that pull request, and never proposes editing the host config to get around the route. An exception is one comment from the account the user's own host CLI is logged into naming the kind, the head and the reviewer family (no other account, and while the same-family question is open, no author family); it lets routing and the ledger accept that family for that head only, review carry never extends it, a new exception never restores an older review, and a review made under it never counts as independent and never auto-merges (enforcer: `review_route.py`, `ledger.py`, `merge_check.py`).

## G. Open questions for the owner

| # | Question | Recommendation | Alternative |
| --- | --- | --- | --- |
| Q1 | Build per-kind carry for 0.4.0? | Settled 09/12/2026: no. Diagrams move to one pull request per release (part B). | |
| Q2 | Carry `ui` for `.tsx` or `.css` files? | Withdrawn with Q1. | |
| Q3 | Build the generated brief (C) for 0.4.0? | Settled 09/12/2026: yes, with `Review test modules: 4` as the default. | Only add the budget and `Need:` lines to the brief template, with no script. |
| Q4 | Should `merge_check.py --auto-merge` warn when merging this pull request would cost another approved open pull request its carry (merge order)? | Settled 09/12/2026: yes, a `note` line that never blocks. | No check; merge order stays agent judgment. |
| Q5 | Should `merge_check.py` print a `note` line, never blocking, when a pull request other than the release's diagram pull request changes `docs/diagrams/`? | Settled 09/12/2026: yes, a `note` line that never blocks. | No; agent judgment only. |
| Q6 | What size cap splits a pull request (C1.7)? | Settled 09/12/2026: 1,500 changed lines, split by pillar. | No cap; agent judgment. |
| Q7 | Should an exception also allow the author's own family when every other family is out of quota? | Settled yes (owner decision, 10/12/2026), as recommended: with the same marker and no auto-merge: it is the same choice the owner makes today by editing `host.md`, made visible on the pull request. | Only another family. |

## H. Out of scope

- Changing what counts as an independent review, or who routes it.
- Changing review rounds' delta, threshold or stop rule.
- Carrying any review kind per kind.
- Full git flow (`develop`, `release/*` and `hotfix/*` branches): tags and `release/X.Y` maintenance branches already cover releases. Part I's release branch is one branch per release, deleted after it merges, not a long-lived `develop`.
- Changing which base merges count toward no author family.

## I. Release integration branch and deferred tests

Status: settled by owner decision, 10/12/2026 ("Duyệt cả gói": the whole package below, with R1 to R4 as recommended). The code lands in later pull requests: `heavy_run.py run --batch` in one dispatched separately, the rest after it. Line numbers are those of `dev/v0.4.0` at `2f28f1c9`.

Replaced in part (owner decision, 15/12/2026): in a repository that uses a release branch, `version-flow.md` replaces the ready point of I1, the review kinds of unit and release pull requests and, in I5, items 2 and 4: the full run starts when every unit has merged, a unit that lands later sends the version back to its own review and merge, each cause gets its own fix pull request, a fix loop reruns only the failed and affected modules, and the full suite runs once more at the last head. It builds R2.

### I1. What changes

Part C lands each spec as one unit; worker mode (`docs/specs/worker-mode.md`) makes the delegate's single `verify_claim.py` run the task layer's test evidence. 0.4.0 showed that most of the test time went to many small runs, each paying admission, and to tests repeated on every review round. Part I keeps part C's unit and moves the tests to three **test points**:

1. **Ready point.** Before a unit's pull request is marked ready, the coordinator runs the modules `select_tests.py` picks for the unit's diff, in one `heavy_run.py run --batch` call (I4).
2. **Release point.** A release that carries two or more units collects them on a **release branch**, `dev/v<MAJOR>.<MINOR>.<PATCH>`, cut from `main`; each unit's integration branch is cut from it and its pull request targets it. After the unit pull requests merge, the release branch runs the full suite once, through `heavy_run.py run --batch` (I5). One **release PR** takes it into `main`.
3. **Own point.** A hotfix or an external contributor's pull request is tested by the pull request itself, as part C says today.

Tasks and stories run no tests: they pass `checks`' diff read and the lints (`claude plugin validate .`, `check-references.py`). This **deferred testing** is the default. A unit at depth DEEP or with a `security-review-gate` trigger keeps the task-layer tests of C1 rule 2 and worker mode A3 (R3). `/setup release` is the opt-out back to per-task tests for a repository (I8).

The runner is local by default. Hosted CI is opt-in (I8): a repository that already has a workflow may use it as a test point's runner, and then the plugin reads only a compact failure summary, never a log. Nothing in part I assumes GitHub beyond what `merge_check.py` already reads.

### I2. Deltas against part C, worker mode and the other rules

Each row changes a rule only while deferred testing is on; with it off, the rule stands as written. Release PRs, hotfixes and external pull requests keep every rule as written, except where a row names them.

| Rule | Today | With deferred testing |
| --- | --- | --- |
| C1 rule 1 | The integration branch is cut from `main` | Cut from the release branch when one is open, else from `main` |
| C1 rule 2 | A task merges "when it passes its own tests and `checks`" | A task merges after `checks`' diff read and the lints; it writes and commits its tests and runs none. DEEP and security units keep the rule as written |
| C1 rule 3 | Each story passes its own `checks` and tests before the next | Each story passes its `checks` and lints; its tests run at the ready point |
| C1 rule 5 | Base merges take `main` | Base merges take the unit's base (the release branch when one is open) |
| C1 rule 7 | A pull request past `PR size limit` is split by pillar | One spec is one unit; a spec past the limit is split by user story. The release PR is never split; its review follows R2 |
| Part E, brief budget | `Review test modules` (default 4) per review | 0 while deferred tests are on: reviewers read tests as code and run none, since the ready point has run them. With them off, part E's budget stands |
| Part E, scope | The brief lists the changed paths | The brief also lists each changed file's affected consumers, built by script (I7) |
| Worker mode A3 | An implementation brief ends with one `verify_claim.py` run (`brief_check.py` `rule_8_final_verify`) | A deferred task brief uses A3's existing exemption: `Level: 0` and a "Tests to run" section starting `None. Deferred to the ready point.`, then the test modules it writes. No `brief_check.py` change |
| Worker mode A3a; `ledger.py:694-712`; `skills/delegate/references/accept.md:3,8` | `ledger.py finish --outcome accepted` needs a passing receipt for the head | New path `--verification deferred`: accepted with verification owed to the unit's ready point; `--accept-unverified` (`ledger.py:732-740`) stays for work with nothing to check. The ready point's green batch closes the unit's deferred dispatches. Not in 0.4.0: an accepted run still needs a receipt at its head or `--accept-unverified` |
| [CLAUDE.md](../../CLAUDE.md) "Checks before committing" | Run the modules `select_tests.py` lists before committing | Run the lints before committing; the modules run at the ready point |
| `skills/verify/SKILL.md:17-19` | Targeted tests at checkpoints; a full suite only when the owner asks | A checkpoint is the diff read and the lints. Turning deferred testing on is the owner's standing ask for the release point's full suite |
| `skills/review-gate/SKILL.md:48-49` | Each runtime fix gets a regression test; verify the fix | The test is written and reviewed; it runs at the ready point and must fail at the base (I5.3) |
| `merge_check.py:475` `checks()`, call at `:1138-1155`; `skills/review-gate/references/merge-check.md:23,35` | Every hosted check on the head must pass | The checks line accepts the ready point's batch receipt at the head (I4.4), and hosted checks only where hosted CI is on. A unit PR into a release branch is checked the same way A present hosted check that fails still blocks whatever `hosted-ci` says; `hosted-ci` decides only whether hosted checks may stand in for the receipt |
| `merge_check.py:864` `local_receipt()`; `:892` `merge_tree_receipt()` | Local-receipt and merge-tree gates where on | Unchanged where the repository turned them on; the batch receipt is one more local receipt they accept |
| [docs/rules/reviews.md](../rules/reviews.md) "Review carry" | Carry needs hosted checks passed on the final head | Carry needs the test point's receipt, or hosted checks where hosted CI is on, at the final head |
| `scripts/proof_nudge.py:1-20`; `.claude-plugin/hooks.json:135-157` | One line at the end of a turn that committed a head with no receipt | Silent on a unit's integration or sub-branch while deferred testing is on; it reads the project settings key, recorded in `docs/specs/proof-nudge.md` |
| [docs/rules/reviews.md](../rules/reviews.md) "Review kinds" | "One review pass no longer posts both markers" | One diff read per reviewer family may post several kinds (code, security, docs) as separate markers (I6) |

Unchanged everywhere: the review-kind floor (`merge_check.py --kinds`), independence and the higher-model exception, the same-family fallback, owner exceptions (part D), review rounds and their stop rule, auto-merge's own check, and the `versioning` release gate (`skills/versioning/SKILL.md:45`). Part C's unit rules not named above (one draft per unit before the first task, sub-branches merged and bound by the writing family, one writing family per branch, review only when ready, follow-ups join the open unit) stay as written. A reviewer that commits a fix becomes a second writing family, and C1 rule 4 then routes the review to a third family or a higher model.

### I3. `heavy_run.py run --batch`

Evidence: in 0.4.0 the per-module rerun on `dev/v0.4.0` ran 61 modules in 7,698 seconds of wall time for 886 seconds of test time. About 60 seconds of admission per `heavy_run.py` call (load and memory window, lock wait) was 88% of the wall time.

`heavy_run.py run --batch [--max-minutes-each <n>] [--baseline <ref>] -- python3 -m unittest <module>...`:

1. **Admission and lock.** A heavy batch waits for load, memory and the exclusive lock once, under the normal wait cap (exit 75 before any module starts). It runs one module at a time.
2. **Light batches.** Independent modules use the free light slots. Each extra worker has its own admission and lock. A worker that cannot start promptly leaves its modules to the first worker. Use `--together a,b` for dependent modules that must run in order in one worker.
3. **One child per module.** Each module runs separately as `python3 -m unittest <module>`, in its own process group with the allowlisted environment of `run_env.py`. A light targeted unittest has the per-module memory ceiling.
4. **A cap per module.** Each module has its own maximum run time: `--max-minutes-each`, else `heavy_jobs.limits.max_minutes` (default 90), at most 15 for a light module. A module past its cap is stopped (its result `timeout`) and the batch goes on with the next.
5. **A cheap recheck between modules.** Before each next module a worker reads the one-minute load average and the memory pressure once, without the admission window. Over the limits, it waits in place, holding the lock, until they clear or the wait cap ends. At the cap a batch that started and has modules left exits 1.
6. **Output.** Output from modules that did not pass is kept privately under the data root's `state/test-batches/` (folder 0700, file 0600), never to the agent. A batch's output is kept for 14 days or the 20 newest batches per repository, whichever is fewer, and the plugin's `purge` removes the folder; `PRIVACY.md` lists it beside the other private state. On stdout it prints one result line per module that ran, a batch summary and a compact failure summary. The exit is 0 when every module passed or failed only tests in the baseline, else 1.
7. **Receipts.** It writes one batch receipt (head, checkout identity, clean before and after, the module list, each module's result and counts, the baseline used, the time), metadata only, as worker mode A4 does for single runs. In worker mode it can record a module that did not fully pass as negative evidence. `verify_claim.py` never reuses a passing batch module.
8. **Metrics.** With usage metrics on, each batch runner records a `heavy_job` event with `run_s` and `wait_s`.

`run --batch` admits only module names (the dotted-name pattern `run` already checks). Discovery (`unittest discover`), shells and any other command are refused (exit 2). The full suite at the release point is the list of every test module, which `select_tests.py --all` prints.

### I4. Baseline, failure summary and clusters

1. **Baseline.** `heavy_run.py run --batch --baseline <ref>` compares against a cached baseline: the failing test ids (`module.Class.test`) of the base branch at its merge base with the head, kept under `state/test-baselines/<repository code>/<commit>.json`, metadata only. A missing baseline is built once by running the same module list at that commit in a clean worktree, through the same batch. A run reports only failures that are not in the baseline; baseline failures are counted and listed by id only.
2. **Failure summary.** `test_summary.py <batch id>` (new, beside `heavy_run.py`) reads the kept failure evidence and prints, per new failure: the test id, the exception class, the first line of the message cut to 160 characters, and the top frame inside the repository as `file:line`. Agents read this summary, never the raw output. For hosted CI, the merge check reads only the status bound to the pull request head.
3. **Clusters.** The same script groups failures by cause: the same top repository frame and the same normalized message (numbers, paths and hex ids replaced) are one cluster. It prints each cluster with its test ids and the modules to rerun. One cluster goes to one fixer; clusters whose fixes touch the same files are merged by the coordinator (one writer per file set).
4. **Receipt for the merge check.** The newest batch receipt at a head counts as that head's test evidence when its module list covers the modules `select_tests.py` picks for the pull request (the full list at the release point), every module ran, and every failure is in the baseline. A tie for newest at the head blocks the merge even when hosted checks pass.

### I5. The release point

1. **Owner.** The release coordinator, the session that cut the release branch.
2. **Start** (replaced by `version-flow.md` where a release branch is used). When every unit PR of the release has merged, or earlier when the owner says so; a unit that merges later gets its own ready point and a second release-point batch over its modules.
3. **Run.** One `heavy_run.py run --batch --baseline main` over the full module list at the release branch head. New failures are told from pre-existing ones by the baseline. A new failure is traced to its unit by bisecting over the release branch's first-parent merges (one per unit PR), about log2(N) runs of one module. A regression test that passes at the base while claiming a fix is reported as not red.
4. **Fixes** (replaced by `version-flow.md` where a release branch is used). The test-fix work is one part C unit, `test-fix/vX.Y.Z`, cut from the release branch: one task per cluster, each a normal worker brief with its cluster's failing tests as acceptance criteria. Fixers keep worker mode in full (the final `verify_claim.py`, its receipt and the accept gate). Its pull request into the release branch gets the review kinds its files need. A second release-point batch at the new head must report no new failure.
5. **Pre-existing failures.** Each is recorded in the release record with the owner's disposition; a failure in a module the release touched blocks the release PR (R4).
6. **Diagrams after fixes.** Part B's diagram pull request opens after the test-fix unit merges.

The release PR leaves draft when, at one release branch head, the release-point batch reports no new failure, `claude plugin validate .` and `check-references.py .` pass, every unit's deferred dispatches are closed, the `versioning` drift review is done and the diagram pull request has merged. Its base is `main`, so `merge_check.py` applies every gate; its checks line takes the release-point receipt, or hosted checks where hosted CI is on.

### I6. One pass, several review kinds

A reviewer family reads the diff once and may post each kind it is routed for (code, security, docs) as a separate marker, each its own comment through `post_review.py`, each recorded by its own accepted dispatch as today. Routing still assigns each kind to a family by its role (`review_route.py`); when two kinds route to the same family, one dispatch carries both. UI stays its own pass (`ui-review-gate` needs images). The floor of kinds and every independence rule are unchanged: each marker counts for its own kind only.

Code changes, landing later: `review_route.py` emits one dispatch per family with the list of kinds; `post_review.py` posts several markers from one report, one comment each; `ledger.py finish --review-url` needs no change (it already takes up to 8 URLs for one accepted review dispatch, `ledger.py:729`); `merge_check.py` counts each marker as today.

Rule text replacing the sentence in [docs/rules/reviews.md](../rules/reviews.md) "Review kinds" (owner decision, 10/12/2026; applied in this pull request):

> One review pass may post several kinds (owner decision, 10/12/2026, replacing the rule that one review pass no longer posts both markers): a reviewer family reads the diff once and posts each kind it was routed for as its own marker and comment, each recorded by its dispatch; each marker counts only for its kind (enforcer: `post_review.py`, `merge_check.py`).

### I7. Reviewer brief: changed files and consumers

`review_brief.py` (part E) adds an **Impact** list under Scope: each changed file with the files that consume it, built by script from `select_tests.py`'s file-to-test map, the Python imports of the changed modules, and the Markdown links and skill names `check-references.py` already resolves. The reviewer starts from that list instead of exploring the codebase; it may still open any file. The list holds repository paths only, never content.

### I8. Switch and surfaces

- **Settings**: two keys in the repository's approved project settings file, `.finolabs/vibecode/settings.json` (the file auto-merge's project scope uses), written only by `project_progress.py settings --set` after a yes:
  - `"deferred-tests"`: `"on"` or `"off"`; absent means on (the default). By default the merge check uses a batch receipt when the head has one and otherwise keeps the hosted rule; only the value `on` requires the receipt (12/12/2026): the batch runner starts only `python3 -m unittest`, so a repository in another language, or one using another Python runner, could never produce it. With `on` and no batch at the head, the local receipt of the approved check list (`checks.py run`, any command) counts as the batch (owner decision, 12/12/2026); splitting into modules and selecting tests use the Python test path. A whole-list run can compare eligible failures on the current base with `checks.py run --baseline <base sha>`. An unreadable or unapproved file means off, so a failure lands on per-task tests.
  - `"hosted-ci"`: `"on"` or `"off"`; absent means off, and an unreadable or unapproved file also means off.
  Scripts read them through `settings.py`, never `host.md` (owner rule, 10/12/2026: every script-read setting lives in settings.json). User scope has no key (R1).
- **`setup`**: a project-scope feature `/setup release` (`skills/setup/references/features/release.md`; one row in `skills/setup/references/menu.md`: `release` | project | release branch and test points). It asks neutral questions under [interview.md](../../skills/setup/references/interview.md), each after a preview: keep deferred testing (default) or go back to per-task tests; and, only when the repository already has a CI workflow, use hosted CI as a test point's runner. `/setup doctor` (`skills/setup/references/check.md`) reports both values.
- **`help`**: the `setup`, `verify` and `review-gate` help pages and `map.md` describe the test points and `/setup release`, each in the pull request that ships the behavior (I10), never before.
- **`update`**: an `upgrades.json` note pointing to `/setup release`, in the pull request that ships it (I10).
- **Rule text** for [CLAUDE.md](../../CLAUDE.md) "Reviews", after "One pull request per spec", and for "Checks before committing" (drafts; approved with the package, applied with the code):

> Deferred tests (owner decision, 10/12/2026; design in `docs/specs/review-scope.md` part I): unless the repository's approved project settings record `"deferred-tests": "off"`, tasks and stories run no tests, only `checks`' diff read and the lints; a unit at depth DEEP or with a security trigger keeps its task tests. The coordinator runs the modules `select_tests.py` picks in one `heavy_run.py run --batch` before the unit's pull request is marked ready; a release that carries two or more units collects them on a release branch `dev/vX.Y.Z` that runs the full suite once in one batch before its release pull request into `main`; a hotfix or external pull request is tested by itself. A run reports only failures outside the base branch's cached baseline, and agents read the failure summary, never raw logs. The runner is local; hosted CI counts only where `/setup release` turned it on (enforcer: `merge_check.py` for the receipt at the head; the rest is agent judgment, advisory).

> Checks before committing, first bullet of the tests item: with deferred tests on, run the lints before committing; the modules run at the unit's ready point.

### I9. Decisions and measures

Settled by owner decision, 10/12/2026, as recommended:

| # | Decision | Answer |
| --- | --- | --- |
| R1 | Where the switch lives | The project settings file only |
| R2 | How the release PR is reviewed | Coverage: `merge_check.py` gains a release mode for base `main` and head `dev/vX.Y.Z` that requires every non-merge commit in `main..head` to sit in the reviewed range of a merged unit PR with counted reviews of every kind its files need, and blocks on an open deferred dispatch; one docs review of the release record and changelog, plus code and security reviews of any uncovered range |
| R3 | Which units keep task-layer tests | Depth DEEP or a `security-review-gate` trigger (advisory, agent judgment: no script checks a brief's depth against its `Level: 0`) |
| R4 | Pre-existing failures | Recorded with the owner's disposition; one in a module the release touched blocks |

Settled earlier and not reopened: hosted CI on drafts (C1 rule 1; now opt-in, I8), reviewer-fixed blockers (C1 rule 4 and "Independence"), how a brief marks deferred tests (worker mode A3's exemption).

Follow-up, outside this spec (see I10): speed up the two slowest modules of the suite, `tests.test_decision_matrix` (264 seconds) and `tests.test_check_references` (178 seconds).

Measures for the next release, from the existing usage metrics (`skills/delegate/scripts/fnl_metrics.py:155-195`): review rounds (`merge_gate.rounds`, `merge.review_attempts`), review tokens per pull request (`review.review_tokens` by `pr`), wall time per pull request (the unit's first `task` or `router` event to its `merge`), test time and admission wait (`heavy_job.run_s`, `wait_s`) and merge blocks (`merge_gate.reasons`). Optional new fields, metadata only, through `SCHEMA`, `docs/specs/usage-metrics.md` and `PRIVACY.md`: `point` (`"ready"`, `"release"`, `"own"`) and `modules` (a count) on `heavy_job`. Baseline: the 0.3.x event files and the 0.4.0 figures above (7,698 s wall for 886 s of tests). Compare per merged unit the median wall time, review rounds, review tokens and the ratio of test time to wall time.

### I10. Code pull requests and follow-ups

Part I's code is larger than `PR size limit`, so it lands as units split by user story (I2, C1 rule 7), each one pull request into the release branch with its own tests run once at its ready point. Each carries the help, `check.md`, `map.md` and `upgrades.json` text for what it ships, and nothing describes a unit before it lands.

| Unit | Ships | Depends on |
| --- | --- | --- |
| `heavy_run.py run --batch` (separate branch) | I3, and the heavy-job gate grammar for the `run --batch ... --` form (`docs/specs/heavy-jobs.md` part D and the exception [Heavy-job gate](../rules/exceptions.md#heavy-job-gate); code review D4) | none |
| S1, `/setup release` | `features/release.md`, the menu row, the `deferred-tests` and `hosted-ci` keys in `project_progress.py` (every copy), the `check.md` report, the setup help (its auto-merge line no longer says hosted checks only; code review D3), the `map.md` row and the `upgrades.json` note | none; runs beside S2 |
| S2, one pass and several kinds | I6 in `review_route.py`, `post_review.py` and `merge_check.py`, the `merge-check.md` lane wording ("with ` lane=yes`"; code review D5) and the review-gate help line | none; runs beside S1 |
| S3, failure summary and baseline | I4: `test_summary.py`, the cached baseline (`--baseline`), and the retention, `purge` and `PRIVACY.md` lines for `state/test-batches/` | `heavy_run.py run --batch` |
| S4, the deferred checks line and the rest | I2's `merge_check.py` checks line (receipt at the head; a failing hosted check always blocks), carry, the proof nudge, the I7 Impact list in `review_brief.py`, and the verify and review-gate help | S1 (keys) and S3 (receipt) |

Order: the batch branch, S1 and S2 now; S3 after the batch merges; S4 last.

Follow-ups from round 1 of this spec's review, each for the unit named:

- **Baseline worktree (code review D6, S3).** I4.1 builds a missing baseline in a clean worktree. S3 names where that worktree lives (under the data root's private state, never inside the repository) and removes it when the baseline is written, keeping no other file.
- **Routed kinds (security review D3, S2).** Neither the ledger nor `merge_check.py` records which kinds a dispatch was routed for, so a dispatch routed for code could record a security marker. Independence still holds. S2 records the routed kinds per dispatch, or the rule stays advisory and says so.
- **Hosted annotations (security review D5, S3).** The merge check reads head-bound hosted status. Failure details come from the local batch summary.
- **Masked baseline failures (security review D6, S4).** A test already red at the base masks a new break in that same test. S4 lists the baseline-masked ids on a unit pull request's checks line, not only at the release point.
- **Suite speed-up.** `tests.test_decision_matrix` (264 seconds) and `tests.test_check_references` (178 seconds).
