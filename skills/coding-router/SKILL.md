---
name: coding-router
description: Route coding by workflow, depth, gates and proof before edits. Use when starting, resuming or redirecting features, fixes or refactors, for code brainstorming, Spec Kit tasks or repeated invariant failures. In coordinating sessions, use before producing or editing office documents, audio, video or HTML for the user.
---

# Coding router

Start coding work here. For comparable non-code risks (live queries, infrastructure, dashboards, reports, forecasts), read [references/non-code-work.md](references/non-code-work.md).
**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged. When starting a task in a session the user opened by hand, run `python3 -I <this skill folder>/scripts/record.py task --id <id>` to validate and record its ID.

## 1. Inspect before acting

- Under Delegation mode `auto`, the host builds context, interviews, writes the spec, briefs, routes and accepts on receipts. Delegate planning, task lists, implementation, writing and running tests, reviews, fixes, audio, video and HTML. Delegate office documents first, except a minor edit to one existing file in at most two calls. Ask for an exception only when the decision matrix leaves no usable agent. A yes covers one task in that turn only. `needs-context`, `brief-costs-more` and `hard-grade` are no reasons to keep work or to ask. The owner can type `/delegate host <task>` in Claude Code. Follow `delegate` "Keep or hand off" for the procedure (advisory on every host).
- In `suggest` or `manual`, route several independent tasks with clear tests or any coordinator-opened task (advisory).
- Before branching or opening a pull request, identify the unit (spec phase or workflow equivalent). Join its open integration branch or create one integration branch and open one draft pull request for the unit. Follow `commit-messages` "Branches" (advisory).

Read goal, criteria, scoped instructions (`AGENTS.md`, `CLAUDE.md`, constitution), ownership, diff, accepted artifacts and decisions, failures, findings and proof. Flag conflicts without preferring recency. Missing sources pause dependent work only. See [Tool choice](references/tool-choice.md) for reads, large output and shell.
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
Use the evidence and adapter to name the path, phase, depth and next activity. If needed, ask one deciding question (advisory, agent judgment).

## 3. Choose the depth
- **MIN**: a bounded, reversible seam with known consumers and no unexplained failure, blocking finding, or contract, security, privacy, permission, runtime, dependency or migration risk. Use one pass, delegated in `auto`. Skip optional specs, plans, interviews and broad reruns. Required gates apply. Run applicable text checks and assess risks for instruction, executable configuration, auth and data edits.
- **NORMAL**: understood behavior and integration.
- **DEEP**: consequential uncertainty, unknown consumers, sensitive boundaries or irreversible effects. Also: logic that combines several calculations whose errors compound, a prediction or forecast, and user input that is itself ambiguous.
Depth sets effort inside the chosen path and decides its optional ceremony, whatever a workflow skill's own trigger says; in a Spec Kit repository it bypasses nothing except through the Spec Kit depth gate. Upgrade before dependent work. Downgrade only future ceremony when evidence allows, never acceptance, gates, findings or failure counters. File count alone does not set depth.
Record the receipt with `python3 -I <this skill's folder>/scripts/record.py router --depth <MIN|NORMAL|DEEP> --trigger <trigger>`. `record.py` prints the receipt and, in `auto`, points to `delegate` "Keep or hand off" before code reads (advisory). With metrics on, the hook records it. The trigger is what set the depth: `none`, `contract`, `security`, `privacy`, `permission`, `migration`, `dependency`, `uncertainty`, `consumers`, `irreversible`, `calculation`, `prediction`, `input`.
A pull request body carries the same depth and trigger in one `fnl-router` marker line, written when you open it and updated before merge if the depth changed: [references/pr-marker.md](references/pr-marker.md) gives the format and the `add=` suffix (enforcer: `merge_check.py`).

## 4. Work, then gate
On every path:
- A spec or plan asks the user the decisions the user can settle. Date settled answers and leave only what the user cannot settle yet open, as [references/decisions.md](references/decisions.md) says. Enforcer: agent judgment, advisory.
- A behavior change starts from a genuine red: a test or reproducer that fails for the reason the change addresses. The change is the smallest that turns it green (see "Proportion").
- Invoke `verify` before you report work as done, fixed or passing, and before you accept a delegated run. Check each criterion against its evidence and the delegate's receipt (`ledger.py finish` checks the receipt).
- Every pull request needs a posted review of each kind its content needs before merge (`review-gate` "Pull requests" rule 7: code and security for code, docs alone for docs-only, UI beside them); `security-review-gate` runs in full when its triggers hit. While a release branch is open, read [version-flow.md](references/version-flow.md) first: it orders reviews, tests and merges (advisory).
- A change that touches user-facing UI (components, pages, templates, styles, design tokens, interface copy, app screens, slides, artifacts or data visualizations) also runs `ui-review-gate` beside the other reviews it needs, never instead of them. Review the images and source. `merge_check.py` requires UI review for UI files. Use `add=ui` for other UI (agent judgment).
- Budget the host and delegates before dispatch. For helper calls within a task, allow two light children, one nesting level and one heavy job at a time, subject to stricter caps. Run independent tasks up to the `delegate` limit (default 3).
- Branches and commits follow `commit-messages`: the main checkout stays on the default branch, one worktree per branch (advisory). Versions, tags and changelogs follow `versioning`; handovers and titles, `tidy`.
- Before calling a story, spec or release done, ask `/advisor goal` for completeness: each planned item has proof, is unmet or is deferred by the user (advisory).

## Proportion

Bound the brief and plan to the acceptance criteria and product stage. Trace each hunk to a criterion, remove it or justify it.
- Avoid single-use abstractions, unsolicited flags, impossible-case checks, unused shims, extra layers, unneeded retries or fallbacks, excess prose and premature optimization, hardening or load tests. Three similar lines beat a premature abstraction.
- Follow [references/proportion.md](references/proportion.md) for spikes, view mapping, effects and test scope, and run `verify` at checkpoints.
- The [coordinator action matrix](references/coordinator-actions.md) guides action, proposals, handoffs and stops within routing and authority (advisory, agent judgment).

## Over signals

Stop adding work on any signal (advisory, agent judgment):
- **Thinking**: repeated planning, exploring or asking without new evidence or decisions. Plan steps without a criterion or proof need.
- **Engineering**: hunks, hardening or docs that trace to no criterion; a review round spent fixing `### Deferrable` findings no one authorized; a follow-up proposed for a risk that was there before the change or is only theoretical; a task session that starts another session the router did not direct. A large diff alone is not.
- **Testing**: redundant proof: tests above the level `verify` chose, a second test of the same boundary, or a rerun with no new question. Cases that prove different boundaries, and the final scoped run, are not.
Give one short `/advisor goal` run the goal, criteria, diff stat against base, core files and plan or follow-ups. Ask for `continue` with the criterion, `narrow` with what to drop or defer, or `stop` with what waits for a failure. The user or afk "Decide" chooses. The advisor cannot widen scope. `review_route.py` prompts at a review stop or round cap (advisory).

## Checkpoint: stop repeated local fixes

After two failed corrections of the same invariant, stop before a third. Also stop when the next fix reaches a third layer; when each fix's targeted test is green while the end-to-end gate stays red; when the proposed fix adds another flag, retry, debounce, timeout or state copy; or when no shared authority, revision or epoch can prove the invariant. Then run the read-only architecture checkpoint in [references/checkpoint.md](references/checkpoint.md).
