---
name: verify
description: Verify before claiming or accepting work. Use before saying done, fixed or passing; on "is it done?", "did the tests pass?" or "is it ready to merge?"; before accepting a delegated run; before proposing tests; before container or e2e runs; when CI fails, is slow or out of quota, or checks need setup locally or in CI.
---

# Checks

Support claims with the diff and test output. In `auto`, the host accepts delegated work on receipts at the task head (advisory, agent judgment).

Pairs with `tdd` and `diagnosing-bugs` from [mattpocock/skills](https://github.com/mattpocock/skills), which produce the red and green evidence this skill reads.

## Choose the tests

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

- **Pick the level first.** Before running, proposing or briefing a test, eval or trial, choose the lowest [test level](references/proportion.md#test-levels) that answers an open question. Level 1 is the default; from level 3 up, say the question, the cost and the stop before you ask. Advisory (agent judgment); in a brief, `handoff`'s `brief_check.py` warns without the line.
- At checkpoints, run **targeted tests** for changed code and, from level 2, traced consumers. Include package lint and unit checks. Use end-to-end tests only for changed user-facing paths. Report coverage gaps and propose a test for changed runtime behavior. Advisory (agent judgment): `scripts/select_tests.py [--base <ref>]` lists modules from the diff.
- **While fixing**, rerun failing or `select_tests.py --full` suggested classes, then its direct modules; mention-only modules run in the full suite (advisory, agent judgment). `heavy_run.py` returns 76 for a recorded pass. `verify_claim.py` reuses passes and defaults to the worker dispatch.
- Run the **full suite** on owner request or at `version-test` after all units merge (see `coding-router`). Gate tests are targeted. CI follows an authorized push. Propose the full suite if consumers cannot be traced.
- Run the stored list only at the head of a pull request into the default branch, with `<this skill folder>/scripts/checks.py run [--changed] [--base <ref>]`; see [references/checks.md](references/checks.md) to save it, and [references/ci.md](references/ci.md) for a cheaper cloud workflow and `checks.py usage`.
- For test counts, regression coverage, timing, UI iteration, browsers and fixtures, read [Proportion](references/proportion.md).
- **Every local test and heavy job**, light tests included, runs through `scripts/heavy_run.py` (`checks.py` and `verify_claim.py` use it). Heavy jobs use `Load limit`, and a run that asks for over 15 minutes is one. Limits and light slots (`delegate` skill’s “Heavy jobs” section) default from the logical cores, with saved overrides per key.

  A second heavy job needs a different known repository, a first job 60 seconds old and 12 GB free, or the configured minimum if higher. Other commands use `Light slots` and the lower of `Light load` and `Load limit` and wait while a heavy job runs or queues, unless those conditions hold. A running review or delegated run does not block tests.
For tool choice, follow the tool choice guidance in `coding-router`.
  Run more than two test modules with `run --batch`. Heavy batches run one module at a time. Light batches use free light slots and keep dependent modules together with `--together a,b`. Only plain targeted unittest commands use the lower memory minimum and the macOS fallback described by `delegate` "Heavy jobs". Keep the machine awake.

## Read the evidence

- Before asking the user to set up, run, click or test anything, do it yourself or delegate it: command line, script, browser, app control, then official documentation or logs. Ask only for what the agents cannot or may not do: a sign-in, a secret, a payment, a physical action, an approval, or a judgment that is the user's. Then name what you tried and what blocked it, and ask for the smallest step. In a spec or task list, mark a task as the owner's only for these reasons, and write the reason beside it. Advisory (agent judgment).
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

Before accepting, verify branch, base, criteria per hunk, delegate test output and receipt without rerunning tests (advisory, agent judgment). The delegate writes the receipt `ledger.py finish` checks with `<this skill folder>/scripts/verify_claim.py` over the brief's tests, or `checks.py run --dispatch <id>` when the task is the version check. The host runs either command only for a check the delegate's sandbox cannot run (advisory, agent judgment). See [references/accepting.md](references/accepting.md).

## Claims

State what was run and what it showed. Distinguish drafted, verified, integrated, delivered and parked. Verification grants no publication, push or deploy authority.
