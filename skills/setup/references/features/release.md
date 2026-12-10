# Feature: release (project scope)

Needs: a git repository; run it from inside the repository whose test points you set. Optional; it needs no metrics consent, and nothing is stored before a yes.

Every question follows [interview.md](../interview.md): native question tool, neutral Yes and No with none preselected or marked recommended, explicit yes; fallback only as stated there (advisory, agent judgment). A default, timeout or auto-selected option never counts as the yes.

What it does, said first in plain words: by default, tasks and stories in this repository run no tests of their own, only the diff read and the lints (`claude plugin validate .` and `check-references.py` where the repository has them).
Tests run at three test points instead: before a unit's pull request is marked ready (the modules `select_tests.py` picks, in one `heavy_run.py batch`), once over the whole suite on a release branch `dev/vX.Y.Z` that collects two or more units before its release pull request into `main`, and on a hotfix or an external pull request by itself.
A unit at depth DEEP or with a `security-review-gate` trigger keeps its task tests. The runner is local; hosted CI counts as a runner only where this feature turned it on. This is deferred testing (design in the plugin's `docs/specs/review-scope.md` part I).

Before asking, run `python3 -I <this skill folder>/scripts/project_progress.py settings --show release` from inside the repository and say the current values and their sources (`repository`, `default`, `unapproved` or `unreadable`). Unapproved or unreadable settings read as off for both keys; a broken file is fixed through the reset in [project-settings.md](../project-settings.md) first.

## Deferred tests

Show the exact value and where it goes: `"deferred-tests": "off"` in this repository's own settings file (`.finolabs/vibecode/settings.json` of the main checkout; a linked worktree shares it). An absent key means on, the default. While the effective value is on, ask: "Run each task's own tests in this repository instead of deferring them to the test points?"
Yes: Save `off` for this repository; every task and story runs its own tests again, as before deferred testing. Nothing is sent.
No: Leave the key unchanged, so deferred testing stays on; ask later with /setup release.
Undo: `python3 -I <this skill folder>/scripts/project_progress.py settings --clear deferred-tests`, so deferred testing applies again.
Choices: "Yes, run task tests" / "No, keep deferring tests".
On a yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --set deferred-tests=off` from inside the repository. While the value is `off` from this repository, ask the inverse instead, "Defer tests to the test points again in this repository?", whose yes runs `settings --clear deferred-tests` (the absent key means on) and whose no leaves `off`.

## Hosted CI

Ask only when the repository already has a CI workflow (a workflow file in `.github/workflows`, or the CI evidence `checks_setup.py detect` lists); otherwise say there is none and leave the key unset (off). Show the exact value: `"hosted-ci": "on"` or `"hosted-ci": "off"` in the same file; an absent key means off. Ask: "Use this repository's hosted CI as a runner at its test points?"
Yes: Save `on`; a test point may take the repository's hosted checks at the head as its runner instead of a local run. Nothing new is sent: the hosted CI is the repository's own.
No: Leave the key unchanged (absent means off); the local runner stays the only one.
Undo: `python3 -I <this skill folder>/scripts/project_progress.py settings --clear hosted-ci`.
Choices: "Yes, use hosted CI" / "No, keep the local runner".
On a yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --set hosted-ci=on` from inside the repository.

Both writes need no metrics consent, write owner-only, add `.finolabs/` to `.git/info/exclude` and record the approved digest; a file a repository ships, or a hand edit, is never approved and so reads as off. User scope has no key. Enforcers: `project_progress.py` for the writes, the grammar and the effective values; the interview and the test points themselves are advisory (agent judgment).

## Check

`project_progress.py settings --show release` prints each key's effective value and its source; it reads only and writes nothing.
