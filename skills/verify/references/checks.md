# Running a repository's stored checks

`setup`'s `checks_setup.py` stores each repository's checks in the main checkout's `.finolabs/vibecode/checks.json`: an ordered list of short names and JSON argument arrays, never shell strings.
Each save records the SHA-256 of the exact file in the private state folder. A file that differs (edited, committed or checked out on a branch) or has no record runs nothing and turns the local receipt off, so a repository cannot change which commands run. With Check lists on, a list still counts after a move on the same disk.
The project file is the only store: a missing file runs nothing. Undo is `checks_setup.py remove`. `scripts/checks.py` in this skill runs the list.

## Save or update the list

With Check lists on, run `setup`'s `checks_setup.py auto`: it saves a first list only when there is no list, local approval record or mark, or matching mark from an old path. An update only adds to equal approved bytes. A readable record at this path counts without a mark. If marks exist and the repository cannot be identified, ask. Pass the one-line save result to the user. The main checkout must declare each new command as at `refs/remotes/origin/HEAD`. If it cannot resolve, the refusal gives `git remote set-head origin --auto`; the script reads local Git data only. When it refuses, ask one question that names the command, then use `preview` and `apply`. With the setting off, ask before saving.

Save a first list only when the merge check of a pull request into the default branch needs test proof and the repository has no hosted checks; never at session start, setup or for a task (advisory, agent judgment).

## When the list runs

Run the whole list at the head of a pull request into the default branch: a version, a hotfix, or work without a release branch. A task runs its brief's tests (advisory, agent judgment).

Run it only on a pull request whose code the user trusts to run on this machine (advisory, agent judgment).

## Commands

Run from inside the repository; `--full` on `run`, `show` or `usage` prints every line:

- `python3 -I <this skill folder>/scripts/checks.py run` covers every check in the stored order and stops at the first failure, printing the failed check's name and exit code. The checks' own output streams through.
- `checks.py run --changed [--base <ref>]` (default base `origin/main`) keeps only the checks the change since the base touches. Only `python -m unittest discover -s tests` (optionally with `-p test_*.py`) is narrowed, and only while the `tests` folder is flat: no sub-folder holds a Python file, and no top-level file matches discovery's default `test*.py` without matching `test_*.py`. A bare `python -m unittest` or `discover` starts at the repository root and recurses into packages, so it runs whole.
  Such a check keeps its discovery and only changes the pattern: one `discover -s tests --pattern <file>` command per test module `select_tests.py` names, so imports behave as in the whole run. It is skipped when no module names a changed file. Every other unittest form (another directory or pattern, an explicit module list, any other option) and every other check (pytest, npm, make and the rest) runs whole. With no changed file every check is skipped. Each skipped check is printed with its reason.
- `checks.py run --dispatch <ledger dispatch id>` is for a run whose task is the version check: it runs the whole list as `run` does and writes the receipt that `delegate`'s `ledger.py finish --outcome accepted` requires; see "The dispatch receipt". It refuses with `--changed` or an id that is not of the form `ledger.py start` prints.
- `checks.py show` prints the stored list and whether the local-receipt mode is on.
- `checks.py usage --from <file>` summarises hosted CI runs and minutes from a file; see [ci.md](ci.md).

Exits: 0 passed, 1 a check failed, 2 refused (no list, unknown base, outside a repository), 3 the stored section is invalid or unreadable.

## How a check runs

Every check uses `python3 -I <path>/heavy_run.py run --label "check <name>" -- <argument array>`. A second heavy check can run only for another repository and after the extra memory and runtime checks. Light checks share slots. They can start beside one heavy job of another repository under the same checks, and otherwise wait while a heavy job runs or queues.
`checks.py run` reuses a verified exact-argv pass when the wrapper returns exit 76 at the same clean checkout and head. `FNL_NO_RERUN=off` allows every check to run again.
`heavy_run.py` reports the cause (`lock`, `load`, `memory`, `orphan` or `cap`), holder, elapsed wait and budget left at once and then at most once a minute. It includes the condition that held up a second heavy admission. When the wait cap ends, report `no test ran:` as no test ran. Choose a wait budget that leaves time for the report (advisory, agent judgment).
A light check, one the approved `checks.json` marks `"heavy": false`, takes the same path: it waits for a held lock like any other check. `show` marks it `(light)`. A save marks checks that name test modules (`python3 -m unittest tests.test_x`) light and every other check heavy; the mark is part of the approved bytes, so a hand-added one runs nothing. No shell is involved, and the environment is the allowlist from `run_env.py`. `checks.py` edits no repository file and makes no network call.

## The local receipt

The local receipt is off by default. A first automatic save turns it on where the repository has no hosted workflow; otherwise the user does, through `checks_setup.py receipt on`. When the mode is on, `checks.py run` writes a receipt only when all of these hold (script-enforced):

- the run covered the whole stored list (never `--changed`) and every check passed or was reported as failed before;
- the working tree was clean (no changed or untracked file) before and after the run;
- the head was the same before and after;
- the stored list and its mode did not change during the run.

With `run --baseline <sha>`, an eligible failure counts as failed before when the same check exits with the same code at the base. For unittest, both failure lists must be readable and every failing test at the head must already fail at the base.

The receipt records the repository code, head and list digest. It also records the base and check names for failures that matched. It is written atomically to `state/checks-receipts/<code>/<head>.json` in private data. The 20 newest receipts by modification time are kept. Readers still accept the old `<code>.json` until a full run clears or migrates it. A missing receipt is explained by `no local receipt:`.

The latest full run at each head decides whether it has a receipt. `checks.py run` over the whole list removes any earlier receipt for its starting head before it launches the first check, so a failed, dirty or moved rerun leaves no receipt for that head. If the earlier receipt cannot be removed, the run is refused and nothing is run. A `--changed` run neither writes nor removes a receipt.

One full run per repository at a time (script-enforced): a whole-list `checks.py run` takes an exclusive, non-blocking lock on `state/checks-receipts/<code>.lock`, a private file beside the repository's receipt folder, before it removes the old receipt and launches the first check, and holds it until the new receipt is written or declined. A second full run while it is held exits 2 with `refused: another full run of this repository's checks is in progress`. This lock is separate from the heavy-job lock and never taken inside it. `--changed` takes no lock.

With the mode on, `review-gate`'s `merge_check.py` requires the receipt (Lightweight CI): a missing or mismatched receipt blocks even when hosted checks passed, and a matching one stands in for hosted checks that are missing or finished without passing, except for a carried review. Under `--auto-merge` it does so only where no hosted checks exist and no check failed before. Hosted CI stays optional and no CI log is fetched.
When merging with local receipts on, read [Local receipt matching](merge-receipt.md) for hosted status, origin validation and matching.
The receipt is self-reported. It proves only that this machine ran the list at that head, so the mode suits a repository one person works on.

## The dispatch receipt

Accepting a delegated run in the ledger needs a verification receipt for the dispatch, its checkout and that checkout's current head. For a task, `verify_claim.py` writes it from the brief's own tests, also when the repository has a list. When the task is the version check, run `checks.py run --dispatch <id>` in the task checkout. Before the first check it removes any earlier verification receipt of that dispatch (refusing, with nothing run, when it cannot), so the latest run decides. It writes the receipt through this skill's `record.py`, independent of the local-receipt mode: a dispatch run never writes or removes the local merge receipt and takes no full-run lock, so it also runs inside the shared sandbox. It writes the receipt only when all of these hold (script-enforced):

- every check of the whole stored list passed;
- the working tree was clean before and after the run;
- the head was the same before and after, and is the head the receipt names;
- the stored list did not change during the run.

The receipt holds the dispatch id, the head, a hash of the checkout path, `tests: passed`, `mechanical: passed` and no criteria; no command, path or output. In every other case the output says `no verification receipt:` and why. The receipt proves only that this machine ran the approved list at that head in that checkout; it checks neither the brief's scope nor its acceptance criteria, which stay with `verify_claim.py` or the coordinator.

## The pre-push hook

On request, `checks_setup.py hook install` previews a git `pre-push` hook that runs `checks.py run --changed` before every push. It is the user's own git hook, and `git push --no-verify` skips it.

`checks.py` enforces order, stop on failure, `--changed` and writing receipts. `heavy_run.py` enforces admission, `merge_check.py` matches the receipt and the user's git hook runs before a push.

`act` ([install](https://nektosact.com/installation/index.html), `brew install act`) and Dagger ([source](https://github.com/dagger/dagger), `brew install dagger/tap/dagger`) are optional companions for running workflow jobs or containerized pipelines locally. Neither is installed, run or required; an approved check that uses one follows the same revision, isolation and receipt rules.

