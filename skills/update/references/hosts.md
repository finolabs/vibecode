# Host update commands

These are observations of each host's CLI and of real refreshes, not proof that a given update completed. A verified procedure still needs the user's yes to its concrete command, and the result is checked with the host's own plugin listing afterwards.

`/update` installs the official release; `/update dev`, typed by the user, installs the development build (the tip of `main`, a `-dev` version). Where the plugin comes from decides which of the two a host delivers:

| Host | Release source | Development source |
| --- | --- | --- |
| Claude Code, Codex | `finolabs-vibecode@finolabs`, from the catalog `finolabs/plugins`, which pins the latest release tag | `finolabs-vibecode@finolabs-vibecode`, this repository's own catalog, which follows `main` (or the local checkout it was added from) |
| Antigravity | `https://github.com/finolabs/vibecode/tree/v<version>` | `https://github.com/finolabs/vibecode` |

## The plan script

A catalog name is only a label on the user's machine, and a refreshed catalog can deliver something else than expected. `scripts/update_plan.py` (read-only: it runs nothing, writes nothing, uses no network) compares the host's own listings with the official sources and prints the commands; never write them yourself (running it and only its commands is agent judgment, advisory).

1. Make a private folder with `mktemp -d`, and copy `update_plan.py` into it: the update can remove the copy you are reading from. Save the listings there. Claude Code: `claude plugin list --json` and `claude plugin marketplace list --json`. On Codex, save `codex plugin marketplace list --json` first. For each listed catalog named `finolabs`, `finolabs-vibecode` or `Finolabs`, save `codex plugin list --json --marketplace <name>`. Combine the `installed` arrays into one JSON object with an `installed` array for `--plugins`. A failed listing ends the plan. Listing without a marketplace can hang. If your Codex lacks `--marketplace`, upgrade the Codex CLI before using this plan or update the plugin through the host yourself. Antigravity needs neither listing.
2. **Before the question**, run `python3 -I <folder>/update_plan.py plan --host <claude|codex|antigravity> --target <version>|dev --plugins <file> --catalogs <file>`. `<version>` is the one `target` accepted. The output is the preview, complete and in order:
   - `run:` a command to run after the yes, exactly as printed. It covers the scopes and projects in the preview, installs the wanted copy before it removes another one, and needs no restore step.
   - `local:` the development source is the user's own checkout. They update it themselves (`git pull`); show them the folder.
   - `note:` something to tell the user with the question. The plan skips Claude Code project scopes whose `.claude` folder resolves to the default install's config folder, including a home-folder project. The user updates those copies from the default install. If every row is skipped, the plan prints only the note and there is no command to approve.
   - `check:` a step of this script, below; on Antigravity, what `agy plugin list` must show.
3. **At `check: update_plan.py ready`**, after the catalog was added or refreshed and before anything is installed: save the catalog listing to a new file and run `ready --host <host> --target <target> --catalogs <the file of step 1> --now <the new file>`. The source must still be the one in the preview, and the catalog's one entry is accepted only in the exact official form: for a release the tag `v<version>` of `finolabs/vibecode`, for the development build the catalog's own folder.
4. **At `check: update_plan.py installed`**, before another copy is removed, **and at `check: update_plan.py done`**: save the plugin listing to a new file. On Codex, repeat step 1's listing and combination with the catalog names now registered, including a catalog just added. Run `installed` or `done` with `--host <host> --target <target> --plugins <the file of step 1> --now <the new file>`. The wanted copy must be in every covered scope and project, for a release at exactly that version. `done` also wants it alone in those places. Both checks skip the same Claude Code project scopes as the plan.
5. Delete the folder, also after a refusal, a failed command or a no.

A `refused:` line or a failed command ends the update: report it and what was already run, and run no further command of the plan. The same applies to a refusal for the older Codex catalog `Finolabs`, which shares a cache folder with `finolabs`: the user does the [migration](https://github.com/finolabs/plugins#codex) first. `the catalog has not moved to <version> yet` means the release is out but its catalog pin is not; the installed copy is untouched.

The plugin's own data and settings stay in the data root whatever is installed or removed.

- **Verified** on 04/12/2026 (Claude Code 2.1.334, codex-cli 0.173.0, Antigravity CLI 1.5.23): in empty config folders, installs from the development source, the switch to the release and the switch back on all three hosts; on Codex also `codex plugin add` over an installed older version, which replaced 0.3.5 with 0.3.6; on Claude Code an install and uninstall in the `project` scope. The script was run on real listings of Claude Code and Codex. Not run: the whole sequence in one session on a user's machine, the `local` scope, and a catalog that was added by its full address on Claude Code.
- Keep the host's own confirmation if it asks about an install command. Restart Claude Code afterwards. On Codex, open `/hooks` in a new session and trust the plugin's hooks again: every change of hook content makes Codex ask. A catalog refresh alone does not update the plugin on Codex.

Recheck the relevant host's help if it differs from these observations. Host-native installation may use its own network and provider policies; the automatic check is separate.

## An exact version

`/update <version>` needs each host's command for an exact version verified on its installed CLI before it is offered. Antigravity's is the install from `/tree/v<version>` above. On Claude Code and Codex none is verified yet: for a chosen version other than the one the catalog pins, report the accepted target and leave the host step to the user, naming the gap.

## Privacy of the automatic check

The automatic check is on by default and is the plugin's only automatic network call (the opt-in quota and context probes run the user's own programs; see PRIVACY.md): one HTTPS GET to `https://api.github.com/repos/finolabs/vibecode/releases/latest` when its cache is missing or at least 24 hours old. It uses the generic User-Agent `finolabs-vibecode-update-check` and sends nothing about the user: no name, machine, repository, session, installed version or metrics. GitHub necessarily sees the connection's source IP. There are no retries, redirects or proxies.

Only a timestamp and validated stable release tag are cached; skipped versions, a never-ask flag and a pinned version are stored separately in the same state folder, and `onboard.json` holds only `last_seen` and the skipped note ids. Files are mode `0600`. The commands `whats-new`, `onboard` and `target` make no network call; a chosen version is checked from the user's own `gh` output.

Set `FNL_UPDATE_CHECK=off` in the host's environment to stop checking and notices (including these helper commands); no files are changed while off. Metrics remain separately opt-in and local. The first release carrying the check notifies nobody: older installs do not carry the hook, and the carrying stable release equals itself. A `-dev` build does precede its own stable release. A missing cache produces no notice, and errors are silent with exit status 0.
