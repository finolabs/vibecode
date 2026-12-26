# Release flow: one release branch, one development build in use

Status: in progress; owner decision, 12/12/2026: the full version ships in 0.4.0. Real use on this repository is an acceptance criterion.

## Goal

In any repository, the user can choose two habits once and have agents keep them:

1. **Release branch.** Pull requests of a version land on `dev/vX.Y.Z`; one release pull request takes it to the default branch.
2. **Development build.** After each landing, the user's own machine runs that commit, so finished parts are used for real before the tag. One command returns to the stable build.

Both are off by default, in every repository and at user scope.

## Settings

| Scope | Where | Values |
|---|---|---|
| User (default for every repository) | `settings.json`, new area `release_flow`: `{"release_branch": bool, "dev_build": bool}` | absent means off; exists only on a converted install, with no `host.md` form |
| Project | approved project settings, keys `release-branch` and `dev-build` | `on` or `off`; absent takes the user value |

An absent `release_flow` area is normal: doctor does not report it as missing. Unapproved or unreadable project settings read as off for both keys.

The release scale and stance share a separate approved project setting. Confirm it on each new release branch through `/setup release`. See [Version flow](version-flow.md#release-scale-and-proportion) for its advisory checks.

## Commands of a repository

`dev-build.json` beside `checks.json` in the main checkout's project data folder, bound to an approved SHA-256 in the private state folder, exactly as the approved check list is. Only `dev_build_setup.py` writes it.

```json
{"version": 1, "apply": ["argv"], "return": ["argv"], "current": ["argv"], "backup": ["argv"]}
```

- `apply` and `return` are required. `current` (prints the running commit or version) and `backup` (runs before `apply`) are optional.
- Each value is a JSON argument array, never a shell string, with the bounds and refusals `checks_setup.py` applies to a check.
- The plugin never guesses a command. Setup may show what it found in the repository as data, and the user types or confirms each one.

## Scripts

`skills/setup/scripts/dev_build_setup.py`: `preview`, `apply --yes --digest <hex>`, `show`, `remove`, with the same preview, backup and digest rules as `checks_setup.py`. It runs none of the commands.

`skills/verify/scripts/dev_build.py`, run from inside a checkout:

| Command | What it does |
|---|---|
| `show` | Effective value and source of both keys, and the approved commands |
| `apply` | Runs `backup` when present, then `apply`, then `current` when present; records the commit |
| `return` | Runs `return`; records that the stable build is back. Works on any branch, also when `dev-build` is off |
| `status` | One line: commit in use, its branch, time, and how many commits it is behind that branch; or `none` |

`apply` refuses unless all hold: the effective `dev-build` is on, the command file is approved, the checkout is on a branch named `dev/vX.Y.Z`, the tree is clean, and the run is not in worker mode (a delegated run never installs a build; `return` refuses there too). A failed `backup` stops before `apply`. A failed `apply` is reported as failed, is recorded as failed, keeps the previous good commit in the record and names the `return` command. When `current` prints text that contains the commit's first 7 characters, the result says `confirmed`; otherwise `unconfirmed`, never a failure.

Execution follows `checks.py`: no shell, its allowlisted environment, the top level of the checkout as working folder, launched through `heavy_run.py`, a 30-minute limit for each command, 15 for `current`. Nothing runs from a hook, a timer or a session start.

The record is `state/dev-build/<repository code>.json` in the data root, private and written atomically: the commit, the branch name, the time, the outcome word and the previous good commit. No command, output or path.

## Where agents meet it

- `session_start.py` prints one fixed-word line outside worker mode when either key is on: `Release flow: release branch on, dev build on`.
- `merge_check.py` prints one non-blocking `note:` when `release-branch` is on and a pull request targets the default branch from a head that is neither `dev/vX.Y.Z` nor `hotfix/...`. It never changes the verdict.
- `/status` shows the build in use from the record, with how far it is behind.
- `commit-messages` "Branches" and `versioning` tell agents how to open, fill and close the release branch. `verify` says when a use of the build counts as evidence for a criterion.

After a pull request lands on the release branch and its checks are green, the agent updates the checkout and runs `dev_build.py apply`. The first approval of the commands is the standing yes. Reading the checks first, and running `apply` at all, are advisory (agent judgment); the script enforces the refusals above.

## Limits

- The user's own machine only: never a server, a shared environment or another person's machine.
- A build that migrates data needs a `backup` command, or a copy of the data. Setup asks about this and warns when the answer is yes and no `backup` is given.
- Keeping several installs of a tool at one version is the repository's own `apply` command's job. The plugin's own installs stay with `/update`.

## Acceptance

1. With both keys absent everywhere, no output of any existing command changes.
2. The user value applies in a repository with no project key; a project `off` wins over a user `on`, and the reverse.
3. Every refusal above is tested, and a refused `apply` runs no command.
4. An edited `dev-build.json` runs nothing until it is approved again.
5. A failed backup runs no apply; a failed apply keeps the previous good commit.
6. `status` counts commits behind after the branch moves.
7. Used for real on this repository: its own sync script is the `apply` command, and the line in `/status` names the commit that every agent runs.
