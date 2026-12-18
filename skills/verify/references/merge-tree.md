# Merge-tree budget check

Two pull requests that each pass a budget (token ceilings or another additive count) can break it together once both land. A check the approved `checks.json` marks `"merge_tree": true` is also run on the tree that would land (review-merge-throughput part D). Example: the plugin's own `python3 -m unittest tests.test_token_budget`.

`checks.py merge-tree --base <current base sha> --head <reviewed head sha>`, run in a checkout that has both commits (fetch first), does this (script-enforced):

- It takes the marked commands and their policy from the approved list, never from the candidate.
- It removes the head's earlier merge-tree receipt, then computes the clean merge with `git merge-tree --write-tree` from local objects. A conflict or a missing object runs nothing and says which.
- It extracts that tree with `git archive` into a private temporary folder outside the checkout (the caller's working tree and index are untouched; a path the tree's `.gitattributes` marks `export-ignore` is absent), and runs each marked check there through `heavy_run.py`.
- It writes one receipt per head, `state/checks-receipts/<code>/merge-<head>.json`: base, head, tree, marked-check digest, result and the failing check. A check that did not run (exit 75, 76 or 77) or a policy change during the run writes none.

While the list marks a check, `merge_check.py` (every mode except `--ci-context`) recomputes the merged tree locally, with no network read, and prints `BLOCK checks: merge-tree: <cause>` for a conflict, an object the clone lacks, a failed check, or a receipt that is missing, made on another base (stale), for another tree or for another policy. A head receipt never stands in. A new base, head or policy needs a new run; a rerun never raises the ceiling. A base that advances after the check, or a merge outside the plugin, is not covered: say so when you merge (advisory, agent judgment). There is no merge queue.
