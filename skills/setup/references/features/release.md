# Feature: release (project scope)

Needs: a git repository; run it from inside the repository whose test points you set. Optional; it needs no metrics consent, and nothing is stored before a yes.

For release branches and local development builds, follow [release flow](../release-flow.md). The test settings below apply to this repository.

Every question follows [interview.md](../interview.md): native question tool, neutral Yes and No with none preselected or marked recommended, explicit yes; fallback only as stated there (advisory, agent judgment). A default, timeout or auto-selected option never counts as the yes.

What it does, said first in plain words: it saves and reports two settings of this repository, `deferred-tests` and `hosted-ci`, that deferred testing reads (design in the plugin's `docs/specs/review-scope.md` part I). Deferred testing moves tests from each task to test points: before a unit's pull request is marked ready, and once over the whole suite on a release branch.
The test points run locally: the coordinator runs the modules `select_tests.py` picks in one `heavy_run.py run --batch` at a unit's ready point, and over the whole suite on a release branch, and while `deferred-tests` is on `merge_check.py` takes that batch's receipt at the pull request head as its test evidence. In a repository whose tests are not Python `unittest`, the coordinator runs the approved check list whole with `checks.py run` at both points instead, and its local receipt is the evidence. With it off, `merge_check.py` uses the usual hosted checks and local receipt rules.
For tasks and stories, saving a value changes no verification step: they keep the checkpoint tests that `verify` requires, whatever the value (advisory, agent judgment; `merge_check.py` enforces the receipt). Say this before each question.

Before asking, run `python3 -I <this skill folder>/scripts/project_progress.py settings --show release` from inside the repository and say the current values and their sources (`repository`, `default`, `unapproved` or `unreadable`). Unapproved or unreadable settings read as off for both keys.
With either source `unapproved` or `unreadable`, ask neither question below: resolve that state first through the reset in [project-settings.md](../project-settings.md), then run `--show release` again. Any first write starts a new approved file, in which an absent `deferred-tests` reads on: so ask the deferred-tests question first, and name the resulting deferred-tests value in the hosted CI preview.

## Deferred tests

Show the exact value and where it goes: `"deferred-tests": "off"` in this repository's own settings file (`.finolabs/vibecode/settings.json` of the main checkout; a linked worktree shares it). An absent key means on, the default: the merge check then uses a batch receipt when the head has one, and otherwise hosted checks or the local receipt, as for any language. The value `on` requires a receipt at the head: a batch (Python `unittest` modules) or, in any language, a passing `checks.py run` of the approved check list with the local receipt on (`/setup verify`).

While the effective value is on, ask: "Run each task's own tests in this repository instead of deferring them to the test points?"
Yes: Save `off` for this repository; the merge check uses the usual hosted checks and local receipt rules, and tasks keep their own tests. Nothing is sent.
No: Leave the key unchanged, so deferred testing keeps applying here; ask later with /setup release.
Undo: `python3 -I <this skill folder>/scripts/project_progress.py settings --clear deferred-tests`, so the default (on) applies again.
Choices: "Yes, run task tests" / "No, keep deferring tests".
On a yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --set deferred-tests=off` from inside the repository. While the value is `off` from this repository, ask the inverse instead, with its own preview first: `"deferred-tests": "off"` removed from the same file, so the absent key gives the default, on. Ask: "Defer tests to the test points again in this repository?" Its yes runs `settings --clear deferred-tests`; its no leaves `off`.

## Hosted CI

Branch on the value `--show release` reported. While it is on from this repository, ask only the opt-out below, whether or not a workflow is still there. Otherwise ask only when the repository has a CI workflow: a `.yml` or `.yaml` file in `.github/workflows`. Check presence only, by listing the file names; never read a workflow file or run `checks_setup.py detect` here, whose output carries workflow command text. With none, say so and leave the key unset (off).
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

`project_progress.py settings --show release` prints each key's effective value and its source; it reads only and writes nothing.
