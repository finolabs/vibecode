#!/usr/bin/env python3
"""The commands that bring the plugin to a target, from the host's own listings.

Read-only: it runs no command, writes nothing and uses no network. A catalog name is only a
label on the user's machine, so every source must equal one of the fixed forms below, and an
unknown form is refused.

    update_plan.py plan  --host claude|codex|antigravity --target <X.Y.Z>|dev [--plugins F --catalogs F]
    update_plan.py ready --host claude|codex --target <X.Y.Z>|dev --catalogs F
    update_plan.py done  --host claude|codex --target <X.Y.Z>|dev --plugins F

F holds the output of the host's `plugin list --json` (--plugins) or `plugin marketplace list
--json` (--catalogs). `plan` prints the commands for the user's yes, `ready` checks after the
refresh what the catalog delivers, `done` checks the result. Exit 0, or 1 with one `refused:` line.
"""

import argparse
import json
import re
import shlex
import sys
from pathlib import Path

PLUGIN = "finolabs-vibecode"
REPO = "finolabs/vibecode"
URL = "https://github.com/%s"
# channel: (catalog name, the repository the catalog must come from)
CHANNELS = {"release": ("finolabs", "finolabs/plugins"), "dev": (PLUGIN, REPO)}
MIGRATION = "https://github.com/finolabs/plugins#codex"
VERSION = re.compile(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}", re.ASCII)
SCOPES = ("user", "project", "local")
LIMIT = 4 * 1024 * 1024


class Refused(Exception):
    pass


def load(path):
    try:
        with open(path, "rb") as handle:
            body = handle.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise ValueError
        return json.loads(body)
    except (OSError, ValueError, TypeError, RecursionError):
        raise Refused("a listing or catalog file is missing or unreadable") from None


def rows(data, key=None):
    data = data.get(key) if key and isinstance(data, dict) else data
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise Refused("the host's listing has an unexpected form")
    return data


def installs(host, path):
    """[(identifier, scope, project folder, version)] of every install of the plugin."""
    found = []
    for row in rows(load(path), None if host == "claude" else "installed"):
        name = row.get("id" if host == "claude" else "pluginId")
        if not isinstance(name, str) or name.partition("@")[0] != PLUGIN:
            continue
        scope, project = (row.get("scope"), row.get("projectPath")) if host == "claude" else ("user", None)
        if name == PLUGIN + "@Finolabs":
            raise Refused("installed from the older catalog Finolabs; migrate first: " + MIGRATION)
        if name not in [PLUGIN + "@" + catalog for catalog, _ in CHANNELS.values()]:
            raise Refused("an install comes from a catalog this skill does not know")
        if scope not in SCOPES or (scope == "user") != (project is None):
            raise Refused("an install has a scope this skill does not handle")
        if project is not None and not (isinstance(project, str) and project.isprintable()
                                        and Path(project).is_absolute()):
            raise Refused("an install names an unusable project folder")
        found.append((name, scope, project, row.get("version")))
    return found


def catalog(host, channel, path):
    """(folder, is it a local folder) of the registered catalog, or None when it is not registered."""
    name, repo = CHANNELS[channel]
    listed = rows(load(path), None if host == "claude" else "marketplaces")
    if host == "codex" and any(row.get("name") == "Finolabs" for row in listed):
        raise Refused("the older catalog Finolabs is registered; migrate first: " + MIGRATION)
    listed = [row for row in listed if row.get("name") == name]
    if not listed:
        return None
    if len(listed) > 1:
        raise Refused("the catalog %s is registered twice" % name)
    row, url = listed[0], URL % repo
    if host == "claude":
        folder = row.get("installLocation")
        source = {key: value for key, value in row.items() if key not in ("name", "installLocation")}
        official = [{"source": "github", "repo": repo}, {"source": "git", "url": url},
                    {"source": "git", "url": url + ".git"}]
        local = {"source": "directory", "path": folder}
    else:
        folder, source = row.get("root"), row.get("marketplaceSource")
        official = [{"sourceType": "git", "source": url}, {"sourceType": "git", "source": url + ".git"}]
        local = {"sourceType": "local", "source": folder}
    if not isinstance(folder, str) or not folder.isprintable() or not Path(folder).is_absolute():
        raise Refused("the catalog %s has no usable folder" % name)
    if source in official:
        return folder, False
    if channel == "dev" and source == local:
        return folder, True
    raise Refused("the catalog %s does not come from %s" % (name, url))


def delivers(host, channel, target, folder):
    """The catalog's one entry must be exactly the official plugin at the target."""
    file = ".claude-plugin/marketplace.json" if host == "claude" else ".agents/plugins/marketplace.json"
    entries = [row for row in rows(load(Path(folder) / file), "plugins") if row.get("name") == PLUGIN]
    if len(entries) != 1:
        raise Refused("the catalog does not hold exactly one entry for the plugin")
    source = entries[0].get("source")
    if channel == "dev":
        if source != ("./" if host == "claude" else {"source": "local", "path": "./"}):
            raise Refused("the development catalog's entry is not its own folder")
        return
    pinned = source.get("ref") if isinstance(source, dict) else None
    want = ({"source": "github", "repo": REPO} if host == "claude"
            else {"source": "url", "url": URL % REPO + ".git"})
    if source != {**want, "ref": pinned}:
        raise Refused("the catalog's entry is not a release tag of %s" % (URL % REPO))
    if pinned != "v" + target:
        raise Refused("the catalog has not moved to %s yet" % target)


def plan(host, channel, target, plugins, catalogs):
    if host == "antigravity":
        return ["run: agy plugin install " + URL % REPO + ("" if channel == "dev" else "/tree/v" + target)]
    name, repo = CHANNELS[channel]
    wanted, found = PLUGIN + "@" + name, installs(host, plugins)
    if not found:
        raise Refused("the plugin is not in this host's listing")
    registered = catalog(host, channel, catalogs)
    if registered is None:
        lines = ["run: %s plugin marketplace add %s" % (host, repo)]
    elif registered[1]:
        lines = ["local: the development source is the user's own folder %s; they update it themselves"
                 % shlex.quote(registered[0])]
    else:
        lines = ["run: %s plugin marketplace %s %s" % (host, "update" if host == "claude" else "upgrade", name)]
    lines.append("check: update_plan.py ready")
    for scope, project in sorted({(scope, project or "") for _, scope, project, _ in found}):
        here = [row[0] for row in found if (row[1], row[2] or "") == (scope, project)]
        cd = "cd %s && " % shlex.quote(project) if project else ""
        flag = " --scope " + scope if host == "claude" else ""
        if host == "claude" and scope == "project":
            lines.append("note: the next commands change a settings file this project's team shares")
        # `codex plugin add` replaces an installed copy, so nothing is removed before the new one is in.
        verb = "add" if host == "codex" else "update" if wanted in here else "install"
        lines.append("run: %s%s plugin %s %s%s" % (cd, host, verb, wanted, flag))
        lines += ["run: %s%s plugin %s %s%s" % (cd, host, "remove" if host == "codex" else "uninstall", old, flag)
                  for old in sorted(set(here) - {wanted})]
    return lines + ["check: update_plan.py done"]


def done(host, channel, target, plugins):
    wanted, found = PLUGIN + "@" + CHANNELS[channel][0], installs(host, plugins)
    if not found or any(row[0] != wanted for row in found):
        raise Refused("the listing does not show %s alone" % wanted)
    if channel == "release" and any(row[3] != target for row in found):
        raise Refused("an install is not at %s" % target)
    return ["ok: %s%s" % (wanted, "" if channel == "dev" else " " + target)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("plan", "ready", "done"))
    parser.add_argument("--host", required=True, choices=("claude", "codex", "antigravity"))
    parser.add_argument("--target", required=True)
    parser.add_argument("--plugins")
    parser.add_argument("--catalogs")
    args = parser.parse_args(argv)
    channel = "dev" if args.target == "dev" else "release"
    try:
        if channel == "release" and not VERSION.fullmatch(args.target):
            raise Refused("the target is not a stable version or dev")
        if args.step == "plan":
            lines = plan(args.host, channel, args.target, args.plugins, args.catalogs)
        elif args.host == "antigravity":
            raise Refused("Antigravity has no catalog; read `agy plugin list`")
        elif args.step == "ready":
            registered = catalog(args.host, channel, args.catalogs)
            if registered is None:
                raise Refused("the catalog is not registered")
            delivers(args.host, channel, args.target, registered[0])
            lines = ["ok: the catalog delivers " + args.target]
        else:
            lines = done(args.host, channel, args.target, args.plugins)
    except Refused as error:
        print("refused: %s" % error)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
