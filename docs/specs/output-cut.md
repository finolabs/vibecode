# Cutting large tool output

Status: draft; for 0.4.1; scope, the rule text (I1) and the default (I2) are owner decisions of 15/12/2026. Nothing is built yet.

Most of what enters a coding agent's context is tool output that the agent reads once. This spec keeps the useful part in the context and the rest in a local file, while rules are always read whole.

## Decisions settled (owner, 15/12/2026)

- The plugin builds this itself and does not integrate with [context-mode](https://github.com/mksglu/context-mode), an existing plugin for the same problem. Whole rules must never be cut, and that plugin was found to cut them, with no exemption setting found. Its license (Elastic License 2.0) is not OSI-approved, so none of its code is copied here.
- An automatic hook is part of 0.4.1. The threshold is 4,096 bytes.
- The result must offer every advantage of that plugin, do better, and have none of its weaknesses. No text claims this until part H is measured.

- The rule text of part I is approved, and the hook is off until the user turns it on.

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
- Codex has `PostToolUse`, but a hook can replace a result only by blocking with feedback. Antigravity is unverified. The hook covers Claude Code only.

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

One table in `coding-router`'s references is the only home for this; other skills link to it by skill name.

| Work | Tool |
| --- | --- |
| Rules, briefs, handovers, code about to be edited | file-read tool with a range |
| Counting, filtering or searching logs, large JSON, long listings | a command or short script that prints only the answer |
| More detail from a cut output | `output.py find`, `grep` on the stored file, or a ranged read of it |

Enforcer: agent judgment, advisory.

## C. Short script output

**C1.** A script in the list below prints at most 4,096 bytes (UTF-8, standard output and error together) by default. The verdict comes first.

**C2.** When detail is left out, the last line gives the number of omitted items and the exact flag that prints them (`--full`). The script writes no file for this.

**C3.** A failure, a blocker, a refusal, a missing check or a stop line is never left out or shortened. When those alone pass 4,096 bytes, the script prints all of them and goes over the limit.

**C4.** Exit codes do not change. Machine-readable output (`--json`, or a format another script parses) does not change and is exempt. Before a default changes, every consumer that parses it is traced and either keeps its format or moves to the full flag.

**C5.** The help text of a single command is in scope; it may point to the reference file for long explanations.

In scope: `ledger.py` (`summary`, `open`, the help text of `start`) and any other user- or agent-run script that a synthetic large case shows above the limit: `worktree_sweep.py`, `merge_check.py`, `review_route.py`, `log_scan.py`, `handover_survey.py`, `checkup.py`, `usage.py`, `select_tests.py`, `test_summary.py`, `verify_claim.py`, `checks.py`. A script already under the limit in its large case is left alone.

Enforcer: a test per listed script with a synthetic large case.

## D. The output hook (Claude Code)

**D1. When it acts.** One `PostToolUse` hook replaces the output only when all of this holds:

- Bash: standard output and error together are above 4,096 bytes, the result is text, was not interrupted, is not a background start and was not already saved by the host.
- Read: a text file above 4,096 bytes, read without `offset`, `limit` or `pages`.
- WebFetch and MCP tools (unit U4): a text result above 4,096 bytes whose shape was confirmed on a live host. Results with an image, a file or an unknown part pass unchanged.
- Nothing in D2 applies, and the replacement is at least a quarter smaller than the original.

**D2. Never cut.** These pass unchanged:

- Skills, references, rules, agent definitions, `SKILL.md`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `AGENTS.afk.md`, `GEMINI.md`, the host config, a constitution, briefs, notes, handovers and memory files, by the name given and by the resolved path. One list in the script holds these names.
- A Bash command that names such a file, or that prints a file whose name it takes from a variable, a substitution or a wildcard.
- This plugin's commands that print rules, a brief or a handover.
- Any read of a stored output.
- MCP servers the user lists as protected, for example a knowledge base that holds rules.
- An output in which `secret_patterns.py` finds a secret: it is neither cut nor stored.
- Delegated runs (worker mode), until gap J1 is settled: most of them run in the shared sandbox, where the store is not writable. The sandbox policy does not change.

**D3. Rules per kind.** The kind comes from the command's own words and the shape of the text. When they disagree, the kind is "other".

| Kind | Kept |
| --- | --- |
| Test run | totals, and every failure block whole |
| Diff | each file with added and removed counts, and the hunk headers that fit |
| Git log | the number of commits and the first ones |
| JSON | the top-level keys or the array length, the type of each, and one example element |
| Page | the headings and the first part |
| Log and other | first and last lines; equal lines in a row shown once with a count |

For every kind, the first line gives the original size, the line count, the stored file's path and the search command of part F. Every line that shows a failure is kept with its line number. Failure words are one fixed list in the script, matched without regard to case. Failure lines are never dropped: when they alone make the result too large for D1, the original passes unchanged. Other fields of the tool result stay as they were.

**D4. Read.** The agent gets the first lines up to the threshold and one line with the total size, the line count and the instruction to read on with a range. Nothing is stored, because the file itself is there.

**D5. The store.** `state/output/` under the canonical data root, one folder per session named by a digest. Folder mode 0700, files 0600, created new, no link followed. The name holds a number and the kind, never the command. At most 8 MiB per output and 256 MiB in all. A file older than 7 days is removed at the next write, and the oldest go first when the total is full. `/status purge` empties it. Nothing is sent anywhere.

**D6. Doubt.** Any error, a timeout, an unknown shape, a full or unsafe store: the hook prints nothing and the original output stays. It never denies a tool, always exits 0 and records no metrics event.

**D7. Switches.** Off until the user turns it on in `/setup` with a question of its own (`output_cut` in the canonical machine settings). `FNL_OUTPUT_CUT=off` disables it.

**D8. With context-mode active** both plugins may replace the same output, and the result is undefined. `/setup doctor` names the conflict. The plugin never disables or removes another plugin.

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

## G. After a compaction

The existing handover stays the carrier. The text printed after a compaction gains at most five stored outputs of this session (number, kind, size) and the `find` command, within the current token ceiling. Nothing is added to later prompts.

## H. Proof of being better

Measured offline, by replaying the same recorded tool outputs through both programs on one machine:

| Measure | Target |
| --- | --- |
| Net saving: bytes kept out, minus bytes opened again, minus text added | higher than context-mode |
| Protected files cut | 0 |
| Failure lines lost in test output | 0 |
| Outages not reported | 0 |
| Return to the same file within five calls | no higher than for uncut outputs; earlier figures, cut against uncut: Bash 93% and 72%, Read 92% and 64% |
| Hook time per call | reported beside context-mode's |

A replay cannot show how an agent reacts to a cut. The return rate therefore comes from a trial on real sessions. If the Read cut fails that row, it is turned off and the owner is told.

## I. Approved rule text

**I1.** (owner, 15/12/2026; a new scoped exception in `CLAUDE.md`; `PRIVACY.md` gains the section "Output cutting" with the same text):

> Sixteenth scoped exception (owner decision, 15/12/2026; design in `docs/specs/output-cut.md`): the output hook on Claude Code. It is one `PostToolUse` hook for `Bash` and `Read`, and for `WebFetch` and MCP tools once their result shape is proven, in its own group, never in the metrics group, launched as the run-name gate is. It is off unless the user turned it on in `setup` with a consent question of its own, recorded as on in the `output_cut` area of the canonical machine settings; if that cannot be resolved it is off. It reads the hook input's `tool_name`, `tool_input`, `tool_response`, `session_id` and `cwd`. When a successful text output is above 4,096 bytes and no exemption of the spec applies, it replaces what the model sees with a shorter form that follows the spec's rules for that kind of output and keeps every line that shows a failure. Instruction files, skills, references, briefs, notes, handovers, memory files, ranged reads, stored outputs, MCP servers the user protects and any output in which a secret is found are never replaced. Except for `Read`, it stores the whole original output in `state/output/` of the data root's private state folder: owner-only, under digests and a kind word, at most 8 MiB per output and 256 MiB in all, removed after 7 days at the next write. This is the one place where the plugin stores tool output. Beside it, it stores integer counters and the last error class. The session-start hook may test the cut on a built-in sample and print one fixed line when it does not work, and after a compaction may list at most five stored outputs by number, kind and size. It never changes a command or a file, never denies or blocks anything, always exits 0, records no metrics event and sends nothing anywhere. On any error or doubt the original output stays. `FNL_OUTPUT_CUT=off` disables it. It does not cover Codex or Antigravity. No code for it lands before this rule is merged or approved by the owner with its pull request.

**I2. Default.** Off until the user turns it on (owner, 15/12/2026). The sentence about the setup question is part of I1 above.

A change of substance to this text goes back to the owner.

## J. Open gaps

| Gap | State | Proposal |
| --- | --- | --- |
| Delegated Claude Code runs are never cut | the store is not writable there, and I1 names one store | J1, needs the owner's yes because it changes I1 |
| Codex | a hook can replace a result only by blocking with feedback | J2, a live check first |
| Antigravity | unverified | a live check first; no promise |
| A secret the scan misses is stored | remains for up to 7 days in an owner-only file | J3 |

**J1. Runs in the shared sandbox.** Each such run already has its own temporary folder, created with mode 0700, writable under the current policy and removed when the run ends. The hook would store there, under `output/`, with the limits of D5. The sandbox policy stays as it is. `find` and `list` work inside the run only; nothing of it reaches the later search across sessions. The cost: the coordinator cannot open a run's stored outputs after the run. The text to add to I1: "In a run that `delegate_env.py` started in the shared sandbox, the store is a folder in that run's own temporary folder, which is removed with it."

**J2. Codex.** The Codex documentation says that a blocking `PostToolUse` hook replaces the result with its feedback while the command stays done. Whether the agent then treats a good command as failed is not known. A trial on a throwaway repository answers it. Extending the rule to Codex is a change of I1 and goes to the owner with that result.

**J3. Missed secrets.** The scan knows token prefixes, bearer headers and sensitive names, not every secret. The limits are the file mode, the 7 days and `/status purge`. The setup question says this in plain words. A shorter time limit is possible at the cost of search across sessions.

## Units and order

| Unit | Parts | Pull request | Waits for |
| --- | --- | --- | --- |
| Spec | this file and its index row | one, docs only | nothing |
| U1 | A, B, C | one | nothing |
| U2 | D for Bash and Read, E1, the rule and privacy text | one | nothing |
| U3 | E2, E3, F, G and the setup question | one | U2 and the 0.4.1 setup redesign |
| U4 | D for WebFetch and MCP | one | U2 and a live check of both result shapes |
| Proof | H | a report, no product change | U2 and U3; U4 for its own rows |

Until U3 lands nobody can turn the hook on through `/setup`, so U2 ships switched off. The trial starts after U3, through that question. Whether U4 stays in 0.4.1 is not decided.

## Acceptance criteria

1. The session-start text, its compaction form, the brief template, the generated review brief and both reviewer agents contain the A1 rule, and the token-budget test passes without a raised ceiling.
2. The division table exists once; the skills that need it point to it.
3. Each in-scope script has a synthetic large case: default output is at most 4,096 bytes, the verdict is first, and the omitted count and flag are last. `--full` prints everything.
4. A case with more than 4,096 bytes of blockers prints every blocker and keeps its exit code.
5. Existing parsers of those scripts pass their tests with no changed format.
6. No protected file is cut: a test runs every name class of D2 through Read and through Bash, including a symlink and a variable path.
7. Each kind of D3 has a synthetic case, and every failure line of it is in the replacement.
8. The stored file equals the original output byte for byte, with mode 0600. The size, total and age limits hold, and a link in the store's place means no change.
9. A secret in the output means no cut and no stored file.
10. Malformed input, an unknown shape, an unwritable store and a timeout leave the original output.
11. A broken store and a broken cut are each reported once at the next session start, and a healthy one prints nothing.
12. `find` returns the line that holds a known word from a stored output, with and without FTS5, and never reads another repository's outputs.
13. The existing gates judge `<heavy command> | output.py show` as they judge the heavy command alone.
14. The added time per call is measured on small and large outputs and reported in the pull request.
15. One live Claude Code session, with context-mode disabled only in that test setup, shows the replacement in the main session and in a subagent.
16. Every row of part H has a measured value before any text compares the two.

## Not here

Paid evaluation runs, removing context-mode from any install, cutting output on Codex or Antigravity, and any text added to prompts.
