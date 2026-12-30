# Feature: release (project scope)

Needs: a git repository; run it from inside the repository whose test points you set. Optional; it needs no metrics consent, and nothing is stored before a yes.

For release branches and local development builds, follow [release flow](../release-flow.md). The test settings below apply to this repository.

Use [interview.md](../interview.md) for native questions and explicit approval (advisory, agent judgment). Approvals use neutral Yes and No, with none preselected or marked recommended. A default, timeout or auto-selected option never counts as the yes.

For the test settings, say first in plain words: setup saves and reports two settings of this repository, `deferred-tests` and `hosted-ci`, that deferred testing reads (design in the plugin's `docs/specs/review-scope.md` part I). Deferred testing moves tests from each task to test points: before a unit's pull request is marked ready, and once over the whole suite on a release branch.
The test points run locally: run the modules `select_tests.py` picks in one `heavy_run.py run --batch` at a unit's ready point and the whole suite on a release branch. In `auto`, delegate these runs and read the receipts. With `deferred-tests` on, `merge_check.py` takes the batch receipt at the pull request head as test evidence.
For other test runners, use the full approved list with `checks.py run` at those points. In `auto`, a delegate produces the evidence. With deferred tests off, `merge_check.py` uses the usual hosted checks and local receipt rules.
With `release-branch` on and a release branch open, the version flow asks for no batch on a unit pull request: the full suite runs once every unit is merged (`coding-router` `version-flow.md`).
For tasks and stories under deferred tests or hosted CI, saving a value changes no verification step. Keep the checkpoint tests that `verify` requires. The separate tests-on-request choice below changes the writer's test policy. Explain the difference with the rows.

First run `python3 -I <this skill folder>/scripts/project_progress.py settings --show release` from inside the repository and say the current values and their sources (`repository`, `default`, `unapproved` or `unreadable`). Unapproved or unreadable settings read as off for both keys.
With either source `unapproved` or `unreadable`, change neither value below: resolve that state first through the reset in [project-settings.md](../project-settings.md), then run `--show release` again. Any first write starts a new approved file, in which an absent `deferred-tests` reads on: so settle the deferred tests row first, and name the resulting value in the hosted CI preview.

## Release scale

For each new release branch, read the scale from `--show release`. Follow [the scale source rules](../project-settings.md#release-scale) and skip the question when instructions supply a scale and stance. Otherwise show the recommended eight lines first and ask "Is this scale still right for this release?" Lead with "Keep this scale" when all eight still fit. Use repository evidence to propose updates or fill in a missing stance, and ask only for missing facts. Preview the exact JSON for the same single settings approval.

Copy the result into the version plan or release record and each unit brief. If there is no approved value, propose the smallest scale that fits and continue. An absent or unreadable scale leaves the automatic `over:` check quiet.

## Deferred tests

Show the exact value and where it goes: `"deferred-tests": "off"` in this repository's own settings file (`.finolabs/vibecode/settings.json` of the main checkout; a linked worktree shares it). An absent key means on, the default: the merge check then uses a batch receipt when the head has one, and otherwise hosted checks or the local receipt, as for any language. The value `on` requires a receipt at the head: a batch (Python `unittest` modules) or, in any language, a matching receipt from `checks.py run` of the approved check list with the local receipt on ([checks](verify.md)).

The deferred tests row of the `/setup project` table shows the effective value; it recommends on (the absent key) and is saved under the one approval (`core.md`) only when the user changes it. Off: tasks keep their own tests and the merge check uses the usual hosted checks and local receipt rules; nothing is sent. Write it with `python3 -I <this skill folder>/scripts/project_progress.py settings --set deferred-tests=off` from inside the repository; back to on with `settings --clear deferred-tests`, so the default applies again.

## Unit reviews and tests on request

Advanced offers Full or Light for release units and “Test only when asked”. Light units use a build or syntax check to merge and group code and security review after the version’s full suite. On the owner’s request, `Unit review level: Large` brings the reviews due forward. Show the current values and follow [the setters and approval](../project-settings.md#unit-reviews).

## Hosted CI

G25, on request. Branch on the value `--show release` reported. While it is on from this repository, ask only the opt-out below, whether or not a workflow is still there. Otherwise ask only when the repository has a CI workflow: a `.yml` or `.yaml` file in `.github/workflows`. Check presence only, by listing the file names; never read a workflow file or run `checks_setup.py detect` here, whose output carries workflow command text. With none, say so and leave the key unset (off).
To turn it on, show the exact value `"hosted-ci": "on"` in the same file; an absent key means off. Ask: "Use this repository's hosted CI as a runner at its test points?"
Yes: Save `on`; the merge check may then take passing hosted checks at the pull request head in place of a missing batch receipt. It reads only the check status bound to that head, never a job log or a failure annotation (hosted failure summaries are not built), so failures are still diagnosed with the local runner. A failing hosted check blocks whatever the value. Nothing is sent.
No: Leave the key unchanged (absent means off); the local runner stays the only one.
Undo: `python3 -I <this skill folder>/scripts/project_progress.py settings --clear hosted-ci`.
Choices: "Yes, use hosted CI" / "No, keep the local runner".
On a yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --set hosted-ci=on` from inside the repository.
To turn it off, show the exact change: `"hosted-ci": "on"` removed from the same file, so the absent key means off. Ask: "Stop using this repository's hosted CI as a runner at its test points?"
Yes: Remove the key; the local runner is the only one again. Nothing is sent.
No: Leave `on` unchanged; ask later with /setup release.
Undo: run `/setup release` again, which checks for a CI workflow and asks the turn-on question with its preview.
Choices: "Yes, stop using hosted CI" / "No, keep hosted CI on".
On a yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --clear hosted-ci` from inside the repository.

Both writes need no metrics consent, write owner-only, add `.finolabs/` to `.git/info/exclude` and record the approved digest; a file a repository ships, or a hand edit, is never approved and so reads as off. User scope has no key. Enforcers: `project_progress.py` for the writes, the grammar and the effective values; the interview and the test points themselves are advisory (agent judgment).

## Check

`project_progress.py settings --show release` prints effective test settings and their sources, plus the approved release scale when present. The command is read-only.
