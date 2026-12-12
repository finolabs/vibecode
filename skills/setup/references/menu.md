# Setup menu (after core)

The beginner skips companion questions/extras and the instructions offer. Quick opens `companions` directly unless declined. The beginner and Quick open the `## Native threshold` section of `compaction` directly, with its own question, unless `compaction` is recorded declined; the rest of that feature stays an extra (advisory, agent judgment). Advanced skips recorded declines on a bare run; otherwise interviews, then offers extras. `/setup <feature>` works in either.
Show feature/cost lines in Advanced. Load selected features only. For each extra, ask "Explore <the plain-language goal of this feature>?"
Yes: Open only that interview; no feature setting changes or data is sent by this answer. Each later grant keeps its own approval.
No: Save only <feature>: declined in Setup features in local host.md; leave feature settings unchanged. Ask later with /setup <feature>.
Undo: Run /setup <feature> to revisit it.
Choices: "Yes, explore this option" / "No, skip this option".
Ask `Needs:` separately, once per run: a need this run already answered (the core scan, say) reuses that answer, yes or no (a reused yes never covers a changed preview); declining it ends the dependent feature and never records consent as given.
Menu No: `python3 -I <this skill folder>/scripts/setup_features.py decline <feature> --dry-run`, then repeat with `--yes --token <full token>`; a bare run does not offer it again (`show` lists them); that record is not a consent; `/setup <feature>` always asks again. Companions: own procedure. Last offer instructions here: "Draft instructions for how AI helpers should work with you?"
Yes: Open the instructions interview and draft locally; no instruction file changes before its separate approval. The draft uses your current AI provider.
No: Leave instruction files unchanged; ask later with /setup instructions.
Undo: Discard the draft; saved files have their own backup/undo step.
Choices: "Yes, draft instructions" / "No, leave instructions unchanged".

| Feature | Scope | Holds |
| --- | --- | --- |
| `delegation` | user | helper settings, Antigravity test grants |
| `roles` | user | reviewers, advisor, posting |
| `quota` | user | AI usage checks |
| `afk` | user | away-session permissions and limits |
| `metrics` | user | usage records, retention, progress switch |
| `compaction` | user | conversation limits (Claude Code: all repositories or one) |
| `companions` | user | optional helpers; prints commands only |
| `project` | project | ledger mapping, task file |
| `verify` | project | the repository's check list; runs nothing |
| `release` | project | test points, hosted CI |
| `auto-merge` | user or project | merge without asking when the check passes |

Install nothing (advisory, agent judgment).
