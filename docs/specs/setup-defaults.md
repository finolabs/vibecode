# Setup defaults: seeded models and a recommended assignment

Status: implemented; for 0.3.5: `agent_scan.py` proposes the tier table's model ids, `matrix_setup.py recommend` builds a recommended assignment; live-host interviews unverified.

Narrowed by [setup-simple.md](setup-simple.md) (owner decision, 15/12/2026): the recommended assignment and the work types are rows of the setup table under one approval; where they disagree, that document wins.

This document extends [agent-scan-and-consolidation.md](agent-scan-and-consolidation.md), [assignment-matrix.md](assignment-matrix.md) and [plan-kind.md](plan-kind.md). Where they disagree, this document wins.

## Why

Every user typed full model ids during `/setup scan` and answered one question per role in `/setup roles`. Most answers were the same for everyone: the ids in the plugin's own tier table and "review with another family". The owner asked for those common parts to ship as defaults so setup takes fewer steps, while personal extra installs (a second Claude Code or Codex home) stay declared by the user.

## Design

1. **Seeded model list.** `model_table.py` (in `setup`) reads the tier table of `delegate` (`references/models.md`) at run time: the `| Tier | ... |` table, its frontier, strong and fast rows, the ids in backticks of each family's column, and for Claude Code, whose column names models in words, `claude-<name>-<version>` (`Opus 5.5` becomes `claude-opus-5-5`). No id is written in code, so a new table flows through. `agent_scan.py` puts those ids in the preview row of each present family with no confirmed models and prints `Proposed from the plugin tier table for <agent>: ...` and that they are not verified against the user's account. The existing save question confirms them; `--models` edits them. A confirmed list is kept; `--refresh-models` proposes the table's ids for every present family, still written only with `--yes` and the digest. Nothing is probed.
2. **Recommended assignment.** `matrix_setup.py recommend` is read-only like `choices`. From the present families only (never an extra install such as `claude<name>` or `codex<name>`, unless the user gives it work types, item 3) it prints one line per family with `levels 1-5`; the review roles (code-review, security-review, navigator, advisor, ui-review, docs-review) go to the strongest present family other than the coordinator's, and `plan` to the family with the strongest planning model, the coordinator's included. Strength is the best tier the table names for the family, ties broken by the capability order for code (Claude Code, Codex, Antigravity, ZCode); a family the table names no model for is not recommended. The judge is host. `matrix.md` asks "Use the recommended assignment?" first, when no matrix is set or the user asks; yes goes to the existing preview, save question and digest-bound apply; no falls back to the per-role questions.
2a. **A current scan.** `recommend` returns `recommend: false` unless the inventory is current (not missing, unreadable or older than 30 days), and then trusts only helpers recorded present in that scan; nothing is probed live, so a helper removed after the scan stays recommended until the next `/setup scan`. The recommendation answer only leads to the preview; the separate save question authorizes the write.
3. **Work types** (owner decision, 01/12/2026). A work preference that lived only as prose in `host.md` never reached `route_pick.py`, which reads only the matrix's `works on` types, and only when the coordinator passes `--type`. `/setup roles` and `/setup delegation` now ask which types of work go to which helper first as a normal question (Quick mode too); the recommended assignment names none unless the user does, through `recommend --works <helper>=<types>`, which accepts any present helper `choices` lists, an extra install such as `claudealt` included (it gets its own `levels 1-5` line). `delegate` "Route" passes `--type` for such an implementation task only (never with a review or `plan` kind, where role routing wins, because `--type` filters out the role holder when its line lacks the type), reruns without it on `no preference`, and asks the user once to move a prose preference into the matrix (advisory, agent judgment).
4. **Reading the table safely.** `model_table.py` opens `delegate/references/models.md` one component at a time below the installed skills folder with no-follow, so no symlink can redirect the read, and refuses a file over 64 KiB. It accepts the table only whole and only when the file holds exactly one table headed `Tier`: one header naming known families, a separator row and the frontier, strong and fast rows in order, each as wide as the header; anything else reads as no table. A proposed list longer than the scan's 200-character cell is not proposed, so no id is written half.
5. **Fallbacks.** With only the coordinator's family present, or no coordinator recorded, `recommend` says there is nothing to recommend and setup asks as before. `setup` stays installable alone: without `delegate` beside it the table is missing, the scan asks for ids as before and `recommend` says the table is not available.

## Limits

- Proposed ids come from the plugin's table, not the user's account or plan; a model the account lacks stays listed until the user edits it.
- The recommendation replaces a matrix already set (its types, models rules and levels); `matrix.md` says so before the question and offers it only when no matrix is set or on request.
- The rework limit is not asked on the recommended path; it keeps its current value (2 when absent).

## Verification

`tests/test_agent_scan.py` (seeded ids come from the table, a confirmed list is kept without a yes, refresh writes only after a yes, a missing table asks as before) and `tests/test_matrix_setup.py` (`recommend` excludes extra installs, picks a non-coordinator family for review roles, handles a single family and a missing table).
