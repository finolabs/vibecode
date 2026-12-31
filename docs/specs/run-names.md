# Run names: the label a delegated run carries, enforced

Status: implemented; introduced in 0.4.1, with the label and plain background command guidance updated for 0.4.4 (owner decision, 26/12/2026). The host checks under "Verify on the host before shipping" remain open. Migration of saved host configs was deferred on 15/12/2026 (part D).

## Why

A delegated run uses `<shape> <model>: <task> · <install> · <project>`, for example `▣ sol: PR 7 code review · primary · demo`, in the host's name field and the run's name flag where supported. The shape and task appear first so they fit in a short task list. Use the ASCII slug for log file names.

## Owner decision (07/12/2026)

- `ledger.py start` gives the coordinator everything it needs: the id, the label, a slug and the log prefix.
- `delegate_env.py` puts the label into the `claude -p` name flag itself.
- On Claude Code, a `PreToolUse` hook denies a dispatch whose Bash `description` or stdout log name does not match the ledger record. On by default, off with `FNL_RUN_NAME_GATE=off`.
- Codex and Antigravity coordinators are not covered by the hook; parts A and B still apply to every coordinator.

## A. `ledger.py start` output

Stdout stays the id alone by default: tests and callers take its whole value as the id (`tests/test_ledger.py`, `tests/test_ledger_worktree_clean.py`, and callers outside this repository that cannot be traced). A new option, `--details`, prints three more lines after the id:

```text
d20261207-101500-a1b2
label: ▣ sol: PR 7 code review · primary · demo
slug: pr-7-code-review
log: /abs/main-checkout/.finolabs/logs/d20261207-101500-a1b2-pr-7-code-review
```

- Without `--details` stdout contains only the id. Stderr includes `label:` in both modes.
- `label:` is built from the start record, including its install when present. The task contains the work or role. When there is no short model name, the label uses the family word.

| Family | Models in order of increasing fill | Unknown model or gateway |
|---|---|---|
| Claude | ○ haiku, ◔ sonnet, ◑ opus, ◕ fable, ● mythos | ◌ |
| Codex | □ luna, ▤ terra, ▣ sol, ■ astra | ▢ |
| Antigravity | △ hydrogen, ◬ helium, ◮ neon, ▲ carbon | ▽ |
| ZCode | ◆ for the default route | ◇ |

`run_names.py` fixes the single-color text shapes. A new model uses the unknown shape for its family.

- `slug:` is derived from `--task`: lowercased, every run of characters outside `a-z0-9` replaced by one `-`, leading and trailing `-` removed, cut to 40 characters and stripped of a trailing `-` again; an empty result becomes `run`. It is ASCII only, as `tidy` "Titles" requires.
- `log:` is the stem of the run's files. The stdout file is `<stem>.json` for a Claude Code, Antigravity or ZCode run with JSON output and `<stem>.log` for any other run; stderr goes to `<stem>.err` or follows stdout with `2>&1`. The folder is the main checkout's `.finolabs/logs/` (resolved from `--checkout`, else the working folder, through git's common dir), one of the folders `log_scan.run_log_folders` accepts. When no main checkout resolves, or that folder cannot be created or fails the private folder checks `delegate_env.py` applies, `start --details` prints no `log:` line and records `log: false`. Every start prepares this folder for `--save-log` and warns when it cannot; a folder open to other users is reported with its `chmod 700` command and keeps its mode. `delegate_env.py` checks the folder that holds its stdout file when it is one of these run-log folders, else this checkout's, as before.
- The start record gains two fields: `slug`, and `log`, a boolean that is true only for a `start --details` whose log stem passed the folder check, so a `log:` line was printed, and when the canonical host config records the readiness line of part D. A start without `--details` records `log: false`. No path is stored in the ledger.
- Docs and templates: `references/loop.md` step 4, `host-template.md` and `agents/claude-code.md` change from "copy the stderr label" to "run `start --details` and copy the `label:` and `log:` lines", and every headless form writes the printed stem literally in its stdout redirect (`> "<log stem>.json"`), never through a shell variable, so the gate can compare it.

Plain background commands start with a single English role verb, then the distinguishing words first in the user's language, without a shape. See the examples in `tidy` `references/titles.md`. The session-start rules carry this advisory guidance.

## B. `delegate_env.py` name flag

- Applies when `FNL_DISPATCH_ID` holds a well-formed id (`d<YYYYMMDD>-<HHMMSS>-<4 hex>`) with an open start record (a `start` line and no `finish` or `ended` line for that id), `--family claude`, and the child, after the wrapper delimiter (and any legacy timer), is one of these launch forms:
  1. Direct: the executable's base name is `claude`.
  2. Declared program: the executable's base name equals a `claude<suffix>` command declared in `## Assignment matrix` of the canonical host config (for example `claudealt`).
  3. Declared shell function: exactly `<absolute zsh> -ic '<name> "$@"' <name> <arguments>`, the form `agents/claude-code.md` prescribes, where `<name>` is a declared `claude<suffix>` command.
- The Claude arguments are the words after the executable (forms 1 and 2) or after the repeated `<name>` (form 3). They are read only up to the first `--`, with a fixed table of the options that take a value (`--model`, `--effort`, `--output-format`, `--max-turns`, `--max-budget-usd`, `--allowedTools`, `--permission-mode`, `--settings`, `-n`, `--name`, and the others the code pull request lists from `claude --help`); the word after such an option is its value and is never read as a flag, and the prompt is one positional word. `-p` or `--print` must be present as a flag. An option outside the table means the arguments cannot be read with certainty, and nothing changes. Any word that starts with `-` and is not in the table counts as such an option, in every form (`--unknown=value with spaces` included), and options are classified before the prompt is counted, so a prompt that starts with `-` also changes nothing.
- With no `-n`, `--name` or `--name=<value>`, it inserts the two words `-n` and `<label>` at the start of the Claude arguments (in form 3, right after the repeated `<name>`, so they become the function's first arguments).
- With a name already present and equal to the label, it leaves the argv as is. With a different value, it refuses the run before starting anything, with one fixed line (`delegate_env: refused: the run name differs from the ledger label`), exit 64, and records no `ended` line unless the run's log files already exist ([ledger-evidence.md](ledger-evidence.md) part B).
- Any other launch form (an undeclared command, another wrapper, a function form that differs by one word) changes nothing and keeps the manual naming contract: the coordinator passes `-n "<label>"` itself (agent judgment, advisory). The gate still checks its description and log name.
- Without a valid id, an open record, a readable ledger or a readable host config (for forms 2 and 3), it changes nothing (the run starts as today).
- Codex and Antigravity have no name flag; nothing changes for them. The shared sandbox wraps the argv after this insertion.

## C. The run-name gate (Claude Code only)

A `PreToolUse` hook on the `Bash` tool, in its own group of the Claude Code manifest, never in the metrics group. On by default; `FNL_RUN_NAME_GATE=off` disables it.

### Launch

- Use the shared [hook launch boundary](hook-launch-boundary.md). Pass the plugin-root path to `scripts/run_name_gate.py` as a separate argument. The launcher selects an isolated Python from the fixed absolute interpreter list.
- Set `onFailure` to `continue`. Include Monitor in the matcher to preserve the native tool name and return no decision unless the input names Bash. Enable the gate only on hosts with this launch boundary.
- At start the script checks that its own real path lies inside the real path of `CLAUDE_PLUGIN_ROOT`; otherwise it exits with no decision.

### When it denies

For a direct dispatch it may deny one Bash call only when all of these hold:

1. The hook input's `tool_input.command` parses within the grammar below and holds exactly one dispatch: one simple command that runs `delegate_env.py`.
2. The dispatch carries one well-formed literal id under the grammar below.
3. The ledger holds an open start record for that id (as in part B).
4. `tool_input.description` is present and is a string.
5. Either the description is not exactly the label rebuilt from that record (part A); or the record has `slug` and `log: true`, and the dispatch's effective stdout fails the log check below.

- **Through a script.** The gate may also deny one background Bash call that holds no `delegate_env.py` dispatch, when all of these hold: one of its commands runs a shell script (`bash`, `sh` or `zsh` with a file, or a path ending in `.sh`); exactly one distinct well-formed dispatch id appears in the call, written out as a whole argument of that script; the ledger holds an open start record for that id with no `ended` line; and the description differs from the record's label. The log name is not checked, and the script file is never opened. A foreground call, several ids, or an id held in a variable or inside the script is no decision. The denial adds one fixed sentence: a call that does not start the run belongs in the foreground, or after the run has ended.

### The command grammar

The gate reads the command lexically and never expands, evaluates or runs any part of it.

- **Words and quotes.** Single quotes, double quotes, backslash escapes, and `$(...)` and backticks as balanced units inside a word (so `"$(cat "$B")"` is one argument word). An unclosed quote or unbalanced substitution is no decision.
- **Simple commands.** The command splits into simple commands at unquoted `;`, `&&`, `||`, `&`, `|` and newlines. Setup statements before the dispatch and epilogue statements after it are other simple commands; their redirects never count for the dispatch.
- **The dispatch.** A simple command whose words are: prefix assignments, then an interpreter word (base name `python3` or `python`, bare, absolute or quoted) with its options, then a script word whose base name is `delegate_env.py` (bare or quoted, so a quoted path with spaces counts). A `delegate_env.py` word in any other position, two dispatches, or a dispatch inside a subshell `( )`, a brace group `{ }`, a compound statement (`if`, `while`, `for`, `case`), a function body, a here-document, `eval`, `exec`, `sh -c` or `zsh -c` text is no decision. The shell-function form of part B is not affected: there the dispatch is the `delegate_env.py` command itself, and the `zsh -ic` text is one of its argument words.
- **Dispatch id.** Read the id from a single prefix assignment `FNL_DISPATCH_ID=<id>` or the wrapper argument `--dispatch-id <id>` after the script word. The argument follows `--family <family>` and can be followed by `--hard-cap-minutes <n>`. Read the literal id bare or in one pair of quotes. Equal prefix and argument ids identify one dispatch. Repeated, conflicting or computed ids give no decision. Child arguments after the wrapper delimiter never supply the id. The gate decides only for wrapper arguments `delegate_env.py` itself accepts: `--family <family>` exactly once, an id argument after it, the order the wrapper requires when an id or cap argument is present, `--claude-config-dir` only with family `claude` and `--codex-home` only with family `codex`, and at least one child word after the delimiter.
- **Shell script launches.** Read past prefix assignments to a script path ending in `.sh`, or to a shell interpreter followed by a file argument. With an interpreter the gate reads short switches from `-efilnuvx` (alone or combined) and an optional `--`. A switch group containing `n` and options outside that grammar, including `-c` and `-s`, make that link ineligible. The id must be bare or in one pair of quotes after the script word. A different id anywhere in the call makes the call ineligible; repeats of the same id remain eligible. A mention of `delegate_env.py` that cannot be read as a direct dispatch makes no decision.
- **Effective stdout.** Only the dispatch's own redirect words count, applied left to right while tracking file descriptors 1 and 2, as the shell does: `>f`, `1>f`, `>>f`, `1>>f`, `&>f` and `>&f` (a non-digit `f`) send stdout to `f`; `2>f` and `2>>f` send stderr to `f`; `2>&1` copies stdout's target to stderr; `>&2` and `1>&2` copy stderr's current target to stdout. So `> f 2>&1` and `2>&1 > f` both log stdout to `f`, and `2> e >&2` logs stdout to `e`. A redirect of another file descriptor into fd 1 or 2, a `<>` or `>|` on them, a redirect prefixed by a variable in braces (`{fd}>f`, `{fd}>>f`, `{fd}<f`, `{fd}>&1`), which opens another descriptor, or a dispatch that is not the last element of a pipeline (its stdout then goes to the pipe) is no decision for the log check; the description check still applies.

### The log check

A lexical naming check, not scanner eligibility:

- The target word, with one pair of surrounding quotes removed, must have the parent folder's last two components exactly `.finolabs/logs` and a base name exactly `<id>-<slug>.json` or `<id>-<slug>.log`; a longer slug or another suffix fails.
- A target that holds `$`, `` ` ``, `~`, `*`, `?` or `[` cannot be compared with certainty: the log check makes no decision, and only the description is enforced for that call. This is partial enforcement, accepted so the gate never evaluates shell text; the templates write the stem literally (part A).
- A dispatch with no stdout redirect fails the log check when the record has `log: true`, because the run then has no log file to name. When the record has `log: false` (no main checkout resolved, or a host config without the readiness line, part D) or no `slug` (written before the code pull request), only the description is checked.
- Whether the folder is one the finish scan accepts (`log_scan.log_root` compares the full parent with the current, named and main checkout roots) needs checkout paths the hook does not read. That check stays with the existing path-aware consumer: `ledger.py finish` and the log scan refuse a log outside their roots, as today.

### What it never does

- The command is matched in memory only. Its text is never stored, logged, printed or sent; the denial holds no part of it. Redirect targets and shell script paths are data only: the gate never opens, stats or resolves them.
- It never edits or runs the command, never denies another tool, a prompt, a session start or the user's own stop, records no metrics event and sends nothing anywhere.
- It never returns `permissionDecision: "allow"`, which could skip the host's own permission prompt. Every path except a denial prints nothing.

### The denial

One structured `PreToolUse` response with `permissionDecision: "deny"`, written only after every check has completed. For a direct dispatch its reason is one fixed message, followed by the expected label and log file name, built from ledger fields:

```text
Run-name gate: a delegated run must carry its ledger label as the Bash description and write its log under the ledger log stem (delegate references/loop.md step 4). Expected description: <label>. Expected log: .finolabs/logs/<id>-<slug>.json or .log.
```

For a script launch the same fixed message is followed by "A call that does not start the run belongs in the foreground, or after the run has ended." and the expected label. It leaves out the expected log file name.

The label is caller-supplied ledger data, so it is shown only when it is at most 120 characters of printable ASCII apart from its fixed opening shape and `·` separators. A source field containing non-ASCII text suppresses the expected label. When the record has no `slug` or `log: false`, the last sentence is left out. The host shows the reason to the agent as model context, which the host may keep in its transcript; the plugin controls neither.

### What it reads and stores

- From the hook input (stdin, at most 64 KiB, else no decision): only `tool_name`, `tool_input.command`, `tool_input.description` and `tool_input.run_in_background`.
- The canonical data root, resolved as `data_root.py` does (which may read the data root's pointer and identity file on a relocated install).
- The ledger, `<data root>/ledger.jsonl`: opened relative to the owner-checked data root descriptor, no-follow and nonblocking, and read only when the opened file is a regular file owned by the user, not group- or world-writable, with one link. Only its last 4 MiB are read, from the first whole line (owner decision, 15/12/2026, replacing the rule that a larger ledger is no decision: a coordinator's ledger passed that size, so the gate had stopped deciding). A line counts as whole when the newline before it is in that part, so a line that starts exactly at its edge is left out too: telling the two apart would need a byte from before the last 4 MiB. An id whose start record lies before that part, or on the line left out, is no decision. The scan reads every line's bytes to find the records of that one id and keeps only those, including its `ended` lines; from the start record it keeps only `agent`, `model`, `project`, `task`, `install`, `gateway`, `kind`, `coordinator`, `slug` and `log`. It decodes that snapshot once as strict UTF-8 and then parses each line; a snapshot that is not strict UTF-8, a malformed line, one that repeats a key or one that holds `NaN`, `Infinity` or `-Infinity` is no decision. The read asks for no more bytes than that part of the descriptor's size, and a size or modification time that changed during the read is no decision.
- No repository file, git metadata, host config, redirect target or shell script is read.
- It stores nothing and writes no file. Its whole decision runs within 1 second, inside the manifest's 5-second limit; when that bound passes it exits with no decision.

### Failure rule

No decision (nothing printed, exit 0) on any error, a timeout, a missing, unsafe, unreadable or malformed ledger, an unresolved data root, an unknown or closed id, malformed or oversized hook input, a missing or non-string `description`, a command it cannot classify with certainty (outside the grammar, two dispatches, two different ids, an id that is not well formed) and every tool other than `Bash`. Errors never print input-bearing text. The hook declares `onFailure: continue` so a hook that fails to start, times out or prints malformed output leaves the host's normal permission flow in place on Claude Code v2.1.329 and later. See the live evidence and its limits below.

### Coverage

Claude Code coordinators only. Code Mode sessions, such as those of the desktop app, are covered like any other. Codex and Antigravity coordinators, other tools and Bash calls outside the direct dispatch and script-launch rules rely on parts A and B and on agent judgment.

## D. Saved host configurations

`setup delegation` writes the host template's headless forms into the canonical host config, which users then edit (`skills/setup/references/features/delegation.md`). Saved Claude Code and Antigravity forms from before 0.4.1 have no stdout redirect, so the gate's log check must not apply to them.

- **Readiness.** The host template carries `- Run log names: migrated (YYYY-MM-DD)` under `## Dispatch marker`, and its forms already write stdout to the stem. `setup` copies that line only into a host config it writes new, never into an existing file. `ledger.py start` records `log: true` only when the line is present; without it the gate checks the description alone. The hook itself never reads the host config.
- **An existing install in 0.4.1** keeps its saved forms unchanged and has no readiness line, so the gate checks only the description of its dispatches. The user may edit the saved forms by hand.
- **Dropped migration.** A setup step that rewrote the redirect of saved forms is dropped from 0.4.1 (owner decision, 15/12/2026) and moved to a later release: three review rounds each found another shell form its parser misread.
- **A saved form with no redirect** in a host config that has the readiness line (a form the user edited by hand later) is denied by the log check, with the expected log name, for a record with `log: true`.

## Tests to write with the code

- `ledger.py start`: without `--details`, stdout is the id alone and stderr keeps `label:`; with it, the id then `label:`, `slug:` and `log:` lines; slug derivation (mixed case, punctuation, Vietnamese letters, over 40 characters, empty); no `log:` line outside a checkout; the record carries `slug` and `log` and no path; `log` is false without the readiness line. Every traced caller of the id still works through a real downstream call.
- Scanner round trip: the printed `log:` stem from a linked worktree, with each suffix, is accepted by `log_scan.log_root` with that worktree as the checkout; a correctly named log under an unrelated root's `.finolabs/logs` passes the gate's naming check and is refused by `log_root`.
- `delegate_env.py`: `-n "<label>"` inserted for the direct form, a capped form (`--hard-cap-minutes 90 --family claude -- <claude path> ...`), a declared program (`claudealt`) and the declared shell-function form (after the repeated name); an equal `-n`, `--name` or `--name=` kept; a different one refused with the fixed line and exit 64; a prompt word that contains `-n x` after `-p` is not read as a flag; a prompt that starts with `-`, an unknown option in any form (`--unknown`, `--unknown=value`, `--unknown=value with spaces`), an undeclared `claude<suffix>` and a function form that differs by one word change nothing; no change for Codex (`codex`, `codexalt`), Antigravity, a missing or malformed id, a closed record, an unreadable ledger or host config.
- Gate grammar fixtures: setup statements before the dispatch and an epilogue with its own redirect after it (`; echo "$T=$?" > other.txt`); a `brief_check.py ... &&` chain; a quoted executable path with spaces; `> f 2>&1`, `2>&1 > f`, `&> f`, `2> e >&2` and `>&2` with stderr not redirected; a dispatch piped to `tee`; a dispatch in a subshell, brace group, `if`, `eval` and `sh -c` text; the part B shell-function form as an argument; two dispatches.
- Gate decisions, synthetic payloads in-process with a synthetic ledger: denied for a wrong description, a wrong slug, a longer slug, another suffix, a log outside a `.finolabs/logs` folder and no redirect (record with `log: true`); no decision for the matching description and target, a target with `$`, a record with `log: false` or no `slug` and the right description, a missing or non-string description, a closed or unknown id, two ids, an unclosed quote, a command without a dispatch, another tool, `FNL_RUN_NAME_GATE=off`, a missing, symlinked, FIFO, group-writable, hard-linked or truncated ledger, an id only before the last 4 MiB, any malformed record, oversized stdin, a timeout and malformed input. The denial is the structured deny response with the fixed text, a bounded label and the log name and nothing from the command; a label over 120 characters or with non-ASCII source text is left out; no path prints `allow`; the hook writes no file and exits 0 on every path.
- Gate script launches: a wrong description is denied for a background `bash`, `sh` or `zsh` file launch or direct `.sh` command with one literal id for an open record. The denial has the additional fixed sentence and bounded expected label, with no expected log name. Cover a matching description, a foreground call or missing flag, closed and unknown records, multiple ids, ids in longer words, assignments or other commands, shell command strings and commands outside the grammar. Check that the script path is never accessed and that direct dispatches retain their log checks even alongside a shell script.
- Gate Code Mode: run the same synthetic wrong-name direct dispatch with and without the Code Mode variable and expect the same structured denial.
- Run both id forms through the same description and redirect cases, with and without the cap. Include matching and conflicting ids, a repeated option and a child argument that resembles a wrapper option.
- Manifest and launcher: the hook sits in its own group, not in the metrics group, Claude Code manifest only; its command names the script under `${CLAUDE_PLUGIN_ROOT}` and an absolute interpreter, never `PATH`. Run through the manifest command with the working folder in a temporary repository that holds its own `scripts/run_name_gate.py` and a `python3` in a `PATH` entry, each writing a marker: neither runs, and the plugin's script makes the decision. A script copy outside the plugin root makes no decision. Startup failure, timeout and malformed output of the hook leave the host's normal permission flow.
- Setup: no migration test, since part D's migration is dropped from 0.4.1.

## Code pull request scope

Parts A to C with their tests; the hook entry in `.claude-plugin/hooks.json`; `references/loop.md` step 4, `host-template.md` (literal stdout redirects in every headless form, the Codex form's `-codex.log` renamed to `.log`, the readiness line under `## Dispatch marker`), `agents/claude-code.md` and `tidy` `references/titles.md` updated to the printed lines; the `tidy` skill's "Background runs and agents" paragraph, whose closing sentence changes from advisory to enforced by the gate on Claude Code and by `delegate_env.py`; `skills/setup/references/check.md`, `skills/setup/references/delegation-details.md` (the readiness line only for a new host config) and the help references for the new hook; `CHANGELOG.md`. `PRIVACY.md` already carries the text from this pull request.

## Verify on the host before shipping

- Claude Code documents `description` as an optional field of the Bash tool input ([Hooks reference](https://code.claude.com/docs/en/hooks#bash)). A call without it is no decision, so a host that drops it only weakens the gate. The code pull request records a real foreground and background dispatch and whether each carried the field.
- Whether the supported Claude Code version accepts the exec form for a plugin hook, and how it treats a hook that fails to start, times out or prints malformed output; `FNL_RUN_NAME_GATE=off` and removing the hook must restore dispatching after a restart.
- **Known host evidence.** On 13/12/2026, headless Claude Code 2.1.346 let `Bash` go on after a missing script, a missing launcher, a timeout, non-JSON output and wrong-shape JSON, through the same launcher and `onFailure: continue` this hook uses ([auto gate host observations](auto-gate-start-of-work.md)). That run covered the auto gate's hook, not this one.
- **Code Mode.** The owner removed the exclusion on 29/12/2026. Observations on one machine since 27/12/2026 found 86 wrong-name direct launches in the desktop app and zero run-name denials. The heavy-job gate denied six desktop commands in the same period using the same launcher and `onFailure: continue` without the exclusion. A replay of a wrong-name call through the hook produced a denial only with the variable absent. Of 80 launches through a script, 35 had the wrong name.
- **Still unverified.** This gate's behavior in a live interactive session after the change, and the host's handling of a failing or timed-out hook in Code Mode.
