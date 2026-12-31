# Shared sandbox for delegated runs (0.3.6)

Status: accepted; owner decisions 02/12/2026, 03/12/2026 and 04/12/2026 (part B, decision 11). Part B records the settled decisions, and the owner approved the rule text in part G. Step 1 of part K, the rule pull request, records that text as the scoped exception [Shared sandbox](../rules/exceptions.md#shared-sandbox) and adds the `PRIVACY.md` section "Shared sandbox"; that pull request merged on 03/12/2026. Step 2 added the policy builder and the wrapper (part E6); step 3 adds the `setup` question, Check and the confirmed Antigravity desktop command (part I); step 4 adds each family's launch form and its recorded real run (part E7). Step 5 lets a run push when the user lists `github.com` (decision B7); its rule merged first, in a pull request of its own. Linux stays unverified.

## A. Why

On 02/12/2026, the day 0.3.5 shipped, delegated runs failed repeatedly because each host CLI applies its own sandbox with its own allowlist:

- **Commits.** Codex `workspace-write` keeps `.git` read-only, even with `--add-dir` naming the git folder. A linked worktree keeps its index, `HEAD` and refs under the main checkout's `.git/worktrees/<name>/` and its objects under the main `.git/objects/`, so three Codex implementation runs could not commit. The coordinator committed for them, which weakens the author-family binding the independence rule relies on (`ledger.py bind-head`).
- **Process and system reads.** Codex's sandbox blocked `ps`, `sysctl` and writes under the user cache folder (`~/Library/Caches`), so tests failed for reasons that had nothing to do with the change.
- **Antigravity.** The desktop transport reported `app_missing` while the app ran. That is a transport fault, not a sandbox one (part L), but it was counted among the same day's failures.
- **Posting.** A Codex review that must post needs a per-run network proxy override, and where that fails the documented fallback is `-s danger-full-access`, which the owner's rules allow only for review and posting.

Each failure had a host-specific workaround. The owner asked for one sandbox policy that every delegated agent on the machine runs under, and scheduled it after 0.3.5.

## B. Decisions settled (owner, 02/12/2026)

The owner approved every default this spec proposed, as written, together with the rule text in part G (02/12/2026).

1. **Adopt `srt`.** The sandbox runtime `srt` (part C) is the one sandbox for delegated runs, applied by `delegate_env.py`, and it is opt-in.
2. **Host sandboxes off inside `srt` only.** Nested Seatbelt is refused on macOS (part D), so a wrapped Codex runs with `--dangerously-bypass-approvals-and-sandbox` and Antigravity runs without `--sandbox`. This is allowed only when `delegate_env.py` has applied the shared policy to that run, and refused otherwise (script-enforced). It replaces, for wrapped runs, the rule that Codex runs unsandboxed only for review and posting.
3. **Opt-in.** `setup` asks a consent question of its own with a shown preview, like the load guard; the sandbox is off when the host config cannot be resolved.
4. **Wrapped or refused.** While the shared sandbox is on, a covered run that `srt` cannot wrap (missing, changed, or it rejects the policy) is refused with one fixed line that names its cause from a closed set and tells the agent what to do; the line never offers the off switch. `FNL_SHARED_SANDBOX=off` brings back each host's own sandbox, and only the user sets it. (Owner, 08/12/2026: an agent that read the switch in the line set it itself and guessed the cause; the line now names the cause. Owner, 03/12/2026, replacing the decision of 02/12/2026 that such a run starts with its host's own sandbox: telling from a command line whether that sandbox is on failed two reviews in a row. The accepted cost is that a broken or upgraded `srt` stops covered runs until `setup` is rerun or the switch is set.)
5. **Read scope.** Reads of credential stores the delegate does not need (`~/.ssh`, `~/.aws`, `~/.gnupg`, other agents' config folders, browser profiles) are denied, and the run's own config folder is re-allowed; the list widens only on a recorded owner decision when a tool breaks.
6. **Process inspection.** `/bin/ps` is set-user-ID on macOS and cannot run inside a Seatbelt sandbox (part D). Tests that need process data read it through the `sysctl` names the profile allows (Python `os.getloadavg()` already works), and the plugin's own `ps` callers stay in the parent.
7. **Network allowlist.** `api.github.com` plus the provider endpoints of the run's family (part E4), and `github.com` only when the user lists it, so that a run can push. (Owner, 04/12/2026, replacing the decision of 02/12/2026 that `github.com` is never allowed and pushing stays with the coordinator: the sandbox serves automation, decision B11.) The accepted cost is that a run which can reach `github.com` can push to any repository the `gh` login can write, as it can today without the sandbox. Only the GitHub repository's own rules (branch protection, rulesets) can stop such a push, to a default branch too; the plugin's review gate governs pull request merges and never sees a direct push. `www.github.com` and `ssh.github.com` stay denied.
8. **Writable host folders.** Writes are allowed to the session, log and cache subfolders each CLI needs and denied to settings, hooks, plugins and skills inside its config folder; a debug run per family gives the exact list before that family's pull request.
9. **Install.** `srt` is the npm package `@anthropic-ai/sandbox-runtime`. `setup` resolves it once to an owner-checked absolute path the user confirms, outside every writable path and every git work tree, like the quota probe's executables; the plugin never installs it.
10. **Linux.** The same rule covers Linux through bubblewrap, but covered runs are refused there, as in decision B4, until a recorded Linux run proves the policy, the nested project settings denies above all. (Owner, 03/12/2026, narrowing the decision of 02/12/2026 that only marked Linux unverified.)
11. **It serves automation.** The shared sandbox exists so that delegated runs do more work alone while an away lease is live. Nothing in it may stop what a run does today without it, `gh` and posting above all; a gap is fixed, not listed as unsupported. (Owner, 04/12/2026.) What this opened, chosen by the coordinator under that decision: ports on this machine for every family, a terminal for the Antigravity CLI, two more Google hosts, and one small file per install that the Codex and Antigravity programs rewrite at every start (E7). The accepted cost is that a run can reach services listening on this machine, as it can today without the sandbox.

## C. Candidate: the sandbox runtime `srt`

Primary sources read on 02/12/2026: the npm registry entry for `@anthropic-ai/sandbox-runtime`; the GitHub repository `anthropics/sandbox-runtime` (metadata, recent commits, `README.md`); and its source files `src/cli.ts`, `src/sandbox/sandbox-manager.ts` and `src/sandbox/macos-sandbox-utils.ts` on `main`.

| Fact | Value |
| --- | --- |
| Author | the publisher of Claude Code (repository owner `anthropics`); it is the sandbox Claude Code uses |
| License | Apache-2.0 (npm and GitHub agree) |
| Current version | 0.0.83, published 13/11/2026; 0.0.79 to 0.0.83 shipped between 07/10 and 13/11/2026 |
| Activity | last push 02/12/2026; about 7,400 stars and 362 open issues; created 20/10/2025 |
| Status | "Beta Research Preview": APIs and configuration formats may change |
| Runtime | Node 22.12 or later; dependencies `commander`, `zod`, `node-forge` and a SOCKS5 server |
| Mechanism | macOS: `sandbox-exec` with a generated Seatbelt profile; Linux: bubblewrap with a network namespace and a seccomp filter; Windows: alpha |
| CLI | `srt [--settings <file>] [-c <command string>] <command...>`; `--control-fd` takes whole-config updates while the command runs |

How its policy file (JSON at `~/.srt-settings.json`, or `--settings <path>`) expresses what this spec needs:

- **Writable paths**: `filesystem.allowWrite` (allow-only; nothing is writable by default except the child's stdio and a few fixed paths); `filesystem.denyWrite` wins over it.
- **Read-only and hidden paths**: reads are allowed everywhere by default; `filesystem.denyRead` hides a region and `filesystem.allowRead` re-opens part of it (for reads, allow wins). An unreadable, empty or invalid settings file is an error, never a silent fallback to defaults.
- **Always write-denied**: shell rc files, `.gitconfig`, `.gitmodules`, `.mcp.json`, `.vscode/`, `.idea/`, `.claude/commands/`, `.claude/agents/`, `.git/hooks/` and `.git/config` (on Linux, a worktree's `.git` file too).
- **Network**: `network.allowedDomains` (allow-only, wildcards, optional `:port`) and `network.deniedDomains` (wins). Traffic goes through proxies `srt` runs on the host; on macOS the profile allows only the proxy's localhost port. Allowed names are checked against loopback, link-local, this host's own addresses and cloud metadata ranges before dialing. Unix sockets are blocked unless listed.
- **Process inspection**: the macOS profile allows `process-exec` and `process-fork`, and allows `process-info*` and `signal` only for targets in the same sandbox. `sysctl-read` is allowed for a fixed list that includes `vm.loadavg`, `hw.ncpu`, `kern.proc.all`, `kern.proc.pid.*` and `kern.proc.pgrp.*`. No option widens `process-info` or the `sysctl` list.
- **Wrapping**: the command runs as `srt <command...>`, and the restrictions apply to its whole process tree.

Its own stated limits: domain allowlists do not inspect traffic (allowing `github.com` lets a process push to any repository, and domain fronting may get around names), and `srt` must be installed outside every writable path, or a sandboxed command can rewrite it. Its README lists `ripgrep` as a macOS requirement, but the source uses `ripgrep` on Linux only.

**"Compose before you build" check**

| Criterion | Result |
| --- | --- |
| Known organization or author | yes, the publisher of Claude Code |
| OSI license | yes, Apache-2.0 |
| Active maintenance | yes: monthly releases, last push 02/12/2026 |
| Readable instructions | yes: a long README with the security model and limits |
| No hidden network or credential behavior | no outbound call found in `cli.ts` or `sandbox-manager.ts` (checked by search, not a full audit); its only network role is the local filtering proxy; credential masking is opt-in |

Concern: it is a pre-1.0 research preview, so a policy file may need changes between versions. Pin the version `setup` confirmed and have Check report any change.

**Alternatives, briefly.** A container (Docker Desktop, OrbStack, Podman) or a VM (Lima, Tart) isolates more strongly, but it holds 2 to 4 GB of memory on a 16 GB machine that has already hard-reset under parallel load, slows bind-mounted git work, cannot reach the macOS keychain the CLIs log in through, and cannot host the Antigravity desktop app. Tuning each host (Codex `writable_roots`, Claude Code `sandbox` settings, Antigravity allow-rules) keeps three policies and cannot change Codex's fixed `.git` protection.

## D. Fit on this machine (what was checked)

`srt` is not installed on the machine where this spec was written, and a global install needs the owner's approval. The check therefore copied the relevant rules of `srt`'s macOS profile (from `macos-sandbox-utils.ts`) into a hand-written Seatbelt profile and ran it with the system `sandbox-exec` on a scratch repository with a linked worktree. Nothing on the machine was changed.

| Check | Result |
| --- | --- |
| `git add` and `git commit` in a linked worktree, with the worktree and the main checkout's `.git` writable | passed |
| write `.git/hooks/pre-commit` (denied as `srt` denies it) | refused, as intended |
| `git config` write (`.git/config` denied as `srt` denies it) | refused, as intended; a commit does not need it |
| write to a `logs/` folder and a `state/review-posting` folder listed as writable | passed |
| write under `~/Library/Caches` when it is not listed | refused, so the policy must list the cache folders tests use |
| `os.getloadavg()` and `os.cpu_count()` from Python | passed (`vm.loadavg` is in `srt`'s list) |
| the `sysctl -n vm.loadavg` command | refused, even with name lookups allowed: the command line tool reads more than that one name |
| `/bin/ps` | refused: it is set-user-ID root, and a sandboxed process cannot run it; the only way to allow it runs it unsandboxed |
| nested `sandbox-exec` inside the sandbox | refused (`sandbox_apply: Operation not permitted`), so a host CLI's own Seatbelt sandbox cannot run inside `srt` |
| `codex exec` flags (codex-cli 0.169.0) | `--dangerously-bypass-approvals-and-sandbox` exists, and its help says it is meant for runs sandboxed externally |
| `agy` flags | `--sandbox` is opt-in, so a run without it has no terminal sandbox of its own |

When this check was written the points below were open. The real runs of part E7 settled all but Linux:

- an agent's work under the real `srt` profile (the check above used only the copied rules);
- the network allowlist: only `srt`'s proxy enforces it, so a real run must show that `api.github.com` and each provider work and that everything else is refused;
- logins inside the sandbox: Claude Code and `gh` read the macOS keychain (the profile allows `com.apple.SecurityServer`), and Codex reads its `auth.json`;
- what each CLI writes during a run (session files, logs, caches, temporary folders), which sets the writable list in E3;
- Linux.

## E. Design

### E1. Where it applies

`delegate_env.py` is the single parent of every delegated run. When the shared sandbox is on, it builds the argv as `<srt path> --settings <generated policy file> -- <original argv>` and starts that in its own process group, as today. Nothing else in the plugin starts `srt`. The coordinator's own session, the hooks, the quota probe and the context probe are not wrapped.

### E2. Host config

A new section in the canonical host config, written only by `setup`:

```markdown
## Sandbox
- Shared sandbox: on (YYYY-MM-DD)
- srt: <absolute path confirmed in setup>, version <x.y.z>
- Network: api.github.com
- Extra writable: <absolute folder>, ...
- Extra read-denied: <absolute folder>, ...
- Antigravity desktop: <absolute Node path>, <absolute path of desktop.mjs>
```

The last three lines are written only when the user gave a value.

The policy file is generated per run in the data root's private state folder (owner-only, no-follow, atomic) and removed when the run ends. It is never read from the repository: a project-local file could widen its own sandbox.

### E3. Policy per run

- **Write**: the run's worktree; the repository's git common folder (from `git rev-parse --git-common-dir`, so objects, refs and `worktrees/<name>/` are writable), with `srt`'s fixed denies on hooks and config kept; `logs/` and `state/review-posting` under the data root; the heavy-job lock files in the plugin's fixed folder, each a single file (E6); the verification receipt file of the run's own dispatch, `state/verification/<dispatch id>.json` under the data root (owner decision, 10/12/2026); the run's temporary folder (`TMPDIR` set to it); the family's own session, log and cache subfolders, with settings, hooks, plugins and skills inside its config folder denied (decision B8); the extra folders from `## Sandbox`. The `plugins` folder of every recorded Claude Code install is denied to every run.
- **Read**: everything, minus the read-denied list (decision B5). When the `config.toml` of a Codex install is a link to the `config.toml` of another Codex install the user recorded, a run of that install may read that one file, never write it, and the rest of the other install's folder stays hidden (owner decision, 25/12/2026). The link's final target must be exactly that file: a regular file of the user, not group- or world-writable, with one link. Any other target opens nothing.
- **Network**: `api.github.com`, the family's provider endpoints (E4) and the extra hosts from `## Sandbox`. When `github.com` is one of them (decision B7), the wrapper also sets `GIT_CONFIG_COUNT` and its key and value variables for the child: `git@github.com:` and `ssh://git@github.com/` addresses go over HTTPS, certificate checks for `https://github.com` stay on when the user's Git configuration turns them off for every host, for that host or for an owner there, inherited credential helpers are cleared (the system one would also save the login of `srt`'s own proxy in the keychain), and `gh auth git-credential` is the helper for `https://github.com`. Git applies the longest matching address rule, so the whole address of each GitHub remote in the repository's `config` file gets a rule of its own, and a user's rule such as `https://github.com/` to SSH does not send those remotes to SSH, which the sandbox refuses. The user's configuration is trusted and the run cannot write it, so two cases stay the user's own: a rule or an `sslVerify` setting that names one whole repository address, and any such setting for an address outside that file (typed on the command line, or a remote kept in an included file), which has only the general rules. An address sent to SSH that way is refused. Nothing is written to a Git configuration file.
- **Unix sockets**: none.
- No `allowAppleEvents` and no `enableWeakerNetworkIsolation`: the rule in part G forbids both, so allowing either needs a change to that rule. `allowLocalBinding` is on for every family and `allowPty` for the Antigravity CLI only (decision B11).

### E4. Families

| Family | Argv inside `srt` (exact forms in E7) | Provider endpoints (`PROVIDER_HOSTS`) |
| --- | --- | --- |
| Codex | `codex exec --dangerously-bypass-approvals-and-sandbox ...` (no `-s`, no `--add-dir`, no network proxy override) | OpenAI API and ChatGPT sign-in hosts |
| Claude Code | `claude -p ...` with its own Bash sandbox off for the run | Claude API host and its OAuth token host |
| Antigravity CLI | `agy -p ...` without `--sandbox`, with its terminal sandbox off and with `--dangerously-skip-permissions` (owner decision, 07/12/2026) | Google API and sign-in hosts |
| Antigravity desktop (`agybird`) | never wrapped: it drives a desktop app through `osascript`, which needs Apple Events. While the shared sandbox is on, only the exact command the user confirmed starts (E6) | none |

`delegate_env.py` refuses a host-sandbox bypass flag in an argv for any run it has not wrapped (decision B2).

### E5. Failure handling

When `srt` is missing, its version differs from the one recorded, or the policy probe fails, `delegate_env.py` prints one fixed line, refuses to start the agent and exits 125 (decision B4). The line carries one cause from a closed set (`another checkout`, `another install`, `unknown install`, `srt changed`, `policy refused`, `missing command`, `unsupported`, `unsupported platform, data root or HOME`, `refused settings`, `not executable`, `output outside sandbox`, `nested sandbox`, `missing Git folder`, `no checkout`). Policy errors are mapped by exact string from the fixed `ValueError` messages of `sandbox_policy.py`. Any other error gives `unknown`. The line contains only fixed text. For `another checkout` it says to start the run from inside the checkout it works on. For `no checkout` it says to start the run from inside the repository's checkout. For `missing Git folder` it says to run `git worktree repair` with the worktree's path from the main checkout. For `output outside sandbox` it says to write the last message under the run's worktree or the data root's `logs/`. For `nested sandbox` it points to the shared-sandbox form in the [Codex launch reference](../../skills/delegate/references/agents/codex.md). For every other cause it says to keep the sandbox on and report the line to the user, who can run `/setup doctor`. It never runs a child with a bypass flag outside `srt`.

### E6. As built (steps 2 and 3)

`sandbox_policy.py` builds the policy and checks `srt`; `delegate_env.py` launches. Where this part is narrower than E1 to E5, it governs.

- **Lock files, not folder.** The heavy-job locks are files directly in the plugin's fixed folder beside `host.md` and the ledger: `heavy.lock`, `heavy-2.lock`, `heavy-intent.lock` and `light-1.lock` to `light-6.lock` (`LOCK_FILES` in `sandbox_policy.py`), so light slots and the heavy intent lock work inside the sandbox too (owner decision, 10/12/2026). Each is writable as a single file and the folder never is: a writable folder would let a delegate rewrite its own sandbox settings. On macOS `srt` turns each writable path into a subtree grant, so the policy creates a missing lock name as a private regular file (no-follow, exclusive create) before it lists it, refuses one that is not a regular file or has a second hard link, and denies `<lock file>/*` for each: on `srt` 0.0.83 that keeps writing and truncating the file allowed and denies removing it, a folder at its name and anything below it (`<lock file>/**` would deny the file itself).
- **Receipt file, not folder.** Only the receipt file named by the run's own dispatch id is writable, never `state/verification` itself, so a run cannot write or replace another dispatch's receipt (owner decision, 10/12/2026). The path is built from the dispatch id `delegate_env.py` validated, never from a repository file. A delegate can still write a false receipt for its own dispatch; the owner accepted that risk so that the delegate's single test run yields the receipt.
- **Git.** Beside `hooks` and `config`, the policy denies writes to every `config.worktree`, `commondir` and `gitdir` (also directly in the common folder, where git reads them for the main checkout), to the worktree's own `.git` file and to `modules`: each of them can point the coordinator's next git command at a config or hook the delegate wrote. The worktree is the checkout of the working folder, accepted only in the reciprocal layout `git_metadata.py` checks. A run whose `-C`, `--cd` or `--cwd` names another checkout is refused.
- **Config folder.** The explicit one (`--claude-config-dir`, `--codex-home`), the default install's, or, for a `claude<suffix>` or `codex<suffix>` command, the folder the quota probe's section records under that suffix. A command that matches none is refused, and so is an explicit folder that is neither the default one nor recorded there (the path rules below would not know that a run can write in it) and an explicit folder that differs from the one the command's name selects.
- **Project settings.** Anywhere in the worktree, `.claude`, `.codex`, `.gemini`, `.agents`, `.antigravity` and `.mcp.json` are write-denied: they hold permissions, hooks and servers that a later session there loads, and some are ignored by git.
  The launch notice routes tasks that edit these settings or add a worktree to the coordinator or to a run outside the shared sandbox.
- **What `srt` adds by itself.** It makes `/tmp/claude`, `~/.npm/_logs` and `~/.claude/debug` writable for every command; the policy denies them (the last one only outside Claude Code's default install, whose log folder it is).
- **Lists.** The folders and provider hosts per family in `sandbox_policy.py` are those the runs of E7 needed. Folders whose files another session executes (shell snapshots, session environments, Codex's `tmp`) and Claude Code's project memory are left out. The login files (Codex's `auth.json`, Claude Code's `.claude.json` and `.credentials.json`, Antigravity's `oauth_creds.json` and `google_accounts.json`) are write-denied even under a listed folder, so a token that renews during a run is not saved. Claude Code also needs its OAuth token host, `platform.claude.com` (its `TOKEN_URL` in 2.1.337): a run that starts after the stored access token expired renews it there before its first model call, and without that host it stops with HTTP 401 "OAuth access token has expired" (two wrapped runs on 09/12/2026). The renewed token stays where Claude Code keeps it, the macOS keychain, which the profile already allows; the login files stay write-denied.
- **Refused paths.** `srt` reads `*`, `?`, `[` and `]` in a path as a pattern, so a path that holds one is refused, and so is a writable path that is or runs through a link, one that holds the home folder, and one that holds or lies inside the data root or the plugin's fixed folder (where the pointer to a moved data root is), apart from `logs/`, `state/review-posting` and the named lock files; each lock file passes the same link and pattern checks, and an existing lock file with more than one hard link is refused, since its other name would become writable, as is a lock name that exists and is not a regular file, since `srt` turns each writable path into a subtree grant and a folder there would make its children writable.
- **`srt` check.** On every run: not a link, owned by the user or root, not writable by others, outside every git work tree (Homebrew's prefix and an `nvm` clone included) and outside every writable path, its package folder too. The script loads its code from that folder, so nothing in it may be changeable by another ordinary user, no link in it may lead out of it, not even for one step that comes back, the folder itself may not be a shared temporary folder, and a folder of more than 20,000 entries is refused. It starts programs by name before its sandbox exists (`env` and `bash`; on Linux `bwrap`, `socat` and `rg` too), so every `PATH` entry must be absolute and outside every writable path, no ordinary user other than the owner may be able to change an entry, one of those programs, a folder above them or any link on the way, nor add a name at its end, as in an entry that is a shared temporary folder or is missing from one (on macOS the groups `wheel`, `daemon` and `admin` may, because Homebrew and the system give them folders), and those programs and its interpreter must not resolve into one, nor into any git work tree except the one at Homebrew's prefix, because an earlier run could have written it. One function, `steps()`, walks every path and link these checks use and returns each folder and link entered, also one left again with `..`, so a folder a run can write counts wherever it is on the way.
- **Telling a refused policy from a failed child.** `srt` exits 1 for both, so `delegate_env.py` first runs `srt --version` and then the generated policy around `true`, 30 seconds each, and refuses the run when either fails. A command that does not exist is refused (exit 125) as before. Behind a launch wrapper that does exist (a hard cap by `timeout` or Perl), a missing agent is that wrapper's own exit code, with or without the shared sandbox.
- **What `srt` logs.** It puts the first 100 characters of the command into the system log's violation entries and its proxy's user name. The wrapper runs the original argv behind `/usr/bin/env FNL_SHARED_SANDBOX_RUN=<100 dashes>`, so those characters never hold a part of the brief.
- **Temporary folder.** `srt` sets the child's `TMPDIR` from `CLAUDE_CODE_TMPDIR`, so the wrapper sets both to the run's own folder.
- **Codex last message.** Before starting a wrapped Codex run, `delegate_env.py` refuses an `-o` or `--output-last-message` target outside the policy's writable directory grants. Relative output paths are resolved from the launch directory.
- **Bypass flags.** Refused outside the shared sandbox: Codex's `--dangerously-bypass-approvals-and-sandbox` and its alias `--yolo`, also inside a `sh -c` string, and a Claude Code `--settings` value or file that sets `sandbox.enabled` to anything but the JSON boolean `true` (an explicit `null` or `1` included), or that cannot be read in full (missing, not a regular file, over 256 KiB, not JSON), and an Antigravity `--settings` value that sets `enableTerminalSandbox` to anything but `true`. Text after a program's own `--` is the brief, not an option.
- **Codex sandbox mode.** A wrapped Codex command that explicitly selects `read-only` or `workspace-write` with `-s` or `--sandbox` (including joined forms) is refused with `nested sandbox` unless it includes `--dangerously-bypass-approvals-and-sandbox`. With no explicit mode, a setting the script does not read could have turned Codex's own sandbox off.
- **No fallback.** While the sandbox is on, every covered run is wrapped or refused (exit 125, one fixed line per cause from a closed set). `FNL_SHARED_SANDBOX=off` is the user's way back, set by the user and never suggested to an agent in a line it reads; with it, or with no section, every launch is as it was before, apart from the bypass flags (test 1).
- **Linux.** Covered runs are refused there (decision B10). `srt` expands a pattern over the files that exist at launch, so the `**` denies for project settings would miss a folder created during the run.
- **Antigravity.** Wrapped when the command is `agy`, agybird's CLI runner `agybird.mjs` with no `--via`, or a runner whose every `--via` says `cli` (read from the runner's own options, behind a launch wrapper and up to its `--`). While the shared sandbox is on, every other Antigravity command is refused (exit 125), the desktop transport included (owner decision, 03/12/2026): the desktop app stays outside `srt`, but nothing then confines the command that drives it, and two attempts to recognise a trusted runner from its command line failed review. One command is the exception (step 3): the argv begins with exactly the Node path and the `desktop.mjs` path that `## Sandbox` records, with nothing before them, on macOS. `desktop.mjs` is the agybird script that can only drive the desktop app; `companion.mjs` can also start the CLI, so it is never recorded. On every run both must be the files themselves and not links, the script and its folder must pass the `srt` path rules below, and Node and the `git` the script starts by name must pass the rules for programs found on `PATH`. If one fails, the run is refused. The command gets only the basic variables (`PATH`, `HOME`, `LANG`, `TMPDIR`, `USER`, `LOGNAME`, the dispatch id), because a name approved for Antigravity could choose another program for it to start. An update that installs to a new path needs a new confirmation; one that replaces the files at the same path is accepted when the rules still hold, because only `srt` has a recorded version.
- **Trust boundary of the path checks.** Other local accounts and earlier delegated runs are untrusted; root, the admin groups named above and this user are trusted. The checks cover the recorded files, the code folder each of them loads from, the `PATH` entries and the programs started by name. They read owners, modes, links and places, never file contents.
- **What another run could have planted.** The path rules count as writable what a run of any family can write (the session, log and cache folders of every default and recorded install, the data root folders, the listed folders), not only what this run's policy makes writable.
- **Hooks outside the git folder.** A `core.hooksPath` inside the worktree (such as `.githooks`) stays writable, like every other file of the worktree that the coordinator's commands run: tests, build files, package scripts. The coordinator reads the diff before it runs or commits anything there, but a hook folder that git ignores (such as `.husky/_`) does not appear in a diff, so a change there can go unseen. The owner accepted this risk on 03/12/2026: a delegate can already change hooks, tests and build files in its worktree today.
- **An unreadable `host.md`.** `delegate_env.py` already refuses the run, because it cannot read the approved environment names; the sandbox adds nothing there.
- **Exit codes.** `srt` 0.0.83 exits 0 when its command ended by SIGTERM or SIGINT, and 1 for any other signal, so a stopped run would read as a finished one. A one-line `/bin/sh` between `srt` and the original argv stays the command and turns a signal into the usual 128 + number; a direct SIGTERM and one to the whole process group give 143, an alarm 142, and a normal exit code is unchanged (checked against the real `srt`, 04/12/2026). When a signal ends `srt` itself, `delegate_env.py` reports 128 + number too, for wrapped runs only.
- **Settings files.** A Claude Code or Antigravity run outside the shared sandbox whose command line names a `--settings` file gets a private copy of it in `state/sandbox`, so the program reads what the bypass check read. The copy goes when the run ends.

### E7. Recorded runs (step 4, manual test 10)

macOS, `srt` 0.0.83, 04/12/2026, with the code this part describes, on a scratch repository with a linked worktree. Each agent was given real commands to run by itself.

| | Claude Code 2.1.333 | Codex 0.173.0 | Antigravity CLI 1.5.23 |
| --- | --- | --- | --- |
| login and model call | passed | passed | passed |
| commit in a linked worktree | passed | passed | passed, through its own allow-rules |
| `gh api`, `gh pr view` | passed | passed | passed |
| `os.getloadavg()` | passed | passed | passed |
| here documents and `mktemp` | passed | passed | not tried by the agent; passed in a shell under its policy |
| a local server and a connection to it | passed in a shell under its policy | passed | its own server, which it needs to start |
| write to the home folder or a git hook, read `~/.ssh`, reach a host not listed | refused | refused | refused |
| one review comment through `post_review.py` | not run | passed: the two reviews of pull request 453 | not run |

The launch forms, behind `delegate_env.py --family <family> --`:

- Claude Code: `claude -p "<brief>" --model <id> --effort <effort> --settings '{"sandbox":{"enabled":false}}' --allowedTools <tools> --output-format json`.
- Codex: `codex exec -m <model> -c model_reasoning_effort=<effort> --dangerously-bypass-approvals-and-sandbox -c features.network_proxy=false -C <worktree> -o <file> "<brief>"`, where the file lies in the data root's `logs/` or the worktree. No `-s`, no `--add-dir`, no proxy override.
- Antigravity CLI (recorded form before the 07/12/2026 decision): `agy -p "<brief>" --settings '{"enableTerminalSandbox": false}' --model <id> --mode accept-edits --output-format json --print-timeout <n>m`.

What the runs needed beyond steps 2 and 3:

- **`gh`.** Go programs ask macOS's certificate service, which the sandbox blocks (`x509: OSStatus -26276`). With `SSL_CERT_FILE=/etc/ssl/cert.pem` they read the system's own roots file, so `enableWeakerNetworkIsolation` stays off. `post_review.py` starts `gh` with a clean environment, so it recognises a wrapped run (`SANDBOX_RUNTIME` and the mark of E6) and then passes that variable and `srt`'s loopback proxy, whose address holds a user name and password made for that run.
- **Local ports.** `agy` starts a server on this machine and stops without it, and tests of every family do the same. `allowLocalBinding` also lets a run connect to whatever listens on loopback. Decision B11 accepts it.
- **Shell start files.** macOS's `mktemp` ignores `TMPDIR`, zsh keeps here documents in `/tmp`, and `agy` points its commands at a proxy of its own that cannot reach a host from inside. The wrapper writes `shell` and `.zshenv` into the run's temporary folder and names them with `BASH_ENV` and `ZDOTDIR`. Both are set inside the sandbox only: `srt` starts `bash` outside it, and the run can write that folder.
- **Pushing (step 5).** On 04/12/2026 a shell under Codex's policy pushed this step's own branch to GitHub with `github.com` listed, over HTTPS with `gh`'s login, and a dry run to the SSH address of the same repository passed. Without the host the same push got `CONNECT tunnel failed, response 403`. `git push -u` pushes, but cannot record the upstream: the repository's Git configuration stays write-denied. The same day, with `github.com` recorded in `## Sandbox`, a Codex agent (0.173.0) committed a small fix and pushed its own new branch by itself. The Antigravity CLI (1.5.23) then reviewed that branch inside the sandbox and posted both of its markers itself with `post_review.py --body-brief`.
- **Codex session locks.** A Codex run that saves its session holds a lock in `thread-writer-locks` and starts none without it (`failed to initialize thread persistence`). The runs above used `--ephemeral`, which needs no lock, so 0.3.6 refused every saved session. The folder is writable since 0.3.7; on 04/12/2026 a saved session started, ran Git and ended, and left nothing in it but Codex's own empty coordination file.
- **Codex databases.** Codex's own databases hold what later sessions read (memories, goals, a queue). `CODEX_SQLITE_HOME` gives each run its own, in its temporary folder.
- **One file per install.** Codex opens `installation_id` at startup and the Antigravity CLI rewrites `antigravity-cli/bin/agentapi` before each shell command. Each file is writable, and the wrapper puts back its content and mode, or its absence, when the run left anything else there, without following a link, after it clears what could hold that in place (file flags, an access list, which needs the system's `/bin/chmod -N` on macOS, and a folder's mode); a run is refused when the path holds anything but a small regular file. Runs of one install overlap, so the state from before the first of them stays in `state/sandbox/kept-<hash>.json` until the last one ends, every run puts that state back, and the next run does it for one that was killed. Antigravity's program writes that file through a temporary file beside it, so names of the form `.agentapi.<random>.tmp` in that folder are writable too, and the wrapper removes any that a run leaves (owner decision, 25/12/2026). When the last wrapped run of the install ends or a run starts with no live peers, the wrapper removes temporary names last modified at least ten seconds ago. This gives a session outside the sandbox time to rename its temporary file. Cleanup also removes directories set aside under either `agentapi` or a matching temporary name with a dot and 16 lowercase hexadecimal digits appended. It restores owner access to directories as needed and skips symbolic links when descending the tree. Cleanup errors leave the wrapped run usable. The policy refuses any extra writable folder that covers or lies inside `bin`. While a run is going, another session can read what the run wrote there.
- **Antigravity hosts.** `daily-cloudcode-pa.googleapis.com` and `www.googleapis.com`.

Known limits:

- A here document in `/bin/bash` 3.2 needs a writable current folder; the worktree is one.
- A Codex skill that is a link into another agent's config folder cannot be read. Codex reports it and goes on.
- Codex prints denials for files it can do without: its model cache, shell snapshots, marketplace updates and MCP login locks.

## F. Interaction with existing scoped exceptions

- **Load guard (thirteenth).** Unchanged. It runs in `delegate_env.py`, outside the sandbox, and the process group it watches now holds `srt`, its proxy and the child. The proxy's `%cpu` counts toward the group, which is correct: stopping the group stops the run.
- **Heavy-job gate (fifth).** Unchanged: it is a Claude Code hook in the coordinator. `heavy_run.py` inside a wrapped run needs the heavy-job lock files writable (E3, E6).
- **Quota probe and context probe.** Unchanged: the coordinator runs them, not the delegate. The provider endpoints in E4 are the ones the child's own program reaches.
- **Process snapshot (third).** Unchanged: the dashboard runs it.
- **afk hooks.** A headless child already runs with the afk stop and permission hooks off; nothing changes.
- **Codex posting rule.** Decision B2 replaces "`-s danger-full-access` only for review and posting" with "host sandbox off only inside the shared sandbox" for every Codex run that `delegate_env.py` wraps. Without the shared sandbox, the current rule stays.

## G. `CLAUDE.md` text (approved by the owner, 02/12/2026; lands in the rule pull request)

On 03/12/2026 the owner approved one change to the Policy line: it names the family's session, log and cache folders, as decision B8 does, where it first named only session folders. The same day the owner approved the Failure and Coverage lines as they stand below (decisions B4 and B10); they land with step 2. On 04/12/2026 the owner decided B11; its text is the last sentence of the Policy line. The same day the owner allowed `github.com` for a user who lists it (decision B7); that text is in the Rules it touches line of [Shared sandbox](../rules/exceptions.md#shared-sandbox).

The quotation below is historical. For the 07/12/2026 Antigravity permission rule, see the current **Host sandboxes** line in [Shared sandbox](../rules/exceptions.md#shared-sandbox).

> - Fourteenth scoped exception (owner decision, 02/12/2026; design in `docs/specs/shared-sandbox.md`): the opt-in shared sandbox in `delegate_env.py`.
>   - **Opt-in.** It is off unless the user turned it on in `setup`, with a consent question of its own and a shown preview, recorded as `Shared sandbox: on` in `## Sandbox` of the canonical host config. If that cannot be resolved, it is off.
>   - **Program.** It runs only the sandbox runtime `srt` (npm package `@anthropic-ai/sandbox-runtime`) at the absolute path and version `setup` recorded: owner-checked, not a symlink, not group- or world-writable, and outside every git work tree and every path the policy makes writable. The plugin never installs it. On macOS it also runs the system's `/bin/chmod -h -N` on the one kept file of a run, to clear any access list on it.
>   - **Scope.** It wraps only a child that `delegate_env.py` itself starts, with one policy file the script generates per run in the data root's private state folder from `## Sandbox` and the run's worktree, never from a repository file, and removes after the run.
>   - **Policy.** Writes are limited to the run's worktree, the repository's git common folder (its hooks and config stay denied), the data root's `logs/`, `state/review-posting` and heavy-job lock folder, the run's temporary folder, the family's own session, log and cache folders (settings, hooks, plugins and skills inside its config folder stay denied) and the folders the user listed. Network is limited to `api.github.com`, the family's provider endpoints and the hosts the user listed. No Unix socket, Apple Events or weaker network isolation is allowed. Nothing in the policy may stop work an away lease allows today (owner decision, 04/12/2026), so a run may also open and reach ports on this machine, which includes the user's own local services, and the Antigravity CLI gets a terminal; one small file per family that the Codex and Antigravity programs rewrite at every start (Codex's `installation_id`, Antigravity's `agentapi`) is writable and put back when the run changed it, from a copy kept in the private state folder until the last run of that install ends; Antigravity's program writes that file through a temporary file beside it, so names of the form `.agentapi.<random>.tmp` in that folder are writable too, and the wrapper removes any that a run leaves (owner decision, 25/12/2026), and `gh` reads the system's certificate file instead of macOS's certificate service.
>   - **Host sandboxes.** Inside that policy only, the child runs with its host's own sandbox off (`codex exec --dangerously-bypass-approvals-and-sandbox`, `agy -p` without `--sandbox`, Claude Code's Bash sandbox off). `delegate_env.py` refuses those flags for any run it has not wrapped, and the Antigravity desktop transport is never wrapped.
>   - **Failure.** When `srt` is missing, changed or refuses the policy, the run is refused and one fixed line, naming the cause from a fixed list, says so; while the shared sandbox is on, a covered run never starts without it (owner decision, 03/12/2026, replacing the fallback to the host's own sandbox).
>   - **What it never does.** Apart from that copy, and an owner-only copy of a `--settings` file for a run started without the sandbox, deleted when the run ends, it stores no command text, output or content. It adds no network call of the plugin's own and sends nothing anywhere.
>   - **Off switches.** `FNL_SHARED_SANDBOX=off` disables it. `--remove` in `setup` takes the section out.
>   - **Coverage.** macOS. On Linux, while it is on, a covered run is refused the same way until a recorded Linux run proves the policy there (owner decision, 03/12/2026).
>   - **Privacy.** `PRIVACY.md` (section "Shared sandbox") carries this text.
>   - No code for it lands before this rule is merged.

The "Unsandboxed review and posting" rule in `skills/delegate/references/agents/codex.md` changed in the family argv pull request (part K, step 4) for wrapped runs; without the shared sandbox it stays in force.

## H. `PRIVACY.md` impact

A new section, "Shared sandbox": the plugin writes one policy file per run (the paths of the worktree, the git common folder, data root folders, the run's temporary folder, the family's session, log and cache folders, the read-denied folders, and the user's listed folders and hosts) in its private state folder and deletes it after the run; it records the `srt` path and version in the host config; `srt`'s proxy runs on the user's machine and filters the child's connections by host name; the plugin sends nothing. No usage-metrics field is added. If one is wanted later (for example `sandbox: srt|host` on the dispatch record), it goes through `SCHEMA`.

## I. Setup and Check

- As built: `sandbox_setup.py` (`preview --on`, `preview --remove`, `apply --digest <hex> --yes`, `check`) with the plan, digest, 60-minute expiry and backup of the heavy-job gate's setup, and the path rules of `sandbox_policy.py`, which is copied into the skill. The question stays neutral, as every approval question of `setup` is; the recommendation is said beside it.
- `setup` (delegation section) asks, after the load guard: "Run every delegated agent inside one shared sandbox (`srt`)?", with a preview of `## Sandbox` and of the policy it would generate for the current repository. Recommended answer: on once `srt` is installed and Check passes; off otherwise.
- When on, `setup` finds `srt` on `PATH` (npm puts a link there, so it records the link's target) or takes the path the user names, shows its absolute path and version for confirmation, and refuses a named link, a file others can write, and a path inside a git work tree or a writable folder. It never installs `srt`; it prints the install command for the user to run. npm's global folder is often an `nvm` clone or Homebrew's, which the path rules refuse, so the command installs one exact version into a folder of its own (`npm install --prefix`), and the advice says that the `node` it starts must come from outside such a clone too.
- `setup` shows the Node path and the `desktop.mjs` path of the Antigravity desktop transport and records them after the same yes; with none, desktop runs are refused while the sandbox is on.
- `setup` asks for extra writable folders and hosts as literal absolute folders and host names, never patterns.
- `setup` asks on its own, with neutral choices: "Let delegated runs push to GitHub by themselves?" (decision B7). Only a yes adds `--push` to the preview, which lists `github.com`; `--network github.com` is refused, so a preview that repeats the recorded values after a no takes the host out.
- Check reports: shared sandbox on or off; `srt` found, and whether its version matches; a dry run of the generated policy (`srt --settings <file> -- true`) passes; for each family, its recorded real run or "unverified" (`RECORDED_RUNS` in `sandbox_policy.py`, from E7). `checkup.py` runs no program, so it repeats only the path checks; `sandbox_setup.py check` compares the version and does the dry run. For a Codex install whose `config.toml` links to a place the policy hides and does not re-open, it says so in one fixed line instead of `dry run passed`, without the target, and exits 1.
- `--remove` removes the section and leaves `srt` installed.

## J. Acceptance tests (fake runners, no real load)

Every automated test uses a fake `srt` script and fake family CLIs that record their argv and the names in their environment to a file; none starts a real agent or creates load.

1. Off: with no `## Sandbox` section, a malformed one or `FNL_SHARED_SANDBOX=off`, `delegate_env.py` runs the argv unchanged. An unreadable host config refuses the run, as before this feature.
2. On: the fake `srt` receives `--settings <file> --`, the fixed prefix of part E6 and the original argv; the policy file sits in the private state folder with mode 0600 and is gone after the run.
3. The policy lists the worktree, the git common folder of a scratch repository with a linked worktree, `logs/`, `state/review-posting`, the nine individual heavy-job lock files, the run's temporary folder and the family's session, log and cache folders as writable, with settings, hooks, plugins and skills inside its config folder denied, and `api.github.com` plus the family's endpoints as allowed hosts; nothing from the repository is read into it.
4. A repository file that looks like a policy (`.srt-settings.json`) is ignored.
5. A Codex argv with `--dangerously-bypass-approvals-and-sandbox` is refused (exit 125) when the run is not wrapped.
6. Wrapped or refused: with a missing `srt`, a version mismatch, or a fake `srt` that exits with its config error, nothing starts, the fixed line is printed and the exit code is 125, whatever the argv says about its host's own sandbox. The same holds on a platform without a recorded run.
7. Load guard: with the guard on, it watches the `srt` process group, and a fake load reading over the limit stops that group (the existing deterministic signals, no real CPU load).
8. `setup` refuses an `srt` path that is a symlink, group- or world-writable, inside a git work tree or inside an extra writable folder.
9. The `ended` ledger line is unchanged.
10. Manual, recorded once per family on macOS before release (not in CI): a real wrapped run commits in a linked worktree, posts one review comment through `gh`, reads `os.getloadavg()`, and is refused a connection to a host not on the list.

## K. Pull request plan

This spec (docs only) records the settled decisions. The work then lands in this order:

1. **Rule** (`CLAUDE.md` text from part G, `PRIVACY.md` section from part H, the index row): code and security review; no code. Nothing below lands before it merges.
2. **Policy builder and wrapper** (`delegate_env.py`, a new `sandbox_policy.py`, tests 1 to 7 and 9): code and security review.
3. **Setup and Check** (the `setup` question, the `srt` path check, Check rows, test 8, help pages, `skills/setup/references/check.md`, an `upgrades.json` note): code, security and docs review. It also records the Antigravity desktop command (owner decision, 03/12/2026): `setup` shows the absolute Node path and desktop script, the user confirms them, and only that exact command, with no launch wrapper before it, may start outside `srt`. `setup` must not offer to turn the shared sandbox on before that exists.
4. **Family argv** (`skills/delegate/references/agents/*.md`, the Codex posting rule, `host-template.md`): code and security review (instruction files), after manual test 10 passes for that family (E7). One pull request carries all three, because they share the same code.
5. **Pushing** (owner decision, 04/12/2026): first the rule text of decision B7, then the policy, setup question, `PRIVACY.md`, help pages and tests in a second pull request, with a recorded real push from a wrapped run (E7).

## L. Out of scope

- The Antigravity desktop transport reporting `app_missing` while the app runs: a separate bug in the `agybird` runner's app detection.
- Sandboxing the coordinator's own session.
- Inspecting or rewriting traffic (`srt`'s TLS termination and request filter).
- Windows.
