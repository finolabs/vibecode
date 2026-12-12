---
name: setup
description: User-run finolabs-vibecode host configuration and instruction files for Claude Code, Codex and Antigravity; a feature by name, instructions, doctor, scan, mode.
disable-model-invocation: true
argument-hint: "[afk | auto-merge | companions | compaction | delegation | metrics | project | quota | release | roles | verify | instructions | convert | rollback | doctor | scan | mode [args]]"
---

# Set up finolabs-vibecode

Show the data root before approvals. In user setup, including named features, follow the `references/core.md` conversion offer before the first machine settings write. See its recovery procedure for rollback.

| Command (Codex: `$setup <word>`) | Loads |
| --- | --- |
| none | the core path below, then the menu |
| `<feature>` | `references/features/<feature>.md` (menu below); another word: list these words, stop |
| `add <x>` / `check` | no alias; say: "The syntax is now `/setup <x>`." (`check`: `/setup doctor`); stop |
| `instructions` | `references/instructions/procedure.md` |
| `convert` | Check and offer conversion in `references/core.md`. For a refused area or already converted install, follow `references/machine-settings.md`; then stop |
| `rollback` | Recovery in `references/core.md` |
| `doctor` | `references/check.md`, then stop |
| `scan` / `mode [args]` | `references/scan.md` / `references/mode.md` |

A plain sentence selects, never answers a consent question. "Install everything" grants nothing. If ambiguous: one clarifying question, then core, never several features at once. Codex forwarding is unverified; use sentences. User invocation is enforced on Claude Code, advisory elsewhere.

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged. All questions: native question tool/shape in `references/interview.md`.

## Core path

A bare run says: "Check: `/setup doctor` (changes no setting)." Show config/scan date; ask one scope question, user, project or both, recommendation first (user on a new computer, project in a repository that is not set up). Follow `references/core.md`.

Read-back: inert facts only. Ask grants separately, beginner and Quick included, with no default.

Offer the beginner path: "Start with only the essential setup questions?"
Yes: Ask only essentials; writes ask first.
No: Choose Advanced or Quick; switch later.
Undo: Switch paths; prior approvals stand.
Choices: "Yes, start with essentials" / "No, choose another path".
If yes: `references/plain-language.md`; run step 1's `onboard first` and steps without questions. Ask only `mode.md` (user), project steps 3, 2 and the menu's threshold; Defer the rest to a later run, feature, `scan` or `instructions`. User scope closes: "To adopt the review gate in a repository, run `/setup` there (project scope)." (advisory).
Otherwise **Advanced** asks each inert item; **Quick** confirms inert defaults once. Ask which.
In every mode these keep their own question: moving the data root and its copy; arming `auto` and the auto gate; filling host config; each Antigravity test-command grant; roles and review posting; the Antigravity hook write; the compaction threshold; each instruction-file write. In Quick mode unknowns stay open.

## Menu

After core, load [references/menu.md](references/menu.md) (`afk`, `compaction`).
