# Dispatch mechanics


`ledger.py start` enforces `--budget` from 1 to 240 minutes.
## Quota fallback

Classify the stopped run using the routed family's contract under [agents.md](agents.md) before applying this fallback (advisory, agent judgment).

When a run exhausts quota, close it with `ledger.py finish --outcome quota` and rerun the route for the same row and level. Use the next eligible candidate the router prints. The router asks for quota live and its reply decides; the recorded failure excludes nothing. Moving to a weaker agent at the same tier, split the task smaller. A line marked `needs-yes` moves up a tier and spends more quota: ask first (a review row's next candidate, and any row's under an away lease, needs no yes). Moving down a tier is allowed only for easy and medium work; for hard work, wait for the reset or ask. When every reachable agent is out, report the earliest reset time and wait. Record the fallback as [ledger.md](ledger.md) says.

## Host-refused launches

If the host refuses a launch, record the block and cause per [ledger.md](ledger.md), then rerun the same row and level. Use the next eligible candidate under the same tier rules; do not retry the refused command in another form.

## Parallel dispatch

Read [parallel-dispatch.md](parallel-dispatch.md) for family pools, shared quota and advisory total/per-family slots before assigning runs (advisory, agent judgment). Several independent runs may use the same family.

- Size each run small: one task or a tight pair, budget up to 90 minutes.
- **Sub-branches.** Each parallel task runs in its own worktree on a sub-branch cut from the tip of its unit's integration branch (`commit-messages` "Branches"), one writer per checkout. Name both branches in the `handoff` brief. Record the handoff with `ledger.py start --kind implement --branch <name> --checkout <path>` using the future worktree path. A path inside the repository can be recorded before its parent exists. The verification receipt must be from the recorded path, repository and branch. Create the worktree in a separate call, then dispatch.
- **Local integration.** When a task passes its own tests and `verify`, merge its sub-branch into the integration branch locally, one at a time, rerunning the targeted tests after each merge. No pull request and no review per task; the ledger still binds each task's commits to the family that wrote them (`ledger.py finish --head`).
- **One writing family per branch.** Route every task of one integration branch to one model family, so another family can review the pull request independently; a branch two families wrote needs a third family or a higher model to review it (the Who reviews section of `review`’s `references/code.md`). Choosing the family is advisory (agent judgment); `review_route.py` and `merge_check.py` compute the author families from the ledger's bindings and refuse an unbound head.
- **Who integrates and binds.** The draft seed and every local integration merge, conflict resolutions included, are made by the writing family: by the coordinator when it is of that family, else by a run of that family. Bind each integration head to that family with `ledger.py bind-head --agent <agent> --model <full model id>`, so a merge commit never adds another author family.
- **Few base merges.** The writing family merges the base into the integration branch once, right before the pull request is marked ready, and again only when a merge conflict or a failing check needs it (the base-merge route in `route.md`). A base merge that the review carry walk accepts counts toward no author family and needs no binding; any other, such as one resolving a conflict outside `CHANGELOG.md`, is made and bound like an integration merge.

These five are advisory (agent judgment) except where a script is named. Naming, syncing and cleanup of these branches follow `commit-messages` "Branches".

## Heavy-job lock

Run every local test and heavy command through the wrapper. It checks load and memory and admits either up to two heavy jobs from different repositories or up to the effective `Light slots` limit for light commands. The second heavy job has extra memory and runtime checks, and light commands can start beside one heavy job of another repository under the same checks. A review or delegated run by itself does not block tests. Hosted CI uses its own commands.

The form:

```bash
python3 -I <this skill folder>/scripts/heavy_run.py run --label "<what it is>" -- <heavy command...>
```

The command gets only the allowlisted environment of `run_env.py`. A variable the test suite needs to turn a step on, such as `CI_E2E=1`, must be named with `heavy_run.py run --pass-env CI_E2E` (repeat the option per name; a named variable is forwarded as it is, so name only what the step needs and never a secret), or the step is skipped silently.

For waits, admission, limits, exits or status, read [Heavy-job admission and status](heavy-job-lock.md). The unit-test form and its limits are in [heavy-jobs.md](heavy-jobs.md).

## Handover after an interrupted run

When a run times out, fails or stops with uncommitted work, before any other agent gets write access to that checkout:

1. Confirm the process has stopped (`ps`, the run's exit status).
2. Capture its state in the briefs folder: `git status`, the diff saved as a patch, the last lines of its log.
3. Keep the work: commit it on the run's behalf as work in progress, or name the files in the next brief.
4. Write the next brief's "Current state" and "What was tried" from that capture.

## Where files go

Sort every file that delegation produces by who will read it:

- **Shared**: documentation, design notes and briefs with lasting value for the project's community or as future usage docs. Put them in the project's normal documentation folders (`docs/`, `specs/` or whatever the project uses) and commit them under the project's rules for public content.
- **Local**: logs, working notes, handoff briefs, captured state from interrupted runs; anything that only serves development on this machine. Put them in the hidden folder `.finolabs/` at the main checkout's root (`git rev-parse --path-format=absolute --git-common-dir`, then its parent): `briefs/` for briefs and notes, `logs/` for logs and final outputs. Keep it out of git with a local `.finolabs/` line in `.git/info/exclude`; the shared `.gitignore` changes only with the user's approval. The host config may name another durable local folder. Temporary directories and session scratchpads are wiped on restart, so never keep briefs there.

When unsure, treat a file as local; promoting it to shared later is a deliberate edit and commit.
