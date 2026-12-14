---
name: afk
description: Start a time-boxed standing mandate so the host agents keep working while the user is away from the keyboard, and stop it on return. Run when the user asks for afk, away mode, work while away, or to stop the mandate on returning.
disable-model-invocation: true
argument-hint: "[start [hours]|stop|repos]"
---

# afk: start or stop an away mandate

The coordinator runs this skill; a delegated run leaves it to the coordinator (enforcer: `afk.py` refuses in worker mode).

Dependency: `delegate`. <script> is <delegate folder>/scripts/afk.py; if it is absent, report the missing dependency and stop. It classifies requests, keeps the lease and the log, executes nothing and makes no network call. What `check` allows is [references/rules.md](references/rules.md), the output of `afk.py rules`; read it, never restate it.

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

## Start

1. Start only on the user's invocation (no argument means `start`). Follow [references/start.md](references/start.md). Collect registered coordinators' preflight replies before asking the user for coverage, then interview one selected repository at a time. An explicit "start now" skips unanswered work questions. Summarize the work and parks before running `afk.py start`.
2. After the lease starts, record each repository's answers, seed its queue, then wake the covered coordinators and set the host goal and loop as [references/start.md](references/start.md) says. The lease bounds actions and starts no turn. Stop the loop when `check` prints an `end` line (advisory, agent judgment).
3. afk has one mode (`strict` was removed in 0.3.3). The credential floor and enabled guards still hold. A repository's approved guards win there (`afk.py effective`); the host owns its permissions, auto mode, deny rules and sandbox. Never extend the lease or change setup while away: `check` denies actions after a setup change.
4. In a covered repository, use "Decide" for questions while the lease is live. On Claude Code the away question gate, the afk stop hook and the afk permission hook enforce this ([references/stops.md](references/stops.md)); elsewhere it is advisory (agent judgment).

## Repositories

`/afk repos` shows the shared repository registry used by afk and handoff (`afk.py repos list`).

## Work inside the lease

Load [references/lease-rules.md](references/lease-rules.md) when the lease starts and follow it for every action until it ends (advisory (agent judgment); `check` enforces [references/rules.md](references/rules.md)).

## Decide

Load [references/decide.md](references/decide.md) for every decision you would otherwise ask the user: the checks against "Where it must stop", the precedent packet, the ladder (a recorded rule, the evaluation table, the advisor, the host) and one `log --kind decision` record per attempt. The ladder is advisory (agent judgment); the record, the packet caps and the command forms are script-enforced. A decision grants no authority: the chosen action still passes `check`.

## End a turn and permission prompts

Load [references/stops.md](references/stops.md) before ending a turn under the lease and when a host permission prompt is denied with a request digest.

## Merge gate

Before any merge, load [references/merge-gate.md](references/merge-gate.md) and merge only when it holds (advisory (agent judgment), with the enforcers it names).

## Stop and return

On the user's return or `/afk stop`:

1. Run `python3 -I <script> stop --all` and report it; plain `stop` is refused, so an agent never ends the lease for every session (script).
2. Report merges, decisions and parked work grouped by repository from `stop --all`. Lead with same-family merges. Record running delegates as orphaned for the user.
3. List the decisions from your `log --kind decision` records, those with `--precedents 0` first, and ask the user to mark each `kept` or `reversed`. Record each with `python3 -I <script> review --decision <id> kept|reversed` (script: the id must exist).
4. Write each reversal back as a decision with the user's reason through `tidy` (advisory (agent judgment)).

The host schedules its loops. The script, merge gate and Claude Code hooks enforce the checks named here.
