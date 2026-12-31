# Review kinds: a pull request's reviews follow its content

Status: implemented; in 0.3.5; owner decisions 29/11/2026; the Reviews rule change in `CLAUDE.md` approved by the owner on 30/11/2026 with one change (decision 7).

## Why

Until this spec every pull request outside a narrow low-risk lane needed a posted code review and a posted security review. Three reviewer families can review (Claude, Codex, Antigravity), and many pull requests change only documentation, where a security review finds nothing to review and a code review spends a family's quota on prose. A UI review was opt-in per repository, so a frontend change in a repository that had not named `review` got none. The owner asked (29/11/2026) that the reviews a pull request needs follow what it actually changes.

## Settled decisions

| # | Decision | Owner's answer (29/11/2026) |
| --- | --- | --- |
| 1 | Who decides | A script computes the required floor of review kinds from the pull request's changed paths and, for manifests and catalogs, their content; `merge_check.py` enforces that floor. The agent may add kinds from context but never remove one. A file the script cannot classify with certainty sets the floor to code + security. |
| 2 | Docs-only pull requests | One `kind=docs` review, and no code or security review. Docs-only means Markdown, specs, help, README and similar, with no script, hook, manifest or instruction file touched. The docs review checks accuracy against the code, links, generic content, and that no secrets or machine paths appear. |
| 3 | Instruction files | Any `SKILL.md`, `CLAUDE.md`, `AGENTS.md`, `rules/` and agent definitions count as code: they get code + security. |
| 4 | UI review | Required for additions, modifications and renames in the UI classes below. Deletions need code and security. Old router markers carrying `ui=yes` still count. |
| 5 | `docs-review` role | A new matrix role (`assignments.py` `ROLES`, `matrix_setup.py` choices, the setup role questions, `review_route.py --kind docs`). With no owner it falls back to the code-review owner. |
| 6 | The low-risk lane folds into docs | Changelog and root-document edits become docs. Manifest version bumps, the post-release record and catalog pins keep their strict conditions, but are reviewed as `kind=docs`. The one-pass-posts-both-markers mechanism goes away. |
| 7 | Diagram sources | The repository's static illustrations keep docs + ui (owner, 30/11/2026). From 0.4.4 this requires a declaration at the pull request's base. Other diagram HTML follows the UI class. |

## The classifier

`merge_check.py` lists the files changed from the merge base to the head and gives each file a set of kinds. The floor is the union. A renamed file is classified under both names.

| Class | Paths | Kinds |
| --- | --- | --- |
| Static diagram source | an `.html` or `.htm` file directly in `docs/diagrams/` with the base declaration below | docs + ui |
| UI | extension `.tsx`, `.jsx`, `.vue`, `.svelte`, `.astro`, `.html`, `.htm`, `.css`, `.scss`, `.sass`, `.less`; `tailwind.config.*`; design tokens with the extensions below | ui + code + security |
| Instruction | a file named `SKILL.md`, `CLAUDE.md`, `AGENTS.md` or `GEMINI.md`, or `CLAUDE.*.md` / `AGENTS.*.md`; `copilot-instructions.md`, `*.instructions.md`, `*.prompt.md`, `*.agent.md`, `*.chatmode.md`; any file in a `rules/`, `agents/`, `commands/` or `prompts/` folder; any file under `.github/`, `.claude/`, `.codex/`, `.agents/`, `.specify/`, `.cursor/`, `.gemini/`; Markdown inside a `skills/` folder, except a `skills/help/references/` folder | code + security |
| Tests and evals | any file in a `tests/`, `test/` or `evals/` folder | code + security |
| Tool folders | any file in a `scripts/`, `hooks/` or `bin/` folder, whatever its extension | code + security |
| Plugin manifest | `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, `.antigravity-plugin/plugin.json` | docs when modified only in its top-level `"version"`, else code + security |
| Plugin catalog | `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json` | docs when modified only in existing entries' `source.ref` (to a release tag) and descriptions, else code + security |
| Docs | extension `.md`, `.mdx`, `.markdown`, `.rst`, `.adoc`, `.txt`; raster images (`.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`); a root `LICENSE`, `NOTICE` or `AUTHORS` file | docs |
| Everything else | scripts, hooks, workflows, configuration, `.svg`, files with no known extension, and any status other than added, modified, removed or renamed (a mode change, a copy) | code + security |

Rules, in order, the first that matches wins: manifest, catalog, tests and evals, tool folders, instruction, diagram source, UI, docs, everything else (a catalog under `.agents/` is a catalog, not an instruction file). Names compare case-insensitively.

- **Design tokens.** `tokens.*`, `design-tokens.*`, `*.tokens.json` and files under `tokens/` or `design-tokens/` qualify by name only with `.css`, `.scss`, `.sass`, `.less`, `.json`, `.js`, `.mjs`, `.cjs`, `.ts`, `.tsx`, `.yaml`, `.yml` or `.toml`. Other token paths keep code and security and can qualify for UI by the regular UI rules.
- **Removed UI files.** A deletion needs code and security, including for a static diagram. Renames still use both names.
- **Location and role before extension** (code and security review of this pull request, 30/11/2026; the owner approved the matching `CLAUDE.md` text on 30/11/2026, with release records and the spec index as docs whatever they change): a Markdown file under `.github/`, in a tool folder or named as an agent, prompt or instruction file configures a tool or an agent, so it is never docs.
- **A regular file only.** A docs or diagram file, and a manifest or catalog under its docs condition, counts as docs only when it is a regular file (git mode `100644`) on each side it exists (the head for an added file, the base for a removed one, both for a modified one, the old name at the base and the new name at the head for a rename). Read modes from local comparison entries or the Git tree API at the merge base and head. A symlink, an executable, a submodule, a truncated tree or an unreadable mode gives code + security.
- **The docs kind** is required only when the floor has no code kind. A pull request that touches code and docs gets code + security; the code review reads the docs in it.
- **A capped comparison.** At 300 files, use the local Git objects for the exact base and head, with a single merge base. When the commits are unavailable locally, read every pull request files page and verify that the file count, base and head match the pull request. An unreadable or incomplete file list gives code + security and a reason under the ordinary gate. Auto-merge and unit review require the full list. Unreadable manifests and catalogs are code + security.
- **The release record** (`docs/specs/release-X.Y.Z.md`) and the spec index are Markdown, so they are docs whatever they change; the strict post-release condition no longer decides the review kind, and `merge_check.py` drops the lane's release-record and index checks (decision 6).
- **Docs inside skills.** A skill's Markdown is the instruction an agent follows, so it is code + security (decision 3). The `help` skill's references are user help (decision 2's "help"), so they are docs; its `SKILL.md` stays instruction.
- **Static diagram sources** require one exact standalone `Diagram sources: static` line in a root `CLAUDE.md` or `AGENTS.md` at the pull request's base commit. Fenced examples and comments are ignored. An absent, unreadable, malformed or repeated declaration leaves diagram HTML in the UI class. With the declaration, a docs review checks what static diagrams say and a UI review checks how they render. The exception applies only to regular `.html` and `.htm` files directly under `docs/diagrams/`. The base declaration also enables the advisory note for changes outside the release's diagram pull request.

### What the agent may add

The router marker in the pull request body may name extra kinds with an `add=` suffix: `<!-- fnl-router depth=NORMAL trigger=none add=security,ui -->` (any of `code`, `security`, `docs`, `ui`, comma-separated). `merge_check.py` adds them to the floor; it never removes a kind. The older `ui=yes` suffix still parses and adds `ui`; `ui=no` still parses and removes nothing.

## Markers

The review marker grammar gains one kind: `<!-- fnl-review kind=(code|security|docs|ui) head=<sha> verdict=(APPROVE|REWORK) -->`. `post_review.py` posts `kind=docs` like the others and refuses a new marker that carries `lane=yes`. The metrics hook reads a docs marker and records no review event, as for a UI marker (the review event kinds stay code and security).

For each required kind the latest unedited marker for the head from a writer must be APPROVE, as before. The docs kind takes the latest of its `kind=docs` and `kind=code` markers, so a code review of a docs-only pull request counts as its docs review (the docs role falls back to the code-review owner, decision 5). An old `lane=yes` marker counts only toward the docs kind; on a code or security kind it blocks with a line saying the lane no longer applies. A UI marker never stands in for another kind.

`merge_check.py` prints the floor as one line, for example `kinds: docs (every changed file is documentation)` or `kinds: code security ui (UI: web/app.tsx)`, naming at most three files per class. File names come from the verified comparison.

### `--kinds` and `--lane`

`merge_check.py <n> --repo o/n --kinds` prints the per-file reasons and the floor and exits 0. `--lane` stays as an alias that prints the same and exits 0 only when the floor is docs alone (`LANE OK: docs review only`), 1 otherwise, so older callers keep working.

### Independence and the same-family fallback

With `--independent`, the families checked are those of the required review kinds among code, security and docs. For a docs-only pull request that is the docs reviewer's family, routed by `review_route.py --kind docs`. The same-family fallback (lease and recorded) applies kind by kind in the same way; a docs marker needs the fallback reviewer line the code and security markers need today. The two-model rule for changed enforcer scripts or instruction files can only arise with code + security, since such files are never docs.

## Routing

`review_route.py --kind docs` picks the `docs-review` role's owner when that family is present, is not the author and is not out of quota; otherwise it routes the review as a code review (decision 5). `--lane` becomes an alias of `--kind docs`. `assignments.py` accepts `docs-review` in a line's `roles`, `matrix_setup.py choices` lists it, and the session-start roles line prints `docs review <family>` only when the role is assigned.

## Rule changes

The Reviews section of `CLAUDE.md` and [Pull requests](../../skills/review/references/pull-requests.md) rule 4 stop saying every pull request needs code + security; they say the required kinds come from `merge_check.py`'s floor (enforcer: `merge_check.py`). The low-risk lane paragraph becomes the docs class with its strict manifest, catalog and release-record conditions. The owner's yes on that text comes before the enforcer change merges.

## Out of scope

- A relayed docs review: the relay receipt's `kind` field in the metrics schema stays code or security, so `post_review.py` refuses a relayed `kind=docs` post until a separate change widens the schema and `PRIVACY.md`.
- Classifying by diff content beyond manifests and catalogs (for example, a Markdown change that only fixes a typo inside a skill is still code + security).

## Acceptance

| # | Check | Expected |
| --- | --- | --- |
| A1 | Only `README.md`, `docs/specs/x.md` and `skills/help/references/map.md` change | floor `docs`; one approving `kind=docs` (or `kind=code`) marker passes; no security marker needed |
| A2 | `skills/x/SKILL.md`, `CLAUDE.md`, `rules/a.md` or `agents/reviewer.md` changes | floor `code security` |
| A3 | A `.py`, `.sh` or `hooks.json` file changes | floor `code security` |
| A4 | `web/app.tsx`, `styles/main.css` or `tailwind.config.js` changes | floor `code security ui`; a missing UI marker blocks, whatever `## Agent skills` says |
| A5 | A file with no known class (`Makefile`, `logo.svg`) or an unreadable file list | floor `code security` |
| A6 | Docs plus a script | floor `code security`, no docs marker needed |
| A7 | Plugin manifest version bump or catalog pin with `CHANGELOG.md` | floor `docs`; any other manifest change is `code security` |
| A8 | `add=security` in the router marker of a docs-only pull request | floor `docs security` |
| A9 | `review_route.py --kind docs` | the `docs-review` owner when available, else the code-review pick |
| A10 | Only `docs/diagrams/x.html` (with or without `README.md`) changes | floor `code security ui` by default or `docs ui` with a valid base declaration. A script beside it requires `code security ui` in either case. |
| A11 | `.github/copilot-instructions.md`, `.github/pull_request_template.md`, `scripts/notes.md`, `hooks/x.md` or `docs/a.prompt.md` changes | floor `code security` |
| A12 | `README.md` becomes a symlink or executable, or its mode cannot be read | floor `code security` |
| A13 | `review_route.py` with any two kinds (`security,docs`, `code,docs`) | one row per kind; only `code,security` can share one run |
