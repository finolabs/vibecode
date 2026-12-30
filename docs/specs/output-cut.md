# Cutting large tool output

Status: in progress; for 0.4.1; scope, the default (I2) and the rule text (I1) are owner decisions of 15/12/2026. The code is in pull request 614 and the ones merged into it.

Most of what enters a coding agent's context is tool output that the agent reads once. This spec keeps the useful part in the context and the rest in a local file, while rules are always read whole.

## Decisions settled (owner, 15/12/2026)

- The plugin builds this itself and does not integrate with [context-mode](https://github.com/mksglu/context-mode), an existing plugin for the same problem. Whole rules must never be cut, and that plugin was found to cut them, with no exemption setting found. Its license (Elastic License 2.0) is not OSI-approved, so none of its code is copied here.
- An automatic hook is part of 0.4.1. The threshold is 4,096 bytes.
- The result keeps every rule file and failure line whole and saves as much as it can within that limit (owner decision, 15/12/2026, replacing "offer every advantage of that plugin and do better"). Part H gives the numbers, including where that plugin saves more.

- The hook is off until the user turns it on.
- Delegated runs must be covered, the chance that a secret stays on disk must be reduced, and Codex and Antigravity must get the best form their hosts allow.

## What it must do better

Problems seen with context-mode 2.2.20 on one machine between 09/12 and 15/12/2026, and the rule each one leads to:

| Seen | Rule here |
| --- | --- |
| Rule and brief files were cut 377 times | protected files are never cut (D2) |
| Nothing was cut in 8,767 results over two days while its error log filled; the link is likely, not proven | an outage is reported once at session start (E1) |
| 3.6 MB of recalled text was added to prompts, some of it unrelated | nothing is added to prompts |
| Its database files were readable by other accounts and the folder held 327 MB | owner-only files, size and age limits, purge (D5) |
| Commands sent through its own tools are not seen by Bash gates | no tool server; every command stays in Bash (F) |
| Parts are chosen by keyword rank | fixed rules per kind of output (D3) |

## Evidence

From Claude Code transcripts of one macOS machine, 09/12 to 15/12/2026.

| Fact | Value | Limit of the evidence |
| --- | --- | --- |
| Tool output in six days | 112 MB, of which 20 MB rules and briefs, 11 MB ranged reads | paths matched by name |
| Kept out of context at 4,096 bytes, 1.5 KB kept per cut | Bash 32.9 MB (4,057 outputs), whole-file Read 3.5 MB (457 outputs) | simulation; ignores outputs that are opened again |
| The same at 8,192 bytes | Bash 23.8 MB, Read 2.4 MB | same |
| The same at 16,384 bytes | Bash 12.5 MB, Read 1.1 MB | same |
| Rule or brief files cut while context-mode was active | 377, of which 140 in subagents | files matched by name |
| Failed Bash calls above 4,096 bytes | 122 of 1,113 in four days | |
| `ledger.py summary`, default output | 42,457 bytes | one machine's ledger |
| Markdown files under `skills/` above 4,096 bytes | 99 of 188 | |

Host facts:

- Claude Code documents `hookSpecificOutput.updatedToolOutput` for `PostToolUse`. It replaces what the model sees, works for built-in tools and must match the tool's output shape. With a wrong shape the original can be used. Matching hooks run in parallel, and which replacement wins is not documented.
- A failed Bash call was recorded as plain text, and its output was never replaced in the sample. The documented control for `PostToolUseFailure` only adds context. Failed commands therefore keep their whole output.
- Observed shapes on 2.1.346 (transcript records, to be confirmed against the live hook input): Bash has `stdout`, `stderr`, `interrupted`, `isImage` and optional keys; a text Read has `type` and `file` with `content`, `filePath`, `numLines`, `startLine`, `totalLines`. Some large Bash outputs already carry `persistedOutputPath`.
- A live headless run on 2.1.346 confirmed the shapes: Bash and Read as above, an MCP result as a list of parts with `type` and `text`, WebFetch as an object with `result`. The agent saw the replacement for Bash, Read and MCP. A call inside a subagent carries `agent_id`.
- Measured on Claude Code 2.1.358 in one interactive session with a probe hook and a synthetic file of 8,000 bytes: `PostToolUse` also fires for the Bash and Read calls that Code Mode code makes. Their `tool_use_id` starts with `repl_`, while direct calls, the code call itself included, have ids that start with `toolu_01`. The script received the replacement of its inner Bash result, and no other field told the calls apart; the Code Mode environment variable is present for both. [Claude Code's documentation](https://code.claude.com/docs/en/code-mode.md) also names the prefix `toolu_cc_` for calls from code; it was not observed.
- Codex documents `PostToolUse` for shell commands, failed ones included. `continue: false` replaces the result with the hook's text and the model goes on, also inside code mode; `decision: "block"` does the same but rejects the call inside code mode. Hook text is limited to about 2,500 tokens. The input is normally the output the model would see, so it may already be shortened. A hook runs only after the user trusted it, again after each change; a live run confirmed that an untrusted one is skipped.
- Live on Codex 0.177.4 with a trusted hook on shell commands, one interactive and two headless runs: `continue: false` replaced nothing. The script of the code mode call got the original result, for exit 0 and for exit 3, and the turn went on. `additionalContext` reached the model as an extra message. All 13 models in the host's list run only in code mode. Not tried: `decision: "block"`, and a hook on the outer code mode call.
- In 139 Codex sessions of six days, 560 of 1,228 tool results were above 4,096 bytes and held 97% of the bytes. These are the results the model read, after its scripts had already chosen what to print. Cutting each to the limit would remove about 77%, so Codex is worth a way.
- Antigravity documents `overwriteResult` for `PostToolUse`; the last hook that sets it wins. Tried live on CLI 1.5.31 in a headless run with a workspace hook: the agent saw only the replacement, for a command that worked and for one that exited 3. The exit code is in the first line of the result text. The host had already cut a 2,000-line output to about 10 KB and named the file with the rest.
- In 6,723 Bash outputs above 4,096 bytes, the secret scan found something in 802 (12%), and 33 (0.5%) held a random-looking value that the scan does not know. Values were counted, never read. Leaving every such output whole would lose much of the saving.
- On macOS, Spotlight showed nothing under the data root, whose name starts with a dot, and `tmutil addexclusion` takes a folder out of Time Machine without extra rights.

## A. Whole rule files

**A1.** Skills, references, briefs, handovers, `host.md` and scoped instruction files are read to their last line with the host's file-read tool, using a start line and a line limit, in as many parts as needed. They are never read with `cat`, a shell excerpt or a search tool when the agent is about to follow them.

**A2.** The rule reaches every reader:

| Reader | Carrier |
| --- | --- |
| Coordinator | one line in the session-start text, kept in the text printed after a compaction |
| Delegated run | one line in the brief template and in the generated review brief |
| This plugin's reviewer agents | one line in `agents/reviewer.md` and `agents/security-reviewer.md` |
| Other subagents | the line the coordinator copies into the prompt |

**A3.** The line names no plugin and no host tool beyond "file-read tool", so it holds on every host.

Enforcer: agent judgment, advisory.

## B. Division of work

One table in `coding-router`'s references is the only home for this: `references/tool-choice.md` there. Other skills link to it by skill name, and this spec does not repeat it. It separates reading (the file-read tool with a range) from counting and searching (a command that prints only the answer), and keeps tests, dispatches and Git writes in Bash. It has no row for more detail from a cut output: the header of each cut output names that command itself (part D3).

Enforcer: agent judgment, advisory.

## C. Short script output

**C1.** A script in the list below prints at most 4,096 bytes (UTF-8, standard output and error together) by default. The verdict comes first.

**C2.** When detail is left out, the last line gives the number of omitted items and the exact flag that prints them (`--full`). The script writes no file for this.

**C3.** A failure, a blocker, a refusal, a missing check or a stop line is never left out or shortened. When those alone pass 4,096 bytes, the script prints all of them and goes over the limit.

**C4.** Exit codes do not change. Machine-readable output (`--json`, or a format another script parses) does not change and is exempt. Before a default changes, every consumer that parses it is traced and either keeps its format or moves to the full flag.

**C5.** The help text of a single command is in scope; it may point to the reference file for long explanations.

In scope: a user- or agent-run script that a synthetic large case shows above the limit. These have the cap and `--full`: `ledger.py`, `worktree_sweep.py`, `merge_check.py`, `review_route.py`, `log_scan.py`, `select_tests.py`, `test_summary.py`, `verify_claim.py` and `checks.py`. `checkup.py` has a limit of its own, not the byte cap: about forty lines, the rows that are fine folded into one line, every other row with its name and status, and its reason cut at 160 characters with a pointer to `--full`. C3 does not hold for those reasons. `handover_survey.py` and `usage.py` have neither: they are left alone while their large case stays under the limit. A command of a listed script whose output another script parses keeps its format (C4).

Enforcer: a test per listed script with a synthetic large case.

## D. The output hook (Claude Code)

**D1. When it acts.** One `PostToolUse` hook replaces the output only when all of this holds:

- Bash: standard output and error together are above 4,096 bytes, the result is text, was not interrupted, and is not a background start. An output that Claude Code already saved to its own file is an exception with its own form (D10).
- Read: a text file above 4,096 bytes, read without `offset`, `limit` or `pages`.
- WebFetch and MCP tools (unit U4): a text result above 4,096 bytes of the shape confirmed on a live host. Results with an image, a file or an unknown part pass unchanged.
- Nothing in D2 applies, and the replacement is at least a quarter smaller than the original.

**D2. Never cut.** These pass unchanged:

- Skills, references, rules, agent definitions, `SKILL.md`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `AGENTS.afk.md`, `GEMINI.md`, `copilot-instructions.md`, `.cursorrules`, `.windsurfrules`, `.clinerules`, files under `.claude/commands/`, `.codex/prompts/` and `.agents/workflows/`, the host config, a constitution, briefs, notes, handovers and memory files, by the name given and by the resolved path. One list in the script holds these names.
- A Bash command that prints the content of such a file. The command is read lexically, link by link. Only a link whose program prints files (`cat`, `tac`, `sed`, `head`, `tail`, `less`, `more`, `bat`, `nl`, `awk`, `git show`) is judged, by the literal text of its operands and of the values the same command assigns to the variables they use. A variable the command does not assign, or a wildcard or substitution with no literal file name beside it, means unchanged. A protected name elsewhere, such as in the path of a test, a search or a diff, does not stop the cut. After a `cd` (or with `git -C`), a relative operand is judged against the old folder and the new one when the command names it literally; when it does not, the operand's own literal text decides alone. A `cd` by itself never stops the cut.
- The output of a command that failed, since a checker may print only places (`src/a.py:3:1: F401`) with no word of the failure list: on Claude Code a Bash result with a non-zero exit, on Antigravity a status line with a non-zero code. On Codex the cutter cannot see the exit code, so the output of a command that names a checker (a linter, type checker, formatter, `check`, `verify`, `audit` and the like), compares files (`diff`, `cmp`, `kubectl diff`) or asks for an exit code (`git diff --exit-code`) is not cut, and any other output with a line that starts with a file name (a suffix, a folder, the form `Makefile`, or a name followed by a line and a colon, as `README:3:`) and a line number, or with shellcheck's `In a.sh line 3:`, stays whole, whatever the exit code was.
- This plugin's commands that print rules, a brief or a handover.
- Any read of a stored output.
- The result of a call made from Code Mode code. The script gets it whole and unmasked and chooses what it returns to the model; the hook does not handle the result of the code call itself.
- MCP servers the user lists as protected, for example a knowledge base that holds rules.
- Output of a command that commonly prints credentials, or that names a file which commonly holds them (D9).

**D3. Rules per kind.** The kind comes from the command's own words and the shape of the text. When they disagree, the kind is "other".

| Kind | Kept |
| --- | --- |
| Test run | totals, and every failure block whole |
| Diff | each file with added and removed counts, and the hunk headers that fit |
| Git log | the number of commits and the first ones |
| JSON | the top-level keys or the array length, the type of each, and one example element |
| Page | the headings and the first part |
| Log and other | first and last lines, at most 512 bytes of each and 160 characters of a line, the last line first; equal lines in a row shown once with a count |

For every kind except Read (D4), the first line gives the original size, the line count, the stored file's path and the search command of part F. An output the host saved itself is different: the line gives the size and the host's file, with no search command (D10). Every line that shows a failure is kept with its line number. Failure words are one fixed table in the script, matched without regard to case; `error` and `exception` also count at the end of a longer name (`KeyError`, `IllegalStateException`). The table covers the forms of the common tools by family: language runtimes, compilers, the system and its signals, shells, package managers, test runners, Git and CI, the network, and checkers and logs (warnings, unknown or invalid input, a non-zero exit or status). A line that starts with the name of a common command line tool and a colon (`curl: (52) Empty reply from server`) counts whatever it says. One table-driven test holds a real line of each form; a new form joins the test with the word that finds it. A word that also appears in plain prose is kept when the cost is small: a doubtful line stays. Failure lines are never dropped: when they alone make the result too large for D1, the original passes unchanged. For Bash the excerpt covers standard output and error together: it is returned as standard output, and the error field is left empty. Other fields of the tool result stay as they were, except that for an output the host saved, its two fields about that file are removed, because the first line names it.

**D4. Read.** The agent gets the first lines up to the threshold and one line with the total size, the line count and the instruction to read on with a range. Nothing is stored, because the file itself is there.

**D5. The store.** It holds what this plugin saves. An output the host saved stays in the host's file, under the host's own rules, and gets no record here. `state/output/` under the canonical data root, one folder per session and repository, named `<first 16 hex of the repository digest>-<first 16 hex of the session digest>`; sixteen zeros stand for an unknown repository. Files are named `<number>-<kind>.txt`, numbered from 1, never after the command. Folder mode 0700, files 0600, created new, no link followed. At most 8 MiB per output and 256 MiB across managed records. A record older than 24 hours is removed at the next write and at the next session start, and the oldest go first when the total is full. `/status purge` removes managed records. Entries with unrelated names stay in place and do not interrupt cutting or reopening saved output. On macOS the folder is taken out of Time Machine once, when it is created. Nothing is sent anywhere.

In a run that `delegate_env.py` started in the shared sandbox, the store is the folder `output/` in that run's own temporary folder, with the same names inside. That folder exists today, has mode 0700, is writable under the current policy and is removed when the run ends, so the sandbox policy does not change. The hook uses it only when the folder's name, owner and mode are the ones the wrapper gives. What must outlive the run belongs in its report.

**D6. Doubt.** Any error, a timeout, an unknown shape, a full or unsafe store: the hook prints nothing and the original output stays. It never denies a tool, always exits 0 and records no metrics event.

**D7. Switches.** Off until the user turns it on in `/setup` (`output_cut` in the canonical machine settings), with a question of its own in Advanced or with the one yes to the Default screen that lists it (owner decision, 18/12/2026). `FNL_OUTPUT_CUT=off` disables it.

**D10. Output the host already kept.** Claude Code 2.1.346 writes a Bash output above about 30 KB to a file of its own and shows the model a preview of the first 2 KB. Its record still holds the first 30,000 characters. In 204 such outputs of four days, 99 showed a failure word only after the preview. The hook replaces that preview with its own short form, built from the 30,000 characters and with every failure line, names the host's file for the rest, says that only the first 30,000 characters were checked, and stores nothing. It never opens the host's file.

**D11. Line numbers in a cut `Read`.** Claude Code numbers the lines of the replaced text itself. The cut keeps the head of the file in place, so those numbers stay true, and gives failure lines from further down after a line that says their real numbers follow. It ends with the first line that was left out, as the offset to continue from.

**D8. With context-mode active** both plugins may replace the same output, and the result is undefined. `/setup doctor` names the conflict. The plugin never disables or removes another plugin.

**D9. Secrets.** No scan finds every secret, so both the chance and the time are kept small:

- One list in the script names commands that commonly print credentials (environment dumps, token and keychain commands, secret managers) and files that commonly hold them (`.env` files, key files, credential files). Their output is neither cut nor stored.
- Before anything is stored, the known patterns and a check for long random-looking values run over the text. Found values are masked in the stored copy and in the replacement, whose first line says how many. Commit ids, digests and lock file hashes are not masked. Neither are file paths, test names, log names, record ids or plain identifiers: a value counts as random only when it mixes digits and letters and changes between them, or between cases, all along its length.
- When the scan itself fails or meets its limits, the output is neither cut nor stored.
- `output.py` scans again before it prints stored text, and removes a file in which a newer scan finds something. A direct `grep` on the file does not pass through that check.
- `PRIVACY.md` and the setup question say plainly that a secret can still be missed.

**Live proof on Claude Code (15/12/2026, 2.1.346).** One headless and one interactive session, context-mode off, a data root of their own: Bash 15,137 bytes to 904 characters with the failure line kept, `Read` 15,138 to 4,408, an MCP tool 15,343 to 769, `WebFetch` 39,017 to 7,473. All eight results were replaced, no error, and the agent opened the stored original. `WebFetch` in a subagent is covered too. An output that the host kept itself was not touched, which led to D10.

**Live proof on Codex (15/12/2026, 0.177.4, `zsh`).** The real cutter from a copy of the plugin, with a data root of its own. One headless and one interactive session: 34,138 bytes to about 900, with the one `ERROR` line from the middle kept, the exit code unchanged and the whole output in the owner-only temporary folder. Two more headless runs: a read-only sandbox, where nothing can be stored, returned all 34,138 bytes, and a command the user's rules forbid was still refused.

**Live proof on Antigravity (15/12/2026, 1.5.31).** One headless and one interactive session with a command that prints about 10 KB and exits 3: the result became about 900 bytes, with the exit code line, the host's link to the full file and the `ERROR` line kept. The first run cut nothing, because the host put a sentence about sandbox errors before the output; the cutter now reads it as part of the status. `sh <file>` stays whole on every host.

## E. Health and numbers

**E1. Outage.** The hook keeps one small counter file: outputs judged, cut, passed because of an error, and the last error class. At session start the plugin runs the cut on a built-in sample against the real store and reads the counters. When the sample fails, or the last five outputs that should have been cut all ended in an error, it prints one fixed line with the error class. Otherwise it prints nothing.

**E2. Doctor.** `/setup doctor` asks the agent to run a built-in command that prints a known 8 KB text. If the agent sees it whole, the host is not using the replacement, and the doctor says so. No file can show this, so this step is agent judgment, advisory.

**E3. Net saving.** `/status` shows three numbers for the session and the last 7 days: bytes kept out, bytes of stored outputs opened again, text added by the cut. The net is the first minus the other two. The counters are integers in the private state folder.

## F. Finding the rest

One script, `output.py`, on every host, with these commands:

| Command | Does |
| --- | --- |
| `find <words>` | ranked lines with their line numbers from the stored outputs of this session, or of this repository with `--project` |
| `list` | stored outputs: number, kind, size, age |
| `show` | reads standard input and prints only what is asked: matching lines, a count, a line range or a JSON path |
| `purge` | empties the store |

**F1.** The search builds its index in memory at each call, with `sqlite3` FTS5, or plain matching where FTS5 is missing. No index is kept on disk, so none can go stale.

**F2.** `show` is used after a pipe: `<command> | output.py show --match <words>`. There is no command that runs another command, because a new wrapper would hide the inner command from the Bash gates. Several commands in one call are ordinary Bash. With a pipe, the guidance asks for `set -o pipefail` so that a failure is not lost.

**F3.** The repository is known by the digest the plugin already uses. The store keeps no path and no command text.

**F4. The fallback store.** On Codex the cutter runs inside the host's sandbox, which may close the data root. It tries the normal store first and then an owner-only folder under the temporary folder. The limits of that second store:

- The first line of such an excerpt gives a command that works: `output.py show --match <words>` with the stored file as its input. `find` and `list` open the normal store only.
- The list printed after a compaction can name outputs of the fallback store, but the `find` command beside it does not reach them. The first line of the excerpt does.
- The saving in `/status` counts the normal store, or the run's own store in a delegated run, and not the fallback store.

Without `--session`, `find` and `list` take the repository's stored session that changed last; the printed command names the session.

## G. After a compaction

The existing handover stays the carrier. The text printed after a compaction gains at most five stored outputs of this session (number, kind, size) and the `find` command, within the current token ceiling. Nothing is added to later prompts.

## H. Measured result

**Condition (owner decision, 15/12/2026, replacing "better than context-mode by measured proof").** No rule file is cut, no failure line is lost, and the saving is the largest possible within that limit. No text says that this hook is better than context-mode in general: context-mode keeps out more.

Side by side, 15/12/2026, with the finished hook, the shorter context lines included (pull request 614, commit `4e9e0aaa`). The same recorded outputs above 4,096 bytes from the four days before went to both programs' hooks as separate processes with stores of their own (context-mode 2.2.20). Bash is a random sample of 300 out of 2,740; Read is all 119 whole-file reads. Outputs the host had saved itself are left out.

| Measure | This hook, Bash | context-mode, Bash | This hook, Read | context-mode, Read |
| --- | --- | --- | --- | --- |
| Bytes kept out by the first cut | 41.6% | 93.4% | 28.1% | 98.1% |
| Net, when a missing detail is found with one search of at most 4,096 bytes | 37.9% | 83.0% | 27.3% | 92.9% |
| Net, when the whole output is read again instead | 31.9% | 66.8% | 19.3% | 71.7% |
| Outputs cut | 168 of 300 | 300 of 300 | 34 of 119 | 119 of 119 |
| Cut outputs that lost a detail the agent used in its next five calls | 27 of 168 (16%) | 76 of 300 (25%) | 4 of 34 (12%) | 25 of 119 (21%) |
| Outputs that show a rule, skill, brief or memory file, cut | 0 of 42 | 42 of 42 | 0 of 75 | 75 of 75 |
| Failure lines missing from the replacement | 0 | 52, in 7 outputs | 0 | 0 |
| Hook time, median and 95th percentile | 123 and 193 ms | 85 and 133 ms | 104 and 122 ms | 82 and 96 ms |

**How the net is found.** In the recorded sessions the agent saw the whole output. A detail is a path, name, number or id that appears in the output for the first time in the session. When the agent repeats it in one of its next five calls or the text beside them, and the replacement does not hold it, the agent would have had to open the output again. The two net rows price that at a search and at a full read.

**What this cannot show.** An agent that sees a shorter output may act differently. It may search without need, or go on without a detail it should have looked for. A detail used without being repeated, or after more than five calls, is not counted. Rule files and failure lines were found by patterns written for this comparison. Only a trial on real sessions can give the true return rate.

**Where the rest of the Bash bytes are.** These figures are for all 2,740 Bash outputs, not the sample, and every percentage is a share of their original bytes.

| Share of all bytes | What it is |
| --- | --- |
| 40% | outputs left whole. Almost all of those commands print a file from a skill, reference, rule, brief, note or memory folder; the others hold a path the hook cannot read from the command |
| 9% | failure lines in the outputs that may be cut |
| 2% | the first line of each cut |
| 49% | what is left, the limit of a safe cut |

The shorter context lines raised the bytes kept out, before and after on the same outputs:

| Outputs | Before | After |
| --- | --- | --- |
| All 2,740 | 41.6% (1,556 cut) | 43.7% (1,595 cut) |
| The sample of 300 | 39.7% (162 cut) | 41.6% (168 cut) |

The sample was measured through the hook as a separate process, the whole set inside one process.

The wider failure table (pull request after 614, 15/12/2026) keeps more lines. Measured inside one process on a fixed sample: every fourth Bash output above 4,096 bytes from the four days before, 1,589 outputs and 16.7 MB, and all 134 whole-file reads of the same days.

| Outputs | Before | After |
| --- | --- | --- |
| Bash, 1,589 | 47.3% (986 cut) | 43.3% (956 cut) |
| Read, 134 | 28.7% (46 cut) | 26.3% (45 cut) |

A further 3.8% of all bytes is in program files inside skill folders, which the rule text protects as part of a skill. Cutting them needs a change of that text, so they stay whole.

## I. For the owner

**I1. Revised rule text** (replaces the text approved on 15/12/2026; a new scoped exception in `CLAUDE.md`; `PRIVACY.md` gains the section "Output cutting" that describes the same behavior for users):

> Sixteenth scoped exception (owner decision, 15/12/2026; design in `docs/specs/output-cut.md`): the output hook.
>
> - **Hook.** One `PostToolUse` hook in its own group, never in the metrics group. On Claude Code it is launched as the run-name gate is and covers `Bash`, `Read`, `WebFetch` and MCP tools. On Codex it is one `PreToolUse` hook for shell commands, which runs once the user trusts it there. On Antigravity it is one `PostToolUse` hook for shell commands in the user's own hook configuration, installed by a script that previews the change and keeps a backup. Each host was proved in a live interactive and a live headless run, recorded in the spec; a new host or tool needs the same proof first.
> - **Opt-in.** It is off unless the user turned it on in `setup` with a consent question of its own, recorded as on in the `output_cut` area of the canonical machine settings. If that cannot be resolved it is off.
> - **What it does.** It reads the tool's name, input and output, the session id, the working folder and, in a delegated run, the name of the run's temporary folder. When a text output is above 4,096 bytes and no exemption of the spec applies, it replaces what the model sees with a shorter form that follows the spec's rules for that kind of output and keeps every line that shows a failure.
> - **Never replaced.** Instruction files, skills, references, briefs, notes, handovers, memory files, ranged reads, stored outputs, MCP servers the user protects, and commands and files that commonly show credentials.
> - **What it stores.** Except for `Read` and for a shell output that the host already saved to a file of its own, the original output, with found secrets masked, in `state/output/` of the data root's private state folder: owner-only, under digests and a kind word, at most 8 MiB per output and 256 MiB in all, removed after 24 hours at the next write or session start. In a run that `delegate_env.py` started in the shared sandbox, the store is a folder in that run's own temporary folder, which is removed with it. On Codex, whose own sandbox closes the data root, it is an owner-only folder in the user's temporary folder with the same limits; where that cannot be written either, the output stays whole. This is the one place where the plugin stores tool output. A secret that the scan does not know can stay there until its file is removed. Beside it, the hook stores integer counters (savings are kept per UTC day and session digest for eight days) and the last error class.
> - **Other programs.** On macOS it runs the system's `/usr/bin/tmutil addexclusion` once on the store it created, and nothing else.
> - **Session start.** The session-start hook may remove expired files, test the cut on a built-in sample and print one fixed line when it does not work, and after a compaction may list at most five stored outputs by number, kind and size.
> - **What it never does.** It never changes a file or the sandbox policy, and never changes a command, except that on Codex it may pass the standard output of a plain command line through the plugin's own cutter (`<command> | <cutter>`, with `pipefail`); standard error goes to the host unchanged. The command runs as written, its exit code stays, and the user's Codex rules are still judged on it; Codex may ask again for a command the user had allowed, and never asks less. It denies nothing, always exits 0, records no metrics event and sends nothing anywhere. On any error or doubt the original output stays.
> - **Off switch.** `FNL_OUTPUT_CUT=off`.
> - No code for it lands before this rule is merged or approved by the owner with its pull request.

The owner approved the I1 wording on host-saved output, counter retention and Codex standard error on 16/12/2026.

**I2. Default.** Off until the user turns it on (owner, 15/12/2026). The consent question is part of I1.

## J. Other hosts

**J1. Codex.** Tried live on 0.177.4, 15/12/2026, headless and interactive. `continue: false` and `decision: "block"` do not shorten the result in code mode. `PreToolUse` with `updatedInput` does, and the sandbox and the exit code stay. Its form decides whether it is safe:

| Form | Approval prompt | A user's `forbidden` rule on the command | Exit code |
| --- | --- | --- | --- |
| The command captured in `$( { ... } )` | still shown, without "don't ask again" | **no longer matches: the command runs** | kept |
| `set -o pipefail; <command> \| <cutter>` | still needed: with a rule `prompt` on the command and a human reviewer, Codex asked for approval of the rewritten line as it did without the hook, and refused when approvals are off (`codex exec`, 15/12/2026) | still refuses the command | kept by `pipefail`; tested in bash and zsh with the real cutter |

The first form is out: it would let a command past the user's own rule. The hook uses only the second. Codex judges each part of such a line by itself, so every rule on the original command still applies. The answer carries `permissionDecision: "allow"` because Codex refuses `updatedInput` without it; its source at this version takes only the new command from the answer and no approval. Checked again in Codex's source at 0.179.0 (rust-v0.179.0, 21/12/2026): an `allow` with `updatedInput` still only replaces the command; approval and exec-policy rules apply to the new command.

- It adds the cutter only to a line of plain programs joined by `&&`, `||` or `;`, and only after the last one; the earlier ones stay as written and their output is not cut. A pipe runs its command in a subshell, so a cutter after `nvm use 20` in `nvm use 20 && npm test` would undo what that shell function sets up, and no word list can tell such a function from a program (review of pull request 614). A line that ends in a shell builtin (`cd`, `export`, `set` and others) stays as it is. Quotes that hold metacharacters, redirections, substitutions, variables, globs, subshells, loops, here-documents, comments and several lines leave the command as it is. So do a pipe of the user's own, because `pipefail` would change its exit code, a login shell other than zsh or bash, and any doubt.
- In 71 Codex sessions of four days, 303 command outputs were above 4 KB, 5.7 MB in all. Single commands hold 11% of those bytes, plain chains up to 28%, so the form can reach at most about 40%, and less since only the last command of a chain is cut. A command that leaves a background process holding its output returns only when that process ends. The short script output of part C covers the plugin's own scripts among the rest.
- The hook sees only the command, not whether it asks for more rights. A saved `allow` rule can stop matching, because the cutter is a second program in the line, so Codex may ask once more. It never asks less.
- The cutter passes everything through once the command has run for 5 seconds, so a long or interactive command still shows its progress. Error output goes to the model as before.
- The cutter runs inside Codex's sandbox, which closes the data root. It stores the original in an owner-only folder under `TMPDIR`, with the store's limits and 24 hours. Where that cannot be written, as in a read-only sandbox, it prints the output whole.
- Each gate of the plugin judges the original command, and the cutter exits 0 on every path of its own.

The real cutter ran live on 15/12/2026, headless and interactive, from a project's hook file: 34 KB reached the model as 905 bytes with the failure line, and a command under a `forbidden` rule stayed refused.

**J2. Antigravity.** The hook answers with `overwriteResult`, for `run_command` only. Tried live on 1.5.31: the model saw the replaced text in a headless run (exit 0 and 3) and in an interactive session (15/12/2026). Those runs cut the output of a command that exited 3 as well; since the second review of pull request 614 the output of a failed command stays whole (D2). It keeps the first line, which holds the exit code: with that line gone, the model could not tell that the command had failed. It also keeps the host's own line that names the full output. It is installed with the plugin's other Antigravity hooks, after its own yes. The saving per output is smaller, because the host cuts at about 10 KB. The real cutter ran in both modes from a project's hook file. Not tried live: the same hook in the user-scope file that `/setup output` writes.

**J3. Claude Code in a delegated run.** Proved live on 2.1.346 in a wrapped headless run, 15/12/2026: an output of 15,137 bytes reached the model as 902, with its failure line and the search command; the search found the line in the store inside the run's temporary folder. One condition: Claude Code creates `plugins/data/<plugin>` in its config folder before it runs a plugin's hook, and the shared sandbox keeps that folder closed. Where it does not exist yet, no hook of the plugin runs in a wrapped run and the output stays whole. One session outside the sandbox creates it, so an install in use already has it. The sandbox policy stays as it is.

## Units and order

This was the order of the work. On 15/12/2026 U1 is in the version branch except the short `checkup.py` report, and that report, the two groups and the setup question are built in pull request 614. Still open: the trial on real sessions, and the Antigravity hook tried live from the user-scope file.

| Unit | Parts | Pull request | Waits for |
| --- | --- | --- | --- |
| Spec | this file and its index row | one, docs only | nothing |
| U1 | A, B, C | one | nothing |
| Group 1, core | U2: D for Bash and Read with delegated runs and secrets, E1, the rule and privacy text. U3: E2, E3, F, G. U4: D for WebFetch and MCP | one integration branch; a second one only above the size limit | I1 before it is marked ready |
| Group 2, hosts | U5: J1, Codex. U6: J2, Antigravity | one | Group 1's shared functions; for Codex, a live check for which the user trusts a test hook once |
| Setup question | the consent question of I2 and the doctor lines | with the setup change after the 0.4.1 setup redesign | Group 1 |
| Measurement | H | a report; only the excerpt length changed after it | both groups |

All units are in 0.4.1: the owner put a complete feature before the release date (15/12/2026). Parts that share no file are written at the same time on sub-branches and tested and reviewed once per group. The trial starts after the setup question exists, through that question. A host that fails its live check goes to the owner with the evidence.

## Acceptance criteria

1. The session-start text, its compaction form, the brief template, the generated review brief and both reviewer agents contain the A1 rule, and the token-budget test passes without a raised ceiling.
2. The division table exists once; the skills that need it point to it.
3. Each in-scope script has a synthetic large case: default output is at most 4,096 bytes, the verdict is first, and the omitted count and flag are last. `--full` prints everything.
4. A case with more than 4,096 bytes of blockers prints every blocker and keeps its exit code.
5. Existing parsers of those scripts pass their tests with no changed format.
6. No protected file is cut: a test runs every name class of D2 through Read and through Bash, including a symlink and a variable path. The other way round, a test, search, log or diff command whose path holds a protected word is cut.
7. Each kind of D3 has a synthetic case, and every failure line of it is in the replacement.
8. The stored file equals the original output byte for byte, masked values aside, with mode 0600. The size, total and age limits hold, and a link in the store's place means no change.
9. A known secret and a random-looking value are masked in the stored file and in the replacement; commit ids, digests and lock file hashes are not. Output of a credential command or file is neither cut nor stored.
10. Malformed input, an unknown shape, an unwritable store and a timeout leave the original output.
11. A broken store and a broken cut are each reported once at the next session start, and a healthy one prints nothing.
12. `find` returns the line that holds a known word from a stored output, with and without FTS5, and never reads another repository's outputs.
13. The existing gates judge `<heavy command> | output.py show` as they judge the heavy command alone.
14. The added time per call is measured on small and large outputs and reported in the pull request.
15. One live Claude Code session, with context-mode disabled only in that test setup, shows the replacement in the main session, in a subagent and in a delegated run in the shared sandbox, whose store is gone after the run.
16. On the recorded sample of part H, no rule file is cut and no failure line is lost, and every row has a measured value. No text claims a general advantage over context-mode.

## Not here

Paid evaluation runs, removing context-mode from any install, and any text added to prompts.
