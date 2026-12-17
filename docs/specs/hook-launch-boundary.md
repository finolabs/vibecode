# Hook launch boundary

Status: implemented; Claude Code command hooks use direct launch. Auto-gate launch and fail-open checks were recorded on headless Claude Code 2.1.346 on 13 December 2026. Code Mode remains unverified.

## Contract

The host connects raw event JSON to stdin before plugin code runs. A script's consent check or decision rule cannot protect that input from a program the host starts first. On Claude Code, every command hook must use direct spawn, trusted absolute paths and explicit continuation on failure. This applies to observations and startup reminders as well as gates. An intentional structured denial still takes effect.

The owner decision of 09 December 2026 retains existing shell launches on hosts without a documented direct-exec command hook, including the Codex compaction nudge. These exceptions do not establish the Claude Code launch guarantee or authorize a new tool-input hook on those hosts.

## Host contracts

**Claude Code.** The host added command-hook exec form in v2.1.139. The presence of an `args` array selects it. The host substitutes the plugin-root placeholder in individual arguments and spawns the executable directly. With no array it interprets a command string in a shell. The documented `CLAUDE_CODE_SHELL_PREFIX` wraps shell commands, including hooks, and excludes exec-form and PowerShell hooks. Project and project-local settings can provide `env` after workspace trust, or at startup in noninteractive `-p` mode. Some variables are restricted by scope. The project may also influence executable lookup via `PATH` when a hook names a bare program. Exec form with absolute paths addresses those two launch paths. It does not isolate the entire inherited process environment or prevent separately configured project hooks. Read 09 December 2026. [Changelog](https://code.claude.com/docs/en/changelog), [hooks](https://code.claude.com/docs/en/hooks#exec-form-and-shell-form), [shell prefix](https://code.claude.com/docs/en/env-vars#claude_code_shell_prefix), [settings scopes](https://code.claude.com/docs/en/settings), [env setting](https://code.claude.com/docs/en/settings-reference#env).

On most events, command-hook failures and timeouts continue by default. Code Mode can refuse a timed-out PreToolUse call after code has run, including a later call outside code. On v2.1.329 and later, explicit `onFailure: "continue"` returns both timeout and other failures to normal permission checks. The field requires v2.1.295 or later. Exit 2 or a valid structured refusal is a deliberate decision. Async handlers cannot deny, and the host does not enforce their per-hook timeout once running. Read 09 December 2026. [Failure semantics](https://code.claude.com/docs/en/hooks#block-the-action-when-a-hook-fails), [Code Mode](https://code.claude.com/docs/en/code-mode#tool-call-refused-by-a-hook).

Since v2.1.314, a Bash-only PreToolUse or PermissionRequest matcher also receives Monitor shell commands **as Bash**. A guard on `tool_name` alone cannot distinguish them in that form. Including Monitor explicitly delivers its native input. The heavy-job group uses `Bash|Monitor` and only `tool_name == "Bash"` reaches classification. PostToolUse's Bash matcher does not select Monitor. The separate permission hook matches all tools and receives native input. Read 09 December 2026. [Monitor matching](https://code.claude.com/docs/en/hooks#match-monitor-commands).

**Codex.** The public hook handler schema takes a command string and an optional Windows command string, with no direct-exec argv. The runner passes the line to a shell. For synchronous blocking-capable events, failure policy defaults to continue and can be set explicitly to continue or block. A timeout is a handler failure. Shell-like tools can share the canonical hook name Bash. Matcher aliases need not equal the name in stdin. The exact originating tool behind a canonical Bash name, project influence over shell settings and effective behavior on each supported version remain unverified. The public guide was unavailable over HTTP (CONNECT 403). Read the pinned host schema and implementation on 09 December 2026. [Guide](https://learn.chatgpt.com/docs/hooks), [handler schema](https://github.com/openai/codex/blob/0078bdfe14582e0648eafc0fdf27b0d968d5cfb1/codex-rs/protocol/src/hooks.rs), [runner](https://github.com/openai/codex/blob/0078bdfe14582e0648eafc0fdf27b0d968d5cfb1/codex-rs/hooks/src/engine/command_runner.rs), [tool names](https://github.com/openai/codex/blob/0078bdfe14582e0648eafc0fdf27b0d968d5cfb1/codex-rs/core/src/tools/hook_names.rs).

**Antigravity.** The plugin's two installers emit command strings. The recorded host contract describes user hook groups, event-specific matchers and JSON output. The vendor page could not be read on 09 December 2026 (HTTP CONNECT 403). No direct-exec form is documented in the available evidence. Project influence on launch, failure and timeout decisions, an explicit continue setting, and matcher aliases remain unverified. [Vendor hooks guide](https://antigravity.google/docs/hooks), [prior contract and its limits](compaction-stop.md).

## Inventory

Each row is a separately registered handler. “All” means no matcher. Input lists the fields used by the handler. The launcher receives the host's full stdin even where the handler uses no fields. Metrics handlers decode capped event JSON only after checking consent. Each manifest points to its own host configuration. There is no shared `hooks/` configuration and the Antigravity manifest declares no hooks.

### Claude Code

All rows use exec form. The original handlers used shell form and `python3` through `PATH`. The host spawns the plugin-owned launcher by absolute path and passes the Python script as a separate absolute path argument. Its shebang fixes the shell to `/bin/sh -p`. A launcher invoked without arguments exits silently. The launcher uses the run-name spec's interpreter order: `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`. It skips the system stub on macOS without Command Line Tools. The selected interpreter receives `-I`. Missing interpreter or target yields no decision. Manifest paths use the host's plugin-root substitution. The installer writes literal paths under its verified plugin root and refuses an install path containing a host path placeholder. Rerun the existing setup preview and apply flow to replace an older installed heavy-job group.

| Event | Matcher | Script | Event input used |
| --- | --- | --- | --- |
| SessionStart | startup, resume, clear, compact | session_start.py --output-cut-health | Session ID and source for context and handover |
| SessionStart | startup | update_check.py | None |
| SessionStart | All | metrics_hook.py | Event, session ID, cwd, source |
| SessionStart | All | proof_nudge.py start | Session ID |
| PostToolUse | Skill, Agent, Edit, Write, NotebookEdit, Bash | metrics_hook.py | Event, session ID, cwd, tool name, skill or agent name, or Bash command |
| PostToolUse | Bash | merge_notice_hook.py | Event, tool name, command, success from tool response, cwd |
| PostToolUse and PostToolUseFailure | Write, Edit, MultiEdit, NotebookEdit | auto_gate_hook.py | Tool-use ID, session and actor, file-tool input and successful replace-all Edit response for Markdown accounting |
| PostToolUse | Bash, Read, WebFetch, MCP tools | output_cut_hook.py | Event, tool name, tool input, tool response, session ID and cwd |
| UserPromptSubmit | All | metrics_hook.py | Event, session ID, cwd, prompt for a typed skill |
| UserPromptSubmit | All | quota_turn_hook.py | Event, prompt prefix and command tags, session ID, prompt ID, optional source and agent ID |
| UserPromptSubmit | All | open_dispatch_nudge.py | Session ID |
| UserPromptSubmit | All | compact_nudge.py | Session ID, cwd, transcript path to recent model and usage fields |
| Stop | All | metrics_hook.py | Event, session ID, cwd |
| Stop | All | proof_nudge.py | Session ID, stop-hook-active flag, cwd |
| Stop | All | afk_stop_hook.py | Event, session ID, cwd, stop-hook-active flag |
| PermissionRequest | All | afk_permit_hook.py | Event, tool name, tool input and cwd for lease command recognition and request digest |
| PreCompact | All | precompact.py | None |
| PreToolUse | Write, Edit, MultiEdit, NotebookEdit, Bash, Monitor | auto_gate_hook.py | Tool name, cwd and command only for Bash. Monitor makes no decision. |
| PreToolUse | AskUserQuestion | away_gate_hook.py | Tool name |
| PreToolUse | Bash, Monitor | run_name_gate.py | Tool name, then command and description only for Bash. Monitor makes no decision. |
| StopFailure | All | quota_limit_hook.py | Error category |
| PreToolUse (installed by heavy_gate_setup.py) | Bash or Monitor | heavy_gate_hook.py | Tool name, then command only for Bash |

The run-name gate is specified in [Run names](run-names.md). From 0.4.1 its handler uses the same launch, native tool identity and failure settings. Its live checks on the host stay open, as listed in that spec.

### Codex

All seven entries in `.codex-plugin/hooks.json` retain **shell launch: host has no exec form**. Each resolves `python3` through `PATH`, passes `-I`, and uses the plugin-root environment path. No registered Codex handler issues a tool denial.

| Event | Matcher | Script | Event input used |
| --- | --- | --- | --- |
| SessionStart | startup | update_check.py | None |
| SessionStart | All | metrics_hook.py | Event, session ID, cwd, source |
| SessionStart | All | session_start.py | Session ID and source |
| PostToolUse | Bash, apply_patch, Edit, Write | metrics_hook.py | Event, session ID, cwd, tool name, command string or argv for Bash |
| Stop | All | metrics_hook.py | Event, session ID, cwd |
| PreCompact | All | precompact.py | None |
| UserPromptSubmit | All | compact_nudge.py | Session ID, transcript path to latest token count and context window |

### Antigravity

These optional user hook groups retain shell launch. Each resolves `python3` through `PATH` and passes `-I` and the installed script's absolute path. No safe alternative was verified.

| Installer | Event | Matcher | Script | Event input used |
| --- | --- | --- | --- | --- |
| refresh.py antigravity-hook | SessionStart | All | metrics_hook.py | Conversation ID and first workspace path |
| refresh.py antigravity-hook | PostToolUse | run_command, write_to_file, replace_file_content, multi_replace_file_content | metrics_hook.py | Conversation ID, first workspace path, toolCall name and shell command argument |
| compact_stop_setup.py | PreInvocation | All | compact_stop_hook.py | Invocation number, conversation ID, transcript path for a regular-file size check |

## Live acceptance still unverified

Use disposable accounts and synthetic events on each supported host version. On Claude Code, confirm a benign marker-only shell prefix is active on a control, absent on plugin hook launches, and that the installed gate receives distinct Bash and Monitor identities. Compare a qualifying Bash command and a Monitor command of the same shape. Only Bash may receive a denial. Check normal and Code Mode with a missing script, a timeout and malformed output. Each must leave a permitted read available. Earlier host versions that cannot honor exec form and continuation are outside this contract. Do not enable these hooks there. Also exercise a normal denial, an async metric and a synchronous reminder. On Codex and Antigravity, verify which project settings can affect a pre-stdin launch, capture only fixed tool identity fields from synthetic events, and check default and explicit failure behavior against the installed schema. No live account checks are part of the repository tests.
