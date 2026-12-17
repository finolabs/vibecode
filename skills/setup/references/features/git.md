# Project Git setup

Needs: a git repository on a branch with a writable checkout. Show the reason when Git is unavailable.

From the checkout, run `python3 -I <resolved plugin root>/skills/setup/scripts/git_setup.py report`. Paths, ignore lines and current Git config values shown here enter the host model's context. The script stores them only in the private apply backup.

- Machine-local files go in Git's common `info/exclude`, shared by linked worktrees. The list covers `.finolabs/`, `.orchestration/`, `CLAUDE.local.md`, `.claude/settings.local.json`, `.claude/worktrees/`, `AGENTS.afk.md*` and present `.DS_Store`, `__pycache__/` and `*.pyc` paths. Restore a missing `.specify/.gitignore` through Spec Kit setup.
- For existing shared files hidden by the root `.gitignore`, show each whole line to remove, the paths it hides and any machine-local paths it also hides. An ignore in another source needs review there. The removal becomes one commit of `.gitignore` alone, `Unignore shared project files`. A dirty `.gitignore` or staged work blocks removal. Setup never pushes.
- If the user asks to share ignore lines with the team, explain that this script only removes lines. Ask the user to approve adding lines to `.gitignore` as a separate change. In Delegation mode `auto`, hand that change to another agent.
- The local settings are `pull.ff only`, `fetch.prune true`, `rerere.enabled true`, `push.autoSetupRemote true` and `merge.conflictStyle zdiff3` (`diff3` before Git 2.35). Show configured values and where they came from. Keep a different value unless the user picks that change.
- Repair only this plugin's pre-push hook whose checks script is missing. Show the old and new paths. Leave foreign hooks and `core.hooksPath` alone. Install a new hook through [Verify](verify.md#pre-push-hook-g23-on-request).

For Default, run `preview` and show the proposed changes in one Git row before the shared yes. Apply the exact digest from that screen. For Advanced and doctor fixes, run `preview --only <change>` for each change the user considers and ask for its own yes using [the interview rules](../interview.md). Combine the approved choices with repeated `--only <change>` in one preview. Compare every selected change with its approved preview and apply only when they match, so all approved removals form one commit.

If `.finolabs/` needs a local exclude, apply that line before saving other project rows. If declined, leave those rows unsaved.

Apply from the same checkout with the same selections:

```bash
python3 -I '<resolved plugin root>/skills/setup/scripts/git_setup.py' apply --yes --digest <full digest>
```

Put any `--only` arguments immediately after `apply` and single-quote IDs with wildcards. Pass the resolved script path as one shell word. The writer repeats its inspection and refuses a stale digest. Read back with `report`.

Undo with the printed owner-only backup in the plugin data root. For each affected Git config key, restore the listed local values in order with `git config --local` (an empty list means unset it). Restore `info/exclude` or the hook from the listed base64 bytes and mode (null bytes mean the file was originally absent). Use the recorded parent and commit subject to identify and revert the `.gitignore` commit. Check for intervening edits before restoring any target.
