# Feature: verify (project scope)

Needs: a git repository; run it from inside the repository whose checks you set. Optional; nothing is stored before a yes.

The agent passes preview tokens and digests itself; never ask the user to type one.

Every question follows [interview.md](../interview.md) (advisory, agent judgment).

## Find the checks

Run `python3 -I <this skill folder>/scripts/checks_setup.py detect`. It proposes checks from `package.json` lint, test, typecheck and build scripts, the Python runner, and `Makefile` test, lint and check targets. With no test found, it proposes Go, Rust, Swift, Elixir, Dart or Maven's runner. Detection runs no checks.
It chooses pytest only when declared: as a dependency in `pyproject.toml` (project, optional, dependency-group or Poetry tables), a `[tool.pytest]` table, a `pytest.ini` `[pytest]` or a `setup.cfg` `[tool:pytest]` section. It chooses unittest only when a test module in `tests/` imports `unittest`; with neither it lists the Python project as skipped with "test runner not declared".
CI workflows in `.github/workflows` are evidence, not checks: under `found in CI, add with --check if you want it` it lists the first line of each job's `run:` keys (at most 120 characters, control characters replaced, with the job name when plainly readable) and converts none. One may be an action's input.
It prints sources, ordered proposed names and JSON argv arrays, reasons for skips, and CI evidence. It never converts shell strings.

Show this in plain language. The user may drop, reorder or add checks in any language. For a CI step use `--check "<name>=<JSON array>"` item, never a shell string. Use up to 20 checks per repository. Each name takes up to 32 lowercase letters, digits or dashes, and each argv array up to 1 KB. CI actions and service containers are omitted.

At detection, preview and read, the best-effort guard refuses shells, launchers (env, xargs, sudo, timeout) and interpreters with inline code. One such entry unsets the list. Checks run repository code and can start shells (npm run, find -exec). Only the exact arrays the user approved count.

## Save a list without asking

With `checks.automatic` on (Check lists), an agent saves or updates a list with no preview or question: `checks_setup.py auto [--check '<name>=<JSON array>' ...]`. The script enforces the limits:

- A new command, in a first list or a later one, must be detected in the main checkout, and the files that declare it must be the same there as in the default branch last fetched from `origin`. Saved commands are not checked again.
- Without `--check` a first list holds all detected commands; an agent may leave some out or reorder them.
- An update may only add, and an added command that repeats another one is refused. Without `--check` the saved list stays as it is.
- A lost or changed saved command, or a new one that fails the first rule, is refused by name and nothing is written. Ask the user one question that names it, then use the preview below.
- A never approved file counts as new: every command must be detected.
- An approved list that was edited or removed since, also after its folder moved, is refused, because the script cannot tell what was lost. Ask and use the preview below.
- A check list in the main checkout's Git index is refused.
- The local receipt turns on with a first list only where `.github/workflows` holds no workflow. An update keeps the mode.

Each save keeps a backup, touches no tracked file and prints one line with the repository and its commands: pass it on to the user. With the setting off or invalid, `auto` refuses and names the preview.
Save a first list only when the merge check of a pull request into the default branch needs test proof and the repository has no hosted checks. Never at session start, setup or for a task (advisory, agent judgment).

## Save the list

Show any warning that the list lacks a recognized test command. Custom commands can run tests and the list can still be approved.

For Check lists off, or a list `auto` refused. Show the detected argv as the checks row of the `/setup project` table, saved under the one approval (`core.md`): the list goes to this repository's .finolabs/vibecode/checks.json and its approval to your private state folder. Only after that yes run `checks_setup.py preview --check '<name>=<JSON array>'`, one `--check` per check, safely quoted. Named unittest modules save light (a mark; all take the heavy-job lock); `--heavy <name>` overrides.
The checks run this repository's own code on your computer, as cloud CI does; use them only on code you are willing to run. Nothing runs now. Undo: `checks_setup.py remove` and approve its preview.
Run `checks_setup.py apply --yes --digest <Digest>` only when the preview's list equals the argv shown; else ask again. It refuses a stale or superseded preview, a link on the path and anything the limits above refuse.

Worktrees share the main checkout's file. Apply adds `.finolabs/` to `.git/info/exclude` and backs up a replaced file as `checks.json.bak-<date>`. An edited or branch-supplied file needs a new save before checks or receipts work. With Check lists on, the list of a folder moved on the same disk still counts while its bytes match; a copy or a clone needs a new save. An invalid file reads as unset for that repository. Resave a legacy host.md `## Checks` list before removing the section.

## Local receipt (a table row)

Without working cloud CI the row shows the mode on, explained below, saved under the one approval (`core.md`). Preview `checks_setup.py receipt on` once a list is saved (after its `apply` for a new list) and apply it only when it matches the row.
Effect: A passing whole-list `checks.py run` on a clean, fixed head writes a receipt for that head and check list. The local merge check can use it when hosted checks are missing. This self-reported proof suits a repository one person works on.
With `--baseline <base sha>`, an unchanged check that fails with the same comparable exit code on the clean base can count as failed before. The merge check names and counts those checks when the base matches.
Without it: Leave the mode off; a missing cloud check keeps blocking the merge.
Undo: Run `checks_setup.py receipt off` and approve its preview. Removing the list also turns the mode off.
After that yes run `checks_setup.py apply --yes --digest <Digest>`. The mode is `local_receipt` in the check file, written only by this script.

Apply the Git row first if approved. Then run list `preview`, `apply`; `receipt`, `apply`. Each preview replaces the last.

## Pre-push hook (G23, on request)

Run `checks_setup.py hook install --checks-script <verify skill folder>/scripts/checks.py [--base <ref>]` from inside the repository. It asks git where hooks are read (`git rev-parse --git-path hooks`), so a linked worktree gets the main repository's folder, and refuses when `core.hooksPath` is set, never changing it. Show the preview (the hooks folder, that it applies to every worktree, any existing `pre-push` hook, the script), then ask: "Install this pre-push hook?"
Yes: Before every push, git runs `checks.py run --changed`: the stored checks the change touches. A failing check stops the push. `git push --no-verify` skips the hook. It is your own git hook, not a plugin hook.
No: Install no hook; run `checks.py run` yourself before a push.
Undo: Run `checks_setup.py hook remove` and approve its preview; it removes only this plugin's hook and keeps a backup.
Choices: "Yes, install the hook" / "No, no hook".
On yes run `checks_setup.py hook apply --yes --digest <Digest>`. A different existing hook needs a second yes ("Replace the existing pre-push hook? A backup is kept.") and `--replace-existing`. A hook changed after the preview, a link in its place, or a hooks folder not yours is refused.

New hooks use a hard link and refuse a hook that appeared since preview. Replace and remove re-read it and refuse changes. A read-to-write race remains.

G24, asked in `/setup project` on GitHub with checks and no workflow, else on request: for an optional cloud workflow after saving the list, follow [Cloud workflow](../verify-cloud.md#cloud-workflow-optional-its-own-question).

`checks_setup.py` enforces argv, limits, preview and approval digests, the limits of an automatic save, mode, hook resolution and `core.hooksPath` refusal, plus backups and overwrite consent for hooks and workflows. Only hook operations run Git queries. No network calls. Check selection is advisory (agent judgment).
