# Release 0.4.3

Status: in progress; headless launch and Default dispatch permissions ready for integration, release documents prepared, diagram drift and release gates open.

## Why 0.4.3

Delegation can route past installs blocked by login or sandbox failures, and wrapped Claude Code runs check the install before spending a task on it. Log scans and verification give clearer results, new Claude Code matrices use Opus and Sonnet 5.6, and the release check requires a record of which product descriptions were checked.

## Already merged

The first-parent pull requests landed in this order. The #679 hotfix is included in #682.

| PR | Merge | What users see |
| --- | --- | --- |
| #677 | `b4404015` | All three hosts report the 0.4.3 development build. |
| #678 | `9c4d4403` | The host config template records development and published builds, multiple installs per family and offered models. |
| #680 | `41e83b6d` | Claude Code defaults to Opus and Sonnet 5.6 at the existing efforts. Saved matrices keep their models until edited. |
| #682 | `0775b73d` | Routing skips a recently blocked install. Log commands share the ledger’s run-log folders and recognize common Claude metadata. The ledger confirms a recorded finish with scan warnings, and verification names the cause of a refusal. This merge includes the #679 scanner hotfix. |
| #679 | `af1669be` (inside #682) | The log scanner handles Unicode format characters, including secrets split by them, and escapes those characters in terminal views. |
| #683 | `a86c6fab` | The release pull request checks one drift review table against the version’s merged changes. |
| #684 | `f100f035` | Only no-limits gateways move behind installs with fresh usable quota in the same row. |
| #685 | `e5156fb3` | A wrapped Claude Code run checks the install before launch, tries login renewal once on a login error, and names the cause if it cannot start. |
| #691 | `9335d7db` | Headless launches read the brief and open private logs in the wrapper, so they match the Claude Code dispatch rules that Default setup offers ([sandbox reliability, part C](sandbox-reliability.md#part-c-claude-code-auto-mode-denies-a-delegated-launch)). |
| #692 | `ecf13b13` | Every wrapped Claude Code run checks its login first; no earlier pass is reused. A run that ends on an expired login starts once more before the owner is asked to sign in. |
| #693 | `719e5dac` | A dispatch recorded before its worktree exists gets its log name. |
| #694 | `bb3da969` | Test only: the planted break sits in a line the reference checker covers. |
| #695 | `dcc5ead9` | Reviewers post their own reviews (owner decision, 23/12/2026). The relay options, receipts, setup question and rule are gone, a relayed comment counts for no review kind, and a shared-sandbox review run that could not post is refused before it starts. |
| #696 | text only | The delegation diagram descriptions name the check before every run. |

## Release gate

- [x] Merge the headless launch and Default dispatch permissions into the version branch.
- [x] Prepare the dated changelog, README, upgrade guidance, release record and three manifests.
- [x] Merge the release preparation pull request and close each diagram row through the diagrams pull request or owner deferral.
- [ ] Pass the drift check on the version branch and confirm the README and release manifests at the final head.
- [ ] Record full-suite evidence and required code and security review coverage at the release head.
- [ ] Record owner approval to merge and tag `v0.4.3`.

## Drift review

The rows compare the release branch to `v0.4.2`. Diagram rows cover both themes. #686 prepared the release.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: router entry, help and review posting still match; the relay rule changed only under Reviews. |
| `PRIVACY.md` | checked: no longer lists the relay receipt or event, and says lines from older versions stay until the retention removes them. |
| `README.md` | checked: covers each family posting its own review and the refusal of a review run that could not post. |
| `docs/diagrams/afk-mechanism.html` | checked: lease intake, credential floor, decision ladder and the named quota grant still match. |
| `docs/diagrams/assignment-matrix.html` | changed in #687 |
| `docs/diagrams/away-decision-sequence.html` | checked: the ladder, permission replay and one-start grant still match. |
| `docs/diagrams/delegation-sequence.html` | changed in #696 |
| `docs/diagrams/host-vs-vibecode.html` | changed in #687 |
| `docs/diagrams/request-to-merge.html` | changed in #687 |
| `docs/diagrams/session-health.html` | checked: compaction, handover delivery and low-quota saves still match. |
| `docs/diagrams/settings-scopes.html` | checked: the build entries belong to host prose. Default includes the existing Claude Code dispatch permission target in its shared sandbox row. |
| `docs/diagrams/skills-architecture.html` | changed in #687 |
| `docs/diagrams/task-lifecycle.html` | changed in #687 |
| `docs/how-it-compares.md` | changed in #686 |
| `rules/AGENTS.md` | checked: the headless brief exception, receipt acceptance and version-flow pointer still match. |
| `skills/delegate/references/host-template.md` | checked: headless templates link to the commands that use the private brief and log options. |
| `skills/help/references/map.md` | checked: names the wrapper, its review refusal and dispatch rule writer; the relay options and receipt are gone. |
| `skills/help/references/skills/coding-router.md` | changed in #686 |
| `skills/help/references/skills/delegate.md` | checked: describes the same headless command and links to the denial procedure. |
| `skills/help/references/skills/handoff.md` | changed in #686 |
| `skills/help/references/skills/help.md` | checked: help still directs users to the same maps and skill pages; the new recovery instructions live in troubleshooting. |
| `skills/help/references/skills/review-gate.md` | checked: says each family posts its own review and what follows a run without its post. |
| `skills/help/references/skills/setup.md` | checked: covers the Default dispatch permission preview and Advanced removal, and never described the removed relay question. |
| `skills/help/references/skills/status.md` | checked: the page never listed relay events; stored lines still read. |
| `skills/help/references/skills/update.md` | checked: host update commands still install the official release and the checklist supplies the model upgrade guidance. |
| `skills/help/references/skills/verify.md` | changed in #686 |
| `skills/help/references/tips.md` | checked: sandbox enablement and write and network limits still match; the preflight runs at launch. |
| `skills/help/references/troubleshooting.md` | checked: covers wrapper refusals, the review posting refusal, the standing relay row and Claude Code auto mode denials separately. |
| `skills/setup/references/check.md` | checked: describes missing and stale dispatch rule warnings and the standing relay row. |
| `skills/setup/references/instructions/contract-template.md` | checked: the test and receipt boundary, release grouping and quota exception are still valid. |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: task, checkout and pull request tracking do not depend on routing or scanner internals. |
| `skills/update/references/upgrades.json` | checked: the 0.4.3 notes cover the Claude model update, the dispatch permissions and launch form, and removing an old Standing relay line. |
