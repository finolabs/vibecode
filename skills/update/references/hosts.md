# Host update commands

These are observations of each host's CLI and of real refreshes, not proof that a given update completed. A verified procedure still needs the user's yes to its concrete command, and the result is checked with the host's own plugin listing afterwards.

`/update` installs the official release; `/update dev`, typed by the user, installs the development build (the tip of `main`, a `-dev` version). Where the plugin comes from decides which of the two a host delivers:

| Host | Release source | Development source |
| --- | --- | --- |
| Claude Code, Codex | `finolabs-vibecode@finolabs`, from the catalog `finolabs/plugins`, which pins the latest release tag | `finolabs-vibecode@finolabs-vibecode`, this repository's own catalog, which follows `main` (or the local checkout it was added from) |
| Antigravity | `https://github.com/finolabs/vibecode/tree/v<version>` | `https://github.com/finolabs/vibecode` |

Read the installed identifier from the host's listing first. Already on the source the target needs: run the update row. On the other source: run the switch row, which installs the wanted source and removes the other, because two installs list every skill twice. The plugin's own data and settings stay in the data root either way.

| Host | Update, same source | Switch to the release | Switch to the development build |
| --- | --- | --- | --- |
| Claude Code | `claude plugin marketplace update <catalog>`, then `claude plugin update <identifier>` | `claude plugin marketplace add finolabs/plugins`, `claude plugin install finolabs-vibecode@finolabs`, `claude plugin uninstall finolabs-vibecode@finolabs-vibecode` | `claude plugin marketplace add finolabs/vibecode`, `claude plugin install finolabs-vibecode@finolabs-vibecode`, `claude plugin uninstall finolabs-vibecode@finolabs` |
| Codex | `codex plugin marketplace upgrade <catalog>`, then `codex plugin remove <identifier>` and `codex plugin add <identifier>` | `codex plugin marketplace add finolabs/plugins`, `codex plugin remove finolabs-vibecode@finolabs-vibecode`, `codex plugin add finolabs-vibecode@finolabs` | `codex plugin marketplace add finolabs/vibecode`, `codex plugin remove finolabs-vibecode@finolabs`, `codex plugin add finolabs-vibecode@finolabs-vibecode` |
| Antigravity | `agy plugin install https://github.com/finolabs/vibecode/tree/v<version>` for a release (it replaces the installed copy) | the same command | `agy plugin install https://github.com/finolabs/vibecode` |

- **Verified** on 04/12/2026 in empty config folders (Claude Code 2.1.334, codex-cli 0.173.0, Antigravity CLI 1.5.23): the development source installed 0.3.7-dev on all three hosts, and each switch to the release then listed 0.3.6 and, on Claude Code and Codex, only that install. The switch back to the development build was run on all three too.
- Skip a `marketplace add` for a catalog the host already lists. When the catalog named `finolabs-vibecode` is a local folder, it is the user's own checkout: for `/update dev` the user updates that checkout (`git pull`), and nothing is added.
- Keep the host's own confirmation if it asks about an install command. Restart Claude Code afterwards. On Codex, open `/hooks` in a new session and trust the plugin's hooks again: every change of hook content makes Codex ask. A catalog refresh alone does not update the plugin on Codex.

Recheck the relevant host's help if it differs from these observations. Host-native installation may use its own network and provider policies; the automatic check is separate.

## An exact version

`/update <version>` needs each host's command for an exact version verified on its installed CLI before it is offered. Antigravity's is the install from `/tree/v<version>` above. On Claude Code and Codex none is verified yet: for a chosen version other than the one the catalog pins, report the accepted target and leave the host step to the user, naming the gap.

## Privacy of the automatic check

The automatic check is on by default and is the plugin's only automatic network call (the opt-in quota and context probes run the user's own programs; see PRIVACY.md): one HTTPS GET to `https://api.github.com/repos/finolabs/vibecode/releases/latest` when its cache is missing or at least 24 hours old. It uses the generic User-Agent `finolabs-vibecode-update-check` and sends nothing about the user: no name, machine, repository, session, installed version or metrics. GitHub necessarily sees the connection's source IP. There are no retries, redirects or proxies.

Only a timestamp and validated stable release tag are cached; skipped versions, a never-ask flag and a pinned version are stored separately in the same state folder, and `onboard.json` holds only `last_seen` and the skipped note ids. Files are mode `0600`. The commands `whats-new`, `onboard` and `target` make no network call; a chosen version is checked from the user's own `gh` output.

Set `FNL_UPDATE_CHECK=off` in the host's environment to stop checking and notices (including these helper commands); no files are changed while off. Metrics remain separately opt-in and local. The first release carrying the check notifies nobody: older installs do not carry the hook, and the carrying stable release equals itself. A `-dev` build does precede its own stable release. A missing cache produces no notice, and errors are silent with exit status 0.
