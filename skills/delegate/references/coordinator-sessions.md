# Coordinator sessions

The session a spec starts in is its **coordinator**. It works at the level of spec and plan; its tasks run as background runners, and a session opens only for a whole unit. Agent choice, briefs, budgets and acceptance follow `delegate`; this reference adds the session model around them.

## When to coordinate

Coordinate a feature that has three or more user stories, or ten or more tasks in total. A smaller one runs in a single session, because each extra session costs context and quota.

## Runners first, a session per unit

A **unit** is the work that lands as one branch and one pull request (`commit-messages` "Branches"). Tasks run as background runners by default (headless `claude -p`, `codex exec`, `agy -p` through `delegate`), because a runner costs the coordinator no context. A child session opens only for work the size of a whole unit, such as one spec or one release pillar, and that session runs its own tasks as runners too. The other reasons to open a session are in `route.md` "Keep or hand off"; say which in one line (owner decisions, 08/12/2026 and 09/12/2026; enforcer: agent judgment, advisory).

## Ownership

- **The coordinator owns** the Spec Kit artifacts (`spec.md`, `plan.md`, `tasks.md`, research and review records), task order, the story gate, and the unit's pull request. It writes no application code or tests, however small the edit, and commits the artifacts it changes.
- **Only the coordinator edits `tasks.md`**, including the `[X]` marks. A task run runs `speckit-implement` limited to its assigned task IDs and leaves `tasks.md` untouched, even where the skill says to mark tasks done.
- **One run per task or tight group.** Tasks of the current phase and story that edit the same files or must land in one commit go to one run together; grouping never crosses a story boundary.
- **Runs own tasks.** A task is owned by a runner the coordinator dispatched, or by a unit session that dispatches it as a runner in turn. An in-session subagent never stands in as its owner; the owner verifies and commits its work.

## Starting sessions

The app starts sessions only on a turn the user's own message began, never on one an automated event or another session began. So:

1. On each user turn, start the sessions the next stretch of work needs.
2. Before an unattended stretch, also start the sessions that follow as **standby**: the brief says to reply "Standing by" and wait. Prepare the next unit's session and one fix session, no further; the user sets the length of the stretch each time.
3. On a later automated turn, release a standby session with a message giving its base commit and any change to its brief.
4. Before marking the unit's pull request ready, keep or pre-start a standby fix session, so review findings that arrive on an automated turn have an owner.
5. With no fitting standby session, propose the session as a card and wait for the user.

## Checkouts and writers

- **One writer per checkout.** The integration branch's checkout has one writer at a time, the writing family that integrates; each parallel task writes in its own worktree on a sub-branch ([dispatch.md](dispatch.md) "Parallel dispatch"). Every brief names its checkout by absolute path and branch; the branches follow `commit-messages` "Branches". The coordinator edits nothing in a checkout while a run writes there.
- **Read-only work** (reviews, measurements, lookups) runs beside an implementing session only in a separate worktree at a fixed commit, so its results belong to one revision. The coordinator creates that worktree and puts its path and commit SHA in the brief.
- **Task runs commit their own work**: atomic commits per task or group. The report gives base and new commit SHAs, test output, uncommitted files and open points. After its last commit, and again after each later push, a task session binds its head to its family with `ledger.py bind-head --agent <agent> --model <full model id>` in its checkout, so review routing and `merge_check.py --independent` know who wrote the pull request; the coordinator writes no implementation record for it ([ledger.md](ledger.md) "Bind a head"; advisory (agent judgment), the script records only what it is told).
- **Handover between writers** follows the handover steps in `delegate` before another session gets write access.

## Briefs and acceptance

- Each brief is self-contained: task IDs, the checkout, the files, what done looks like, test-first where `tasks.md` says so, the constraints from `AGENTS.md`, a time budget, and what to report (`handoff` has the template).
- The coordinator verifies before marking `[X]`: it reads the diff and the test output itself (`verify`).

## Story gate

Inside the unit's draft pull request, each user story passes only its own `verify` and fresh targeted tests before the next story starts; no review is requested or awaited per story, posted or internal (owner decision, 09/12/2026; advisory, agent judgment). Mark the pull request ready only when every task of the unit has landed on the integration branch (advisory, agent judgment); the reviews `review-gate` "Pull requests" requires run then, once, never on a draft (enforcer: `review_route.py` routes no review for a draft pull request). Fixes are new commits on the same branch. Reviews run in their own runs; `review-gate` covers dispositions, regression tests and re-review.

## Titles and archiving

- Titles follow `<emoji> <project> <scope>: <activity>` (`tidy` "Titles"): `🤝 Demo 003 search: coordinate US4` for the coordinator, `✨ Demo 003 search: T044–T046 rebuild CLI` for a task session, `🔍 Demo 003 search: review PR 12` for a review session. The coordinator names each session it starts and renames itself and those sessions when a phase, story or task changes state. It renames no other session.
- When a task session's work ends in a pull request, its brief tells it to turn on its own pull request monitor's auto-archive once it binds the pull request (`set_monitor` with `auto_archive_on_close: true`, which acts only on the calling session), so the session archives itself when the pull request merges or closes; archive a linked session that is idle and whose pull request merged (advisory, agent judgment: no script can call the app's tools).
- Archive a task session once its tasks are verified and marked `[X]`, and a review session once its findings are disposed. The coordinator never archives itself. Turn off a session's remote access before archiving it (`tidy` "Titles", the host steps in its `references/titles.md`).
