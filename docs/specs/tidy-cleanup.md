# Delegated cleanup and handover ownership

Status: implemented

For 0.4.0 (owner decisions 12/12/2026). Live session archiving and trigger evals are coordinator checks.

## Why

Merged, clean delegated worktrees accumulated while the cleaner waited for the default branch or missed review checkouts. Meanwhile both `tidy` and `handoff` claimed requests to wrap up and resume later.

## Scope

A coordinator handles only worktrees created for its delegated work in its own repository and only sessions it started there. Other repositories report to their own coordinators.

## Changes

`tidy` owns the cleanup procedure after an accepted run's merge, at spec or release completion and on request. The coordinator checks the worktrees, archives eligible idle sessions and reports what stayed and why. Session selection and archiving are advisory.

1. `ledger.py clean-worktrees` accepts exact-head ancestry to the remote default branch or the approved project `release-base` ref, or a merged pull request of this repository at that exact head when it is an ancestor of the pull request's remote base.
2. A closed dispatch can name a detached review worktree by its recorded instance. An explicit `--worktree <path>` can add a linked checkout under the same checks.
3. `--dry-run` previews removals and reasons for keeping worktrees without taking a claim or changing state. Ask the user once what to do with a worktree kept after its pull request merged, and say why it was kept (advisory).
4. A removal first preserves ignored regular files below `.finolabs/` and `evals/results/` in the main checkout's `.finolabs/retired/<worktree name>/`. If that archive name is already used, cleanup uses a separate folder named for the worktree instance. Copies are private, paths are opened without following links, and an existing file is never replaced. A copy failure keeps the worktree.

The cleaner checks local process working folders with a short `lsof` deadline before claiming and again before removing a worktree. It keeps a worktree with a process inside it or when the reading fails. A ledger `start` or `finish` and the Claude Code merge notice can start background cleanup in the default mode. With cleanup off or a live away lease, the cleaner leaves worktrees in place. When copying files such as `.env` before removal, the coordinator never prints their contents. The existing locks and non-forced Git removal still apply.

`handoff` owns one-task dispatches, takeovers and explicit requests to wrap up, save or resume later. Resume uses `tidy` to save the handover and to write back new decisions and lessons. `tidy` owns proactive saves, context, titles and knowledge work.

## Acceptance

- Temporary Git repositories prove release ancestry, exact forge head and remote base ancestry, detached reviews and explicit selection, dry-run reporting, result preservation and copy failure, and protection for foreign worktrees and open dispatches.
- The coordinator observes one-line cleanup reporting and archives only eligible sessions. Host delivery is checked separately from the cleaner tests.
- The same wrap-up prompt fires `handoff`. The existing resume, context, knowledge and title evals keep their expected skills.
