# Settings and enforcement

The mode meanings live in the skill's Delegation mode section. These are user preferences for handing work off and entering the coding guideline. They grant no permissions. If a required review cannot be arranged under the chosen mode, obtain the needed authorization; never waive the gate.

## Read and change

The read-only `scripts/mode.py` prints JSON keys `delegation_mode`, `routing` and `auto_gate` and exits 0. For Delegation mode and Routing, precedence is `FNL_DELEGATION_MODE` / `FNL_ROUTING`, then the `delegation` area of the machine settings (`settings.json` once converted, else `## Delegation mode` / `## Routing` in `host.md`; `ORCHESTRATION_HOST_CONFIG` may override the displayed mode only), then `suggest` / `on`. A present but invalid environment value uses the default, not the file value. A missing, unreadable, non-UTF-8, oversized, non-regular or symlinked file supplies no settings; symlinked parent directories are refused too. Duplicate or invalid setting sections use that setting's default. Reading never writes config. Change these preferences through `/setup mode`. Auto gate defaults to `off`. A canonical `on` opts in. `FNL_AUTO_GATE` values `off`, `0`, `false` or `no` (case-insensitive) disable it, and every other environment value leaves the file setting unchanged.

To change a preference, show the requested headings and values and write only what the user chooses. Environment overrides still win. Re-read before routing when the relevant environment or file changes. No mode substitutes for capability, quota, permission or acceptance evidence. Record an automatic routing decision using the existing ledger start reason and note; no new usage event is needed.

## Auto enforcement

| Mode | Enforcer and limits |
| --- | --- |
| `auto` | On Claude Code with the opt-in, a keep opens file writes and recognized Bash starts. A handoff opens starts and subagent writes only. File tools use the target's checkout. After three denials per branch in 14 days, calls proceed with a missing-decision or missing-keep notice. Errors allow silently. Elsewhere, agent judgment is advisory. |

The gate requires opt-in and Delegation mode `auto` in canonical machine settings. It reads `delegation.auto_gate` and `delegation.mode` in converted `settings.json`, or the corresponding headings in canonical `host.md`. The environment may only turn the gate off.

The latest decision governs and resets the count. The hook reads target paths and Bash commands in memory only. Resolved targets outside Git or under `.finolabs/briefs/`, `.finolabs/notes/` or `.finolabs/logs/` of their own checkout pass. Further tasks on a branch with a keep and Bash writes through Python or `sed` have no separate check. Events of 64 KiB or more consume no denial. A hook killed during a state write may leave a `.auto-gate-<hex>` temporary file in the state folder. These files do not count as decisions or denials; automatic cleanup is not implemented. Stale files can be removed by hand when no writer is active.

Turn the gate off with `/setup mode auto-gate off` or `FNL_AUTO_GATE=off`.

## Host limits

| Host | What can support the preference | What remains unverified |
| --- | --- | --- |
| Claude Code | SessionStart reminds when Routing is on. The auto gate matches file tools and Bash, and skips native Monitor events. | Code Mode remains unverified. Headless Claude Code 2.1.346 was checked. |
| Codex | SessionStart builds the same reminder, after the user trusts plugin hooks | Trust, installed hook execution and continued compliance |
| Antigravity | Agent judgment; no enforcement hook this pack relies on | Continued compliance; the always-on rule file is static and Routing cannot affect it |

Routing off removes the coding-router instruction from this pack's generated session-start hook text on Claude Code and Codex. The session-start hook fails open to on and never blocks; the separate auto gate is described under Auto enforcement above. The skill remains available by name. Existing user or repository instructions can still require it; the switch does not rewrite those instructions. A file inspection or a successful local hook test cannot prove that an installed host invokes it.
