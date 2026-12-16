# Coordinator sessions

The spec's starting session coordinates spec and plan. Use `delegate` for agents, briefs, budgets and acceptance.

## When to coordinate

Coordinate a feature across sessions at three or more user stories or ten or more tasks. One session coordinates smaller features and still applies "Keep or hand off" to each implementation task under `auto` (advisory, agent judgment).

## Runners first, a session per unit

A **unit** is the work that lands as one branch and one pull request (`commit-messages` "Branches"). Tasks run as background runners by default (headless `claude -p`, `codex exec`, `agy -p` through `delegate`), to save coordinator context. A child session opens only for work the size of a whole unit, such as one spec or one release pillar, and that session runs its own tasks as runners too. The other reasons to open a session are in `route.md` "Keep or hand off"; say which in one line (advisory, agent judgment).

## Ownership

- **The coordinator owns** specification, task order, routing, the story gate, acceptance records and the unit's pull request. It writes `spec.md`, records accepted decisions and commits the artifacts it changes. Delegates write the plan, task list, research, implementation and tests.
- **The task run marks `tasks.md`.** Run `speckit-implement` only for the assigned IDs and tick those IDs in the last commit. The coordinator's merge accepts the task; refused work goes back as rework (advisory, agent judgment).
- **One run per task or tight group.** Tasks of the current phase and story that edit the same files or must land in one commit go to one run together; grouping never crosses a story boundary.
- **Runs own tasks.** A task is owned by a runner the coordinator dispatched, or by a unit session that dispatches it as a runner in turn. An in-session subagent never stands in as its owner; the owner verifies and commits its work.

## Starting sessions

The app starts sessions only on a turn the user's own message began, never on one an automated event or another session began.

1. On each user turn, start the sessions the next stretch of work needs.
2. Before an unattended stretch, also start the sessions that follow as **standby**: the brief says to reply "Standing by" and wait. Prepare the next unit's session and one fix session, no further; the user sets the length of the stretch each time.
3. On a later automated turn, release a standby session with a message giving its base commit and any change to its brief.
4. Before marking the unit's pull request ready, keep or pre-start a standby fix session, so review findings that arrive on an automated turn have an owner.
5. With no fitting standby session, propose the session as a card and wait for the user.

## Checkouts and writers

- **One writer per checkout.** The integration branch's checkout has one writer at a time, the writing family that integrates; each parallel task writes in its own worktree on a sub-branch ([dispatch.md](dispatch.md) "Parallel dispatch"). Every brief names its checkout by absolute path and branch; the branches follow `commit-messages` "Branches". The coordinator edits nothing in a checkout while a run writes there.
- **Read-only work** (reviews, measurements, lookups) runs beside an implementing session only in a separate worktree at a fixed commit, so its results belong to one revision. The coordinator creates that worktree, puts its path and commit SHA in the brief, and passes its path as `ledger.py start --checkout` so the ledger records that worktree instance.
- **Task runs commit their own work**: atomic commits per task or group. The report gives base and new commit SHAs, test output, uncommitted files and open points. A desktop session opened to coordinate work follows the host role in `auto` and dispatches tasks. Where a desktop or local task session authored commits, it binds the head to its family after its last commit and each later push with `ledger.py bind-head --agent <agent> --model <full model id>` in its checkout. The coordinator writes no implementation record for it (see [ledger.md](ledger.md) "Bind a head", advisory, agent judgment). The script records only what it is told.
- **Handover between writers** follows the handover steps in `delegate` before another session gets write access.

## Briefs and acceptance

- Self-contained `handoff` brief: task IDs, checkout, files, acceptance, test-first per `tasks.md`, `AGENTS.md` constraints, time budget and report.
- The coordinator reads the diff, test output, report and receipt at the task head (`verify`). Acceptance takes effect when the coordinator merges the task's commits.

## Story gate

In the unit draft PR, finish each story's `verify` and fresh targeted tests before the next. No per-story posted or internal reviews (advisory, agent judgment). Mark the pull request ready only when every task of the unit has landed on the integration branch (advisory, agent judgment); the reviews `review-gate` "Pull requests" requires run then, once, never on a draft (enforcer: `review_route.py` routes no review for a draft pull request). Review in separate runs. Fix in new commits on the same branch. Follow `review-gate` for dispositions, regressions and re-review.

## Titles and archiving

- Titles follow `<emoji> <project> <scope>: <activity>` (`tidy` "Titles"): `🤝 Demo 003 search: coordinate US4` for the coordinator, with task or review scope for those sessions. The coordinator names each session it starts and renames itself and those sessions as phase, story or task state changes. Rename no others.
- Follow `tidy` "Cleanup" for delegated sessions and worktrees. Its title reference has the host steps for archiving (advisory, agent judgment).
