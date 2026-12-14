#!/usr/bin/env python3
"""Preview resolved quota commands, then apply only that digest-bound plan."""
import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import quota_probe as qp

ON_DEMAND_CONSENT = (
    "When the coordinator is about to delegate, and a reading is older than 15 minutes, "
    "it runs each agent's own read-only usage command (`agy`, `claude`, `codex`) once; "
    "those programs contact their providers with your own accounts, and the plugin sends nothing about you."
)


def excluded(path):
    path = Path(path)
    roots = [Path(p).resolve() for p in ("/tmp", "/var/tmp", "/var/folders")]
    roots += [dr.account_home() / "Downloads", dr.account_home() / "tmp"]
    root = dr.consent_root()
    if root is not None:
        roots.append(root / "tmp")
    if any(path == base or base in path.parents for base in roots) or any(p.lower() == "downloads" for p in path.parts):
        raise ValueError("temporary or downloads path")
    if any(os.path.lexists(p / ".git") and not (qp.in_homebrew(path) and p == qp.HOMEBREW_PREFIX)
           for p in path.parents):
        raise ValueError("repository path")


def package_opt(path):
    """The package manager's stable spelling for a file inside a versioned Cellar folder."""
    path = Path(path)
    if not path.is_absolute():
        return None
    for index, part in enumerate(path.parts[:-3]):
        if part == "Cellar" and re.fullmatch(qp.VERSION_FOLDER.pattern + r"(?:_[0-9]+)?", path.parts[index + 2]):
            return Path(*path.parts[:index], "opt", path.parts[index + 1], *path.parts[index + 3:])
    return None


def resolve_executable(agent):
    if agent not in qp.SOURCES:
        raise ValueError("agent")
    # Ignore relative and empty PATH entries; resolution happens only in preview.
    search = os.pathsep.join(p for p in os.get_exec_path() if Path(p).is_absolute())
    found = shutil.which(agent, path=search)
    if not found or Path(found).name != agent:
        raise ValueError("executable missing or wrong name")
    excluded(Path(found).absolute())
    path = Path(found).resolve(strict=True)
    excluded(path)
    first = qp.checked_path(path)
    interpreter = None
    if first.startswith(b"#!"):
        words = first[2:].decode().strip().split()
        if not words or not Path(words[0]).is_absolute():
            raise ValueError("shebang")
        if words[0] == "/usr/bin/env":
            if len(words) != 2 or not re.fullmatch(r"[A-Za-z0-9._+-]+", words[1]):
                raise ValueError("env shebang")
            candidate = shutil.which(words[1], path=search)
            if not candidate:
                raise ValueError("interpreter missing")
        elif len(words) == 1:
            candidate = words[0]
        else:
            raise ValueError("interpreter options unsupported")
        excluded(Path(candidate).absolute())
        interpreter = str(Path(candidate).resolve(strict=True))
        excluded(Path(interpreter))
        qp.checked_path(interpreter)
    entry = {"executable": str(Path(found).absolute()), "resolved": str(path), "interpreter": interpreter}
    qp.checked_executable(agent, entry)
    stable = package_opt(entry["executable"])
    if stable is not None:
        try:
            excluded(stable)
            if stable.resolve(strict=True) == path:
                candidate = dict(entry, executable=str(stable))
                qp.checked_executable(agent, candidate)
                return candidate
        except (OSError, RuntimeError, ValueError):
            pass
    return entry


def read_host():
    try:
        return dr.read_data("host.md").decode()
    except FileNotFoundError:
        return ""


def render(plan, confirmed=False):
    lines = ["## Quota probe", "", "- Quota probe: " + plan["choice"], "- Date: " + plan["date"]]
    if plan["choice"] == "on":
        lines.append("- Agents: " + ", ".join(plan["agents"]))
        for agent, entry in plan["agents"].items():
            lines.append(f"- Executable {agent}: {entry['executable']}")
            lines.append(f"- Resolved {agent}: {entry['resolved']}")
            if confirmed:
                lines.append(f"- Resolved digest {agent}: {hashlib.sha256(entry['resolved'].encode()).hexdigest()}")
            if entry["interpreter"]:
                lines.append(f"- Interpreter {agent}: {entry['interpreter']}")
        for label, path in plan["configs"].items():
            lines.append(f"- Claude config: {label}: {path}")
        for label, path in plan["homes"].items():
            lines.append(f"- Codex home: {label}: {path}")
        if plan["floors"]:
            lines.append("- Weekly floor: " + ", ".join(f"{name}={percent}" for name, percent in sorted(plan["floors"].items())))
    return "\n".join(lines) + "\n\n"


def replace_section(text, new):
    # Locate real headings with byte-preserving offsets, ignoring fenced examples.
    headings, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None and re.match(r"^#{1,2} ", line):
            headings.append((offset, line.strip()))
        offset += len(line)
    matches = [i for i, (_, heading) in enumerate(headings) if heading == "## Quota probe"]
    if len(matches) > 1:
        raise ValueError("duplicate quota section")
    newline = "\r\n" if "\r\n" in text else "\n"
    new = new.replace("\n", newline)
    if matches:
        i = matches[0]
        end = headings[i + 1][0] if i + 1 < len(headings) else len(text)
        return text[:headings[i][0]] + new + text[end:]
    return text + (newline * (2 if not text.endswith(newline) else 1) if text and not text.endswith(newline * 2) else "") + new


def digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_folders(folders):
    try:
        qp.validate_configs(folders)
    except FileNotFoundError as error:
        raise ValueError("config folder missing") from error
    except OSError as error:  # a symlink or unreadable component under the no-follow walk
        raise ValueError("unsafe config folder") from error


def listed(folders, default, family):
    """Distinct folders of one family with the default install's folder first under `default` when not listed;
    at most four in all, counted apart from the other family (owner decision, 01/12/2026)."""
    if family == "Codex":
        return codex_homes(folders, default)
    unique = {}
    for label, path in folders.items():
        try:
            os.path.samefile(path, path)
            if any(os.path.samefile(path, previous) for previous in unique.values()):
                continue
        except FileNotFoundError as error:
            raise ValueError("config folder missing") from error
        unique[label] = path
    if not any(os.path.samefile(path, default) for path in unique.values() if Path(default).exists()):
        if "default" in unique:
            raise ValueError("default label names another folder")
        unique = {"default": default, **unique}
    if len(unique) > qp.MAX_INSTALLS:
        raise ValueError(f"more than {qp.MAX_INSTALLS} {family} installs")
    validate_folders(unique)
    return unique


def codex_homes(homes, default):
    """Checked Codex homes with `default` first, one key per folder (review of PR 420).

    `default` names exactly the default folder and that folder takes no other label. Every listed folder passes the
    no-follow checks before its identity is compared, so a symlink is never followed. A default folder that does not
    exist yet is still recorded and left unchecked: its own reading fails later without touching the others."""
    checked, identities = {}, {}
    if os.path.lexists(default):
        validate_folders({"default": default})
        info = os.stat(default)
        identities[(info.st_dev, info.st_ino)] = "default"
    for label, path in homes.items():
        if label == "default":
            if path != default:
                raise ValueError(f"label default is the default Codex home {default} only")
            continue
        if path == default:
            raise ValueError("the default Codex home is listed as default only")
        validate_folders({label: path})
        info = os.stat(path)
        owner = identities.get((info.st_dev, info.st_ino))
        if owner == "default":
            raise ValueError("the default Codex home is listed as default only")
        if owner:
            continue  # the same folder under two labels is one install
        identities[(info.st_dev, info.st_ino)] = label
        checked[label] = path
    result = {"default": default, **checked}
    if len(result) > qp.MAX_INSTALLS:
        raise ValueError(f"more than {qp.MAX_INSTALLS} Codex installs")
    return result


def settings_value(plan):
    raw = render(plan, confirmed=True).encode()
    data, _ = qp.machine_settings.build_conversion(raw, qp.now().date())
    return json.loads(data)["quota_probe"]


def preview(agents, configs=None, off=False, floors=None, homes=None):
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid data root")
    if len(set(agents)) != len(agents) or set(agents) - qp.SOURCES.keys() or (not off and not agents):
        raise ValueError("agents")
    if off and floors:
        raise ValueError("off plan")
    folders, codex = dict(configs or {}), dict(homes or {})
    if any(qp.has_line_break(value) for pair in (*folders.items(), *codex.items()) for value in pair):
        raise ValueError("newline or carriage return in quota label or path")
    if "claude" in agents and not off:
        folders = listed(folders, str(dr.account_home() / ".claude"), "Claude")
    elif folders:
        raise ValueError("Claude not selected")
    if codex and ("codex" not in agents or off):
        raise ValueError("Codex not selected")
    if codex:
        codex = listed(codex, str(dr.account_home() / ".codex"), "Codex")
    snap = qp.machine_settings.load(canonical_only=True)
    if snap.error is not None and not isinstance(snap.error, FileNotFoundError):
        raise snap.error
    text = snap.host()
    old = qp.section(text).splitlines() if not snap.converted else []
    for agent in agents:
        if any(line.startswith(f"- Executable {agent}: ") for line in old):
            if not any(line.startswith(f"- Resolved {agent}: ") for line in old):
                print(f"Quota probe {agent} needs re-preview: missing Resolved record.", file=sys.stderr)
            elif not any(line.startswith(f"- Resolved digest {agent}: ") for line in old):
                print(f"Quota probe {agent} needs re-preview: missing Resolved digest.", file=sys.stderr)
    plan = {"choice": "off" if off else "on", "date": qp.now().date().isoformat(),
            "created": qp.stamp(qp.now()), "root": str(root), "host_digest": hashlib.sha256(text.encode()).hexdigest(),
            "agents": {a: resolve_executable(a) for a in agents} if not off else {}, "configs": folders,
            "homes": codex, "floors": {} if off else dict(floors or {})}
    validate_plan(plan)
    if snap.converted:
        import settings_writer
        update = settings_writer.transact("set", area="quota_probe", value=settings_value(plan), root=root)
        plan["settings_token"] = update.token
    else:
        replace_section(text, render(plan))
    value = digest(plan)
    with qp.state_folder(create=True) as folder:
        qp.write_json(folder, "preview.json", {"plan": plan, "digest": value})
    return plan, value


def validate_plan(plan):
    if not isinstance(plan, dict) or set(plan) - {"settings_token"} != {"choice", "date", "created", "root", "host_digest", "agents", "configs", "homes", "floors"}:
        raise ValueError("plan")
    if plan["choice"] not in {"on", "off"} or plan["root"] != str(dr.consent_root()):
        raise ValueError("choice or root changed")
    if not re.fullmatch(r"[0-9a-f]{64}", plan["host_digest"]):
        raise ValueError("host digest")
    qp.datetime.strptime(plan["date"], "%Y-%m-%d")
    if not qp.timedelta(0) <= qp.now() - qp.timestamp(plan["created"]) <= qp.timedelta(minutes=60):
        raise ValueError("preview expired; preview again")
    agents, folders, homes = plan["agents"], plan["configs"], plan["homes"]
    for mapping in (folders, homes):
        if isinstance(mapping, dict) and any(isinstance(value, str) and qp.has_line_break(value) for pair in mapping.items() for value in pair):
            raise ValueError("newline or carriage return in quota label or path")
    if (not isinstance(agents, dict) or set(agents) - qp.SOURCES.keys() or not isinstance(folders, dict)
            or not isinstance(homes, dict)):
        raise ValueError("agents")
    floors = plan["floors"]
    if not isinstance(floors, dict) or not all(isinstance(k, str) and type(v) is int for k, v in floors.items()):
        raise ValueError("weekly floor")
    if plan["choice"] == "off":
        if agents or folders or homes or floors:
            raise ValueError("off plan")
        return
    if not agents:
        raise ValueError("agents")
    for agent, entry in agents.items():
        if not isinstance(entry, dict) or set(entry) != {"executable", "resolved", "interpreter"}:
            raise ValueError("executable")
        if any(qp.has_line_break(value) for value in entry.values() if isinstance(value, str)):
            raise ValueError("newline or carriage return in quota path")
        path = Path(entry["executable"])
        if not path.is_absolute() or ".." in path.parts or path.name != agent:
            raise ValueError("executable missing or wrong name")
        excluded(path)
        resolved = path.resolve(strict=True)
        if str(resolved) != entry["resolved"]:
            raise ValueError("executable target changed; preview again")
        excluded(resolved)
        if entry["interpreter"]:
            excluded(Path(entry["interpreter"]))
        qp.checked_executable(agent, entry)
    if "claude" in agents:
        validate_folders(folders)
        if not any(os.path.samefile(path, dr.account_home() / ".claude") for path in folders.values()):
            raise ValueError("default install missing")
    elif folders:
        raise ValueError("Claude not selected")
    if homes:
        if "codex" not in agents:
            raise ValueError("Codex not selected")
        default = str(dr.account_home() / ".codex")
        if homes.get("default") != default or codex_homes(homes, default) != homes:
            raise ValueError("default install missing")
    if floors:
        value = ", ".join(f"{name}={percent}" for name, percent in sorted(floors.items()))
        if qp.parse_floors(value, list(agents), folders, homes) != floors:
            raise ValueError("weekly floor")


def apply(plan, supplied_digest, yes=False):
    if not yes or not isinstance(supplied_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", supplied_digest):
        raise ValueError("clear yes and full preview digest required")
    # The caller's JSON is only an optional consistency check; never authority.
    # No create here: a missing preview must leave even the state tree untouched.
    with qp.state_folder(writer=True) as state:
        saved = qp.read_json(state, "preview.json")
        if (not isinstance(saved, dict) or set(saved) != {"plan", "digest"}
                or saved["digest"] != supplied_digest or digest(saved["plan"]) != supplied_digest
                or (plan is not None and plan != saved["plan"])):
            raise ValueError("digest mismatch; preview again")
        plan = saved["plan"]
        validate_plan(plan)
        import settings_writer
        with settings_writer.locked_root(Path(plan["root"])) as folder:
            if "settings_token" in plan:
                update = settings_writer.prepare(folder, Path(plan["root"]), "set", area="quota_probe",
                                                value=settings_value(plan))
                settings_writer.authorize(update, plan["settings_token"], ["quota_probe.enabled"])
                if update.old_bindings != update.new_bindings:
                    settings_writer.invalidate(state, update.old_bindings, update.new_bindings)
                settings_writer.publish(folder, update)
            else:
                if qp.machine_settings.load(canonical_only=True).source is not None:
                    raise ValueError("preview stale")
                try:
                    text = dr.read_file(folder, "host.md", 262144).decode()
                except FileNotFoundError:
                    text = ""
                if hashlib.sha256(text.encode()).hexdigest() != plan["host_digest"]:
                    raise ValueError("host changed; preview again")
                result = replace_section(text, render(plan, confirmed=True)).encode()
                if len(result) > 262144:
                    raise ValueError("host too large")
                # Drop the readings of removed or rebound labels before the new section is visible, under the state lock
                # that every cache writer takes: a reader sees the old section, or the new one with no stale reading. A
                # failed invalidation raises here and leaves the host config unchanged.
                invalidate(state, qp.section(text), plan)
                dr.atomic_write(folder, "host.md", result)
        os.unlink("preview.json", dir_fd=state)


BINDING = re.compile(r"- (Claude config|Codex home): ([a-z0-9-]{1,20}): (.+)")


def invalidate(state, old_section, plan):
    """Drop readings and backoff of every install whose label is removed or now names another folder, so an old
    reading never speaks for a rebound label. Runs under the state folder's lock. A reading in flight keeps its
    reservation until its child exits; it rechecks the recorded installs before it writes, so it publishes nothing
    for an install this changed."""
    home = str(dr.account_home() / ".codex")
    old = {"claude": {}, "codex": {}}
    for line in old_section.splitlines():
        match = BINDING.fullmatch(line)
        if match:
            old["claude" if match[1] == "Claude config" else "codex"][match[2]] = match[3]
    # A section with no Codex home lines reads as the default home alone.
    old["codex"] = old["codex"] or {"default": home}
    new = {"claude": plan["configs"], "codex": plan["homes"] or {"default": home}}
    agents = set(plan["agents"])
    for name in ("quota.json", "backoff.json"):
        try:
            data = qp.read_json(state, name)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict):
            os.unlink(name, dir_fd=state)
            continue
        for agent in list(data):
            labels = data[agent] if isinstance(data[agent], dict) else {}
            if agent not in agents:
                del data[agent]
                continue
            if agent in ("claude", "codex"):
                data[agent] = {label: value for label, value in labels.items()
                               if label in new[agent] and label in old[agent] and old[agent][label] == new[agent][label]}
                if not data[agent]:
                    del data[agent]
        qp.write_json(state, name, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "apply"))
    parser.add_argument("--agents", nargs="*", choices=tuple(qp.SOURCES), default=[])
    parser.add_argument("--claude-config", action="append", default=[], metavar="LABEL:/ABS/PATH")
    parser.add_argument("--codex-home", action="append", default=[], metavar="LABEL:/ABS/PATH")
    parser.add_argument("--weekly-floor", action="append", default=[], metavar="FAMILY/LABEL=PERCENT",
                        help="weekly quota left (10-95) below which that install counts as out of quota for routing")
    parser.add_argument("--off", action="store_true")
    parser.add_argument("--plan", help="optional consistency check against the stored preview; never applied directly")
    parser.add_argument("--digest")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "preview":
            folders, homes = {}, {}
            for target, values in ((folders, args.claude_config), (homes, args.codex_home)):
                for value in values:
                    label, path = value.split(":", 1)
                    if label in target:
                        raise ValueError("duplicate label")
                    target[label] = path
            floors = {}
            for item in args.weekly_floor:
                name, _, percent = item.partition("=")
                if name in floors or not re.fullmatch(r"[0-9]{1,2}", percent):
                    raise ValueError("weekly floor")
                floors[name] = int(percent)
            plan, value = preview(args.agents, folders, args.off, floors, homes)
            if plan["choice"] == "on":
                print(ON_DEMAND_CONSENT)
            print(render(plan), end="")
            print("Plan: " + json.dumps(plan, separators=(",", ":")))
            print("Digest: " + value)
            print("Preview saved privately; host configuration unchanged.")
        else:
            apply(json.loads(args.plan or "null"), args.digest, args.yes)
            print("Quota probe section saved; no usage command was run.")
    except (OSError, ValueError, TypeError, KeyError) as error:
        from settings_writer import diagnostic
        print("Quota setup refused: " + (diagnostic(error) or str(error)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
