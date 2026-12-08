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
2. **Words.** Outside quotes, space and tab separate words. A single-quoted part runs to the next `'`, a double-quoted part to the next `"`; both are taken literally (no escapes exist, since backslash is rejected). Quoted and unquoted parts with no blank between them form one word, so `"g"it` is the word `git` and `'&&'` is a word, not an operator. An unclosed quote is no decision.
3. **Unquoted characters that can change the word count.** An unquoted `$`, `*`, `?`, `[`, `]`, `{` or `}` is no decision, because expansion could split or join words. A word whose first character is an unquoted `#` (a comment) is no decision.
4. **Operators.** Outside quotes, `;`, `&`, `|`, `<`, `>`, `(` and `)` end a word, and a maximal run of them is one operator. Only `&&` and `;` are allowed; any other run (`|`, `||`, `&`, `;;`, `<`, `>`, `>>`, `>&`, `(`, `)` and the like) is no decision. So a redirection, a pipe, a background job, a subshell or a function definition anywhere makes the whole command no decision.
5. **Links.** The operators split the words into links. An empty link is allowed only as the last one, after a trailing `;`; any other empty link is no decision.
6. **Simple commands only.** A link whose first word is a reserved or grouping word (`!`, `{`, `}`, `[[`, `]]`, `if`, `then`, `elif`, `else`, `fi`, `case`, `esac`, `for`, `select`, `while`, `until`, `do`, `done`, `function`, `time`, `coproc`) makes the whole command no decision: a link inside a compound command is never read as a simple command.

An ordinary simple link that is not a start of work (such as `cd r`, `git status` or `echo x`) may stand beside a matching link; an unsupported structure anywhere makes the whole call no decision.

### Grammar of a start of work

A link starts work only when its words are exactly `git`, then the subcommand, then words that the tables below can place with certainty. The word `--`, a help form (`-h`, `--help`), an option not listed, a short-option cluster (`-fb`), an attached value (`-bname`) or a create option whose value is missing, empty or starts with `-` makes that link not a start of work.

- **`git worktree add`.** Flags: `-f`, `--force`, `-d`, `--detach`, `--checkout`, `--no-checkout`, `--lock`, `-q`, `--quiet`, `--track`, `--no-track`, `--guess-remote`, `--no-guess-remote`. Options that take the next word as their value: `-b`, `-B`, `--reason`; also `--reason=<value>`. Exactly one or two other words (the path and an optional commit).
- **`git switch`.** Exactly one create option, `-c`, `-C` or `--create` with the next word as the branch name, or `--create=<name>`. Flags: `-f`, `--force`, `--discard-changes`, `-m`, `--merge`, `-q`, `--quiet`, `--progress`, `--no-progress`, `-t`, `--track`, `--no-track`, `--guess`, `--no-guess`, `--ignore-other-worktrees`, `--recurse-submodules`, `--no-recurse-submodules`; also `--track=<value>` and `--conflict=<value>`. At most one other word (the start point).
- **`git checkout`.** Exactly one create option, `-b` or `-B` with the next word as the branch name. Flags: `-f`, `--force`, `-m`, `--merge`, `-q`, `--quiet`, `--progress`, `--no-progress`, `-t`, `--track`, `--no-track`, `--guess`, `--no-guess`, `--ignore-other-worktrees`, `--overwrite-ignore`, `--no-overwrite-ignore`, `--recurse-submodules`, `--no-recurse-submodules`; also `--track=<value>` and `--conflict=<value>`. At most one other word (the start point).

Every other link is not a start of work, including a first word that is not exactly `git` or a second word that is not exactly the subcommand (`git -C <dir> worktree add`, `git -c k=v switch -c x`, `git help worktree`, aliases, `eval`, `sh -c '...'`, `env`, `sudo`, `/usr/bin/git`, an assignment `A=b` in the verb position). The command starts work when any link starts work.

So `git worktree add -b x p`, `cd r && git switch -c x` and `git checkout -B x` start work; `git -C r worktree add p`, `sh -c 'git checkout -b x'`, `git status`, `echo git worktree add`, `git worktree add -h`, `git switch --help -c x`, `git checkout -b x -- f`, `git switch --orphan x` and `if true; then git switch -c x; fi` do not.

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

### Hook entry and launch

The existing auto gate entry in `.claude-plugin/hooks.json` widens its matcher to `Write|Edit|MultiEdit|NotebookEdit|Bash`. That matcher hands every Bash call to the hook before any check, so the hook is launched as the run-name gate is (`docs/specs/run-names.md`, part C "Launch"):

- The script is named by an absolute path under the plugin root, `"${CLAUDE_PLUGIN_ROOT}/scripts/auto_gate_hook.py"`, quoted; never by a relative path.
- The interpreter is never looked up through `PATH`, which project settings can change. The command tries a fixed list of absolute paths in order (`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, then `/usr/bin/python3`, the last on macOS only when the Command Line Tools are installed, so the system stub never prompts) and runs the first executable one with `-I`. If none is found the hook does not run, which is no decision.
- The hook uses the host's exec form (an argument array, no shell) where the supported Claude Code version accepts it; otherwise the shell form the neighbouring hooks use, built from shell built-ins only, with every expansion quoted, stderr sent to `/dev/null` and `exit 0`.
- At start the script checks that its own real path lies inside the real path of `CLAUDE_PLUGIN_ROOT`; otherwise, or when that variable is unset, it exits with no decision before it reads its input.
- The hook classifies the command before it reads any config or state, so a Bash call that does not start work costs one Python start and no file access.

## Fix 2: a keep decision comes after routing

`record.py keep` (every copy) takes `--kind` (the `route_pick.py` kinds, default `implement`), a required `--level 1..5`, an optional `--coordinator <family>` and an optional `--coordinator-install <label>`. Before it prints, it answers the routing query in process with `route_pick.answer`, the same code `route_pick.py pick` runs: no new process, no network, cached quota only.

- **Top candidate is the coordinator's exact install** (the install `--coordinator-install` names, else the default install of the family `--coordinator` names, else of the one the host config records; the install `route_pick.py` marks `self`): the keep is allowed.
- **Top candidate is any other install**, of another family or another install of the coordinator's own family (a dispatch, as `skills/delegate/references/route.md` says of a route that lands on your own host): the keep is allowed only with reason `needs-context` or `never-delegated`, or `user-choice` with `--route-by user`. Every other reason is refused with one fixed line on standard error naming the routed agent and model, exit 2, and no gate decision is written.
- **No candidate** (no usable matrix, or no eligible runner): the keep is allowed.
- **An allowed keep** prints one fixed line before the receipt, `keep route: <agent> <model>` (or `keep route: none`), so the agent sees what it overrides. The receipt line stays byte-identical; no metrics field is added.
- **Routing error** (the routing modules missing from that copy's folder, an unreadable config, an unknown coordinator family, any exception): the receipt prints as today and one fixed warning goes to standard error. The gate decision is written only as today, when the existing opt-in and state checks allow it. This keeps the gate's fail-open rule.

The refusal is a command's exit status, not a hook denial: it widens no hook's authority to deny, and a refused keep leaves the gate's state as it was.

The usage-metrics hook reads the keep command's own arguments, not its output, as before.

### Choices this spec made

- The routing check runs whatever the Delegation mode and whether the gate is on: a keep receipt claims the route was run, in every mode. Under `manual` and `suggest` declines the reason is `user-choice` with `--route-by user`, which is always allowed.
- An unknown coordinator family is a routing error (fail open with the warning), because the check cannot tell own from other.
- `user-choice` counts as an override only with `--route-by user`.
- Copies of `record.py` in skills that do not ship `route_pick.py` always fall back to the warning; `delegate` is the documented copy.

## Acceptance criteria

1. With the gate on and no decision, Bash `git worktree add -b x p`, `cd r && git switch -c x` and `git checkout -B x`, each from a clean claim, are denied once with the fixed message, then allowed within the window.
2. `git -C r worktree add p`, `sh -c 'git checkout -b x'`, `git status`, `echo git worktree add`, the help forms, an unlisted option, `--`, a compound command, a backslash, a carriage return and every other form outside the lexical contract each print nothing and leave no claim.
3. With the gate off in config, or `FNL_AUTO_GATE=off`, every Bash call is allowed.
4. No written file holds any of the command text; the hook prints only the fixed denial or nothing, records no metrics event and adds no network path.
5. A Bash denial suppresses a later file-tool denial for the same repository within the window, and a file-tool denial suppresses a later Bash denial; both deny again after the window expires.
6. A decision recorded within the window allows a start of work; malformed or oversized hook input, a non-string command and a missing `cwd` allow with no claim.
7. A Delegation mode of `auto` set only through `ORCHESTRATION_HOST_CONFIG` or `FNL_DELEGATION_MODE` does not turn the gate on; `FNL_DELEGATION_MODE` set to another value turns it off.
8. A start of work from a working folder in no repository is allowed with no claim, even when the command changes into a repository; one from a repository's subfolder claims that repository, even when the command changes into another.
9. Launch, negative check: run through the manifest command with the working folder in a temporary repository that holds its own `scripts/auto_gate_hook.py` and a `python3` in a `PATH` entry, each writing a marker: neither runs, and the plugin's script makes the decision. A copy of the script outside the plugin root makes no decision.
10. `record.py keep` with the route on another family and reason `hard-grade` exits 2, prints the refusal line, and writes no decision file.
11. With reason `needs-context` it exits 0, writes the decision, prints `keep route: <agent> <model>` and then the unchanged receipt line.
12. With the route on the coordinator's exact install any reason is allowed; with the route on another install of the coordinator's family, `hard-grade` is refused as in 10.
13. On a routing error the receipt prints, the decision is written only when the gate is enabled, and one warning line goes to standard error.
14. Every shared copy of a changed script stays identical (CI copy check).
