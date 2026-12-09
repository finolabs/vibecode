# Review scope: diagrams in one pull request per release, and a generated review brief

Status: draft; spec only (no code); proposed for 0.4.0. Owner decision 09/12/2026 settles part B; questions Q3 and Q4 in section E wait for the owner. Nothing here changes a rule until the owner approves the `CLAUDE.md` text in section D.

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

1. **Feature pull requests leave diagrams alone.** A pull request that changes what a diagram shows leaves `docs/diagrams/` unchanged and adds one row to the release record's drift review: the diagram, and what in it no longer matches. Its review kinds then follow its own files, so it needs no UI review for a diagram.
2. **One diagram pull request per release.** Before the release tag, one pull request redesigns every diagram the drift review lists, against the repository at that time, and nothing else apart from the alt text and links that describe those diagrams. It needs the kinds its files need today: docs and UI for diagram sources (`merge_check.py`).
3. **One UI review, done once.** That pull request's UI review covers every redesigned diagram in one pass. A base merge into it that conflicts outside `CHANGELOG.md` still needs new reviews under today's carry rule; since it changes only diagrams and their descriptions, such conflicts should be rare.
4. **The release waits for it.** The release gate in `versioning` lists an open drift row for a diagram as not done until the diagram pull request has merged or the owner defers the row.

### B2. Enforcer

- Rules 1, 2 and 4 are advisory (agent judgment, the review gate, and the release drift review). Question Q5 asks whether `merge_check.py` should also print a `note` line, never blocking, when a pull request other than the release's diagram pull request changes `docs/diagrams/`.
- Review kinds, independence and carry stay as `merge_check.py` enforces them today.

### B3. Acceptance

- **Feature pull request.** A pull request changing a skill a diagram shows, with a drift row and no diagram edit: `merge_check.py --kinds` prints no `ui`.
- **Diagram pull request.** The 0.4.0 diagram pull request changes only `docs/diagrams/` and the alt text and links that describe them, closes every drift row it lists, and merges with one docs and one UI review.

## C. A generated review brief

### C1. What it prints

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

### C2. Enforcer

- The script reports what the gate scripts decide. Using it is advisory (agent judgment).
- `brief_check.py` keeps checking the fields it checks today and warns when a review brief lacks the `Need:` or budget section.
- `review_route.py` and `merge_check.py` stay the enforcers of who reviews and what counts.

### C3. Acceptance

- **Kind not required.** A brief for `ui` on a pull request whose required set has no `ui`: `not needed: not in the required set`.
- **Same-head retry.** A `REWORK` of kind `code` at this head, with a retry permitted: `needed`, with its open ids under earlier findings.
- **Stop.** A kind under review rounds' stop rule: `stopped:` with the checkpoint.
- **Qualifying security round.** The brief keeps the `NEEDS-VALIDATION` line.
- **No eligible baseline.** The same merge base, but the baseline review was by an author family: `Scope: whole`.
- **Mixed pull request.** Code and docs changed: docs is `covered by code`.
- **Budget.** Every printed brief carries the test budget.

## D. Rule text for `CLAUDE.md` (for the owner's approval)

In "Docs that describe the product", the list loses "and the `docs/diagrams/` sources", and this sentence follows the list:

> The `docs/diagrams/` sources are the exception (owner decision, 09/12/2026; design in `docs/specs/review-scope.md`): a pull request that changes what a diagram shows leaves the diagram unchanged and records the drift in the release record's drift review, and one pull request per release redesigns every diagram that drifted, against the repository at that time, with its own docs and UI reviews, before the release is tagged (enforcer: review gate and agent judgment, advisory).

## E. Open questions for the owner

| # | Question | Recommendation | Alternative |
| --- | --- | --- | --- |
| Q1 | Build per-kind carry for 0.4.0? | Settled 09/12/2026: no. Diagrams move to one pull request per release (part B). | |
| Q2 | Carry `ui` for `.tsx` or `.css` files? | Withdrawn with Q1. | |
| Q3 | Build the generated brief (C) for 0.4.0? | Yes, with `Review test modules: 4` as the default. | Only add the budget and `Need:` lines to the brief template, with no script. |
| Q4 | Should `merge_check.py --auto-merge` warn when merging this pull request would cost another approved open pull request its carry (merge order)? | Yes, as a `note` line that never blocks: on 09/12/2026, merging 525 before 509 cost 509 a full round. | No check; merge order stays agent judgment. |
| Q5 | Should `merge_check.py` print a `note` line, never blocking, when a pull request other than the release's diagram pull request changes `docs/diagrams/`? | Yes: it reminds the author before a reviewer spends a UI review on it. | No; agent judgment only. |

## F. Out of scope

- Changing what counts as an independent review, or who routes it.
- Changing review rounds' delta, threshold or stop rule.
- Carrying any review kind per kind.
- Changing which base merges count toward no author family.
