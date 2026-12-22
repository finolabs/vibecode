# Host subagent review

Status: implemented; for 0.4.2, with local routing, ledger and merge fixtures. Live host subagent dispatch is unverified.

The owner scoped this change to 0.4.2 on 18/12/2026 and approved the rule on 22/12/2026. A coordinator can use a fresh in-session review context before asking the owner to wait or grant an exception.

## Routing and quota

`review_route.py` checks regular independent routes first, retaining approved nearby levels and qualifying higher-model review routes. For a kind left without an independent route, it can print `subagent <family> model=<id>` before taking an owner exception. The coordinator family comes from `--coordinator` or the host settings. Every author family is excluded. Reachable regular candidates with unknown quota prevent this route.

The coordinator uses its family's default install and the built-in review model for the effective kind and level. The model must be catalogued under that family. Routing requires a corroborated reading for that install from the last 15 minutes, before its reset, with each applicable pool strictly above its threshold or weekly floor. Alternate installs' quota and self-reported unlimited status supply no reading for this route. A live rate-limit marker or recorded quota drop still blocks the route. Each routed kind has its own subagent dispatch.

## Dispatch and merge evidence

Give the subagent the ordinary head-bound review brief. Before launch, `ledger.py start --kind review --agent subagent --coordinator <family>` checks the route again using the indicated review kind, level, model and author families. The start records the coordinator family and install. The ledger refuses subagent implementation starts.

After posting, finish with `--outcome accepted --head <sha> --review-url <comment-url> --actual-model <id>`. The marker names the family and the model the subagent actually ran. `merge_check.py --independent` checks the comment, dispatch, model, family and head, and refuses credit if the family authored any of the range, including when the model qualifies for an ordinary higher-model review.
