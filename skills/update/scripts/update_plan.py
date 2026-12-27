#!/usr/bin/env python3
"""The commands that bring the plugin to a target, from the host's own listings.

Read-only: it runs no command, writes nothing and uses no network. A catalog name is only a
label on the user's machine, so every source must equal one of the fixed forms below, and an
unknown form is refused.

    update_plan.py plan      --host claude|codex|antigravity --target <X.Y.Z>|dev [--plugins F --catalogs F]
    update_plan.py ready     --host claude|codex --target <X.Y.Z>|dev --catalogs F --now F
    update_plan.py installed --host claude|codex --target <X.Y.Z>|dev --plugins F --now F
    update_plan.py done      --host claude|codex --target <X.Y.Z>|dev --plugins F --now F

F holds the output of the host's `plugin list --json` (--plugins) or `plugin marketplace list
--json` (--catalogs), both saved before the question; --now is the same listing, saved again.
`plan` prints the commands for the user's yes. `ready` checks after the refresh that the source is
the one the user saw and what it delivers, `installed` that the wanted copy is in everywhere
before another one is removed, `done` the result. Exit 0, or 1 with one `refused:` line.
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
DEFAULT_PROJECT_NOTE = ("note: a project scope points to the default Claude Code install's settings. "
                        "Update that copy from the default Claude Code install.")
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
    """Return the covered install rows and whether any project scope was skipped."""
    found = []
    skipped = False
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
        if scope == "project":
            try:
                default_config = Path.home().joinpath(".claude").resolve()
                project_config = Path(project).joinpath(".claude").resolve()
            except (OSError, RuntimeError):
                raise Refused("cannot resolve the Claude Code project config folder") from None
            if project_config == default_config:
                skipped = True
                continue
        found.append((name, scope, project, row.get("version")))
    return found, skipped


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


def places(found):
    """The scopes and project folders the plugin is installed in."""
    return sorted({(scope, project or "") for _, scope, project, _ in found})


def plan(host, channel, target, plugins, catalogs):
    if host == "antigravity":
        return ["run: agy plugin install " + URL % REPO + ("" if channel == "dev" else "/tree/v" + target),
                "check: `agy plugin list` shows %s at %s" % (
                    PLUGIN, "the development version" if channel == "dev" else "exactly " + target)]
    name, repo = CHANNELS[channel]
    wanted = PLUGIN + "@" + name
    found, skipped = installs(host, plugins)
    notes = [DEFAULT_PROJECT_NOTE] if skipped else []
    if skipped and not found:
        return notes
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
    lines = notes + lines + ["check: update_plan.py ready"]
    removals = []
    for scope, project in places(found):
        here = [row[0] for row in found if (row[1], row[2] or "") == (scope, project)]
        cd = "cd %s && " % shlex.quote(project) if project else ""
        flag = " --scope " + scope if host == "claude" else ""
        if host == "claude" and scope == "project":
            lines.append("note: the next commands change a settings file this project's team shares")
        # `codex plugin add` replaces an installed copy, so nothing is removed before the new one is in.
        verb = "add" if host == "codex" else "update" if wanted in here else "install"
        lines.append("run: %s%s plugin %s %s%s" % (cd, host, verb, wanted, flag))
        removals += ["run: %s%s plugin %s %s%s" % (cd, host, "remove" if host == "codex" else "uninstall", old, flag)
                     for old in sorted(set(here) - {wanted})]
    if removals:
        lines += ["check: update_plan.py installed", *removals]
    return lines + ["check: update_plan.py done"]


def ready(host, channel, target, catalogs, now):
    before, after = catalog(host, channel, catalogs), catalog(host, channel, now)
    if after is None:
        raise Refused("the catalog is not registered")
    # A catalog the plan adds is the official one; any other must be the one the user saw.
    if after[1] if before is None else after != before:
        raise Refused("the catalog's source changed after the preview; plan again")
    delivers(host, channel, target, after[0])
    return ["ok: the catalog delivers " + target]


def result(host, channel, target, plugins, now, alone):
    wanted = PLUGIN + "@" + CHANNELS[channel][0]
    before, _ = installs(host, plugins)
    after, _ = installs(host, now)
    copies = [row for row in after if row[0] == wanted]
    if not before or places(copies) != places(before):
        raise Refused("%s is not in exactly the places of the preview" % wanted)
    if channel == "release" and any(row[3] != target for row in copies):
        raise Refused("an install is not at %s" % target)
    if alone and len(copies) != len(after):
        raise Refused("the listing does not show %s alone" % wanted)
    return ["ok: %s%s" % (wanted, "" if channel == "dev" else " " + target)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("plan", "ready", "installed", "done"))
    parser.add_argument("--host", required=True, choices=("claude", "codex", "antigravity"))
    parser.add_argument("--target", required=True)
    parser.add_argument("--plugins")
    parser.add_argument("--catalogs")
    parser.add_argument("--now")
    args = parser.parse_args(argv)
    channel = "dev" if args.target == "dev" else "release"
    try:
        if channel == "release" and not VERSION.fullmatch(args.target):
            raise Refused("the target is not a stable version or dev")
        if args.step == "plan":
            lines = plan(args.host, channel, args.target, args.plugins, args.catalogs)
        elif args.host == "antigravity":
            raise Refused("Antigravity has no catalog; read `agy plugin list`")
        elif args.now is None:
            raise Refused(f"{args.step} requires --now")
        elif args.step == "ready":
            lines = ready(args.host, channel, args.target, args.catalogs, args.now)
        else:
            lines = result(args.host, channel, args.target, args.plugins, args.now, args.step == "done")
    except Refused as error:
        print("refused: %s" % error)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
