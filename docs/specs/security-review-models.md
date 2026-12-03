# Security review by Fable or Mythos counts for every author

Status: implemented; owner decisions 03/12/2026; for 0.3.6.

## A. Why

A review counted only when its family wrote none of the change, so a security review by Claude's strongest model did not count on a change that Opus wrote. The rule compared families and never models. Fable and Mythos are the Claude models for the hardest reasoning, and an organization verified by Anthropic has Mythos for security work in particular.

## B. Settled decisions (owner, 03/12/2026)

| # | Question | Decision | Not taken |
| --- | --- | --- | --- |
| 1 | Which models are excepted? | Claude Fable and Claude Mythos, any version, by full model id (`claude-fable-5-2`, `claude-mythos-5-2`) | Every model that differs from the author's; aliases such as `fable`, which can move to another model |
| 2 | For which reviews? | Security only. Code, docs and UI reviews still need a family that wrote none of the change | All kinds |
| 3 | For which authors? | Every family and model, Fable and Mythos included, always in a fresh context | Only authors that ran another model |
| 4 | Who decides when such a model reviews? | The user's assignment matrix: the `security-review` role and the model on that line, with a level range where the cost is worth it only for hard work | A new default cell for everyone |
| 5 | May a lower Claude model, such as Sonnet, review what Opus wrote? | Only through the existing same-family fallback, when no other family can review | A normal path |

Because every pull request that needs a security review also needs a code review, another family still reads each such change.

## C. Behavior

1. `merge_check.py --independent`: a `kind=security` marker of an author family counts when its second line names such a model (`Reviewer: claude model=claude-mythos-5-2`) and the accepted review dispatch that recorded that comment names the same model. A missing model on either side, another model or another kind blocks as before. `--fallback-family` is unchanged.
2. `review_route.py`: when the `security-review` role belongs to an author family, it stays with that family (`assigned-any-author`) if the role holder's line gives such a model for a security review at the reviewed level and that install has quota left. Otherwise routing goes on as before.
3. `route_pick.py pick --kind security-review --author <family>`: an install of the author family stays in the list when the model it prints is such a model.

Example, Mythos for hard security reviews only; another helper keeps the code reviews:

```text
claudework: levels 1-5; models claude-mythos-5-2 for security-review, levels 4-5; roles security-review
```

At levels 1 to 3 that line prints the matrix cell, so on a change Claude wrote the review goes to another family.

## D. Limits

- The ledger's model is what the coordinator recorded at dispatch, the same trust as the family today; nothing asks the provider which model ran.
- Two models of one provider may miss the same kind of defect. No measurement of that exists here.
- Claude's per-model weekly pool is shown by the quota reading and does not exclude an install (unchanged).
