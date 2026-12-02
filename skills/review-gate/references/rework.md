# Rework rounds

Read this when a review round ends with blocking findings. See [convergence.md](convergence.md) for dispositions and the checkpoint for a single invariant.

Stop at the recorded `Rework limit` (default two, under `## Reviews` of the host config, set in `setup`). Count REWORK rounds per pull request. Advisory (agent judgment). Round-cap scripts: `review_route.py` and `merge_check.py`.

At the limit, give the owner each remaining blocking finding with its evidence. Continue only after the owner settles the scope by restricting the review to the delta or raising the bar for what blocks.

During a live `afk` lease, this hand-off goes through `afk` "Decide" instead of waiting for the owner.

`ledger.py finish` requires a `--reason` when recording more rounds than the limit.
