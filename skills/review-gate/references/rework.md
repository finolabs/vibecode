# Rework rounds

Read this when a review round ends with blocking findings. See [convergence.md](convergence.md) for dispositions and the checkpoint for a single invariant.

Each distinct head with an unedited first-line `fnl-review` marker carrying `verdict=REWORK` from an author with write access counts as one round. At the `Rework limit` under `## Reviews` of the host config (default 2), `review_route.py --pr <n> --repo <owner/name>` prints `round cap: <count>/<limit>` and exits 1. Continue with `--owner-scope delta` or `--owner-scope bar` once the owner's decision is recorded. The route line includes `scope=delta` or `scope=bar`.

At the limit, give the owner each remaining blocking finding with its evidence. Continue only after the owner settles the scope by restricting the review to the delta or raising the bar for what blocks.

During a live `afk` lease, this hand-off goes through `afk` "Decide" instead of waiting for the owner.

`ledger.py finish` requires a `--reason` when recording more rounds than the limit.
