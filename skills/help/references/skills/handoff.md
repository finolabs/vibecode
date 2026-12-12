# handoff

Typed by the user, or loaded by `delegate` or on session wrap-up.

**What it does.** Writes a self-contained brief for an agent that starts with zero context. In Dispatch mode it sends one task to another agent now, under a hard time budget; in Resume mode it follows `tidy` "Handover content" to save progress and "Remember or recall" to write back new decisions and lessons. A later session or another agent can continue from the handover. In Take over mode, a replacement host finds the repository's latest handover, checks it against git, pull requests and the ledger, and records itself as coordinator after the user hands over.

**When to use it.** Handing one task or half-finished work to an agent, restarting a timed-out or stalled run with a fresh brief, sending review findings back for a fix, wrapping up to resume later, or continuing when the current host runs out of quota.

**Type:** Claude Code `/finolabs-vibecode:handoff` or `/handoff`; Codex `$handoff`; Antigravity `/handoff`. For a takeover, type `/handoff takeover` (Codex `$handoff takeover`) from the replacement host. Dispatch arguments are `[--agent claude|codex|antigravity|zcode] [--model <id>] [--worktree] <task>`.

## Tips

- Without `--agent`, `delegate` picks the agent and model.
- `--worktree`, or any parallel dispatch, gives the run its own worktree on a short branch.
- The brief names the unit’s integration branch and whether the run opens a pull request (normally no). It keeps your intent: investigate-only says "Do not edit files"; a refactor says "refactor, not rewrite".
- Only multi-unit mechanical batch briefs use `Batch: mechanical`. Before fan-out, `brief_check.py` requires nonempty `Plan acknowledgment:` and `Pilot result and scale decision:` lines in the marked batch brief. Ordinary briefs need neither field.
- Review and rework briefs carry `## Proportion` with the blocking rule, the rule against adding a layer and the test limits, plus `## Out of scope` with hardening and deferred items. A rework brief also carries `## Dispositions`.
- A review brief also carries `Round: <n>`, its scope (`Scope: whole (<reason>)`, or `Reviewed head:`, `Shared base:` and `## Delta`) and `## Earlier findings` from `review_route.py --rounds`. `rule_8_scope` and `rule_8_earlier_findings` refuse a brief without them; `warning rule_8_round` does not, and reads it as round 1. A review brief without `## Need` or a test-module count in `## Budget` gets `warning rule_9_need` or `warning rule_9_budget`, never a refusal.
- `rule_6_proportion` means a review or rework brief needs `## Proportion`. `rule_5_dispositions` means a rework brief needs `## Dispositions` or its fix-now list exceeds `Fix-now cap` (default 5).
- `warning rule_7_test_level` does not refuse the brief: `## Tests to run` should have one `Level: <0 to 4>` line, and from level 3 up a `Question:`, a `Cost:` and a `Stop:` line.
- Dispatch needs `delegate`, Resume needs `tidy`, and Take over uses both; a missing one is named with its install command.
