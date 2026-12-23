# Release 0.4.3

Status: in progress. The units are merged and the release documents and manifests are prepared. Diagram updates and release gates are open.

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

## Release gate

- [x] Merge all implementation units into the version branch.
- [x] Prepare the dated changelog, README, upgrade guidance, release record and three manifests.
- [ ] Merge the release preparation pull request and close each diagram row through the diagrams pull request or owner deferral.
- [ ] Pass the drift check on the version branch and confirm the README and release manifests at the final head.
- [ ] Record full-suite evidence and required code and security review coverage at the release head.
- [ ] Record owner approval to merge and tag `v0.4.3`.

## Drift review

The rows compare the release branch to `v0.4.2`. Diagram rows cover both themes. #686 is the expected number of this pull request.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: router entry, help and review posting still match; the new gate lives in the repository checks. |
| `PRIVACY.md` | changed in #686 |
| `README.md` | changed in #686 |
| `docs/diagrams/afk-mechanism.html` | checked: lease intake, credential floor, decision ladder and the named quota grant still match. |
| `docs/diagrams/assignment-matrix.html` | diagram: the routing exclusions show quota failures and model offers but omit recently blocked installs. |
| `docs/diagrams/away-decision-sequence.html` | checked: the ladder, permission replay and one-start grant still match. |
| `docs/diagrams/delegation-sequence.html` | diagram: the dispatch sequence omits the sandbox self-test and blocked-install fallback; the release merge sequence omits the drift check. |
| `docs/diagrams/host-vs-vibecode.html` | diagram: the release proof and merge lane omits the hosted drift check. |
| `docs/diagrams/request-to-merge.html` | diagram: the release gate lists tests and reviews but omits the hosted drift check. |
| `docs/diagrams/session-health.html` | checked: compaction, handover delivery and low-quota saves still match. |
| `docs/diagrams/settings-scopes.html` | checked: the build entries belong to host prose and the changes introduce no new approval or settings scope. |
| `docs/diagrams/skills-architecture.html` | diagram: the gates lane shows the version test and review sequence but omits the drift review before the release pull request is ready. |
| `docs/diagrams/task-lifecycle.html` | diagram: the release gate lists coverage, suite and security approval but omits the hosted drift check. |
| `docs/how-it-compares.md` | changed in #686 |
| `rules/AGENTS.md` | checked: the headless brief exception, receipt acceptance and version-flow pointer still match. |
| `skills/delegate/references/host-template.md` | changed in #678 |
| `skills/help/references/map.md` | changed in #685 |
| `skills/help/references/skills/coding-router.md` | changed in #686 |
| `skills/help/references/skills/delegate.md` | changed in #686 |
| `skills/help/references/skills/handoff.md` | changed in #686 |
| `skills/help/references/skills/help.md` | checked: help still directs users to the same maps and skill pages; the new recovery instructions live in troubleshooting. |
| `skills/help/references/skills/review-gate.md` | changed in #686 |
| `skills/help/references/skills/setup.md` | checked: scan and delegation still own model changes, and the shared sandbox setup and approvals are the same. |
| `skills/help/references/skills/update.md` | checked: host update commands still install the official release and the checklist supplies the model upgrade guidance. |
| `skills/help/references/skills/verify.md` | changed in #686 |
| `skills/help/references/tips.md` | checked: sandbox enablement and write and network limits still match; the preflight runs at launch. |
| `skills/help/references/troubleshooting.md` | changed in #685 |
| `skills/setup/references/check.md` | changed in #686 |
| `skills/setup/references/instructions/contract-template.md` | checked: the test and receipt boundary, release grouping and quota exception are still valid. |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: task, checkout and pull request tracking do not depend on routing or scanner internals. |
| `skills/update/references/upgrades.json` | changed in #686 |
