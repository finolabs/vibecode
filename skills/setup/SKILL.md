---
name: setup
description: User-run finolabs-vibecode host configuration and instruction files for Claude Code, Codex and Antigravity, with one Default approval, separate Advanced grants, project scope and doctor.
disable-model-invocation: true
argument-hint: "[project | doctor | <what to change>]"
---

# Set up finolabs-vibecode

| Command (Codex: `$setup <word>`) | Does |
| --- | --- |
| none | Default or Advanced for user settings |
| `project` | Default or Advanced for the repository holding the working folder |
| `doctor` | `references/check.md`: the checks, then one fix per finding, each with its own approval; stop |
| `shorten` | Token saver asks whether to shorten long tool output in `references/features/output.md` |
| `<what to change>` | A sentence runs the flow for selected rows or grants |
| `add <x>` / `check` | no alias; say: "The syntax is now `/setup <x>`." (`check`: `/setup doctor`); stop |

A plain sentence selects rows or grants; it never answers a consent question. "Turn everything on" grants nothing. If ambiguous: one clarifying question, never several features at once. Codex forwarding is unverified; use sentences. User invocation is enforced on Claude Code, advisory elsewhere.

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged. All questions: native question tool/shape in `references/interview.md`. Plain words on request: `plain-language.md`.

Ask “Default or Advanced?” for `/setup` and `/setup project`; “Default (recommended)” first: one screen of suggested changes; “Advanced” second: individual settings. Default saves only after its own neutral approval in `references/default.md`. Advanced settings in `references/core.md` grant nothing. Ask each grant separately, with no default. A targeted sentence opens its Advanced rows or grants. Show the data root before any approval.

## Old words

The words in this table work as the sentences they name, with no notice.

| Word | Opens | Procedure |
| --- | --- | --- |
| `delegation` | helper, assignment, host config and runtime rows; parallel runs in `/setup project` | `features/delegation.md` |
| `output` | `/setup shorten` | `features/output.md` |
| `quota` | grant G13 | `features/quota.md` |
| `afk` | grants G18 to G21 | `features/afk.md` |
| `metrics` | grants G14, G15 | `features/metrics.md` |
| `compaction` | threshold and band rows, then G16, G17 | `features/compaction.md` |
| `companions` | the companions row | `features/companions.md` |
| `instructions` | a draft, then G22 per file | `instructions/procedure.md` |
| `mode [args]` | the mode row, then G2, G3 | `mode.md` |
| `scan` | detect again; the helper rows | `scan.md` |
| `project` | `/setup project` | `core.md` |
| `git` | project Git changes | `features/git.md` |
| `verify` | check, receipt and merge-tree rows, then G23, G24 | `features/verify.md` |
| `release` | the release rows of both scopes, then G25, G26 | `features/release.md` |
| `auto-merge` | G27 (request only) | `features/auto-merge.md` |
| `doctor` | `/setup doctor` | `check.md` |
| `convert` | the doctor's conversion fix | `machine-settings.md` |
| `rollback` | the doctor's recovery fix | `machine-settings.md` |

For `/setup roles`, say "Roles are now part of delegation." Then run the same flow as `/setup delegation`.
