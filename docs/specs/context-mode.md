# Working beside context-mode

Status: draft; for 0.4.1; scope is an owner decision of 15/12/2026. The rule texts in part F wait for the owner, and no gate or companion code lands before they are approved.

[context-mode](https://github.com/mksglu/context-mode) is a separate plugin that keeps large tool output out of the model's context. When both plugins run, an agent can receive half of a rule file without noticing, and can run commands that this plugin's gates never see. This spec closes both gaps and shortens this plugin's own output.

## Goal and limits

An agent follows whole rules, the gates judge the same commands whichever tool carries them, and routine script output stays small.

- Support is optional. Nothing is bundled, nothing depends on context-mode, and the plugin behaves the same without it.
- `ctx_resume` does not replace a handover: its reply is capped at 2,048 bytes.
- The context-mode Gateway is out of scope.
- Codex and Antigravity with context-mode are unmeasured, so this spec claims nothing about them.
- No token saving is claimed. It has not been measured.

## Evidence

Measured on one macOS machine from Claude Code transcripts of 09/12 to 15/12/2026, with context-mode 2.2.20.

| Fact | Value | Limit of the evidence |
| --- | --- | --- |
| Reads of rule or brief files that were cut | 377, of which 140 in subagents | files matched by name |
| Reads without a range that were cut | 443 of 2,633 | |
| Reads with `offset` or `limit` that were cut | 0 of 2,348 | |
| Markdown files under `skills/` above 4,096 bytes | 99 of 188 | |
| `ctx_execute` calls with test-like text and no `heavy_run` | 17 of 1,466 | text match; not confirmed as bypasses |
| `ledger.py summary`, default output | 42,457 bytes | one machine's ledger |
| `ledger.py open`, default output | 7,414 bytes | same |
| The help text of `ledger.py start` | 5,725 bytes | |

From the context-mode 2.2.20 README, "How it works": a whole-file Read above 16,384 bytes is stopped, a ranged Read runs, and any tool output above 4,096 bytes is replaced by its best-matching parts. The README also says that the host's Bash deny and ask rules apply to `ctx_execute` and `ctx_batch`. One side effect was seen on 15/12/2026: a deny rule for a command named `pass` also stopped a Python script that used the keyword `pass`.

No setting that exempts a path from the cut was found; the search was not exhaustive.

## A. Whole rule files

**A1.** Skills, references, briefs, handovers, `host.md` and scoped instruction files are read to their last line with the host's file-read tool, using a start line and a line limit, in as many parts as needed. They are never read with `cat`, a shell excerpt or a search tool when the agent is about to follow them.

**A2.** The rule reaches every reader:

| Reader | Carrier |
| --- | --- |
| Coordinator | one line in the session-start text, kept in the text printed after a compaction |
| Delegated run | one line in the brief template and in the generated review brief |
| This plugin's reviewer agents | one line in `agents/reviewer.md` and `agents/security-reviewer.md` |
| Other subagents | the line the coordinator copies into the prompt |

**A3.** The line names no plugin and no host tool beyond "file-read tool", so it holds on every host and without context-mode.

Enforcer: agent judgment, advisory.

## B. Division of work

One table in `coding-router`'s references is the only home for this; other skills link to it by skill name.

| Work | Tool |
| --- | --- |
| Rules, briefs, handovers, code about to be edited | file-read tool with a range |
| Counting, filtering or searching logs, large JSON, long listings | `ctx_execute` when present, else a short script that prints only the answer |
| Tests, `delegate_env.py` dispatches, commands that write to Git | Bash only |

Enforcer: agent judgment, advisory; part D stops the cases it can classify.

## C. Short script output

**C1.** A script in the list below prints at most 4,096 bytes (UTF-8, standard output and error together) by default. The verdict comes first.

**C2.** When detail is left out, the last line gives the number of omitted items and the exact flag that prints them (`--full`). No new file is written for this.

**C3.** A failure, a blocker, a refusal, a missing check or a stop line is never left out or shortened. When those alone pass 4,096 bytes, the script prints all of them and goes over the limit.

**C4.** Exit codes do not change. Machine-readable output (`--json`, or a format another script parses) does not change and is exempt. Before a default changes, every consumer that parses it is traced and either keeps its format or moves to the full flag.

**C5.** The help text of a single command is in scope; it may point to the reference file for long explanations.

In scope: `ledger.py` (`summary`, `open`, the help text of `start`) and any other user- or agent-run script that a synthetic large case shows above the limit: `worktree_sweep.py`, `merge_check.py`, `review_route.py`, `log_scan.py`, `handover_survey.py`, `checkup.py`, `usage.py`, `select_tests.py`, `test_summary.py`, `verify_claim.py`, `checks.py`. A script already under the limit in its large case is left alone.

Enforcer: a test per listed script with a synthetic large case.

## D. Gates and the context-mode tools

Needs rule text F1.

**D1.** The heavy-job gate, the run-name gate and the auto gate also judge the two tools that run shell commands. Accepted names are exactly `mcp__plugin_context-mode_context-mode__ctx_execute`, `mcp__plugin_context-mode_context-mode__ctx_batch`, `mcp__context-mode__ctx_execute` and `mcp__context-mode__ctx_batch`.

**D2.** What is read:

| Tool | Read | No decision |
| --- | --- | --- |
| `ctx_execute` | `code`, only when `language` is exactly `shell` | any other language, a missing or non-text field |
| `ctx_batch` | each text in `commands`, judged on its own; one match is enough | `commands` is not a list of texts |

Each text is judged by the same reader as a Bash command. Code in another language that starts a shell command is not judged. This gap is stated in the docs.

**D3.** Per gate:

| Gate | Decision on these tools |
| --- | --- |
| Heavy-job gate | same denial as for Bash |
| Auto gate | same denial, the same single claim shared with Bash and the file tools |
| Run-name gate | denies a `delegate_env.py` dispatch whose id has an open ledger record, because these tools carry no description to compare; a fixed message says to start it through Bash, followed by the expected label and log name under the existing limits |

**D4.** Existing limits stay: input size, time bound, launch form, error behavior (no decision), off switches, metrics rules and no storage of the command. Tool names outside D1 are never judged.

**D5.** The heavy-job gate was turned on by consent for Bash. An installed hook keeps its old matcher until the user accepts a new preview in `/setup`; `/setup doctor` and an upgrade note say so. The other two gates ship in the plugin manifest and change with the update.

## E. Companion entry

Needs rule text F2, and lands after the setup redesign of 0.4.1 so that the setup files change once.

**E1.** `setup`'s companion data gains one entry: source, license (Elastic License 2.0, stated as not OSI-approved), Node requirement, the publisher's install command for Claude Code, check date, data note (local database under `~/.context-mode`, network calls the README lists) and the fallback (ranged reads and short script output). It is offered, never installed, like the other entries. The README credits it.

**E2.** `/setup doctor` is silent when context-mode is absent. When it is enabled but its tools are missing from the session, or its own `ctx_doctor` reports a failed row, the doctor reports "broken", names the failed row and prints the publisher's repair step. It repairs nothing. Enforcer: agent judgment, advisory.

**E3.** Troubleshooting help explains a cut read, a denied whole-file read and the deny-rule side effect above. It never suggests rewording a command to get past a deny rule.

## F. Rule texts for the owner

**F1. Gates** (added to `CLAUDE.md` after the fifteenth scoped exception; `PRIVACY.md` carries the same text):

> Scoped widening of three gates (owner decision, pending; design in `docs/specs/context-mode.md` part D): on Claude Code, the auto gate, the heavy-job gate and the run-name gate may also judge a call of the context-mode plugin's `ctx_execute` and `ctx_batch` tools, under the four exact tool names the spec lists. They read only `language` and `code` of `ctx_execute`, and only when `language` is `shell`, and the texts in `commands` of `ctx_batch`, with the same reader, limits, off switches, error behavior and storage rules as for a Bash command. The auto gate and the heavy-job gate deny exactly what they deny for Bash. The run-name gate denies a `delegate_env.py` dispatch with an open ledger record in these tools, because they carry no description, with one fixed message that says to start it through Bash and the expected label and log name. Code in another language is no decision. An installed heavy-job gate covers these tools only after the user accepts the new preview in `setup`. No code for this lands before this rule is merged or approved by the owner with its pull request.

**F2. Companion license** (added to "Compose before you build"):

> One exception to the OSI license condition (owner decision, pending): `context-mode` (Elastic License 2.0, source-available) may be listed as an optional companion. The plugin bundles none of its code, never installs it, never requires it and states its license wherever it offers it. Every other condition of this rule still holds, and no other non-OSI tool is covered.

## Units and order

| Unit | Parts | Pull request | Waits for |
| --- | --- | --- | --- |
| Spec | this file and its index row | one, docs only | nothing |
| U1 | A, B, C | one | nothing |
| U2 | D | one | F1 approved, and the 0.4.1 run-name change merged (same gate file) |
| U3 | E | one | F2 approved, and the 0.4.1 setup redesign merged (same setup files) |

## Acceptance criteria

1. The session-start text, its compaction form, the brief template, the generated review brief and both reviewer agents contain the A1 rule, and the token-budget test passes without a raised ceiling.
2. The division table exists once; the skills that need it point to it.
3. Each in-scope script has a synthetic large case: default output is at most 4,096 bytes, the verdict is first, and the omitted count and flag are last. `--full` prints everything.
4. A case with more than 4,096 bytes of blockers prints every blocker and keeps its exit code.
5. Existing parsers of those scripts pass their tests with no changed format.
6. For each gate and each D1 tool name: a command denied in Bash is denied, the same command in another language is no decision, malformed input is no decision, and an unlisted tool name is no decision. Each test fails without the change.
7. In `ctx_batch`, one matching command among harmless ones is enough.
8. The run-name gate denies a context-mode dispatch with an open record, and makes no decision for an unknown or closed id.
9. An installed heavy-job gate with the old matcher keeps working, and the doctor names the missing coverage.
10. `/setup` offers the companion with its license and installs nothing; the doctor is silent without context-mode.
11. One live Claude Code session with context-mode shows the denial for each gate. Until then the status line says live behavior is unverified.

## Not here

Paid evaluation runs, the size of any token saving, context-mode on Codex and Antigravity, and a reader for shell commands started from other languages.
