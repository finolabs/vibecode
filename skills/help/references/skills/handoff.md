# handoff

Typed by the user, or loaded by `delegate` or on session wrap-up.

**What it does.** Dispatch sends one task with a self-contained brief and a hard time budget. Resume saves progress and writes back decisions and lessons through `tidy`. A handover for one repository or a save all request also stops the outgoing coordinator's loop and settles the runs and sessions it started for the repository. This stop procedure is advisory (agent judgment). Take over checks the evidence and records the replacement coordinator after the user hands over.

**When to use it.** Handing one task or half-finished work to an agent, restarting a timed-out or stalled run with a fresh brief, sending review findings back for a fix, wrapping up to resume later, or continuing when the current host runs out of quota.

**Type** `/handoff` on Claude Code and Antigravity, or `$handoff` on Codex. On Claude Code the namespaced command is `/finolabs-vibecode:handoff`. Use `all` to request saves, `takeover` in one checkout or `takeover all` from any folder to survey and pick repositories. Dispatch arguments are `[--agent claude|codex|antigravity|zcode] [--model <id>] [--worktree] <task>`.

## Tips

- `/handoff all` costs a turn in every recipient session. Use it before quota runs out. The sender verifies save times and gives you paste text for unreachable coordinators after waiting at most five minutes.
- `/handoff takeover all` lists the holder, the last registered coordinator’s host and install, handover age, later activity, open runs and local work that needs attention. Choose the repositories to take. When taking several, one coordinator session per repository is recommended.
- Session startup shows the age of another session’s holder record and marks it stale after seven days. The record still stands until takeover.
- A replacement can reconstruct a missing or stale handover from recorded evidence. It marks inferences and asks about unrecorded decisions or approvals before dependent work. The previous host checks the holder and follows the same takeover steps when you give it back the repository.
- Without `--agent`, `delegate` picks the agent and model.
- `--worktree`, or any parallel dispatch, gives the run its own worktree on a short branch.
- The brief names the unit’s integration branch and whether the run opens a pull request (normally no). It keeps your intent: investigate-only says "Do not edit files"; a refactor says "refactor, not rewrite".
- Only multi-unit mechanical batch briefs use `Batch: mechanical`. Before fan-out, `brief_check.py` requires nonempty `Plan acknowledgment:` and `Pilot result and scale decision:` lines in the marked batch brief. Ordinary briefs need neither field.
- Review and rework briefs carry `## Proportion` with the blocking rule, the rule against adding a layer and the test limits, plus `## Out of scope` with hardening and deferred items. A rework brief also carries `## Dispositions`.
- Carry the release scale and revisit condition in release-unit implementation and review briefs when available. Include the approved review stance when available.
- Release-flow review briefs name the stage and scope fix reviews to the fix. A review brief also carries `Round: <n>`, its scope (`Scope: whole (<reason>)`, or `Reviewed head:`, `Shared base:` and `## Delta`) and `## Earlier findings` from `review_route.py --rounds`. `rule_8_scope` and `rule_8_earlier_findings` refuse a brief without them; `warning rule_8_round` does not, and reads it as round 1. A review brief without `## Need` or a test-module count in `## Budget` gets `warning rule_9_need` or `warning rule_9_budget`, never a refusal.
- `rule_6_proportion` means a review or rework brief needs `## Proportion`. `rule_5_dispositions` means a rework brief needs `## Dispositions` or its fix-now list exceeds `Fix-now cap` (default 5).
- Review briefs give the posting command to run from the assigned checkout. If a brief uses a literal `--body-file` path, it must be absolute and outside any Git checkout. Otherwise the checker refuses it with `rule_11_post_body_file`.
- `warning rule_1_location` means the brief is inside a Git checkout but outside its `.finolabs/briefs/` folder. It does not refuse the brief.
- The final `verify_claim.py` command needs `--brief`, `--base` and `--head`. Brief lint warns when any of these options is missing.
- `warning rule_7_test_level` does not refuse the brief: `## Tests to run` should have one `Level: <0 to 4>` line, and from level 3 up a `Question:`, a `Cost:` and a `Stop:` line.
- Dispatch needs `delegate`, Resume needs `tidy`, and takeover uses both. The multi-repository commands also use `afk` for shared registry and session discovery.
