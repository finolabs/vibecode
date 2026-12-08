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

The usage-metrics hook reads the keep command's own arguments, not its output, as before.

### Choices this spec made

- The routing check runs whatever the Delegation mode and whether the gate is on: a keep receipt claims the route was run, in every mode. Under `manual` and `suggest` declines the reason is `user-choice` with `--route-by user`, which is always allowed.
- An unknown coordinator family is a routing error (fail open with the warning), because the check cannot tell own from other.
- `user-choice` counts as an override only with `--route-by user`.
- Copies of `record.py` in skills that do not ship `route_pick.py` always fall back to the warning; `delegate` is the documented copy.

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
