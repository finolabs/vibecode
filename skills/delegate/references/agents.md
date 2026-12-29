# Agent contracts

These rules apply to every family. Host config holds exact paths, wrappers and allow-rules (see `SKILL.md`). Recheck flags with each CLI's `--help`.

Dispatch only families recorded present in machine settings (`agents` in converted `settings.json`, else `## Agents on this machine` in `host.md`), per `SKILL.md` "Route" (agent judgment). With no inventory, keep prior routing and suggest `/setup scan`. Presence grants no reach, model access or permission.

Only the coordinator's exact install is its own host. A different install of the same family is a dispatch. Run `ledger.py start --agent <family> --install <label> --model <model>` with the picked values and other dispatch fields, then launch it through `delegate_env.py`. See [Route](route.md) for how the picker marks `self`.

First lint the saved brief with `brief_check.py` from `handoff`. Run `ledger.py start --details` and use its id and label. It prepares the main checkout's private log folder and prints its stem after `log: `; a missing stem blocks this form. Use the absolute wrapper and brief paths. The wrapper reads the brief as a single `{brief}` argument, closes the child's stdin, and exclusively opens stdout and stderr from the ledger stem.

In the host's background mode, use the family command as the whole Bash call or follow `cd <worktree> &&` with it. Before the call, resolve any paths and optional flags. Use no shell variable, substitution, redirect or `umask`, because the Claude Code dispatch permission rule matches only this form.

For Claude Code, Codex, Antigravity and ZCode dispatches, start the wrapper arguments with `--family <family> --dispatch-id <id>` and use the command name (`claude`, `codex` or `agy`). ZCode uses its recorded executable. `delegate_env.py` requires an unused start for the headless agent and install. It checks the model for every runner that takes one. The wrapper is called only by these dispatch forms, never by a hook. Quota and context probes start their own commands, not this wrapper. `run_env.py` builds only
`PATH`, `HOME`, `LANG`, `TMPDIR`, `USER`, `LOGNAME`, `FNL_DISPATCH_ID` and the canonical host section's approved names.
For a second Claude install, pass `--claude-config-dir <absolute folder>` before `--`, and for a second
Codex install `--codex-home <absolute folder>` (sets `CODEX_HOME`); the form chooses that value explicitly,
using the folder registered for the routed install in host config. Any named shim must agree with the folder. A shim or shell function without a registered direct install keeps its existing launcher and permission flow. Setup grants rules only for the direct recorded Codex and Antigravity programs. `brief_check.py <brief>` must succeed before any form starts.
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

A delegate outside the coordinator's reach is **unavailable** for routing. Record it in host config to avoid per-task retries.

**Claude Code auto mode denial.** Finish the dispatch with `ledger.py finish <id> --outcome needs-permission --cause permission`. Do not retry in another form, through a script, another session or another family. Ask the owner once in this session: “May I launch <agent> with <flag> through `delegate_env.py` for the remaining tasks in this session?” Use the actual agent and flag and state any narrower duration. Approval elsewhere does not carry over. Point to the dispatch permissions and auto mode rule in `/setup delegation` as the lasting fix; auto mode can still deny a launch. Advisory (agent judgment); the host enforces the denial.

## In-session subagents

Use in-session subagents for advice, committee work and read-only lookups, with results returned to the coordinator's turn. The host owns the result. When `review_route.py` selects a host subagent, record the review before launching it. Route implementation to an implementation runner. In `auto`, route broad research or investigation that reads many files to a headless run of another family (`--kind advisor`) when it has quota (advisory, agent judgment).

`delegate_env.py --claude-config-dir` and `--codex-home` accept only an absolute user-owned directory with no `..` or
symlink components, no group/world write permission and no git work tree at it or an ancestor, matching
the quota probe's directory checks. Refusal (including parsing) exits 125; child exit 2 stays 2.
Other child codes pass through except 125 and signal termination, which map to 1 to keep refusal distinct.
