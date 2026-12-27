# Maker family for review independence

Status: deferred; the spec exists without implementation; the owner decided on 28/12/2026 not to build the remaining work, and no work is planned.

Today a review and its authors count by the install that ran them. That can count a review as independent even when the author and reviewer ran models from the same maker. This change follows the workflow-integrity boundary in [review rounds](review-rounds.md#threat-model) and does not change quota or transport.

## Settled owner decisions

| Decision | Date | Rule |
| --- | --- | --- |
| D, maker not install | 07/12/2026 | A model counts for review independence by its maker family, regardless of install. Quota, reachability, transport and the scorecard stay per install. |
| Q5, unknown models | 07/12/2026 | An unknown maker on the author or reviewer side fails closed for independence. The install and the marker's own claim are not substitutes for a known model in the ledger. |
| Split and record M | 08/12/2026 | Keep the per-commit maker bindings and fail-closed check in a separate change. [Design review](design-review.md) depends on this change. |

## Resolve the maker

One function in `review_route.py` resolves the family from the full model id on a dispatch or binding.

| Model id | Maker family |
| --- | --- |
| `claude-*` | `claude` |
| `gpt-*` | `codex` |
| `gemini-*` | `antigravity` |
| `app`, `default`, empty or unrecognized | Unknown |

A Claude model run through a different host still counts as `claude`. A transport that cannot record a full model id is not offered for an independent review. A pinned headless route can still qualify when its model is known. An unknown reviewer has no rank and cannot count as independent. Plain verdicts keep their existing rules. The separate design kind always requires cross-family review for the final local decision.

## Record M: author bindings per commit

- For independence, bind the reviewed head and every content-bearing commit in the reviewed range. Use a known full model id on an implementation dispatch recorded by `finish --head` or on `bind-head --model` at the commit. A multi-commit run binds each commit.
- The only exemption is a mechanical base sync below the reviewed head, identified by [review carry's isolated comparison](review-carry.md#c-what-is-compared). Another branch's merge, a manually changed merge or a merge the comparison cannot classify is content-bearing. The reviewed head is always bound.
- Each content-bearing commit has a `Co-Authored-By` trailer. Each trailer must match a maker or install family of a binding of that same commit, not a binding elsewhere in the range. A trailer on an unbound mechanical base sync can only name an author family already in the range. Trailers corroborate bindings and never add a family.
- An unknown binding is corrected only by `bind-head --model <full-id> --corrects <record>` at the same commit. The reference identifies exactly one unknown binding of that commit, by dispatch id or binding timestamp. An unmatched or ambiguous reference is refused. A correction does not discard any known binding. All known makers on the commit remain authors. Missing bindings or any uncorrected unknown binding leave the range without M.

## Rules and consumers

| Area | Later change |
| --- | --- |
| Author and reviewer evidence | `review_route.py` derives author families from record M and keys existing posting records by comment id and maker family. `merge_check.py` ties the marker to the accepted review dispatch at the recorded head as today. The second line names the maker. When it differs from the install family, require the matching full `model=`; optional `via=` is display only. |
| Routing | `run_choice.py` keeps install `family` and adds `maker`. `route_pick.py` and `review_route.py` use maker to exclude authors and to rank higher models within a family. Review rows name the maker first and include install, model and effort when the install differs. Existing plan and combined review dispatch procedures use that pinned route. `review_route.py` offers an independent review only on a transport that records a full model id: Antigravity runs headless (`agy -p` with a known full model id) instead of the desktop transport, which records `app`, and a family whose CLI takes no model flag is not offered. |
| Higher-model exception | Apply [the existing ranks](higher-model-reviews.md) inside the maker family, regardless of install. Unknown makers never qualify. |
| Same-family fallback | The fallback line names the maker family. Other makers are out only if every install that could run that maker for the review is out, including the code route when it can cover docs or UI. Quota reads and the scorecard stay per install. |
| Bindings, carry and instructions | `ledger.py` gains only the targeted binding correction for this change. Share the carry helper where the author check needs it. Update the Independence and fallback rule text in [docs/rules/reviews.md](../rules/reviews.md) after approval, and the review, delegate, afk, help and upgrade references that consume it. |

## Future checks and rollout

Test cross-install same-maker refusal and different-maker acceptance, unknown author and reviewer cases, exact correction without removing other known authors, per-commit trailers, intermediate unbound or edited merges, the mechanical sync exemption, higher-model ranks and quota fallback across installs. Cover the route picker, ledger, merge gate and shared copies with synthetic fixtures.

A known model whose maker matches its install keeps its family and rank. Existing unknown-model records no longer count for independence. Land the rule text and then this implementation with code and security review, separately from review rounds and before design review. Advisor contrast and committee seats are out of scope.
