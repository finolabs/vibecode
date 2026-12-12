# Coordinator sessions

The spec's starting session coordinates spec and plan. Use `delegate` for agents, briefs, budgets and acceptance.

## When to coordinate

Coordinate a feature that has three or more user stories, or ten or more tasks in total. A smaller one runs in a single session, to save context and quota.

## Runners first, a session per unit

A **unit** is the work that lands as one branch and one pull request (`commit-messages` "Branches"). Tasks run as background runners by default (headless `claude -p`, `codex exec`, `agy -p` through `delegate`), to save coordinator context. A child session opens only for work the size of a whole unit, such as one spec or one release pillar, and that session runs its own tasks as runners too. The other reasons to open a session are in `route.md` "Keep or hand off"; say which in one line (advisory, agent judgment).

## Ownership

- **The coordinator owns** the Spec Kit artifacts (`spec.md`, `plan.md`, `tasks.md`, research and review records), task order, the story gate, and the unit's pull request. It writes no application code or tests, however small the edit, and commits the artifacts it changes.
- **Only the coordinator edits `tasks.md`**, including the `[X]` marks. A task run runs `speckit-implement` limited to its assigned task IDs and leaves `tasks.md` untouched, even where the skill says to mark tasks done.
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
- **Read-only work** (reviews, measurements, lookups) runs beside an implementing session only in a separate worktree at a fixed commit, so its results belong to one revision. The coordinator creates that worktree and puts its path and commit SHA in the brief.
- **Task runs commit their own work**: atomic commits per task or group. The report gives base and new commit SHAs, test output, uncommitted files and open points. After its last commit, and again after each later push, a task session binds its head to its family with `ledger.py bind-head --agent <agent> --model <full model id>` in its checkout, so review routing and `merge_check.py --independent` know who wrote the pull request; the coordinator writes no implementation record for it ([ledger.md](ledger.md) "Bind a head"; advisory (agent judgment), the script records only what it is told).
- **Handover between writers** follows the handover steps in `delegate` before another session gets write access.

## Briefs and acceptance

- Self-contained `handoff` brief: task IDs, checkout, files, acceptance, test-first per `tasks.md`, `AGENTS.md` constraints, time budget and report.
- The coordinator verifies before marking `[X]`: it reads the diff and the test output itself (`verify`).

## Story gate

In the unit draft PR, finish each story's `verify` and fresh targeted tests before the next. No per-story posted or internal reviews (advisory, agent judgment). Mark the pull request ready only when every task of the unit has landed on the integration branch (advisory, agent judgment); the reviews `review-gate` "Pull requests" requires run then, once, never on a draft (enforcer: `review_route.py` routes no review for a draft pull request). Review in separate runs. Fix in new commits on the same branch. Follow `review-gate` for dispositions, regressions and re-review.

## Titles and archiving

- Titles follow `<emoji> <project> <scope>: <activity>` (`tidy` "Titles"): `🤝 Demo 003 search: coordinate US4` for the coordinator, with task or review scope for those sessions. The coordinator names each session it starts and renames itself and those sessions as phase, story or task state changes. Rename no others.
- When a task session's work ends in a pull request, its brief tells it to turn on its own pull request monitor's auto-archive once it binds the pull request (`set_monitor` with `auto_archive_on_close: true`, which acts only on the calling session), so the session archives itself when the pull request merges or closes; archive a linked session that is idle and whose pull request merged (advisory, agent judgment: no script can call the app's tools).
- Archive a task session once its tasks are verified and marked `[X]`, and a review session once its findings are disposed. The coordinator never archives itself. Turn off a session's remote access before archiving it (`tidy` "Titles", the host steps in its `references/titles.md`).
