# Review scope: one pull request per spec, diagrams per release, owner exceptions, a generated review brief and a release integration branch

Status: in progress for 0.4.0; the spec and its code land in one pull request (part C0). Owner decision 09/12/2026 settles part B; owner decisions 09/12/2026 also settle parts C and D; owner decisions 09/12/2026 settle Q3 to Q6 in section G as recommended; owner decision 10/12/2026 settles Q7 as recommended: an exception may name the author's own family. The `CLAUDE.md` text of section F was approved on 09/12/2026 by a Codex advisor under the owner's delegation, with the changes recorded in `CLAUDE.md`, which governs where the two differ. Part I (release integration branch, owner decision 10/12/2026 to design around the 0.4.0 flow) is a draft with four decisions open.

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
4. **One writing family per branch.** Every task of one integration branch is written by one model family, so another family can review it independently. A branch that two families wrote needs a third family or a higher model to review it (the "Independence" rule in `CLAUDE.md`).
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

1. **Two choices only.** When `review_route.py` finds no independent reviewer with quota for a kind (another family out of quota, or the same-family rule), the coordinator asks the owner one question with two answers: wait until a named time (the earliest quota reset it can read), or grant an exception for this pull request. It does not offer to edit `host.md`, the assignment matrix or any other shared setting.
2. **The exception is one comment.** The owner grants it with one comment on the pull request whose first line is `<!-- fnl-exception kind=<kind> head=<sha> reviewer=<family> -->`, posted from the owner's own account: the account the user's own host CLI is logged into on the machine that runs the scripts (`gh api user` on GitHub, the equivalent on another forge); vibecode checks nothing more about who that is (owner decision, 09/12/2026). A comment by any other account, another admin included, is not an exception; when the logged-in account cannot be read, no exception counts. It covers that kind, that head and that reviewer family only. The named family may be an author family of the pull request (Q7, owner decision 10/12/2026).
3. **Routing and the ledger accept it.** `review_route.py --pr <n>` reads the exception and routes that kind to the named family. `ledger.py start` accepts that family for that pull request, kind and head, and records the exception comment's id.
4. **It never counts as independent.** The review marker's second line names the exception: `Reviewer: <family> model=<id> exception=<comment-id>`. `merge_check.py` counts the review as an owner exception, prints a line saying so, and never as an independent review; under `--independent` (the away merge gate) it prints `MERGE OWNER ONLY` instead of `MERGE OK` and records no away receipt, and under auto-merge it also prints `AUTO-MERGE NO`, so the owner merges it by hand. The ledger decides as well as the marker: a review whose dispatch recorded an exception counts only as that exception, so a marker that does not name it counts for nothing, and such a review is never a review rounds baseline.
5. **Bound to its head.** An exception covers only the head it names (owner decision, 09/12/2026). Review carry never extends it: after any new commit, a clean base merge included, a review made under it no longer counts. A new exception for the new head never restores that old review: it lets a fresh review run, whose ledger dispatch and marker name the new head, the kind, the family and the new exception's id, and that review still never auto-merges.

### D2. Enforcer

`review_route.py`, `ledger.py` and `merge_check.py` (script), reading only comments whose author equals the login the user's own host CLI reports on that machine, and failing closed when it cannot be read. Rule 1 is advisory (agent judgment). The hosted `merge-check` status runs under the workflow's token, which names no owner, so it counts no exception and says so in a `note`; a pull request that relies on one is merged by the owner by hand after the local merge check.

### D3. Acceptance

- **No exception.** The route refuses an out-of-route reviewer, as today.
- **Exception at the head.** The route and the ledger accept the named family for that kind; `merge_check.py` prints the exception line and `AUTO-MERGE NO`.
- **Clean base merge after an exception.** A base merge that review carry would accept follows an exception-backed approval: `merge_check.py` does not count the old approval at the new head, neither after the merge alone nor after a new exception alone; only a fresh review at the new head under the new exception counts, and it prints `AUTO-MERGE NO`.
- **Exception at an older head, or by another account.** Ignored; an exception by an admin who is not the logged-in account is ignored, also on an organization-owned repository, where the logged-in account is accepted.
- **Login unreadable.** The host CLI reports no login: every exception is ignored.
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
3. **Depth.** `Round:` and the blocking threshold under `## Proportion`, as review rounds 4.1 states it:
   - round 1 and a whole later round: the gate's own blocking rule;
   - a qualifying later round: a finding blocks only when it would block in round 1 and is Critical or High;
   - security: `NEEDS-VALIDATION` always blocks, in every round.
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

### E2. Enforcer

- The script reports what the gate scripts decide. Using it is advisory (agent judgment).
- `brief_check.py` keeps checking the fields it checks today and warns when a review brief lacks the `Need:` or budget section.
- `review_route.py` and `merge_check.py` stay the enforcers of who reviews and what counts.

### E3. Acceptance

- **Kind not required.** A brief for `ui` on a pull request whose required set has no `ui`: `not needed: not in the required set`.
- **Same-head retry.** A `REWORK` of kind `code` at this head, with a retry permitted: `needed`, with its open ids under earlier findings.
- **Stop.** A kind under review rounds' stop rule: `stopped:` with the checkpoint.
- **Qualifying security round.** The brief keeps the `NEEDS-VALIDATION` line.
- **No eligible baseline.** The same merge base, but the baseline review was by an author family: `Scope: whole`.
- **Mixed pull request.** Code and docs changed: docs is `covered by code`.
- **Budget.** Every printed brief carries the test budget.

## F. Rule text for `CLAUDE.md` (approved 09/12/2026)

The drafts below were approved with editorial changes (an advisor of another model family, under the owner's delegation, 09/12/2026); the approved paragraphs, on diagrams, one pull request per spec and owner exceptions, are in [CLAUDE.md](../../CLAUDE.md) and govern.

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

## I. Release integration branch

Status: draft, four owner decisions open (I8). Owner decision, 10/12/2026: design the plugin around the flow 0.4.0 ran, which adds one layer above part C. Line numbers below are those of `dev/v0.4.0` at `2f28f1c9`.

### I1. What the layer adds

Part C lands each spec as one unit: an integration branch, tasks on sub-branches merged locally, one draft pull request, one review when ready. Worker mode (`docs/specs/worker-mode.md`) makes the delegate's single `verify_claim.py` run and its receipt the task layer's test evidence. 0.4.0 added a **release branch** above the units:

1. The coordinator cuts `dev/vX.Y.Z` from `main` for a release that carries two or more units (specs or pillars).
2. Each unit's integration branch is cut from the release branch, and its pull request (a **unit PR**) targets the release branch. Part C applies to it unchanged except for the deltas in I3.
3. Tests run once, in a **test phase** on the release branch after the unit PRs merge (I4).
4. One **release PR** takes the release branch into `main` and passes every gate in full (I5).

A single unit, a hotfix, an external contributor's pull request and a security fix to released code keep part C with `main` (or `release/X.Y`) as base. The release branch is one branch per release, cut from `main` and deleted after the release PR merges; it is not the long-lived `develop` branch that part H leaves out of scope.

### I2. Terms

- **Release branch**: `dev/v<MAJOR>.<MINOR>.<PATCH>`, a SemVer core with no suffix. The pattern is fixed, so a repository cannot widen the relaxed set by naming.
- **Unit PR**: a part C pull request whose base is a release branch in a repository with the layer on (I7).
- **Test phase**: the one run of the suite on the release branch, its failure clusters and the one test-fix unit (I4).
- **Release PR**: the pull request from the release branch into `main`.

### I3. Deltas while the layer is on

Each row changes a rule only for a unit PR and the tasks and stories inside it. The release PR, the test-fix unit's own tasks (I4) and every pull request with another base keep the rule as written.

**Versus part C.**

| Rule | Part C today | With the release layer |
| --- | --- | --- |
| C1 rule 1 | The integration branch is cut from `main`; its draft opens at once so CI runs | Cut from the release branch; the draft targets it. CI still runs on the draft, but its result never blocks the unit PR (I3 `merge_check.py` row) |
| C1 rule 2 | A task merges into the integration branch "when it passes its own tests and `checks`" | A task merges when it passes `checks`' diff read and the lints (`claude plugin validate .`, `check-references.py`). Its tests are written and committed, not run; running them moves to the test phase. Decision I8-R3 keeps the run for some units |
| C1 rule 3 | Inside a draft, each story passes its own `checks` and tests before the next | Each story passes its `checks` and lints; story tests move to the test phase |
| C1 rule 5 | Base merges take `main` | Base merges take the release branch; the carry walk and binding rules are unchanged |
| C1 rule 7 | A pull request past `PR size limit` is split by pillar | Unchanged for unit PRs. The release PR is the exception: it is never split; its reviews follow I5 |
| Part E, brief budget | `Review test modules` (default 4) per review | 0 for a unit PR: reviewers read tests as code and run none. The brief names every test module the diff adds or changes as "run in the test phase" |

Unchanged from part C, and so not restated: one draft per unit before the first task, sub-branches and local merges by the writing family, `ledger.py bind-head`, one writing family per branch (a reviewer that commits a fix becomes a second writing family, and C1 rule 4 then routes the review to a third family or a higher model), review only when ready, follow-ups join the open unit, rule and code together.

**Versus worker mode.**

| Rule | Worker mode today | With the release layer |
| --- | --- | --- |
| A3, final step | An implementation brief's "Tests to run" ends with one `verify_claim.py` run; `brief_check.py` refuses its absence (`rule_8_final_verify`) except at `Level: 0` or a section starting `None.` | A unit PR's task brief uses the existing exemption: `Level: 0` and a "Tests to run" section starting `None. Deferred to the release test phase (vX.Y.Z).`, followed by the test modules the task writes or changes. No `brief_check.py` change |
| A3a, A4, accept | `ledger.py finish --outcome accepted` refuses without a passing receipt for the checkout's head (`ledger.py:694-712`, `skills/delegate/references/accept.md:3,8`) | A new outcome path, `--verification deferred --release vX.Y.Z`, accepts the dispatch with verification owed to that release. `--accept-unverified` (`ledger.py:732-740`) stays for work with nothing to check. The test phase closes deferred dispatches (I4.6) |
| A4, test receipts | `heavy_run.py` writes per-dispatch test receipts in worker mode; `verify_claim.py` reuses them | Unchanged; the test-fix unit's fixers use them as today |
| A5, tiers | Whoever accepts a dispatch owns its verification | Unchanged; for a deferred dispatch the release coordinator owns it |

**Rules outside part C and worker mode.**

| Where | Rule today | With the release layer |
| --- | --- | --- |
| [CLAUDE.md](../../CLAUDE.md) "Checks before committing" | Run the modules `select_tests.py` lists before committing; the full suite runs in CI and before a release tag | On a unit PR, run the lints only; the module runs move to the test phase. Unchanged elsewhere |
| `skills/verify/SKILL.md:17-19` | Targeted tests at checkpoints; a full suite only when the owner asks | A checkpoint on a unit PR is the diff read and the lints. Turning the layer on is the owner's standing ask for one full suite per release, in the test phase |
| `skills/review-gate/SKILL.md:48-49` | Each runtime fix gets a regression test that fails without it; verify the fix | The regression test is written and reviewed on the unit PR; it runs, and must fail at the merge base, in the test phase (I4.3) |
| `merge_check.py:475` `checks()`, its call at `:1138-1155`; `skills/review-gate/references/merge-check.md:23,35` | Every hosted check on the head must pass; a failed or pending check blocks | For a unit PR the line reads `ok    checks: deferred to the test phase (base dev/vX.Y.Z); hosted: <state>` and never blocks. The merge-state (conflict) check stays |
| `merge_check.py:864` `local_receipt()`; `merge-check.md:11` | Lightweight CI's local-receipt mode requires a matching head receipt | Not required for a unit PR |
| `merge_check.py:892` `merge_tree_receipt()` | The merge-tree gate needs a receipt for the current base and head | Not required for a unit PR; the test phase tests the merged tree itself |
| [CLAUDE.md](../../CLAUDE.md) "Reviews", review carry paragraph; `merge_check.py:126-150` | Carry needs hosted checks passed on the final head | For a unit PR, carry needs no hosted checks; every other carry condition stays |
| `scripts/proof_nudge.py:1-20`; `.claude-plugin/hooks.json:135-157` | One line at the end of a turn that committed a head with no receipt | Silent when the layer is on and the checkout's branch is neither a release branch nor `main`; one more local read (the project settings key), recorded in `docs/specs/proof-nudge.md` |

Unchanged everywhere: review kinds (`merge_check.py --kinds`), independence, the same-family fallback, owner exceptions (part D), review rounds and their stop rule (`review_route.py`), auto-merge's own check, `heavy_run.py` limits (`docs/specs/heavy-jobs.md:83`, default 90 minutes per job) and the `versioning` release gate (`skills/versioning/SKILL.md:45`). A security review runs on every unit PR whose kinds include it and is never moved to the release PR.

### I4. The test phase

1. **Owner of the phase.** The release coordinator, the session that cut the release branch. It runs the suite, clusters failures and dispatches fixers under `delegate` "Keep or hand off".
2. **Start.** When every unit PR of the release has merged, or earlier when the owner says so; a unit PR that merges after the start gets a second pass over the modules it touches.
3. **Run.** Open the release PR as a draft at once: `validate.yml` runs the full suite in four shards on its head (`.github/workflows/validate.yml:155-164`, `scripts/ci_shard.py`), outside the local lock and the 90-minute cap, and its result decides green. Locally, run modules only to reproduce and cluster, through `heavy_run.py`, at most two per command; a run that hits the cap (exit 124) is split further. In 0.4.0 the whole suite in one local command hit the cap; running by module removes that failure. Without hosted CI, the four shards run locally one at a time (`heavy_run.py run -- python3 scripts/ci_shard.py <n> 4`); four passing shards at one head count as one full run.
4. **New or pre-existing.** Run each failing test's module at the release branch's merge base with `main`, in a clean worktree. Failing there too: **pre-existing**, recorded in the release record (decision I8-R4). Passing there: **new**. The release branch's first-parent history has one merge per unit PR, so bisecting over those merges finds the unit in about log2(N) runs of one module (four for ten units). A regression test that passes at the merge base while claiming a fix is reported as not red.
5. **Clusters and the test-fix unit.** Group new failures by module and failing assertion or exception class at the same top repository frame; merge clusters that bisect to the same unit with overlapping modules, or whose fixes touch the same files. The test-fix work is one part C unit, `test-fix/vX.Y.Z`, cut from the release branch: one task per cluster on its own sub-branch, run in parallel up to the repository's limit, each a normal worker brief whose failing tests are its acceptance criteria. Fixers keep worker mode in full: the final `verify_claim.py` run, the receipt and the accept gate. The unit's one pull request into the release branch gets the review kinds its files need, and its checks line is the normal one.
6. **Closing deferred dispatches.** The green full run at the release head closes every dispatch of the release accepted with `--verification deferred`: one `ledger.py` command records that head and run as their verification.
7. **Diagrams after fixes.** The release's diagram pull request (part B) opens after the test-fix unit merges, so a fix that changes what a diagram shows is drawn once.

### I5. The release PR

Its base is `main`, so every gate applies unchanged: hosted checks green on its head, the local-receipt and merge-tree gates where on, carry only under its own rules, and the owner's go to merge. It leaves draft when, at one release branch head:

1. the hosted full suite passed, or four local shard runs did;
2. `claude plugin validate .` and `check-references.py .` pass;
3. every new failure is fixed and every pre-existing failure has the owner's disposition;
4. every deferred dispatch of the release is closed;
5. the `versioning` drift review is done and part B's diagram pull request has merged.

Its diff is the whole release, far past `PR size limit`, and reviewing it whole repeats every unit review. Decision I8-R2 settles how it is reviewed.

### I6. What the owner approves

1. Turning the layer on for a repository, through `/setup release` (I7).
2. Each release branch and the units it carries, recorded in the release record before the first unit PR.
3. Starting the test phase while a unit PR is still open.
4. The disposition of each pre-existing failure.
5. The release PR merge and the tag, as today.

### I7. Switch and surfaces

- **Setting**: one key in the repository's approved project settings file, `.finolabs/vibecode/settings.json` (the file auto-merge's project scope uses, `docs/specs/auto-merge.md:32`): `"release_layer": "on"` or `"off"`; absent means off. Every script that reads it (`merge_check.py`, `ledger.py`, `proof_nudge.py`) reads it through `settings.py`, never `host.md` (owner rule, 10/12/2026: every script-read setting lives in settings.json). An unreadable or unapproved file reads as off, so a failure lands on part C as written.
- **`setup`**: a new project-scope feature, `/setup release`, in `skills/setup/references/features/release.md`, with one row in `skills/setup/references/menu.md`: `release` | project | release branch and test phase. Run from inside the repository, it asks one neutral on/off question under [interview.md](../../skills/setup/references/interview.md) (neutral Yes and No, none preselected or recommended; a default or timeout never counts as the yes), after a preview of the I3 deltas and of what stays (I3 "Unchanged everywhere", I5). Yes writes `"release_layer": "on"` and No writes `"off"` to the project settings file through `project_progress.py settings --set release_layer=on|off`, the writer auto-merge's project scope uses. The default stays off. The `setup` check (`skills/setup/references/check.md`) reports the value and any open release branch.
- **`help`**: a page for the release layer that names `/setup release`, a line in `map.md` under the setup features, and pointers from the `verify`, `review-gate`, `delegate` and `versioning` skill pages.
- **`update`**: an `upgrades.json` note for the release that ships it: "may act: turn on the release layer with `/setup release`".
- **Rule text**: one paragraph after "One pull request per spec" in [CLAUDE.md](../../CLAUDE.md) "Reviews" and one clause in "Checks before committing", approved before the code's pull request leaves draft (C1 rule 8). Draft:

> Release integration branch (owner decision, 10/12/2026; design in `docs/specs/review-scope.md` part I): when the repository's approved project settings record `"release_layer": "on"`, a release that carries two or more units collects them on one release branch `dev/vX.Y.Z` cut from `main`. Each unit follows "One pull request per spec" with the release branch as its base, except that its tasks and stories run no tests: the tests they write run once in the release's test phase, and `merge_check.py` reports a unit pull request's hosted checks as deferred and requires no local or merge-tree receipt for it. Review kinds, independence, rounds and exceptions are unchanged. The release pull request into `main` passes every gate in full, after a full suite green at its head and every deferred dispatch closed (enforcer: `merge_check.py`, `ledger.py`; the test phase is agent judgment, advisory).

### I8. Decisions

Open, each with a recommended answer:

| # | Decision | Recommended answer |
| --- | --- | --- |
| R1 | Where the switch lives: the project settings file only, or also a user-scope default in `<data root>/settings.json` | Project settings only: the layer is a property of how a repository releases, and one place keeps one source of truth |
| R2 | How the release PR is reviewed: a coverage check, or a whole re-review split by seam | Coverage: `merge_check.py` gains a release mode for base `main` and head `dev/vX.Y.Z` that requires every non-merge commit in `main..head` to sit in the reviewed range of a merged unit PR with counted reviews of every kind its files need, blocks on an open deferred dispatch, and leaves one `docs` review of the release record and changelog plus code and security reviews of any uncovered range |
| R3 | Which units keep the task layer's test run (C1 rule 2 and worker mode A3 as written) | Units at depth DEEP or with a `security-review-gate` trigger keep it: an early red there costs less than a cluster in the test phase. Every other unit defers, as 0.4.0 did |
| R4 | Pre-existing failures: block the release PR, or record them with a disposition | Record each with the owner's disposition; a failure in a module the release touched blocks |

Settled elsewhere, dropped from the first draft of this part:

- **Hosted CI on unit PRs** is settled by C1 rule 1: the draft opens so CI runs. The only delta is that its result does not block (I3).
- **Reviewers who fix their own blockers** are settled by C1 rule 4 and the "Independence" rule: the fixing family becomes a writing family, and a third family or a higher model reviews.
- **How a brief says tests are deferred** is settled by worker mode A3's existing exemption (`Level: 0` and a section starting `None.`), so no new `Level` token and no `brief_check.py` change.

### I9. Measure

The claim to confirm next release: less wall time and fewer tokens per merged unit PR than part C alone, with no more defects reaching `main`.

| Measure | Source today | Gap |
| --- | --- | --- |
| Review rounds per pull request | `merge_gate.rounds`, `merge.review_attempts` (`skills/delegate/scripts/fnl_metrics.py:166-176`) | none |
| Review tokens per pull request | `review.review_tokens` by `review.pr` (`fnl_metrics.py:162-165`) | implementation tokens per dispatch are not events; read them from the ledger's dispatch records where present |
| Wall time per pull request | the first event of the unit's task ids (`task`, `router`) to its `merge` event | none beyond joining by task id |
| Test time | `heavy_job.run_s`, `wait_s`, `pr` (`fnl_metrics.py:177-180`) | which layer a run belongs to |
| Merge blocks | `merge_gate.reasons`, `passed` | none |
| Release wall time and test-phase size | git (release branch cut to tag); the release record (cluster count, test-fix PR size) | not events |

One optional field closes the gap: `layer` (`"release"` or absent) on `merge_gate`, `merge` and `heavy_job`, plus `phase` (`"test"`) on `heavy_job`: fixed words, metadata only, added through `SCHEMA`, `docs/specs/usage-metrics.md` and `PRIVACY.md`. Baseline: the 0.3.x event files where metrics consent was on. Compare per merged unit PR the median wall time, median review rounds, total review and implementation tokens and total `heavy_job.run_s`, then the release's wall time, cluster count and test-fix size, and record the comparison in the next release record.
