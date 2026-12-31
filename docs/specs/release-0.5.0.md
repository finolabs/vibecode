# Release 0.5.0

Status: released; on 01/01/2027 as `v0.5.0` (release pull request #799, merge `1d9aefca`).

## Why 0.5.0

- **One review skill.** `/review` replaces `/review-gate`, `/security-review-gate` and `/ui-review-gate`. It opens the guidance that matches the request. Removing the three old typed commands is the breaking change behind the minor bump.
- **Screen design and improvement.** `review` can guide an agent to improve or design a screen: who uses it, what to compare, which route to take, and how a working screen differs from a page people read.
- **Check runs explain waits.** A second full run of the same repository waits up to nine minutes. Verification tells you why it waited and how to retry.
- **Reports and records that explain themselves.** Refused review reports name the finding and field, ended runs without a finish record are counted, and the log scan stops flagging harmless settings.
- **Permission requests you can act on.** An agent that lacks a permission gives one ready command and says what it allows.

## Pull requests

The version branch is `dev/v0.5.0`. It moved from `dev/v0.4.9` so the hosted drift check can find the record by the branch version. The table follows its first-parent history and includes #788, which landed in `main` before the version units. At the final release head `d42f9085` the hosted full suite passed and the code, security and UI reviews approved; the suite passed again on the merge commit `1d9aefca`.

| PR | Merge | What users see |
| --- | --- | --- |
| #788 | `23d81203` | A passing merge check points to `--auto-merge` when auto-merge is on (merged directly into `main`). |
| #789 | `18fe7d78` | Check runs wait for another full run and say why. |
| #790 | `39950a66` | Review briefs give a line for each open earlier finding. Refused reports identify malformed rulings. |
| #791 | `4de8df01` | Fewer false log findings, counts of ended runs without a finish, and `--authors <family,family>`. |
| #793 | `cab4b7fa` | Agents give one ready permission command and never add it themselves. |
| #794 | `7053a563` | A light unit with open findings goes to the owner under the independent merge gate, including preflight. |
| #792 | `07cb5f77` | Guidance to improve and design screens. |
| #795 | `3c6e28f1` | The three review skills become `review`; rules for calm working screens. |
| #797 | `6675a18b` | The architecture diagram shows the one `review` skill. |
| #798 | `a89d5934` | Release files prepare version 0.5.0. |
| #800 | `bcdd8f37` | Restores the run-title and language rules in `review`, found by the hosted full suite. |
| #801 | `1b0eed4d` | Adds the release record. |
| #802 | `a10845eb` | Fixes the review description. |
| #803 | `0057966c` | Fixes from the version review, including private key redaction. |
| #804 | `d42f9085` | Last text fixes. |

## Release gate

- [x] Merge the implementation pull requests into the version branch.
- [x] Prepare the dated changelog, README, upgrade notes, release record and three manifests.
- [x] Pass the drift check and confirm the README and manifests at the final release head.
- [x] Record full-suite evidence and the required reviews at the release head.
- [x] Merge the release pull request on the owner's go or under auto-merge.
- [x] Obtain owner approval to tag and publish `v0.5.0`.

## Not proven

- The screen guidance rests on trials with one product and one owner's judgment.
- `/review` next to a host's own command of the same name: not tried on Antigravity.
- The saved-path correction offered by `/setup doctor` on a second real install, and Codex hook trust after an actual update.

## Drift review

Compared the release work with `v0.4.8`. For each diagram, both light and dark source labels and descriptions were compared with the shipped changes. The table uses the diagram names reported by `drift_check.py`.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | changed in #795 |
| `PRIVACY.md` | checked: #795 renamed the grid skill. This pull request also describes the migration scan in `checkup.py` and the scope, index and corrected path fragment it reports. |
| `README.md` | checked: #792 and #795 explain the new skill and screen guidance. This pull request adds the release summary and record links and moves direct installs to `v0.5.0`. |
| `docs/diagrams/afk-mechanism.html` | checked: compared its lease intake, action check, ladder and stop report with #793 and #794. It still sends merges through `merge_check.py` at the head. The new light-unit hold is a verdict of that gate. |
| `docs/diagrams/assignment-matrix.html` | checked: compared the role rows, independent-family preference and live quota ordering with the unified skill. Code, security, docs and UI remain distinct routes. |
| `docs/diagrams/away-decision-sequence.html` | checked: compared the covered permission-prompt sequence and named quota grants with #793 and #794. The ready command applies to asking for a missing permission, while the drawing shows the lease’s recorded-decision flow. The merge verdict still comes from the separate review gate. |
| `docs/diagrams/delegation-sequence.html` | checked: compared dispatch labels and log stems with #791, receipt checks with #789, and posting and merge steps with #790, #794 and #795. The depicted `start --details` still prints the log stem when available, and the same receipt and review steps apply. |
| `docs/diagrams/host-vs-vibecode.html` | checked: compared worker proof, grouped units and release review with #789, #794 and #795. The drawing describes the split between host work and Vibecode’s checks. The wait and light-unit exception sit inside those checks. |
| `docs/diagrams/request-to-merge.html` | checked: compared the worker receipt, review and merge steps with #789, #790, #794 and #795. The drawing requires a passing `merge_check.py` before a covered away merge. A held light unit does not reach that step. |
| `docs/diagrams/session-health.html` | checked: compared title updates, compaction reminders, handover and takeover with the new permission guidance and ended-run reporting. Those changes leave the depicted handover and takeover steps applicable. |
| `docs/diagrams/settings-scopes.html` | checked: compared approved settings and the Doctor and posting previews with #793 and #795. The moved-script check belongs to the existing Doctor flow with separate approval for a fix. |
| `docs/diagrams/skills-architecture.html` | checked: #797 redrew both sources to show the one `review` skill for code, security, UI and docs, matching `skills/review`. |
| `docs/diagrams/task-lifecycle.html` | checked: compared head-bound proof, review stops and release approval with #789, #790, #794 and #795. The lifecycle still sends blocking findings back to Change and requires a passing merge check. The new messages and light-unit hold are within those stages. |
| `docs/how-it-compares.md` | changed in #795 |
| `rules/AGENTS.md` | checked: #793 added the missing-permission instruction. #795 points Antigravity’s release-stage step to `review` and retains the instruction and its advisory status. |
| `skills/delegate/references/host-template.md` | checked: the template covers machine settings, launch commands and review limits. The review migration changes saved script paths where present and leaves these setting keys and launch forms applicable. |
| `skills/help/references/map.md` | checked: #792 added the screen choices and #795 folded them into the `review` entry, with the four review kinds. |
| `skills/help/references/skills/advisor.md` | checked: the second-opinion, committee and goal-check paths still route through the existing advisor rows and use the same quota rules. |
| `skills/help/references/skills/afk.md` | checked: intake and quota grants stay applicable. The help distinguishes the action hook from the review gate. The light-unit owner verdict belongs to the latter and is documented in the away merge reference. |
| `skills/help/references/skills/coding-router.md` | changed in #795 |
| `skills/help/references/skills/commit-messages.md` | checked: merges still pin the reviewed head and the worktree sweep remains read-only in list mode. The help names its script by basename, which is still valid after the move. |
| `skills/help/references/skills/delegate.md` | checked: the examples for `start --details` and receipt acceptance still work. The optional comma-list form and prepared-log changes are covered in the ledger reference and troubleshooting. |
| `skills/help/references/skills/handoff.md` | checked: dispatch briefs still name their checkout and required evidence, and review postings retain the same checkout and report-file rules. The help uses the brief’s posting command. |
| `skills/help/references/skills/help.md` | checked: the help entry still routes questions to side pages. The help contents now links to the unified review page. |
| `skills/help/references/skills/plugin-packaging.md` | checked: the help already calls for checking tables and counts after a rename. #795’s checklist wording accommodates multiple names in a table cell. |
| `skills/help/references/skills/review-gate.md` | checked: #790 documented earlier-finding rulings here. #795 replaced this page with the unified review help and linked code review guidance. |
| `skills/help/references/skills/review.md` | changed in #795 |
| `skills/help/references/skills/security-review-gate.md` | checked: #795 removed the old page. The new review page lists security as a focused route and the skill opens the security reference for it. |
| `skills/help/references/skills/setup.md` | checked: the help still sends review posting to project setup and describes Doctor’s read-only diagnosis. The new moved-script row is in the setup check reference. |
| `skills/help/references/skills/status.md` | checked: status still summarizes work and delegated runs. The new warning about ended runs and the stale preview are ledger commands. |
| `skills/help/references/skills/tidy.md` | checked: title, handover and cleanup steps remain applicable. Ended-run diagnosis and the filename changes for review scripts do not change these steps. |
| `skills/help/references/skills/ui-review-gate.md` | checked: #792 added screen improvement to the old page. #795 removed it and folded design, improvement and review into the unified page. |
| `skills/help/references/skills/update.md` | checked: the host update, restart, Codex hook trust and checklist steps still apply. The version-specific migrations are in the 0.5.0 upgrade notes. |
| `skills/help/references/skills/verify.md` | changed in #789 |
| `skills/help/references/tips.md` | changed in #795 |
| `skills/help/references/troubleshooting.md` | checked: #789 explains waits and verifier refusals, #790 explains bad rulings, and #791 covers unavailable log folders and sandbox starts outside Git. |
| `skills/setup/references/check.md` | changed in #795 |
| `skills/setup/references/instructions/contract-template.md` | checked: the template still prompts for host approvals and enforcement when writing a contract. #793’s ready-command rule is in the shipped agent instructions. |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: the block still records where specs, tasks and ledger project tracking live. Migration of the adjacent Agent skills block leaves its schema applicable. |
| `skills/update/references/upgrades.json` | checked: #795 records the review command and script-path migration. This pull request includes replacing the old individual skill copies and renewing Codex hook trust when prompted. |
