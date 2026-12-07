# Run names: the label a delegated run carries, enforced

Status: accepted; owner decision 07/12/2026. This pull request records the rule (the fifteenth scoped exception in `CLAUDE.md`, the eighth that may deny), this spec and the `PRIVACY.md` section "Run-name gate". No code lands before it is merged; parts A to C are the scope of the code pull request.

## Why

A delegated run must carry the label `ledger.py start` builds (`<runner>: <project> <scope> <activity>`, for example `codex sol: demo PR 7 code review`) in three places: the host's name field, the run's own name flag and its log file names (`tidy` `references/titles.md`; `delegate` `references/loop.md` step 4). Without it a task list, a process view or a log folder cannot tell which model runs what. The rule was advisory (agent judgment), and a coordinator skipped it: its background Bash calls carried free-form descriptions and its logs generic names. The owner decided on 07/12/2026 to enforce it in the scripts and with one new hook that may deny.

## Owner decision (07/12/2026)

- `ledger.py start` prints everything the coordinator needs on stdout: the id, the label, a slug and the log prefix.
- `delegate_env.py` puts the label into the `claude -p` name flag itself.
- On Claude Code, a `PreToolUse` hook denies a dispatch whose Bash `description` or stdout log name does not match the ledger record. On by default, off with `FNL_RUN_NAME_GATE=off`.
- Codex and Antigravity coordinators are not covered by the hook; parts A and B still apply to every coordinator.

## A. `ledger.py start` output

After the id, which stays the first line of stdout, `start` prints three more lines on stdout:

```text
d20261207-101500-a1b2
label: codex sol: demo PR 7 code review
slug: pr-7-code-review
log: /abs/main-checkout/.finolabs/logs/d20261207-101500-a1b2-pr-7-code-review
```

- `label:` is `run_label(agent, model, project, task)`, unchanged. The existing stderr `label:` line stays for compatibility.
- `slug:` is derived from `--task`: lowercased, every run of characters outside `a-z0-9` replaced by one `-`, leading and trailing `-` removed, cut to 40 characters and stripped of a trailing `-` again; an empty result becomes `run`. It is ASCII only, as `tidy` "Titles" requires.
- `log:` is the prefix for the run's files: `<prefix>.json`, `<prefix>.err` and `<prefix>.log`. The folder is the main checkout's `.finolabs/logs/`, the run-log folder `log_scan.run_log_folders` already accepts (resolved from `--checkout`, else the working folder, through git's common dir). When no main checkout resolves, `start` prints no `log:` line; the gate's log check does not need the folder (part C).
- The start record gains one field, `slug`, so the gate can rebuild the label and the log file name from the record alone. No path is stored in the ledger.
- Consumers: every caller that takes the whole of `start`'s stdout as the id (tests, docs and scripts) is traced and made to take the first line. `references/loop.md` step 4 and `host-template.md` change from "copy the stderr label" to "copy the `label:` and `log:` lines", and the headless templates write the printed prefix literally in their redirects.

## B. `delegate_env.py` name flag

- Applies when `FNL_DISPATCH_ID` holds a well-formed id (`d<YYYYMMDD>-<HHMMSS>-<4 hex>`) with an open start record (a `start` line and no `finish` or `ended` line for that id) and the child is a `claude -p` run (`--family claude`, after the hard-cap wrapper the executable's base name is `claude` and `-p` or `--print` is present).
- With no `-n` or `--name` in the child's argv, it inserts the two words `-n` and `<label>` right after the executable, before every other argument.
- With `-n`/`--name` already present and equal to the label, it leaves the argv as is. With a different value, it refuses the run before starting anything, with one fixed line (`delegate_env: refused: the run name differs from the ledger label`), exit 64, and records no `ended` line.
- Without a valid id, an open record or a readable ledger, it changes nothing (the run starts as today).
- Codex and Antigravity have no name flag; nothing changes for them. The shared sandbox wraps the argv after this insertion.

## C. The run-name gate (Claude Code only)

A `PreToolUse` hook on the `Bash` tool, in its own group of the Claude Code manifest (`python3 -I scripts/run_name_gate.py; exit 0`), never in the metrics group. On by default; `FNL_RUN_NAME_GATE=off` disables it.

### When it denies

It may deny one Bash call only when all of these hold:

1. The hook input's `tool_input.command` holds exactly one distinct `FNL_DISPATCH_ID=<id>` assignment (the value bare or in one pair of quotes) with a well-formed id.
2. The command runs `delegate_env.py`: a word whose base name is `delegate_env.py`, outside quotes.
3. The ledger holds an open start record for that id (as in part B).
4. Either the call's `tool_input.description` is not exactly the label rebuilt from that record (`run_label` of its `agent`, `model`, `project` and `task`), a missing description included; or the record has a `slug` and the command's stdout redirect target fails the log check: its parent folder must end in `.finolabs/logs` and its base name must start with `<id>-<slug>` (the last two parts of the printed `log:` prefix, so the gate needs no checkout path).

The stdout redirect target is the word after the last `>` or `>>` (or `1>`, `1>>`, `&>`) outside quotes, with one pair of surrounding quotes removed; `2>`, a duplication such as `2>&1` or `>&2`, and `<` are not stdout redirects. A target that holds `$`, `` ` ``, `~` or `*` cannot be compared with certainty, so the log check passes. A command with no stdout redirect fails the log check, because the run then has no log file to name. A start record without `slug` (written before the code pull request) gets the description check only.

### What it never does

- The command is matched in memory only. Its text is never stored, logged, printed or sent; the denial holds no part of it.
- It never edits or runs the command, never denies another tool, a prompt, a session start or the user's own stop, records no metrics event and sends nothing anywhere.

### The denial

One fixed message followed by the expected label and log file name, both built from ledger fields:

```text
Run-name gate: a delegated run must carry its ledger label as the Bash description and write its log under the ledger log prefix (delegate references/loop.md step 4). Expected description: <label>. Expected log: .finolabs/logs/<id>-<slug>.
```

When the record has no `slug` the last sentence is left out.

### What it reads and stores

- From the hook input: only `tool_name`, `tool_input.command` and `tool_input.description`.
- From the ledger (`<data root>/ledger.jsonl`, the canonical data root, opened no-follow, at most its last 4 MiB): only the records of that one id, and from the start record only `agent`, `model`, `project`, `task` and `slug`. No repository file, no git metadata and no other ledger record is read.
- It stores nothing and writes no file.

### Failure rule

It allows on any error, a missing, unreadable or oversized ledger, an unresolved data root, an unknown or closed id, malformed hook input, a command it cannot classify with certainty (an unclosed quote, two different ids, an id that is not well formed) and every tool other than `Bash`. It always exits 0.

### Coverage

Claude Code coordinators only. It does not cover Codex or Antigravity coordinators, a run started by another tool, or a run whose command does not name `delegate_env.py`; those rely on parts A and B and on agent judgment.

## Tests to write with the code

- `ledger.py start`: stdout holds the id, then `label:`, `slug:` and `log:` lines; stderr keeps `label:`; slug derivation (mixed case, punctuation, Vietnamese letters, over 40 characters, empty); no `log:` line outside a checkout; the record carries `slug` and no path.
- `delegate_env.py`: `-n "<label>"` inserted for `claude -p` without a name; an equal `-n` kept; a different `-n` or `--name` refused with the fixed line and exit 64; no change for Codex, Antigravity, a missing or malformed id, a closed record or an unreadable ledger.
- Gate, synthetic payloads in-process with a synthetic ledger: denied for a wrong description, a missing description, a wrong log name, a log outside a `.finolabs/logs` folder and no redirect; allowed for the matching description and target, a target with `$`, a closed or unknown id, two ids, an unclosed quote, a command without `delegate_env.py`, another tool, `FNL_RUN_NAME_GATE=off`, a missing ledger and malformed input. The denial holds the fixed text, label and log name and nothing from the command; the hook writes no file and exits 0 on every path.
- Manifest: the hook sits in its own group, not in the metrics group, Claude Code manifest only.

## Code pull request scope

Parts A to C with their tests; the hook entry in `.claude-plugin/plugin.json` (or its hooks file); `references/loop.md` step 4, `host-template.md`, `agents/claude-code.md` and `tidy` `references/titles.md` updated to the printed lines; `skills/setup/references/check.md` and the help references for the new hook; `CHANGELOG.md`. `PRIVACY.md` already carries the text from this pull request.

## Unverified

- Whether Claude Code passes `description` to `PreToolUse` for every Bash call, background ones included; a call without it is denied, so a host that drops the field would deny every dispatch until `FNL_RUN_NAME_GATE=off`.
