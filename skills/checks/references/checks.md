# Running a repository's stored checks

`setup`'s `checks_setup.py` stores each repository's checks in the main checkout's `.finolabs/vibecode/checks.json`: an ordered list of short names and JSON argument arrays, never shell strings.
Apply records the SHA-256 of the exact file in the private state folder; a file that differs from it (edited, or committed or checked out on a branch) or has none runs nothing, turns the local receipt off, and says to run `/setup checks` again, so a repository cannot change which commands run.
The project file is the only store: a missing file runs nothing, and a list saved with 0.2.4 in `## Checks` of the canonical host config is never read, so run `/setup checks` again and delete that section by hand. Undo is `checks_setup.py remove` for this repository. `scripts/checks.py` in this skill runs the list.

## Commands

Run from inside the repository:

- `python3 -I <this skill folder>/scripts/checks.py run` runs every check in the stored order and stops at the first failure, printing the failed check's name and exit code. The checks' own output streams through.
- `checks.py run --changed [--base <ref>]` (default base `origin/main`) keeps only the checks the change since the base touches. Only `python -m unittest discover -s tests` (optionally with `-p test_*.py`, which the stored-list guard cannot hold today) is narrowed, and only while the `tests` folder is flat: no sub-folder holds a Python file, and no top-level file matches discovery's default `test*.py` without matching `test_*.py`. A bare `python -m unittest` or `discover` starts at the repository root and recurses into packages, so it runs whole.
  Such a check keeps its discovery and only changes the pattern: one `discover -s tests --pattern <file>` command per test module `select_tests.py` names, so imports behave as in the whole run. It is skipped when no module names a changed file. Every other unittest form (another directory or pattern, an explicit module list, any other option) and every other check (pytest, npm, make and the rest) runs whole. With no changed file every check is skipped. Each skipped check is printed with its reason. An unknown base refuses.
- `checks.py run --dispatch <ledger dispatch id>` runs the whole list as `run` does and writes the receipt that `delegate`'s `ledger.py finish --outcome accepted` requires; see "The dispatch receipt". It refuses with `--changed` or an id that is not of the form `ledger.py start` prints.
- `checks.py show` prints the stored list and whether the local-receipt mode is on.
- `checks.py usage --from <file>` summarises hosted CI runs and minutes from a file; see [ci.md](ci.md).

Exits: 0 passed, 1 a check failed, 2 refused (no list, unknown base, outside a repository), 3 the stored section is invalid or unreadable.

## How a check runs

Every check, heavy or light, is launched through this skill's copy of `heavy_run.py` in its canonical form, `python3 -I <path>/heavy_run.py run --label "check <name>" -- <argument array>`. That form waits for the machine-wide heavy-job lock, the load and free memory, so a command the heavy patterns mark heavy never runs beside another job, and any other command runs in one of the shared light slots.
While it waits, `heavy_run.py` prints `heavy_run: waiting on <cause>; holder <label or dispatch id, else unknown>; waited N s; N s of the wait budget left` at once and then at most once a minute; the cause is `lock`, `load`, `memory`, `orphan` or `cap`. When the wait cap ends, `no test ran:` names the gate that held the start, and no command starts: report it as no test ran, never as a pass or a failed assertion. Choose a wait budget that leaves time for the report (advisory, agent judgment).
When the wait cap ends, `no test ran:` names the gate that held the start.

A light check, one the approved `checks.json` marks `"heavy": false`, takes the same path: it waits for a held lock like any other check, and a wait that ends at the cap names the holder. `show` still marks it `(light)`. `/setup checks` saves checks that name test modules (`python3 -m unittest tests.test_x`) light and every other check heavy; the mark is part of the approved bytes, so a hand-added one runs nothing. No shell is involved, and the environment is the allowlist from `run_env.py`. `checks.py` edits no repository file and makes no network call. The checks themselves run the repository's own code, as cloud CI does (advisory: run them only on code you are willing to run).

## The local receipt

The local receipt is off by default. The user turns it on per repository through `checks_setup.py receipt on`, which asks its own question in `/setup checks`. When the mode is on, `checks.py run` writes a receipt only when all of these hold (script-enforced):

- the run covered the whole stored list (never `--changed`) and every check passed;
- the working tree was clean (no changed or untracked file) before and after the run;
- the head was the same before and after;
- the stored list and its mode did not change during the run.

The receipt records the repository code, the head and the digest of the list that ran. It is written atomically to `state/checks-receipts/<code>/<head>.json` in the plugin's private data folder. At most 20 receipts per repository are kept, with the oldest by modification time pruned on write. Readers can still use the old `<code>.json` until a full run of its head clears it or a successful write migrates it. When a check cannot provide a receipt, the output says `no local receipt:` and why.

The latest full run at each head decides whether it has a receipt. `checks.py run` over the whole list removes any earlier receipt for its starting head before it launches the first check, so a failed, dirty or moved rerun leaves no receipt for that head. If the earlier receipt cannot be removed, the run is refused and nothing is run. A `--changed` run neither writes nor removes a receipt.

One full run per repository at a time (script-enforced): a whole-list `checks.py run` takes an exclusive, non-blocking lock on `state/checks-receipts/<code>.lock`, a private file beside the repository's receipt folder, before it removes the old receipt and launches the first check, and holds it until the new receipt is written or declined. A second full run while it is held exits 2 with `refused: another full run of this repository's checks is in progress`. This lock is separate from the heavy-job lock and never taken inside it. `--changed` takes no lock.

With the mode on, `review-gate`'s `merge_check.py` requires the receipt (Lightweight CI): a missing or mismatched receipt blocks even when hosted checks passed, and a matching one stands in for hosted checks that are missing or finished without passing, except under `--auto-merge` and for a carried review, which still need a hosted `SUCCESS`. Hosted CI stays optional and no CI log is fetched.
While any hosted check is queued or running it never consults the receipt and says so. It consults the receipt only when the checkout's effective `origin` names the repository given with `--repo`: `git remote get-url --all origin` and its `--push` form (which apply `insteadOf`, includes and worktree config) must each return exactly one github.com https or ssh URL, both for the same owner and name as `--repo`, compared case-insensitively. When they agree on another github.com repository, the mode belongs to that repository and does not apply to `--repo`: hosted checks decide. Otherwise, or when git fails, it reports `local receipt: checkout is not <owner/name>` and blocks.
It accepts the receipt only when the repository code, the pull request head and the current list digest all match, and then reports `checks: local receipt (<head>)`. In every other case it blocks.
The receipt is self-reported. It proves only that this machine ran the list at that head and gives a reviewer nothing they can check, so the mode is meant for a repository one person works on.

## The dispatch receipt

Accepting a delegated run in the ledger needs a verification receipt for the dispatch, its checkout and that checkout's current head. Run `checks.py run --dispatch <id>` in the task checkout (a linked worktree uses the main checkout's list and gets a receipt for the worktree itself). Before the first check it removes any earlier verification receipt of that dispatch (refusing, with nothing run, when it cannot), so the latest run decides. It writes the receipt through this skill's `record.py`, independent of the local-receipt mode: a dispatch run never writes or removes the local merge receipt and takes no full-run lock, so it also runs inside the shared sandbox. It writes the receipt only when all of these hold (script-enforced):

- every check of the whole stored list passed;
- the working tree was clean before and after the run;
- the head was the same before and after, and is the head the receipt names;
- the stored list did not change during the run.

The receipt holds the dispatch id, the head, a hash of the checkout path, `tests: passed`, `mechanical: passed` and no criteria; no command, path or output. In every other case the output says `no verification receipt:` and why. The receipt proves only that this machine ran the approved list at that head in that checkout; it checks neither the brief's scope nor its acceptance criteria, which stay with `verify_claim.py` or the coordinator.

## The pre-push hook

`checks_setup.py hook install` installs a git `pre-push` hook that runs `checks.py run --changed` before every push. Like every setup step, it previews first, then needs a digest and a yes. It is the user's own git hook, not a plugin hook, and `git push --no-verify` skips it. See `setup`'s checks feature for the preview, the backup, the refusal when `core.hooksPath` is set, and the removal.

Enforcers: `checks.py` for the order, the stop on failure, `--changed` and the conditions of both receipts; `heavy_run.py` for running every check through the lock, heavy checks alone and light ones in shared slots; `merge_check.py` for matching the receipt; the user's git hook for running before a push. Running `checks.py run` before a push when no hook is installed is agent judgment (advisory).

## The merge-tree budget check

Two pull requests that each pass a budget (token ceilings or another additive count) can break it together once both land. A check the approved `checks.json` marks `"merge_tree": true` is also run on the tree that would land (review-merge-throughput part D). Example: the plugin's own `python3 -m unittest tests.test_token_budget`.

`checks.py merge-tree --base <current base sha> --head <reviewed head sha>`, run in a checkout that has both commits (fetch first), does this (script-enforced):

- It takes the marked commands and their policy from the approved list, never from the candidate.
- It removes the head's earlier merge-tree receipt, then computes the clean merge with `git merge-tree --write-tree` from local objects. A conflict or a missing object runs nothing and says which.
- It extracts that tree with `git archive` into a private temporary folder outside the checkout (the caller's working tree and index are untouched; a path the tree's `.gitattributes` marks `export-ignore` is absent), and runs each marked check there through `heavy_run.py`.
- It writes one receipt per head, `state/checks-receipts/<code>/merge-<head>.json`: base, head, tree, marked-check digest, result and the failing check. A check that did not run (exit 75 or 77) or a policy change during the run writes none.

While the list marks a check, `merge_check.py` (every mode except `--ci-context`) recomputes the merged tree locally, with no network read, and prints `BLOCK checks: merge-tree: <cause>` for a conflict, an object the clone lacks, a failed check, or a receipt that is missing, made on another base (stale), for another tree or for another policy. A head receipt never stands in. A new base, head or policy needs a new run; a rerun never raises the ceiling. A base that advances after the check, or a merge outside the plugin, is not covered: say so when you merge (advisory, agent judgment). There is no merge queue.

`act` ([install](https://nektosact.com/installation/index.html), `brew install act`) and Dagger ([source](https://github.com/dagger/dagger), `brew install dagger/tap/dagger`) are optional companions for running workflow jobs or containerized pipelines locally. Neither is installed, run or required; an approved check that uses one follows the same revision, isolation and receipt rules.

