# A higher model may review a lower model of its own family

Status: implemented; owner decisions 03/12/2026; for 0.3.6.

## A. Why

A review counted only when its family wrote none of the change. The rule compared families and never models, so a review by Claude Fable did not count on a change that Claude Opus wrote, and neither did one by Opus on a change that Sonnet wrote.

## B. Settled decisions (owner, 03/12/2026)

| # | Question | Decision | Not taken |
| --- | --- | --- | --- |
| 1 | When may a family review its own change? | When the reviewing model ranks above every model of that family that wrote it, in a fresh context. A review by another family counts as before, whatever its rank | Any model that differs from the author's |
| 2 | For which reviews? | Every kind: code, security, docs and UI | Security only |
| 3 | What is the order? | By model line, whatever the version. Claude: Haiku, Sonnet, Opus, then Fable and Mythos together. Codex: Luna, Terra, Sol, Astra. Antigravity: Hydrogen, Neon, Carbon. A model not listed has no rank | Order by price or version |
| 4 | What if the author's model is not recorded? | Claude Fable and Mythos still count, unless one of them is known to have written part of the change. No other model does | Refuse them all |
| 5 | At which levels may Fable and Mythos run, for any kind of work? | Fable at levels 4 and 5, Mythos at level 5 only | Any level the user pins |
| 6 | Who decides when a family reviews its own change? | The user's assignment matrix: the review role and the model on that line | A new default cell for everyone |
| 7 | May a lower or equal model review? | Only through the existing same-family fallback, when no other family can review | A normal path |

## C. Who wrote the change

1. An implementation dispatch already records its model; `ledger.py finish --head` binds the head with it. A session that commits its own work names it: `ledger.py bind-head --agent claude-session --model claude-opus-5-5`, the highest model that wrote any of it.
2. `review_route.author_evidence` reads the bindings inside the reviewed range. For each family it keeps the highest rank found and whether every bound head names a ranked model. A head bound again with its model completes a binding without one.
3. A model named by a `Co-Authored-By` trailer (`Claude Opus 5.5`) can raise the author's rank and never lowers or completes it.

## D. Behavior

1. `merge_check.py --independent`: a marker of an author family counts when its second line names a full model id (`Reviewer: claude model=claude-opus-5-5`), the accepted review dispatch that recorded that comment names the same id, and that model ranks above the author's (decisions 1 and 4). Anything else blocks as before. `--fallback-family` is unchanged.
2. `review_route.py`: when the role of a review kind belongs to an author family, that kind stays with it (`assigned-higher-model`) if the role holder's line pins such a model for it at the reviewed level and that install has quota left. Otherwise routing goes on as before. A docs or UI review that falls back to the code route does not take the code role's exception.
3. Code and security on one family stay one run only when one line and one model serve both; with Fable for code and Mythos for security they are two runs.
4. When one kind ends in `same-family`, every kind that stays with an author family is printed as `same-family`, because `--fallback-family` judges the pull request as a whole. Ask for all the kinds in one call.
5. `route_pick.py pick --kind <review kind> --author <family> [--author-model <id>]`: an install of the author's family stays in the list when the model it prints ranks above that model. Without `--author-model` only Fable and Mythos do.
6. Levels: for every kind of work, `route_pick.py` replaces a Fable pin below level 4 and a Mythos pin below level 5, aliases included, by the matrix cell and says `below-level-pin`. `review_route.py` applies the same floors, so a review routed without `--level` never stays with the author's family on Fable or Mythos. `merge_check.py` does not check levels: they limit cost, not trust.

Example, Mythos for the hardest security reviews and Fable for the other hard reviews:

```text
claudework: levels 1-5; models claude-mythos-5-2 for security-review, levels 5-5 | claude-fable-5-2 for code-review, security-review, levels 4-5; roles code-review, security-review
```

At levels 1 to 3 that line prints the matrix cell, so on a change Claude wrote the reviews go to another family.

## E. Limits

- With both review roles on a higher model, one family can write a change and give it every review it needs, a change to the merge gate included. The owner accepts that; a user who wants another family on every change keeps one role with it.
- The ledger's models are what the coordinator and the sessions recorded, the same trust as the family today; nothing asks the provider which model ran.
- The router reads only a model pinned on the role holder's line, not the matrix cell.
- Two models of one provider may miss the same kind of defect. No measurement of that exists here.
- Claude's per-model weekly pool is shown by the quota reading and does not exclude an install (unchanged).
