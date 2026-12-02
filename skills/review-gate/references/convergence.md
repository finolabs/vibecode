# Review convergence

Apply these rules when reviewing, deciding dispositions or briefing a review or rework run.

- **Blocking.** A finding blocks if it breaks an acceptance criterion, a constitution principle or a scoped rule (including `CLAUDE.md` and `AGENTS.md`), or is a regression. Security CRITICAL, HIGH and NEEDS-VALIDATION always block. Put every other finding under `### Deferrable`, whatever its severity. Use `verdict=APPROVE` when only Deferrable findings remain. Advisory (agent judgment); `merge_check.py` checks the posted verdict.
- **Dispositions.** In the rework brief, give each finding one disposition: fix now, defer with the task or follow-up that owns it, or reject with a reason. Carry at most `Fix-now cap` fix-now items (default five). Record the owner's explicit approval for any accepted security risk. Advisory (agent judgment). Brief lint: `brief_check.py`.
- **No new layer.** For a finding in a mechanism added in an earlier round, revert the mechanism or narrow its scope. Advisory (agent judgment).
- **Two failed patches.** After two failed patches of the same invariant, run the `coding-router` Checkpoint and replace the mechanism with the smallest design that can be checked. Stop before a third patch. Advisory (agent judgment). This counts patches of one invariant. The pull request round cap counts REWORK rounds and has its own [stop procedure](rework.md).
- **Delta-only re-review.** Review the delta since the last reviewed head and the impact set it reaches. Confirm closure of the earlier findings. Findings outside the delta are follow-ups. Advisory (agent judgment).
- **Briefs repeat the rules.** Every review and rework brief carries a `## Proportion` section that spells out the blocking rule, the no-new-layer rule and the `checks` test limits. Put the rules in the brief itself so worktrees, Codex and headless runs receive them with the task. Advisory (agent judgment) for the contents. Brief lint: `brief_check.py`.
