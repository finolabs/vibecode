# Auto gate: the start of work, and keep after routing

Status: accepted; owner decision 08/12/2026 (fixes 1 and 2). The rule text in `CLAUDE.md` (the auto gate bullet) governs; this spec may only narrow it.

## Problem

The opt-in auto gate (`docs/specs/release-0.1.8.md`, package 7) asks the agent to run the keep-or-hand-off step of `delegate` before it starts work in a repository under Delegation mode `auto`. It does so by denying the first file write of `Write`, `Edit`, `MultiEdit` or `NotebookEdit` when no decision was recorded for that repository in the last 8 hours.

A real session showed two gaps:

1. **The start of work is invisible to the gate.** With the gate on, an agent created a worktree with `git worktree add -b ...` and wrote its first failing test through a Bash heredoc that opened a file for writing. The hook reads only the four file tools, so it saw neither. Its first `Edit`, much later, was denied.
2. **A keep needs no routing.** Seconds after that denial the agent ran `record.py keep --tasks 1 --reason needs-context`. The command wrote the 8-hour keep decision without any routing query, so the agent cleared the gate without ever seeing which agent the route would pick, and carried on.

## Fix 1: gate the start of work

The hook also reads `Bash` calls. Under the same conditions as today (Delegation mode `auto`, the gate turned on in setup, no decision and no denial for the repository in the window), it may deny the first `Bash` call whose command, read lexically, starts a branch or a worktree. It uses the same state file, the same claim (`claim_denial`, keyed by `repository_key` of the hook's working folder) and the same fixed deny message. A Bash denial and a file-tool denial share that one claim: either one suppresses the other within the window.

### Lexical contract

The reader works on the command string in memory and recognizes a deliberately small subset of shell syntax. Anything outside it makes the whole command no decision.

1. **Rejected characters.** A command that is not a string, or that contains a backslash, a backtick, `$(`, a carriage return, a newline or any other control character except tab, is no decision.
2. **Words.** Outside quotes, space and tab separate words. A single-quoted part runs to the next `'` and is taken literally. A double-quoted part runs to the next `"` and is taken literally only when it holds no `$`: inside double quotes a parameter still expands, to an empty word or to an option, so a double-quoted part holding `$` makes the whole command no decision (no escapes exist, since backslash is rejected). Quoted and unquoted parts with no blank between them form one word, so `"g"it` is the word `git` and `'&&'` is a word, not an operator. An unclosed quote is no decision.
3. **Unquoted characters that can change the word count.** An unquoted `$`, `*`, `?`, `[`, `]`, `{` or `}` is no decision, because expansion could split or join words. A word whose first character is an unquoted `#` (a comment) is no decision.
4. **Operators.** Outside quotes, `;`, `&`, `|`, `<`, `>`, `(` and `)` end a word, and a maximal run of them is one operator. Only `&&` and `;` are allowed; any other run (`|`, `||`, `&`, `;;`, `<`, `>`, `>>`, `>&`, `(`, `)` and the like) is no decision. So a redirection, a pipe, a background job, a subshell or a function definition anywhere makes the whole command no decision.
5. **Links.** The operators split the words into links. An empty link is allowed only as the last one, after a trailing `;`; any other empty link is no decision.
6. **Simple commands only.** A link whose first word is a reserved or grouping word (`!`, `{`, `}`, `[[`, `]]`, `if`, `then`, `elif`, `else`, `fi`, `case`, `esac`, `for`, `select`, `while`, `until`, `do`, `done`, `function`, `time`, `coproc`) makes the whole command no decision: a link inside a compound command is never read as a simple command.

### Every link is read

Each link is one of three kinds, and the call is a start of work only when at least one link is a start of work and no link is unsure:

- **A start of work**, by the grammar below.
- **Ordinary**: a link understood not to start work. Its first word is not `git` and not one of the unsure first words below (`cd r`, `echo x`, `true`); or it is `git` alone, `git` followed by a subcommand other than `worktree`, `switch` or `checkout` (`git status`, `git fetch origin`, `git help worktree`), `git worktree` followed by a subcommand other than `add` (`git worktree list`), or a `git switch` or `git checkout` link that the tables below place in full with no create option (`git switch main`, `git checkout main`).
- **Unsure**: every other link, which makes the whole call no decision whatever the other links are. That covers a first word that may run another command or name another program (`eval`, `exec`, `command`, `builtin`, `env`, `sudo`, `doas`, `sh`, `bash`, `zsh`, `dash`, `ksh`, `fish`, `xargs`, `nohup`, `nice`, `timeout`, `source`, `.`, `alias`, `unalias`, any word holding `/` such as `/usr/bin/git`, any word holding `=` such as an assignment `A=b`); `git` followed by an option (`git -C r`, `git -c k=v`, `git --git-dir=d`); `git worktree` followed by an option; and a `git worktree add`, `git switch` or `git checkout` link that the grammar cannot place in full (a help form, `--`, an unlisted option, a cluster, an attached value, a missing or empty word, too many other words, more than one create option).

So `cd r && git status && git switch -c x` starts work, and `git switch --orphan y && git switch -c x`, `git -C r status && git switch -c x`, `eval true && git switch -c x` and `git checkout -- f && git switch -c x` are no decision.

### Grammar of a start of work

A link starts work only when its words are exactly `git`, then the subcommand, then words that the tables below can place with certainty. The word `--`, a help form (`-h`, `--help`), an option not listed, a short-option cluster (`-fb`), an attached value (`-bname`), an empty word anywhere after the subcommand (such as the path in `git worktree add ""`) or a create option whose value is missing or starts with `-` makes that link unsure.

- **`git worktree add`.** Flags: `-f`, `--force`, `-d`, `--detach`, `--checkout`, `--no-checkout`, `--lock`, `-q`, `--quiet`, `--track`, `--no-track`, `--guess-remote`, `--no-guess-remote`. Options that take the next word as their value: `-b`, `-B`, `--reason`; also `--reason=<value>`. Exactly one or two other words (the path and an optional commit).
- **`git switch`.** Exactly one create option, `-c`, `-C` or `--create` with the next word as the branch name, or `--create=<name>`. Flags: `-f`, `--force`, `--discard-changes`, `-m`, `--merge`, `-q`, `--quiet`, `--progress`, `--no-progress`, `-t`, `--track`, `--no-track`, `--guess`, `--no-guess`, `--ignore-other-worktrees`, `--recurse-submodules`, `--no-recurse-submodules`; also `--track=<value>` and `--conflict=<value>`. At most one other word (the start point).
- **`git checkout`.** Exactly one create option, `-b` or `-B` with the next word as the branch name. Flags: `-f`, `--force`, `-m`, `--merge`, `-q`, `--quiet`, `--progress`, `--no-progress`, `-t`, `--track`, `--no-track`, `--guess`, `--no-guess`, `--ignore-other-worktrees`, `--overwrite-ignore`, `--no-overwrite-ignore`, `--recurse-submodules`, `--no-recurse-submodules`; also `--track=<value>` and `--conflict=<value>`. At most one other word (the start point).

Every other link is not a start of work, including a first word that is not exactly `git` or a second word that is not exactly the subcommand (`git -C <dir> worktree add`, `git -c k=v switch -c x`, `git help worktree`, aliases, `eval`, `sh -c '...'`, `env`, `sudo`, `/usr/bin/git`, an assignment `A=b` in the verb position); "Every link is read" above says which of them make the whole call no decision.

So `git worktree add -b x p`, `cd r && git switch -c x`, `git checkout -B x` and `git switch -c 'a$b'` start work; `git -C r worktree add p`, `sh -c 'git checkout -b x'`, `git status`, `echo git worktree add`, `git worktree add -h`, `git switch --help -c x`, `git checkout -b x -- f`, `git switch --orphan x`, `git switch -c "$B"`, `git worktree add ""` and `if true; then git switch -c x; fi` do not.

### Repository inputs

After the user opted in, only these repository-controlled inputs can affect the outcome:

- **The settings the hook reads.** The opt-in (`## Auto gate`) and the Delegation mode (`## Delegation mode`) are read only from the canonical host config under the data root, never from `ORCHESTRATION_HOST_CONFIG`. The environment, which a project's host settings can set, may only turn the gate off: `FNL_AUTO_GATE` with an off value, or `FNL_DELEGATION_MODE` with any value other than `auto`. A project can therefore switch the gate off, which is intended, and never on.
- **The claim bucket.** `repository_key` takes the hook's working folder (the hook input's `cwd`) and walks up to the nearest folder holding a `.git` entry of any type; it tests existence only and reads no contents. A nested folder with its own `.git` entry is its own bucket and gets its own first denial; that only repeats the nudge and never clears another bucket. A working folder in no repository is no decision.
- **The command.** It decides only whether a Bash call is a candidate. It never selects the bucket, the config or the state: `cd other && git switch -c x` is claimed for the repository that holds the hook's working folder, and when that folder is in no repository the call is no decision, whatever folder the command changes to.

### What it never does

- It never denies a Bash call that is not one of those forms, and never tries to find file writes inside a shell command: that cannot be classified with certainty.
- It never stores, logs or sends the command text. It matches in memory and exits; the state file keeps only what it keeps today (decision, decided, denied).
- It never denies on an error, a missing or unsafe config or state, malformed input or an oversized input; `FNL_AUTO_GATE=off` removes it.
- It never returns `permissionDecision: "allow"`; every path except a denial prints nothing.
- It does not cover Codex or Antigravity, `git -C`, aliases or work started by any other tool.
- It never decides on a command started by `Monitor` (see "Monitor commands" below).

### Hook entry and launch

The launch boundary of the Bash matcher (a shell-form launch, and a shell prefix that project settings can supply running before the script with the hook input already on standard input) is not settled here. It applies to every Bash `PreToolUse` hook of the plugin, so it is governed by one shared 0.4.0 item, "hook launch boundary", fixed for all those hooks at once in its own pull request (owner decision, 09/12/2026). Until that item's host-verified launch lands:

- **The Bash matcher stays out of the manifest.** The auto gate entry in `.claude-plugin/hooks.json` keeps the matcher `Write|Edit|MultiEdit|NotebookEdit`, so no Bash payload reaches the hook and Fix 1 never denies. The hook's Bash reader ships and is tested, but it is not reached.
- **Enabling it** is one change to that entry, adding `Bash` to the matcher, made only in or after the shared item's pull request, with the launch that item verifies in the host and its acceptance check run with a synthetic input in the real host (not only a separate shell with a changed `PATH`).

The launch below is what this pull request ships for the file tools, and the floor the shared item starts from:

- The script is named by an absolute path under the plugin root, `"${CLAUDE_PLUGIN_ROOT}/scripts/auto_gate_hook.py"`, quoted; never by a relative path.
- The interpreter is never looked up through `PATH`, which project settings can change. The command tries a fixed list of absolute paths in order (`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, then `/usr/bin/python3`, the last on macOS only when the Command Line Tools are installed, so the system stub never prompts) and runs the first executable one with `-I`. If none is found the hook does not run, which is no decision.
- The hook uses the host's exec form (an argument array, no shell): since the shared item landed, the entry launches `"${CLAUDE_PLUGIN_ROOT}/scripts/launch_hook.sh"` with the script as its one argument, like every Claude Code hook, and that launcher applies the fixed interpreter list above ([Hook launch boundary](hook-launch-boundary.md)).
- At start the script checks that its own real path lies inside the real path of `CLAUDE_PLUGIN_ROOT`; otherwise, or when that variable is unset, it exits with no decision before it reads its input.
- The hook classifies the command before it reads any config or state, so a Bash call that does not start work costs one Python start and no file access.

### Fail-open at the host

The script's silent exit covers only failures it reaches. A failure the host sees (no interpreter started, a timeout, output it cannot parse) is decided by the host. The current host documentation (checked 09/12/2026, [Hooks reference](https://code.claude.com/docs/en/hooks) and [Code Mode](https://code.claude.com/docs/en/code-mode)) says: a command hook's `onFailure` takes `"continue"` or `"block"` and needs Claude Code v2.1.295 or later; without it a timed-out `PreToolUse` hook refuses the call from v2.1.329 on (on a call from Code Mode), while another failure, such as a missing script, goes on to the permission checks "with rare exceptions".

- **The auto gate entry sets `"onFailure": "continue"`**, so a failed launch or a timeout goes on to the host's own permission checks instead of refusing the call. No other hook entry changes here.
- **Supported versions.** The fail-open guarantee holds from Claude Code v2.1.295, where `onFailure` exists. On an older version how the host treats the key is not documented, so it is part of the live checks below.
- **Host-level acceptance checks, live and not yet run.** These are checks in a real host, recorded with the host version before Fix 1 is enabled, and before a release that ships this entry: (a) a failed launch (the plugin's script missing, and no interpreter from the list) lets a `Write` and a Bash call go on; (b) a timeout (a script that sleeps past the entry's `timeout`) lets them go on, also on a call from Code Mode; (c) invalid output (a line that is not JSON, and JSON of the wrong shape) lets them go on; (d) a `Read` never reaches the hook. Until they are recorded, fail-open at the host is documented behavior, not proven behavior.
- **What tests prove.** The unit tests prove only the script's side: every error path exits 0 with no output, and the manifest entry carries `"onFailure": "continue"` and no `Bash` matcher.

### Monitor commands

The host documentation says that from Claude Code v2.1.314 a `PreToolUse` hook with a `Bash` matcher also runs for shell commands Claude starts with the `Monitor` tool, and that such a hook can deny them. It does not say which `tool_name` that event carries, and documents no input field that names the original tool. So `tool_name` equal to `Bash` alone does not prove the call came from the Bash tool.

- **What the hook does.** It reads a Bash event only when its `tool_input` holds no key other than the Bash tool's own `command`, `description`, `timeout` and `run_in_background`; a `Monitor` input (`timeout_ms`, `persistent`, `ws` or any other key) is no decision and no claim. This is a narrowing, not a proof: if a host hands a Monitor command to the hook with exactly the Bash tool's keys, the hook cannot tell them apart.
- **The limit and the narrower option.** While no field distinguishes them, the supported range for Fix 1 is a host on which a live check shows that a Monitor command reaches the hook either with a `tool_name` other than `Bash` or with a key outside that set. If no supported host shows this, Fix 1 stays disabled (the matcher stays out, as above) and the shared item records the limit. Today the matcher is out, so no Monitor event reaches the hook.

## Fix 2: a keep decision comes after routing

`record.py keep` (every copy) takes `--kind` (the `route_pick.py` kinds, default `implement`), a required `--level 1..5`, an optional `--coordinator <family>` and an optional `--coordinator-install <label>`. Before it prints, it answers the routing query in process with `route_pick.answer`, the same code `route_pick.py pick` runs: no new process, no network, cached quota only. It asks the default query for its inputs, the one `route_pick.py pick --kind <kind> --level <level>` asks with the coordinator: no work type and no review author, so a pick run with `--type` or an author can rank another install first, and the keep compares against the default query, not that one.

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
3. **Task sessions count as keeping** (`skills/delegate/references/route.md` and `skills/delegate/references/coordinator-sessions.md`; enforcer: agent judgment, advisory). Under `auto` a coordinator dispatches implementation tasks as headless runs routed by `route_pick.py`, and opens a session only to coordinate a body of work of its own (which then dispatches its tasks headless under the same rules), for work that needs a running conversation with the user, or when every headless candidate for that kind and level is out of quota or unreachable, saying which in one line.
4. **Decide before reading** (`coding-router` step 4, the router receipt, the session-start compaction reminder; enforcer: `record.py` prints the line, the step is agent judgment). `record.py router` prints, after its byte-identical receipt line and only when Delegation mode resolves to `auto`, `Delegation mode auto: run delegate keep-or-hand-off now, before reading code; context you build by reading is not a reason to keep.` On any error reading the mode it prints nothing extra. `coding-router` ships a copy of `mode.py` for this (CI keeps the copies identical); the `checks` and `review-gate` copies have none and print the receipt alone.
5. **Fail-open gaps.** `record.py keep --kind` takes only the `route_pick.py` kinds through argparse `choices` (a test keeps the copied list equal), so an invalid kind is a usage error. Only the `delegate` copy routes a keep. The metrics hook skips the `kept` event when the tool response reports a non-zero `exit_code`, `exitCode` or `returncode`, or `is_error`/`isError` true; it reads only those fields. A host whose response carries none of them still records the keep from the command's arguments.

## Acceptance criteria

1. With the gate on and no decision, Bash `git worktree add -b x p`, `cd r && git switch -c x` and `git checkout -B x`, each from a clean claim, are denied once with the fixed message, then allowed within the window.
2. `git -C r worktree add p`, `sh -c 'git checkout -b x'`, `git status`, `echo git worktree add`, the help forms, an unlisted option, `--`, a compound command, a backslash, a carriage return, a double-quoted part holding `$`, an empty word after the subcommand, a start of work beside an unsure link (such as `git switch --orphan y && git switch -c x` or `eval true && git switch -c x`) and every other form outside the lexical contract each print nothing and leave no claim; an ordinary link beside a start of work (`cd r && git status && git switch -c x`, `git switch main && git switch -c x`) still denies.
3. With the gate off in config, or `FNL_AUTO_GATE=off`, every Bash call is allowed.
4. No written file holds any of the command text; the hook prints only the fixed denial or nothing, records no metrics event and adds no network path.
5. A Bash denial suppresses a later file-tool denial for the same repository within the window, and a file-tool denial suppresses a later Bash denial; both deny again after the window expires.
6. A decision recorded within the window allows a start of work; malformed or oversized hook input, a non-string command, a missing `cwd` and a Bash event whose `tool_input` holds a key other than `command`, `description`, `timeout` and `run_in_background` allow with no claim.
7. A Delegation mode of `auto` set only through `ORCHESTRATION_HOST_CONFIG` or `FNL_DELEGATION_MODE` does not turn the gate on; `FNL_DELEGATION_MODE` set to another value turns it off.
8. A start of work from a working folder in no repository is allowed with no claim, even when the command changes into a repository; one from a repository's subfolder claims that repository, even when the command changes into another.
9. Launch: the manifest's auto gate entry has no `Bash` in its matcher and sets `"onFailure": "continue"`. Negative check: run through the manifest command with the working folder in a temporary repository that holds its own `scripts/auto_gate_hook.py` and a `python3` in a `PATH` entry, each writing a marker: neither runs, and the plugin's script makes the decision. A copy of the script outside the plugin root makes no decision. The host-level checks of "Fail-open at the host" and "Monitor commands", and the shared item's real-host launch check, are live checks recorded before `Bash` joins the matcher; this pull request does not claim them.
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
