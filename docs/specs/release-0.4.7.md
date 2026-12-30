# Release 0.4.7

Status: released; on 29/12/2026 as `v0.4.7` (release pull request #776, merge `831b793f`).

The four changes are merged into `main`. The owner approved tagging and publishing `v0.4.7` at `831b793f`.

## Why 0.4.7

- **Stop asking what the owner already gave.** `/afk start` now treats a ticked repository as having full authority: agents merge, deploy and tag when the gates pass, and take more work from the backlog. You name only what to forbid.
- **Keep publishing in your hands.** A package, public release or post, or a tag or deploy that causes one, still needs your yes recorded in the lease. This is a rule agents follow; `afk.py check` does not enforce it.
- **The wrap-up box while you are away.** The Claude Code desktop wrap-up box could still ask you something. During a lease on Claude Code, the question hook now also denies that box when it carries a question or answer buttons; a recap alone passes.
- **Post a review without a draft file.** A reviewer that cannot write files can pipe its report to the posting command.

## Pull requests

These four pull requests went straight into `main`. Each had its own code and security review and a full hosted test run.

| PR | Merge | What users see |
| --- | --- | --- |
| #772 | `79293d77` | A reviewer that cannot write files can pass its report straight to the posting command. |
| #773 | `c8e0db10` | During a lease on Claude Code, the question hook also denies a desktop wrap-up with a question or answer buttons; a recap alone passes. |
| #774 | `96eae78b` | A ticked repository has full authority by default; publishing needs a recorded yes; an empty queue is refilled from the backlog. |
| #775 | `5061bffc` | The `/setup` texts name the publishing exception, and the overlay draft keeps publishing rules. |

## Release gate

- [x] Merge the four implementation pull requests, each with code and security reviews and a full hosted test run.
- [x] Prepare the dated changelog, README, upgrade notes, release record and three manifests.
- [x] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Record full-suite evidence and the required reviews at the release head.
- [x] Merge the release pull request on the owner's go or under auto-merge.
- [x] Record the backlog completeness assessment and obtain owner approval to tag and publish `v0.4.7`.

## Not proven

- The denial of a wrap-up question was tried on Claude Code with a stand-in server, not inside the desktop app.
- The new afk authority was not tried in a real lease.

## Drift review

The rows compare `main` with `v0.4.6`. Rows that name this pull request give the text checked before it has a merge number.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: the block names routing, pull request reviews and help, none of which changed. |
| `PRIVACY.md` | checked: this pull request says the question gate also denies a desktop wrap-up with a question or buttons, and what it reads of that call. |
| `README.md` | checked: this pull request adds the 0.4.7 section, moves the version and install links, and names full authority and publishing in the afk skill row. |
| `docs/diagrams/afk-mechanism.html` | checked: it shows the floor and guards that `afk.py check` enforces and the decision ladder; the publishing rule is advisory and `check` does not enforce it. |
| `docs/diagrams/assignment-matrix.html` | checked: matrix routing did not change in this version. |
| `docs/diagrams/away-decision-sequence.html` | checked: it shows intake, `check`, the ladder and the stop report; `check` does not enforce the publishing rule, and questions still go up the ladder. |
| `docs/diagrams/delegation-sequence.html` | checked: review posting still goes through `post_review.py`; the diagram does not say how the report reaches it. |
| `docs/diagrams/host-vs-vibecode.html` | checked: it compares hosts with the plugin and names no away authority, question box or draft file. |
| `docs/diagrams/request-to-merge.html` | checked: "tag and publish on your yes" describes work outside a lease, and publishing under a lease still needs your yes; its afk note about merging stays true. |
| `docs/diagrams/session-health.html` | checked: session handover, context and cleanup did not change. |
| `docs/diagrams/settings-scopes.html` | checked: the away settings and their scopes did not change. |
| `docs/diagrams/skills-architecture.html` | checked: no skill, dependency or setting area was added or removed. |
| `docs/diagrams/task-lifecycle.html` | checked: the life of a delegated task did not change. |
| `docs/how-it-compares.md` | checked: this pull request adds full authority and the publishing yes to the afk row. |
| `rules/AGENTS.md` | checked: its afk line is about a host exception for one task, which did not change. |
| `skills/delegate/references/host-template.md` | checked: host settings and their fields did not change. |
| `skills/help/references/map.md` | changed in #773 |
| `skills/help/references/skills/afk.md` | checked: this pull request adds the wrap-up denial to the hooks tip; #774 added the authority and publishing tip. |
| `skills/help/references/skills/delegate.md` | checked: its away line is about a one-run grant below a quota threshold, which did not change. |
| `skills/help/references/skills/help.md` | checked: the help routes and examples did not change. |
| `skills/help/references/skills/review-gate.md` | checked: each family still posts its own review; the stdin form only changes how a report reaches the command. |
| `skills/help/references/skills/setup.md` | checked: it says the afk rules apply during an away session, which covers the new authority and publishing rule. |
| `skills/help/references/tips.md` | checked: its afk tip says to tick repositories in `/afk start`, which stays true. |
| `skills/help/references/troubleshooting.md` | checked: this pull request adds the row for a denied wrap-up call. |
| `skills/setup/references/check.md` | checked: the doctor still reports the overlay state and posting rules as before. |
| `skills/setup/references/instructions/contract-template.md` | changed in #775 |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: the work tracking block has no away, publishing or posting text. |
| `skills/update/references/upgrades.json` | checked: this pull request adds the 0.4.7 notes on full authority, publishing and the older overlay. |
