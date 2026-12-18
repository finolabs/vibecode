# A higher model may review a lower model of its own family

Status: implemented; owner decisions 03/12/2026 and, for part F (routing follows the review roles), 04/12/2026; for 0.3.6.

## A. Why

A review counted only when its family wrote none of the change. The rule compared families and never models, so a review by Claude Fable did not count on a change that Claude Opus wrote, and neither did one by Opus on a change that Sonnet wrote.

## B. Settled decisions (owner, 03/12/2026)

| # | Question | Decision | Not taken |
| --- | --- | --- | --- |
| 1 | When may a family review its own change? | When the reviewing model ranks above every model of that family that wrote it, in a fresh context. A review by another family counts as before, whatever its rank | Any model that differs from the author's |
| 2 | For which reviews? | Every kind: code, security, docs and UI | Security only |
| 3 | What is the order? | By model line, whatever the version. Claude: Haiku, Sonnet, Opus, then Fable and Mythos together. Codex: Luna, Terra, Sol, Astra. Antigravity: Hydrogen, Neon, Carbon. A model not listed has no rank | Order by price or version |
| 4 | What if the author's model is not recorded? | Claude Fable and Mythos still count, unless one of them is known to have written part of the change. No other model does | Refuse them all |
| 5 | At which levels may Fable and Mythos run, for any kind of work? | On Claude installs, Fable at levels 4 and 5, Mythos at level 5 only; a pin on another family's install keeps its model and quota pool | Any level the user pins |
| 6 | Who decides when a family reviews its own change? (replaced on 04/12/2026 by part F) | The user asks for it. Routing keeps preferring another family; following the review roles of the matrix by itself is cut from this change after two review rounds and is a later change | Let `review_route.py` keep a review on the author's family |
| 7 | May a lower or equal model review? | Only through the existing same-family fallback, when no other family can review | A normal path |

## C. Who wrote the change

1. An implementation dispatch already records its model; `ledger.py finish --head` binds the head with it. A session that commits its own work names it: `ledger.py bind-head --agent claude-session --model claude-opus-5-5`, the highest model that wrote any of it.
2. `review_route.author_evidence` reads the bindings inside the reviewed range. For each family it keeps the highest rank found and whether every bound head names a ranked model. A head bound again with its model completes a binding without one.
3. A model line named by a recorded alias (`fable`) or a `Co-Authored-By` trailer (`Claude Opus 5.5`) can raise the author's rank and never completes the evidence.

## D. Behavior

1. `merge_check.py --independent`: a marker of an author family counts when its second line names a full model id (`Reviewer: claude model=claude-opus-5-5`), the accepted review dispatch that recorded that comment names the same id, and that model ranks above the author's (decisions 1 and 4). Anything else blocks as before. `--fallback-family` is unchanged.
2. `review_route.py` routes to another family first and to the author's family only as `same-family`, except as part F says.
3. `route_pick.py pick --kind <review kind> --author <family> --author-model <id>`: an install of the author's family stays in the list when the model it prints ranks above that model. Without `--author-model` the author's family is dropped as before. The coordinator runs it when the user asks for such a review that the review roles do not already give, and offers one when the router answers `same-family` (advisory, agent judgment).
4. Levels: for every kind of work, on a Claude install, `route_pick.py` replaces a Fable pin below level 4 and a Mythos pin below level 5, aliases included, by the matrix cell and says `below-level-pin`. `merge_check.py` does not check levels: they limit cost, not trust.

Example for `## Assignment matrix`, Mythos for the hardest security reviews and Fable for the other hard reviews:

```text
- claudealt: levels 1-5; models claude-mythos-5-2 for security-review, levels 5-5 | claude-fable-5-2 for code-review, security-review, levels 4-5
```

## E. Limits

- One family can write a change and give it every review it needs, a change to the merge gate included. The owner accepts that.
- The ledger's models are what the coordinator and the sessions recorded, the same trust as the family today; nothing asks the provider which model ran.
- Two models of one provider may miss the same kind of defect. No measurement of that exists here.
- Claude's per-model weekly pool is shown by the quota reading and does not exclude an install (unchanged).

## F. Routing follows the review roles (owner decisions, 04/12/2026; replaces decision 6)

### Why the first attempt failed

`review_route.py` chose a family by guessing the model `route_pick.py` would print. The model table, the excluded models and the level floors live in `route_pick.py`, which `review-gate` does not ship, so the router kept a second, smaller copy (`EXCLUDED_MODEL`, `REVIEW_CELL`, `review_options`, `printed_model`). Every round of review on pull request 450 found another case where the two differed.

### One answer

A new module `run_choice.py` (identical copies in `scripts/`, `skills/delegate/scripts/` and `skills/review-gate/scripts/`) takes over the table, the exclusions, the floors, the effort rules, the per-install quota labels and the per-line choice from `route_pick.py` and `review_route.py`. Its one entry point is `runs(text, lines, kind, level, ...)`: one entry per assignment line, in preference order, with the install, the model and effort it would really run, whether the owner's pin gave that model, the quota pool it spends, its quota state, and the reason it is dropped, if any.

- `route_pick.py pick` prints `runs`. The table and the functions others may call (`choice`, `cell`, `capped`, `coordinator`, `unreachable`, `install_labels`) stay importable under their present names; `chosen_model` and `out_of_quota`, which nothing else called, became part of `runs`.
- `review_route.route` reads `runs` for the exception, the combined run and the fallback.
- `review_route.review_pools`, which the merge check's live evidence reads, returns the pools of `runs`. The router's own copy of the rules is deleted. This also closes one difference that exists today: a Luna pin on an Antigravity review line is replaced by the picker, while the fallback evidence still reads the pool of the pin.

### Settled decisions

| # | Question | Decision |
| --- | --- | --- |
| 8 | When does a review stay with the author's family? | When all of this holds for that kind's own role: its holder is a line of an author family; the line pins a model for that review (`model` or a `models` rule) and that pin is what would run at `--level` (not replaced as excluded or below its level); it ranks above the author's models as `author_evidence` records them (part C, the merge gate's own rule); the install is reachable, covers the level, and is neither out of quota nor below its weekly floor. It runs only if no candidate outside the author families is reachable with usable quota for that kind and level (owner decision, 18/12/2026). Without `--level` nothing stays. The matrix cell alone never keeps a review: only a model the owner pinned |
| 9 | Docs and UI reviews | Judged on their own role only. A docs or UI review without such a holder takes the code route as before, without the code role's exception |
| 10 | Which install runs a review? | The first one of the chosen family that `route_pick.py` lists, as today. New: for a review kind, the role's holder is listed first when its line pins the model of that review; otherwise the order of the lines is unchanged, and so is the order of the `drop` lines. A holder that moves up from beyond the fifth place adds a sixth line, so it hides no install that was listed before; the ledger's `pick_result` still keeps the first five. With no install listed because those with quota are below their weekly floor, the first such line, as today |
| 11 | When are code and security one run? | Same family, same install and same model. Two pins are one run only when they are the same pin: Antigravity pins that differ in their effort suffix are two models, even when the level's effort ceiling brings them together; one pin for both, whose effort the table gives, is one. When neither review's model comes from a pin, they stay one run as today, on the model the table gives the security review, never the weaker one (the table differs for Codex at levels 1 and 2 and for Antigravity at 1, 2 and 4). Without `--level`, only when this holds at every level |
| 12 | `same-family` fallback | One call routes every kind the pull request needs: `--kind` also takes a comma list, such as `--kind code,security,ui`. When one kind falls back to the author's side, every kind that would stay with an author family becomes `same-family`, all on one author family that can run them all: not out of quota for any of them and, with `--level` and a line in the matrix, with an install the picker could list for each (its level and reachability fit). A docs or UI review that stays with the authors is run, and its quota judged, as a code review. When several families qualify, one not held back by a weekly floor goes first. When no one family can take them all, the router exits 2 with one line on stderr and nothing is dispatched. A kind another family can review stays with that family |

### Output

Rows are unchanged, except the new one, which names the run so that nobody has to work it out again:

```text
claude agent assigned-higher-model claudealt claude-fable-5-2 effort=high
```

For Antigravity the form of that row is `headless` (its command line) instead of `desktop`: the desktop transport takes no model, and the merge gate counts such a review only for the model it names.

`--security-trigger` does not stop on it: the merge gate counts it as independent. `--coordinator <family>` is accepted as in `route_pick.py`, for the same reachability answer.

A matrix that pins no model for a review gives the same rows as before, with one exception: a `same-family` fallback on a family whose lines do not take the level, or that the coordinator cannot reach, stops with exit 2 instead of naming a family that has no install to run it. With pins, three more things change: code and security that ran on two pinned models or installs are two runs, a fallback names one family where it named one per kind, and an Antigravity line whose pin is replaced is judged on the Gemini pool it would spend.

### Original rule text for `CLAUDE.md` (owner-approved 04/12/2026)

The owner decision of 18/12/2026 supersedes the routing order below. See [CLAUDE.md](../../CLAUDE.md) “Reviews” for the current rule.

In the Independence paragraph, "Routing keeps preferring another family: such a review is run when the owner asks for it." becomes:

> Routing follows the review roles (owner decision, 04/12/2026): a review stays with an author's family only when that review's own role is held by an install whose line pins such a higher model, the pin is what would run at the reviewed work's level, and the install has quota; otherwise another family goes first (enforcer: `review_route.py`).

### Not in scope

- `merge_check.py` keeps its independence and fallback rules; only the pools its evidence reads now come from `runs`. It still does not mix a higher-model review with a same-family fallback on one pull request, which is why decision 12 turns both into the fallback.
- A fallback where another family reviews one kind and the author's family another still passes only under an away lease, as today.

### Acceptance

- [x] F1 For every kind, level and pin shape (none, full id, alias, excluded, below level, Luna), the run the router names or combines on equals the first line `route_pick.py` prints for that family.
- [x] F2 Claude author on Opus, `claudealt` holds `code-review` with a Fable pin: level 4 stays with the install and model printed if Codex is unavailable; with Codex reachable and in quota, Codex goes first; level 3, no `--level`, a weekly floor, a depleted install, a Fable author or an excluded pin go to Codex.
- [x] F3 The same matrix sends docs and UI reviews to Codex.
- [x] F4 Fable for code and Mythos for security, or two installs, give two runs; a matrix without review pins keeps `-one-run-two-comments`.
- [x] F5 Code and security on higher pins, UI without one and no other family: `--kind code,security,ui` prints three `same-family` rows on one family. With two author families and none able to take every kind, it exits 2 and prints no row.
- [x] F6 Rows, picks and quota pools for matrices without pins equal those of the version before this change except for the stop named in "Output", over a generated set of hosts, quotas and levels.
- [x] F7 The fallback evidence for an Antigravity line with a replaced pin reads the Gemini pool.

Evidence: F1 to F5 and F7 are in `tests/test_review_route.py` (`HigherModelRouteTest`) and `tests/test_route_pick.py`. F6 was one local comparison of the scripts at `f9c8a67b` with the new ones, over 1,500 generated hosts (installs, levels, roles, presence, quota, weekly floors, one or two author families) at every level: 180,000 answers without pins, 147 of them different, all a fallback to an Antigravity line that does not take the level, which now stops ("Output"). With pins, every differing answer was one of the changes named in "Output", decision 10's order or decision 12's stop.
