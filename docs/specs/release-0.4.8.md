# Release 0.4.8

Status: in progress; the seven changes are merged into `main`, not tagged or published.

## Why 0.4.8

- **Quota you can trust.** Stored readings were sometimes wrong: an install with quota left was skipped. With the quota probe on, every quota decision now uses a live reading.
- **Less asking about check lists.** With Check lists on, agents can save a repository's test commands and add new ones without asking, when each new command is declared in the main checkout exactly as in the default branch last fetched from `origin`. When the automatic save refuses, they ask you. Run a list only for code you trust.
- **Fewer test runs.** A delegated task runs the tests its brief names. With auto-merge on, a pull request into the default branch of a repository without hosted checks can, when no hosted check is reported or due, use a passing run of its approved list as its test proof; the other merge gates still apply.
- **Delegated runs in auto mode.** `/setup` can add one auto mode rule, so Claude Code may start the other agents through the plugin's wrapper.
- **Try before asking.** Agents are told to do setup and tests themselves before they ask you.
- **UI reviews that judge the whole screen.** `ui-review-gate` judged each element alone and passed an overloaded screen. It now judges the whole screen first and asks what to trim and what must stay readable.
- **Smaller fixes.** A review that passes some comment links but too few is not finished, and the merge check blocks when the hosted checks cannot be read.

## Pull requests

These seven pull requests went straight into `main`. Each had its own code and security review and a full hosted test run.

| PR | Merge | What users see |
| --- | --- | --- |
| #777 | `1d36a212` | The run-name gate checks delegated launches in desktop and Code Mode sessions and from background shell scripts. |
| #778 | `acf4bcbb` | `/setup` can add one auto mode rule for delegated runs; the shared sandbox denies the runs it wraps writes to the `plugins` folders of the default and recorded Claude Code installs (not the Antigravity desktop transport). |
| #779 | `17472b4a` | Agents try setup, runs and tests themselves before asking you. |
| #780 | `5ac82dac` | A review from an ordinary delegated run that names a model its host cannot run is refused before it is posted; one odd usage reply no longer means "no plan limits". |
| #781 | `cec938cc` | Automatic check lists, fewer test runs and local test proof for repositories without hosted checks; the merge-tree budget check is gone. |
| #782 | `08fdc351` | With the quota probe on, every quota decision uses a live reading. |
| #783 | `446b7ff6` | `ledger.py finish` refuses a review that passes some comment links but too few. |

Release pull request #785 itself also carries the fix that keeps Token saver from shortening results read by Code Mode code, and the whole-screen pass of `ui-review-gate` with its counting script `density.js`.

## Release gate

- [x] Merge the seven implementation pull requests, each with code and security reviews and a full hosted test run.
- [x] Prepare the dated changelog, README, upgrade notes, release record and three manifests.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [x] Update the diagrams: `assignment-matrix` and `delegation-sequence` describe live quota, and `settings-scopes` names Check lists; all three are updated.
- [ ] Record full-suite evidence and the required reviews at the release head.
- [ ] Merge the release pull request on the owner's go or under auto-merge.
- [ ] Obtain owner approval to tag and publish `v0.4.8`.

## Not proven

- A check list saved by an agent in a real repository.
- A real expired login renewed during a quota read.
- The auto mode rule on a second real install.
- `density.js` on a real product page.

## Drift review

The rows compare `main` with `v0.4.7`. Rows that name this pull request give the text checked before it has a merge number.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: the wording of the block did not change and still holds; the live quota reading changes how a route is picked, not these instructions. |
| `PRIVACY.md` | changed in #782 |
| `README.md` | checked: this pull request adds the 0.4.8 section and moves the version, install and release record links. |
| `docs/diagrams/afk-mechanism.html` | checked: it shows lease intake, the decision ladder, a quota grant below a threshold and the stop report; this version changes none of them. |
| `docs/diagrams/assignment-matrix.html` | checked: updated for this version; the routing drawing shows quota read live for each install considered and no stored readings; the images are rendered again. |
| `docs/diagrams/away-decision-sequence.html` | checked: it shows intake, `check`, the decision ladder and named quota grants, which did not change. |
| `docs/diagrams/delegation-sequence.html` | checked: updated for this version; the sequence shows the live quota reading and no stored readings; the images are rendered again. |
| `docs/diagrams/host-vs-vibecode.html` | checked: unit, version and release proof as drawn still holds; it names no quota reading or check list approval. |
| `docs/diagrams/request-to-merge.html` | checked: routing, receipts, reviews and merge steps as drawn still hold; it does not say where full-suite proof comes from. |
| `docs/diagrams/session-health.html` | checked: it draws handover saves at milestones and on the ledger's low-quota warning, which still happen. |
| `docs/diagrams/settings-scopes.html` | checked: updated for this version; the approved-digest label names Check lists and the rule sentence no longer says you approved every digest; the images are rendered again. |
| `docs/diagrams/skills-architecture.html` | checked: it shows which skill calls which and the files they keep; no skill, call or file it names was removed. |
| `docs/diagrams/task-lifecycle.html` | checked: its states hold; quota on demand still means a reading taken when routing needs it. |
| `docs/how-it-compares.md` | changed in #782 |
| `rules/AGENTS.md` | changed in #779 |
| `skills/delegate/references/host-template.md` | checked: it describes `host.md` and limit keys; the Check lists setting and live quota add no field to them. |
| `skills/help/references/map.md` | checked: changed in #782, and in #785 for the `density.js` row. |
| `skills/help/references/skills/advisor.md` | checked: it says each run spends quota and needs your yes, with no stored reading. |
| `skills/help/references/skills/afk.md` | checked: intake, decisions, the one-run quota grant and stop did not change. |
| `skills/help/references/skills/coding-router.md` | checked: its depth, delegation and full-suite lines still hold. |
| `skills/help/references/skills/delegate.md` | changed in #782 |
| `skills/help/references/skills/handoff.md` | checked: save, wrap-up and takeover steps did not change. |
| `skills/help/references/skills/help.md` | checked: help routes and examples did not change. |
| `skills/help/references/skills/review-gate.md` | changed in #781 |
| `skills/help/references/skills/setup.md` | changed in #782 |
| `skills/help/references/skills/status.md` | checked: the status report and `status purge` did not change. |
| `skills/help/references/skills/tidy.md` | changed in #782 |
| `skills/help/references/skills/ui-review-gate.md` | checked: this pull request rewrites its line on repeated buttons for the whole-screen pass and `density.js`. |
| `skills/help/references/skills/update.md` | checked: the update steps did not change. |
| `skills/help/references/skills/verify.md` | changed in #781 |
| `skills/help/references/tips.md` | checked: its low-quota warning is the ledger's, which still exists, and it says nothing about check lists. |
| `skills/help/references/troubleshooting.md` | changed in #783 |
| `skills/setup/references/check.md` | changed in #782 |
| `skills/setup/references/instructions/contract-template.md` | changed in #779 |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: it points to evidence and tracking files and names no check run or quota. |
| `skills/update/references/upgrades.json` | checked: this pull request adds the five 0.4.8 notes. |
