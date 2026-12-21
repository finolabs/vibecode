# update

Typed by the user only.

**What it does.** Shows the installed and cached available versions, updates to the latest official release through the host's own command after your clear yes, then walks the new version's setup checklist. It can also show what is new without changing anything, target a chosen version, move to the development build when you ask for it (`/update dev`), pin or unpin a version, skip a release, or stop update notices.

**When to use it.** A session-start notice says a newer version is available, you want to know what a release changed, or you want to hold, skip or choose a version.

**Type:** Claude Code `/finolabs-vibecode:update` or `/update`; Codex `$update`; Antigravity `/update`. Arguments: `[status | whats-new | <version> | dev | pin <version> | unpin | skip <version> | never]`.

## Tips

- In a delegated run, do not run `/update`; the coordinator does.
- A notice is not permission: nothing is installed before your yes to the exact host command.
- Update reports the install result first, then the first step needed to use it. Restart Claude Code if the old copy is loaded. On Codex, open `/hooks` in a new session and trust the plugin’s hooks again when asked. Claude Code and Codex install the release their catalog pins, which a catalog pull request moves to the new tag after each release; until then `/update` says the catalog has not moved and leaves the installed plugin as it is. Antigravity installs straight from the release tag.
- On Claude Code and Codex, `/update` checks that the catalog it is about to install from is the official one, and it stops when it is not. Antigravity installs from the official address directly.
- On Codex, the plan lists installed plugins for each known catalog. If your CLI lacks `--marketplace` on `plugin list`, upgrade Codex before using the plan or update the plugin through the host yourself.
- The plan skips Claude Code project scopes that point to the default install's settings. Update those copies from the default Claude Code install.
- `/update` always means the official release, also when you are on a `-dev` build now; it then switches the plugin to the release source and says so first. `/update dev` is the only way to the development build.
- `/update whats-new` only shows the checklist; it installs and changes nothing.
- After an upgrade to 0.4.0 the checklist offers to move your machine settings from `host.md` to `settings.json` (`/setup convert`, with a preview and a backup); update the plugin on every host first, because an older plugin then reads every opt-in as off. The checklist keeps the step open if a converted install loses its settings file.
- Before saving a unit review policy, follow the all-install upgrade warning in `setup` “Project settings”.
- `FNL_UPDATE_CHECK=off` stops the daily check, the notices and these helper commands.
