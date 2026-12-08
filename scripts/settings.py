"""One reader of machine settings: the canonical host config today, the data root's settings.json once converted.

Design: docs/specs/settings-file.md. This module runs in legacy-only mode (part 5): `load()` never opens the
data root's settings.json, computes the conversion marker but ignores it, and every area is `legacy` or `none`.
Pull request 4 of that spec turns the JSON read path on. Pure apart from bounded reads: no write, no process,
no network. Diagnostics carry area, state and class words only, never a value, path or label.
"""
import datetime
import hashlib
import json
import math
import os
import re
import shlex
import stat
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import run_env

LEGACY_ONLY = True
SCHEMA = 1
MAX_BYTES = 262144
MARKER_HEADING = "## Machine settings"
MARKER_LINE = ("Converted on {date}: machine-read settings live in settings.json beside this file; "
               "this file keeps prose only.")
CLASSES = ("json", "repeat", "size", "unknown-key", "type", "bound", "date", "count", "path", "required", "file")
STATES = ("legacy", "none", "settings", "missing", "invalid", "unsupported")
FAMILIES = ("claude", "codex", "antigravity", "zcode")

# Area: the host.md headings whose presence makes the area `legacy` before conversion.
AREAS = {
    "delegation": ("## Delegation mode", "## Routing", "## Auto gate"),
    "agents": ("## Agents on this machine",),
    "reach": ("## Coordinators and reach",),
    "delegate_environment": ("## Delegate environment",),
    "review_posting": ("## Review posting",),
    "reviews": ("## Reviews",),
    "quota_probe": ("## Quota probe",),
    "heavy_jobs": ("## Heavy jobs",),
    "sandbox": ("## Sandbox",),
    "afk": ("## afk",),
    "agent_snapshot": ("## Agent snapshot",),
    "project_progress": ("## Project progress",),
    "compaction_stop": ("## Compaction stop",),
    "setup_features": ("## Setup features",),
    "instruction_check": ("## Instruction check",),
}

# Test-only injection (docs/specs/settings-file.md part 5): tests set this to True to reach the JSON read path
# while LEGACY_ONLY holds. No product code sets it.
_TEST_JSON_PATH = False


class Refused(ValueError):
    """`check` refused the file; `word` is one class word of part 5, never the rejected text."""

    def __init__(self, word):
        super().__init__(word)
        self.word = word


class Unsupported(ValueError):
    """The file's schema is newer than this version knows (state `unsupported`)."""


# ---------------------------------------------------------------------------------------------------------------
# check: the whole file against the schema of part 4.2

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
CHANGED = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
SEMVER = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]{1,64})?")
LABEL = re.compile(r"[A-Za-z0-9_-]{1,32}")
FLOOR_KEY = re.compile(r"(claude|codex|agy)/([A-Za-z0-9_-]{1,32})")
QUOTA_AGENTS = ("agy", "claude", "codex")
MAX_INSTALLS = 4
HEAVY_BOUNDS = {"load": (1, 256), "memory_gb": (0, 64), "memory_window_seconds": (1, 900),
                "swapout_mb_per_second": (0, 10000), "wait_minutes": (1, 720), "max_minutes": (1, 720)}
AFK_HOSTS = ("Claude Code", "Codex", "Antigravity")
AFK_NOTICES = ("strict-removed", "limits-removed")
SETUP_FEATURES = ("delegation", "roles", "quota", "afk", "metrics", "compaction", "companions", "project", "checks",
                  "auto-merge")


def _no_repeat(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise Refused("repeat")
    return dict(pairs)


def _constant(_):
    raise Refused("json")


def _obj(value, keys):
    if not isinstance(value, dict):
        raise Refused("type")
    if set(value) - set(keys):
        raise Refused("unknown-key")
    return value


def _enum(value, allowed):
    if not isinstance(value, str):
        raise Refused("type")
    if value not in allowed:
        raise Refused("bound")
    return value


def _bool(value):
    if not isinstance(value, bool):
        raise Refused("type")
    return value


def _int(value, low, high=None):
    if not isinstance(value, int) or isinstance(value, bool):
        raise Refused("type")
    if value < low or (high is not None and value > high):
        raise Refused("bound")
    return value


def _number(value, low=None, high=None, positive=False):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise Refused("type")
    if not math.isfinite(value) or (positive and value <= 0) or (low is not None and value < low) \
            or (high is not None and value > high):
        raise Refused("bound")
    return value


def _string(value):
    if not isinstance(value, str):
        raise Refused("type")
    return value


def _list(value):
    if not isinstance(value, list):
        raise Refused("type")
    return value


def _unique(items):
    if len(set(items)) != len(items):
        raise Refused("bound")
    return items


def _date(value, today, not_future=False):
    if not isinstance(value, str):
        raise Refused("type")
    if not DATE.fullmatch(value):
        raise Refused("date")
    try:
        day = datetime.date.fromisoformat(value)
    except ValueError:
        raise Refused("date") from None
    if not_future and day > today:
        raise Refused("date")
    return day


def _absolute(value):
    if not isinstance(value, str):
        raise Refused("type")
    if not os.path.isabs(value):
        raise Refused("path")
    return value


def _check_delegation(area, today):
    _obj(area, ("mode", "routing", "auto_gate"))
    if "mode" in area:
        _enum(area["mode"], ("manual", "suggest", "auto"))
    for key in ("routing", "auto_gate"):
        if key in area:
            _enum(area[key], ("on", "off"))


def _check_agents(area, today):
    _obj(area, ("coordinator", "inventory"))
    if "coordinator" in area and area["coordinator"] is not None:
        _enum(area["coordinator"], FAMILIES)
    for family, row in _obj(area.get("inventory", {}), FAMILIES).items():
        _obj(row, ("present", "version", "allowed_models", "checked"))
        if "present" in row:
            _enum(row["present"], ("yes", "no", "unverified"))
        for key in ("version", "allowed_models", "checked"):
            if key in row:
                _string(row[key])


def _check_reach(area, today):
    for coordinator, row in _obj(area, FAMILIES).items():
        for delegate, cell in _obj(row, FAMILIES).items():
            _string(cell)


def _check_delegate_environment(area, today):
    _obj(area, (*FAMILIES, "codex_home_row"))
    reserved = {*run_env.BASE_NAMES, "CLAUDE_CONFIG_DIR", "CODEX_HOME"}
    for family in FAMILIES:
        if family not in area:
            continue
        names = []
        for entry in _list(area[family]):
            _obj(entry, ("name", "approved"))
            if "name" not in entry or "approved" not in entry:
                raise Refused("required")
            name, approved = _string(entry["name"]), _bool(entry["approved"])
            if not run_env.NAME.fullmatch(name):
                raise Refused("bound")
            try:
                run_env.validate_name(name)
            except ValueError:
                raise Refused("bound") from None
            if name in reserved or (run_env.SENSITIVE.search(name) and not approved):
                raise Refused("bound")
            names.append(name)
        _unique(names)
    if "codex_home_row" in area:
        if _bool(area["codex_home_row"]) and area.get("codex") == []:
            raise Refused("bound")


def _check_review_posting(area, today):
    for family, row in _obj(area, FAMILIES).items():
        _obj(row, ("state", "checked"))
        if "state" not in row or "checked" not in row:
            raise Refused("required")
        _enum(row["state"], ("yes", "no", "unverified"))
        _date(row["checked"], today, not_future=True)


def _check_reviews(area, today):
    _obj(area, ("rework_limit", "fix_now_cap", "same_family_security_fallback", "auto_merge"))
    if "rework_limit" in area:
        _int(area["rework_limit"], 2, 4)
    if "fix_now_cap" in area:
        _int(area["fix_now_cap"], 0)
    for key, allowed in (("same_family_security_fallback", ("yes", "no")), ("auto_merge", ("on", "off"))):
        if key in area:
            entry = _obj(area[key], ("value", "date"))
            if "value" not in entry or "date" not in entry:
                raise Refused("required")
            _enum(entry["value"], allowed)
            _date(entry["date"], today, not_future=True)


def quota_installs(area, inventory=False):
    """{"<agent>/<label>"} of the inventory view, or of the executable view (a matching resolved digest)."""
    agents = area.get("agents", [])
    programs = area.get("programs", {})
    labels = {"claude": [entry["label"] for entry in area.get("claude_configs", [])],
              "codex": [entry["label"] for entry in area.get("codex_homes", [])] or ["default"]}
    found = set()
    for agent in agents:
        if not inventory:
            program = programs.get(agent, {})
            resolved = program.get("resolved")
            if resolved is None or program.get("resolved_digest") != hashlib.sha256(resolved.encode()).hexdigest():
                continue
        found |= {f"{agent}/{label}" for label in labels.get(agent, ["default"])}
    return found


def _check_installs(entries):
    _list(entries)
    if len(entries) > MAX_INSTALLS:
        raise Refused("count")
    for entry in entries:
        _obj(entry, ("label", "folder"))
        if "label" not in entry or "folder" not in entry:
            raise Refused("required")
        if not LABEL.fullmatch(_string(entry["label"])):
            raise Refused("bound")
        _absolute(entry["folder"])
    _unique([entry["label"] for entry in entries])
    _unique([entry["folder"] for entry in entries])


def _check_quota_probe(area, today):
    _obj(area, ("enabled", "date", "changed", "agents", "programs", "claude_configs", "codex_homes", "weekly_floors"))
    if "enabled" in area:
        _bool(area["enabled"])
    if "date" in area:
        _date(area["date"], today)
    if "changed" in area and not CHANGED.fullmatch(_string(area["changed"])):
        raise Refused("date")
    agents = _unique([_enum(agent, QUOTA_AGENTS) for agent in _list(area.get("agents", []))])
    for agent, program in _obj(area.get("programs", {}), QUOTA_AGENTS).items():
        if agent not in agents:
            raise Refused("bound")
        _obj(program, ("executable", "resolved", "resolved_digest", "interpreter"))
        for value in program.values():
            _string(value)
    _check_installs(area.get("claude_configs", []))
    _check_installs(area.get("codex_homes", []))
    if area.get("claude_configs") and "claude" not in agents:
        raise Refused("bound")
    if area.get("codex_homes") and "codex" not in agents:
        raise Refused("bound")
    homes = {entry["label"]: entry["folder"] for entry in area.get("codex_homes", [])}
    if homes and homes.get("default") != str(dr.account_home() / ".codex"):
        raise Refused("path")
    if area.get("enabled"):
        if not agents or ("claude" in agents and not area.get("claude_configs")):
            raise Refused("required")
    executable = quota_installs(area)
    for agent in {key.split("/")[0] for key in executable}:
        program = area["programs"][agent]
        if "executable" not in program:
            raise Refused("required")
        _absolute(program["executable"])
        if "interpreter" in program:
            _absolute(program["interpreter"])
    for key, percent in _dict(area.get("weekly_floors", {})).items():
        if not FLOOR_KEY.fullmatch(key):
            raise Refused("bound")
        _int(percent, 10, 95)
        if key not in executable:
            raise Refused("bound")


def _dict(value):
    if not isinstance(value, dict):
        raise Refused("type")
    return value


def _three_decimals(value):
    return isinstance(value, int) or round(value, 3) == value


def _check_heavy_jobs(area, today):
    _obj(area, ("limits", "gate", "load_guard"))
    if "limits" in area:
        for key, value in _obj(area["limits"], HEAVY_BOUNDS).items():
            _number(value, *HEAVY_BOUNDS[key])
            if not _three_decimals(value):
                raise Refused("bound")
    if "gate" in area:
        gate = _obj(area["gate"], ("enabled", "commands"))
        if "enabled" in gate:
            _bool(gate["enabled"])
        for words in _list(gate.get("commands", [])):
            if not _list(words):
                raise Refused("bound")
            for word in words:
                _string(word)
    if "load_guard" in area:
        guard = _obj(area["load_guard"], ("enabled", "limit", "minutes"))
        if "enabled" in guard:
            _bool(guard["enabled"])
        if guard.get("limit") is not None:
            _number(guard["limit"], positive=True)
        if "minutes" in guard:
            _number(guard["minutes"], positive=True)


def _check_sandbox(area, today):
    _obj(area, ("enabled", "date", "srt", "network", "extra_writable", "extra_read_denied", "antigravity_desktop"))
    if "enabled" in area:
        _bool(area["enabled"])
    if "date" in area:
        _date(area["date"], today)
    if "srt" in area:
        srt = _obj(area["srt"], ("path", "version"))
        if "path" not in srt or "version" not in srt:
            raise Refused("required")
        _absolute(srt["path"])
        if not SEMVER.fullmatch(_string(srt["version"])):
            raise Refused("bound")
    elif area.get("enabled"):
        raise Refused("required")
    for host in _list(area.get("network", [])):
        if not HOST.fullmatch(_string(host)):
            raise Refused("bound")
    for key in ("extra_writable", "extra_read_denied"):
        for folder in _list(area.get(key, [])):
            _absolute(folder)
    if "antigravity_desktop" in area:
        paths = _list(area["antigravity_desktop"])
        if len(paths) != 2:
            raise Refused("count")
        for path in paths:
            _absolute(path)


def _check_afk(area, today):
    _obj(area, ("hosts", "lease_hours", "quota_floor_percent", "third_party_instructions", "default_branch",
                "excerpts_leave_the_machine", "notices"))
    if "hosts" in area:
        _unique([_enum(host, AFK_HOSTS) for host in _list(area["hosts"])])
    if "lease_hours" in area:
        _int(area["lease_hours"], 1, 24)
    if "quota_floor_percent" in area:
        _int(area["quota_floor_percent"], 0, 100)
    for key in ("third_party_instructions", "default_branch"):
        if key in area:
            _enum(area[key], ("guard", "open"))
    if "excerpts_leave_the_machine" in area:
        _enum(area["excerpts_leave_the_machine"], ("yes", "no"))
    if "notices" in area:
        _unique([_enum(word, AFK_NOTICES) for word in _list(area["notices"])])


def _check_enabled(area, today):
    _obj(area, ("enabled",))
    if "enabled" in area:
        _bool(area["enabled"])


def _check_compaction_stop(area, today):
    _obj(area, ("enabled", "limit_bytes"))
    if "enabled" in area:
        _bool(area["enabled"])
    if "limit_bytes" in area:
        _int(area["limit_bytes"], 50000, 20000000)
    elif area.get("enabled"):
        raise Refused("required")


def _check_setup_features(area, today):
    _obj(area, ("declined",))
    if "declined" in area:
        _unique([_enum(word, SETUP_FEATURES) for word in _list(area["declined"])])


def _check_instruction_check(area, today):
    _obj(area, ("enabled", "date"))
    if "enabled" in area:
        _bool(area["enabled"])
    if "date" in area:
        _date(area["date"], today)


CHECKS = {
    "delegation": _check_delegation, "agents": _check_agents, "reach": _check_reach,
    "delegate_environment": _check_delegate_environment, "review_posting": _check_review_posting,
    "reviews": _check_reviews, "quota_probe": _check_quota_probe, "heavy_jobs": _check_heavy_jobs,
    "sandbox": _check_sandbox, "afk": _check_afk, "agent_snapshot": _check_enabled,
    "project_progress": _check_enabled, "compaction_stop": _check_compaction_stop,
    "setup_features": _check_setup_features, "instruction_check": _check_instruction_check,
}


def check(raw, info=None, today=None):
    """The parsed file, or `Refused(<class>)`, or `Unsupported` for a larger schema. `info` is the fstat of the
    descriptor the bytes were read from; None skips the file rule (a writer checking bytes it built)."""
    today = today or datetime.date.today()
    if info is not None:
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise Refused("file")
    if len(raw) > MAX_BYTES or (info is not None and info.st_size > MAX_BYTES):
        raise Refused("size")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_repeat, parse_constant=_constant)
    except Refused:
        raise
    except (UnicodeError, ValueError, RecursionError):
        raise Refused("json") from None
    if not isinstance(data, dict):
        raise Refused("type")
    if "schema" not in data:
        raise Refused("required")
    _int(data["schema"], 1)
    if data["schema"] > SCHEMA:
        raise Unsupported("schema")
    _obj(data, ("schema", "converted", *AREAS))
    if "converted" not in data:
        raise Refused("required")
    _date(data["converted"], today)
    for area, checker in CHECKS.items():
        if area in data:
            checker(data[area], today)
    return data


# ---------------------------------------------------------------------------------------------------------------
# load: one snapshot per call

class Snapshot:
    """host.md text (or the read error), whether the install counts as converted, the settings data and states."""

    def __init__(self):
        self.text = None          # canonical host.md text, or None
        self.error = None         # the exception reading it raised, or None
        self.consent = False      # dr.consent_root() resolved
        self.override_text = ""   # ORCHESTRATION_HOST_CONFIG text (mode.py rules), "" when unset or unreadable
        self.override_separate = False
        self.converted = False    # computed by part 4.3; ignored in legacy-only mode
        self.coinciding = False   # E6: the data root is a repository's .finolabs/vibecode
        self.source = None        # None (legacy), "settings", "missing", "invalid", "unsupported"
        self.word = None          # class word when invalid
        self.data = None          # parsed settings file when source == "settings"

    def state(self, area):
        if self.source is None:
            return "legacy" if self.has_section(area) else "none"
        if self.source == "settings" and area not in self.data:
            return "missing"
        return self.source

    def has_section(self, area):
        lines = {line.rstrip() for line in (self.text or "").splitlines()}
        return any(heading in lines for heading in AREAS[area])

    def host(self):
        return self.text or ""


def _override_text():
    """mode.py `host_text` at the baseline: a bounded regular Markdown file, no symlink in any component."""
    explicit = os.environ.get("ORCHESTRATION_HOST_CONFIG")
    if not explicit:
        return "", False
    path = Path(os.path.abspath(os.path.expanduser(explicit)))
    separate = path != dr.data_root()[0] / "host.md"
    if path.suffix.lower() != ".md" or any(
        p.lower().startswith((".env", "credentials", "secrets")) or
        p.lower() in {".aws", ".ssh", ".gnupg"} for p in path.parts
    ):
        return "", separate
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, part in enumerate(path.parts[1:]):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if index < len(path.parts) - 2:
                flags |= os.O_DIRECTORY
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return "", separate
        data = os.read(fd, MAX_BYTES + 1)
        return (data.decode("utf-8") if len(data) <= MAX_BYTES else ""), separate
    finally:
        os.close(fd)


def coinciding(root):
    """E6: the data root is `.finolabs/vibecode` under the main checkout of a work tree holding it. Any doubt about
    the repository counts as coinciding, so the file is ignored and the state rests on the marker."""
    import git_metadata
    try:
        _, _, common = git_metadata.checkout_dirs(root)
    except git_metadata.NoCheckout:
        return False
    except Exception:
        return True
    return Path(os.path.abspath(root)) == Path(os.path.abspath(common)).parent / ".finolabs" / "vibecode"


def has_marker(text):
    """Part 4.3: a line exactly `## Machine settings`, fenced or not."""
    return any(line == MARKER_HEADING for line in (text or "").splitlines())


def load(today=None):
    snap = Snapshot()
    try:
        snap.consent = dr.consent_root() is not None
    except (OSError, ValueError):
        snap.consent = False
    try:
        snap.text = dr.read_data("host.md", MAX_BYTES).decode("utf-8")
    except (OSError, ValueError, UnicodeError) as error:
        snap.error = error
    try:
        snap.override_text, snap.override_separate = _override_text()
    except (OSError, UnicodeError, ValueError):
        snap.override_text = ""
    try:
        root = dr.data_root()[0]
        snap.coinciding = coinciding(root)
        present = False
        if not snap.coinciding:
            try:
                os.lstat(root / "settings.json")  # existence only; never opened here
                present = True
            except FileNotFoundError:
                pass
        snap.converted = present or has_marker(snap.text)
    except (OSError, ValueError):
        snap.converted = True  # any doubt counts as converted (part 4.3)
    if LEGACY_ONLY and not _TEST_JSON_PATH:
        return snap  # legacy-only mode: the marker is computed and ignored, the file never opened
    if not snap.converted:
        return snap
    if snap.coinciding:
        snap.source = "missing"
        return snap
    try:
        raw, info = dr.read_settings_file(MAX_BYTES)
    except FileNotFoundError:
        snap.source = "missing"
        return snap
    except (OSError, ValueError):
        snap.source, snap.word = "invalid", "file"
        return snap
    try:
        snap.data = check(raw, info, today)
        snap.source = "settings"
    except Unsupported:
        snap.source = "unsupported"
    except Refused as refused:
        snap.source, snap.word = "invalid", refused.word
    return snap


def state(area, snap=None):
    return (snap or load()).state(area)


def show(snap=None):
    """One line per area: its source state, and the class word when invalid. No value, path or label."""
    snap = snap or load()
    lines = []
    for area in AREAS:
        current = snap.state(area)
        line = f"{area} source={current}"
        if current == "invalid":
            line += f" class={snap.word}"
        lines.append(line)
    if snap.source == "invalid":
        lines.append(f"settings invalid: {snap.word}")
    elif snap.source == "unsupported":
        lines.append("settings written by a newer version; update the plugin")
    elif snap.source in ("settings", "missing"):
        lines += [f"settings missing: {area}" for area in AREAS if snap.state(area) == "missing"]
    return lines


def _area(snap, area):
    """(state, the area's value when state is `settings`)."""
    current = snap.state(area)
    return current, (snap.data.get(area) if current == "settings" else None)


# ---------------------------------------------------------------------------------------------------------------
# Legacy readers: today's grammar, moved without change (part 6.2), quirks included.

DELEGATION_DEFAULTS = {"delegation_mode": "suggest", "routing": "on", "auto_gate": "off"}
DELEGATION_SETTINGS = {"delegation_mode": ("Delegation mode", "FNL_DELEGATION_MODE", {"manual", "suggest", "auto"}),
                       "routing": ("Routing", "FNL_ROUTING", {"on", "off"}),
                       "auto_gate": ("Auto gate", "FNL_AUTO_GATE", {"on", "off"})}


def _delegation_raw(selected, heading):
    """mode.py `effective`: fenced examples removed, then exactly one second-level section."""
    selected = re.sub(r"^```.*?^```[^\n]*$", "", selected, flags=re.M | re.S)
    parts = re.split(r"^## (.+?)\s*$", selected, flags=re.M)
    sections = [parts[i + 1].strip() for i in range(1, len(parts), 2) if parts[i] == heading]
    return sections[0] if len(sections) == 1 else ""


def _legacy_review_section(text, heading, maximum=10):
    """review_config.py `section`."""
    visible, fence = [], None
    for line in text.splitlines():
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
            continue
        if match:
            fence = match[1]
        else:
            visible.append(line)
    if fence:
        return None
    text = "\n".join(visible)
    parts = re.split(r"^## ([^\r\n]+?)[ \t]*\r?$", text, flags=re.M)
    found = [parts[i + 1] for i in range(1, len(parts), 2) if parts[i] == heading]
    if len(found) != 1:
        return None
    lines = found[0].strip().splitlines()
    return lines if len(lines) <= maximum else None


REVIEW_LIMITS = {"Rework limit": (2, 2, 4), "Fix-now cap": (5, 0, None)}


def _legacy_review_settings(text):
    """review_limits.py `review_settings`."""
    values = {name: default for name, (default, _, _) in REVIEW_LIMITS.items()}
    lines, sections, active, fence = {}, [], None, None
    for number, line in enumerate(text.splitlines(), 1):
        mark = re.match(r"^\s*(`{3,}|~{3,})", line)
        if mark:
            if fence is None:
                fence = mark[1]
            elif mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and line.strip() == mark[1]:
                fence = None
            continue
        if fence is not None:
            continue
        if re.match(r"^#{1,2} ", line):
            active = [] if line.strip() == "## Reviews" else None
            if active is not None:
                sections.append(active)
        elif active is not None:
            active.append((number, line))
    if len(sections) != 1:
        return values, lines
    for name, (_, minimum, maximum) in REVIEW_LIMITS.items():
        key = f"- {name}:"
        entries = [(number, line) for number, line in sections[0] if line.startswith(key)]
        if len(entries) != 1:
            continue
        number, line = entries[0]
        match = re.fullmatch(re.escape(key) + r" ([0-9]+)\s*", line)
        if not match:
            continue
        try:
            limit = int(match[1])
        except ValueError:  # more digits than int() converts
            continue
        if limit >= minimum and (maximum is None or limit <= maximum):
            values[name], lines[name] = limit, number
    return values, lines


SECURITY_FALLBACK = re.compile(r"- Same-family security fallback: (yes|no) \((\d{4}-\d{2}-\d{2})\)")
AUTO_MERGE = re.compile(r"- Auto-merge: (on|off) \((\d{4}-\d{2}-\d{2})\)")


def _legacy_dated_switch(text, prefix, pattern, word, today):
    """review_config.py `security_fallback` and `auto_merge`."""
    lines = _legacy_review_section(text, "Reviews", 30)
    if lines is None:
        return False
    found = [line for line in lines if line.startswith(prefix)]
    if len(found) != 1:
        return False
    match = pattern.fullmatch(found[0].rstrip())
    if not match:
        return False
    try:
        date = datetime.date.fromisoformat(match[2])
    except ValueError:
        return False
    return match[1] == word and date <= today


def _legacy_read_posting(text, today):
    """review_config.py `read_posting`."""
    lines = _legacy_review_section(text, "Review posting")
    result = {}
    if lines is None:
        return result
    for line in lines:
        match = re.fullmatch(r"- (claude|codex|antigravity|zcode): (yes|no|unverified) \(checked (\d{4}-\d{2}-\d{2})\)", line)
        if not match or match[1] in result:
            return {}
        family, value, checked = match.groups()
        try:
            date = datetime.date.fromisoformat(checked)
        except ValueError:
            return {}
        if date > today:
            return {}
        result[family] = value
    return result


AGENT_NAMES = {"Claude Code": "claude", "Codex": "codex", "Antigravity": "antigravity", "ZCode": "zcode"}


def _legacy_machine_families(text):
    """review_config.py `machine_families`."""
    lines = _legacy_review_section(text, "Agents on this machine", 30)
    if lines is None:
        return set(), set()
    seen, present = set(), set()
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] not in AGENT_NAMES:
            continue
        family = AGENT_NAMES[cells[0]]
        if family in seen or len(cells) != 5 or cells[1] not in {"yes", "no", "unverified"}:
            return set(), set()
        seen.add(family)
        if cells[1] == "yes":
            present.add(family)
    return seen, present


def _legacy_coordinator(text):
    """run_choice.py `coordinator`."""
    lines = _legacy_review_section(text, "Agents on this machine", 30) or []
    for line in lines:
        match = re.fullmatch(r"Coordinator: (.+?)\s*", line)
        if match:
            name = match[1]
            return AGENT_NAMES.get(name, name if name in FAMILIES else None)
    return None


def _legacy_unreachable(text, own=None):
    """run_choice.py `unreachable`."""
    own = own or _legacy_coordinator(text)
    lines = _legacy_review_section(text, "Coordinators and reach", 30)
    if own is None or lines is None:
        return own, set()
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in lines if line.strip().startswith("|")]
    if not rows or rows[0][:1] != ["Coordinator"]:
        return own, set()
    columns = [AGENT_NAMES.get(c) for c in rows[0]]
    blocked = set()
    for cells in rows[1:]:
        if AGENT_NAMES.get(cells[0]) != own or len(cells) != len(columns):
            continue
        for name, cell in zip(columns[1:], cells[1:]):
            if name and re.match(r"no\b", cell.lower()):
                blocked.add(name)
    return own, blocked


HEAVY_DEFAULTS = {"load": 25.0, "memory_gb": 4.0, "wait_minutes": 40.0, "max_minutes": 90.0,
                  "memory_window_seconds": 60.0, "swapout_mb_per_second": 5.0}
HEAVY_KEYS = {"Load limit": "load", "Memory minimum GB": "memory_gb", "Wait cap minutes": "wait_minutes",
              "Max job minutes": "max_minutes", "Memory window seconds": "memory_window_seconds",
              "Swap-out limit MB per second": "swapout_mb_per_second"}
KEY_LINE = re.compile(r"(?:- )?(%s): (\d{1,6}(?:\.\d{1,3})?)" % "|".join(re.escape(key) for key in HEAVY_KEYS))


def _legacy_heavy_limits(text):
    """host_limits.py `heavy_limits` (quirk kept: it reads a section inside a code fence)."""
    values, lines = dict(HEAVY_DEFAULTS), {}
    in_section = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("## "):
            in_section = line.strip() == "## Heavy jobs"
            continue
        if not in_section:
            continue
        match = KEY_LINE.fullmatch(line.strip())
        if match:
            key, value = HEAVY_KEYS[match[1]], float(match[2])
            low, high = HEAVY_BOUNDS[key]
            if low <= value <= high:
                values[key], lines[key] = value, number
    return values, lines


def _legacy_gate_on(text):
    """heavy_gate_hook.py `gate_on` (quirks kept: reads inside a fence; a later gate line wins)."""
    on, patterns, in_section = False, [], False
    for line in text.splitlines():
        if line.startswith("## "):
            in_section = line.strip() == "## Heavy jobs"
            continue
        if not in_section:
            continue
        entry = line.strip()
        entry = entry[2:] if entry.startswith("- ") else entry
        if entry.startswith("Heavy-job gate:"):
            on = entry[len("Heavy-job gate:"):].strip() == "on"
        elif entry.startswith("Heavy command:"):
            try:
                words = shlex.split(entry[len("Heavy command:"):])
            except ValueError:
                words = []
            if not words:
                return False, []
            patterns.append(words)
    return on, patterns


LOAD_GUARD_KEYS = ("Load guard", "Load guard limit", "Load guard minutes")


def _legacy_heavy_jobs_section(text, section="## Heavy jobs"):
    """load_guard_config.py `heavy_jobs`."""
    heading, active, entries, fence, comment = None, False, {}, None, False
    for index, line in enumerate(text.splitlines()):
        marker = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if not comment and marker:
            fence = marker[1]
            continue
        if comment or "<!--" in line:
            comment = line.rfind("<!--") > line.rfind("-->") if "<!--" in line else "-->" not in line
            continue
        if re.match(r"^#{1,2}[ \t]", line):
            active = line.rstrip() == section
            if active:
                if heading is not None:
                    raise ValueError("duplicate section")
                heading = index
        elif active:
            entries[index] = line.rstrip()
    if fence is not None or comment:
        raise ValueError("unclosed host config example")
    return heading, entries


def _legacy_load_guard(text):
    """load_guard_config.py `reading` without its environment switch."""
    try:
        _, entries = _legacy_heavy_jobs_section(text)
        settings, where = {}, {}
        for index, line in entries.items():
            key, _, value = line.removeprefix("- ").partition(":")
            if not line.startswith("- ") or key not in LOAD_GUARD_KEYS:
                continue
            if key in settings:
                raise ValueError("duplicate load guard setting")
            settings[key], where[key] = value.strip(), index + 1
        if "- Load guard: on" not in entries.values() or settings.get("Load guard") != "on":
            return None, where.get("Load guard") if settings.get("Load guard") == "off" else None
        limit = float(settings["Load guard limit"]) if "Load guard limit" in settings else None
        seconds = 60 * float(settings.get("Load guard minutes", 3))
        if any(not math.isfinite(value) or value <= 0 for value in (limit, seconds) if value is not None):
            return None, None
        return (limit, seconds), where["Load guard"]
    except ValueError:
        return None, None


def _legacy_snapshot_dashboard(text):
    """agent_processes.py `section` (a fence closes on a marker run even with text after it)."""
    lines, fence = [], None
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None:
            lines.append(line)
    parts = re.split(r"^#{1,2} (.+?)\s*$", "\n".join(lines), flags=re.M)
    found = [parts[i + 1].strip() for i in range(1, len(parts), 2) if parts[i] == "Agent snapshot"]
    return (found[0] if len(found) == 1 else "") == "- Snapshot: on"


def _legacy_snapshot_pause(text):
    """pause.py `host_section_on` (a fence closes only on a bare marker run)."""
    lines, fence = [], None
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            if fence is None:
                fence = match[1]
            elif match[1][0] == fence[0] and len(match[1]) >= len(fence) and line.strip() == match[1]:
                fence = None
        elif fence is None:
            lines.append(line)
    parts = re.split(r"^#{1,2} (.+?)\s*$", "\n".join(lines), flags=re.M)
    found = [parts[i + 1].strip() for i in range(1, len(parts), 2) if parts[i] == "Agent snapshot"]
    return len(found) == 1 and found[0] == "- Snapshot: on"


def _legacy_progress_section(text, title="Project progress"):
    """project_progress.py `host_section`."""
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
            headings.append((offset, offset + len(line), line.strip()))
        offset += len(line)
    indexes = [i for i, (_, _, heading) in enumerate(headings) if heading == "## " + title]
    if fence is not None or len(indexes) > 1:
        raise ValueError("ambiguous host")
    if not indexes:
        return len(text), len(text), len(text)
    index = indexes[0]
    start, body, _ = headings[index]
    end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
    return start, body, end


def _legacy_progress(text):
    """project_progress.py `config` after its environment switch; ValueError on an ambiguous or malformed host."""
    _, body, end = _legacy_progress_section(text)
    values = {}
    for line in text[body:end].splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"(?:- )?(Project progress|Task file|Ledger project): (.+)", line)
        if not match or match[1] in values:
            return None
        values[match[1]] = match[2]
    if values.get("Project progress", "on") != "on":
        return None
    return {key: value for key, value in values.items() if key == "Project progress"}


def _legacy_compaction_stop(text):
    """compact_stop_hook.py `limit_bytes`."""
    active, seen, fence, lines = False, False, None, []
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        if re.match(r"^#{1,2} ", line):
            active = line.strip() == "## Compaction stop"
            if active:
                if seen:
                    return None
                seen = True
        elif active and line.strip():
            lines.append(line.strip().removeprefix("- "))
    enabled = [line for line in lines if line.startswith("Enabled:")]
    limits = [line for line in lines if line.startswith("Limit bytes:")]
    if enabled != ["Enabled: yes"] or len(limits) != 1:
        return None
    match = re.fullmatch(r"Limit bytes: ([0-9]+)", limits[0])
    if match and 50000 <= int(match[1]) <= 20000000:
        return int(match[1])
    return None


FEATURE_ALIASES = {"review-tools": "companions", "autopilot": "afk"}
FEATURE_LINE = re.compile(r"- (" + "|".join((*SETUP_FEATURES, *FEATURE_ALIASES)) + r"): declined")


def _legacy_setup_features(text):
    """setup_features.py `split` and `parse`."""
    headings, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and line.strip() == token:
                fence = None
        elif fence is None and re.match(r"^#{1,2} ", line):
            headings.append((offset, line.strip()))
        offset += len(line)
    indexes = [i for i, (_, heading) in enumerate(headings) if heading == "## Setup features"]
    if len(indexes) != 1 or fence is not None:
        return None
    index = indexes[0]
    end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
    body = text[headings[index][0]:end].splitlines()[1:]
    lines = [line.rstrip() for line in body if line.strip()]
    if len(lines) > 10:
        return None
    found = []
    for line in lines:
        match = FEATURE_LINE.fullmatch(line)
        if not match:
            return None
        name = FEATURE_ALIASES.get(match[1], match[1])
        if name in found:
            return None
        found.append(name)
    return found


def _legacy_unfenced(text):
    """checkup.py `unfenced`."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if match:
            mark = match[1]
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not line.strip()[len(mark):].strip():
                fence = None
            continue
        if fence is None:
            yield number, line


def _legacy_instruction_check(text):
    """checkup.py `instruction_consent`."""
    sections, active = [], None
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)
    for _, line in _legacy_unfenced(text):
        if re.match(r"^#{1,2} ", line):
            active = [] if line.strip() == "## Instruction check" else None
            if active is not None:
                sections.append(active)
        elif active is not None:
            active.append(line)
    if len(sections) != 1:
        return False
    values = [line.strip() for line in sections[0] if re.match(r"^- Instruction check:", line)]
    return len(values) == 1 and bool(re.fullmatch(r"- Instruction check: on(?:[ .].*)?", values[0]))


# ---------------------------------------------------------------------------------------------------------------
# Typed getters. Each takes an optional snapshot so a caller can decide several keys from one load (part 13 item 6).
# In state `legacy` or `none` each answers exactly as today's reader; in `missing`, `invalid` and `unsupported`
# every opt-in and consent key is off and limits and modes take their defaults (part 5).

def _snap(snap):
    return snap if snap is not None else load()


def delegation_canonical(snap=None):
    """The canonical (pre-override) Delegation mode, Routing and Auto gate: no file override, no environment."""
    snap = _snap(snap)
    current, area = _area(snap, "delegation")
    if current == "settings":
        return {"delegation_mode": area.get("mode", "suggest"), "routing": area.get("routing", "on"),
                "auto_gate": area.get("auto_gate", "off")}
    if current in ("missing", "invalid", "unsupported"):
        return dict(DELEGATION_DEFAULTS)
    text = snap.host() if snap.consent else ""
    values = dict(DELEGATION_DEFAULTS)
    for key, (heading, _, allowed) in DELEGATION_SETTINGS.items():
        raw = _delegation_raw(text, heading)
        if raw in allowed:
            values[key] = raw
    return values


def delegation(snap=None, details=False, keys=None, gate_opt_in=False):
    """mode.py `effective`: the effective values (with the separate-file override for the mode and the
    environment), from one snapshot, so the auto gate decides opt-in and mode together."""
    snap = _snap(snap)
    current, area = _area(snap, "delegation")
    canonical = snap.host() if snap.consent else ""
    if current == "settings" or current in ("missing", "invalid", "unsupported"):
        stored = delegation_canonical(snap)
    else:
        stored = None
    values = {key: DELEGATION_DEFAULTS[key] for key in (DELEGATION_DEFAULTS if keys is None else keys)}
    sources, overridden = {}, {}
    for key in values:
        heading, variable, allowed = DELEGATION_SETTINGS[key]
        if stored is not None and not (key == "delegation_mode" and snap.override_separate and not gate_opt_in):
            file_raw = stored[key] if current == "settings" and key_in_area(area, key) else ""
        else:
            selected = canonical if (gate_opt_in or key in {"auto_gate", "routing"}) else \
                (snap.override_text if os.environ.get("ORCHESTRATION_HOST_CONFIG") else snap.host())
            file_raw = _delegation_raw(selected, heading)
        override = variable in os.environ
        env_value = os.environ.get(variable, "")
        if key == "auto_gate":
            override = env_value.lower() in {"off", "0", "false", "no"}
            env_value = "off"
        overridden[key] = override
        raw = env_value if override else file_raw
        if raw in allowed:
            values[key] = raw
        sources[key] = (variable + (" (invalid; default used)" if raw not in allowed else "")
                        if override else "host config" if raw in allowed else "default")
    return {key: {"value": value, "source": sources[key], "file_overridden": overridden[key]}
            for key, value in values.items()} if details else values


def key_in_area(area, key):
    return {"delegation_mode": "mode"}.get(key, key) in (area or {})


def review_settings(snap=None):
    """review_limits.py `review_settings` over the host text: (values, line numbers)."""
    snap = _snap(snap)
    current, area = _area(snap, "reviews")
    if current == "settings":
        values = {"Rework limit": area.get("rework_limit", 2), "Fix-now cap": area.get("fix_now_cap", 5)}
        return values, {}
    if current in ("missing", "invalid", "unsupported"):
        return {"Rework limit": 2, "Fix-now cap": 5}, {}
    return _legacy_review_settings(snap.host())


def rework_limit(snap=None):
    return review_settings(snap)[0]["Rework limit"]


def fix_now_cap(snap=None):
    return review_settings(snap)[0]["Fix-now cap"]


def routing_review_settings(snap=None):
    """review_limits.py `routing_host_text` semantics: a read error other than a missing file is raised."""
    snap = _snap(snap)
    if snap.source is None and snap.error is not None and not isinstance(snap.error, FileNotFoundError):
        raise snap.error
    return review_settings(snap)


def _dated(snap, key, prefix, pattern, word, today):
    current, area = _area(snap, "reviews")
    if current == "settings":
        entry = area.get(key)
        return bool(entry) and entry["value"] == word and \
            datetime.date.fromisoformat(entry["date"]) <= today
    if current in ("missing", "invalid", "unsupported"):
        return False
    return _legacy_dated_switch(snap.host(), prefix, pattern, word, today)


def security_fallback(snap=None, today=None):
    """review_config.py `security_fallback`."""
    return _dated(_snap(snap), "same_family_security_fallback", "- Same-family security fallback:",
                  SECURITY_FALLBACK, "yes", today or datetime.date.today())


def auto_merge(snap=None, today=None):
    """review_config.py `auto_merge` (user scope)."""
    return _dated(_snap(snap), "auto_merge", "- Auto-merge:", AUTO_MERGE, "on", today or datetime.date.today())


def review_posting(snap=None, today=None):
    """review_config.py `read_posting`."""
    snap, today = _snap(snap), today or datetime.date.today()
    current, area = _area(snap, "review_posting")
    if current == "settings":
        return {family: row["state"] for family, row in area.items()}
    if current in ("missing", "invalid", "unsupported"):
        return {}
    return _legacy_read_posting(snap.host(), today)


def agents(snap=None):
    """review_config.py `machine_families`: (families recorded, families present)."""
    snap = _snap(snap)
    current, area = _area(snap, "agents")
    if current == "settings":
        rows = area.get("inventory", {})
        return set(rows), {family for family, row in rows.items() if row.get("present") == "yes"}
    if current in ("missing", "invalid", "unsupported"):
        return set(), set()
    return _legacy_machine_families(snap.host())


def coordinator(snap=None):
    """run_choice.py `coordinator`."""
    snap = _snap(snap)
    current, area = _area(snap, "agents")
    if current == "settings":
        return area.get("coordinator")
    if current in ("missing", "invalid", "unsupported"):
        return None
    return _legacy_coordinator(snap.host())


def reach(snap=None, own=None):
    """run_choice.py `unreachable`: (coordinator, families its row marks `no`)."""
    snap = _snap(snap)
    current, area = _area(snap, "reach")
    if current == "legacy" or current == "none":
        if snap.source is None:
            return _legacy_unreachable(snap.host(), own)
    own = own or coordinator(snap)
    if current != "settings" or own is None:
        return own, set()
    row = area.get(own, {})
    return own, {name for name, cell in row.items() if re.match(r"no\b", cell.lower())}


def heavy_limits(snap=None):
    """host_limits.py `heavy_limits` over the host text: (values, line numbers)."""
    snap = _snap(snap)
    current, area = _area(snap, "heavy_jobs")
    if current == "settings":
        values = dict(HEAVY_DEFAULTS)
        values.update({key: float(value) for key, value in area.get("limits", {}).items()})
        return values, {}
    if current in ("missing", "invalid", "unsupported"):
        return dict(HEAVY_DEFAULTS), {}
    return _legacy_heavy_limits(snap.host())


def heavy_gate(snap=None):
    """heavy_gate_hook.py `gate_on`: (on, patterns); raises the host read error as it does."""
    snap = _snap(snap)
    current, area = _area(snap, "heavy_jobs")
    if current == "settings":
        gate = area.get("gate", {})
        return bool(gate.get("enabled", False)), [list(words) for words in gate.get("commands", [])]
    if current in ("missing", "invalid", "unsupported"):
        return False, []
    if snap.error is not None:
        raise snap.error
    return _legacy_gate_on(snap.host())


def load_guard_reading(snap=None):
    """load_guard_config.py `reading`: ((limit, seconds) or None, line of the deciding entry)."""
    if os.environ.get("FNL_LOAD_GUARD", "").lower() == "off":
        return None, None
    snap = _snap(snap)
    current, area = _area(snap, "heavy_jobs")
    if current == "settings":
        guard = area.get("load_guard", {})
        if not guard.get("enabled"):
            return None, None
        return (guard.get("limit"), 60 * float(guard.get("minutes", 3))), None
    if current in ("missing", "invalid", "unsupported"):
        return None, None
    return _legacy_load_guard(snap.host())


def load_guard(snap=None):
    """load_guard_config.py `configuration`."""
    if os.environ.get("FNL_LOAD_GUARD", "").lower() == "off":
        return None
    snap = _snap(snap)
    if snap.source is None and snap.error is not None:
        return None
    return load_guard_reading(snap)[0]


def agent_snapshot(view, snap=None):
    """`dashboard`: agent_processes.py `enabled`; `pause`: pause.py `host_section_on`."""
    if view not in ("dashboard", "pause"):
        raise ValueError("view")
    if view == "dashboard" and os.environ.get("FNL_AGENT_SNAPSHOT", "").lower() == "off":
        return False
    snap = _snap(snap)
    current, area = _area(snap, "agent_snapshot")
    if current == "settings":
        return bool(area.get("enabled", False))
    if current in ("missing", "invalid", "unsupported") or snap.error is not None:
        return False
    return (_legacy_snapshot_dashboard if view == "dashboard" else _legacy_snapshot_pause)(snap.host())


def project_progress(snap=None):
    """project_progress.py `config`: {"Project progress": "on"} or {} when on, None when off."""
    if os.environ.get("FNL_PROGRESS", "").lower() == "off":
        return None
    snap = _snap(snap)
    current, area = _area(snap, "project_progress")
    if current == "settings":
        return {} if area.get("enabled", True) else None
    if current in ("missing", "invalid", "unsupported") or snap.error is not None:
        return None
    try:
        return _legacy_progress(snap.host())
    except ValueError:
        return None


def compaction_stop(snap=None):
    """compact_stop_hook.py `limit_bytes` over the host text; None on a read error."""
    snap = _snap(snap)
    current, area = _area(snap, "compaction_stop")
    if current == "settings":
        return area.get("limit_bytes") if area.get("enabled") else None
    if current in ("missing", "invalid", "unsupported") or snap.error is not None:
        return None
    return _legacy_compaction_stop(snap.host())


def setup_features(snap=None):
    """setup_features.py `declined`."""
    snap = _snap(snap)
    current, area = _area(snap, "setup_features")
    if current == "settings":
        return list(area.get("declined", []))
    if current in ("missing", "invalid", "unsupported"):
        return []
    if snap.error is not None and not isinstance(snap.error, FileNotFoundError):
        return []
    return _legacy_setup_features(snap.host()) or []


def instruction_check(snap=None):
    """checkup.py `instruction_consent` over the host text."""
    snap = _snap(snap)
    current, area = _area(snap, "instruction_check")
    if current == "settings":
        return bool(area.get("enabled", False))
    if current in ("missing", "invalid", "unsupported"):
        return False
    return _legacy_instruction_check(snap.host())


def provenance(area, key, snap=None):
    """Doctor's `effective_limits` companion: `host config line N`, `built-in default` or `machine settings`."""
    snap = _snap(snap)
    current = snap.state(area)
    if current == "settings":
        stored = snap.data[area]
        path = {"Rework limit": ("rework_limit",), "Fix-now cap": ("fix_now_cap",),
                "Load guard": ("load_guard", "enabled")}.get(key, ("limits", key))
        for part in path:
            stored = stored.get(part, {}) if isinstance(stored, dict) else {}
        return "machine settings" if stored != {} else "built-in default"
    if current not in ("legacy", "none"):
        return "built-in default"
    if area == "reviews":
        line = review_settings(snap)[1].get(key)
    elif area == "heavy_jobs" and key == "Load guard":
        line = load_guard_reading(snap)[1]
    elif area == "heavy_jobs":
        line = heavy_limits(snap)[1].get(key)
    else:
        raise ValueError("area")
    return f"host config line {line}" if line else "built-in default"
