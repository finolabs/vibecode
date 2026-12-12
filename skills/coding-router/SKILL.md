---
name: coding-router
description: Route coding work by depth (MIN, NORMAL, DEEP), gates, proof and workflow (Spec Kit, another pack, none) before substantive edits. Use when starting, resuming or redirecting a feature, fix or refactor, brainstorming code before building, before a Spec Kit story skips speckit-tasks, or when fixes fail on one invariant.
---

# Coding router

Start coding work here. For comparable non-code risks (live queries, infrastructure, dashboards, reports, forecasts), read [references/non-code-work.md](references/non-code-work.md).
**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.
**Advisory (agent judgment):** When the coordinator starts work on a task in a session the user started by hand, run `python3 -I <this skill folder>/scripts/record.py task --id <id>`; the script validates the task id.

## 1. Inspect before acting

Read goal, criteria, scoped instructions (`AGENTS.md`, `CLAUDE.md`, constitution), ownership, diff, accepted artifacts and decisions, failures, findings and proof. Expose conflicts without preferring recency. Missing sources pause dependent work only.
Keep a short receipt: source, task, workflow path, depth, gaps, evidence limits. Receipts prove no behavior.
Once the task is known, name or rename the session in the title format the session-start rules give (`tidy` "Titles" if absent), and again when the phase changes (advisory, agent judgment).

## 2. Pick the workflow path

Read [references/proportion.md](references/proportion.md) before choosing a workflow or planning a spike or view change. Choose before loading any generic process skill, even when another skill calls for one. Check actual skill files in the repo and session, then read the first matching adapter:

| First match | Adapter |
| --- | --- |
| The repository uses Spec Kit | [speckit.md](references/workflows/speckit.md) |
| The repository's or the user's scoped instructions adopt a workflow pack, or the pack is installed for this repository: mattpocock/skills | [mattpocock.md](references/workflows/mattpocock.md) |
| The same, for obra/superpowers | [superpowers.md](references/workflows/superpowers.md) |
| Nothing above | [none.md](references/workflows/none.md) |
A user-only pack without an adoption rule supplies tools on the none.md path. If two packs qualify, ask one question to choose. Adapters choose a skill per step and preserve depth, gates and proof. To add one, include detect, steps, what yields and gaps in `references/workflows/<name>.md`, plus a row here.
Review-only requests use `review-gate`, plus `security-review-gate` when its triggers hit and `ui-review-gate` when it touches user-facing UI, on every path.
Choose depth and activity by evidence and adapter. If needed, ask one deciding question (advisory, agent judgment).
Name the workflow path, phase and next activity from evidence.

## 3. Choose the depth
- **MIN**: a bounded, reversible seam with known consumers and no unexplained failure, blocking finding, or contract, security, privacy, permission, runtime, dependency or migration risk. Work serially: no optional new spec, plan or interview, no implementation children, no broad reruns. Required acceptance, checks and specialist gates still apply. A no-runtime-impact text edit needs its applicable checks, not a new reviewer per edit; text that changes instructions, executable configuration, auth or data is not automatically harmless.
- **NORMAL**: understood behavior and integration.
- **DEEP**: consequential uncertainty, unknown consumers, sensitive boundaries or irreversible effects. Also: logic that combines several calculations whose errors compound, a prediction or forecast, and user input that is itself ambiguous.
Depth sets effort inside the chosen path and decides its optional ceremony, whatever a workflow skill's own trigger says; in a Spec Kit repository it bypasses nothing except through the Spec Kit depth gate. Upgrade before dependent work. Downgrade only future ceremony when evidence allows, never acceptance, gates, findings or failure counters. File count alone does not set depth.
Record the receipt with `python3 -I <this skill's folder>/scripts/record.py router --depth <MIN|NORMAL|DEEP> --trigger <trigger>`. `record.py` prints the receipt and, in `auto`, points to `delegate` "Keep or hand off" before code reads (advisory). With metrics on, the hook records it. The trigger is what set the depth: `none`, `contract`, `security`, `privacy`, `permission`, `migration`, `dependency`, `uncertainty`, `consumers`, `irreversible`, `calculation`, `prediction`, `input`.
A pull request body carries the same depth and trigger in one `fnl-router` marker line, written when you open it and updated before merge if the depth changed: [references/pr-marker.md](references/pr-marker.md) gives the format and the `add=` suffix (enforcer: `merge_check.py`).

## 4. Work, then gate on every path

- A spec or plan asks the user the decisions the user can settle. Date settled answers and leave only what the user cannot settle yet open, as [references/decisions.md](references/decisions.md) says. Enforcer: agent judgment, advisory.
- A behavior change starts from a genuine red: a test or reproducer that fails for the reason the change addresses. The change is the smallest that turns it green (see "Proportion").
- Invoke `verify` before you report work as done, fixed or passing, and before you accept a delegated run: run per criterion; it needs its receipt (enforcer: `ledger.py finish`). Advisory.
- Every pull request needs a posted review of each kind its content needs before merge (`review-gate` "Pull requests" rule 7: code and security for code, docs alone for docs-only, UI beside them); `security-review-gate` runs in full when its triggers hit.
- A change that touches user-facing UI (components, pages, templates, styles, design tokens, interface copy, app screens, slides, artifacts or data visualizations) also runs `ui-review-gate` beside the other reviews it needs, never instead of them. The UI reviewer opens images of the result and checks the source. `merge_check.py` requires it for UI files; other UI is agent judgment (`add=ui`).
- Use `delegate` "Keep or hand off" before first write for two or more independent tasks with clear acceptance tests, including kept tasks, and for each task in a coordinator-opened session, including single or messaged tasks. Budget root and children before spawning. MIN has no implementation children (whole task handoffs are delegations); otherwise at most two light children, one nesting level and one heavy job at a time, subject to stricter caps.
  Independent tasks run in parallel up to the repository's limit in `delegate` (default 3), each under these per-task caps.
- Commits follow `commit-messages`, and so does every branch: creating, syncing, merging and deleting it (`commit-messages` "Branches"). The main checkout stays on the default branch; each branch gets its own worktree (advisory). Versions, tags and changelogs follow `versioning`; long sessions, handovers and titles follow `tidy`.
- Before calling a story, spec or release done, ask `/advisor goal` for completeness: each planned item has proof, is unmet or is deferred by the user (advisory).

## Proportion

Bound the brief and plan to the acceptance criteria and product stage. Trace each hunk to a criterion, remove it or justify it.
- **Over-engineering** looks like: single-use abstractions, unrequested options or flags, impossible-case checks, unused compatibility shims, extra layers, retries or fallbacks before failures, prose longer than code, and premature optimization, hardening or load tests. Three similar lines beat a premature abstraction.
- Follow [references/proportion.md](references/proportion.md) for spikes, view mapping, effects and test scope, and run `verify` at checkpoints.
- The [coordinator action matrix](references/coordinator-actions.md) guides action, proposals, handoffs and stops within routing and authority (advisory, agent judgment).

## Over signals

Stop adding work on any of these signals (advisory, agent judgment):
- **Thinking**: repeated planning, exploring or asking without new evidence or decisions. Extra plan steps without a criterion or proof need.
- **Engineering**: hunks, hardening or docs that trace to no criterion; a review round spent fixing `### Deferrable` findings no one authorized; a follow-up proposed for a risk that was there before the change or is only theoretical; a task session that starts another session the router did not direct. A large diff is not a signal by itself.
- **Testing**: redundant proof: tests above the level `verify` chose, a second test of the same boundary, or a rerun with no new question. Several cases that prove different boundaries, and the final scoped run, are not signals.
Ask `/advisor goal` whether the next step serves a criterion, with the goal, criteria, diff summary (`git diff --stat` against base and the core files) and plan or follow-ups. Standard routing, one short run: `continue` (criterion), `narrow` (name hunks, tests or follow-ups to drop or defer) or `stop` (goal met, record what waits for failure). User or lease afk "Decide" chooses; advisor alone cannot widen scope. `review_route.py` prints one advisory prompt at a review stop or round cap. Agent judgment runs the check.

## Checkpoint: stop repeated local fixes

After two failed corrections of the same invariant, stop before a third. Also stop when the next fix reaches a third layer; when each fix's targeted test is green while the end-to-end gate stays red; when the proposed fix adds another flag, retry, debounce, timeout or state copy; or when no shared authority, revision or epoch can prove the invariant. Then run the read-only architecture checkpoint in [references/checkpoint.md](references/checkpoint.md).
