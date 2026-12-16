# Agent contracts

What every delegate dispatch shares, whichever agent coordinates; each family's own contract is in its file under `agents/` (index below). Exact paths, wrappers and allow-rules for this machine live in the host config (see `SKILL.md`); recheck flags with each CLI's `--help`, since they change between versions.

By agent judgment, dispatch only families recorded present in the `agents` area of the canonical machine settings (`settings.json` once converted, else `## Agents on this machine` in `host.md`), as `SKILL.md` "Route" says. A missing inventory keeps previous routing behavior and suggests `/setup scan`; recorded presence never grants reachability, model access or permissions.

Only the coordinator's exact install is its own host. A different install of the same family is a dispatch. Run `ledger.py start --agent <family> --install <label> --model <model>` with the picked values and other dispatch fields, then launch it through `delegate_env.py`. See [Route](route.md) for how the picker marks `self`.

Common to every headless dispatch: first lint the saved brief with `brief_check.py` from `handoff` (a required dependency for dispatch). Set `umask 077`; create `.finolabs/logs/` with `mkdir -p -m 700` before log redirection. `ledger.py start --details` creates the main checkout's folder for its `log:` stem and prints no `log:` line when that folder is not private. `delegate_env.py` checks the folder its stdout goes to, else creates/checks this checkout's, through `log_scan.py` and refuses an existing wider mode before starting the agent. Then run it in the background from the task's worktree, pass the brief from its file, close stdin (`delegate_env.py` gives the child `/dev/null` itself, except a brief file redirected to an Antigravity run (script); a command run without it needs `< /dev/null`, or `codex exec` waits for an end of input that never comes), pass `--hard-cap-minutes <minutes>` to the wrapper, and write the log and final message into the logs folder (`.finolabs/logs/`).

For Claude Code, Codex, Antigravity and ZCode dispatches, start the wrapper arguments with `--family <family> --dispatch-id <id>` and use the recorded executable. `delegate_env.py` requires an unused start for the headless agent and install. It checks the model for every runner that takes one. The wrapper is called only by these dispatch forms, never by a hook. Quota and context probes start their own commands, not this wrapper. `run_env.py` builds only
`PATH`, `HOME`, `LANG`, `TMPDIR`, `FNL_DISPATCH_ID` and the canonical host section's approved names.
For a second Claude install, pass `--claude-config-dir <absolute folder>` before `--`, and for a second
Codex install `--codex-home <absolute folder>` (sets `CODEX_HOME`); the form chooses that value explicitly,
using the folder registered for the routed install in host config. Any named shim must agree with the folder. Use the named shim when no folder is registered. Use the legacy inherited dispatch id for a shim or shell function without a recorded executable. Setup grants rules only for the direct recorded Codex and Antigravity programs. `brief_check.py <brief>` must succeed before any form starts.
Use `log_scan.py show --full <log>` to read results; never read a raw log first (advisory, agent judgment).

**Residual risk:** HOME stays, so readable credential files, other agents' config, the plugin data root
and keychain-backed helpers remain reachable. The report says: "Protection is environment-only;
interactive, desktop-app and in-session subagents are not covered." Private HOME awaits the owner's decision.
A sandbox hiding those paths is stronger; do not create a private HOME here.

## Per-family contracts

Each family's headless form, read-only mode, end of run, quota and outcome mapping live in its own file. Read only the file of the family the route picked:

- Claude Code: [agents/claude-code.md](agents/claude-code.md)
- Codex: [agents/codex.md](agents/codex.md)
- Antigravity: [agents/antigravity.md](agents/antigravity.md)
- ZCode: [agents/zcode.md](agents/zcode.md)

## When an agent coordinates

The coordinator's own sandbox decides which delegates it can reach. Each delegate CLI needs network access and its own state and credential folders, which it reads by itself; the coordinator never reads them.

- **Claude Code coordinating**: Bash runs `codex exec`, the `agybird` runner and its `agy -p` fallback under the session's permission rules; allow the exact command prefixes. The `agybird` desktop transport also needs Accessibility granted to the app that runs the coordinator (macOS only).
- **Codex coordinating**: the default `workspace-write` sandbox has no network and cannot reach other CLIs' home folders. Reaching `claude -p`, `agy -p` or the `agybird` desktop runner (which needs `osascript` and the Accessibility grant) needs a sandbox the user has configured for it; without one, those delegates are unavailable. Codex's own subagents inherit its sandbox.
- **Antigravity coordinating**: allow `command(claude -p)` and `command(codex exec)` in the allow-rules and run without `--sandbox`; otherwise those calls are soft-denied. Both widen what Antigravity may run, so they need the user's approval and belong in the host config.

A delegate the coordinator cannot reach is **unavailable** for routing; record it in the host config rather than retrying it on each task.

## In-session subagents

Every host has its own subagents (Claude Code's Agent tool, Codex agents, Antigravity agents). Use them for advisors, committee members and read-only lookups, whose results come back into the coordinator's turn. Keep implementation ownership with background runners because a subagent's state disappears with the turn. A subagent follows the host write policy unless the Claude Code gate sees an open implementation dispatch on that branch with `--agent subagent`. Under Delegation mode `auto`, research or investigation that reads many files goes to a headless run of another family (`--kind advisor`) when one has quota, not to an in-session subagent of your own family (advisory, agent judgment).

`delegate_env.py --claude-config-dir` and `--codex-home` accept only an absolute user-owned directory with no `..` or
symlink components, no group/world write permission and no git work tree at it or an ancestor, matching
the quota probe's directory checks. Refusal (including parsing) exits 125; child exit 2 stays 2.
Other child codes pass through except 125 and signal termination, which map to 1 to keep refusal distinct.
