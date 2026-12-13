# Frozen reader functions from scripts/quota_probe.py at e5cec10ec54d2daccfdc0655384c5fe80c1fb515.
# Test fixture for settings parity; not imported by product code.
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import data_root as dr


MAX_INSTALLS = 4


SOURCES = {"agy": "agy-usage", "claude": "claude-usage", "codex": "codex-rate-limits"}


LABEL = re.compile(r"[a-z0-9-]{1,20}")


def section(text):
    """Unique real heading only; examples in fenced blocks cannot opt in."""
    lines, fence = [], None
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence is None:
            lines.append(line)
    parts = re.split(r"^## (.+?)\s*$", "\n".join(lines), flags=re.M)
    found = [parts[i + 1] for i in range(1, len(parts), 2) if parts[i] == "Quota probe"]
    if len(found) != 1:
        return ""
    return found[0]


def config():
    if os.environ.get("FNL_QUOTA_PROBE", "").lower() == "off":
        return {}
    return canonical_config()


def canonical_config(*, inventory=False, strict=False):
    """Read recorded installs for display; this alone never authorizes execution.

    With `inventory`, every agent the config lists appears with its installs, even one whose executable still needs a
    confirmation (the installs routing and the merge check expect; routing-resolver.md decision 4), so an incomplete
    enabled config is never taken for an absent family. With `strict`, a config that cannot be read raises
    ValueError instead of reading as none; a missing file is still no config."""
    try:
        text = dr.read_data("host.md").decode()
        if strict and len(re.findall(r"^## Quota probe\s*$", text, re.M)) > 1:
            raise ValueError("duplicate quota section")
        # Preserve non-CR/LF separators while locating the section so they
        # cannot disappear before configuration values are validated.
        guarded = text.translate(str.maketrans({char: "\0" for char in "\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"}))
        if "\0" in section(guarded):
            raise ValueError("line break in quota config")
        body = section(text)
        values, folders, homes = {}, {}, {}
        for line in body.splitlines():
            if not line.strip():
                continue
            match = re.fullmatch(r"- ([A-Za-z ]+): (.+)", line)
            if not match:
                raise ValueError("config")
            key, value = match.groups()
            if key in ("Claude config", "Codex home"):
                target = folders if key == "Claude config" else homes
                label, path = value.split(": ", 1)
                if not LABEL.fullmatch(label) or label in target:
                    raise ValueError("label")
                target[label] = path
            elif key in values:
                raise ValueError("duplicate")
            else:
                values[key] = value
        if values.get("Quota probe") != "on":
            return {}
        datetime.strptime(values["Date"], "%Y-%m-%d")
        agents = values["Agents"].split(", ")
        if not agents or len(set(agents)) != len(agents) or set(agents) - SOURCES.keys():
            raise ValueError("agents")
        allowed = {"Quota probe", "Date", "Agents", "Weekly floor"} | {f"{kind} {a}" for a in agents for kind in ("Executable", "Resolved", "Resolved digest", "Interpreter")}
        if (set(values) - allowed or ("claude" in agents and not 1 <= len(folders) <= MAX_INSTALLS)
                or (folders and "claude" not in agents) or len(homes) > MAX_INSTALLS or (homes and "codex" not in agents)):
            raise ValueError("config")
        if len(set(folders.values())) != len(folders) or len(set(homes.values())) != len(homes):
            raise ValueError("duplicate folder")
        # One key per Codex install (owner decision, 01/12/2026; codex-installs.md): `default` names exactly
        # `~/.codex`, and only it. A section without Codex home lines keeps the default home alone.
        if homes and homes.get("default") != str(dr.account_home() / ".codex"):
            raise ValueError("codex default home")
        if "Weekly floor" in values:
            parse_floors(values["Weekly floor"], agents, folders, homes)
        installs = {"claude": folders, "codex": homes or {"default": None}}
        result = {}
        for agent in agents:
            if inventory:
                result[agent] = {"configs": installs.get(agent, {"default": None})}
                continue
            if "Resolved " + agent not in values:
                continue  # Legacy records need a new preview and confirmation.
            resolved = values["Resolved " + agent]
            confirmed = values.get("Resolved digest " + agent, "")
            if confirmed != hashlib.sha256(resolved.encode()).hexdigest():
                continue  # Missing or changed confirmation requires a new preview.
            executable = values["Executable " + agent]
            interpreter = values.get("Interpreter " + agent)
            for path in [executable, *([interpreter] if interpreter else [])]:
                if not Path(path).is_absolute():
                    raise ValueError("absolute executable")
            result[agent] = {"executable": executable, "interpreter": interpreter,
                             "configs": installs.get(agent, {"default": None})}
            result[agent]["resolved"] = values["Resolved " + agent]
        return result
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, UnicodeError) as error:
        if strict:
            raise ValueError("quota config invalid") from error
        return {}


FLOOR = re.compile(r"(claude|codex|agy)/([A-Za-z0-9_-]{1,32})=([0-9]{1,2})")


def parse_floors(value, agents, folders, homes=None):
    """{"<family>/<label>": percent} from a `Weekly floor` value such as `claude/work=15, codex/default=20`.

    Each install names a recorded agent (a Claude label from `Claude config`, `default` for the others) once, with a
    whole percent of weekly quota remaining from 10 to 95: below it the install counts as out of quota for routing."""
    floors = {}
    for item in value.split(", "):
        match = FLOOR.fullmatch(item)
        if not match:
            raise ValueError("weekly floor")
        family, label, percent = match[1], match[2], int(match[3])
        known = folders if family == "claude" else homes if family == "codex" and homes else {"default": None}
        if family not in agents or label not in known or not 10 <= percent <= 95 or f"{family}/{label}" in floors:
            raise ValueError("weekly floor")
        floors[f"{family}/{label}"] = percent
    return floors


def weekly_floors():
    """The recorded weekly floors while the probe is on, else {}; an invalid section turns the probe off (and these)."""
    try:
        if not config():
            return {}
        values = {}
        for line in section(dr.read_data("host.md").decode()).splitlines():
            if line.startswith("- Weekly floor: "):
                values["Weekly floor"] = line[len("- Weekly floor: "):]
        if "Weekly floor" not in values:
            return {}
        recorded = canonical_config()
        agents = list(recorded)
        folders = recorded.get("claude", {}).get("configs", {})
        homes = recorded.get("codex", {}).get("configs", {})
        return parse_floors(values["Weekly floor"], agents, folders, homes)
    except (OSError, ValueError, KeyError, UnicodeError):
        return {}


def live_evidence(current=None):
    """A strict snapshot for `live_out`: the canonical config's installs (every recorded agent), the cache, the
    backoff records, the rate-limit markers and the time `host.md` last changed. An unreadable or malformed file
    raises ValueError or OSError; a missing state folder raises FileNotFoundError (no evidence)."""
    current = current or now()
    configs = canonical_config(inventory=True, strict=True)
    # Agents whose live read this request would refuse: the probe is off, the install's executable is not
    # confirmed, or the program changed since setup. Their cached readings are never evidence.
    confirmed = config()
    refused = set()
    for agent in configs:
        entry = confirmed.get(agent)
        if entry is None or program_change(entry) is not None:
            refused.add(agent)
    with state_folder(read_only=True) as folder:
        cache = read_cache(folder, strict=True)
        try:
            backoffs = read_json(folder, "backoff.json")
        except FileNotFoundError:
            backoffs = {}
        if not isinstance(backoffs, dict) or backoffs.keys() - SOURCES.keys():
            raise ValueError("backoff")
        for labels in backoffs.values():
            if not isinstance(labels, dict):
                raise ValueError("backoff")
            for label, entry in labels.items():
                backoff_record(label, entry)
        markers = limit_markers(folder)
    try:
        with dr.data_folder(".") as root:
            changed = datetime.fromtimestamp(os.stat("host.md", dir_fd=root, follow_symlinks=False).st_mtime,
                                             timezone.utc)
    except FileNotFoundError:
        changed = None
    return {"current": current, "configs": configs, "cache": cache, "backoffs": backoffs, "markers": markers,
            "config_changed": changed, "refused": refused}
