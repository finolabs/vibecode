# Settings and enforcement

The mode meanings live in the skill's Delegation mode section. These are user preferences for handing work off and entering the coding guideline. They grant no permissions. If a required review cannot be arranged under the chosen mode, obtain the needed authorization; never waive the gate.

## Read and change

The read-only `scripts/mode.py` prints JSON keys `delegation_mode`, `routing` and `auto_gate` and exits 0. For Delegation mode and Routing, precedence is `FNL_DELEGATION_MODE` / `FNL_ROUTING`, then the `delegation` area of the machine settings (`settings.json` once converted, else `## Delegation mode` / `## Routing` in `host.md`; `ORCHESTRATION_HOST_CONFIG` may override the displayed mode only), then `suggest` / `on`. A present but invalid environment value uses the default, not the file value. A missing, unreadable, non-UTF-8, oversized, non-regular or symlinked file supplies no settings; symlinked parent directories are refused too. Duplicate or invalid setting sections use that setting's default. Reading never writes config. Change these preferences through `/setup mode`. Auto gate defaults to `off`. A canonical `on` opts in. `FNL_AUTO_GATE` values `off`, `0`, `false` or `no` (case-insensitive) disable it, and every other environment value leaves the file setting unchanged.

To change a preference, show the requested headings and values and write only what the user chooses. Environment overrides still win. Re-read before routing when the relevant environment or file changes. No mode substitutes for capability, quota, permission or acceptance evidence. Record an automatic routing decision using the existing ledger start reason and note; no new usage event is needed.

## Auto enforcement

In `auto`, follow the [host role](route.md#keep-or-hand-off) on every host (advisory, agent judgment). Claude Code enforces covered actions when `delegation.auto_gate` is `on` and `delegation.mode` is `auto` in canonical machine settings (`settings.json` or the corresponding `host.md` headings). The environment can disable the gate.

- **Host writes.** The hook checks file-tool targets and literal Bash writes before they run, then observes changed files and commits after Bash. `.finolabs/`, Git-ignored files, `CLAUDE.md`, `AGENTS.md`, `CONTEXT.md`, spec Markdown and Markdown in `.specify/memory/`, `adr`, `decisions` or `context` have no Markdown limit. Plan outputs and other Markdown share 12,000 characters per turn with subagents without a dispatch on that branch. The crossing call passes. Hand off the rest with the written text as its start, or continue under a confirmed host exception for the branch. The hook holds new `SKILL.md` files and new Markdown in rules and agent folders, including `.clinerules/` and `.github/instructions/`. For PDF, Word, Excel, PowerPoint and CSV, the host gets two calls per turn to edit one existing file or place a finished file by plain `cp` or `mv`. The size of an edit and work outside Git are advisory (agent judgment).
- **Starts and skills.** A keep or handoff opens recognized Bash branch or worktree starts for 14 days. The hook denies covered implementation Skill calls by the host. An open implementation dispatch naming a subagent opens held writes for that subagent on the branch and exempts its Markdown from the turn count and limit.
- **Denied calls.** Follow the denial's handoff instructions or have the owner type `/delegate host <task>` for a [host exception](route.md#host-exception). A retry without the required decision stays denied. Read-only calls and plugin dispatch and acceptance commands pass. A write detected after Bash can pause later Bash calls; the pause ending grants no write permission. See the `help` skill's troubleshooting reference for coverage limits.

The hook reads paths and commands in memory only. It allows silently on errors, detached or unreadable `HEAD` and worker mode. Markdown file-tool events must be under 512 KiB. Other events must be under 64 KiB. A hook killed during a state write may leave a `.auto-gate-<hex>` temporary file in the state folder. It makes no decision or denial and can be removed by hand when no writer is active.

Turn the gate off with `/setup mode auto-gate off` or `FNL_AUTO_GATE=off`.

## Host limits

| Host | What can support the preference | What remains unverified |
| --- | --- | --- |
| Claude Code | SessionStart reminds when Routing is on. The auto gate checks covered file tools, Bash and Skill calls and skips native Monitor events. | Code Mode remains unverified. The turn ID and typed command were probed in headless Claude Code 2.1.346. |
| Codex | SessionStart builds the same reminder, after the user trusts plugin hooks | Trust, installed hook execution and continued compliance |
| Antigravity | Agent judgment; no enforcement hook this pack relies on | Continued compliance; the always-on rule file is static and Routing cannot affect it |

Routing off removes the coding-router instruction from this pack's generated session-start hook text on Claude Code and Codex. The session-start hook fails open to on and never blocks; the separate auto gate is described under Auto enforcement above. The skill remains available by name. Existing user or repository instructions can still require it; the switch does not rewrite those instructions. A file inspection or a successful local hook test cannot prove that an installed host invokes it.
