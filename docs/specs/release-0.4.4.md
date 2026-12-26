# Release 0.4.4

Status: in progress; release documents and diagrams merged; the full suite, reviews and owner approval are open.

## Why 0.4.4

Delegated runs start on more supported macOS and Codex setups and give a reason when they cannot start. Routing preserves quota blocks, verification bounds its wait, and the release gate, review router and briefs agree about what the whole version still needs reviewed.

The release also includes [Heavy memory slots](heavy-memory-slots.md) for heavy-job admission and gateway dispatches across projects.

[Default means fast, cheap and autonomous](default-autonomy.md) (owner decision, 26/12/2026) lets the one yes of the Default setup also cover auto-merge into the default branch, review posting, the same-family security fallback and the afk permissions. Setup keeps two modes. An upgrade turns nothing on.

## Implementation pull requests

| PR | Merge | What users see |
| --- | --- | --- |
| #699 | `5c8ff887` | The three hosts report the 0.4.4 development build. |
| #700 | `7f901b8c` | The shared sandbox accepts the protected macOS Cryptex search path. |
| #701 | `2e9f6838` | A sandboxed Codex install can read a shared `config.toml` from another recorded install. The policy check identifies links it cannot read. |
| #702 | `4c11503b` | The auto gate loads on Python 3.9. The doctor checks whether it loads, and the dispatch wrapper names the cause of its own refusals. |
| #703 | `67f48e2a` | An accepted or rejected run can still record quota exhaustion. Advisor and committee routes skip recently blocked installs, ledger starts refuse a mismatched branch without an explicit checkout, and verification reports when it runs out of time. |
| #704 | `09404303` | The release gate, router and review briefs use the whole version’s review requirements. A qualifying release code approval can leave just the fix for the next round. Route evidence limits apply to candidates for the pull request. |
| #705 | `16ce8f53` | Setup writes instructions for additional recorded installs directly under the home directory. After a move, the sandbox names a missing Git folder and points to `git worktree repair`. |
| #706 | `908cb3aa` | Log scans and the output hook mask secrets split by invisible characters. Away-mode inputs screen control and format characters. The wrapper tightens brief and posting checks, and the Claude Code login check bounds its output and process lifetime. |
| #707 | `8ad5c41f` | Review routing and the gate reuse commit evidence during a run, helping long release histories fit within the same lookup budget. |
| #708 | `670a6e64` | Release documents and drift review. The hygiene test knows the doctor's gate probe. |
| #709 | `5b1e39b8` | Five diagram pairs say that the gate names the review kinds. |
| #711 | `4822f9cd` | Tests only: the gate check tests no longer depend on the machine's Python or on the first run of a new executable. |
| #712 | `67851db6` | Antigravity CLI 1.6.4 can run commands in the shared sandbox again. |
| #713 | `bc8a16eb` | An advisor the user named stays available after a recent login or sandbox block, whichever routing source is in use. |
| #714 | `d75b9ada` | A second heavy job can run when memory allows. Each gateway install has one machine-wide dispatch slot. |

## Release gate

- [ ] Merge the last implementation pull request into the version branch.
- [x] Prepare the dated changelog, README, upgrade guidance, release record and three manifests.
- [x] Merge the release preparation pull request into the version branch.
- [x] Resolve the diagram rows through the diagrams pull request. Its UI review is part of the version's reviews.
- [ ] Settle the wording of "Grouped units" in the repository instructions with the owner.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Record full-suite evidence and all required independent reviews at the release head.
- [ ] Record the backlog completeness assessment and obtain owner approval to merge and tag `v0.4.4`.

## Drift review

The rows compare the version branch with `v0.4.3`. Diagram rows cover both themes and their published descriptions. Release preparation is #708.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: the block still points to the router and `merge_check.py --kinds` for the review floor. The Grouped units paragraph elsewhere still describes a fixed code-and-security pass over every commit. |
| `PRIVACY.md` | changed in #714 |
| `README.md` | changed in #714 |
| `docs/diagrams/afk-mechanism.html` | checked: screening input characters leaves coordinator intake, the decision ladder and the one-run quota grant intact. |
| `docs/diagrams/assignment-matrix.html` | checked: install and pool skips still apply to recorded quota exhaustion, and the later-finish text describes the login and sandbox block. |
| `docs/diagrams/away-decision-sequence.html` | checked: input screening leaves the ladder, permission replay and quota grant consumption intact. |
| `docs/diagrams/delegation-sequence.html` | changed in #709 |
| `docs/diagrams/host-vs-vibecode.html` | changed in #709 |
| `docs/diagrams/request-to-merge.html` | changed in #709 |
| `docs/diagrams/session-health.html` | checked: the verification time budget and quota routing changes leave compaction, handover and takeover procedures intact. |
| `docs/diagrams/settings-scopes.html` | checked: the doctor’s new import check and the sandbox fixes preserve option scope, approval and digest rules. |
| `docs/diagrams/skills-architecture.html` | changed in #709 |
| `docs/diagrams/task-lifecycle.html` | changed in #709 |
| `docs/how-it-compares.md` | changed in #708 |
| `rules/AGENTS.md` | checked: the release-flow pointer, headless-worker rule and matching receipt requirement still apply. |
| `skills/delegate/references/host-template.md` | changed in #714 |
| `skills/help/references/map.md` | changed in #714 |
| `skills/help/references/skills/coding-router.md` | changed in #708 |
| `skills/help/references/skills/delegate.md` | changed in #714 |
| `skills/help/references/skills/handoff.md` | checked: release briefs still name the stage and use the review round's scope and prior findings, including the new qualifying code baseline. |
| `skills/help/references/skills/help.md` | checked: Start, Contents, Explain and Route still lead to the same help entry points. |
| `skills/help/references/skills/review-gate.md` | changed in #708 |
| `skills/help/references/skills/setup.md` | changed in #714 |
| `skills/help/references/skills/update.md` | checked: `git diff v0.4.3..HEAD -- skills/update` changes only the 0.4.4 entries in `references/upgrades.json`; the page's checklist, arguments and tips still match. |
| `skills/help/references/skills/verify.md` | changed in #703 |
| `skills/help/references/tips.md` | changed in #714 |
| `skills/help/references/troubleshooting.md` | changed in #714 |
| `skills/setup/references/check.md` | changed in #705 |
| `skills/setup/references/instructions/contract-template.md` | changed in #708 |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: extending the list of eligible instruction files leaves project block content and per-file approval intact. |
| `skills/update/references/upgrades.json` | changed in #708 |
