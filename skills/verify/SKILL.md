---
name: verify
description: Verify before claiming or accepting work. Use before saying done, fixed or passing; on "is it done?", "did the tests pass?" or "is it ready to merge?"; before accepting a delegated run; before proposing tests; before container or e2e runs; when CI fails, is slow or out of quota, or checks need setup locally or in CI.
---

# Checks

A report is a claim. The diff and the test output you read yourself are the evidence.

Pairs with `tdd` and `diagnosing-bugs` from [mattpocock/skills](https://github.com/mattpocock/skills), which produce the red and green evidence this skill reads.

## Choose the tests

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

- **Pick the level first.** Before you run, propose or brief any test, eval or manual trial, take the lowest level of [Test levels](references/proportion.md#test-levels) that answers a question the evidence does not already answer. Level 1 is the default; from level 3 up, say the question, the cost and the stop before you ask. Advisory (agent judgment); in a brief, `handoff`'s `brief_check.py` warns without the line.
- Run the **targeted tests** at checkpoints, not after every edit: those covering the changed code and, from level 2, its traced consumers, plus the project's lint and unit checks for those packages. Pick them from the diff (packages, test name patterns, the end-to-end suite only when the user-facing path changed). Say when no test covers the change; when that change alters runtime behavior, name the gap and propose a test rather than skip it. Advisory (agent judgment): `<this skill folder>/scripts/select_tests.py [--base <ref>]` lists the test modules that name a changed file.
- **While fixing**, rerun only the failing test class (or the classes `select_tests.py` suggests when the change sits inside a few functions) after each edit; run the selected modules once when the fix is done, and leave the rest to CI. Advisory (agent judgment).
- Run a **full suite** only when the owner asks. Gates and pull requests use targeted tests; CI runs the rest after an authorized push. When the change touches widely shared code whose consumers you cannot trace in full, propose a full suite and wait for the owner's yes.
- A repository's stored check list (`/setup verify`, any language) runs with `<this skill folder>/scripts/checks.py run [--changed] [--base <ref>]`; see [references/checks.md](references/checks.md) for `--changed`, light checks (which take the heavy-job lock like every other check), the local receipt and the pre-push hook, and [references/ci.md](references/ci.md) for a cheaper cloud workflow and `checks.py usage`.
- Before choosing how many tests to write or run, read [Proportion](references/proportion.md) for regression coverage, timing tests, UI iteration, browsers and fixtures.
- **Every local test and heavy job**, a light targeted test included, runs through `scripts/heavy_run.py` (`checks.py` and `verify_claim.py` launch theirs through it). A heavy job (the machine settings' heavy commands, `heavy_jobs.gate.commands`, else the built-in list) runs alone per machine at or below the one-minute `Load limit` (default 25); every other command, such as `python3 -m unittest <module> [<module>]`, takes one of `Light slots` (default 3) at or below `Light load` (default 15), and never starts while a heavy job holds or waits for the lock. A running review or delegated run does not by itself block tests.
  Run more than two test modules with `run --batch` (parallel; `--together a,b` if dependent). Only plain targeted unittest commands use the lower memory minimum and the macOS fallback described by `delegate` "Heavy jobs". Keep the machine awake for long runs.

## Read the evidence

- Read the output, not the exit code alone: count what ran, what skipped and what was filtered out. A skipped or partially green run is not a pass.
- When a wait gives up, report "no test ran".
- Missing setup, a missing API or credential is not a behavioral pass: report it as blocked.
- Enabled configuration, a tool's DONE, a tick in a task list or a moved HEAD is not proof of behavior.
- For queries, reports, infrastructure changes and forecasts, a run that completed is not proof the result is right: see `coding-router` `references/non-code-work.md`.

## Use the development build

After a pull request lands on `dev/vX.Y.Z`, check that its checks are green. With `dev-build` on, update the release checkout to the landed commit and run `dev_build.py apply` from it on the user's own machine. The approved commands are the standing yes. This timing and the decision to run are advisory (agent judgment).

Run `python3 -I <this skill folder>/scripts/dev_build.py <command>` from inside the checkout. `show` reads the effective switches, sources and approved commands. `apply` requires an approved command file, `dev-build` on, a clean `dev/vX.Y.Z` checkout and a run outside worker mode. It runs `backup` first if present. A failed backup stops the build. A failed apply keeps the previous good commit in the record and points to `return`. If `current` prints the first seven characters of the commit, the result is `confirmed`. Otherwise it is `unconfirmed`. `return` restores stable on any branch, even with `dev-build` off. Workers cannot apply or return. `dev_build.py` enforces these rules. It runs the approved arrays without a shell through `heavy_run.py`, in the checkout root, with the checks environment allowlist and a 30-minute limit per command.

For evidence from using the build, report the acceptance criterion, the commit used and what you observed. A build record alone proves no criterion. Run the targeted tests too. Evidence selection is advisory (agent judgment).

## Bind proof to final bytes

Evidence belongs to the exact revision, contracts, dependencies, configuration and environment it ran on. A later change invalidates only the evidence it affects; rerun those checks and keep the required final ones.

Report each check as **PASS**, **FAIL**, **PENDING**, **SKIP**, **WAIVED** (with who waived it and why) or **N/A**. Only the owner waives a check; an agent proposes the waiver with its reason and leaves the check **PENDING** until the owner agrees, unless the project's rules already waive it.

`run_env.py` is the only way the plugin starts a delegate or test command: it builds an allowlisted child environment, shared with `delegate_env.py`, `verify_claim.py` and `checks.py` (script-enforced).
For a manual targeted test: `python3 -I <this skill folder>/scripts/heavy_run.py run -- <test argv>`.
The quota probe and `ps` snapshot keep their own scoped allowlists under the `CLAUDE.md` exceptions.
Never print, dump, log or assert on the process environment; test synthetic mappings and key names only.

## Accepting someone else's work

Before accepting a delegated report, the coordinator checks the branch and base, every hunk's acceptance-criterion trace, and the delegate's own test output and receipt (advisory, agent judgment), and runs none of its tests again. The delegate's single run (`checks.py run --dispatch <id>` with an approved check list, else the self-contained `<this skill folder>/scripts/verify_claim.py`) writes the receipt `ledger.py finish` checks (script-enforced). Read [references/accepting.md](references/accepting.md) for the commands, brief, receipt, the worker's test receipts `verify_claim.py` counts instead of running those tests again, and the ledger gate.

## Claims

State what was run and what it showed. Distinguish drafted, verified, integrated, delivered and parked. Verification grants no publication, push or deploy authority.
