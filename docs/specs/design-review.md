# Cross-family design review

Status: draft; spec only (no code); owner decisions 07/12/2026 and 08/12/2026; depends on maker-family.

A docs review checks how a spec is written. A design review checks whether its plan can be built as specified and whether the affected users and consumers are covered. This is a separate change that depends on [maker-family](maker-family.md) for resolving author and reviewer families and uses [the review-rounds trust boundary](review-rounds.md#threat-model).

## Settled owner decisions

| Decision | Date | Rule |
| --- | --- | --- |
| E, design review | 07/12/2026, narrowed 08/12/2026 | Use an advisory whole cross-family design review for DEEP before a PR. A DEEP PR that adds or changes a spec also needs its own `kind=design` review. |
| F, Spec Kit analysis (Q1) | 07/12/2026 | Review after `speckit-plan` and before `speckit-tasks`. On the full Spec Kit path, `speckit-analyze` follows tasks and precedes implementation because it requires `tasks.md`. The direct path has no analyze step. |
| Exact-head approval (F7) | 08/12/2026 | A PR design verdict counts only at its exact head and is never carried. A pre-PR review supplies context, not merge evidence. |
| Advisory only before a PR (F4) | 08/12/2026 | Record the pre-PR dispatch with the existing ledger and `--head`. No sealed packet, local approval reader or automatic release. |

## Advisory DEEP review before a PR

After the plan and before tasks, the coordinator dispatches one whole cross-family review. On the DEEP direct path, run it before implementation. The reviewer reads the spec, plan and existing companion artifacts, the constitution, acceptance criteria and known consumers. This review uses the code-review row's model and effort, with a known maker outside the authors' families.

Use the existing review dispatch: `ledger.py start --kind review --review-kind code --pick-kind code-review` with the actual install, model and effort, and `ledger.py finish --outcome accepted --head <reviewed-commit>` for an accepted dispatch. The run reviews that exact commit. The ledger records the dispatch, not an approval that releases work. The coordinator uses the findings to revise the spec and plan through their owning phases and takes owner-only decisions to the owner or afk "Decide". Nothing automatically releases tasks or implementation. A local report can give a PR reviewer context, but cannot count as a PR verdict or baseline.

### Review checklist

Use the advisor review mode with this checklist. The reviewer is read-only, except for the existing posting procedure when a PR exists.

1. Feasibility with the named tools, hosts and limits.
2. Every consumer of the changed behavior, formats and settings.
3. Crash-safe migration, mixed-version behavior and rollback.
4. Parity for users who change nothing, or a stated difference.
5. Choices only the owner can settle, with options.

A design finding blocks when it shows the plan cannot meet an acceptance criterion or scoped rule, misses an affected consumer, omits a required safe migration or rollback, or changes user behavior without saying so. Owner questions are not findings and are listed separately. For PRs, [review rounds](review-rounds.md) applies to subsequent reviews where its conditions are met. Whether a review may use an earlier baseline does not change the exact-head requirement for a PR verdict.

## PR gate: `kind=design`

In a repository that adopted the gate, add `design` when a valid `depth=DEEP` router marker accompanies an added, changed or renamed-to spec path: `docs/specs/*.md` except the index and release records, or `specs/*/spec.md` or `specs/*/plan.md`. A valid `add=design` can add it at any depth. Other PRs keep their existing floor. A DEEP docs-only spec PR needs both docs and design. Neither substitutes for the other.

- **Route.** Choose from the code-review row by level, reachability and quota, using maker-family attribution. A reviewer must be outside all author families. Neither the higher-model exception nor same-family fallback applies to design, including under afk. If no candidate fits, bring it to the owner or afk "Decide".
- **Post.** Use the existing direct posting path. The marker names `kind=design`, the exact PR head and its verdict. The second line gives the maker family and full model id. A `REWORK` uses the review-rounds blocker grammar. No new relay authority is granted.
- **Count.** In every final local mode, including plain, tie the current-head marker's comment id, family and model to an accepted review dispatch at that head using today's `finish --review-url` record. Check the maker against record M at that head. There is no higher-model or same-family exception for this kind. A fallback for other kinds does not change the design check.
- **Never carried.** Add `kind=design` to **Never carried** in [review carry, part D](review-carry.md#d-what-a-carried-review-counts-for) when this change lands. A merge or rebase that changes the PR head requires a fresh design marker, even when all other kinds can carry over a mechanical base sync.
- **Hosted and incomplete inventory.** The hosted gate counts design verdicts at the exact head but cannot attest cross-family independence without the local ledger. If the inventory is incomplete, include design in the plain/hosted fallback floor when the marker says DEEP or adds design. Auto-merge stays unknown when it cannot read the complete inventory.

## Later changes and checks

| Area | Later change |
| --- | --- |
| Kind and routing | Extend `merge_check.py`, `review_pr.py`, `post_review.py`, `review_route.py`, the router marker and the merge, afk and auto-merge procedures. Keep final design approval exact-head and add it to the carry exclusion. |
| Advisory workflow | Document the fixed checklist in the advisor review mode and the DEEP step in the Spec Kit adapter. Record ordinary review dispatches against the reviewed commit. |
| Rules, help and metrics | Update `CLAUDE.md` after approval, plus review kinds, carry, help and upgrade notes. Add the `design` merge-kind value to metrics and its existing documentation; do not record a design review event from the hook. |

Future checks cover the kind floor and exclusions, docs plus design, explicit addition, incomplete inventory, wrong or carried heads, exact-head ledger ties, rejected same-maker reviews even beside another kind's fallback, and the advisory dispatch and checklist. Use synthetic fixtures and run no live service.

Land after maker-family and the review-rounds marker grammar. Below DEEP, the floor is unchanged unless a PR adds design explicitly. The pre-PR procedure introduces no new ledger format or machine release step.

## Open questions for implementation

- **Q8. Level.** The PR gate sees depth, not level. Keep the depth trigger unless the owner opts to add a level criterion.
- **Q9. Spec paths.** Use the fixed list above unless the owner opts for an approved project setting.
