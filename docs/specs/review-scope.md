# Review scope: per-kind carry and a generated review brief

Status: draft; spec only (no code); proposed for 0.4.0. Every question in section E waits for the owner. Nothing here changes a rule until the owner approves the `CLAUDE.md` text in section D.

## A. Why

Two gaps cost review rounds on 09/12/2026.

1. **Carry is all or nothing across kinds.** [Review carry](review-carry.md) keeps a posted verdict over a base merge only when the merge changes nothing of the pull request, with a `CHANGELOG.md` conflict as the one exception. When that fails, every kind the pull request needs starts again, including kinds whose files the merge never touched.
   - Pull request 509 changed two diagram sources (`docs/diagrams/delegation-sequence-dark.html` and `-light.html`), so it needed a UI review besides code and security. Its UI review approved at head `79d4691d`.
   - A second base merge then conflicted in `skills/update/references/upgrades.json` and `skills/help/references/skills/setup.md`, neither of which a UI review reads.
   - The UI verdict was dropped with the others, and a second UI review at `5ffce5cd` checked the same two unchanged diagram files.
2. **Every review brief is written by hand.** The pieces exist, but no single tool puts them together for one review:
   - `merge_check.py --kinds` decides which kinds a pull request needs.
   - [Review rounds](review-rounds.md) decides how deep a later round goes and what blocks.
   - The gate skills (`review-gate`, `security-review-gate`, `ui-review-gate`) hold the criteria.
   - The coordinator writes each brief by hand: the scope, the test budget, the criteria and the open findings. On 09/12/2026 four review runs timed out before posting. Each had a different test budget, and three reviews were running tests at the same time against the shared test lock.

Spec Kit does not cover this. `/speckit-analyze` checks that the spec, plan and tasks agree. `/speckit-checklist` writes checklists for the quality of requirements. Neither decides whether a pull request needs a review, which kinds, at what depth or against which criteria. The `code-review` skill from mattpocock/skills reviews a diff against standards and a spec. It does not decide whether a review is needed or how deep it goes. This spec adds no review engine; it composes the plugin's own rules.

## B. Per-kind carry

### B1. Rule

Today's carry stays as it is. This part adds a second, narrower way for one kind's verdict to carry when today's rule does not.

A counted verdict of kind `K` at head `H0` also counts at a later head `H1` when all of these hold:

1. **Same walk.** Every commit after `H0` up to `H1` is a base merge in review carry's sense: two parents, with the second already in the pull request's base. The same walk, the same isolated Git environment and the same error rule ("any doubt means a new review") apply.
2. **Kind scope.** `scope(K)` is the set of paths the classifier in [review kinds](review-kinds.md) gives kind `K`. It is taken at both heads, by old and new name for a rename.
3. **Untouched by the merge.** For every path in `scope(K)`, the blob at `H1` equals the blob in the tree that `git merge-tree` computes for the merge, and the merge reported no conflict on that path.
4. **Not changed on both sides.** No path in `scope(K)` was changed both by the pull request (merge base to `H0`) and by the base side the merge brought in. This mirrors decision 2 of review carry: a file changed on both sides gets a new review, even when the merge was clean.
5. **Static scope only.** Only the `ui` kind carries this way, and only when every `ui` path in the pull request is a diagram source (`docs/diagrams/*.html`). These are static illustrations: nothing else in the repository changes how they render. Question Q2 asks whether to widen this.
6. **Kept conditions.** Every other condition of today's carry still applies:
   - a `REWORK` at a newer head is never outvoted;
   - `--fallback-family` never carries;
   - an author without write access never carries;
   - an owner's approval stays bound to its head;
   - the hosted checks must pass at `H1`;
   - the head must be bound.

`code` and `security` never carry under this rule. Their scope covers every file that is not docs, and a change outside a file can still change what that file does. `docs` is required only when the pull request has no code kind. A docs-only pull request whose merge leaves its docs files untouched already carries under today's rule, so `docs` gains nothing from this one.

### B2. Enforcer

`merge_check.py` enforces this through the same `review_carry.py` walk. For each kind it prints one line saying how the verdict counts, plus a reason when it does not carry:

```
ok    ui review: APPROVE at 79d4691d, carried per kind (merge touched no ui path)
```

A kind that does not carry says why:

```
note  code review: no carry past 79d4691d (merge changed skills/update/references/upgrades.json)
```

`review_route.py` routes no review for a kind whose verdict carries, so no run is spent on it.

### B3. Acceptance

- **Pull request 509, replayed.** Run the check on `5ffce5cd`, with only the round-3 markers at `79d4691d` counted. The UI verdict carries; code and security do not.
- **Merge touches a diagram.** A synthetic base merge that edits a diagram source the pull request also changed: the UI verdict does not carry.
- **Pull request also changes a component.** The same pull request plus a `.tsx` file: no UI carry under this rule (B1.5).
- **Errors.** A missing object, a shallow clone or an unknown base: no carry, and the check answers as it does today.

## C. A generated review brief

### C1. What it prints

`review_brief.py <PR> --repo <owner/name> --kind <K>[,<K>] --head <sha>` prints a brief in the reviewer brief format of `handoff` and `review-gate`. It has these sections, in this order:

1. **Need.** For each requested kind: needed or not, and why. A kind needs no review when it is not in the floor from `merge_check.py --kinds` (plus the router marker's `add=`), or when a counted verdict already holds at this head, carry included. Such a kind is listed as `not needed: <reason>`, and the command exits non-zero when no requested kind is needed.
2. **Scope.** The paths in `scope(K)` at this head. For a later round that qualifies under [review rounds](review-rounds.md) 5.2, it also gives `Reviewed head:`, `Shared base:` and the delta D. Otherwise it gives `Scope: whole (<reason>)`.
3. **Depth.** It gives `Round:` and the blocking threshold from review rounds, under `## Proportion`.
   - Round 1, or a whole later review, follows the gate's own rules.
   - A qualifying later round blocks only on Critical and High findings.
4. **Criteria.** A fixed checklist per kind, taken from the gate skill that owns it. It names the reference to read, not a copy of it.
   - `code`: `review-gate` `references/reviewers.md`.
   - `security`: `security-review-gate`, plus its triggers that the changed paths hit.
   - `ui`: `ui-review-gate`, narrowed to the file types in scope. For a diagram source that means:
     - content matches the code and spec it illustrates;
     - the dark and light files carry the same content;
     - labels fit their boxes;
     - contrast holds in both themes;
     - the markup is valid;
     - no browser is launched.
   - `docs`: the docs match the code and the other docs they describe.
5. **Earlier findings.** The open ids each report must rule on, from review rounds 5.3, with comment links.
6. **Budget.**
   - At most `Review test modules` test modules (a new setting under `## Reviews`, default 4), run only through `heavy_run.py`, at most two per command.
   - Name the modules not run.
   - Write and post the comments before any optional checking.
7. **Fixed rules.** The text every review brief carries today:
   - read only; never print the environment or any credential; no CI logs;
   - the exact two marker lines per kind, with the routed model;
   - the head check before posting;
   - one comment per kind.

The coordinator adds one paragraph of its own: what the pull request changes and where a reviewer should look first. `brief_check.py` keeps checking the fields it checks today and adds `Need:` and the budget line.

### C2. Enforcer

- The script prints and decides nothing. Using it is advisory (agent judgment).
- `brief_check.py` warns when a review brief lacks the `Need:` or budget section.
- `review_route.py` and `merge_check.py` stay the enforcers of who reviews and what counts.

### C3. Acceptance

- **PR 509.** A brief for `ui` at `5ffce5cd`, with the round-3 UI marker at `79d4691d` posted, prints `not needed: carried per kind` once part B is built.
- **PR 525.** A brief for `ui` at `4506b332` lists the two `session-health` diagram files and the diagram checklist.
- **Later round.** A qualifying later round prints the delta and the Critical/High threshold.
- **Budget.** Every printed brief carries the test budget.

## D. Rule text for `CLAUDE.md` (for the owner's approval)

Appended to the "Review carry" paragraph:

> Per-kind carry (owner decision, DD/12/2026; design in `docs/specs/review-scope.md`): when the rule above does not carry, a `ui` verdict still carries over base merges that leave every `ui` path of the pull request equal to git's automatic merge, with no conflict on such a path and no such path changed on both sides, and only when every `ui` path of the pull request is a diagram source (`docs/diagrams/*.html`). Every other condition above applies. `code`, `security` and `docs` carry only under the rule above (enforcer: `merge_check.py`).

## E. Open questions for the owner

| # | Question | Recommendation | Alternative |
| --- | --- | --- | --- |
| Q1 | Build per-kind carry (B) for 0.4.0? | Yes. It is narrow, uses the existing walk, and would have saved one review run on 09/12/2026. | Leave it for 0.4.1. |
| Q2 | Should `ui` also carry for UI files that can render differently when code around them changes (`.tsx`, `.css`)? | No. A change outside the file can change what it renders, and the gate cannot prove otherwise from the tree. | Carry when the merge changed no file the pull request changed outside docs. |
| Q3 | Build the generated brief (C) for 0.4.0? | Yes, with `Review test modules: 4` as the default. | Only add the budget and `Need:` lines to the brief template, with no script. |
| Q4 | Should `merge_check.py --auto-merge` warn when merging this pull request would cost another approved open pull request its carry (merge order)? | Yes, as a `note` line that never blocks: on 09/12/2026, merging 525 before 509 cost 509 a full round. | No check; merge order stays agent judgment. |

## F. Out of scope

- Changing what counts as an independent review, or who routes it.
- Changing review rounds' delta, threshold or stop rule.
- Carrying `code` or `security` per kind.
