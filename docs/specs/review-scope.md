# Review scope: per-kind carry and a generated review brief

Status: draft; spec only (no code); proposed for 0.4.0. Every question in section E waits for the owner. Nothing here changes a rule until the owner approves the `CLAUDE.md` text in section D.

## A. Why

Two gaps cost review rounds on 09/12/2026.

1. **Carry is all or nothing across kinds.** [Review carry](review-carry.md) keeps a posted verdict over a base merge only when the merge changes nothing of the pull request, with a `CHANGELOG.md` conflict as the one exception. When that fails, every kind the pull request needs starts again, including kinds whose files the merge never touched.
   - Pull request 509 changed two diagram sources (`docs/diagrams/delegation-sequence-dark.html` and `-light.html`), so it needed a UI review besides code and security. Its first UI review approved at head `79d4691d`.
   - A second base merge then conflicted in `skills/update/references/upgrades.json` and `skills/help/references/skills/setup.md`. Neither file is a diagram, and neither changes how a diagram renders.
   - The UI verdict was dropped with the others, and a second UI review at `5ffce5cd` checked the same two unchanged diagram files.
2. **Every review brief is written by hand.** The pieces exist, but no single tool puts them together for one review:
   - `merge_check.py` decides which kinds a pull request needs: the floor from the changed files plus the router marker's `add=`.
   - [Review rounds](review-rounds.md) decides how deep a later round goes and what blocks.
   - The gate skills (`review-gate`, `security-review-gate`, `ui-review-gate`) hold the criteria.
   - The coordinator writes each brief by hand: the scope, the test budget, the criteria and the open findings. On 09/12/2026 four review runs timed out before posting. Each had a different test budget, and three reviews were running tests at the same time against the shared test lock.

Spec Kit does not cover this. `/speckit-analyze` checks that the spec, plan and tasks agree. `/speckit-checklist` writes checklists for the quality of requirements. Neither decides whether a pull request needs a review, which kinds, at what depth or against which criteria. A published `code-review` skill reviews a diff against standards and a spec; it does not decide whether a review is needed or how deep it goes. This spec adds no review engine; it composes the plugin's own rules.

## B. Per-kind carry

### B1. What a carried UI verdict covers

A UI review of a diagram source judges how it renders: layout, label fit, contrast, and agreement between its dark and light files. Whether its content matches the code and specs it illustrates is also checked by the review that reads the content: the code review when the pull request has a code kind (a code review also covers the docs in it), else the docs review. Under this rule that review never carries (B2.7), so it runs again at the new head and rechecks the content.

The rule therefore carries only the rendering part of a UI verdict, over a dependency set that a base merge must leave untouched.

### B2. Rule

Today's carry stays as it is. This part adds a second, narrower way for a `ui` verdict to carry when today's rule does not.

**Dependency set.** `dep(ui)` is:

- every diagram source (`docs/diagrams/*.html`, as the classifier in [review kinds](review-kinds.md) defines it) that the pull request changes, by old and new name for a rename; and
- the theme counterpart of each such file (the same name with `-dark` and `-light` swapped), when it exists at either head.

A counted `APPROVE` of kind `ui` at head `H0` also counts at a later head `H1` when all of these hold:

1. **Diagrams only.** Every path the classifier gives `ui` in the pull request is a diagram source, and `dep(ui)` is not empty. A `ui` kind added only through the router marker's `add=`, with no diagram path, has an empty set and never carries this way.
2. **Self-contained.** At `H0` and at `H1`, every file in `dep(ui)` is written in a closed subset of HTML, SVG and CSS that the script accepts positively, so no repository file other than itself can change how it renders. The script parses each file and refuses carry on any construct the subset does not list, however well-formed, and on anything it cannot parse with certainty. The lists are code, never read from a repository file:
   - **Elements:** `html`, `head`, `meta`, `title`, `link`, `style`, `body`, `div`, `h1`, `p`, and the SVG elements `svg`, `defs`, `desc`, `marker`, `g`, `path`, `line`, `rect`, `circle`, `polygon`, `text`.
   - **Attributes:** `lang`, `charset`, `name` and `content` on `meta` (`viewport` only), `rel` and `href` on `link`, `class`, `id`, `role`, `aria-labelledby`, `aria-describedby`, and the SVG geometry and presentation attributes `xmlns`, `viewBox`, `width`, `height`, `x`, `y`, `x1`, `y1`, `x2`, `y2`, `cx`, `cy`, `r`, `rx`, `d`, `points`, `refX`, `refY`, `markerWidth`, `markerHeight`, `orient`, `fill`, `stroke`, `stroke-width`, `stroke-dasharray`, `stroke-opacity`, `marker-end`, `text-anchor`, `font-family`, `font-size`, `font-weight`, `font-style`, `letter-spacing`, and `style`. No other attribute.
   - **Values:** a `link` has `rel="stylesheet"` or `rel="preconnect"` and an `https:` `href` whose host is `fonts.googleapis.com` or `fonts.gstatic.com`, font services that cannot serve repository content. `marker-end` is `url(#<id>)` naming an element of the same file. `style` and the SVG presentation attributes (`fill` through `letter-spacing` above) follow the CSS value rule below. Every other attribute value, except `xmlns` with its fixed SVG namespace, holds no `(` and no `:`.
   - **CSS** (in `style` elements and `style` attributes): the at-rule `@media` with width conditions only, and no other; property and presentation values whose only functions are `var()`, `rgb()` and `rgba()`; quoted strings only in `font-family`. No `url()`, `image-set()`, `image()`, `@import`, `@font-face` or other function or at-rule.

   Today's 20 diagram sources fit this subset. A diagram that needs more is reviewed again until the owner widens the lists.

3. **Each step is a base merge.** The walk is review carry's isolated first-parent traversal from `H1` back to `H0`. Each commit `M` on it has two parents, `P` (first) and `S` (second), with `S` already in the pull request's base. The same isolated Git environment and the same error rule ("any doubt means a new review") apply.
4. **Each step leaves the set untouched.** For every path in `dep(ui)`, at every step:
   - the tree entry at `M` is the same regular file (mode `100644`, same blob) as at `P`, or absent at both; and
   - the base side did not change it: the entry at `S` equals the entry at the merge base of `P` and `S`.

   A step that changes, adds or removes any such path, or that brings in a base-side change to one, ends the carry. This covers a base change to the theme counterpart the pull request did not edit.
5. **Only `APPROVE` carries.** A `REWORK` is never carried and never outvoted. A newer head with a `REWORK` of kind `ui` ends the carry.
6. **Steps keep their authors.** A step that review carry's own rule does not accept (a whole-verified merge) is not one under this rule either: it counts toward the author families of whoever made it, and its head must be bound (`ledger.py bind-head`, or the finish of the base-merge dispatch with `--head`), exactly as the "Review carry" rule in `CLAUDE.md` says for any other merge commit. The carried UI verdict counts as independent only if its reviewer's family is none of the author families at `H1`, those steps included.
7. **Content is reviewed again.** The pull request still needs, at `H1`, a code or docs review that does not carry under this rule. `code`, `security` and `docs` never carry this way.
8. **Kept conditions.** Every other condition of today's carry still applies: `--fallback-family` never carries; an author without write access never carries; an owner's approval stays bound to its head; the hosted checks must pass at `H1`.

`docs` is left out of this proposal: a docs-only pull request carries only under today's rule, and a merge resolved by hand outside the `CHANGELOG.md` exception ends it.

### B3. Enforcer

`merge_check.py` enforces this through `review_carry.py`'s traversal, marking each step as whole-verified (today's rule) or UI-only (this rule). For each kind it prints one line saying how the verdict counts, plus a reason when it does not carry:

```
ok    ui review: APPROVE at 79d4691d, carried per kind (2 diagram files untouched through 1 merge)
note  code review: no carry past 79d4691d (merge changed skills/update/references/upgrades.json)
```

`review_route.py` routes no review for a kind whose `APPROVE` carries. A kind with a carried or same-head `REWORK`, or under a review-rounds stop, is routed as today.

### B4. Acceptance

Each case fixes its inputs: the base commit, the eligible review comments, the ledger bindings and the hosted check results, recorded in the test fixture, so no case depends on a pull request's state on GitHub.

- **Pull request 509, replayed.** At `5ffce5cd`, with the first UI review at `79d4691d` and the base merge at `5ffce5cd` bound to the family that made it: the UI verdict carries, code and security do not, and the merge counts toward the author families.
- **Theme counterpart changed.** The pull request edits only the dark diagram, and a base merge changes the light one: no carry.
- **Diagram changed on both sides.** A base merge that edits a diagram source the pull request also changed: no carry.
- **Added UI kind.** A `ui` kind from `add=` with no diagram path: no carry.
- **Repository asset.** The diagram loads a stylesheet or image by a relative path, and a base merge changes only that file: no carry, whatever the HTML files show.
- **Repository-backed HTTPS.** The diagram loads a stylesheet from a raw or Pages URL of the repository: no carry, since the host is not on the font list.
- **Opaque markup.** The diagram holds a `<script>` or an `onload` attribute, even with no reference the scan finds: no carry.
- **Well-formed construct outside the subset.** A `body` with a `background` attribute, or CSS with `image-set("x.png" 1x)`: no carry.
- **Today's diagrams.** Each of the 20 sources in `docs/diagrams/` is accepted.
- **Component in the pull request.** The pull request also changes a `.tsx` file: no carry under this rule.
- **`REWORK`.** A UI `REWORK` at `H0`: nothing carries, and the kind is routed.
- **Unbound step.** A UI-only step whose head is not bound: no carry.
- **Errors.** A missing object, a shallow clone or an unknown base: no carry, and the check answers as it does today.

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

- **PR 509.** A brief for `ui` at `5ffce5cd`, with the B4 replay inputs, prints `not needed: carried per kind` once part B is built.
- **Same-head retry.** A `REWORK` of kind `code` at this head, with a retry permitted: `needed`, with its open ids under earlier findings.
- **Stop.** A kind under review rounds' stop rule: `stopped:` with the checkpoint.
- **Qualifying security round.** The brief keeps the `NEEDS-VALIDATION` line.
- **No eligible baseline.** The same merge base, but the baseline review was by an author family: `Scope: whole`.
- **Mixed pull request.** Code and docs changed: docs is `covered by code`.
- **Budget.** Every printed brief carries the test budget.

## D. Rule text for `CLAUDE.md` (for the owner's approval)

Appended to the "Review carry" paragraph:

> Per-kind carry (owner decision, DD/12/2026; design in `docs/specs/review-scope.md`): when the rule above does not carry, a `ui` `APPROVE` still carries over base merges when the pull request has at least one `ui` path, every `ui` path is a diagram source (`docs/diagrams/*.html`), those files and their dark or light counterparts are written at both heads in the closed HTML, SVG and CSS subset that `docs/specs/review-scope.md` B2.2 lists positively (any other construct, however well-formed, is refused; the only references are same-file fragments and a fixed list of font hosts), and every merge between the two heads leaves those files and their counterparts unchanged from its first parent, with no change to them on the base side. It covers how the diagrams render; a code or docs review that does not carry checks their content at the new head. A merge that only this rule accepts counts for whoever made it and needs binding, as any other merge commit does; a merge the rule above accepts keeps its standing. Every other condition above applies. `code`, `security` and `docs` carry only under the rule above (enforcer: `merge_check.py`).

## E. Open questions for the owner

| # | Question | Recommendation | Alternative |
| --- | --- | --- | --- |
| Q1 | Build per-kind carry (B) for 0.4.0? | Yes. It is narrow, uses the existing traversal, and would have saved one review run on 09/12/2026. | Leave it for 0.4.1. |
| Q2 | Should `ui` also carry for UI files whose rendering can change when code around them changes (`.tsx`, `.css`)? | No. A change outside the file can change what it renders, and the gate cannot prove otherwise from the tree. | Carry when the merge changed no file the pull request changed outside docs. |
| Q3 | Build the generated brief (C) for 0.4.0? | Yes, with `Review test modules: 4` as the default. | Only add the budget and `Need:` lines to the brief template, with no script. |
| Q4 | Should `merge_check.py --auto-merge` warn when merging this pull request would cost another approved open pull request its carry (merge order)? | Yes, as a `note` line that never blocks: on 09/12/2026, merging 525 before 509 cost 509 a full round. | No check; merge order stays agent judgment. |

## F. Out of scope

- Changing what counts as an independent review, or who routes it.
- Changing review rounds' delta, threshold or stop rule.
- Carrying `code`, `security` or `docs` per kind.
- Changing which base merges count toward no author family.
