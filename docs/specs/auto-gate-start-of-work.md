# Auto gate: the start of work, and keep after routing

Status: implemented; for 0.4.0. Fix 1 ships with the Bash matcher and the widened reader (owner decisions 08/12/2026 and 13/12/2026). Host acceptance was recorded on Claude Code 2.1.346; Code Mode remains unverified. The owner approved a denial cap and handoff and file-target rules during 0.4.1 development. The host role gate superseded them before release. On 16/12/2026, a synthetic hook on headless Claude Code 2.1.346 delivered `additionalContext` to the model without a permission decision, and a command without permission was still refused. The rule text [Auto gate](../rules/exceptions.md#auto-gate) governs; this spec may only narrow it.

> The [host role gate](host-role-gate.md) supersedes the historical write, subagent, denial-count and keep rules below for 0.4.1. Current decisions still open recognized Bash starts for 14 days. The lexical start grammar and route evidence remain applicable.

## Problem

The opt-in auto gate (`docs/specs/release-0.1.8.md`, package 7) asks the agent to run the keep-or-hand-off step of `delegate` before it starts work in a repository under Delegation mode `auto`. It denies writes by `Write`, `Edit`, `MultiEdit` or `NotebookEdit` until a keep, or for a subagent until a keep or handoff, up to three denials per branch in 14 days.

Before Fix 1, the gate had two gaps:

1. **The start of work is invisible to the gate.** The file-tool matcher missed branch and worktree creation through Bash. It first nudged an agent at a later file-tool edit.
2. **A keep needs no routing.** A keep could write the 8-hour decision before routing showed the coordinator which install it would pick.

## Fix 1: gate the start of work

The hook also gates `Bash` calls whose commands lexically start a branch or a worktree and name a literal branch. Under the [per-branch design](route-evidence.md), a current keep or handoff opens the Bash start. Bash and file tools share up to three denials over 14 days from the first denial. The latest decision governs and clears the count. A retry consumes another denial until the cap. The undecided denial names both commands. For a new worktree, record the handoff with `ledger.py start --kind implement --branch <name> --checkout <path>` using the future path with an existing parent. Create the worktree in a separate call, then dispatch.

A host write after a handoff gets a fixed denial explaining the handoff and asking for `record.py keep --branch <name>` with a reason before repeating the same call. A coordinator correcting a small issue can use `--level 1 --tasks 1 --reason brief-costs-more`. At the cap, each call that would still be denied proceeds through normal permissions with a fixed notice saying either no keep or handoff was recorded, or no keep was recorded after the handoff.

### Lexical contract

The reader examines at most 64 KiB of event JSON and lexes the command in memory in linear time. It starts no subprocess and reads no files to classify the command. It never expands words, resolves aliases or evaluates shell conditions.

1. Outside quotes, newlines and `&&`, `||`, `;` and `|` delimit links. Each complete top-level link is read independently. For example, `eval true && git switch -c x` starts work even though the `eval` link is opaque.
2. Single and double quotes and backslash escapes protect word contents. A comment starts at an unquoted `#` at a word boundary. Shell redirections and their arguments, including adjacent file descriptors, are skipped. Here-document delimiters use quote removal and `<<-` strips leading tabs. The reader skips bodies in declaration order before reading the next command.
3. Parenthesized groups, brace groups, conditionals, loops, case statements, functions and shell substitutions are opaque. Quoted text and here-document bodies never supply a command. A decoded literal such as `"g"it` can name the command, but `$GIT` and `git "$verb" add` cannot. Variables and substitutions can occur in path, branch and start-point arguments, even when quoted.
4. The reader makes no decision about a link it cannot delimit, such as an unterminated quote or a link with an unterminated here-document. It also skips links hidden behind a wrapper, leading assignment, absolute command path or a shell operator outside the link grammar, such as `&` or `|&`. Inputs with control characters other than newline and tab, very deeply nested substitutions, and here-document delimiter forms that require ANSI-C decoding are outside the reader's limits. This reader does not interpret the full shell grammar, shell options or whether an arbitrary expansion will eventually produce a valid operand.

In samples of real agent sessions from 01/12/2026, the previous reader recognized 6 of 535 starts of work. The line-and-link prototype recognized 500 of 541 in 88 of 89 sessions. The two measurements used different sample totals and the prototype result is not a measurement of this implementation.

### Grammar of a start of work

A link starts work only when its words are exactly `git`, then zero or more `-C <path>` pairs, then the subcommand, then words that the tables below can place with certainty. The word `--`, a help form (`-h`, `--help`), an option not listed, a short-option cluster (`-fb`), an attached value (`-bname`), an empty word anywhere after the subcommand (such as the path in `git worktree add ""`) or a create option whose value is missing or starts with `-` makes that link unsure.

- **`git worktree add`.** Flags: `-f`, `--force`, `-d`, `--detach`, `--checkout`, `--no-checkout`, `--lock`, `-q`, `--quiet`, `--track`, `--no-track`, `--guess-remote`, `--no-guess-remote`. Options that take the next word as their value: `-b`, `-B`, `--reason`; also `--reason=<value>`. Exactly one or two other words (the path and an optional commit).
- **`git switch`.** Exactly one create option, `-c`, `-C` or `--create` with the next word as the branch name, or `--create=<name>`. Flags: `-f`, `--force`, `--discard-changes`, `-m`, `--merge`, `-q`, `--quiet`, `--progress`, `--no-progress`, `-t`, `--track`, `--no-track`, `--guess`, `--no-guess`, `--ignore-other-worktrees`, `--recurse-submodules`, `--no-recurse-submodules`; also `--track=<value>` and `--conflict=<value>`. At most one other word (the start point).
- **`git checkout`.** Exactly one create option, `-b` or `-B` with the next word as the branch name. Flags: `-f`, `--force`, `-m`, `--merge`, `-q`, `--quiet`, `--progress`, `--no-progress`, `-t`, `--track`, `--no-track`, `--guess`, `--no-guess`, `--ignore-other-worktrees`, `--overwrite-ignore`, `--no-overwrite-ignore`, `--recurse-submodules`, `--no-recurse-submodules`; also `--track=<value>` and `--conflict=<value>`. At most one other word (the start point).

The path after each `-C` must be nonempty and cannot start with `-`. For example, `git -C r -C s worktree add p`, `git switch -c "$B"` and `git checkout -B x 2>&1 | tail -1` start work. `git -c k=v switch -c x`, `git worktree list`, `git checkout -- f` and `git switch --orphan x` are outside the grammar.

### Repository inputs

After the user opted in, only these repository-controlled inputs can affect the outcome:

- **The settings the hook reads.** The opt-in (`## Auto gate`) and the Delegation mode (`## Delegation mode`) are read only from the canonical host config under the data root, never from `ORCHESTRATION_HOST_CONFIG`. The environment, which a project's host settings can set, may only turn the gate off: `FNL_AUTO_GATE` with an off value, or `FNL_DELEGATION_MODE` with any value other than `auto`. A project can therefore switch the gate off, which is intended, and never on.
- **The claim bucket.** For Bash, walk up from the selected directory to the nearest `.git` entry and use the literal branch named by the command. This reads at most 1 KiB each from the checkout's `.git` file, `commondir` and `HEAD`. For file tools, use the nearest enclosing checkout of the resolved target, including a worktree nested inside another checkout, and the branch in its `HEAD`. Resolve symbolic links in the target and its parents, then start the walk at the nearest existing parent folder. The repository key uses the common Git folder, so linked worktrees share it. Without an enclosing checkout or a branch, the gate makes no decision.
- **File-tool inputs.** `Write`, `Edit` and `MultiEdit` use `file_path`. `NotebookEdit` uses `notebook_path`. The path must be an absolute string, at most 4,096 characters and without a NUL. Only path metadata and the bounded Git metadata in the per-branch spec are used. If the edited file is itself required Git metadata, the hook makes no decision so it can leave the file unopened. Resolved targets under their checkout root's `.finolabs/briefs/`, `.finolabs/notes/` or `.finolabs/logs/` make no decision, as do targets outside Git. A link out of one of those folders is judged by its resolved target. A repository that tracks these folders loses gate coverage there.
- **Subagent input.** A non-empty string `agent_id` identifies an in-session subagent or teammate. Its file writes pass with a handoff and share the branch's count when undecided. `agent_type` alone does not change the decision. Headless worker mode remains exempt.
- **The command.** It identifies a candidate and its literal branch name. Start from the hook's `cwd`. Apply each literal Git `-C <path>` in order, normalizing each relative path lexically against the previous directory. Every operand must name an existing directory and the final directory must lie in a checkout. If any operand needs shell expansion or the directory cannot be found, the start gives no decision. The selected checkout supplies the repository identity used for the branch and its keep or handoff. A separate shell command such as `cd other && git switch -c x` still uses the repository that holds the hook's working folder.

### What it never does

- Only the listed Bash forms are eligible. The reader leaves file writes through Bash, including Python and `sed`, to normal permissions. A host can write through its own subagent after a handoff. A second task on a branch with a current keep has no separate gate decision.
- It never stores, logs or sends command text, a Git `-C` path or the file-tool target path. It reads these in memory and never opens the edited file. The state file keeps only the decision, timestamps and bounded count described in the [per-branch design](route-evidence.md).
- It never denies on an error, a missing or unsafe config or state, malformed input or an oversized input; `FNL_AUTO_GATE=off` removes it.
- It never returns `permissionDecision: "allow"`. At the cap it exits 0 with `hookSpecificOutput.additionalContext` and no `permissionDecision` field. All other allowed paths print nothing.
- It does not cover Codex or Antigravity, aliases or work started by any other tool.
- It never decides on a command started by `Monitor` (see "Monitor commands" below).

### Hook entry and launch

The auto gate entry in `.claude-plugin/hooks.json` matches `Write|Edit|MultiEdit|NotebookEdit|Bash|Monitor` and uses the shared [hook launch boundary](hook-launch-boundary.md). The following applies to that entry.

- The script is named by an absolute path under the plugin root, `"${CLAUDE_PLUGIN_ROOT}/scripts/auto_gate_hook.py"`, quoted; never by a relative path.
- The interpreter is never looked up through `PATH`, which project settings can change. The command tries a fixed list of absolute paths in order (`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, then `/usr/bin/python3`, the last on macOS only when the Command Line Tools are installed, so the system stub never prompts) and runs the first executable one with `-I`. If none is found the hook does not run, which is no decision.
- The hook uses the host's exec form (an argument array, no shell): since the shared item landed, the entry launches `"${CLAUDE_PLUGIN_ROOT}/scripts/launch_hook.sh"` with the script as its one argument, like every Claude Code hook, and that launcher applies the fixed interpreter list above ([Hook launch boundary](hook-launch-boundary.md)).
- Before any denial the script checks that its own real path lies inside the real path of `CLAUDE_PLUGIN_ROOT`. An unset root or a script outside that root yields no decision.
- The hook classifies the command before it reads any config or state, so a Bash call that does not start work requires only the launch and in-memory classification. It reads neither config nor state.

### Fail-open at the host

The [Claude Code hook reference](https://code.claude.com/docs/en/hooks) documents `PreToolUse` additional context and the normal permission flow on exit 0. The 16/12/2026 headless observation above confirms delivery when `permissionDecision` is omitted.

The script's silent exit covers only failures it reaches. A failure the host sees (no interpreter started, a timeout, output it cannot parse) is decided by the host. The current host documentation (checked 09/12/2026, [Hooks reference](https://code.claude.com/docs/en/hooks) and [Code Mode](https://code.claude.com/docs/en/code-mode)) says: a command hook's `onFailure` takes `"continue"` or `"block"` and needs Claude Code v2.1.295 or later; without it a timed-out `PreToolUse` hook refuses the call from v2.1.329 on (on a call from Code Mode), while another failure, such as a missing script, goes on to the permission checks "with rare exceptions".

- **The auto gate entry sets `"onFailure": "continue"`**, so a failed launch or a timeout goes on to the host's own permission checks instead of refusing the call. No other hook entry changes here.
- **Host observations.** On 13/12/2026, headless Claude Code 2.1.346 in a disposable repository continued `Write`, `Bash` and `Monitor` with a missing script, a missing launcher, a timeout, non-JSON output and wrong-shape JSON. `Read` never reached the hook.
- **Measured event fields.** On 16/12/2026, a headless Claude Code 2.1.346 synthetic hook received absolute `file_path` on `Write` and absolute `notebook_path` on `NotebookEdit`. `agent_id` was present for subagent calls and absent in the main thread. A session started with `--agent` sent `agent_type` and no `agent_id`. The host documents `agent_id` as the subagent or in-process teammate identifier.
- **Code Mode.** Experimental and off by default. The test set its environment variable, but had no evidence the mode activated. Its fail-open behavior remains unverified.
- **Unit tests.** The script exits 0 silently on error. The manifest test checks the exact matcher and `onFailure: continue`.

### Monitor commands

With `Bash|Monitor` in the matcher on the live host above, `Monitor` arrived as `tool_name: Monitor`, with a `timeout_ms` field. `Bash` arrived as `tool_name: Bash`. The gate only classifies `Bash`; the live gate let `Monitor` go on. It also ignores Bash payloads with keys outside `command`, `description`, `timeout` and `run_in_background`. The explicit Monitor matcher supplies native tool identity. A host delivering a Monitor command under Bash with the same keys would leave the two indistinguishable to the script.

## Fix 2: a keep decision comes after routing

`record.py keep` (every copy) takes `--kind` (the `route_pick.py` kinds, default `implement`), a required `--level 1..5`, an optional `--coordinator <family>` and an optional `--coordinator-install <label>`. Before it prints, it answers the routing query in process with `route_pick.answer`, the same code `route_pick.py pick` runs: with the quota probe on, that runs the usage commands of the installs it considers. It asks the default query for its inputs, the one `route_pick.py pick --kind <kind> --level <level>` asks with the coordinator: no work type and no review author, so a pick run with `--type` or an author can rank another install first, and the keep compares against the default query, not that one.

- **Top candidate is the coordinator's exact install** (the install `--coordinator-install` names, else the default install of the family `--coordinator` names, else of the one the host config records; the install `route_pick.py` marks `self`): the keep is allowed.
- **Top candidate is any other install**, of another family or another install of the coordinator's own family (a dispatch, as `skills/delegate/references/route.md` says of a route that lands on your own host): the keep is allowed only with reason `needs-context` or `never-delegated`, or `user-choice` with `--route-by user`. Every other reason is refused with one fixed line on standard error naming the routed agent and model, exit 2, and no gate decision is written.
- **No candidate** (no usable matrix, or no eligible runner): the keep is allowed.
- **An allowed keep** prints one fixed line before the receipt, `keep route: <agent> <model>` (or `keep route: none`), so the agent sees what it overrides. The receipt line stays byte-identical; no metrics field is added.
- **Routing error** (the routing modules missing from that copy's folder, an unreadable config, an unknown coordinator family, any exception): the receipt prints as today and one fixed warning goes to standard error. The gate decision is written only as today, when the existing opt-in and state checks allow it. This keeps the gate's fail-open rule.

The refusal is a command's exit status, not a hook denial: it widens no hook's authority to deny, and a refused keep leaves the gate's state as it was.

The usage-metrics hook reads the keep command's own arguments, not its output, as before; it skips a keep whose tool response reports a failure (Fix 3).

### Choices this spec made

- The routing check runs whatever the Delegation mode and whether the gate is on: a keep receipt claims the route was run, in every mode. Under `manual` and `suggest` declines the reason is `user-choice` with `--route-by user`, which is always allowed.
- An unknown coordinator family is a routing error (fail open with the warning), because the check cannot tell own from other.
- `user-choice` counts as an override only with `--route-by user`.
- Copies of `record.py` in skills that do not ship `route_pick.py` always fall back to the warning; `delegate` is the documented copy.

## Fix 3: tighten the keep decision (owner decision, 08/12/2026)

Two task sessions under `auto`, each denied at its first write, kept every task within seconds with self-declared reasons: `never-delegated` for code that stores a credential, and `needs-context` for the stack they had just read. A coordinator also opened a desktop session of its own family for the work instead of headless runs.

1. **Reason definitions** (`skills/delegate/references/keep-receipt.md` and the never-delegated list in `skills/delegate/references/route.md`; enforcer: agent judgment, advisory, backed by rule 2). `never-delegated` covers only the "Never delegated" list: seeing or handling secret or credential values, merges, pushes, deploys, publishing, shared settings, the acceptance verdict and user-only decisions. Writing or changing code that stores, reads or checks credentials is delegable. `needs-context` covers only context that lives in this conversation and cannot be written into a brief: a chat decision or preference can go into the brief and does not qualify by itself (owner decision, 13/12/2026). Code, specs and files a delegate can read are never that context.
2. **Count cap** (enforcer: `record.py`, every copy). Under Delegation mode `auto`, when the in-process route's top usable candidate is not the coordinator's exact install (Fix 2), a keep with `--tasks` above 1 is refused with one fixed line naming `ledger.py start`, exit 2 and no gate decision, whatever the reason, except `user-choice` with `--route-by user`. Under `suggest` or `manual`, or on a route to the coordinator's exact install, nothing changes. An error reading the mode applies no cap.
3. **Task sessions count as keeping** (`skills/delegate/references/route.md` and `skills/delegate/references/coordinator-sessions.md`; enforcer: agent judgment, advisory). Under `auto` a coordinator dispatches implementation tasks as headless runs routed by `route_pick.py`, and opens a session only to coordinate a body of work of its own (which then dispatches its tasks headless under the same rules), for work that needs a running conversation with the user, or when every headless candidate for that kind and level is out of quota or unreachable, saying which in one line. A desktop session that receives the task is a host, outside worker mode, and records its own keep or handoff for the branch.
4. **Decide before reading** (`coding-router` step 4, the router receipt, the session-start compaction reminder; enforcer: `record.py` prints the line, the step is agent judgment). `record.py router` prints, after its byte-identical receipt line and only when Delegation mode resolves to `auto`, `Delegation mode auto: run delegate keep-or-hand-off now, before reading code; context you build by reading is not a reason to keep.` On any error reading the mode it prints nothing extra. `coding-router` ships a copy of `mode.py` for this (CI keeps the copies identical); the `checks` and `review-gate` copies have none and print the receipt alone.
5. **Fail-open gaps.** `record.py keep --kind` takes only the `route_pick.py` kinds through argparse `choices` (a test keeps the copied list equal), so an invalid kind is a usage error. Only the `delegate` copy routes a keep. The metrics hook skips the `kept` event when the tool response reports a non-zero `exit_code`, `exitCode` or `returncode`, or `is_error`/`isError` true; it reads only those fields. A host whose response carries none of them still records the keep from the command's arguments.

## Acceptance criteria

1. With the gate on and no decision, Bash `git worktree add -b x p`, `cd r && git switch -c x` and `git checkout -B x` each deny three times from a fresh branch state. The fourth and later calls in the window emit the fixed notice and continue through normal permissions.
2. Positive reader cases include a later line, a pipe, redirections, repeated `-C`, quoted operands with variables, a substitution in an operand and a start beside an opaque link or a here-document. Negative cases include quoted command text, a here-document body, a comment, compound commands, command wrappers, dynamic verbs or options, ordinary Git commands, help and unlisted options. An oversized event allows silently and a 60 KiB hostile command stays inside the script's time limit.
3. With the gate off in config, or `FNL_AUTO_GATE=off`, every Bash call is allowed.
4. Gate records never contain command text, the target path, the branch name or file content. The hook prints one of two fixed denials, the corresponding fixed notice at the cap, or nothing. It records no metrics event and adds no network path.
5. Bash and file tools update the same per-branch count atomically. The denial window lasts 14 days from the first denial. A new decision clears the count. A keep opens both kinds of calls. A handoff opens a Bash start and a subagent write, and a host write remains subject to the cap.
6. A decision recorded within the window allows a start of work; malformed or oversized hook input, a non-string command, a missing `cwd` and a Bash event whose `tool_input` holds a key other than `command`, `description`, `timeout` and `run_in_background` allow with no claim.
7. A Delegation mode of `auto` set only through `ORCHESTRATION_HOST_CONFIG` or `FNL_DELEGATION_MODE` does not turn the gate on; `FNL_DELEGATION_MODE` set to another value turns it off.
8. A Bash start with no Git `-C` uses the hook's working folder even if a separate shell command changes directories. A Bash start with literal Git `-C` paths uses the checkout reached by those paths. Missing directories, paths needing expansion and a final directory outside Git give no decision.
9. Launch: the manifest's auto gate entry matches `Write|Edit|MultiEdit|NotebookEdit|Bash|Monitor` and sets `onFailure: continue`. In the 0.4.0 check on headless Claude Code 2.1.346, the first Bash `git worktree add` was denied and the next went through. Monitor went through. A planted repository `scripts/auto_gate_hook.py` and a planted `python3` on `PATH` did not run. A `CLAUDE_CODE_SHELL_PREFIX` from project settings reached a shell-form control hook and did not reach the exec-form hook. The plugin-root check also has a negative script test. The host failure checks and the Code Mode gap are recorded above.
10. `record.py keep` with the route on another family and reason `hard-grade` exits 2, prints the refusal line, and writes no decision file.
11. With reason `needs-context` it exits 0, writes the decision, prints `keep route: <agent> <model>` and then the unchanged receipt line.
12. With the route on the coordinator's exact install any reason is allowed; with the route on another install of the coordinator's family, `hard-grade` is refused as in 10.
13. On a routing error the receipt prints, the decision is written only when the gate is enabled, and one warning line goes to standard error.
14. Every shared copy of a changed script stays identical (CI copy check).
15. Under `auto` with the route on another install, `record.py keep --tasks 2 --reason needs-context` exits 2 with the count-cap line and writes no decision file.
16. Under the same route, `--tasks 1`, `user-choice --route-by user --tasks 3`, a route to the coordinator's exact install with `--tasks 3`, and mode `suggest` with `--tasks 3` are allowed.
17. `record.py keep --kind nonsense` exits 2 with a usage error; every copy's kind list equals `route_pick.py`'s.
18. `record.py router` prints the decide-first line after the unchanged receipt under `auto` (from the `coding-router` and `delegate` copies), and only the receipt under `suggest` or when the mode cannot be read.
19. The metrics hook records no `kept` event for a keep whose tool response reports a failure.
20. The session-start compaction reminder keeps its length cap and its other fixed text.

## Follow-up for 0.4.2

Make `merge_check.py` block when a branch with a handoff contains a commit that no dispatch range or keep covers. First make the route evidence check work above 2,000 ledger records and measure its false-positive rate.
