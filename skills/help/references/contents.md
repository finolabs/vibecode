# Contents

The user asks what is in the plugin, or what exists for a purpose. Read [map.md](map.md) and list the skills, agents and scripts in two groups, as the map does. **Skills you type**: `setup` (including `/setup <feature>`, `instructions`, `doctor`, `scan` and `mode`), `update`, `status`, `help` and `afk`, which only the user can start; and `advisor` (one opinion or a committee, proposed first and waiting for the user's yes), `shape` (the interview for brainstorming, discussing or stress-testing an idea, plan or design), `tidy`, `handoff` (also loaded by `delegate` or on session wrap-up) and `brief-review` (the tech reading of a brief, PRD, spec or vibebiz package), which the agent may also load. **Skills agents use on their own**: the rest, loaded when the task matches. The grouping is documentation only; no skill's invocation changes. When the installed folder differs from the map, trust the folder: list the skill folders beside this one and the plugin root's `agents/*.md` with each file's one-line description, and fall back to the map when neither can be listed. State a count only after counting it in the folder; when the folder cannot be listed, say the list comes from the map and give no totals.

The current agent set is `reviewer` and `security-reviewer`; the course check against a goal is `/advisor goal`. When explaining automation, distinguish fixed session-start state from observed live-host behavior, optional on-demand quota from a background timer, and verification receipts from the coordinator’s acceptance decision.

The map lists every distinct script with its full-plugin path, including skill-only helpers. The map describes files shipped, not host capabilities: Claude Code user-only flags do not prove invocation-policy parity on Codex or Antigravity. Review agents forbid project edits by instruction; an authorized post uses a private draft.

## Skill pages

One short page per skill: what it does, when to use it, the command on each host and a few tips. Read the skill's own `SKILL.md` before answering in detail; the page is a summary and the skill file wins where they differ.

- [`advisor`](skills/advisor.md)
- [`afk`](skills/afk.md)
- [`brief-review`](skills/brief-review.md)
- [`verify`](skills/verify.md)
- [`coding-router`](skills/coding-router.md)
- [`commit-messages`](skills/commit-messages.md)
- [`delegate`](skills/delegate.md)
- [`handoff`](skills/handoff.md)
- [`help`](skills/help.md)
- [`open-source-review`](skills/open-source-review.md)
- [`plugin-packaging`](skills/plugin-packaging.md)
- [`review-gate`](skills/review-gate.md)
- [`security-review-gate`](skills/security-review-gate.md)
- [`setup`](skills/setup.md)
- [`shape`](skills/shape.md)
- [`status`](skills/status.md)
- [`tidy`](skills/tidy.md)
- [`ui-review-gate`](skills/ui-review-gate.md)
- [`update`](skills/update.md)
- [`versioning`](skills/versioning.md)
