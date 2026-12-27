# Project Git setup

Needs: a git repository on a branch with a writable checkout. Show the reason when Git is unavailable.

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

From the checkout, run `python3 -I <resolved plugin root>/skills/setup/scripts/git_setup.py report`. Paths, ignore lines and current Git config values enter the host model's context. Ignore checks use a private temporary directory. Apply keeps a private backup.

- Machine-local files go in Git's common `info/exclude`, shared by linked worktrees. The list covers `.finolabs/`, `.orchestration/`, `CLAUDE.local.md`, `.claude/settings.local.json`, `.claude/worktrees/`, `AGENTS.afk.md*` and present `.DS_Store`, `__pycache__/` and `*.pyc` paths. Restore a missing `.specify/.gitignore` through Spec Kit setup.
- Offer root `.gitignore` lines that name shared files or their parent folders. Review general rules and other ignore sources by hand. Leave a line unselected if it can expose other paths, or if it hides `.mcp.json` or files in `.codex/` that can hold tokens. The preview names up to 20 other paths and gives the total.
  A dirty `.gitignore` or staged work blocks removal. If the inspection exceeds its record limit, setup skips removal suggestions and still shows the other Git changes. Under shared paths, a `build/`, `dist/` or `target/` directory counts as an artifact only when Git tracks no files in it.
- Removal makes one unsigned `.gitignore` commit, `Unignore shared project files`, with no user commit hooks. Setup never pushes.
- If the user asks to share ignore lines with the team, explain that this script only removes lines. Ask the user to approve adding lines to `.gitignore` as a separate change. In Delegation mode `auto`, hand that change to another agent.
- The local settings are `pull.ff only`, `fetch.prune true`, `rerere.enabled true`, `push.autoSetupRemote true` and `merge.conflictStyle zdiff3` (`diff3` before Git 2.35). Show configured values and sources. Git boolean values such as `yes`, `on` and `1` also satisfy `fetch.prune`. Leave overrides and `pull.ff only` with effective `pull.rebase=true` unselected.
- Repair only this plugin's pre-push hook whose checks script is missing. Show the old and new paths. Leave foreign hooks and `core.hooksPath` alone. Install a new hook through [Verify](verify.md#pre-push-hook-g23-on-request).

For Default, run `preview` and show the proposed changes in one Git row before the shared yes. Apply the exact digest from that screen. For Advanced and doctor fixes, run `preview --only <change>` for each change the user considers and ask for its own yes using [the interview rules](../interview.md). Combine the approved choices with repeated `--only <change>` in one preview. Compare every selected change with its approved preview and apply only when they match, so all approved removals form one commit.

If `.finolabs/` needs a local exclude, apply that line before saving other project rows. If declined, leave those rows unsaved.

Apply from the same checkout with the same selections:

```bash
python3 -I '<resolved plugin root>/skills/setup/scripts/git_setup.py' apply --yes --digest <full digest>
```

Put any `--only` arguments immediately after `apply` and single-quote IDs with wildcards. Pass the resolved script path as one shell word. The writer repeats its inspection and refuses a stale digest. Read back with `report`.

If apply fails, setup attempts every undo step and reports any incomplete restoration with the backup path. To undo manually, restore the backup’s local config values in order (an empty list means unset the key), and restore the listed file bytes and modes (null means the file was absent). Use the recorded parent and subject to identify and revert the `.gitignore` commit. Check for intervening edits first.
