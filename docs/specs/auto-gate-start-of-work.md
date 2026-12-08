# Auto gate: the start of work, and keep after routing

Status: accepted; owner decision 08/12/2026 (fixes 1 and 2). The rule text in `CLAUDE.md` (the auto gate bullet) governs; this spec may only narrow it.

## Problem

The opt-in auto gate (`docs/specs/release-0.1.8.md`, package 7) asks the agent to run the keep-or-hand-off step of `delegate` before it starts work in a repository under Delegation mode `auto`. It does so by denying the first file write of `Write`, `Edit`, `MultiEdit` or `NotebookEdit` when no decision was recorded for that repository in the last 8 hours.

A real session showed two gaps:

1. **The start of work is invisible to the gate.** With the gate on, an agent created a worktree with `git worktree add -b ...` and wrote its first failing test through a Bash heredoc that opened a file for writing. The hook reads only the four file tools, so it saw neither. Its first `Edit`, much later, was denied.
2. **A keep needs no routing.** Seconds after that denial the agent ran `record.py keep --tasks 1 --reason needs-context`. The command wrote the 8-hour keep decision without any routing query, so the agent cleared the gate without ever seeing which agent the route would pick, and carried on.

## Fix 1: gate the start of work

The hook also reads `Bash` calls. Under the same conditions as today (Delegation mode `auto`, the gate turned on in setup, no decision and no denial for the repository in the window), it may deny the first `Bash` call whose command, read lexically, starts a branch or a worktree. It uses the same state file, the same claim (`claim_denial`, keyed by `repository_key` of the hook's working folder) and the same fixed deny message.

### Grammar

The reader works on the command string in memory:

1. A command that contains a newline, a backtick or `$(` is no decision.
2. The string is split into words with POSIX shell quoting rules (`shlex`, no comments); operators are split out. A split error (an unbalanced quote) is no decision.
3. The only operators allowed are `&&` and `;`. Any other operator (`|`, `||`, `&`, `(`, `)`, `<`, `>`, `>>`, `>&` and the like) makes the whole command no decision. A word that starts with `#` makes it no decision too.
4. The operators split the command into links. An empty link is allowed only as the last one, after a trailing `;`; any other empty link is no decision.
5. A link starts work when its words are exactly:
   - `git worktree add ...` (any further words);
   - `git switch ...` with a word, before any `--`, equal to `-c`, `-C` or `--create`, or starting with `--create=`;
   - `git checkout ...` with a word, before any `--`, equal to `-b` or `-B`.
6. The command starts work when any link starts work. Every other command, including every link whose first word is not exactly `git` or whose second word is not exactly the subcommand (`git -C <dir> worktree add`, `git -c k=v switch -c x`, aliases, `eval`, `sh -c '...'`, `env`, `sudo`, a variable such as `$GIT` or an assignment `A=b` in the verb position), is no decision.

So `git worktree add -b x p`, `cd r && git switch -c x` and `git checkout -B x` start work; `git -C r worktree add p`, `sh -c 'git checkout -b x'`, `git status` and `echo git worktree add` do not.

### What it never does

- It never denies a Bash call that is not one of those forms, and never tries to find file writes inside a shell command: that cannot be classified with certainty.
- It never stores, logs or sends the command text. It matches in memory and exits; the state file keeps only what it keeps today (decision, decided, denied).
- It never denies on an error, a missing or unsafe config or state, or an oversized input; `FNL_AUTO_GATE=off` removes it.
- It does not cover Codex or Antigravity, `git -C`, aliases or work started by any other tool.

### Hook entry

The existing auto gate entry in `.claude-plugin/hooks.json` widens its matcher to `Write|Edit|MultiEdit|NotebookEdit|Bash`. The hook classifies the command before it reads any config or state, so a Bash call that does not start work costs one Python start and no file access.

## Fix 2: a keep decision comes after routing

`record.py keep` (every copy) takes `--kind` (the `route_pick.py` kinds, default `implement`), a required `--level 1..5` and an optional `--coordinator <family>`. Before it prints, it answers the routing query in process with `route_pick.answer`, the same code `route_pick.py pick` runs: no new process, no network, cached quota only.

- **Top candidate of the coordinator's own family** (the family `--coordinator` names, else the one the host config records): the keep is allowed.
- **Top candidate of another family:** the keep is allowed only with reason `needs-context` or `never-delegated`, or `user-choice` with `--route-by user`. Every other reason is refused with one fixed line on standard error naming the routed agent and model, exit 2, and no gate decision is written.
- **No candidate** (no usable matrix, or no eligible runner): the keep is allowed.
- **An allowed keep** prints one fixed line before the receipt, `keep route: <agent> <model>` (or `keep route: none`), so the agent sees what it overrides. The receipt line stays byte-identical; no metrics field is added.
- **Routing error** (the routing modules missing from that copy's folder, an unreadable config, an unknown coordinator family, any exception): the receipt prints as today, the gate decision is written as today, and one fixed warning goes to standard error. This keeps the gate's fail-open rule.

The usage-metrics hook reads the keep command's own arguments, not its output, as before; it skips a keep whose tool response reports a failure (Fix 3).

### Choices this spec made

- The routing check runs whatever the Delegation mode and whether the gate is on: a keep receipt claims the route was run, in every mode. Under `manual` and `suggest` declines the reason is `user-choice` with `--route-by user`, which is always allowed.
- An unknown coordinator family is a routing error (fail open with the warning), because the check cannot tell own from other.
- `user-choice` counts as an override only with `--route-by user`.
- Copies of `record.py` in skills that do not ship `route_pick.py` always fall back to the warning; `delegate` is the documented copy.

## Fix 3: tighten the keep decision (owner decision, 08/12/2026)

Two task sessions under `auto`, each denied at its first write, kept every task within seconds with self-declared reasons: `never-delegated` for code that stores a credential, and `needs-context` for the stack they had just read. A coordinator also opened a desktop session of its own family for the work instead of headless runs.

1. **Reason definitions** (`skills/delegate/references/keep-receipt.md` and the never-delegated list in `skills/delegate/references/route.md`; enforcer: agent judgment, advisory, backed by rule 2). `never-delegated` covers only the "Never delegated" list: seeing or handling secret or credential values, merges, pushes, deploys, publishing, shared settings, the acceptance verdict and user-only decisions. Writing or changing code that stores, reads or checks credentials is delegable. `needs-context` covers only context that lives in this conversation and cannot be written into a brief: a decision or preference the user stated here and not yet recorded. Code, specs and files a delegate can read are never that context.
2. **Count cap** (enforcer: `record.py`, every copy). Under Delegation mode `auto`, when the in-process route's top usable candidate is another family, a keep with `--tasks` above 1 is refused with one fixed line naming `ledger.py start`, exit 2 and no gate decision, whatever the reason, except `user-choice` with `--route-by user`. Under `suggest` or `manual`, or on an own-family route, nothing changes. An error reading the mode applies no cap.
3. **Task sessions count as keeping** (`skills/delegate/references/route.md` and `skills/delegate/references/coordinator-sessions.md`; enforcer: agent judgment, advisory). Under `auto` a coordinator dispatches implementation tasks as headless runs routed by `route_pick.py`, and opens a session only to coordinate a body of work of its own (which then dispatches its tasks headless under the same rules), for work that needs a running conversation with the user, or when every headless candidate for that kind and level is out of quota or unreachable, saying which in one line.
4. **Decide before reading** (`coding-router` step 4, the router receipt, the session-start compaction reminder; enforcer: `record.py` prints the line, the step is agent judgment). `record.py router` prints, after its byte-identical receipt line and only when Delegation mode resolves to `auto`, `Delegation mode auto: run delegate keep-or-hand-off now, before reading code; context you build by reading is not a reason to keep.` On any error reading the mode it prints nothing extra. `coding-router` ships a copy of `mode.py` for this (CI keeps the copies identical); the `checks` and `review-gate` copies have none and print the receipt alone.
5. **Fail-open gaps.** `record.py keep --kind` takes only the `route_pick.py` kinds through argparse `choices` (a test keeps the copied list equal), so an invalid kind is a usage error. Only the `delegate` copy routes a keep. The metrics hook skips the `kept` event when the tool response reports a non-zero `exit_code`, `exitCode` or `returncode`, or `is_error`/`isError` true; it reads only those fields. A host whose response carries none of them still records the keep from the command's arguments.

## Acceptance criteria

1. With the gate on and no decision, Bash `git worktree add -b x p`, `cd r && git switch -c x` and `git checkout -B x` are each denied once with the fixed message, then allowed within the window.
2. `git -C r worktree add p`, `sh -c 'git checkout -b x'`, `git status` and `echo git worktree add` are allowed and leave no state.
3. With the gate off in config, or `FNL_AUTO_GATE=off`, every Bash call is allowed.
4. No written file holds any of the command text.
5. `record.py keep` with the route on another family and reason `hard-grade` exits 2, prints the refusal line, and writes no decision file.
6. With reason `needs-context` it exits 0, writes the decision, prints `keep route: <agent> <model>` and then the unchanged receipt line.
7. With the route on the coordinator's own family any reason is allowed.
8. On a routing error the receipt prints, the decision is written and one warning line goes to standard error.
9. Every shared copy of a changed script stays identical (CI copy check).
10. Under `auto` with the route on another family, `record.py keep --tasks 2 --reason needs-context` exits 2 with the count-cap line and writes no decision file.
11. Under the same route, `--tasks 1`, `user-choice --route-by user --tasks 3`, an own-family route with `--tasks 3`, and mode `suggest` with `--tasks 3` are allowed.
12. `record.py keep --kind nonsense` exits 2 with a usage error; every copy's kind list equals `route_pick.py`'s.
13. `record.py router` prints the decide-first line after the unchanged receipt under `auto` (from the `coding-router` and `delegate` copies), and only the receipt under `suggest` or when the mode cannot be read.
14. The metrics hook records no `kept` event for a keep whose tool response reports a failure.
15. The session-start compaction reminder keeps its length cap and its other fixed text.
