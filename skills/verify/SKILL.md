---
name: verify
description: Verify before claiming or accepting work. Use before saying done, fixed or passing; on "is it done?", "did the tests pass?" or "is it ready to merge?"; before accepting a delegated run; before proposing tests; before container or e2e runs; when CI fails, is slow or out of quota, or checks need setup locally or in CI.
---

# Checks

A report is a claim. The diff and test output support it. In `auto`, the host accepts delegated work on receipts at the task head (advisory, agent judgment).

Pairs with `tdd` and `diagnosing-bugs` from [mattpocock/skills](https://github.com/mattpocock/skills), which produce the red and green evidence this skill reads.

## Choose the tests

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

- **Pick the level first.** Before you run, propose or brief any test, eval or manual trial, take the lowest level of [Test levels](references/proportion.md#test-levels) that answers a question the evidence does not already answer. Level 1 is the default; from level 3 up, say the question, the cost and the stop before you ask. Advisory (agent judgment); in a brief, `handoff`'s `brief_check.py` warns without the line.
- At checkpoints, run **targeted tests** for the changed code and, from level 2, its traced consumers. Include package lint and unit checks. Use end-to-end tests only for a changed user-facing path. Report coverage gaps and propose a test for changed runtime behavior. Advisory (agent judgment): `scripts/select_tests.py [--base <ref>]` lists modules from the diff.
- **While fixing**, rerun only the failing test class (or the classes `select_tests.py --full` suggests when the change sits inside a few functions) after each edit; run the selected modules once when the fix is done, and leave the rest to CI. Advisory (agent judgment).
- Run a **full suite** only when the owner asks, or at a version's `version-test` stage: once when every unit is merged, and once more at the last head if code changed after it (`coding-router` `version-flow.md`). Use targeted tests for gates and pull requests; CI runs the rest after an authorized push. Propose a full suite if you cannot trace all consumers.
- The heavy-job lock refuses a command that already passed with the same argv at the same clean checkout and head (exit 76). `verify_claim.py` reuses those passes. Use `run --again 'reason' -- <command>` when a repeat is needed.
- Run a stored list (`/setup verify`, any language) with `<this skill folder>/scripts/checks.py run [--changed] [--base <ref>]`; see [references/checks.md](references/checks.md) for `--changed`, lock, light checks, local receipt and pre-push hook, and [references/ci.md](references/ci.md) for a cheaper cloud workflow and `checks.py usage`.
- Before choosing how many tests to write or run, read [Proportion](references/proportion.md) for regression coverage, timing tests, UI iteration, browsers and fixtures.
- **Every local test and heavy job**, a light targeted test included, runs through `scripts/heavy_run.py` (`checks.py` and `verify_claim.py` launch theirs through it). A heavy job (listed in `heavy_jobs.gate.commands`, else the built-in list) runs alone per machine at or below the one-minute `Load limit` (default 25); every other command, such as `python3 -m unittest <module> [<module>]`, takes one of `Light slots` (default 3) at or below `Light load` (default 15), and never starts while a heavy job holds or waits for the lock. A running review or delegated run does not block tests.
For tool choice, follow the tool choice guidance in `coding-router`.
  Run more than two test modules with `run --batch`. Heavy batches run one module at a time. Light batches use free light slots and keep dependent modules together with `--together a,b`. Only plain targeted unittest commands use the lower memory minimum and the macOS fallback described by `delegate` "Heavy jobs". Keep the machine awake.

## Read the evidence

- Read the output, not the exit code alone: count what ran, what skipped and what was filtered out. A skipped or partially green run is not a pass.
- If a wait gives up, report "no test ran". Before asking the user to sign in, approve or run something, reproduce the claim with one cheap command (advisory, agent judgment).
- Missing setup, a missing API or credential is not a behavioral pass: report it as blocked.
- Enabled configuration, a tool's DONE, a tick in a task list or a moved HEAD is not proof of behavior.
- With `dev-build` on, read [dev-build.md](references/dev-build.md) after a release-branch landing (advisory).
- For queries, reports, infrastructure changes and forecasts, a run that completed is not proof the result is right: see `coding-router` `references/non-code-work.md`.

## Bind proof to final bytes

Evidence belongs to the exact revision, contracts, dependencies, configuration and environment it ran on. A later change invalidates only the evidence it affects; rerun those checks and keep the required final ones.

Report each check as **PASS**, **FAIL**, **PENDING**, **SKIP**, **WAIVED** (with who waived it and why) or **N/A**. Only the owner waives a check; an agent proposes the waiver with its reason and leaves the check **PENDING** until the owner agrees, unless the project's rules already waive it.

`run_env.py` is the only way the plugin starts a delegate or test command: it builds an allowlisted child environment, shared with `delegate_env.py`, `verify_claim.py` and `checks.py` (script-enforced).
For a manual targeted test: `python3 -I <this skill folder>/scripts/heavy_run.py run -- <test argv>`.
The quota probe keeps its own scoped allowlist.
Never print, dump, log or assert on the process environment; test synthetic mappings and key names only.

## Accepting someone else's work

Before accepting, verify branch, base, criteria per hunk, delegate test output and receipt without rerunning tests (advisory, agent judgment). The delegate writes the receipt `ledger.py finish` checks with `checks.py run --dispatch <id>` for approved lists or `<this skill folder>/scripts/verify_claim.py`. The host runs either command only for a check the delegate's sandbox cannot run (advisory, agent judgment). See [references/accepting.md](references/accepting.md).

## Claims

State what was run and what it showed. Distinguish drafted, verified, integrated, delivered and parked. Verification grants no publication, push or deploy authority.
