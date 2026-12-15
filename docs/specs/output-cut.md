# Cutting large tool output

Status: draft; for 0.4.1; scope is an owner decision of 15/12/2026. The rule text in part F and the default wait for the owner, and no hook code lands before they are approved.

Most of what enters a coding agent's context is tool output that the agent reads once. This spec keeps the useful part in the context and the rest in a local file, while rules are always read whole.

## Decisions settled (owner, 15/12/2026)

- The plugin builds this itself and does not integrate with [context-mode](https://github.com/mksglu/context-mode), an existing plugin for the same problem. Whole rules must never be cut, and that plugin was found to cut them, with no exemption setting found. Its license (Elastic License 2.0) is not OSI-approved, so none of its code is copied here.
- An automatic hook is part of 0.4.1. The threshold is 4,096 bytes.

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
| More detail from a cut output | `grep` on the stored file, or a ranged read of it |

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

Needs rule text F1.

**D1. When it acts.** One `PostToolUse` hook for `Bash` and `Read` replaces the output only when all of this holds:

- Bash: standard output and error together are above 4,096 bytes, the result is text, was not interrupted, is not a background start and was not already saved by the host.
- Read: a text file above 4,096 bytes, read without `offset`, `limit` or `pages`.
- Nothing in D2 applies, and the replacement is at least a quarter smaller than the original.

**D2. Never cut.** These pass unchanged:

- Skills, references, rules, agent definitions, `SKILL.md`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `AGENTS.afk.md`, `GEMINI.md`, the host config, a constitution, briefs, notes, handovers and memory files, by the name given and by the resolved path. One list in the script holds these names.
- A Bash command that names such a file, or that prints a file whose name it takes from a variable, a substitution or a wildcard.
- This plugin's commands that print rules, a brief or a handover.
- Any read of a stored output.
- An output in which `secret_patterns.py` finds a secret: it is neither cut nor stored.
- Worker mode inside the shared sandbox, where the store is not writable. The sandbox policy does not change.

**D3. What the agent gets for Bash**, in this order: one line with the original size, the line count and the stored file's path; every line that shows a failure, with its line number; the first and last lines, up to the threshold. Other fields of the tool result stay as they were. Failure lines are never dropped: when they alone make the result too large for D1, the original passes unchanged. Failure words are one fixed list in the script, matched without regard to case.

**D4. What the agent gets for Read**: the first lines up to the threshold and one line with the total size, the line count and the instruction to read on with a range. Nothing is stored, because the file itself is there.

**D5. The store.** `state/output/` under the canonical data root: folder mode 0700, files 0600, created new with a random name, no link followed. At most 8 MiB per output and 64 MiB in all. A file older than 24 hours is removed at the next write, and the oldest go first when the total is full. `/status purge` empties it. Nothing is sent anywhere.

**D6. Doubt.** Any error, a timeout, an unknown shape, a full or unsafe store: the hook prints nothing and the original output stays. It never denies a tool, always exits 0 and records no metrics event.

**D7. Switches.** `FNL_OUTPUT_CUT=off` disables it. Whether it is on by default or turned on in `/setup` is the owner's choice (part F).

**D8. With context-mode active** both plugins may replace the same output, and the result is undefined. `/setup doctor` names the conflict. The plugin never disables or removes another plugin.

## E. Guidance

Parts A and B are the guidance. No search index is built: `grep` and ranged reads cover the stored file.

## F. For the owner

**F1. Rule text** (a new scoped exception in `CLAUDE.md`; `PRIVACY.md` gains the section "Output cutting" with the same text):

> Sixteenth scoped exception (owner decision, pending; design in `docs/specs/output-cut.md` part D): the output hook on Claude Code. It is one `PostToolUse` hook for `Bash` and `Read` in its own group, never in the metrics group, launched as the run-name gate is. It reads the hook input's `tool_name`, `tool_input`, `tool_response` and `cwd`. When a successful text output is above 4,096 bytes and no exemption of the spec applies, it replaces what the model sees with a shorter form: for Bash the size, the stored file's path, every line that shows a failure and the first and last lines; for a whole-file Read the first lines and how to read on. Instruction files, skills, references, briefs, notes, handovers, memory files, ranged reads, stored outputs and any output in which a secret is found are never replaced. For Bash it stores the whole original output, and nothing else, in `state/output/` of the data root's private state folder (owner-only, at most 8 MiB per output and 64 MiB in all, removed after 24 hours at the next write). This is the one place where the plugin stores command output. It never changes the command or a file, never denies or blocks anything, always exits 0, records no metrics event and sends nothing anywhere. On any error or doubt the original output stays. `FNL_OUTPUT_CUT=off` disables it. It does not cover Codex or Antigravity. No code for it lands before this rule is merged or approved by the owner with its pull request.

**F2. Default.** Recommended: off until the user turns it on in `/setup`, with a question of its own, because it writes command output to disk. Added to F1 in that case: "It is off unless the user turned it on in `setup` with a consent question of its own, recorded as on in the `output_cut` area of the canonical machine settings; if that cannot be resolved it is off." The other choice is on by default, with the off switch.

## Units and order

| Unit | Parts | Pull request | Waits for |
| --- | --- | --- | --- |
| Spec | this file and its index row | one, docs only | nothing |
| U1 | A, B, C | one | nothing |
| U2 | D, with its setup question if opt-in | one | F1 and F2; the setup question also waits for the 0.4.1 setup redesign |

## Acceptance criteria

1. The session-start text, its compaction form, the brief template, the generated review brief and both reviewer agents contain the A1 rule, and the token-budget test passes without a raised ceiling.
2. The division table exists once; the skills that need it point to it.
3. Each in-scope script has a synthetic large case: default output is at most 4,096 bytes, the verdict is first, and the omitted count and flag are last. `--full` prints everything.
4. A case with more than 4,096 bytes of blockers prints every blocker and keeps its exit code.
5. Existing parsers of those scripts pass their tests with no changed format.
6. No protected file is cut: a test runs every name class of D2 through Read and through Bash, including a symlink and a variable path.
7. Every failure line of a large synthetic test run is in the replacement.
8. The stored file equals the original output byte for byte, with mode 0600. The size, total and age limits hold, and a link in the store's place means no change.
9. A secret in the output means no cut and no stored file.
10. Malformed input, an unknown shape, an unwritable store and a timeout leave the original output.
11. The added time per call is measured on small and large outputs and reported in the pull request.
12. One live Claude Code session, with context-mode disabled only in that test setup, shows the replacement for Bash and Read, in the main session and in a subagent.
13. After a trial on real sessions, a report compares the bytes entering the context and the number of outputs opened again, before and after. The Read cut stays only if few files are opened again.

## Not here

Paid evaluation runs, removing context-mode from any install, cutting output on Codex or Antigravity, a search index and other tools' output.
