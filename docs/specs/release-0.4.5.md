# Release 0.4.5

Status: in progress; the implementation pull requests are merged and the release documents and diagrams are prepared. The full suite and the reviews are open.

## Why 0.4.5

0.4.5 shortens the wait for light tests and removes one approval step from a release. The main changes:

- **Light tests wait less.** They can start beside the last running heavy job of another repository, whichever heavy lock it holds ([Heavy memory slots](heavy-memory-slots.md)).
- **A forgotten light run ends sooner.** A light run that gives no time stops after 15 minutes instead of 90.
- **Auto-merge covers the release pull request.** Where the owner turned auto-merge on, the release pull request merges once the merge check passes (owner decision, 26/12/2026). The tag and the publication still wait for the owner.

It also closes the findings left from the 0.4.4 reviews: safer Codex quota readings, masking of session ids under sensitive names, a warning for a brief in the wrong folder, and a local merge check that follows a link between `AGENTS.md` and `CLAUDE.md`.

## Implementation pull requests

| PR | Merge | What users see |
| --- | --- | --- |
| #740 | `9b1ad6a0` | The three hosts report the 0.4.5 development build. |
| #741 | `6fc1adc9` | The findings left from the 0.4.4 reviews are closed. |
| #742 | `12d6973f` | Light tests can start beside the last heavy job, a light run without a time stops after 15 minutes, and auto-merge covers the release pull request. |

## Release gate

- [x] Merge the last implementation pull request into the version branch.
- [x] Prepare the dated changelog, README, upgrade guidance, release record and three manifests.
- [x] Correct the diagrams that said the release pull request always waits for the owner, and render them again.
- [x] Merge the release preparation pull request (#743) into the version branch.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Record full-suite evidence and all required independent reviews at the release head.
- [ ] Merge the release pull request on the owner's go or under auto-merge.
- [ ] Record the backlog completeness assessment and obtain owner approval to tag and publish `v0.4.5`.

## Drift review

The rows compare the version branch with `v0.4.4`. Diagram rows cover both themes and their published descriptions. Release preparation is #743.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: the section is the same as at `v0.4.4`. #742 changed only the "Merge" step of `CLAUDE.md`, outside this section. |
| `PRIVACY.md` | changed in #741 |
| `README.md` | changed in #743 |
| `docs/diagrams/afk-mechanism.html` | checked: it covers the lease, the decision ladder and the afk merge check. No 0.4.5 change touches them, and it says nothing about the release pull request. |
| `docs/diagrams/assignment-matrix.html` | checked: it shows how routing picks an install and its quota threshold. 0.4.5 changes only where a Codex reading comes from, which the diagram does not show. |
| `docs/diagrams/away-decision-sequence.html` | checked: it shows permission requests and quota grants during a lease, and the diff changes neither. |
| `docs/diagrams/delegation-sequence.html` | changed in #743 |
| `docs/diagrams/host-vs-vibecode.html` | changed in #743 |
| `docs/diagrams/request-to-merge.html` | changed in #743 |
| `docs/diagrams/session-health.html` | checked: it shows titles, handovers, compaction and takeover, and the diff changes none of them. |
| `docs/diagrams/settings-scopes.html` | checked: it lists auto-merge as a project setting and does not say which pull requests it covers. 0.4.5 adds no setting. |
| `docs/diagrams/skills-architecture.html` | checked: light modules still run in parallel and heavy batches one at a time, and its release steps do not say who approves the merge. |
| `docs/diagrams/task-lifecycle.html` | changed in #743 |
| `docs/how-it-compares.md` | checked: the merge row asks for your yes unless you enabled auto-merge, with no exception for a release pull request. The page names no run time limit. |
| `rules/AGENTS.md` | checked: it points to the version flow file for releases and states no merge approval, run time limit or quota source. |
| `skills/delegate/references/host-template.md` | checked: 0.4.5 adds no setting, and the template names neither the light run limit nor the source of a Codex reading. |
| `skills/help/references/map.md` | changed in #741 |
| `skills/help/references/skills/coding-router.md` | checked: the page lists the order of a version up to the pull request into the default branch and does not say who approves that merge. |
| `skills/help/references/skills/delegate.md` | changed in #742 |
| `skills/help/references/skills/handoff.md` | changed in #743 |
| `skills/help/references/skills/help.md` | checked: `skills/help/SKILL.md` is unchanged since `v0.4.4`; only the reference pages it reads changed. |
| `skills/help/references/skills/review-gate.md` | changed in #743 |
| `skills/help/references/skills/setup.md` | changed in #743 |
| `skills/help/references/skills/tidy.md` | checked: `skills/tidy` changes only its copy of `quota_probe.py`, and the page does not say where a reading comes from. |
| `skills/help/references/skills/update.md` | checked: `skills/update` changes only its upgrade notes and its copy of `quota_probe.py`; the page describes the update steps, which stay the same. |
| `skills/help/references/skills/verify.md` | checked: the page says that a check waits when it cannot start beside the running heavy job, which still holds. It names no time limit for `heavy_run.py`; the 9 minutes it gives are those of `verify_claim.py`. |
| `skills/help/references/tips.md` | changed in #742 |
| `skills/help/references/troubleshooting.md` | changed in #743 |
| `skills/setup/references/check.md` | checked: Check reports the same limits, features and hooks. It says that it opens no session file and that a Codex reading can come from one, and both still hold. |
| `skills/setup/references/instructions/contract-template.md` | checked: its line on merges names the user's yes and the exceptions a user can approve, and does not single out the release pull request. |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: the block holds repository facts such as the spec folder and the ledger name, which no 0.4.5 change touches. |
| `skills/update/references/upgrades.json` | changed in #743 |
