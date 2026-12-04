# Host update commands

These are observations of each host's CLI and of real refreshes, not proof that a given update completed. A verified procedure still needs the user's yes to its concrete command, and the result is checked with the host's own plugin listing afterwards.

`/update` installs the official release; `/update dev`, typed by the user, installs the development build (the tip of `main`, a `-dev` version). Where the plugin comes from decides which of the two a host delivers:

| Host | Release source | Development source |
| --- | --- | --- |
| Claude Code, Codex | `finolabs-vibecode@finolabs`, from the catalog `finolabs/plugins`, which pins the latest release tag | `finolabs-vibecode@finolabs-vibecode`, this repository's own catalog, which follows `main` (or the local checkout it was added from) |
| Antigravity | `https://github.com/finolabs/vibecode/tree/v<version>` | `https://github.com/finolabs/vibecode` |

## Before the question: what is installed, and from where

A catalog name is only a label on the user's machine; another source can be registered under it. On Claude Code and Codex, read the host's own listings first (`claude plugin list --json` and `claude plugin marketplace list --json`; `codex plugin list --json` and `codex plugin marketplace list --json`):

1. **Every install of `finolabs-vibecode`**: its identifier and, on Claude Code, its `scope` and project. All of them are in the preview.
2. **The source behind each catalog name** you are about to use. `finolabs` must be the GitHub repository `finolabs/plugins` (Claude Code: `source` `github`, `repo` `finolabs/plugins`; Codex: `https://github.com/finolabs/plugins.git`). `finolabs-vibecode` must be `finolabs/vibecode` in the same forms, or, for the development build only, a local folder the user confirms in the preview, shown with its path. Any other source stops the update before any command: name the source you found and leave the fix to the user. A name that is not registered yet is added in step 1 below.
3. **The older Codex catalog `Finolabs`** (capital F) stops the update too: it shares a cache folder with `finolabs`, and other plugins may come from it. Point to the [migration](https://github.com/finolabs/plugins#codex) and continue after the user has done it.

## The commands, in this order

`<old>` is the installed identifier, `<new>` the one the target needs (the table above), `<catalog>` the part of `<new>` after `@`. The preview shows every command with its real values.

1. **Refresh the catalog, or add it when it is not registered.** Claude Code: `claude plugin marketplace update <catalog>` or `claude plugin marketplace add finolabs/plugins`. Codex: `codex plugin marketplace upgrade <catalog>` or `codex plugin marketplace add finolabs/plugins`. The development source is added from `finolabs/vibecode`. A local folder is the user's own checkout: they run `git pull` there, and nothing is added or refreshed. Then read the catalog's source again as above.
2. **Check what it delivers, before touching the install.** For a release, open the catalog file in the folder the listing names (Claude Code: `installLocation`, `.claude-plugin/marketplace.json`; Codex: `root`, `.agents/plugins/marketplace.json`). The `finolabs-vibecode` entry must name the repository `finolabs/vibecode` and the `ref` `v<target>`. Otherwise stop and say so: nothing is installed or removed, and a pin still on an older tag means the catalog has not moved to this release yet.
3. **Install.**

| Host | `<old>` and `<new>` are the same | They differ |
| --- | --- | --- |
| Claude Code | `claude plugin update <new> --scope <scope>` | `claude plugin install <new> --scope <scope>`, then `claude plugin uninstall <old> --scope <scope>` |
| Codex | `codex plugin remove <new>`, then `codex plugin add <new>` | `codex plugin remove <old>`, then `codex plugin add <new>` |
| Antigravity | release: `agy plugin install https://github.com/finolabs/vibecode/tree/v<version>`; development build: `agy plugin install https://github.com/finolabs/vibecode` (each replaces the installed copy) | the same commands |

On Claude Code run the row once for each scope the plugin is installed in, a `project` or `local` one from that project's folder; `project` changes a settings file the whole team shares, so the preview says that. Two installs list every skill twice, which is why the old one goes. The plugin's own data and settings stay in the data root either way.

4. **When a command fails**, stop. On Claude Code the old install is still there until the last command. On Codex the old one is already removed: run `codex plugin add <old>` to put it back, and report both results.
5. **Read the listing again.** It must show `<new>` alone, in the same scopes, at the version the target names; for `/update dev`, at the version the development source holds, normally a `-dev` one.

- **Verified** on 04/12/2026 in empty config folders (Claude Code 2.1.334, codex-cli 0.173.0, Antigravity CLI 1.5.23): the development source installed 0.3.7-dev on all three hosts, and each switch to the release then listed 0.3.6 and, on Claude Code and Codex, only that install. The switch back to the development build was run on all three too. Only the user scope was run on Claude Code, and putting a removed Codex install back after a failure was not.
- Keep the host's own confirmation if it asks about an install command. Restart Claude Code afterwards. On Codex, open `/hooks` in a new session and trust the plugin's hooks again: every change of hook content makes Codex ask. A catalog refresh alone does not update the plugin on Codex.

Recheck the relevant host's help if it differs from these observations. Host-native installation may use its own network and provider policies; the automatic check is separate.

## An exact version

`/update <version>` needs each host's command for an exact version verified on its installed CLI before it is offered. Antigravity's is the install from `/tree/v<version>` above. On Claude Code and Codex none is verified yet: for a chosen version other than the one the catalog pins, report the accepted target and leave the host step to the user, naming the gap.

## Privacy of the automatic check

The automatic check is on by default and is the plugin's only automatic network call (the opt-in quota and context probes run the user's own programs; see PRIVACY.md): one HTTPS GET to `https://api.github.com/repos/finolabs/vibecode/releases/latest` when its cache is missing or at least 24 hours old. It uses the generic User-Agent `finolabs-vibecode-update-check` and sends nothing about the user: no name, machine, repository, session, installed version or metrics. GitHub necessarily sees the connection's source IP. There are no retries, redirects or proxies.

Only a timestamp and validated stable release tag are cached; skipped versions, a never-ask flag and a pinned version are stored separately in the same state folder, and `onboard.json` holds only `last_seen` and the skipped note ids. Files are mode `0600`. The commands `whats-new`, `onboard` and `target` make no network call; a chosen version is checked from the user's own `gh` output.

Set `FNL_UPDATE_CHECK=off` in the host's environment to stop checking and notices (including these helper commands); no files are changed while off. Metrics remain separately opt-in and local. The first release carrying the check notifies nobody: older installs do not carry the hook, and the carrying stable release equals itself. A `-dev` build does precede its own stable release. A missing cache produces no notice, and errors are silent with exit status 0.
