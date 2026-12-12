# Measured in use

These numbers come from running finolabs-vibecode every day across 30 repositories, from 1 November to 12 December 2026, with Claude Code, Codex and Antigravity working side by side. They count what the plugin's own records hold: the delegation ledger, the afk lease log, the review markers posted on this repository's pull requests and the token budget measurements. Families and model ids are shown; no install, repository or person is named.

## Headline numbers

### Work while the owner was away (afk)

Period: 11 November to 12 December 2026, all repositories.

| Measure | Value |
|---|---:|
| Away leases with recorded work | 24 |
| Decisions taken under a lease | 157 |
| Settled by a recorded rule | 90 |
| Settled by the host model | 48 |
| Settled by an advisor of another model family | 14 |
| Parked for the owner | 5 |
| Decisions with no earlier precedent | 94 |
| Decisions the owner reviewed afterwards | 31 |
| Decisions the owner reversed | 7 (23% of those reviewed) |
| Actions recorded under a lease | 187 |
| Pull requests merged under a lease | 51 |
| Questions the away question gate turned back to the decision procedure | 13 |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="afk-dark.png">
    <img src="afk-light.png" alt="Decisions made while the owner was away, 11 November to 12 December 2026: 24 away leases, 157 decisions and 51 pull requests merged under a lease. Bars show who settled each decision: a recorded rule 90, the host model 48, an advisor of another family 14, parked for the owner 5. A stacked bar shows what the owner did afterwards: 126 not reviewed, 24 reviewed and kept, 7 reviewed and reversed, so 7 of 31 reviewed decisions (23%) were reversed; 94 decisions had no earlier precedent to follow." width="800">
  </picture>
</p>

### Reviews

Period: pull requests of this repository merged from 13 November to 12 December 2026 (the 0.3.0 to 0.4.0 cycle).

| Measure | Value |
|---|---:|
| Merged pull requests | 276 |
| Merged pull requests with a review marker | 269 |
| Review reports | 1,307 |
| Reports that sent the change back (REWORK) | 458 (35%) |
| Merged pull requests sent back at least once before merging | 120 (43%) |
| Median reports per reviewed pull request | 4 |

| Review kind | APPROVE | REWORK | Reports | Sent back |
|---|---:|---:|---:|---:|
| Code | 367 | 240 | 607 | 40% |
| Security | 441 | 159 | 600 | 26% |
| Docs | 26 | 44 | 70 | 63% |
| UI | 15 | 15 | 30 | 50% |

| Reviewer family | Reports |
|---|---:|
| Codex | 804 |
| Claude Code | 290 |
| Antigravity | 178 |
| Not named in the marker | 35 |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="reviews-dark.png">
    <img src="reviews-light.png" alt="Review verdicts by review kind: 1,307 review reports on 276 merged pull requests, 120 of them (43%) sent back at least once. Code: 367 APPROVE (60%), 240 REWORK (40%) of 607 reports. Security: 441 APPROVE (74%), 159 REWORK (26%) of 600. Docs: 26 APPROVE (37%), 44 REWORK (63%) of 70. UI: 15 APPROVE and 15 REWORK of 30." width="800">
  </picture>
</p>

### Delegation

Period: 1 November to 12 December 2026, all repositories. A run counts once it has finished; accepted means the coordinator accepted its result, first pass means it was accepted without a rework round.

| Measure | Value |
|---|---:|
| Runs started | 5,162 |
| Runs finished and counted | 4,846 |
| Repositories | 30 |
| Accepted | 82% |
| Accepted on the first pass | 78% |
| Median run time | 6 minutes |
| Started on another family because quota ran out | 574 |
| Started on another family after a failure | 87 |
| Routed by the assignment table / by the user's choice | 4,056 / 1,103 |

| Family | Runs | Accepted | First pass | Median minutes |
|---|---:|---:|---:|---:|
| Codex | 2,612 | 84% | 81% | 4.9 |
| Claude Code | 1,757 | 86% | 82% | 11.0 |
| Antigravity | 477 | 54% | 53% | 5.0 |

| Model (family) | Runs | Accepted | First pass |
|---|---:|---:|---:|
| claude-opus-5-5 (Claude Code) | 1,463 | 86% | 82% |
| gpt-6.2-sol (Codex) | 1,098 | 86% | 85% |
| gpt-6.1-sol (Codex) | 785 | 84% | 78% |
| gpt-6-astra (Codex) | 318 | 92% | 86% |
| gemini-3.8-flash (Antigravity) | 169 | 63% | 61% |
| claude-sonnet-5-5 (Claude Code) | 147 | 83% | 82% |
| gpt-6.1-terra (Codex) | 95 | 76% | 74% |
| gpt-6.2-astra (Codex) | 89 | 63% | 63% |
| gemini-4-argon (Antigravity) | 86 | 51% | 50% |
| gemini-4-neon (Antigravity) | 54 | 43% | 43% |
| gemini-4-hydrogen (Antigravity) | 53 | 72% | 72% |
| claude-fable-5-2 (Claude Code) | 48 | 90% | 90% |
| gemini-4-carbon (Antigravity) | 44 | 39% | 39% |

The model table lists models with 40 runs or more.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="delegation-dark.png">
    <img src="delegation-light.png" alt="Delegated runs by model, 1 November to 12 December 2026: 4,846 finished runs in 30 repositories, 82% accepted, 78% accepted on the first pass, median 6 minutes. Runs, accepted and first-pass share per model, coloured by family: claude-opus-5-5 1,463 runs, 86% accepted, 82% first pass; gpt-6.2-sol 1,098, 86%, 85%; gpt-6.1-sol 785, 84%, 78%; gpt-6-astra 318, 92%, 86%; gemini-3.8-flash 169, 63%, 61%; claude-sonnet-5-5 147, 83%, 82%; gpt-6.1-terra 95, 76%, 74%; gpt-6.2-astra 89, 63%, 63%; gemini-4-argon 86, 51%, 50%; gemini-4-neon 54, 43%, 43%; gemini-4-hydrogen 53, 72%, 72%; claude-fable-5-2 48, 90%, 90%; gemini-4-carbon 44, 39%, 39%." width="800">
  </picture>
</p>

| ISO week (dates in this report) | Claude Code | Codex | Antigravity | Total |
|---|---:|---:|---:|---:|
| W44 (1 Nov) | 0 | 0 | 4 | 4 |
| W45 (2 Nov) | 36 | 404 | 87 | 527 |
| W46 (9 Nov) | 362 | 417 | 170 | 949 |
| W47 (16 Nov) | 281 | 197 | 16 | 494 |
| W48 (23 Nov) | 358 | 211 | 74 | 643 |
| W49 (30 Nov) | 319 | 818 | 66 | 1,203 |
| W50 (7–12 Dec) | 401 | 565 | 60 | 1,026 |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="weekly-dark.png">
    <img src="weekly-light.png" alt="Delegated runs per week by family, stacked columns for ISO weeks 44 to 50 of 2026: W44 4 runs, W45 527, W46 949, W47 494, W48 643, W49 1,203, W50 1,026. Codex carries the largest share in W45, W46, W49 and W50, Claude Code in W47 and W48; from W46 on, Antigravity carries the smallest share." width="800">
  </picture>
</p>

### Session-start cost

Measured on 12 December 2026 as characters divided by 4. The tests fail when a number grows past its ceiling, set 10% above the measured value ([token budget](../specs/token-budget.md)).

| Host | Tokens added to every new session | Ceiling |
|---|---:|---:|
| Claude Code | 2,406 | 2,647 |
| Codex | 2,148 | 2,362 |
| Antigravity | 1,903 | 2,093 |

| Task | Skill files the agent reads, in tokens |
|---|---:|
| A small fix through `coding-router` | 5,937 |
| A release pass through `versioning` | 15,750 |
| A delegated code review through `delegate`, then `review-gate` | 42,593 |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="tokens-dark.png">
    <img src="tokens-light.png" alt="What the plugin adds to each new session, in tokens, with the ceiling the tests enforce 10% above each: Claude Code 2,406, Codex 2,148, Antigravity 1,903. A small fix routed through coding-router reads about 5,900 tokens of skill files." width="800">
  </picture>
</p>

## How to reproduce

Every number comes from records the plugin keeps on your own machine, or from this repository:

- **Delegation:** `python3 skills/delegate/scripts/ledger.py summary --since 2026-11-01` prints acceptance, first pass and timing per family, model and kind from your local ledger (add `--json` for rows). `/status` shows the same ledger on the dashboard.
- **afk:** the lease log under the plugin's data root records every decision, action, park and merge made under a lease; `afk.py review` records whether the owner kept or reversed a decision.
- **Reviews:** the review markers (`fnl-review`) posted on this repository's merged pull requests, counted per kind and verdict.
- **Session-start cost:** `python3 -m unittest tests.test_token_budget` measures every item against its ceiling; the recorded tables are in [docs/specs/token-budget.md](../specs/token-budget.md).

Your own numbers will differ with your repositories, models and settings.
