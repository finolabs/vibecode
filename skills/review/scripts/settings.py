"""One reader of machine settings: the canonical host config today, the data root's settings.json once converted.

Design: docs/specs/settings-file.md. The presence of the machine file or its marker selects the JSON path.
Unconverted installations keep the legacy reader. Reads are bounded and diagnostics use only area, state and class.
"""
import datetime
import json
import math
import os
import re
import shlex
import stat
import sys
from functools import partial
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import run_env

LEGACY_ONLY = False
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
    "release_flow": (),
    "output_cut": (),
    "checks": (),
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
MCP_SERVER = re.compile(r"[A-Za-z0-9_-]{1,64}")
FLOOR_KEY = re.compile(r"(claude|codex|agy)/([A-Za-z0-9_-]{1,32})")
QUOTA_AGENTS = ("agy", "claude", "codex")
MAX_INSTALLS = 4
HEAVY_BOUNDS = {"load": (1, 256), "memory_gb": (0, 64), "memory_window_seconds": (1, 900),
                "swapout_mb_per_second": (0, 10000), "wait_minutes": (1, 720), "max_minutes": (1, 720),
                "unit_test_memory_gb": (0.125, 4), "unit_test_ceiling_gb": (0.125, 4), "light_slots": (1, 6),
                # `Light load` takes any positive number (docs/specs/heavy-jobs.md); checked apart.
                "light_load": (None, None)}
AFK_HOSTS = ("Claude Code", "Codex", "Antigravity")
AFK_NOTICES = ("strict-removed", "limits-removed")
SETUP_FEATURES = ("delegation", "roles", "quota", "afk", "metrics", "compaction", "companions", "project", "verify",
                  "auto-merge", "release")


def _no_repeat(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise Refused("repeat")
    return dict(pairs)


def _constant(_):
    raise Refused("json")


def _obj(value, keys, *, ignore_unknown=False):
    if not isinstance(value, dict):
        raise Refused("type")
    unknown = set(value) - set(keys)
    if unknown and not ignore_unknown:
        raise Refused("unknown-key")
    for key in unknown:
        del value[key]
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
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or (positive and value <= 0) or (low is not None and value < low) \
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


def _check_delegation(area, today, obj=_obj):
    obj(area, ("mode", "routing", "auto_gate"))
    if "mode" in area:
        _enum(area["mode"], ("manual", "suggest", "auto"))
    for key in ("routing", "auto_gate"):
        if key in area:
            _enum(area[key], ("on", "off"))


def _check_agents(area, today, obj=_obj):
    obj(area, ("coordinator", "inventory"))
    if "coordinator" in area and area["coordinator"] is not None:
        _enum(area["coordinator"], FAMILIES)
    for family, row in _obj(area.get("inventory", {}), FAMILIES).items():
        _obj(row, ("present", "version", "allowed_models", "checked"))
        if "present" in row:
            _enum(row["present"], ("yes", "no", "unverified"))
        for key in ("version", "allowed_models", "checked"):
            if key in row:
                _string(row[key])


def _check_reach(area, today, obj=_obj):
    for coordinator, row in obj(area, FAMILIES).items():
        for delegate, cell in _obj(row, FAMILIES).items():
            _string(cell)


def _check_delegate_environment(area, today, obj=_obj):
    obj(area, (*FAMILIES, "codex_home_row"))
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
            if name in run_env.RESERVED_DELEGATE_NAMES or (run_env.SENSITIVE.search(name) and not approved):
                raise Refused("bound")
            names.append(name)
        _unique(names)
    if "codex_home_row" in area:
        if _bool(area["codex_home_row"]) and area.get("codex") == []:
            raise Refused("bound")


def _check_review_posting(area, today, obj=_obj):
    for family, row in obj(area, FAMILIES).items():
        _obj(row, ("state", "checked"))
        if "state" not in row or "checked" not in row:
            raise Refused("required")
        _enum(row["state"], ("yes", "no", "unverified"))
        _date(row["checked"], today, not_future=True)


def _check_reviews(area, today, obj=_obj):
    obj(area, (*REVIEW_KEYS.values(), "same_family_security_fallback", "auto_merge"))
    for label, key in REVIEW_KEYS.items():
        if key in area:
            _, low, high = REVIEW_LIMITS[label]
            _int(area[key], low, high)
    for key, allowed in (("same_family_security_fallback", ("yes", "no")), ("auto_merge", ("on", "off"))):
        if key in area:
            entry = _obj(area[key], ("value", "date"))
            if "value" not in entry or "date" not in entry:
                raise Refused("required")
            _enum(entry["value"], allowed)
            _date(entry["date"], today, not_future=True)


def quota_installs(area):
    """{"<agent>/<label>"} of the selected installs."""
    labels = {"claude": [entry["label"] for entry in area.get("claude_configs", [])],
              "codex": [entry["label"] for entry in area.get("codex_homes", [])] or ["default"]}
    return {f"{agent}/{label}" for agent in area.get("agents", []) for label in labels.get(agent, ["default"])}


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


DEFAULT_QUOTA_THRESHOLD = 5


def _check_quota_probe(area, today, obj=_obj):
    obj(area, ("enabled", "date", "changed", "agents", "programs", "claude_configs", "codex_homes", "weekly_floors", "reserve"))
    if "reserve" in area:
        _int(area["reserve"], DEFAULT_QUOTA_THRESHOLD, 95)
    if "enabled" in area:
        _bool(area["enabled"])
    if "date" in area:
        _date(area["date"], today)
    if "changed" in area:
        changed = _string(area["changed"])
        if not CHANGED.fullmatch(changed):
            raise Refused("date")
        try:
            datetime.datetime.strptime(changed, "%Y-%m-%dT%H:%M:%S.%fZ")
        except ValueError:
            raise Refused("date") from None
    agents = _unique([_enum(agent, QUOTA_AGENTS) for agent in _list(area.get("agents", []))])
    # Older settings may still carry path bindings. The install view ignores them.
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
    installs = quota_installs(area)
    for key, percent in _dict(area.get("weekly_floors", {})).items():
        if not FLOOR_KEY.fullmatch(key):
            raise Refused("bound")
        _int(percent, DEFAULT_QUOTA_THRESHOLD, 95)
        if key not in installs:
            raise Refused("bound")


def _dict(value):
    if not isinstance(value, dict):
        raise Refused("type")
    return value


def _three_decimals(value):
    return isinstance(value, int) or round(value, 3) == value


def _check_heavy_jobs(area, today, obj=_obj):
    obj(area, ("limits", "gate", "load_guard"))
    if "limits" in area:
        for key, value in _obj(area["limits"], HEAVY_BOUNDS).items():
            if key == "light_load":
                _number(value, positive=True)
                continue
            _number(value, *HEAVY_BOUNDS[key])
            if key == "light_slots" and not isinstance(value, int):
                raise Refused("type")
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


def _check_sandbox_path(value):
    value = _absolute(value)
    try:
        if _sandbox_folders(value) == [value]:
            return
    except ValueError:
        pass
    raise Refused("path")


def _check_sandbox(area, today, obj=_obj):
    obj(area, ("enabled", "date", "srt", "network", "extra_writable", "extra_read_denied", "antigravity_desktop"))
    if "enabled" in area:
        _bool(area["enabled"])
    if "date" in area:
        _date(area["date"], today)
    if "srt" in area:
        srt = _obj(area["srt"], ("path", "version"))
        if "path" not in srt or "version" not in srt:
            raise Refused("required")
        _check_sandbox_path(srt["path"])
        if not SEMVER.fullmatch(_string(srt["version"])):
            raise Refused("bound")
    elif area.get("enabled"):
        raise Refused("required")
    for host in _list(area.get("network", [])):
        if not HOST.fullmatch(_string(host)):
            raise Refused("bound")
    for key in ("extra_writable", "extra_read_denied"):
        for folder in _list(area.get(key, [])):
            _check_sandbox_path(folder)
    if "antigravity_desktop" in area:
        paths = _list(area["antigravity_desktop"])
        if len(paths) != 2:
            raise Refused("count")
        for path in paths:
            _check_sandbox_path(path)
        if [Path(path).name for path in paths] != ["node", "desktop.mjs"]:
            raise Refused("path")


def _check_afk(area, today, obj=_obj):
    obj(area, ("hosts", "lease_hours", "quota_floor_percent", "third_party_instructions", "default_branch",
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


def _check_enabled(area, today, obj=_obj):
    obj(area, ("enabled",))
    if "enabled" in area:
        _bool(area["enabled"])


def _check_output_cut(area, today, obj=_obj):
    obj(area, ("enabled", "protected_servers"))
    if "enabled" in area:
        _bool(area["enabled"])
    names = [_string(name) for name in _list(area.get("protected_servers", []))]
    if any(not MCP_SERVER.fullmatch(name) for name in names):
        raise Refused("bound")
    _unique(names)


def _check_checks(area, today, obj=_obj):
    obj(area, ("automatic", "date"))
    if not {"automatic", "date"} <= set(area):
        raise Refused("required")
    _bool(area["automatic"])
    _date(area["date"], today, not_future=True)


def _check_release_flow(area, today, obj=_obj):
    keys = ("release_branch", "dev_build")
    obj(area, (*keys, "unit_review"))
    if not all(key in area for key in keys):
        raise Refused("required")
    for key in keys:
        _bool(area[key])
    if area.get("unit_review", "full") not in ("light", "full"):
        raise Refused("bound")


def _check_compaction_stop(area, today, obj=_obj):
    obj(area, ("enabled", "limit_bytes", "nudge_bands"))
    if "enabled" in area:
        _bool(area["enabled"])
    if "limit_bytes" in area:
        _int(area["limit_bytes"], 50000, 20000000)
    elif area.get("enabled"):
        raise Refused("required")
    if "nudge_bands" in area:
        _checked_nudge_bands(area["nudge_bands"])


def _checked_nudge_bands(value):
    if len(_list(value)) != 2:
        raise Refused("bound")
    first, second = (_int(band, 50, 99) for band in value)
    if first >= second:
        raise Refused("bound")
    return first, second


def _check_setup_features(area, today, obj=_obj):
    obj(area, ("declined",))
    if "declined" in area:
        _unique([_enum(word, SETUP_FEATURES) for word in _list(area["declined"])])


def _check_instruction_check(area, today, obj=_obj):
    obj(area, ("enabled", "date"))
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
    "release_flow": _check_release_flow, "output_cut": _check_output_cut,
    "checks": _check_checks,
}


def check(raw, info=None, today=None, *, ignore_unknown=False):
    """The parsed file, or `Refused(<class>)`, or `Unsupported` for a larger schema. `info` is the fstat of the
    descriptor the bytes were read from; None skips the file rule (a writer checking bytes it built).
    Readers may ignore keys at the file and area boundaries. Nested objects still use their full schema."""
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
    obj = partial(_obj, ignore_unknown=True) if ignore_unknown else _obj
    obj(data, ("schema", "converted", *AREAS))
    if "converted" not in data:
        raise Refused("required")
    _date(data["converted"], today)
    for area, checker in CHECKS.items():
        if area in data:
            checker(data[area], today, obj)
    return data


# ---------------------------------------------------------------------------------------------------------------
# load: one snapshot per call

class Snapshot:
    """host.md text (or the read error), whether the install counts as converted, the settings data and states."""

    def __init__(self, text=None):
        self.text = text          # canonical host.md text, or None
        self.error = None         # the exception reading it raised, or None
        self.consent = False      # dr.consent_root() resolved
        self.override_text = ""   # ORCHESTRATION_HOST_CONFIG text (mode.py rules), "" when unset or unreadable
        self.override_separate = False
        self.override_set = False
        self.converted = False    # computed by part 4.3; ignored in legacy-only mode
        self.coinciding = False   # E6: data root and repository project settings coincide (confirmed only)
        self.collision = None     # E6: `collision()` answer, or None when it was not computed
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


class RoutingText(str):
    """Carry the machine snapshot through routing APIs that also parse the assignment matrix as Markdown."""

    def __new__(cls, snap):
        value = super().__new__(cls, snap.host())
        value.snapshot = snap
        return value


def snapshot_for(text):
    """Explicit text stays a pure legacy input. Canonical routing text keeps its original settings snapshot."""
    if isinstance(text, RoutingText):
        return text.snapshot
    return Snapshot(text)


def _mode_path_allowed(path):
    return path.suffix.lower() == ".md" and not any(
        p.lower().startswith((".env", "credentials", "secrets")) or
        p.lower() in {".aws", ".ssh", ".gnupg"} for p in path.parts
    )


def _mode_text(path):
    """The bounded, no-follow Markdown view used by the non-consent legacy mode reader."""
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
            return ""
        data = os.read(fd, MAX_BYTES + 1)
        return data.decode("utf-8") if len(data) <= MAX_BYTES else ""
    finally:
        os.close(fd)


CONFIRMED, NO_COLLISION, INDETERMINATE = "confirmed", "none", "indeterminate"


def collision(root):
    """E6: whether the data root is also the project settings folder in the main checkout holding it.

    `confirmed` only when the repository identity was read without error and matches; `none` when there is
    positively no checkout, or the identity was read and differs; `indeterminate` when unreadable, malformed or
    missing Git metadata leaves it unknown. An indeterminate identity is not a collision: every caller fails
    closed on it (the reader answers as for an invalid settings file, writers and relocation refuse)."""
    import git_metadata
    try:
        _, _, common = git_metadata.checkout_dirs(root)
    except git_metadata.NoCheckout:
        return NO_COLLISION
    except Exception:
        return INDETERMINATE
    if Path(os.path.abspath(root)) == Path(os.path.abspath(common)).parent / ".finolabs" / "vibecode":
        return CONFIRMED
    return NO_COLLISION


def has_marker(text):
    """Part 4.3: a line exactly `## Machine settings`, fenced or not."""
    return any(line == MARKER_HEADING for line in (text or "").splitlines())


def load(today=None, *, canonical_only=False):
    snap = Snapshot()
    try:
        snap.consent = dr.consent_root() is not None
    except (OSError, ValueError):
        snap.consent = False
    try:
        snap.text = dr.read_data("host.md", MAX_BYTES).decode("utf-8")
    except (OSError, ValueError, UnicodeError) as error:
        snap.error = error
    if canonical_only and LEGACY_ONLY and not _TEST_JSON_PATH:
        return snap
    try:
        root = dr.data_root()[0]
        snap.collision = collision(root)
        snap.coinciding = snap.collision == CONFIRMED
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
    legacy = (LEGACY_ONLY and not _TEST_JSON_PATH) or not snap.converted
    if not canonical_only:
        # Only the non-consent mode view accepts the legacy Markdown override. Reuse the
        # canonical bytes when possible, but preserve mode.py's less strict legacy file view.
        try:
            explicit = os.environ.get("ORCHESTRATION_HOST_CONFIG")
            if explicit or legacy:
                canonical = dr.data_root()[0] / "host.md"
                path = Path(os.path.abspath(os.path.expanduser(explicit))) if explicit else canonical
                snap.override_set = True
                snap.override_separate = path != canonical
                if (snap.override_separate or legacy) and _mode_path_allowed(path):
                    snap.override_text = (snap.host() if path == canonical and snap.error is None
                                          else _mode_text(path))
        except (OSError, ValueError):
            pass
    if LEGACY_ONLY and not _TEST_JSON_PATH:
        return snap  # legacy-only mode: the marker is computed and ignored, the file never opened
    if not snap.converted:
        return snap
    if snap.coinciding:
        snap.source = "missing"
        return snap
    if snap.collision == INDETERMINATE:
        # E6: an unknown identity is not a collision, so the file counts as present above; fail closed.
        snap.source, snap.word = "invalid", "identity"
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
        snap.data = check(raw, info, today, ignore_unknown=True)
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
        if area == "release_flow" and current != "settings":
            continue
        line = f"{area} source={current}"
        if current == "invalid":
            line += f" class={snap.word}"
        lines.append(line)
    if snap.source == "invalid":
        lines.append(f"settings invalid: {snap.word}")
    elif snap.source == "unsupported":
        lines.append("settings written by a newer version; update the plugin")
    elif snap.source in ("settings", "missing"):
        lines += [f"settings missing: {area}" for area in AREAS
                  if area != "release_flow" and snap.state(area) == "missing"]
    if snap.converted and snap.source is not None:
        stale = {area for _, _, _, _, area in _conversion_spans(snap.host(), {})}
        lines.extend(f"stale section: {area}" for area in sorted(stale))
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


# Name: (default, minimum, maximum or None). The last two are the review brief's settings
# (docs/specs/review-scope.md C1 rule 7 and E1 item 6).
REVIEW_LIMITS = {"Rework limit": (4, 2, 4), "Fix-now cap": (5, 0, None),
                 "Review test modules": (4, 0, 20), "PR size limit": (1500, 100, None)}
REVIEW_KEYS = {"Rework limit": "rework_limit", "Fix-now cap": "fix_now_cap",
               "Review test modules": "review_test_modules", "PR size limit": "pr_size_limit"}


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


def section_ranges(text, heading):
    fence = None
    headings = []
    offset = 0
    for line in text.split("\n"):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line.rstrip("\r\n"))
        if marker:
            run, tail = marker.groups()
            if fence is None:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and not tail.strip():
                fence = None
        elif fence is None and re.match(r"^#{1,2} ", line):
            headings.append((offset, line.rstrip("\r\n")))
        offset += len(line) + 1
    return [(start, headings[i + 1][0] if i + 1 < len(headings) else len(text))
            for i, (start, line) in enumerate(headings) if line.rstrip() == "## " + heading]


def agent_scan_section(text):
    matches = section_ranges(text, "Agents on this machine")
    if len(matches) > 1:
        raise ValueError("duplicate inventory")
    return text[slice(*matches[0])] if matches else ""


def agent_scan_rows(section):
    """The scan's legacy row view: retain the last five-cell row for each known family."""
    rows = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0] in AGENT_NAMES:
            rows[AGENT_NAMES[cells[0]]] = dict(zip(("present", "version", "allowed_models", "checked"), cells[1:]))
    return rows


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
                  "memory_window_seconds": 60.0, "swapout_mb_per_second": 5.0,
                  "unit_test_memory_gb": 1.5, "unit_test_ceiling_gb": 2.0, "light_slots": 3, "light_load": 15.0}
CORE_LIMITS = ("load", "light_load", "light_slots")
HEAVY_KEYS = {"Load limit": "load", "Memory minimum GB": "memory_gb", "Wait cap minutes": "wait_minutes",
              "Max job minutes": "max_minutes", "Memory window seconds": "memory_window_seconds",
              "Swap-out limit MB per second": "swapout_mb_per_second",
              "Unit test memory minimum GB": "unit_test_memory_gb", "Unit test memory ceiling GB": "unit_test_ceiling_gb",
              "Light slots": "light_slots", "Light load": "light_load"}
KEY_LINE = re.compile(r"(?:- )?(%s): (\d{1,15}(?:\.\d{1,15})?)" % "|".join(map(re.escape, HEAVY_KEYS)))
SHORT_VALUE = re.compile(r"\d{1,6}(?:\.\d{1,3})?")


def _legacy_heavy_limits(text):
    """Saved limits and line numbers, including sections inside a code fence."""
    values, lines = {}, {}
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
            if key == "light_load":
                if value > 0:
                    values[key], lines[key] = value, number
                continue
            if not SHORT_VALUE.fullmatch(match[2]):
                continue
            if key == "light_slots":
                if value != int(value):
                    continue
                value = int(value)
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


def _legacy_snapshot_old_fence(text):
    """The retired reader's fence grammar, kept to refuse ambiguous legacy conversions."""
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


NUDGE_BANDS_DEFAULTS = (85, 95)
NUDGE_BANDS_KEY = "Nudge bands:"
NUDGE_BANDS_LINE = re.compile(r"Nudge bands:[ \t]+([0-9]{2})[ \t]+([0-9]{2})")


def _legacy_nudge_bands(text):
    """Present bands from compaction_bands.configured's grammar, before its fallback."""
    _, entries = _legacy_heavy_jobs_section(text, "## Compaction stop")
    rows = [line for line in entries.values() if line.startswith(NUDGE_BANDS_KEY)]
    if not rows:
        return None
    match = NUDGE_BANDS_LINE.fullmatch(rows[0]) if len(rows) == 1 else None
    if not match:
        raise ValueError("invalid nudge bands")
    return _checked_nudge_bands([int(value) for value in match.groups()])


FEATURE_ALIASES = {"review-tools": "companions", "autopilot": "afk", "checks": "verify"}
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
    if len(lines) > len(SETUP_FEATURES):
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


def _legacy_delegate_environment(text):
    """delegate_env.py `parse_section`, retaining individual approvals and explicit none rows."""
    # Documentation is never an opt-in; unterminated comments fail closed.
    parts, position = [], 0
    while True:
        start = text.find('<!--', position)
        if start < 0:
            parts.append(text[position:])
            break
        parts.append(text[position:start])
        end = text.find('-->', start + 4)
        if end < 0:
            raise ValueError('invalid environment section')
        position = end + 3
    text = ''.join(parts)
    if '-->' in text:
        raise ValueError('invalid environment section')
    # A fenced example is documentation too: its lines are neither headings nor rows (an unclosed fence runs to the
    # end, so nothing after it is read as a setting).
    lines, fence = [], None
    for line in text.splitlines():
        marker = re.match(r' {0,3}(`{3,}|~{3,})', line)
        if fence is None and marker:
            fence = marker[1]
        elif fence is not None and marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) \
                and not line.strip()[len(marker[1]):].strip():
            fence = None
        elif fence is None:
            lines.append(line)
            continue
        lines.append('')
    headings = [i for i, line in enumerate(lines) if line.rstrip() == '## Delegate environment']
    if not headings:
        return {}
    if len(headings) != 1:
        raise ValueError('duplicate section')
    begin = headings[0] + 1
    end = next((i for i in range(begin, len(lines)) if lines[i].startswith('## ')), len(lines))
    names = {f: [] for f in FAMILIES}
    empty, legacy = set(), False
    for line in lines[begin:end]:
        if not line.strip():
            continue
        match = re.fullmatch(r'- (claude|codex|antigravity|zcode): ([A-Z][A-Z0-9_]{0,63}|none)(; approved: yes)?', line)
        if not match:
            raise ValueError('invalid environment section')
        agent, name, approval = match.groups()
        if agent == 'codex' and name == 'CODEX_HOME':
            if legacy or 'codex' in empty:
                raise ValueError('duplicate environment name')
            legacy = True  # legacy pass-through row: `environment` migrates it to the checked folder form
            continue
        if name == 'none':
            if agent in empty or names[agent] or approval:
                raise ValueError('duplicate environment name')
            empty.add(agent)
            continue
        if name == 'FNL_STATE_DIR':
            continue  # legacy row saved before 0.3.5: never forwarded (the child gets FNL_METRICS=off), others still apply
        run_env.validate_name(name)
        if (agent in empty or any(row["name"] == name for row in names[agent])
                or name in run_env.RESERVED_DELEGATE_NAMES):
            raise ValueError('duplicate environment name')
        if run_env.SENSITIVE.search(name) and not approval:
            raise ValueError('missing individual approval')
        names[agent].append({"name": name, "approved": bool(approval)})
    if legacy and 'codex' in empty:
        raise ValueError('duplicate environment name')
    return {**{agent: rows for agent, rows in names.items() if rows or agent in empty},
            **({"codex_home_row": True} if legacy else {})}


AFK_DEFAULTS = {'Hosts': 'Claude Code', 'Lease hours': 8, 'Quota floor percent': 15}
AFK_CONSENT = 'Excerpts leave the machine'
AFK_THIRD_PARTY = 'Third-party instructions'
AFK_DEFAULT_BRANCH = 'Default branch'
AFK_CHOICES = {AFK_THIRD_PARTY: ('guard', 'open'), AFK_DEFAULT_BRANCH: ('guard', 'open')}
AFK_MODE = 'Mode'
AFK_LIMITS = ('Max runs', 'Max runtime minutes', 'Max actions per hour')
AFK_RETIRED = {AFK_MODE, *AFK_LIMITS, 'Task choice', 'Push and pull requests', 'Merge', 'Trusted authors', 'Production',
           'Real users and customer data', 'Unrecoverable deletion', 'Messages outside the repository',
           'Tags and releases', 'Publishing', 'Shared settings', 'Recoverable deletion', 'Repository comments',
           'Non-production targets', 'Production targets', 'Test commands', 'Top-level files', 'Release targets'}
STRICT_REMOVED = ('afk: `strict` was removed in 0.3.3; the Mode line is no longer read and this lease runs the one afk '
                  'mode. Write a host deny rule for anything that must stay forbidden while you are away.')
LIMITS_REMOVED = ('afk: Max runs, Max runtime minutes and Max actions per hour were removed in 0.3.3 and are no longer '
                  'read; Lease hours still ends the lease.')
AFK_NUMBERS = {'Lease hours': (1, 24), 'Quota floor percent': (0, 100)}


def _legacy_afk(text):
    """(settings, notices) of the `## afk` section: the values `check` reads and the fixed lines `start` prints for
    retired lines it found."""
    start, body, end = _legacy_progress_section(text, 'afk')
    if start == body == end:
        raise ValueError('afk setup is missing')
    result, seen, notices = {}, set(), []
    for line in text[body:end].splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r'- ([A-Za-z -]+): (.+)', line)
        if not match or match[1] not in {*AFK_DEFAULTS, *AFK_CHOICES, AFK_CONSENT, *AFK_RETIRED} or match[1] in seen:
            raise ValueError('afk setup is invalid')
        key, value = match.groups()
        seen.add(key)
        if key in AFK_RETIRED:
            # Not read (decisions 3 and 4 of docs/specs/afk-one-mode.md); only these two get a line at start.
            if key == AFK_MODE and value == 'strict' and STRICT_REMOVED not in notices:
                notices.append(STRICT_REMOVED)
            elif key in AFK_LIMITS and LIMITS_REMOVED not in notices:
                notices.append(LIMITS_REMOVED)
            continue
        if key in AFK_CHOICES:
            if value not in AFK_CHOICES[key]:
                raise ValueError('afk setup has an invalid choice')
        elif key == AFK_CONSENT:
            value = 'yes' if value == 'yes' else 'no'
        elif key in AFK_NUMBERS:
            lower, upper = AFK_NUMBERS[key]
            if not re.fullmatch(r'[0-9]{1,5}', value) or not lower <= int(value) <= upper:
                raise ValueError('afk setup has an invalid limit')
            value = int(value)
        elif key == 'Hosts':
            hosts = value.split(', ')
            if len(hosts) != len(set(hosts)) or not set(hosts).issubset(AFK_HOSTS):
                raise ValueError('afk setup has invalid hosts')
        result[key] = value
    return result, notices


def _sandbox_folders(value):
    """Literal absolute folders only: no pattern, no relative part, and nothing host.md would not read back as it is
    (a line separator, a space at the end, a comment mark)."""
    result = value.split(', ')
    for folder in result:
        path = Path(folder)
        if (not path.is_absolute() or '..' in path.parts or str(path) != folder or not folder.isprintable()
                or folder != folder.strip() or '<!--' in folder or '-->' in folder):
            raise ValueError('refused folder')
        _sandbox_literal(folder)
    return result


def _sandbox_literal(path):
    """`srt` reads these characters as a pattern, so a path that holds one could widen the policy."""
    if re.search(r'[*?\[\]\x00-\x1f\x7f]', str(path)):
        raise ValueError('refused path')
    return path


SANDBOX_ROW = re.compile(r'- (Shared sandbox|srt|Network|Extra writable|Extra read-denied|Antigravity desktop): (.+)')


def _legacy_sandbox_rows(text):
    _, entries = _legacy_heavy_jobs_section(text, "## Sandbox")
    values = {}
    for line in entries.values():
        if not line.strip():
            continue
        match = SANDBOX_ROW.fullmatch(line)
        if not match or match[1] in values:
            raise ValueError("invalid sandbox section")
        values[match[1]] = match[2]
    return values


def _legacy_sandbox(text):
    """sandbox_policy.py `reading` without the environment switch."""
    try:
        values = _legacy_sandbox_rows(text)
        state = re.fullmatch(r"on(?: \((\d{4}-\d{2}-\d{2})\))?", values.get("Shared sandbox", ""))
        program = re.fullmatch(r"(/.+), version (\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?)", values.get("srt", ""))
        if not state or not program:
            return None
        if state[1]:
            datetime.date.fromisoformat(state[1])
        hosts = values.get("Network", "api.github.com").split(", ")
        if not all(HOST.fullmatch(host) for host in hosts):
            raise ValueError("refused host")
        [srt] = _sandbox_folders(program[1])
        desktop = _sandbox_folders(values["Antigravity desktop"]) if "Antigravity desktop" in values else []
        if desktop and [Path(item).name for item in desktop] != ["node", "desktop.mjs"]:
            raise ValueError("refused desktop command")
        return {"srt": Path(srt), "version": program[2], "hosts": hosts, "desktop": desktop,
                "writable": _sandbox_folders(values["Extra writable"]) if "Extra writable" in values else [],
                "read_denied": _sandbox_folders(values["Extra read-denied"]) if "Extra read-denied" in values else []}
    except ValueError:
        return None



def _legacy_real_lines(text):
    """The shared quota and upgrade fence rule, including a closer with trailing text."""
    fence = None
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
            yield line


def quota_section(text):
    """Unique real heading only; examples in fenced blocks cannot opt in."""
    parts = re.split(r"^## (.+?)\s*$", "\n".join(_legacy_real_lines(text)), flags=re.M)
    found = [parts[i + 1] for i in range(1, len(parts), 2) if parts[i] == "Quota probe"]
    if len(found) != 1:
        return ""
    return found[0]


# ---------------------------------------------------------------------------------------------------------------
# Typed getters. Each takes an optional snapshot so a caller can decide several keys from one load (part 13 item 6).
# In state `legacy` or `none` each answers exactly as today's reader; in `missing`, `invalid` and `unsupported`
# every opt-in and consent key is off and limits and modes take their defaults (part 5).

def _snap(snap):
    return snap if snap is not None else load(canonical_only=True)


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


def delegation(snap=None, details=False, keys=None, gate_opt_in=False, environment=True):
    """mode.py `effective`: the effective values (with the separate-file override for the mode and the
    environment), from one snapshot, so the auto gate decides opt-in and mode together."""
    keys = tuple(DELEGATION_DEFAULTS if keys is None else keys)
    if snap is None:
        snap = load(canonical_only=gate_opt_in or "delegation_mode" not in keys)
    current, area = _area(snap, "delegation")
    canonical = snap.host() if snap.consent else ""
    if current == "settings" or current in ("missing", "invalid", "unsupported"):
        stored = delegation_canonical(snap)
    else:
        stored = None
    values = {key: DELEGATION_DEFAULTS[key] for key in keys}
    sources, overridden = {}, {}
    for key in values:
        heading, variable, allowed = DELEGATION_SETTINGS[key]
        if stored is not None and not (key == "delegation_mode" and snap.override_separate and not gate_opt_in):
            file_raw = stored[key] if current == "settings" and key_in_area(area, key) else ""
        else:
            selected = canonical if (gate_opt_in or key in {"auto_gate", "routing"}) else \
                (snap.override_text if snap.override_set else snap.host())
            file_raw = _delegation_raw(selected, heading)
        override = environment and variable in os.environ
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
    if current not in ("legacy", "none"):
        area = area or {}
        return {label: area.get(key, REVIEW_LIMITS[label][0]) for label, key in REVIEW_KEYS.items()}, {}
    return _legacy_review_settings(snap.host())


def rework_limit(snap=None):
    return review_settings(snap)[0]["Rework limit"]


def fix_now_cap(snap=None):
    return review_settings(snap)[0]["Fix-now cap"]


def review_test_modules(snap=None):
    return review_settings(snap)[0]["Review test modules"]


def pr_size_limit(snap=None):
    return review_settings(snap)[0]["PR size limit"]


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


def agents(snap=None, *, inventory=False):
    """Machine families by default, or the previous row cells used by the agent scan."""
    snap = _snap(snap)
    current, area = _area(snap, "agents")
    if inventory:
        if current == "settings":
            return {family: dict(row) for family, row in area.get("inventory", {}).items()}
        if current in ("legacy", "none"):
            return agent_scan_rows(agent_scan_section(snap.host()))
        return {}
    if current == "settings":
        rows = area.get("inventory", {})
        return set(rows), {family for family, row in rows.items() if row.get("present") == "yes"}
    if current in ("missing", "invalid", "unsupported"):
        return set(), set()
    return _legacy_machine_families(snap.host())


def _matrix_sections(text, title):
    # The setup tables refuse an open fence anywhere in the host file.
    found, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            run = match[1]
            if fence is None:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and line.strip() == run:
                fence = None
        elif fence is None and re.match(r"^#{1,2} ", line):
            found.append((offset, line.strip()))
        offset += len(line)
    if fence:
        raise ValueError("ambiguous host section")
    return [(start, found[i + 1][0] if i + 1 < len(found) else len(text))
            for i, (start, name) in enumerate(found) if name == title]


def _matrix_unfenced(body):
    """Lines of a section body outside code fences; only a bare closing fence closes one, as in `assignments.py`."""
    fence = None
    for line in body.splitlines():
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and line.strip() == token:
                fence = None
        elif fence is None:
            yield line


def model_cells(snap):
    """The resolver's raw allowed-model cells. Its model grammar stays with the resolver."""
    if snap.source is not None:
        return {family: row.get("allowed_models", "") for family, row in agents(snap, inventory=True).items()}
    found = {}
    for line in _legacy_review_section(snap.host(), "Agents on this machine", 30) or []:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0] in AGENT_NAMES:
            found[AGENT_NAMES[cells[0]]] = cells[3]
    return found


def matrix_allowed_models(snap):
    """Model patterns recorded in `## Agents on this machine`; the fourth table column, comma separated."""
    if snap.source is not None:
        return [model.strip() for row in agents(snap, inventory=True).values()
                for model in row.get("allowed_models", "").split(",") if model.strip()]
    text = snap.host()
    allowed = []
    for start, end in _matrix_sections(text, '## Agents on this machine')[:1]:
        for line in _matrix_unfenced(text[start:end]):
            cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
            if len(cells) >= 5 and not set(cells[3]) <= set('- '):
                allowed.extend(item.strip() for item in cells[3].split(','))
    return allowed


def matrix_posting_summary(snap):
    """Family and state words from `## Review posting`; nothing else from that section is printed."""
    if snap.source is not None:
        return ", ".join(f"{family} {state}" for family, state in review_posting(snap).items()
                         if family != "zcode") or "not recorded"
    text = snap.host()
    words = []
    for start, end in _matrix_sections(text, '## Review posting')[:1]:
        for line in _matrix_unfenced(text[start:end]):
            match = re.match(r'- (claude|codex|antigravity): (yes|no|unverified)\b', line)
            if match:
                words.append(f'{match[1]} {match[2]}')
    return ', '.join(words) or 'not recorded'


def matrix_inventory(snap):
    """Coordinator family and {family: (present, checked)} from the canonical inventory; ValueError when ambiguous."""
    if snap.source is not None:
        if snap.state("agents") != "settings":
            return None, None
        return coordinator(snap), {
            family: ({"yes": True, "no": False}.get(row.get("present"), "unverified"), row.get("checked"))
            for family, row in agents(snap, inventory=True).items()
        }
    text = snap.host()
    spans = _matrix_sections(text, '## Agents on this machine')
    if len(spans) > 1:
        raise ValueError('duplicate inventory')
    if not spans:
        return None, None
    found, rows, seen = None, {}, set()
    for line in _matrix_unfenced(text[spans[0][0]:spans[0][1]]):
        match = re.fullmatch(r'Coordinator: (.+)', line.strip())
        if match:
            found = AGENT_NAMES.get(match[1].strip())
            continue
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if len(cells) != 5 or cells[0] not in AGENT_NAMES:
            continue
        family = AGENT_NAMES[cells[0]]
        present = {'yes': True, 'no': False}.get(cells[1], 'unverified')
        rows[family] = ('unverified', None) if family in seen else (present, cells[4])
        seen.add(family)
    return found, rows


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


def heavy_limit_details(snap=None):
    """Limit values, legacy line numbers and a source for each limit."""
    snap = _snap(snap)
    current, area = _area(snap, "heavy_jobs")
    values = dict(HEAVY_DEFAULTS)
    sources = dict.fromkeys(values, "built-in default")
    try:
        cores = os.cpu_count()
    except (OSError, NotImplementedError):
        cores = None
    if cores is not None and cores > 0:
        values.update(load=cores * 5 / 3, light_load=float(cores), light_slots=max(2, min(6, cores // 3)))
        source = f"{cores} logical cores" if cores != 1 else "1 logical core"
    else:
        source = "built-in default, logical core count unavailable"
    sources.update(dict.fromkeys(CORE_LIMITS, source))
    lines = {}
    if current == "settings":
        for key, value in area.get("limits", {}).items():
            values[key] = int(value) if key == "light_slots" else float(value)
            sources[key] = "machine settings"
    elif current in ("legacy", "none"):
        saved, lines = _legacy_heavy_limits(snap.host())
        values.update(saved)
        sources.update({key: f"host config line {line}" for key, line in lines.items()})
    return values, lines, sources


def heavy_limits(snap=None):
    """Limit values and the line numbers of saved legacy settings."""
    values, lines, _ = heavy_limit_details(snap)
    return values, lines


def light_load_limit(values, sources):
    """The admission limit for light commands and its source."""
    if values["load"] < values["light_load"]:
        return values["load"], f'{sources["load"]}, capped by load limit'
    return values["light_load"], sources["light_load"]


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


def agent_snapshot(snap=None):
    """The opt-in for reading a recent snapshot kept by an older installation."""
    snap = _snap(snap)
    current, area = _area(snap, "agent_snapshot")
    if current == "settings":
        return bool(area.get("enabled", False))
    if current in ("missing", "invalid", "unsupported") or snap.error is not None:
        return False
    return _legacy_snapshot_pause(snap.host())


def release_flow(snap=None):
    """The explicitly stored user defaults, with no legacy or environment form."""
    current, area = _area(snap or load(canonical_only=True), "release_flow")
    return dict(area) if current == "settings" else {}


def automatic_checks(snap=None):
    """Whether agents may save a repository's check list without asking; only a valid settings file turns it on."""
    current, area = _area(snap or load(canonical_only=True), "checks")
    return current == "settings" and area["automatic"]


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


def project_progress_ambiguous(snap=None, *, legacy_text=None):
    """Doctor's legacy section-boundary warning, independent of the runtime off switch."""
    snap = _snap(snap)
    if snap.source is not None:
        return False
    try:
        _legacy_progress_section(snap.host() if legacy_text is None else legacy_text)
    except ValueError:
        return True
    return False


def compaction_stop(snap=None):
    """compact_stop_hook.py `limit_bytes` over the host text; None on a read error."""
    snap = _snap(snap)
    current, area = _area(snap, "compaction_stop")
    if current == "settings":
        return area.get("limit_bytes") if area.get("enabled") else None
    if current in ("missing", "invalid", "unsupported") or snap.error is not None:
        return None
    return _legacy_compaction_stop(snap.host())


def nudge_bands(snap=None):
    """The two reminder thresholds, independent of the Antigravity stop opt-in."""
    snap = _snap(snap)
    current, area = _area(snap, "compaction_stop")
    if current == "settings":
        return tuple(area.get("nudge_bands", NUDGE_BANDS_DEFAULTS))
    if current in ("legacy", "none") and snap.error is None:
        try:
            return _legacy_nudge_bands(snap.host()) or NUDGE_BANDS_DEFAULTS
        except (ValueError, RecursionError):
            pass
    return NUDGE_BANDS_DEFAULTS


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


def doctor_agent_dates(text, snap):
    """Doctor's legacy display can use an override. Converted inventory comes from the canonical snapshot."""
    if snap.source is not None:
        if snap.state("agents") != "settings":
            return None, "section absent; run /setup scan"
        return {family: row.get("checked", "") for family, row in agents(snap, inventory=True).items()}, None
    sections = re.findall(r"^## Agents on this machine[ \t]*\r?$.*?(?=^#{1,2} |\Z)", text, re.M | re.S)
    if not sections:
        return None, "section absent; run /setup scan"
    if len(sections) != 1:
        return None, "duplicate section; run /setup scan"
    rows = {}
    for line in sections[0].splitlines():
        cells = [v.strip() for v in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0] in AGENT_NAMES:
            if AGENT_NAMES[cells[0]] in rows:
                return None, "duplicate agent row"
            rows[AGENT_NAMES[cells[0]]] = cells[-1]
    return rows, None


def doctor_headings(text, snap):
    """Keep the legacy heading grammar (including the display override); use area presence after conversion."""
    moved = {"Coordinators and reach": "reach", "Instruction check": "instruction_check",
             "Review posting": "review_posting", "Delegate environment": "delegate_environment"}
    headings = set(re.findall(r"^## (.+?)\s*$", text if snap.source is None else snap.host(), re.M))
    if snap.source is not None:
        headings.difference_update(moved)
        headings.update(heading for heading, area in moved.items() if snap.state(area) == "settings")
    return headings


def provenance(area, key, snap=None):
    """Doctor's `effective_limits` companion."""
    snap = _snap(snap)
    if area == "heavy_jobs" and key in HEAVY_DEFAULTS:
        return heavy_limit_details(snap)[2][key]
    current = snap.state(area)
    if current == "settings":
        if area == "heavy_jobs" and key == "Load guard" and os.environ.get("FNL_LOAD_GUARD", "").lower() == "off":
            return "built-in default"
        stored = snap.data[area]
        path = {**{label: (stored,) for label, stored in REVIEW_KEYS.items()},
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
    else:
        raise ValueError("area")
    return f"host config line {line}" if line else "built-in default"


def delegate_environment(family, snap=None):
    """Approved names and the legacy Codex home row, as in delegate_env.parse_section."""
    if family not in FAMILIES:
        raise ValueError("refused family")
    if snap is None:
        snap = load(canonical_only=True)
        if snap.source is None and snap.error is not None and not isinstance(snap.error, FileNotFoundError):
            raise snap.error
    current, area = _area(snap, "delegate_environment")
    if snap.source is None:
        area = _legacy_delegate_environment(snap.host())
    elif current != "settings":
        return [], False
    return [entry["name"] for entry in area.get(family, [])], area.get("codex_home_row", False)


AFK_KEYS = {"Hosts": "hosts", "Lease hours": "lease_hours", "Quota floor percent": "quota_floor_percent",
            AFK_THIRD_PARTY: "third_party_instructions", AFK_DEFAULT_BRANCH: "default_branch", AFK_CONSENT: "excerpts_leave_the_machine"}
AFK_NOTICE_TEXT = dict(zip(AFK_NOTICES, (STRICT_REMOVED, LIMITS_REMOVED)))


def afk(snap=None):
    """afk.read_settings: the lease's digest input and the notices start prints."""
    snap = snap if snap is not None else load(canonical_only=True)
    current, area = _area(snap, "afk")
    defaults = {**AFK_DEFAULTS, AFK_THIRD_PARTY: "guard", AFK_DEFAULT_BRANCH: "guard", AFK_CONSENT: "no"}
    if snap.source is None:
        if snap.error is not None:
            raise snap.error
        stored, notices = _legacy_afk(snap.host())
        return {**defaults, **stored}, notices
    if current != "settings":
        raise ValueError("afk setup is missing")
    for key, field in AFK_KEYS.items():
        if field in area:
            defaults[key] = ", ".join(area[field]) if field == "hosts" else area[field]
    return defaults, [AFK_NOTICE_TEXT[word] for word in area.get("notices", [])]


def afk_preview(snap):
    """The setup preview's legacy view is deliberately looser than the lease reader."""
    if snap.source is None:
        try:
            if snap.error is not None:
                return {}
            text = snap.host()
            start, body, end = _legacy_progress_section(text, "afk")
        except ValueError:
            return {}
        if start == body == end:
            return {}
        found = dict.fromkeys(AFK_CHOICES, "guard")
        for line in text[body:end].splitlines():
            match = re.fullmatch(r"- ([A-Za-z -]+): (.+)", line)
            if match and match[1] in AFK_CHOICES:
                found[match[1]] = match[2] if match[2] in AFK_CHOICES[match[1]] else "not set"
        return found
    if snap.state("afk") != "settings":
        return {}
    values, _ = afk(snap)
    return {key: values[key] for key in AFK_CHOICES}


def afk_upgrade(snap):
    """(section recorded, excerpt line recorded) for the afk upgrade steps."""
    if snap.source is not None:
        state, area = _area(snap, "afk")
        return state == "settings", area is not None and AFK_KEYS[AFK_CONSENT] in area
    if snap.error is not None and not isinstance(snap.error, FileNotFoundError):
        raise snap.error
    inside, present, excerpts = False, False, False
    for line in _legacy_real_lines(snap.host()):
        if line.startswith("## ") and line[3:].strip() == "afk":
            present = True
        if re.match(r"^#{1,2} ", line):
            inside = line.strip() == "## afk"
        elif inside and line.startswith("- Excerpts leave the machine:"):
            excerpts = True
    return present, excerpts


def _sandbox_view(area):
    if not area.get("enabled"):
        return None
    return {"srt": Path(area["srt"]["path"]), "version": area["srt"]["version"],
            "hosts": list(area.get("network", ["api.github.com"])),
            "desktop": list(area.get("antigravity_desktop", [])),
            "writable": list(area.get("extra_writable", [])),
            "read_denied": list(area.get("extra_read_denied", []))}


def sandbox(snap=None, *, environment=True):
    """sandbox_policy.configuration, with the same runtime off switch."""
    if environment and os.environ.get("FNL_SHARED_SANDBOX", "").lower() == "off":
        return None
    snap = snap if snap is not None else load(canonical_only=True)
    current, area = _area(snap, "sandbox")
    if current == "settings":
        return _sandbox_view(area)
    return _legacy_sandbox(snap.host()) if snap.source is None else None


def sandbox_malformed(snap):
    """Doctor's legacy diagnosis; a converted section is not an input."""
    if snap.source is not None:
        return False
    text = snap.host()
    try:
        heading, entries = _legacy_heavy_jobs_section(text, "## Sandbox")
        states = [line for line in entries.values() if line.startswith("- Shared sandbox:")]
        off = states == ["- Shared sandbox: off"] and all(
            map(SANDBOX_ROW.fullmatch, filter(str.strip, entries.values())))
        present = heading is not None
    except ValueError:
        present, off = re.search(r"^## Sandbox\s*$", text, re.M) is not None, False
    return present and not off and sandbox(snap, environment=False) is None


QUOTA_LABEL = re.compile(r"[a-z0-9-]{1,20}")
QUOTA_FLOOR = re.compile(r"(claude|codex|agy)/([A-Za-z0-9_-]{1,32})=([0-9]{1,2})")
LEGACY_QUOTA_PROGRAM_ROWS = ("Executable", "Resolved", "Resolved digest", "Interpreter")
QUOTA_INSTALL = {"Claude config": "claude_configs", "Codex home": "codex_homes"}


def _quota_homes(area):
    return {"claude": {r["label"]: r["folder"] for r in area.get("claude_configs", [])},
            "codex": {r["label"]: r["folder"] for r in area.get("codex_homes", [])} or {"default": None}}


def _legacy_quota_floors(value, agents, homes):
    found = {}
    for entry in value.split(", "):
        match = QUOTA_FLOOR.fullmatch(entry)
        if not match:
            raise ValueError("weekly floor")
        family, label, percent = match[1], match[2], int(match[3])
        key = f"{family}/{label}"
        if family not in agents or label not in homes.get(family, {"default": None}) or not DEFAULT_QUOTA_THRESHOLD <= percent <= 95 or key in found:
            raise ValueError("weekly floor")
        found[key] = percent
    return found


def _legacy_quota(text):
    """Read legacy quota settings, ignoring the old executable binding rows."""
    guarded = text.translate(str.maketrans({char: "\0" for char in "\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"}))
    if "\0" in quota_section(guarded):
        raise ValueError("line break in quota config")
    values, installs = {}, {kind: {} for kind in QUOTA_INSTALL}
    for line in quota_section(text).splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"- ([A-Za-z ]+): (.+)", line)
        if not match:
            raise ValueError("config")
        key, value = match.groups()
        if key in installs:
            label, folder = value.split(": ", 1)
            if not QUOTA_LABEL.fullmatch(label) or label in installs[key]:
                raise ValueError("label")
            installs[key][label] = folder
        elif key in values:
            raise ValueError("duplicate")
        else:
            values[key] = value
    if values.get("Quota probe") != "on":
        return {"enabled": False} if values.get("Quota probe") == "off" else {}
    date = datetime.datetime.strptime(values["Date"], "%Y-%m-%d").date().isoformat()
    agents = values["Agents"].split(", ")
    if not agents or len(set(agents)) != len(agents) or set(agents) - set(QUOTA_AGENTS):
        raise ValueError("agents")
    allowed = {"Quota probe", "Date", "Agents", "Weekly floor", "Threshold"} | {
        f"{kind} {agent}" for agent in agents for kind in LEGACY_QUOTA_PROGRAM_ROWS}
    folders, homes = installs["Claude config"], installs["Codex home"]
    if (set(values) - allowed or ("claude" in agents and not 1 <= len(folders) <= MAX_INSTALLS)
            or (folders and "claude" not in agents) or len(homes) > MAX_INSTALLS or (homes and "codex" not in agents)):
        raise ValueError("config")
    if len(set(folders.values())) != len(folders) or len(set(homes.values())) != len(homes):
        raise ValueError("duplicate folder")
    if homes and homes.get("default") != str(dr.account_home() / ".codex"):
        raise ValueError("codex default home")
    area = {"enabled": True, "date": date, "agents": agents}
    for kind, field in QUOTA_INSTALL.items():
        if installs[kind]:
            area[field] = [{"label": label, "folder": folder} for label, folder in installs[kind].items()]
    if "Threshold" in values:
        value = values["Threshold"]
        if not re.fullmatch(r"[0-9]{1,2}", value) or not DEFAULT_QUOTA_THRESHOLD <= int(value) <= 95:
            raise ValueError("quota threshold")
        area["reserve"] = int(value)
    if "Weekly floor" in values:
        area["weekly_floors"] = _legacy_quota_floors(values["Weekly floor"], agents, _quota_homes(area))
    return area


def _quota_view(area):
    if not area.get("enabled"):
        return {}
    homes = _quota_homes(area)
    return {agent: {"configs": homes.get(agent, {"default": None})} for agent in area.get("agents", [])}


def quota_probe(snap=None, *, inventory=False, strict=False):
    """Selected installs. The former inventory-only view now returns the same configuration."""
    snap = snap if snap is not None else load(canonical_only=True)
    current, area = _area(snap, "quota_probe")
    if current == "settings":
        return _quota_view(area)
    if snap.source is not None:
        if strict and current in ("invalid", "unsupported"):
            raise ValueError("quota config invalid")
        return {}
    try:
        if isinstance(snap.error, FileNotFoundError):
            return {}
        if snap.error is not None:
            raise snap.error
        text = snap.host()
        if strict and len(re.findall(r"^## Quota probe\s*$", text, re.M)) > 1:
            raise ValueError("duplicate quota section")
        return _quota_view(_legacy_quota(text))
    except (OSError, ValueError, KeyError, UnicodeError):
        if strict:
            raise ValueError("quota config invalid") from None
        return {}


def quota_config(snap=None):
    """Selected installs with the quota probe runtime off switch."""
    if os.environ.get("FNL_QUOTA_PROBE", "").lower() == "off":
        return {}
    return quota_probe(snap)


def quota_doctor(snap):
    """Doctor's configured agents, including those in an incomplete legacy section."""
    if snap.source is None:
        if isinstance(snap.error, FileNotFoundError):
            return None
        if snap.error is not None:
            raise snap.error
        values = dict(re.findall(r"^- ([A-Za-z ]+): (.+?)\s*$", quota_section(snap.host()), re.M))
        if values.get("Quota probe") != "on":
            return None
        return [agent for agent in values.get("Agents", "").split(", ") if agent in QUOTA_AGENTS]
    inventory = quota_probe(snap, inventory=True)
    return list(inventory) if inventory else None


def quota_revision(snap):
    """The writer's quota change stamp, absent on a legacy or incomplete install."""
    current, area = _area(snap, "quota_probe")
    return area.get("changed") if current == "settings" else None


def quota_threshold(snap=None):
    """The machine's default threshold, also used for non-weekly windows."""
    snap = snap if snap is not None else load(canonical_only=True)
    current, area = _area(snap, "quota_probe")
    if current != "settings" and snap.source is None:
        try:
            area = _legacy_quota(snap.host())
        except (ValueError, KeyError):
            area = {}
    return (area or {}).get("reserve", DEFAULT_QUOTA_THRESHOLD)


def weekly_floors(snap=None, *, environment=True):
    """The configured weekly floors for the selected installs."""
    snap = snap if snap is not None else load(canonical_only=True)
    if not (quota_config(snap) if environment else quota_probe(snap)):
        return {}
    current, area = _area(snap, "quota_probe")
    if current == "settings":
        return dict(area.get("weekly_floors", {}))
    area = _legacy_quota(snap.host())
    floors = area.get("weekly_floors", {})
    return dict(floors) if set(floors) <= quota_installs(area) else {}


# ---------------------------------------------------------------------------------------------------------------
# Conversion (parts 4.3 and 8.1). This only builds bytes; preview/apply and the lock belong to the writer.

class _CannotConvert(ValueError):
    """An area cannot be represented without changing a view or losing prose."""


CONVERSION_HEADINGS = {heading: area for area, headings in AREAS.items() for heading in headings}
_ATX = re.compile(r"^ {0,3}(#{1,2})(?:[ \t]+(.*)|$)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_RETIRED_PROGRESS = re.compile(r"(?:- )?(?:Task file|Ledger project): .+")
# These legacy readers only stop at a level-two section.
_H2_ONLY = {"delegation", "agents", "reach", "delegate_environment", "review_posting", "reviews",
            "quota_probe", "heavy_jobs"}


def _heading(line):
    match = _ATX.fullmatch(line)
    if match:
        title = re.sub(r"[ \t]+#+[ \t]*$", "", (match[2] or "").rstrip(" \t"))
        return f"{match[1]} {title}"


def _conversion_spans(text, issues):
    """The literal spans of level-one and -two headings, without interpreting code or comment text as headings."""
    headings, fence, comment, offset = [], None, False, 0
    previous = None
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        heading = _heading(line)
        candidate = CONVERSION_HEADINGS.get(heading)
        hidden = fence is not None or comment
        marker = _FENCE.fullmatch(line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
        elif not comment and marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
            hidden = True
        else:
            # Follow comment delimiters in sequence even when several share a line.
            visible, cursor = [], 0
            for token in re.finditer(r"<!--|-->", line):
                if token[0] == "<!--" and not comment:
                    visible.append(line[cursor:token.start()])
                    comment = True
                elif token[0] == "-->" and comment:
                    cursor = token.end()
                    comment = False
            if not comment:
                visible.append(line[cursor:])
            clean = "".join(visible)
            visible_heading = _heading(clean)
            if visible_heading:
                headings.append((offset, offset + len(raw), visible_heading, line))
                area = CONVERSION_HEADINGS.get(visible_heading)
                if area and line.rstrip(" \t") != visible_heading:
                    issues[area] = "ambiguous"
            elif previous is not None and re.fullmatch(r" {0,3}(?:=+|-+)[ \t]*", clean):
                # Legacy readers do not recognize setext headings.
                headings.append((previous, offset + len(raw), "#", ""))
            previous = offset if clean.strip() and not visible_heading and not hidden else None
        if hidden:
            previous = None
            if candidate:
                issues[candidate] = "ambiguous"
        offset += len(raw)
    if fence is not None or comment:
        issues.setdefault("project_progress", "ambiguous")  # cannot append a visible marker
    spans = []
    seen = set()
    for index, (start, body, heading, line) in enumerate(headings):
        area = CONVERSION_HEADINGS.get(heading)
        if area is None:
            continue
        if heading in seen:
            issues.setdefault(area, "rejected")
        seen.add(heading)
        if index + 1 < len(headings):
            end, _, next_heading, next_line = headings[index + 1]
            if not re.match(r"^#{1,2} ", next_line) or (area in _H2_ONLY and not next_heading.startswith("## ")):
                issues.setdefault(area, "ambiguous")
        else:
            end = len(text)
        # A fence, a comment or other text no parser owns is authored content, not disposable bytes.
        if any(_FENCE.fullmatch(row) or "<!--" in row or "-->" in row for row in text[body:end].splitlines()):
            issues.setdefault(area, "ambiguous")
        spans.append((start, body, end, heading, area))
    return spans


def _known_rows(lines, pattern):
    if any(not pattern.match(line) for line in lines):
        raise _CannotConvert("ambiguous")


def _table_rows(lines):
    tables = []
    for line in lines:
        if not line.strip().startswith("|"):
            raise _CannotConvert("ambiguous")
        tables.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return tables


def _table_separator(cells):
    return all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def _convert_agents(text, lines):
    entries, names = [], []
    for line in lines:
        match = re.fullmatch(r"Coordinator: (.+)", line.strip())
        (names if match else entries).append(match[1].strip() if match else line)
    own = _legacy_coordinator(text)
    if len(names) > 1 or (names and own != AGENT_NAMES.get(names[0])):
        raise _CannotConvert("views")
    inventory = {}
    for cells in _table_rows(entries):
        if _table_separator(cells) or cells == ["Agent", "Present", "Version", "Allowed models (confirmed by user)", "Checked"]:
            continue
        name = AGENT_NAMES.get(cells[0])
        if not name:
            raise _CannotConvert("ambiguous")
        if len(cells) != 5 or name in inventory or cells[1] not in {"yes", "no", "unverified"}:
            raise _CannotConvert("views")
        inventory[name] = dict(zip(("present", "version", "allowed_models", "checked"), cells[1:]))
    if _legacy_machine_families(text) != (set(inventory), {name for name, row in inventory.items() if row["present"] == "yes"}):
        raise _CannotConvert("views")
    return {**({"coordinator": own} if names else {}), **({"inventory": inventory} if inventory else {})}


def _convert_reach(text, lines):
    rows = _table_rows(lines)
    if not rows or (rows[0][0] != "Coordinator"):
        return {}
    columns = [AGENT_NAMES.get(cell) for cell in rows[0][1:]]
    found = {}
    for row in rows[1:]:
        if _table_separator(row):
            continue
        family = AGENT_NAMES.get(row[0])
        if family is None or len(row) != len(columns) + 1:
            raise _CannotConvert("ambiguous")
        for key, cell in zip(columns, row[1:]):
            if not key:
                raise _CannotConvert("ambiguous")
            entry = found.setdefault(family, {})
            if key in entry and entry[key] != cell:
                raise _CannotConvert("views")
            entry[key] = cell
    for family, row in found.items():
        if _legacy_unreachable(text, family)[1] != {key for key, cell in row.items() if re.match(r"no\b", cell.lower())}:
            raise _CannotConvert("views")
    return found


_POSTING_ROW = re.compile(r"- (claude|codex|antigravity|zcode): (yes|no|unverified) \(checked ([0-9]{4}-[0-9]{2}-[0-9]{2})\)")
_POSTING_SUMMARY = re.compile(r"- (claude|codex|antigravity): (yes|no|unverified)\b")


def _convert_posting(text, lines, today):
    _known_rows(lines, re.compile(r"- (claude|codex|antigravity|zcode):"))
    strict = _legacy_read_posting(text, today)
    loose = [match.groups() for line in lines if (match := _POSTING_SUMMARY.match(line))]
    if loose != [(agent, word) for agent, word in strict.items() if agent != "zcode"]:
        raise _CannotConvert("views")
    if lines and not strict:
        raise _CannotConvert("rejected")
    visible = _legacy_review_section(text, "Review posting") or []
    return {match[1]: {"state": match[2], "checked": match[3]}
            for line in visible if (match := _POSTING_ROW.fullmatch(line))}


def _convert_reviews(text, lines, today):
    keys = {**REVIEW_KEYS, "Same-family security fallback": "same_family_security_fallback",
            "Auto-merge": "auto_merge"}
    _known_rows(lines, re.compile(r"- (?:" + "|".join(keys) + r"):"))
    values, locations = _legacy_review_settings(text)
    found = {keys[key]: values[key] for key in locations}
    for key, pattern in (("Same-family security fallback", SECURITY_FALLBACK), ("Auto-merge", AUTO_MERGE)):
        visible = _legacy_review_section(text, "Reviews", 30) or []
        present = [line for line in visible if line.startswith(f"- {key}:")]
        if len(present) == 1 and (match := pattern.fullmatch(present[0].rstrip())):
            try:
                _date(match[2], today, not_future=True)
            except Refused:
                continue
            found[keys[key]] = {"value": match[1], "date": match[2]}
    return found


def _convert_heavy(text, lines):
    prefixes = "|".join((*HEAVY_KEYS, *LOAD_GUARD_KEYS, "Heavy-job gate", "Heavy command"))
    _known_rows([line.strip() for line in lines], re.compile(r"(?:- )?(?:" + prefixes + r"):"))
    values, locations = _legacy_heavy_limits(text)
    gate, commands = _legacy_gate_on(text)
    if not commands and any(line.strip().removeprefix("- ").startswith("Heavy command:") for line in lines):
        raise _CannotConvert("rejected")
    found = {}
    if locations:
        found["limits"] = {key: values[key] for key in locations}
    if commands or any(line.strip().removeprefix("- ").startswith("Heavy-job gate:") for line in lines):
        found["gate"] = {"enabled": gate, **({"commands": commands} if commands else {})}
    guard, where = _legacy_load_guard(text)
    if guard:
        _, entries = _legacy_heavy_jobs_section(text)
        minutes = next((float(row.split(":", 1)[1]) for row in entries.values()
                        if row.startswith("- Load guard minutes:")), None)
        found["load_guard"] = {"enabled": True, **({"limit": guard[0]} if guard[0] is not None else {}),
                               **({"minutes": minutes} if minutes is not None else {})}
    elif where:
        found["load_guard"] = {"enabled": False}
    return found


def _convert_quota(text, lines, today):
    _known_rows(lines, re.compile(r"- (?:Quota probe|Date|Agents|Weekly floor|Threshold|Claude config|Codex home|"
                                  r"(?:Executable|Resolved digest|Resolved|Interpreter) (?:agy|claude|codex)):"))
    area = _legacy_quota(text)
    if not area.get("enabled"):
        if lines and not area:
            raise _CannotConvert("rejected")
        # The off-state legacy getter ignores the payload. Keep a recorded date when valid.
        for line in lines:
            if line.startswith("- Date: "):
                try:
                    area["date"] = _date(line[len("- Date: "):], today).isoformat()
                except Refused:
                    pass
        return area
    if set(area.get("weekly_floors", {})) - quota_installs(area):
        raise _CannotConvert("views")
    return area


def _convert_sandbox(text, lines, today):
    _known_rows(lines, re.compile(r"- (?:Shared sandbox|srt|Network|Extra writable|Extra read-denied|Antigravity desktop):"))
    values = _legacy_sandbox_rows(text)
    view = _legacy_sandbox(text)
    if view is None:
        if values.get("Shared sandbox") == "off":
            return {"enabled": False}
        raise _CannotConvert("rejected")
    area = {"enabled": True, "srt": {"path": str(view["srt"]), "version": view["version"]}}
    if values["Shared sandbox"] != "on":
        area["date"] = _date(values["Shared sandbox"][4:-1], today).isoformat()
    for name, source, target in (("Network", "hosts", "network"), ("Antigravity desktop", "desktop", "antigravity_desktop"),
                                 ("Extra writable", "writable", "extra_writable"),
                                 ("Extra read-denied", "read_denied", "extra_read_denied")):
        if name in values:
            area[target] = view[source]
    return area


def _convert_area(area, heading, text, body, today):
    lines = [line for line in body.splitlines() if line.strip()]
    if area == "delegation":
        key, allowed = next(({"delegation_mode": "mode"}.get(key, key), allowed)
                            for key, (title, _, allowed) in DELEGATION_SETTINGS.items() if heading[3:] == title)
        local = body.strip()
        if local and local not in allowed:
            raise _CannotConvert("ambiguous")
        if _delegation_raw(text, heading[3:]) != local:
            raise _CannotConvert("ambiguous")
        return {key: local} if local else {}
    if area == "agents":
        return _convert_agents(text, lines)
    if area == "reach":
        return _convert_reach(text, lines)
    if area == "delegate_environment":
        _known_rows(lines, re.compile(r"- (?:claude|codex|antigravity|zcode):"))
        return _legacy_delegate_environment(text)
    if area == "review_posting":
        return _convert_posting(text, lines, today)
    if area == "reviews":
        return _convert_reviews(text, lines, today)
    if area == "quota_probe":
        return _convert_quota(text, lines, today)
    if area == "heavy_jobs":
        return _convert_heavy(text, lines)
    if area == "sandbox":
        return _convert_sandbox(text, lines, today)
    if area == "afk":
        _known_rows(lines, re.compile(r"- (?:" + "|".join(map(re.escape, (*AFK_KEYS, *sorted(AFK_RETIRED)))) + r"):"))
        stored, notices = _legacy_afk(text)
        result = {key: stored[name].split(", ") if key == "hosts" else stored[name]
                  for name, key in AFK_KEYS.items() if name in stored}
        if notices:
            result["notices"] = [next(word for word, message in AFK_NOTICE_TEXT.items() if message == notice)
                                 for notice in notices]
        return result
    if area == "agent_snapshot":
        _known_rows(lines, re.compile(r"- Snapshot:"))
        on = _legacy_snapshot_old_fence(text)
        if on != _legacy_snapshot_pause(text):
            raise _CannotConvert("views")
        return {"enabled": on} if lines else {}
    if area == "project_progress":
        _known_rows([line for line in lines if not _RETIRED_PROGRESS.fullmatch(line)],
                    re.compile(r"(?:- )?Project progress:"))
        return {"enabled": _legacy_progress(text) is not None}
    if area == "compaction_stop":
        for row in lines:
            if not row.startswith(NUDGE_BANDS_KEY):
                _known_rows([row.strip()], re.compile(r"(?:- )?(?:Enabled|Limit bytes):"))
        limit = _legacy_compaction_stop(text)
        rows = [row for row in lines if row.startswith(NUDGE_BANDS_KEY)]
        bands = _legacy_nudge_bands("## Compaction stop\n" + body) if rows else None
        if bands != _legacy_nudge_bands(text):
            raise _CannotConvert("ambiguous")
        result = {"enabled": True, "limit_bytes": limit} if limit is not None else (
            {"enabled": False} if len(rows) < len(lines) else {})
        if bands is not None:
            result["nudge_bands"] = list(bands)
        return result
    if area == "setup_features":
        _known_rows(lines, re.compile(r"- (?:" + "|".join((*SETUP_FEATURES, *FEATURE_ALIASES)) + r"):"))
        declined = _legacy_setup_features(text)
        if declined is None:
            raise _CannotConvert("rejected")
        return {"declined": declined} if lines else {}
    if area == "instruction_check":
        _known_rows(lines, re.compile(r"- Instruction check:"))
        if not lines:
            return {}
        result = {"enabled": _legacy_instruction_check(text)}
        if len(lines) == 1 and (match := re.fullmatch(r"- Instruction check: (?:on|off) \(([0-9-]{10})\)", lines[0])):
            try:
                result["date"] = _date(match[1], today).isoformat()
            except Refused:
                pass
        return result
    raise AssertionError("unmapped conversion area")


def build_conversion(host_raw, today, *, coinciding_root=False):
    """Build (settings.json, host.md) bytes or raise one class-only line per refused area.

    The caller supplies the date and the E6 root decision. No filesystem changes, runtime overrides or clock reads.
    """
    if coinciding_root:
        raise ValueError("not converted: data root inside a repository")
    if len(host_raw) > MAX_BYTES:
        # Name only the areas present in the bounded inspection; never parse an oversized file's values.
        sample = host_raw[:MAX_BYTES].decode("utf-8", errors="replace")
        areas = {CONVERSION_HEADINGS[heading] for line in sample.splitlines()
                 if (heading := _heading(line)) in CONVERSION_HEADINGS} or {"project_progress"}
        raise ValueError("\n".join(f"not converted: {area} size" for area in AREAS if area in areas))
    try:
        text = host_raw.decode("utf-8")
    except UnicodeError:
        raise ValueError("not converted: project_progress rejected") from None
    issues = {}
    spans = _conversion_spans(text, issues)
    if has_marker(text):
        issues.setdefault("project_progress", "ambiguous")
    if _legacy_snapshot_old_fence(text) != _legacy_snapshot_pause(text):
        issues["agent_snapshot"] = "views"
    date = today.isoformat()
    data = {"schema": SCHEMA, "converted": date}
    for _, body, end, heading, area in spans:
        if area in issues:
            continue
        try:
            value = _convert_area(area, heading, text, text[body:end], today)
            if area in data:  # three legacy headings form the single delegation area
                value = {**data[area], **value}
            CHECKS[area](value, today)
            data[area] = value
        except _CannotConvert as error:
            issues[area] = str(error)
        except (ValueError, KeyError, OverflowError):
            issues[area] = "rejected"
    if "project_progress" not in issues and "project_progress" not in data:
        try:
            data["project_progress"] = {"enabled": _legacy_progress(text) is not None}
        except ValueError:
            issues["project_progress"] = "ambiguous"
    if issues:
        raise ValueError("\n".join(f"not converted: {area} {issues[area]}" for area in AREAS if area in issues))

    def encode(value):
        return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")

    stored = encode(data)
    if len(stored) > MAX_BYTES:
        cumulative = {"schema": SCHEMA, "converted": date}
        too_large = []
        for area in (key for key in data if key in AREAS):
            candidate = {**cumulative, area: data[area]}
            if len(encode(candidate)) > MAX_BYTES:
                too_large.append(f"not converted: {area} size")
            else:
                cumulative = candidate
        raise ValueError("\n".join(too_large))
    check(stored, today=today)

    newline = "\r\n" if "\r\n" in text else "\n"
    marker = newline.join((MARKER_HEADING, "", MARKER_LINE.format(date=date), ""))
    if not spans:
        separator = "" if not text or text.endswith(newline * 2) else newline if text.endswith(newline) else newline * 2
        return stored, (text + separator + marker).encode("utf-8")
    previous, chunks = 0, []
    for index, (start, body, end, _, area) in enumerate(spans):
        chunks.append(text[previous:start])
        # These retired global lines are explicitly outside the move (part 3).
        if area == "project_progress":
            retired = [line for line in text[body:end].splitlines(keepends=True)
                       if _RETIRED_PROGRESS.fullmatch(line.rstrip("\r\n"))]
            if retired:
                chunk = "".join(retired)
                chunks.append(chunk + (newline if chunk.endswith(("\r", "\n")) else newline * 2))
        if index == 0:
            marker_index = len(chunks)
            chunks.append(marker)
        previous = end
    chunks.append(text[previous:])
    if any(chunks[marker_index + 1:]):
        chunks[marker_index] += newline
    return stored, "".join(chunks).encode("utf-8")
