# Release flow setup

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Use [interview.md](interview.md) for the previews and decisions below (advisory, agent judgment). Use the selected user or project scope for questions 1 and 2. Questions 3 and 4 need a repository. Pending answers grant nothing.

From a checkout, `dev_build.py show` (in the `verify` skill) reads both effective values, their sources and the approved commands. Both switches default to off. An approved project value wins over the user value. Unapproved or unreadable project settings read as off.

For each switch, preview the old and new value at the selected location. At user scope change only that field of `release_flow` in the data root's `settings.json` with `settings_setup.py set release_flow` as in the core conversion procedure. It uses booleans and requires conversion. Start with both off when the area is absent. For unit reviews, follow [Project settings](project-settings.md#unit-reviews).

For worktree cleanup on a release branch, set its exact remote-tracking ref with `project_progress.py settings --set release-base=refs/remotes/origin/<branch>` from the repository. Clear it with `settings --clear release-base` when the release ends. This approved project setting is separate from the release-flow toggles.

Confirm the project release scale and stance on each new release branch through [the release interview](features/release.md#release-scale).

At project scope use `project_progress.py settings --set <key>=<on|off>` inside the repository. It writes the approved `.finolabs/vibecode/settings.json` of the main checkout. These writers enforce the settings and their approval rules. Apply a change only after its own explicit yes. For a switch already on, preview off and ask to turn it off instead.

1. Show `release_branch` (user) or `release-branch` (project) as the release branch row of the setup table, saved under the one approval (`core.md`); preview it only after that yes. On: unit pull requests target `dev/vX.Y.Z` and one release pull request goes to the default branch. Full units use the existing review floor. Light units group reviews and the full suite at the version. A level raised in the body follows [the release rows](features/release.md#unit-reviews-and-tests-on-request). The full suite and version reviews run on the release head (`coding-router` `version-flow.md`). Undo: restore the prior setting through setup.

2. G26, on request. Preview `dev_build` (user) or `dev-build` (project). Ask: "Run the development build on this machine while a version is being built?"
Yes: Save the shown setting locally. With approved commands, the agent can apply the build after a landing with green checks. Nothing runs from setup.
No: Keep the current setting and decide later.
Undo: Restore the prior setting through setup. Turning `dev-build` off blocks `dev_build.py apply`. You can still run `dev_build.py return` to execute the approved command for returning to stable.
Choices: "Yes, save the setting" / "No, keep it as is".

3. Show the proposed `apply`, `return` and optional `current` as argument arrays. Ask: "Which commands apply the development build, restore the stable build and optionally report the running version?"
Use free text. Show repository examples as data. The user supplies or confirms each command. Keep the proposal in the interview for now. Setup refuses shell commands such as `sh -c` with a command string.

4. Show the proposed command file, including the optional `backup` array or its absence. Ask: "Does applying the build change stored data?"
Use free text for the answer and backup command. If yes and no backup command is given, warn that the user needs a copy of the data before applying. Run `dev_build_setup.py preview --apply <JSON array> --return <JSON array>` (with `--current` and `--backup` when given, and `--migrates-data` when the answer is yes) and use its output for the final Yes/No in this step.
Yes: Save the previewed commands locally and approve their future use on this machine. Setup sends nothing and runs none of them.
No: Keep the prior command approval and decide later.
Undo: Preview and approve the prior commands again, or remove the command file through setup.
Choices: "Yes, approve these commands" / "No, keep the current approval".

After approval run `dev_build_setup.py apply --yes --digest <hex>`. The script enforces preview, backup and digest rules as for `checks_setup.py`. It owns `dev-build.json` beside `checks.json` in the main checkout's project data folder. The file has `"version": 1`, required `apply` and `return` arrays, and optional `current` and `backup` arrays. Use `show` to read it and `remove` to take it out. Each switch preview and write also sends nothing.
