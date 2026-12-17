---
name: coding-router
description: Route code by workflow, depth, gates and proof. Use before edits, when starting, resuming, redirecting or brainstorming code, before a Spec Kit story skips speckit-tasks or when fixes fail on one invariant. In coordinating sessions, use before producing or editing office documents, audio, video or HTML.
---

# Coding router

For comparable non-code risks (live queries, infrastructure, dashboards, reports or forecasts), read [references/non-code-work.md](references/non-code-work.md).
**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged. In a user-opened session, validate and record each task ID at start with `python3 -I <this skill folder>/scripts/record.py task --id <id>`.
## 1. Inspect before acting
- In `auto`, the host builds context, writes specs and ordinary Markdown (including plans and tasks), routes and accepts. Delegate long documents, code, tests, reviews, fixes, audio, video, HTML and office files.
  For a minor office edit, the host gets at most two calls per turn for one existing file or to place one finished file by plain `cp` or `mv`. With no usable agent, seek approval for one task in that turn only. `needs-context`, `brief-costs-more` and `hard-grade` never qualify. Owner command: `/delegate host <task>`. Apply `delegate` "Keep or hand off" per task before writes, branches or worktrees (advisory, agent judgment).
- In `suggest` or `manual`, route several independent tasks with clear tests or any coordinator-opened task (advisory, agent judgment).
- On Claude Code with the probe on, a typed `/delegate` is the owner's quota exception for the install they allow that turn.
- Name the unit (spec phase or workflow equivalent) before branching or opening a PR. Join its open integration branch or create one branch and draft PR for it (`commit-messages` "Branches", advisory).

Read goal, criteria, scoped instructions (`AGENTS.md`, `CLAUDE.md`, constitution), ownership, diff, accepted artifacts and decisions, failures, findings and proof. Flag conflicts without favoring recency. Pause dependent work when a source is missing. [Tool choice](references/tool-choice.md) covers reads, large output and shell. Brief receipt (no behavior proof): source, task, path, depth, gaps, evidence limits.
Once the task is clear, name or rename the session in the title format the session-start rules give (`tidy` "Titles" if absent). Rename when the phase changes (advisory, agent judgment).

## 2. Pick the workflow path

Read [references/proportion.md](references/proportion.md) before choosing a workflow or planning a spike or view change. Choose before loading any generic process skill, even if requested by another skill. Check actual repo and session skill files, then read the first matching adapter:

| First match | Adapter |
| --- | --- |
| The repository uses Spec Kit | [speckit.md](references/workflows/speckit.md) |
| The repository's or the user's scoped instructions adopt a workflow pack, or the pack is installed for this repository: mattpocock/skills | [mattpocock.md](references/workflows/mattpocock.md) |
| The same, for obra/superpowers | [superpowers.md](references/workflows/superpowers.md) |
| Nothing above | [none.md](references/workflows/none.md) |
A user-only pack without an adoption rule supplies tools on the none.md path. If two packs qualify, ask one deciding question. Adapters pick a skill per step and preserve depth, gates and proof. Add adapters with detect, steps, what yields and gaps in `references/workflows/<name>.md` and a row here.
Review-only requests use `review-gate`, plus `security-review-gate` when its triggers hit and `ui-review-gate` when it touches user-facing UI, on every path.
Name the path, phase, depth and next activity from the evidence and adapter. Ask one deciding question if needed (advisory, agent judgment).

## 3. Choose the depth
- **MIN**: a bounded, reversible seam with known consumers and no unexplained failure, blocking finding, or contract, security, privacy, permission, runtime, dependency or migration risk. One serial pass, delegated in `auto`. No implementation children, optional specs, plans, interviews or broad reruns. Keep required acceptance, checks and specialist gates. Text edits with no runtime impact need applicable checks but no new reviewer per edit. Assess risk for text edits to instructions, executable configuration, auth or data.
- **NORMAL**: understood behavior and integration.
- **DEEP**: consequential uncertainty, unknown consumers, sensitive boundaries, irreversible effects, combined calculations with compounding errors, predictions or forecasts, or ambiguous user input.
Depth sets effort and optional ceremony within the path regardless of workflow skill triggers. In Spec Kit, only its depth gate permits bypasses. Upgrade before dependent work. Downgrade only future ceremony when evidence allows, never acceptance, gates, findings or failure counters. File count alone does not set depth.
Record depth and trigger with `python3 -I <this skill's folder>/scripts/record.py router --depth <MIN|NORMAL|DEEP> --trigger <trigger>`. `record.py` prints the receipt and, in `auto`, points to `delegate` "Keep or hand off" before code reads (advisory). With metrics on, the hook records it. Triggers: `none`, `contract`, `security`, `privacy`, `permission`, `migration`, `dependency`, `uncertainty`, `consumers`, `irreversible`, `calculation`, `prediction`, `input`.
At PR open, put the same depth and trigger in one `fnl-router` marker line in the body. Update before merge if depth changes. See [references/pr-marker.md](references/pr-marker.md) for format and `add=` suffix (enforcer: `merge_check.py`).

## 4. Work, then gate
On every path:
- A spec or plan asks the user the decisions the user can settle. Date settled answers and leave only what the user cannot settle yet open, as [references/decisions.md](references/decisions.md) says. Enforcer: agent judgment, advisory.
- A behavior change starts from a genuine red: a test or reproducer that fails for the reason the change addresses. The change is the smallest that turns it green (see "Proportion").
- Invoke `verify` before you report work as done, fixed or passing, and before you accept a delegated run. Check evidence and the delegate's receipt per criterion (advisory, agent judgment; receipt enforced by `ledger.py finish`).
- Every pull request needs a posted review of each kind its content needs before merge (`review-gate` "Pull requests" rule 7: code and security for code, docs alone for docs-only, UI beside them); `security-review-gate` runs in full when its triggers hit. While a release branch is open, read [version-flow.md](references/version-flow.md) first: it orders reviews, tests and merges (advisory).
- A change that touches user-facing UI (components, pages, templates, styles, design tokens, interface copy, app screens, slides, artifacts or data visualizations) also runs `ui-review-gate` beside the other reviews it needs, never instead of them. Review the images and source. `merge_check.py` requires UI review for UI files. Use `add=ui` for other UI (agent judgment).
- Budget the host and delegates before dispatch. Whole task handoffs are delegations. Otherwise allow up to two light children, one nesting level and one heavy job at a time per task, subject to stricter caps. Run independent tasks up to the `delegate` limit (default 3).
- Branches and commits follow `commit-messages`: the main checkout stays on the default branch, one worktree per branch (advisory). Versions, tags and changelogs follow `versioning`; handovers and titles, `tidy`.
- Before calling a story, spec or release done, ask `/advisor goal` for completeness: each planned item has proof, is unmet or is deferred by the user (advisory).

## Proportion

Read the release scale before planning. Bound the brief and plan to that scale and the acceptance criteria. Trace each hunk to a criterion, remove it or justify it.
- Avoid single-use abstractions, unsolicited flags, impossible-case checks, unused shims, extra layers, unneeded retries or fallbacks, excess prose and premature optimization, hardening or load tests. Three similar lines beat a premature abstraction.
- Follow [references/proportion.md](references/proportion.md) for spikes, view mapping, effects and test scope, and run `verify` at checkpoints.
- The [coordinator action matrix](references/coordinator-actions.md) guides action, proposals, handoffs and stops within routing and authority (advisory, agent judgment).

## Over signals

Stop adding work on any signal (advisory, agent judgment):
- **Thinking**: repeated planning, exploring or asking without new evidence or decisions. Plan steps without a criterion or proof need.
- **Engineering**: hunks, hardening or docs that trace to no criterion; a review round spent fixing `### Deferrable` findings no one authorized; a follow-up proposed for a risk that was there before the change or is only theoretical; a task session that starts another session the router did not direct. A large diff alone is not.
- **Testing**: redundant proof: tests above the level `verify` chose, a second test of the same boundary, or a rerun with no new question. Cases that prove different boundaries, and the final scoped run, are not.
Give one short `/advisor goal` run the goal, criteria, diff stat against base, core files and plan or follow-ups. Ask for `continue` with the criterion, `narrow` with what to drop or defer, or `stop` with what waits for a failure. The advisor cannot widen scope. The user or afk "Decide" chooses for general over signals. For automatic release advisories, follow [version-flow.md](references/version-flow.md). `review_route.py` prompts at a review stop or round cap (advisory).

## Checkpoint: stop repeated local fixes

After two failed corrections of the same invariant, stop before a third. Also stop when the next fix reaches a third layer; when each fix's targeted test is green while the end-to-end gate stays red; when the proposed fix adds another flag, retry, debounce, timeout or state copy; or when no shared authority, revision or epoch can prove the invariant. Then run the read-only architecture checkpoint in [references/checkpoint.md](references/checkpoint.md).
