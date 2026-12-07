# Capability map

Checked 2026-12-01. Review by 2026-12-31.

Benchmark figures below are BenchLM's (benchlm.ai, data as of 2026-12-06, read 2026-12-07): its BenchAlign surface scores on a 0-100 scale, with 90% intervals of about ±7 points that BenchLM marks unvalidated, so a gap of a few points ranks models only loosely.

Codex and Antigravity lineups come from `codex debug models` (codex-cli 0.169.0) and `agy models` (agy 1.5.20), their tiers from the providers' model pages.

This tier table is seed data. The machine's user-confirmed `Agents on this machine` section in host config wins for presence, coordinator family and allowed models; `unverified` is not permission to probe or dispatch. Refresh it with `/setup scan`.

Model lineups, quotas and flags change every few weeks: before routing on a row, confirm the model still exists with the recheck command, and update this file when it has drifted. Past the review-by date, treat every row as unverified until its recheck command confirms it; whoever updates the file sets both dates again as ISO dates (`YYYY-MM-DD`), the review-by date at most a month after the check. Vendor benchmark numbers are the vendor's own; the ledger summary (`status`) is the evidence that counts on this machine.

## Tiers

Route by tier first, then by agent. A tier names what the work needs; the agent sections below say which model on each agent serves it.

- **frontier**: novel design, subtle bugs, long autonomous runs, main implementation of hard code, very complex work and complex UI, and reviews of that work; the reason goes in the dispatch line and the ledger label.
- **strong**: everyday agentic coding across several files, hard implementation with clear acceptance tests, and code, security and UI reviews of easy to hard work.
- **fast**: bounded edits, mechanical changes, extraction, bulk runs.

| Tier | Claude Code | Codex | Antigravity | ZCode |
| --- | --- | --- | --- | --- |
| frontier | Opus 5.5; Fable 5.2 at levels 4-5 when Opus has already fallen short; Mythos 5.2 at level 5, only where the organization has access | `gpt-6.2-astra` | `gemini-4-neon-*` for general work; `gemini-4-carbon-*` for vision-grounded and UI work and security; the orchestrators | unverified |
| strong | Sonnet 5.5 | `gpt-6.2-sol` (the weakest strong-tier coder, kept for quota and price); `gpt-6.1-sol` when 6.2 Sol is out of quota | `gemini-4-hydrogen-*` | unverified |
| fast | Haiku 5.5 | `gpt-6.1-terra`; `gpt-6-luna` for mechanical work only | `gemini-4-hydrogen-low` | unverified |

The tier says what the work needs; the "Matrix" below fixes the model and effort for each kind and level, and `route_pick.py` prints them.

The model places the work in a tier; effort is a separate choice. **Choose the model and the effort per dispatch from the work** (owner decisions, 30/11/2026 and 01/12/2026, narrowing the effort default of 04/11/2026): the "Matrix" below gives both for the kind and level, never the coordinator's own model or effort, with `medium` as the default effort and `low` for trivial work, mechanical edits, re-posts and routine docs reviews. `high` is for levels 4 and 5 (very complex logic, complex UI, the security of a sensitive boundary), with the reason stated, and never a first pick below level 4; `xhigh` and `max` run only on a retry after a `high` run fell short (`route_pick.py pick --retry`). Effort is the cheapest lever: each step above `medium` costs noticeably more output tokens for a few points of quality (a third-party index measured this on 6.2 Sol; the same shape is assumed, unverified, for Claude and Gemini). Every command form passes the effort explicitly (`--effort medium`, `-c model_reasoning_effort=medium`, the `-medium` suffix, `effort: medium` in the agent files), so no run inherits the coordinator's own effort. Enforcer: the agent files' frontmatter on Claude Code (host); `route_pick.py` prints the model, the effort and why, `route_task.py` the tier and effort, and both mark escalations (`reason-required`, `reason=required`); passing them is advisory (agent judgment). A host config's "Effort preference" overrides this default.

Each agent's own scale (checked 04/11/2026 with its CLI): Claude Code `low`, `medium`, `high`, `xhigh`, `max`; Codex the same five plus `ultra` (maximum reasoning with automatic task delegation; `gpt-6-luna` has no `ultra`); Antigravity `low`, `medium`, `high`, and `xhigh` on Neon and Hydrogen (agy 1.5.20), written as the model name's suffix. Use one five-level scale across agents, `low`, `medium`, `high`, `xhigh`, `max`, and map it to the agent in hand: an agent that lacks a level takes the nearest one below it (Antigravity has nothing above `xhigh`, and Carbon nothing above `high`). Routing never picks Codex's `ultra` or Claude Code's `ultracode`: both delegate on their own, and delegation stays with the coordinator.

Capability order when two choices fit equally, for code: **Codex, then Antigravity, then Claude Code** (proposed 07/12/2026, replacing Claude Code first; it takes effect only with the owner's approval of the pull request that records it). Two reasons. BenchLM's coding surface no longer puts Claude first at the frontier: Gemini 4 Carbon 91.8, Gemini 4 Neon 91.6, GPT-6.2 Astra 88.3, Claude Opus 5.5 88.1; only Claude Fable 5.2 leads (92.3), at twice Opus's price ($8/$40 against $4/$20 per million input/output tokens). And the coordinator, most often a Claude Code session, spends its own family's quota on coordination, so equal work sent elsewhere keeps that quota for coordinating. For plain content writing (documentation, prose and copy with no code change) the order is **Codex, then Claude Code, then Antigravity**. This order is the one `route_task.py` prints and the one routing uses for implementation work; the fallback order for reviews is `review_route.py`'s (`review-gate` references, `routing-and-posting.md`), which this change leaves as it was. Enforcer: `route_task.py` prints the order; following it is advisory (agent judgment).

## Claude Code

Recheck: `claude --help`, `/model` in a session, and the [model overview](https://platform.claude.com/docs/en/about-claude/models/choosing-a-model).

- Models: Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5; 1M context each. Effort `low`, `medium`, `high`, `xhigh`, `max`; `ultracode` is not a level but a session setting (`/effort`, or `--effort ultracode`, which also sets `xhigh`) that makes Claude plan dynamic subagent workflows on its own, so routing never picks it. Pin full model IDs in headless runs: aliases such as `opus` map to different models on different providers.
- Strengths: long-running agentic coding and terminal work (Opus 5.5), frontend work (Opus 5.5 is second on BenchLM's frontend surface, 83.2), the strongest reasoning and coding for hard cases (Fable 5.2: BenchLM coding 92.3, first; at twice Opus's price, so it stays at levels 4-5 after Opus has fallen short), speed with good judgement (Sonnet 5.5), cheap high-volume subtasks (Haiku 5.5).
- Restricted: Mythos 5.2 (`claude-mythos-5-2`) is Fable 5.2 for organizations verified through Anthropic's programs, such as the Cyber Verification Program, with the same specifications and price ([model page](https://platform.claude.com/docs/en/models/mythos-5-2/overview), read 2026-12-03). The matrix never picks it by itself. A review by Fable or Mythos counts on a change Opus, Sonnet or Haiku wrote (`review-gate` "Who reviews"), at about twice Opus's price. An organization with access pins it on the install signed in to that account, for example for security reviews: `claude: levels 1-5; models claude-mythos-5-2 for security-review, levels 5-5 | claude-fable-5-2 for security-review, levels 4-4` (`/setup delegation`). Work sent to that install must be work the organization's access covers (advisory, agent judgment).
- Levels (owner decision, 03/12/2026): on Claude installs, Fable runs only on work of levels 4 and 5, Mythos only on level 5. `route_pick.py` replaces a pin of either on easier work by the matrix cell (`why=below-level-pin`).
- Quota: plan limits or API billing. A rate limit shows as a `system/api_retry` event with `rate_limit` in `stream-json` output.

## Codex

Recheck: `codex debug models`, `codex exec --help`, and the [models page](https://developers.openai.com/codex/models).

- Models (codex-cli 0.169.0, [models page](https://learn.chatgpt.com/docs/models), read 2026-12-01): `gpt-6.2-astra` and `gpt-6-astra` (most capable, for the most demanding work), `gpt-6.2-sol` (everyday coding at fewer credits than Astra, 500k context; the models page's example configuration) and `gpt-6.1-sol` (close to Astra at lower cost), `gpt-6.1-terra` (fast; UI, vision, computer use), `gpt-6-luna` (most efficient, high-volume focused tasks). Not routed: `gpt-6-sol` (the page gives it no role), the older `gpt-5.6-sol`, `-terra` and `-luna`, and the hidden `gpt-reserve` and `codex-auto-review`. Effort `low`…`max`, plus `ultra`, which fans out to subagents by itself. Codex's own default effort is `low` for most Sol, Astra and Terra models, so always pass `-c model_reasoning_effort=<level>`.
- Benchmarks (BenchLM, 2026-12-06): `gpt-6.2-astra` coding 88.3, agentic 92.7, multimodal grounded 90.8 (first); `gpt-6.2-sol` coding 80.9 (agentic 86.6), the weakest coder of any family's strong-tier default here: it stays the strong-tier and review default for its quota and price ($2/$10 per million tokens, a quarter of Astra's), and work that needs more goes to level 4-5 cells or another family.
- Weak spot: Luna often fails to disclose a broken tool in OpenAI's own tests. Keep it off work where a silent tool failure would pass unnoticed.
- Quota: per model per 5 hours on Plus and Business, and Astra runs out roughly ten times sooner than Luna. There is no headless quota query: a `turn.failed` or `error` event in `--json` output, or a usage-limit message in the log, means `quota`.

## Antigravity

Recheck: `agy models`, `agy --help`, and `agy -p /usage --output-format json`.

- Models (agy 1.5.20, [models page](https://antigravity.google/docs/models) and the [Hydrogen announcement](https://antigravity.google/blog/gemini-4-hydrogen-in-google-antigravity), read 2026-12-01): `gemini-4-neon-{low,medium,high,xhigh}` (the default, deepest reasoning) and `gemini-4-carbon-{low,medium,high}` (frontier reasoning); `gemini-4-hydrogen-{low,medium,high,xhigh}` (fast everyday coding and the default executor, on every plan, scoring at Argon's level); `gemini-4-argon-{low,medium,high}`, `gemini-3.8-flash-{low,medium,high}` and `gpt-oss-120b-medium`, which Google removed on 30/11/2026 although `agy models` 1.5.20 still lists them (never routed); the `gemini-pro-orchestrator` models (`gemini-pro-orchestrator` with a Carbon planner, `-neon`, `-argon`), which pair a planner that plans and reviews with Hydrogen as executor, used for level 4 and 5 implementation (they set their own effort); and Anthropic models served through Antigravity (`claude-opus-5-5-*`, `claude-sonnet-5-5-*`, on paid plans; their tier through Antigravity is unverified). The suffix and `--effort` set the same level.
- Frontier choice (BenchLM, 2026-12-06): Neon first for general work (agentic 92.3 against Carbon's 88.9, reasoning 93.9 against 89.1, coding 91.6 against 91.8); Carbon for vision-grounded and UI work (multimodal grounded 85.7 against 82.6) and security, where BenchLM puts it first on cybersecurity (90.9, an estimate, not a supported score). The matrix cells below are unchanged by this note.
- Strengths: 1M context on Hydrogen with image, video, audio and PDF input: inputs above 512K tokens, long logs, recordings and large documents go to Hydrogen; Neon's context in Antigravity is 512K (unverified against the API page, which says 1M). Hydrogen `low` is the cheapest model for trivial work.
- Weak spots: terminal-heavy work (third-party reports put Gemini behind Opus 5.5). Headless runs soft-deny every shell command outside the allow-rules.
- Quota: separate pools for the Gemini models and for the Claude and GPT models (the plugin's quota reader still names an Argon pool from before the removal); each pool has a 5-hour and a weekly limit. `/usage` in JSON gives `remaining_fraction` and `reset_time` per bucket. One empty pool leaves the others usable.

## ZCode

Read from ZCode's own CLI documentation on 12/11/2026 (`agents/zcode.md` "ZCode"). Recheck: `zcode --version` and the model chosen in ZCode's settings.

- Trust bar: published by Z.ai ([zai-org/ZCode](https://github.com/zai-org/ZCode), Apache-2.0, actively maintained). A dispatch sends the brief and the repository code it reads to the model provider set in ZCode's configuration, under that provider's terms.
- Models: chosen in ZCode's own settings; the CLI has no per-dispatch model flag, so a `zcode` model in the assignment matrix and in host config `## ZCode` is a record of the user's choice, not an argument. <list the confirmed model ids here>.
- Effort: the CLI has no effort flag, so the effort default above does not apply to ZCode.
- Quota: no probe parser exists, so treat quota as unverified.

## Matrix

Owner decision, 01/12/2026: the model and effort for each kind of work, by level (1 trivial to 5 very hard; `grade.md`), inside the family that routing chose. Reviews stay with a family other than the author's (`review-gate`), except that a higher model may review a lower model of its own family. `run_choice.py` holds the same table (`MATRIX`) and `route_pick.py` prints the cell; keep the two in step. A model the assignment matrix pins for an install (for example Opus for an install's main implementation) stays, and its effort still comes from the cell; a pinned model listed under "Exclusions", or pinned on a Claude install for work below its level (Fable 4, Mythos 5), is replaced by the cell. Cells are model / effort; C is Claude Code, X Codex, A Antigravity, whose models take the effort as their suffix.

**implement**

| Level | C | X | A |
| --- | --- | --- | --- |
| 1 | Haiku 5.5 / low | `gpt-6.1-terra` / low | Hydrogen / low |
| 2 | Sonnet 5.5 / medium | `gpt-6.2-sol` / low | Hydrogen / medium |
| 3 | Sonnet 5.5 / medium | `gpt-6.2-sol` / medium | Hydrogen / medium |
| 4 | Opus 5.5 / medium | `gpt-6.2-sol` / high | orchestrator with a Neon planner |
| 5 | Opus 5.5 / high | `gpt-6.2-astra` / high | orchestrator with a Carbon planner |

Graphics, frontend, design, video and 3D work on Claude Code takes Opus 5.5 / medium from level 3, and `high` only for complex UI.

**code-review**

| Level | C | X | A |
| --- | --- | --- | --- |
| 1-2 | Sonnet / low | `gpt-6.1-terra` / medium, then `gpt-6.2-sol` / medium | Hydrogen / medium |
| 3 | Sonnet / medium | `gpt-6.2-sol` / medium | Neon / medium |
| 4 | Opus / medium | `gpt-6.2-sol` / high | Neon / high, or Carbon / medium |
| 5 | Opus / high | `gpt-6.2-astra` / high | Carbon / high |

**security-review**

| Level | C | X | A |
| --- | --- | --- | --- |
| 1-2 | Sonnet / medium | `gpt-6.2-sol` / medium | Neon / medium |
| 3 | Sonnet / medium | `gpt-6.2-sol` / medium | Neon / medium |
| 4 | Opus / medium | `gpt-6.2-sol` / high | Carbon / medium |
| 5 | Opus / high | `gpt-6.2-astra` / high | Carbon / high |

**docs-review**

| Level | C | X | A |
| --- | --- | --- | --- |
| 1-2 | Haiku / low, then Sonnet / low | `gpt-6.1-terra` / low to medium | Hydrogen / low |
| 3 | Sonnet / medium | `gpt-6.2-sol` / medium | Hydrogen / medium |
| 4 | Sonnet / medium | `gpt-6.2-sol` / medium | Hydrogen / high |
| 5 | Sonnet / high | `gpt-6.2-sol` / high | Neon / high |

**ui-review and design**

| Level | C | X | A |
| --- | --- | --- | --- |
| 1-2 | Sonnet / medium | `gpt-6.1-terra` / medium | Hydrogen / medium |
| 3 | Opus / medium | `gpt-6.1-terra` / medium | Neon / medium |
| 4-5 | Opus / high | `gpt-6.2-sol` / high | Carbon / high |

**navigator and advisor**

| Level | C | X | A |
| --- | --- | --- | --- |
| 1-2 | Sonnet / low | `gpt-6.1-terra` / medium | Hydrogen / medium |
| 3 | Sonnet / medium, then Opus / medium | `gpt-6.2-sol` / medium | Neon / medium |
| 4 | Sonnet / medium, then Opus / medium | `gpt-6.2-sol` / medium to high | Neon / high |
| 5 | Opus / high | `gpt-6.2-astra` / high | Carbon / high |

**plan** (owner decision, 01/12/2026: Opus from level 3, because a spec error compounds into every later step and planning is mostly input tokens)

| Level | C | X | A |
| --- | --- | --- | --- |
| 1-2 | Sonnet 5.5 / medium | `gpt-6.2-sol` / low | Hydrogen / medium |
| 3 | Opus 5.5 / medium | `gpt-6.2-sol` / medium | Neon / medium |
| 4 | Opus 5.5 / medium | `gpt-6.2-sol` / high | Neon / high |
| 5 | Opus 5.5 / high | `gpt-6.2-astra` / high | Carbon / high |

**mechanical** (`route_pick.py pick --kind mechanical`: re-posting a review after a clean merge of main, renames, version bumps, ledger chores)

| Level | C | X | A |
| --- | --- | --- | --- |
| 1-2 | Haiku / low | `gpt-6-luna` / low, its outcome checked by a script | Hydrogen / low |
| 3-4 | Sonnet / low | `gpt-6.1-terra` / low to medium | Hydrogen / medium |

Mechanical work is never escalated past these rows; a failure goes back to the coordinator. Where a cell names two choices, `route_pick.py` prints the first.

**Effort ceiling** (owner direction, 01/12/2026, which governs any cell above): a first dispatch runs at `medium` at most up to level 3 and `high` at most at levels 4 and 5; `xhigh` and `max` are never a first pick. `route_pick.py` holds every cell and a pinned model's effort suffix to that ceiling (`why=` then says `capped`).

**Escalation.** A run that fell short is retried one effort step up on the same model first (`route_pick.py pick --retry`, which steps the printed effort up once, to `xhigh` only after `high`, and marks `why=` with `retry`), then one model up, up to the family's ceiling; past it, the work goes to another family. Ceilings: Claude Code Opus 5.5 / high (`xhigh` once after a failure); Codex `gpt-6.2-astra` / high (`xhigh` once after a failure); Antigravity Carbon / high or Neon / xhigh after a failure.

**Exclusions.** Never routed: Codex `gpt-6-luna` for implementation and reviews (it often fails to disclose a broken tool in OpenAI's own tests); `codex-auto-review` (not a diff reviewer) and `gpt-reserve` (not selectable); `gpt-6-sol`, the `gpt-5.6` models and `gpt-6-astra` (dominated by the 6.2 models); Antigravity Argon, Flash and `gpt-oss-120b-medium` (removed by Google on 30/11/2026); Codex `ultra` and Claude Code `ultracode`. Open: no per-model code-review benchmark exists for any family, and effort-to-quota multipliers are unofficial for Gemini and unpublished for Codex plans.

## Strength overrides

Apply these after the tier is set, before the capability order:

- Large logs, screenshots, recordings, PDFs or a whole-repository read → Antigravity Hydrogen.
- UI from a design image, or computer use → Codex Terra or Antigravity Neon.
- Image generation → Codex (Antigravity's image model cannot be selected in `agy`); transcription and screenshots → Codex `gpt-6.1-terra` at `low` (`gpt-6.2-sol` at `medium` from level 4).
- Terminal-heavy work (builds, debugging under a shell, migrations run by hand) → Claude Code or Codex.
- Bulk mechanical edits across many files → the fast tier of whichever agent has the most quota left.
