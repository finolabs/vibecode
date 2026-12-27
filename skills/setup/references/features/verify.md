# Feature: verify (project scope)

Needs: a git repository; run it from inside the repository whose checks you set. Optional; nothing is stored before a yes.

The agent passes preview tokens and digests itself; never ask the user to type one.

Every question follows [interview.md](../interview.md) (advisory, agent judgment).

## Find the checks

Run `python3 -I <this skill folder>/scripts/checks_setup.py detect`. It reads, and never runs, the lint, test, typecheck and build scripts in `package.json`, the Python test runner and the test, lint and check targets of the `Makefile`, and proposes checks only from those. With no test found, it proposes Go, Rust, Swift, Elixir, Dart or Maven's own.
It chooses pytest only when declared: as a dependency in `pyproject.toml` (project, optional, dependency-group or Poetry tables), a `[tool.pytest]` table, a `pytest.ini` `[pytest]` or a `setup.cfg` `[tool:pytest]` section. It chooses unittest only when a test module in `tests/` imports `unittest`; with neither it lists the Python project as skipped with "test runner not declared".
CI workflows in `.github/workflows` are evidence, not checks: under `found in CI, add with --check if you want it` it lists the first line of each job's `run:` keys (at most 120 characters, control characters replaced, with the job name when plainly readable) and converts none. One may be an action's input.
It prints sources, ordered proposed names and JSON argv arrays, reasons for skips, and CI evidence. It never converts shell strings.

Show this in plain language. The user may drop, reorder or add checks in any language. For a CI step use `--check "<name>=<JSON array>"` item, never a shell string. Each check is a name of lowercase letters, digits and dashes (at most 32 characters) and an argument array of at most 1 KB, at most 20 per repository. A check CI runs through an action or a service container is not listed.

At detection, preview and read, the best-effort guard refuses shells, launchers (env, xargs, sudo, timeout) and interpreters with inline code. One such entry unsets the list. Checks run repository code and can start shells (npm run, find -exec). Only the exact arrays the user approved count.

## Save the list

If detection or preview warns that the list has no recognized test command, show the warning in the checks row. Custom commands may still run tests. The warning leaves approval available.

Show the detected argv as the checks row of the `/setup project` table, saved under the one approval (`core.md`): the list goes to this repository's .finolabs/vibecode/checks.json and its approval to your private state folder. Only after that yes run `checks_setup.py preview --check '<name>=<JSON array>'`, one `--check` per check, safely quoted. Named unittest modules save light (a mark; all take the heavy-job lock); `--heavy <name>` overrides.
The checks run this repository's own code on your computer, as cloud CI does; use them only on code you are willing to run. Nothing runs now. Undo: `checks_setup.py remove` and approve its preview.
Run `checks_setup.py apply --yes --digest <Digest>` only when the preview's list equals the argv shown; else ask again. It refuses a stale or superseded preview, a link on the path and anything the limits above refuse.

Worktrees share the main checkout's file. Apply adds `.finolabs/` to `.git/info/exclude` once, never to `.gitignore`, and keeps a replaced file as `checks.json.bak-<date>`. A file edited or supplied by a branch no longer matches its approval: nothing runs and the receipt is off until setup runs again. An invalid file is unset for that repository only, never repaired. Resave any host.md `## Checks` list and delete that unread section manually.

## Local receipt (a table row)

Without working cloud CI the row shows the mode on, explained below, saved under the one approval (`core.md`). Preview `checks_setup.py receipt on` once a list is saved (after its `apply` for a new list) and apply it only when it matches the row.
Effect: When the whole list passes with `verify`'s `checks.py run` (never `--changed`) on a clean tree whose head did not move, a receipt is written; `merge_check.py` accepts it in place of missing or failing cloud checks for that head and list only. What could go wrong: the receipt is self-reported. It proves only that this computer ran the list at that head, and it gives a reviewer nothing they can check. It suits a repository one person works on. A whole run with `--baseline <base sha>` can also write a receipt for unchanged checks that fail with the same comparable exit code on the clean base. The merge check names and counts them and requires that base to match.
Without it: Leave the mode off; a missing cloud check keeps blocking the merge.
Undo: Run `checks_setup.py receipt off` and approve its preview. Removing the list also turns the mode off.
After that yes run `checks_setup.py apply --yes --digest <Digest>`. The mode is `local_receipt` in the check file, written only by this script.

## Merge-tree budget check (a table row)

Off by default. For a saved list, offer only when the user names an additive budget check (tokens, size or count) that PRs can break together. The row names the checks to mark, with each command, the rerun cost and that missing proof blocks the merge; saved under the one approval. Preview `checks_setup.py merge-tree on --check <name>` (one per check) once the list and receipt are applied; apply it only when it matches the row.
Effect: The check is also run on the clean merge of the current base and a pull request head, with `checks.py merge-tree --base <sha> --head <sha>`. What could go wrong: it reruns that check for every head and every base change, and `merge_check.py` blocks the merge until its receipt matches, whatever hosted checks or the local receipt say. It needs git 2.38 or later; with older git it can never pass.
Without it: Mark no check; the merge check ignores the merge-tree.
Undo: Run `checks_setup.py merge-tree off` and approve its preview. Saving a new list keeps the marks of checks that stay in it; removing the list drops them.
After that yes run `checks_setup.py apply --yes --digest <Digest>`. The mark is `"merge_tree": true` on the check in the check file, written only by this script; it names no new command.

Apply the Git row first if approved. Then run list `preview`, `apply`; `receipt`, `apply`; `merge-tree`, `apply`. Each preview replaces the last.

## Pre-push hook (G23, on request)

Run `checks_setup.py hook install --checks-script <verify skill folder>/scripts/checks.py [--base <ref>]` from inside the repository. It asks git where hooks are read (`git rev-parse --git-path hooks`), so a linked worktree gets the main repository's folder, and refuses when `core.hooksPath` is set, never changing it. Show the preview (the hooks folder, that it applies to every worktree, any existing `pre-push` hook, the script), then ask: "Install this pre-push hook?"
Yes: Before every push, git runs `checks.py run --changed`: the stored checks the change touches. A failing check stops the push. `git push --no-verify` skips the hook. It is your own git hook, not a plugin hook.
No: Install no hook; run `checks.py run` yourself before a push.
Undo: Run `checks_setup.py hook remove` and approve its preview; it removes only this plugin's hook and keeps a backup.
Choices: "Yes, install the hook" / "No, no hook".
On yes run `checks_setup.py hook apply --yes --digest <Digest>`. A different existing hook needs a second yes ("Replace the existing pre-push hook? A backup is kept.") and `--replace-existing`. A hook changed after the preview, a link in its place, or a hooks folder not yours is refused.

New hooks use a hard link and refuse a hook that appeared since preview. Replace and remove re-read it and refuse changes. A read-to-write race remains.

G24, asked in `/setup project` on GitHub with checks and no workflow, else on request: for an optional cloud workflow after saving the list, follow [Cloud workflow](../verify-cloud.md#cloud-workflow-optional-its-own-question).

`checks_setup.py` enforces argv, limits, preview and approval digests, mode, merge-tree marks, hook resolution and `core.hooksPath` refusal, plus backups and overwrite consent for hooks and workflows. Only hook operations run commands (fixed git queries). No network calls. Check selection is advisory (agent judgment).
