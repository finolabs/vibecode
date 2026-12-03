# Reviews by Fable or Mythos count for every author

Status: implemented; owner decisions 03/12/2026; for 0.3.6.

## A. Why

A review counted only when its family wrote none of the change, so a review by Claude's strongest model did not count on a change that Opus wrote. The rule compared families and never models. Fable and Mythos are the Claude models for the hardest reasoning, and an organization verified by Anthropic has Mythos for security work in particular.

## B. Settled decisions (owner, 03/12/2026)

| # | Question | Decision | Not taken |
| --- | --- | --- | --- |
| 1 | Which models are excepted? | Claude Fable and Claude Mythos, any version, by full model id (`claude-fable-5-2`, `claude-mythos-5-2`) | Every model that differs from the author's; aliases such as `fable`, which can move to another model |
| 2 | For which reviews? | Every kind: code, security, docs and UI | Security only (the first answer that day, widened the same day) |
| 3 | For which authors? | Every family and model, Fable and Mythos included, always in a fresh context | Only authors that ran another model |
| 4 | Who decides when such a model reviews? | The user's assignment matrix: the review role and the model on that line | A new default cell for everyone |
| 5 | At which levels may they run, for any kind of work? | Fable at levels 4 and 5, Mythos at level 5 only | Any level the user pins |
| 6 | May a lower Claude model, such as Sonnet, review what Opus wrote? | Only through the existing same-family fallback, when no other family can review | A normal path |

## C. Behavior

1. `merge_check.py --independent`: a marker of an author family counts when its second line names such a model (`Reviewer: claude model=claude-mythos-5-2`) and the accepted review dispatch that recorded that comment names the same model. A missing model on either side or another model blocks as before. `--fallback-family` is unchanged.
2. `review_route.py`: when the role of a review kind belongs to an author family, that kind stays with the family (`assigned-any-author`) if the role holder's line gives such a model for it at the reviewed level and that install has quota left. Otherwise routing goes on as before.
3. `route_pick.py pick --kind <review kind> --author <family>`: an install of the author family stays in the list when the model it prints is such a model.
4. Levels: for every kind of work, `route_pick.py` replaces a Fable pin below level 4 and a Mythos pin below level 5 by the matrix cell and says `below-level-pin`. `review_route.py` applies the same floors, so a review routed without `--level` never stays with the author's family. `merge_check.py` does not know a change's level and does not check it.

Example, Mythos for the hardest security reviews and Fable for the other hard reviews:

```text
claudework: levels 1-5; models claude-mythos-5-2 for security-review, levels 5-5 | claude-fable-5-2 for code-review, security-review, levels 4-5; roles code-review, security-review
```

At levels 1 to 3 that line prints the matrix cell, so on a change Claude wrote the reviews go to another family.

## D. Limits

- With both roles on such a model, one family can write a change and give it every review it needs, including a change to the merge gate. The owner accepts that; a user who wants another family on every change keeps one role with it.
- The ledger's model is what the coordinator recorded at dispatch, the same trust as the family today; nothing asks the provider which model ran.
- Two models of one provider may miss the same kind of defect. No measurement of that exists here.
- Claude's per-model weekly pool is shown by the quota reading and does not exclude an install (unchanged).
