#!/usr/bin/env python3
"""Opt-in, bounded usage reads. Provider output is never persisted verbatim."""

import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import math
from decimal import Decimal, ROUND_FLOOR
import os
try:
    import pwd
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import settings as machine_settings

LIMIT = 65536
TIMEOUT = 30
MIN_AGE = 15 * 60
MODELS_AGE = timedelta(minutes=30)
MAX_INSTALLS = 4
# At most four sequential commands per family, plus bounded parsing and publication.
MARKER_AGE = MAX_INSTALLS * TIMEOUT + 30
CLAUDE_MARKER_AGE = 3 * MAX_INSTALLS * TIMEOUT + 30
RENEWAL_AGE = timedelta(minutes=30)
NO_LIMITS_STORED = timedelta(days=7)  # a `no-limits` record's `retry_after` is its reply's time plus this
NO_LIMITS_AGE = timedelta(hours=24)  # and it is read again this long after the reply
SUBSCRIPTION = re.compile(r"\byour subscription\b", re.I)  # not an API answer such as "only for subscription plans"
USAGE_LINE_ERRORS = {"line", "zone", "hour", "date", "missing line", "reset beyond window"}
CLAUDE_TEST_PROMPT = "Reply with OK."
SOURCES = {"agy": "agy-usage", "claude": "claude-usage", "codex": "codex-rate-limits"}
SESSION = "session"  # the source of a Codex reading taken from session files (docs/specs/quota-sources.md)
SESSION_FILE = re.compile(r"rollout-.*\.jsonl", re.S)
SESSION_FILES = 3
SESSION_CHANGED = 5 * 3600
SESSION_TAIL = 256 * 1024
LEDGER_LIMIT = 16 * 1024 * 1024  # as parallel_slots.py
RESET_DRIFT = timedelta(minutes=10)
NAMES = {"agy": {"gemini", "argon", "claude-gpt", "other"},
         "claude": {"session", "week-all", "week-model", "other"}, "codex": {"codex"}}
LABEL = re.compile(r"[a-z0-9-]{1,20}")
HOMEBREW_PREFIX = Path("/opt/homebrew")
ADMIN_GID = 80
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


class ShapeError(ValueError):
    pass


class PromptError(ShapeError):
    pass


class NoLimitsError(ShapeError):
    """A valid reply without usage lines; its reason is `subscription` when it names one, else `no-limits`."""


def now():
    return datetime.now(timezone.utc)


def stamp(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def timestamp(value):
    if not isinstance(value, str):
        raise ShapeError("timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ShapeError("utc required")
    return parsed


def number(value, maximum=1):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise ShapeError("fraction")
    return value


def remaining(used):
    """The remaining fraction for a used percent, computed in decimal so 90% used is stored as exactly 0.1, not as
    the 0.09999999999999998 that float subtraction gives; every threshold then compares the raw stored fraction."""
    return float((100 - Decimal(repr(number(used, 100)))) / 100)


def repeated_window(windows):
    """Whether a Codex reading repeats a known window. Durations other than 5 hours and a week are all stored as
    `unknown`, so distinct ones can share that name; the parser and the cache reader both use this rule (the reader
    also holds a Codex reading to the parser's two windows, primary and secondary)."""
    known = [window for window in windows if window != "unknown"]
    return len(known) != len(set(known))


def group(name, window, fraction, reset):
    if window not in {"5h", "weekly", "unknown"}:
        raise ShapeError("window")
    return {"name": name, "window": window, "remaining_fraction": number(fraction),
            "reset_time": stamp(timestamp(reset))}


def reset_within_window(pool, measured):
    window = timedelta(hours=5) if pool["window"] == "5h" else timedelta(days=7)
    return timestamp(pool["reset_time"]) - measured <= window + timedelta(minutes=15)


def bounded_resets(groups, measured):
    measured = measured or now()
    if not all(reset_within_window(pool, measured) for pool in groups):
        raise ShapeError("reset beyond window")
    return groups


def parse_agy(data, measured=None):
    groups = data["command"]["data"]["groups"]
    if data.get("status") != "SUCCESS" or not isinstance(groups, list) or not groups:
        raise ShapeError("groups")
    result = []
    names = {"Gemini Models": "gemini", "Gemini 4 Argon": "argon", "Claude and GPT models": "claude-gpt"}
    for pool in groups:
        if not isinstance(pool["name"], str) or not isinstance(pool["buckets"], list) or not pool["buckets"]:
            raise ShapeError("pool")
        for bucket in pool["buckets"]:
            if bucket["window"] not in {"5h", "weekly"}:
                raise ShapeError("window")
            if "disabled" in bucket:
                # A window that does not apply now (the 5-hour limit while the weekly one is spent) comes as
                # `"disabled": true` with no reset: skip it, record no pool, never evidence either way.
                if bucket["disabled"] is not True:
                    raise ShapeError("disabled")
                continue
            fraction = bucket["remaining_fraction"]
            # Antigravity omits the reset for unused windows of either length.
            if "reset_time" not in bucket and type(fraction) in (int, float) and fraction == 1:
                continue
            result.append(group(names.get(pool["name"], "other"), bucket["window"],
                                fraction, bucket["reset_time"]))
    if not result:
        raise ShapeError("groups")
    return bounded_resets(result, measured)


CLAUDE_LINE = re.compile(
    r"Current (session|week \(([^()\r\n]+)\)): ([0-9]+(?:\.[0-9]+)?)% used"
    r"(?: · (?:day [1-7] of 7|(?:[0-5]h|(?:[0-4]h )?[0-5]?[0-9]m) of 5h))? · resets "
    r"([A-Z][a-z]{2}) ([0-9]{1,2})(?:, ([0-9]{4}))? at ([0-9]{1,2})(?::([0-9]{2}))?(am|pm) "
    r"\(([A-Za-z_]+(?:/[A-Za-z0-9_+-]+)*)\)")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def parse_claude(data, measured=None):
    measured = measured or now()
    for field in ("num_turns", "total_cost_usd"):
        value = data[field]
        number(value, float("inf"))
        if value:
            raise PromptError("prompt")
    if data.get("is_error") is not False or data.get("subtype") != "success" or data.get("type") != "result":
        raise ShapeError("result")
    result, unused = [], 0
    for line in data["result"].splitlines():
        if not line.startswith("Current "):
            continue
        if line == "Current session: 0% used":
            unused += 1
            continue
        match = CLAUDE_LINE.fullmatch(line)
        if not match:
            raise ShapeError("line")
        period, family, used, month, day, printed_year, hour, minute, half, zone = match.groups()
        try:
            zone = ZoneInfo(zone)
        except (KeyError, ValueError, OSError) as error:  # unknown key or no time zone database
            raise ShapeError("zone") from error
        hour = int(hour)
        if not 1 <= hour <= 12:
            raise ShapeError("hour")
        hour = hour % 12 + (12 if half == "pm" else 0)
        local = measured.astimezone(zone)
        dates = []
        for year in (int(printed_year),) if printed_year else range(local.year, local.year + 5):
            try:
                candidate = datetime(year, MONTHS.index(month) + 1, int(day), hour, int(minute or 0), tzinfo=zone)
                if candidate.astimezone(timezone.utc) >= measured:
                    dates.append(candidate)
            except ValueError:
                continue
        if not dates:
            raise ShapeError("date")
        name = "session" if period == "session" else "week-all" if family == "all models" else "week-model"
        result.append(group(name, "5h" if name == "session" else "weekly",
                            remaining(float(used)), stamp(min(dates))))
    if not result and not unused:
        raise NoLimitsError("subscription" if SUBSCRIPTION.search(data["result"]) else "no-limits")
    names = [item["name"] for item in result]
    if names.count("session") + unused > 1 or names.count("week-all") != 1 or names.count("week-model") < 1:
        raise ShapeError("missing line")
    return bounded_resets(result, measured)


def parse_codex(data, measured=None):
    limits = data["result"]["rateLimits"]
    if not isinstance(limits["primary"], dict):
        raise ShapeError("primary")
    result = []
    for bucket in (limits["primary"], limits.get("secondary")):
        if bucket is None:
            continue
        minutes = bucket["windowDurationMins"]
        if type(minutes) is not int or minutes <= 0:
            raise ShapeError("window")
        epoch = number(bucket["resetsAt"], 253402300799)
        result.append(group("codex", {300: "5h", 10080: "weekly"}.get(minutes, "unknown"),
                            remaining(bucket["usedPercent"]),
                            stamp(datetime.fromtimestamp(epoch, timezone.utc))))
    if repeated_window([item["window"] for item in result]):
        raise ShapeError("repeated window")
    return bounded_resets(result, measured)


def feed_on():
    return os.environ.get("FNL_QUOTA_FEED", "").lower() != "off"


def session_folder(name, parent=None):
    """An open descriptor of a folder that the user owns and nobody else can write."""
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        os.close(fd)
        raise ValueError("unsafe session folder")
    return fd


def session_tail(folder, name):
    """The complete lines in the last SESSION_TAIL bytes of one checked session file."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o022):
            raise ValueError("unsafe session file")
        start, data = max(0, info.st_size - SESSION_TAIL), bytearray()
        while len(data) < SESSION_TAIL:
            chunk = os.pread(fd, SESSION_TAIL - len(data), start + len(data))
            if not chunk:
                break
            data.extend(chunk)
    finally:
        os.close(fd)
    lines = bytes(data).split(b"\n")[:-1]  # the last piece is empty or still being written
    return lines[1:] if start else lines


def session_tails(home, current):
    """The tails of the newest session files of one Codex home; any failed check raises."""
    checked_path(home, directory=True)
    folders = [session_folder(home)]
    try:
        folders.append(session_folder("sessions", folders[0]))
        root, found = folders[1], []
        for day in {moment.astimezone(zone).strftime("%Y/%m/%d") for zone in (None, timezone.utc)
                    for moment in (current, current - timedelta(days=1))}:
            folder = root
            try:
                for part in day.split("/"):
                    folder = session_folder(part, folder)
                    folders.append(folder)
            except FileNotFoundError:
                continue
            for name in os.listdir(folder):
                if SESSION_FILE.fullmatch(name):
                    changed = os.stat(name, dir_fd=folder, follow_symlinks=False).st_mtime
                    if changed >= current.timestamp() - SESSION_CHANGED:
                        found.append((changed, name, folder))
        return [session_tail(folder, name) for _, name, folder in sorted(found, reverse=True)[:SESSION_FILES]]
    finally:
        for fd in folders:
            os.close(fd)


def session_limits(lines):
    """(time, reply in the program's shape) of the newest `token_count` line with limits, or None without one."""
    for line in reversed(lines):
        if b'"token_count"' not in line:
            continue
        if len(line) > LIMIT:
            raise ShapeError("line")
        data = json.loads(line, object_pairs_hook=unique_keys)
        payload = data["payload"]
        if data["type"] != "event_msg" or payload["type"] != "token_count" or payload.get("rate_limits") is None:
            continue
        limits = payload["rate_limits"]
        if limits["limit_id"] != "codex":  # another limit's numbers never stand for the plan's
            raise ShapeError("limit")
        buckets = {name: bucket and {"usedPercent": bucket["used_percent"], "windowDurationMins": bucket["window_minutes"],
                                     "resetsAt": bucket["resets_at"]}
                   for name in ("primary", "secondary") for bucket in (limits.get(name),)}
        return timestamp(data["timestamp"]), {"result": {"rateLimits": buckets}}
    return None


def session_reading(entry, label):
    """One Codex install's reading from its own session files, or None: any failed check gives no reading."""
    try:
        home = install_folder("codex", entry, label) or str(dr.account_home() / ".codex")
        found = [limits for lines in session_tails(home, now()) if (limits := session_limits(lines))]
        if not found:
            return None
        measured, reply = max(found, key=lambda item: item[0])
        reading = {"measured": stamp(measured), "source": SESSION, "groups": parse_codex(reply, measured)}
        return reading if fresh(reading, now()) else None  # a future time or a passed reset is no reading
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return None


def program_reading(entry):
    """The last reading that the program itself gave: the only kind that is fallback evidence."""
    return entry.get("probe") if entry and entry.get("source") == SESSION else entry


def resets_differ(reading, probe, current):
    """Whether a live group of the last program reading has no group in `reading` with nearly the same reset."""
    return any(not any((g["name"], g["window"]) == (live["name"], live["window"])
                       and abs(timestamp(g["reset_time"]) - timestamp(live["reset_time"])) <= RESET_DRIFT
                       for g in reading["groups"])
               for live in probe["groups"] if timestamp(live["reset_time"]) > current)


def stale_start(record, current):
    """The ledger's own rule (`parallel_slots._stale`): past its budget plus a third, at least 10 minutes. A start
    without a usable budget or time is never stale."""
    budget, started = record.get("budget_min"), record.get("ts")
    if type(budget) is not int or budget <= 0:
        return False
    try:
        minutes = (current - datetime.fromisoformat(started)).total_seconds() / 60
    except (ValueError, TypeError):  # also a time without a zone
        return False
    return minutes > max(budget * 4 / 3, budget + 10)


# Every event `ledger.py` and the away hooks write. Another one could be a dispatch this version cannot read.
LEDGER_EVENTS = {"start", "finish", "ended", "bind", "keep", "decision", "question_denied", "decision_review"}


def codex_dispatches(current):
    """One read of the ledger: ({Codex install: ids of all its starts}, the installs with an open dispatch). None when
    it cannot be read or one of its lines is damaged: an unknown event, or a start with an unusable id, agent, install
    or budget. No ledger, no dispatch."""
    try:
        raw = dr.read_data("ledger.jsonl", LEDGER_LIMIT)
    except FileNotFoundError:
        return {}, set()
    except (OSError, ValueError):
        return None
    try:
        starts, live, finished = {}, [], set()
        for line in raw.decode("utf-8").split("\n"):
            if not line.strip():
                continue
            record = json.loads(line, object_pairs_hook=unique_keys)
            event = record["event"]
            if event not in LEDGER_EVENTS or event in ("start", "finish") and not isinstance(record["id"], str):
                return None
            if event == "finish":
                finished.add(record["id"])
            elif event == "start":
                agent, install = record["agent"], record.get("install")
                if not isinstance(agent, str) or not (install is None or isinstance(install, str)):
                    return None
                stale = stale_start(record, current)
                if agent == "codex":
                    starts.setdefault(install or "codex", set()).add(record["id"])
                    if not stale:
                        live.append((record["id"], install or "codex"))
        return starts, {install for ident, install in live if ident not in finished}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return None


def idle_starts(label):
    """The ids of all dispatches of this Codex install, finished and stale ones too, in the ledger read now. None when
    one is open or the ledger is unknown."""
    found, install = codex_dispatches(now()), "codex" if label == "default" else "codex" + label
    return None if found is None or install in found[1] else found[0].get(install, set())


def use_sessions(folder, configs, cache, max_age=MIN_AGE):
    """Fill overdue Codex readings from session files and return the labels served. The caller holds the state lock.

    A delegated run can write its install's session folder, so an install with an open dispatch gives no reading. The
    ledger is read before and after each install's files, and both reads must show the same starts: `ledger.py start`
    records a dispatch before its run launches and the ledger only grows, so a run that started in between shows even
    when it has finished."""
    served = set()
    entry = configs.get("codex")
    if entry is None or not feed_on():
        return served
    for label in entry["configs"]:
        saved = cache.get("codex", {}).get(label)
        if saved and not overdue(saved, now(), max_age):
            continue
        starts = idle_starts(label)
        if starts is None:
            continue
        reading = session_reading(entry, label)
        if (reading is None or idle_starts(label) != starts or overdue(reading, now(), max_age)
                or saved and timestamp(reading["measured"]) <= timestamp(saved["measured"])):
            continue
        probe = program_reading(saved)
        if probe:
            if resets_differ(reading, probe, now()):
                continue
            reading["probe"] = probe
        cache.setdefault("codex", {})[label] = reading
        served.add(label)
    if served:
        # A cache without backoff records makes the next program run wait, so both files are written.
        write_json(folder, "backoff.json", backoff(folder, configs, now()))
        write_json(folder, "quota.json", cache)
    return served


def refresh_status():
    """`status` looks at the session files too. It starts no program and fails silently."""
    from run_env import worker_mode
    try:
        if worker_mode() or not feed_on() or "codex" not in config():
            return
        with state_folder(create=True, writer=True) as folder:
            configs = {"codex": config()["codex"]}
            cache = prune(read_cache(folder, repair=True), "codex", configs["codex"]["configs"])
            use_sessions(folder, configs, cache)
    except (OSError, ValueError, TypeError, KeyError):
        pass


def parse(agent, raw, measured=None):
    try:
        data = json.loads(raw)
        result = {"agy": parse_agy, "claude": parse_claude, "codex": parse_codex}[agent](data, measured)
        if len(result) > 64:
            raise ShapeError("groups")
        return result
    except (PromptError, NoLimitsError, ShapeError):
        raise  # a ShapeError keeps its own fixed reason word
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        raise ShapeError("parse") from error


def section(text):
    """Legacy section of supplied Markdown, also used when preparing a host.md write."""
    return machine_settings.quota_section(text)


def config(snap=None):
    return machine_settings.quota_config(snap)


def canonical_config(*, inventory=False, strict=False, snap=None):
    """Selected installs for probes, routing and display."""
    return machine_settings.quota_probe(snap, inventory=inventory, strict=strict)


FLOOR = re.compile(r"(claude|codex|agy)/([A-Za-z0-9_-]{1,32})=([0-9]{1,2})")


def parse_floors(value, agents, folders, homes=None):
    """{"<family>/<label>": percent} from a `Weekly floor` value such as `claude/work=15, codex/default=20`.

    Each install names a recorded agent (a Claude label from `Claude config`, `default` for the others) once, with a
    whole percent of weekly quota remaining from 5 to 95: below it the install counts as out of quota for routing."""
    floors = {}
    for item in value.split(", "):
        match = FLOOR.fullmatch(item)
        if not match:
            raise ValueError("weekly floor")
        family, label, percent = match[1], match[2], int(match[3])
        known = folders if family == "claude" else homes if family == "codex" and homes else {"default": None}
        if family not in agents or label not in known or not DEFAULT_THRESHOLD <= percent <= 95 or f"{family}/{label}" in floors:
            raise ValueError("weekly floor")
        floors[f"{family}/{label}"] = percent
    return floors


def weekly_floors(snap=None, *, environment=True):
    return machine_settings.weekly_floors(snap, environment=environment)


def in_homebrew(path):
    path = Path(path)
    return path == HOMEBREW_PREFIX or HOMEBREW_PREFIX in path.parents


class ProgramRefused(ValueError):
    """A fixed reason safe to report without disclosing the executable path."""


def brew_links(path):
    """Check each component and link hop inside the Homebrew prefix."""
    path = Path(path)
    if not in_homebrew(path):
        raise ProgramRefused("outside homebrew")
    current = HOMEBREW_PREFIX
    pending = list(path.relative_to(current).parts)
    links = 0
    while True:
        info = current.lstat()
        if info.st_uid != os.getuid():
            raise ProgramRefused("homebrew owner")
        if stat.S_ISLNK(info.st_mode):
            links += 1
            target = Path(os.readlink(current))
            if current == HOMEBREW_PREFIX or links > 40:
                raise ProgramRefused("homebrew symlink")
            if target.is_absolute():
                if not in_homebrew(target):
                    raise ProgramRefused("outside homebrew")
                current = HOMEBREW_PREFIX
                target = target.relative_to(current)
            else:
                current = current.parent
            pending[:0] = target.parts
            continue
        if info.st_mode & 0o002 or (info.st_mode & 0o020 and info.st_gid != ADMIN_GID):
            raise ProgramRefused("homebrew mode")
        if not pending:
            return
        if current != HOMEBREW_PREFIX and os.path.lexists(current / ".git"):
            raise ProgramRefused("repository")
        part = pending.pop(0)
        if part == "..":
            if current == HOMEBREW_PREFIX:
                raise ProgramRefused("outside homebrew")
            current = current.parent
        else:
            current /= part


def path_permissions(info, path, *, directory=False):
    if in_homebrew(path) and not directory:
        return (info.st_uid == os.getuid() and not info.st_mode & 0o002
                and (not info.st_mode & 0o020 or info.st_gid == ADMIN_GID))
    return info.st_uid in ({os.getuid()} if directory else {0, os.getuid()}) and not info.st_mode & 0o022


def checked_path(value, *, directory=False, owner=False):
    """No-follow component walk, with the single numeric-gid Homebrew exception."""
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("absolute path required")
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        walked = Path(path.anchor)
        for index, part in enumerate(path.parts[1:]):
            info = os.fstat(fd)
            if not path_permissions(info, walked, directory=directory and in_homebrew(walked)):
                raise ValueError("unsafe ancestor")
            try:
                os.stat(".git", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                if directory or walked != HOMEBREW_PREFIX:
                    raise ValueError("repository")
            last = index == len(path.parts) - 2
            child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK |
                            (os.O_DIRECTORY if directory or not last else 0), dir_fd=fd)
            os.close(fd)
            fd = child
            walked /= part
        info = os.fstat(fd)
        if owner and info.st_uid != os.getuid():
            raise ProgramRefused("owner")
        if not path_permissions(info, path, directory=directory):
            if owner:
                raise ProgramRefused("mode")
            raise ValueError("unsafe owner or mode")
        if directory:
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("folder")
            try:
                os.stat(".git", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ValueError("repository")
            return None
        if not stat.S_ISREG(info.st_mode) or not info.st_mode & 0o111:
            raise ValueError("executable")
        return os.read(fd, 512).split(b"\n", 1)[0]
    finally:
        os.close(fd)


def excluded(path):
    path = Path(path)
    roots = [Path(p).resolve() for p in ("/tmp", "/var/tmp", "/var/folders")]
    roots += [dr.account_home() / "Downloads", dr.account_home() / "tmp"]
    root = dr.consent_root()
    if root is not None:
        roots.append(root / "tmp")
    if any(path == base or base in path.parents for base in roots) or any(p.lower() == "downloads" for p in path.parts):
        raise ValueError("temporary or downloads path")


def has_line_break(value):
    return any(char in "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029" for char in value)


def program_file(path, *, homebrew=False, owner=False):
    """Check a PATH entry and return the resolved file and its first line."""
    lexical = Path(path)
    if homebrew:
        brew_links(lexical)
    resolved = lexical.resolve(strict=True)
    if homebrew or in_homebrew(resolved):
        brew_links(resolved)
    for candidate in (lexical, resolved):
        if any(os.path.lexists(parent / ".git") and parent != HOMEBREW_PREFIX
               for parent in candidate.parents):
            raise ProgramRefused("repository")
    if owner and any(candidate.lstat().st_uid != os.getuid() for candidate in (lexical, resolved)):
        raise ProgramRefused("owner")
    for candidate in (lexical, resolved):
        try:
            excluded(candidate)
        except ValueError as error:
            raise ProgramRefused("excluded folder") from error
    try:
        first = checked_path(str(resolved), owner=owner)
    except ProgramRefused:
        raise
    except ValueError as error:
        raise ProgramRefused("unsafe executable") from error
    return str(resolved), first


def checked_program(agent):
    """Find a named agent on the current PATH and return its entry and checked launch argv."""
    if agent not in SOURCES:
        raise ProgramRefused("unknown command")
    # Relative entries would depend on the caller's checkout.
    search = os.pathsep.join(p for p in os.get_exec_path() if Path(p).is_absolute() and ".." not in Path(p).parts)
    found = shutil.which(agent, path=search) if search else None
    if not found:
        raise ProgramRefused("command missing")
    try:
        executable, first = program_file(found, homebrew=in_homebrew(found), owner=True)
        homebrew = in_homebrew(executable)
        if not first.startswith(b"#!"):
            return found, [executable]
        words = first[2:].decode().strip().split()
        if not words or not Path(words[0]).is_absolute():
            raise ProgramRefused("interpreter")
        if words[0] == "/usr/bin/env":
            if len(words) != 2 or not re.fullmatch(r"[A-Za-z0-9._+-]+", words[1]):
                raise ProgramRefused("interpreter")
            candidate = shutil.which(words[1], path=search)
            if not candidate:
                raise ProgramRefused("interpreter missing")
        elif len(words) == 1:
            candidate = words[0]
        else:
            raise ProgramRefused("interpreter")
        interpreter, _ = program_file(candidate, homebrew=homebrew)
        return found, [interpreter, executable]
    except (OSError, RuntimeError, UnicodeError) as error:
        raise ProgramRefused("unreadable executable") from error


def checked_executable(agent):
    return checked_program(agent)[1]


def validate_configs(folders):
    if not 1 <= len(folders) <= 4 or len(set(folders.values())) != len(folders):
        raise ValueError("config folders")
    for label, path in folders.items():
        if has_line_break(label) or has_line_break(path):
            raise ValueError("newline or carriage return in quota label or path")
        if not LABEL.fullmatch(label):
            raise ValueError("label")
        checked_path(path, directory=True)


@contextmanager
def state_folder(*, create=False, writer=False, read_only=False, shared=False):
    with dr.data_folder("state/quota", create=create, private=True) as folder:
        # Cache files are atomically replaced; status can read a complete old or
        # new snapshot without contending with a hook's exclusive writer lock.
        if read_only:
            yield folder
            return
        # `shared`: a reader that pairs the recorded installs with the cache holds a shared lock, so no setup apply
        # or reading (both exclusive) changes either one between its reads. It never waits long: busy raises.
        # Hooks never wait; synchronous readers retry brief publication contention.
        for attempt in range(3 if writer or shared else 1):
            try:
                fcntl.flock(folder, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not (writer or shared) or attempt == 2:
                    raise
                time.sleep(0.05)
        yield folder


def unique_keys(pairs):
    """`object_pairs_hook` that refuses a JSON object repeating a key, so an ambiguous cache is never read."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def read_json(folder, name):
    # Check privacy on the descriptor actually read, never on a separate stat.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > LIMIT):
            raise ValueError("private regular file required")
        data = bytearray()
        while len(data) <= LIMIT:
            chunk = os.read(fd, min(4096, LIMIT + 1 - len(data)))
            if not chunk:
                return json.loads(data, object_pairs_hook=unique_keys)
            data.extend(chunk)
        raise ValueError("file too large")
    finally:
        os.close(fd)


def write_json(folder, name, value):
    dr.atomic_write(folder, name, json.dumps(value, allow_nan=False, separators=(",", ":")).encode())


@cache
def catalog_family(name):
    here = Path(__file__).resolve().parent
    defaults = here / "matrix_defaults.json"
    if not defaults.is_file():
        defaults = here.parents[2] / "scripts/matrix_defaults.json"
    return json.loads(defaults.read_text(encoding="utf-8"))["families"][name]


@cache
def agy_model_pattern():
    return re.compile(catalog_family("antigravity")["id"])


def claude_self_test_arguments():
    """The fixed one-turn call shared by quota renewal and the sandbox self-test."""
    family = catalog_family("claude")
    fast = next(name for name in family["ladder"] if family["models"][name]["tier"] == "fast")
    return ["-p", CLAUDE_TEST_PROMPT, "--model", re.fullmatch(family["id"], fast)[1], "--output-format", "json",
            "--max-turns", "1", "--no-session-persistence", "--tools=", "--strict-mcp-config",
            "--disable-slash-commands", "--settings", '{"sandbox":{"enabled":false},"disableAllHooks":true}']


def offered_models(folder=None, current=None):
    """The private Antigravity list, or None when unavailable or expired."""
    try:
        with state_folder(read_only=True) if folder is None else nullcontext(folder) as state:
            entry = read_json(state, "models.json")["agy"]["default"]
        if not timedelta(0) <= (current or now()) - timestamp(entry["measured"]) < MODELS_AGE:
            return None
        ids = entry["ids"]
        if isinstance(ids, list) and all(agy_model_pattern().fullmatch(model) for model in ids):
            return ids
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        pass
    return None


def check_entry(agent, entry):
    """Raise unless one cached reading has the exact stored shape. A `session` reading may keep, under `probe`, the
    last reading the program gave."""
    from_session = agent == "codex" and entry["source"] == SESSION
    if set(entry) - ({"probe"} if from_session else set()) != {"measured", "source", "groups"} \
            or not from_session and entry["source"] != SOURCES[agent]:
        raise ValueError("entry")
    if "probe" in entry:
        if entry["probe"]["source"] == SESSION:
            raise ValueError("probe")
        check_entry(agent, entry["probe"])
    timestamp(entry["measured"])
    if not isinstance(entry["groups"], list) or not 1 <= len(entry["groups"]) <= 64:
        raise ValueError("groups")
    for item in entry["groups"]:
        if set(item) != {"name", "window", "remaining_fraction", "reset_time"} or item["name"] not in NAMES[agent]:
            raise ValueError("group")
        group(item["name"], item["window"], item["remaining_fraction"], item["reset_time"])
    # What each parser guarantees, so a cache that breaks it is contradictory evidence: Claude has one
    # `session` and one `week-all` pool (`week-model` may repeat); Codex has one pool per known window
    # (`repeated_window`). Antigravity repeats a pool name across its buckets by design.
    names = [item["name"] for item in entry["groups"]]
    windows = [item["window"] for item in entry["groups"]]
    if (agent == "claude" and (names.count("session") > 1 or names.count("week-all") > 1)) \
            or (agent == "codex" and (len(windows) > 2 or repeated_window(windows))):
        raise ValueError("repeated group")


def read_cache(folder, repair=False, strict=False):
    # Status reads raise on an unsafe, capped or unparsable file. On-demand readings
    # pass repair=True: nothing here trusts the content, cadence comes from backoff.json,
    # and the reading's atomic write replaces the file. A strict read (the merge check's
    # fallback evidence) also raises on content of the wrong shape instead of reading none.
    try:
        data = read_json(folder, "quota.json")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, OverflowError):
        if repair:
            return {}
        raise
    try:
        if not isinstance(data, dict) or data.keys() - SOURCES.keys():
            raise ValueError("cache")
        for agent, labels in data.items():
            if not isinstance(labels, dict) or not 1 <= len(labels) <= (MAX_INSTALLS if agent in ("claude", "codex") else 1):
                raise ValueError("labels")
            for label, entry in labels.items():
                if not LABEL.fullmatch(label) or (agent not in ("claude", "codex") and label != "default"):
                    raise ValueError("label")
                check_entry(agent, entry)
        if "codex" in data and not feed_on():  # switched off: only what the program gave remains
            kept = {label: probe for label, entry in data["codex"].items() if (probe := program_reading(entry))}
            data = {**data, "codex": kept} if kept else {agent: data[agent] for agent in data if agent != "codex"}
        return data
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        if strict:
            raise ValueError("cache shape") from error
        return {}  # content that fails validation counts as no reading; the next reading replaces it


def backoff_record(label, entry):
    """One install's backoff record, or ValueError: the one shape check every reader of `backoff.json` uses. A
    `no-limits` record's deadline must lie 7 days after a representable reply time."""
    fields = {"retry_after", "error"}
    if (not LABEL.fullmatch(label) or not isinstance(entry, dict) or set(entry) not in (fields, fields | {"last_renewal"})
            or not isinstance(entry["error"], str) or entry["error"] not in BACKOFF_ERRORS):
        raise ValueError("backoff")
    timestamp(entry["retry_after"])
    if "last_renewal" in entry:
        timestamp(entry["last_renewal"])
    if entry["error"] == "no-limits":
        replied_at(entry)
    return entry


def backoff(folder, configs, current):
    try:
        data = read_json(folder, "backoff.json")
        if not isinstance(data, dict) or data.keys() - SOURCES.keys():
            raise ValueError("backoff")
        for agent, labels in data.items():
            if not isinstance(labels, dict) or len(labels) > 4:
                raise ValueError("labels")
            for label, entry in labels.items():
                backoff_record(label, entry)
        return data
    except (OSError, ValueError, TypeError, KeyError):
        # A brand-new probe has no failed attempt to back off from. Missing
        # backoff beside an existing cache, or corrupt backoff, still waits.
        # Persist that wait, so repeated hooks never move the deadline forward.
        try:
            modified = os.stat("backoff.json", dir_fd=folder, follow_symlinks=False).st_mtime
        except FileNotFoundError:
            try:
                os.stat("quota.json", dir_fd=folder, follow_symlinks=False)
            except FileNotFoundError:
                return {}
            modified = os.fstat(folder).st_mtime
        deadline = stamp(datetime.fromtimestamp(modified, timezone.utc) + timedelta(minutes=30))
        data = {a: {label: {"retry_after": deadline, "error": "unfinished"} for label in e["configs"]}
                for a, e in configs.items()}
        write_json(folder, "backoff.json", data)
        return data


def end_shape_wait(label, install):
    """Release a shape wait for the Claude install whose sandbox check or renewal worked."""
    try:
        with state_folder(writer=True) as folder:
            recorded = config().get("claude", {}).get("configs", {})
            if label not in recorded or Path(recorded[label] or dr.account_home() / ".claude") != install:
                return
            delays = read_json(folder, "backoff.json")
            record = backoff_record(label, delays["claude"][label])
            current = now()
            deadline = timestamp(record["retry_after"])
            # Before 0.4.6, Claude shape waits used "unverified". Other Claude causes wait at most 30 minutes.
            legacy_shape = record["error"] == "unverified" and deadline - current > timedelta(minutes=30)
            if deadline > current and (record["error"] == "shape" or legacy_shape):
                record.update(error="shape", retry_after=stamp(current))  # `due` bypasses the cache for shape waits.
                write_json(folder, "backoff.json", delays)
    except (OSError, ValueError, TypeError, KeyError):
        pass


def marker(folder, current):
    try:
        saved = read_json(folder, "inflight.json")
        fields = {"token", "started"}
        if (not isinstance(saved, dict) or set(saved) not in (fields, fields | {"family"})
                or ("family" in saved and saved["family"] != "claude")
                or not isinstance(saved["token"], str)
                or not re.fullmatch(r"[0-9a-f]{48}", saved["token"])):
            return None
        age = (current - timestamp(saved["started"])).total_seconds()
        bound = CLAUDE_MARKER_AGE if saved.get("family") == "claude" else MARKER_AGE
        return saved if age < bound else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def claim_marker(folder, current, *, family=None):
    # Caller holds the directory flock across check and atomic replacement.
    if marker(folder, current):
        return None
    value = {"token": os.urandom(24).hex(), "started": stamp(current)}
    if family == "claude":
        value["family"] = family
    write_json(folder, "inflight.json", value)
    return value["token"]


class Refused(Exception):
    """A reading's launch was refused at admission: `state` is `busy` (reservation lost) or `off` (installs changed)."""

    def __init__(self, state):
        super().__init__(state)
        self.state = state


class RenewalSkipped(Exception):
    """The quota reader could not reserve a renewal for the install."""


def reserve_renewal(folder, label, current):
    """Persist this attempt before launch under the quota state lock, so another reader observes the cadence."""
    try:
        delays = read_json(folder, "backoff.json")
        record = backoff_record(label, delays["claude"][label])
        if "last_renewal" in record and current - timestamp(record["last_renewal"]) < RENEWAL_AGE:
            raise RenewalSkipped()
        record["last_renewal"] = stamp(current)
        write_json(folder, "backoff.json", delays)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise RenewalSkipped() from error


def prune(data, family, labels):
    """Drop a family's labels that are no longer recorded, so a removed or renamed install never fills the cap."""
    kept = {label: value for label, value in data.get(family, {}).items() if label in labels}
    if kept:
        data[family] = kept
    else:
        data.pop(family, None)
    return data


def overdue(entry, current, max_age=MIN_AGE):
    return not 0 <= (current - timestamp(entry["measured"])).total_seconds() < max(MIN_AGE, max_age)


def due(configs, cache, delays, current, max_age=MIN_AGE):
    result = []
    for agent, entry in configs.items():
        for label in entry["configs"]:
            saved = cache.get(agent, {}).get(label)
            retry = delays.get(agent, {}).get(label)
            if retry and retry_at(retry) > current:
                continue
            if saved and not (retry and retry["error"] == "shape") and not overdue(saved, current, max_age):
                continue
            result.append((agent, label))
    return result


def environment(agent, launch, config_path=None):
    folders = [str(Path(word).parent) for word in launch]
    env = {"HOME": str(dr.account_home()), "PATH": ":".join(dict.fromkeys([*folders, *SYSTEM_PATH.split(":")])),
           "USER": pwd.getpwuid(os.getuid()).pw_name,
           "LANG": "C.UTF-8", "FNL_METRICS": "off", "FNL_UPDATE_CHECK": "off",
           # The afk and proof hooks must never answer in a probe or its login renewal.
           "FNL_AFK_STOP": "off", "FNL_AFK_PERMIT": "off", "FNL_PROOF_NUDGE": "off"}
    if config_path is not None:
        env["CODEX_HOME" if agent == "codex" else "CLAUDE_CONFIG_DIR"] = config_path
    return env


@contextmanager
def working_folder():
    name = "quota-" + os.urandom(16).hex()
    with dr.data_folder("tmp", create=True, private=True) as parent:
        os.mkdir(name, 0o700, dir_fd=parent)
        path = dr.consent_root() / "tmp" / name
        try:
            yield path
        finally:
            shutil.rmtree(name, dir_fd=parent)


def identity(path):
    """(device, inode) of a folder that passes the no-follow checks, else None: an unusable folder (missing,
    a symlink, unsafe) names no install, so it never stands in for another one."""
    try:
        checked_path(path, directory=True)
        info = os.stat(path, follow_symlinks=False)
        return info.st_dev, info.st_ino
    except (OSError, ValueError):
        return None


def install_folder(agent, entry, label):
    """The folder to set for one Claude or Codex install, or None for the default install (variable unset).

    Only the selected folder must pass the checks: the recorded map's count and labels were checked when it was read,
    so one broken extra folder never fails the others. Identities come from checked folders only. One physical folder
    is one install: a later label naming an earlier label's folder is refused."""
    folder = entry["configs"].get(label)
    if agent not in ("claude", "codex") or folder is None:
        return None
    if has_line_break(label) or has_line_break(folder) or not LABEL.fullmatch(label):
        raise ValueError("label")
    checked_path(folder, directory=True)  # no-follow walk: a symlinked folder is refused
    own = identity(folder)
    for other_label, other in entry["configs"].items():
        if other_label == label:
            break
        if other is not None and identity(other) == own:
            raise ValueError("folder listed twice")
    if agent == "codex":
        # `default` is exactly `~/.codex` (checked when the section was read); no other label may name that folder.
        if label == "default":
            return None
        try:
            # Followed on purpose: a `~/.codex` symlink to this folder makes it the default account too.
            default = os.stat(dr.account_home() / ".codex")
        except OSError:
            default = None
        if default is not None and (default.st_dev, default.st_ino) == own:
            raise ValueError("default home under another label")
        return folder
    return None if identity(dr.account_home() / ".claude") == own else folder


def command(agent, entry, label, admit=None, *, models=False, renew=False):
    """Run an install's usage command or fixed renewal. `admit` is a context entered around the launch itself: the
    reader holds the state lock there and rechecks the recorded installs, so setup cannot change them between the
    check and the start of the process."""
    launch = checked_executable(agent)
    folder = install_folder(agent, entry, label)
    argv = launch + (["app-server"] if agent == "codex" else ["-p", "/usage", "--output-format", "json"])
    if models:
        if agent != "agy":
            raise ValueError("models requires agy")
        argv = launch + ["models"]
    if renew:
        if agent != "claude":
            raise ValueError("renew requires claude")
        argv = launch + claude_self_test_arguments()
    with working_folder() as cwd:
        with admit() if admit else nullcontext():  # held only while the process starts
            process = subprocess.Popen(argv, stdin=subprocess.PIPE if agent == "codex" else subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd,
                                       env=environment(agent, launch, folder), start_new_session=True, close_fds=True)
        try:
            selector = selectors.DefaultSelector()
            selector.register(process.stdout, selectors.EVENT_READ)
            start, output, pending, initialized = time.monotonic(), bytearray(), bytearray(), False
            def send(value):
                process.stdin.write((json.dumps(value) + "\n").encode())
                process.stdin.flush()
            if agent == "codex":
                send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "fnl-quota", "version": "1"}}})
            while True:
                elapsed = time.monotonic() - start
                if elapsed >= TIMEOUT:
                    raise TimeoutError("timeout")
                for key, _ in selector.select(min(0.1, TIMEOUT - elapsed)):
                    chunk = os.read(key.fd, min(4096, LIMIT + 1 - len(output)))
                    if not chunk:
                        if agent == "codex":
                            raise OSError("missing reply")
                        if process.wait(timeout=max(0.001, TIMEOUT - (time.monotonic() - start))) != 0:
                            raise OSError("execution")
                        return bytes(output)
                    output.extend(chunk)
                    if len(output) > LIMIT:
                        raise OverflowError("output-limit")
                    if agent != "codex":
                        continue
                    pending.extend(chunk)
                    while b"\n" in pending:
                        line, _, pending = pending.partition(b"\n")
                        try:
                            reply = json.loads(line)
                        except (ValueError, UnicodeError) as error:
                            raise ShapeError("reply") from error
                        if not isinstance(reply, dict) or "method" in reply:
                            continue  # never answer a server request
                        if type(reply.get("id")) is not int:
                            continue
                        if reply["id"] == 1 and not initialized:
                            if "result" not in reply or "error" in reply:
                                raise ShapeError("initialize")
                            send({"method": "initialized", "params": {}})
                            send({"id": 2, "method": "account/rateLimits/read", "params": {}})
                            initialized = True
                        elif reply["id"] == 2 and initialized:
                            return bytes(line)
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            process.wait()
            process.stdout.close()
            if process.stdin:
                process.stdin.close()
            if "selector" in locals():
                selector.close()


def has_plan_limits(reply, saved):
    """Whether a reply without usage lines is a failed reading: it names a subscription, or the install's cached
    weekly window is still open."""
    return reply.args[0] == "subscription" or any(
        g["window"] == "weekly" and timestamp(g["reset_time"]) > now() for g in (saved or {}).get("groups", ()))


def read_after_renewal(entry, label, admit, saved):
    admitted = False

    @contextmanager
    def admit_renewal():
        nonlocal admitted
        with admit(renew=True):
            admitted = True
            yield

    try:
        command("claude", entry, label, admit_renewal, renew=True)
    except (RenewalSkipped, ProgramRefused):
        return None
    except (OSError, OverflowError, ValueError, subprocess.TimeoutExpired):
        if not admitted:
            return None
        # The program can renew its login before the short turn fails.
    measured = now()
    try:
        return parse("claude", command("claude", entry, label, admit), measured), measured
    except NoLimitsError as reply:
        if has_plan_limits(reply, saved):
            return None
        raise  # a valid reading of an install with no plan limits
    except (OSError, OverflowError, ValueError, subprocess.TimeoutExpired):
        return None


def read_family(family, max_age_minutes=15):
    """Synchronous, opt-in reading; all reservations are local and locked."""
    initial = machine_settings.load(canonical_only=True)
    configs = config(initial)
    entry = configs.get(family)
    if entry is None:
        recorded = canonical_config().get(family, {})
        labels = recorded.get("configs", {"default": None})
        try:
            with state_folder(read_only=True) as folder:
                cache = read_cache(folder)
        except (OSError, ValueError, TypeError, KeyError):
            cache = {}
        return read_lines(family, labels, {label: "off" for label in labels}, cache)
    def same_binding():
        current = machine_settings.load(canonical_only=True)
        return config(current).get(family) == entry and machine_settings.quota_revision(current) == machine_settings.quota_revision(initial)

    configs = {family: entry}
    cache, states, reasons, token = {}, {}, {}, None
    refresh_models = False
    kept = set()  # installs whose live `no-limits` record outlasts a busy or failed re-read, so routing keeps them
    labels = entry["configs"]
    try:
        with state_folder(create=True) as folder:
            if not same_binding():
                return read_lines(family, labels, {label: "off" for label in labels}, {})
            cache = prune(read_cache(folder, repair=True), family, labels)
            max_age = max(15, max_age_minutes) * 60
            served = use_sessions(folder, configs, cache, max_age)
            current = now()
            if marker(folder, current):
                states = {label: "read" if label in served else "busy" for label in labels}
            else:
                delays = prune(backoff(folder, configs, current), family, labels)
                jobs = due(configs, cache, delays, current, max_age)
                for label in labels:
                    saved = cache.get(family, {}).get(label)
                    retry = delays.get(family, {}).get(label)
                    if label in served:
                        states[label] = "read"
                        continue
                    if saved and saved["source"] == SESSION and not overdue(saved, current, max_age):
                        states[label] = "fresh"  # whatever wait the program's last run left
                        continue
                    states[label] = ("backoff" if retry and retry_at(retry) > current
                                     and retry["error"] else "fresh" if saved else "unverified")
                if jobs:
                    refresh_models = family == "agy" and offered_models(folder, current) is None
                    token = claim_marker(folder, current, family=family)
                    unlimited = {label for label, record in delays.get("claude", {}).items()
                                 if record["error"] == "no-limits"}
                    if family == "claude":
                        kept = {label for label in unlimited
                                if timestamp(delays["claude"][label]["retry_after"]) > current}
                    for agent, label in jobs:
                        delays.setdefault(agent, {}).setdefault(label, {}).update(
                            waiting(current + timedelta(minutes=30), "unfinished", label in kept))
                    write_json(folder, "backoff.json", delays)
        if token:
            for agent, label in jobs:
                # Recheck consent and the reservation before every invocation, and again under the state lock at the
                # launch itself (`admit`), so a setup change applied before then starts no process for this install.
                if not same_binding():
                    states[label] = "off"
                    continue

                @contextmanager
                def admit(*, renew=False):
                    with state_folder(writer=True) as folder:
                        current = now()
                        saved = marker(folder, current)
                        if not saved or saved["token"] != token:
                            raise Refused("busy")
                        if not same_binding():
                            raise Refused("off")
                        if renew:
                            reserve_renewal(folder, label, current)
                        yield

                measured = now()
                groups, error, seconds = None, "", MIN_AGE
                retry_after = failed = None
                models = None
                try:
                    if refresh_models:
                        try:
                            raw = command(agent, entry, label, admit, models=True)
                            fields = (line.partition("\t") for line in raw.decode("utf-8").split("\n"))
                            pattern = agy_model_pattern()
                            models = sorted({model for model, tab, _ in fields if tab and pattern.fullmatch(model)})
                        except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError,
                                subprocess.TimeoutExpired):
                            pass
                    try:
                        groups = parse(agent, command(agent, entry, label, admit), measured)
                    except (PromptError, NoLimitsError):
                        raise
                    except ShapeError:
                        failed = now()
                        retried = (read_after_renewal(entry, label, admit, cache.get(agent, {}).get(label))
                                   if agent == "claude" and label not in unlimited else None)
                        if retried is None:
                            raise
                        groups, measured = retried
                except Refused as refused:
                    states[label] = refused.state
                    continue
                except ProgramRefused as refusal:
                    reasons[label] = str(refusal)
                    error, seconds = "unverified", 1800
                except PromptError:
                    error, seconds = "prompt", 7 * 86400
                except NoLimitsError as reply:
                    # The reply's time is when it is recognized, not when the record is published under the lock:
                    # `no_limits_since` reads it back as `retry_after` minus 7 days against a newer rate-limit marker.
                    if has_plan_limits(reply, cache.get(agent, {}).get(label)):
                        kept.discard(label)
                        error, seconds = "execution", 1800
                    else:
                        error, retry_after = "no-limits", now() + NO_LIMITS_STORED
                except ShapeError as shape:
                    reasons[label] = shape.args[0] if shape.args else ""
                    if reasons[label] in USAGE_LINE_ERRORS:
                        kept.discard(label)  # usage lines this version cannot read still prove plan limits
                    resets = [timestamp(g["reset_time"]) for g in cache.get(agent, {}).get(label, {}).get("groups", [])
                              if timestamp(g["reset_time"]) > failed]
                    retry_after = max(failed + timedelta(minutes=30),
                                      min(failed + timedelta(hours=5), min(resets))) if resets else failed + timedelta(hours=5)
                    error = "shape" if agent == "claude" else "unverified"
                except (TimeoutError, subprocess.TimeoutExpired):
                    error, seconds = "timeout", 1800
                except OverflowError:
                    error, seconds = "output-limit", 1800
                except (OSError, ValueError, UnicodeError):
                    error, seconds = "execution", 1800
                with state_folder(writer=True) as folder:
                    saved = marker(folder, now())
                    if not saved or saved["token"] != token:
                        states[label] = "busy"
                        continue
                    if not same_binding():
                        states[label] = "off"  # setup changed the installs during the reading: discard it
                        continue
                    if models is not None:
                        try:
                            listing = {"measured": stamp(measured), "ids": models}
                            write_json(folder, "models.json", {"agy": {"default": listing}})
                        except (OSError, ValueError):
                            pass
                    delays = prune(backoff(folder, configs, now()), family, labels)
                    if error == "no-limits":
                        cache = prune(read_cache(folder, repair=True), family, labels)
                        cache.get(agent, {}).pop(label, None)
                        if agent in cache and not cache[agent]:
                            del cache[agent]
                        write_json(folder, "quota.json", cache)
                    if groups is not None:
                        kept.discard(label)
                        try:
                            cache = prune(read_cache(folder, repair=True), family, labels)
                            cache.setdefault(agent, {})[label] = {
                                "measured": stamp(measured), "source": SOURCES[agent], "groups": groups}
                            write_json(folder, "quota.json", cache)
                        except (OSError, ValueError):
                            error, seconds = "execution", 1800
                    if label in kept:
                        seconds = min(seconds, 5 * 3600)  # the longest wait `waiting` allows a kept record
                    delays.setdefault(agent, {}).setdefault(label, {}).update(
                        waiting(retry_after or now() + timedelta(seconds=seconds), error,
                                label in kept and error != "no-limits"))
                    write_json(folder, "backoff.json", delays)
                    states[label] = "unverified" if error else "read"
                    if error and error not in ("unverified", "shape"):
                        reasons[label] = error
    except BlockingIOError:
        states = {label: "busy" for label in labels}
    except (OSError, ValueError, TypeError, KeyError):
        states = {label: "unverified" for label in labels}
    finally:
        if token:
            try:
                with state_folder(writer=True) as folder:
                    saved = read_json(folder, "inflight.json")
                    if saved.get("token") == token:
                        os.unlink("inflight.json", dir_fd=folder)
            except (OSError, ValueError, TypeError, AttributeError):
                pass
    return read_lines(family, labels, states, cache, reasons)


# A failed reading's reason is printed, never stored: a fixed word from this file, so no reply text can reach it.
REASON = re.compile(r"[a-z][a-z -]{0,23}")


def read_lines(family, labels, states, cache, reasons=None):
    lines = []
    for label in labels:
        saved = cache.get(family, {}).get(label)
        age = int((now() - timestamp(saved["measured"])).total_seconds()) if saved else None
        state = states.get(label, "unverified")
        if state == "fresh" and (not saved or not fresh(saved, now())):
            state = "unverified"
        reason = (reasons or {}).get(label, "")
        lines.append(f"Quota {family}/{label}: {state}; age " +
                     (f"{age}s" if age is not None else "unknown") +
                     (f"; reason {reason}" if state == "unverified" and REASON.fullmatch(reason) else ""))
    return lines + workspace_warnings(family, {label: cache[family][label] for label in labels
                                               if label in cache.get(family, {})})


WORKSPACE_PREFIX = "Quota workspace warning: "
WORKSPACE_SUFFIX = " look like the same account or workspace"


def workspace_warnings(family, readings):
    """Compare the groups in this snapshot without inferring a shared quota or storing an identity."""
    matching = {}
    for label, entry in readings.items():
        signature = tuple(sorted((g["window"], g["remaining_fraction"], g["reset_time"]) for g in entry["groups"]))
        if signature:
            matching.setdefault(signature, []).append(f"{family}/{label}")
    return [WORKSPACE_PREFIX + ", ".join(sorted(labels)) + WORKSPACE_SUFFIX
            for labels in matching.values() if len(labels) > 1]


def workspace_warning(lines, family, labels):
    expected = {f"{_agent(family)}/{label}" for label in labels or ()}
    for line in lines:
        if line.startswith(WORKSPACE_PREFIX) and line.endswith(WORKSPACE_SUFFIX):
            installs = line[len(WORKSPACE_PREFIX):-len(WORKSPACE_SUFFIX)].split(", ")
            if expected.intersection(installs):
                return line[len(WORKSPACE_PREFIX):]
    return ""


def limit_markers(folder):
    try:
        values = read_json(folder, "limits.json")
    except FileNotFoundError:
        return {}
    if not isinstance(values, dict) or values.keys() - {"claude"}:
        raise ValueError("limits")
    for value in values.values():
        timestamp(value)
    return values


def replied_at(record):
    """When a `no-limits` record's reply came: 7 days before its `retry_after` (`waiting` moves it after a failed
    re-read). A time with no such reply raises ValueError."""
    try:
        return timestamp(record["retry_after"]) - NO_LIMITS_STORED
    except OverflowError as error:
        raise ValueError("reply time") from error


def retry_at(record):
    """When a backoff record lets the install be read again."""
    return replied_at(record) + NO_LIMITS_AGE if record["error"] == "no-limits" else timestamp(record["retry_after"])


def waiting(deadline, error, keep=False):
    """The backoff fields that allow the next reading at `deadline`. With `keep` they stay a `no-limits` record. Its
    reply time then moves, so the caller waits at most 5 hours: the time stays 19 hours or more before the failure,
    older than any rate-limit marker still live (at most 5 hours)."""
    if keep:
        return {"retry_after": stamp(deadline - NO_LIMITS_AGE + NO_LIMITS_STORED), "error": "no-limits"}
    return {"retry_after": stamp(deadline), "error": error}


def no_limits_since(backoffs, agent, current):
    """The times of an agent's successful "no plan limits" replies, from their backoff records: the writer sets
    `retry_after` 7 days after the reply, and clears that install's cached reading, so the record is the only trace
    of that success. A time in the future, or a record of the wrong shape, gives nothing."""
    times = []
    records = backoffs.get(agent) if isinstance(backoffs, dict) else None
    for label, record in records.items() if isinstance(records, dict) else ():
        try:
            if backoff_record(label, record)["error"] == "no-limits":
                replied = replied_at(record)
                if replied <= current:
                    times.append(replied)
        except ValueError:
            continue
    return times


def limited_until(agent, marked, cache, current, backoffs=None):
    started = timestamp(marked)
    if started > current:
        return None
    entries = list(cache.get(agent, {}).values())
    # A newer successful reading of the family overrides the marker, a "no plan limits" reply included.
    if any(timestamp(e["measured"]) > started for e in entries) \
            or any(replied > started for replied in no_limits_since(backoffs, agent, current)):
        return None
    # Only depleted pools supply a reset; unrelated weekly pools cannot extend it.
    # The parsers store a used percent's remainder exactly (`remaining`), so the raw fraction is compared as is.
    resets = [timestamp(g["reset_time"]) for e in entries for g in e["groups"] if g["remaining_fraction"] < .1]
    reset = min(resets) if resets else None
    end = reset if reset and current < reset <= started + timedelta(hours=5) else started + timedelta(hours=1)
    return end if current < end <= started + timedelta(hours=5) else None


def fresh(entry, current):
    """An install's reading expires at its earliest group reset, never by fixed age."""
    return (timestamp(entry["measured"]) <= current and bool(entry["groups"])
            and all(timestamp(g["reset_time"]) > current
                    and reset_within_window(g, timestamp(entry["measured"])) for g in entry["groups"]))


def no_limits(folder, snap=None, *, overdue=False):
    """Claude installs whose last reply proved API billing, from existing backoff metadata. `overdue` gives only those
    whose reply is old enough to read again."""
    try:
        entries = read_json(folder, "backoff.json").get("claude", {})
        if not isinstance(entries, dict) or len(entries) > MAX_INSTALLS:
            return set()
        configured = canonical_config(snap=snap).get("claude", {}).get("configs", {})
        current = now()
        labels = set()
        for label, record in entries.items():
            if (label in configured and backoff_record(label, record)["error"] == "no-limits"
                    and timestamp(record["retry_after"]) > current and (not overdue or retry_at(record) <= current)):
                labels.add(label)
        return labels
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return set()


# The quota decision for cached readings and rate-limit markers (docs/specs/routing-resolver.md).
# It reads `status_lines` output only. Recorded run outcomes are handled by the routing resolver.
DEFAULT_THRESHOLD = machine_settings.DEFAULT_QUOTA_THRESHOLD
OUT_PERCENT = 10  # Raw quota evidence for same-family security fallback.
CLAUDE_POOLS = {"session", "week-all"}  # `week-model` has no mapping to the routed model
STATES = ("ok", "unknown", "out")
READING = re.compile(r"Quota (claude|codex|agy)/([^:]+): measured ([^;]+); (.+)")
POOL = re.compile(r"([a-zA-Z0-9_-]+) ([^:;]+): (\d+(?:\.\d+)?)% remaining, resets ([^ ;]+)")
MARKED = re.compile(r"Quota (claude|codex|agy): rate-limit marker ([^;]+); out of quota until ([^ ]+) \(advisory\)")
UNLIMITED = re.compile(r"Quota claude/([^:]+): no plan limits \(no reading\)")


def _agent(family):
    return "agy" if family == "antigravity" else family


def routing_limit(window, threshold, floor):
    return floor if window == "weekly" and floor is not None else threshold


def reading_thresholds(body):
    """Split a status reading into its pool text, machine threshold and optional weekly floor."""
    groups, marker, value = body.partition("; threshold ")
    threshold = int(value.removesuffix("%")) if marker else DEFAULT_THRESHOLD
    groups, marker, value = groups.partition("; weekly floor ")
    floor = int(value.removesuffix("%")) if marker else None
    if not DEFAULT_THRESHOLD <= threshold <= 95 or floor is not None and not DEFAULT_THRESHOLD <= floor <= 95:
        raise ValueError("quota threshold")
    return groups, threshold, floor


def install_state(body, measured, family, pool=None, current=None, *, quota_exception=False):
    return install_decision(body, measured, family, pool, current, quota_exception=quota_exception)[0]


def install_decision(body, measured, family, pool=None, current=None, *, quota_exception=False):
    """The state and drop reason for one install's cached quota reading."""
    current = current or now()
    if "unverified" in body or "reset passed at" in body:
        return "unknown", None
    try:
        groups, threshold, floor = reading_thresholds(body)
        pools = [POOL.fullmatch(part) for part in groups.split("; ")]
        if not pools or not all(pools) or not fresh({"measured": measured, "groups": [
                {"window": p[2], "reset_time": p[4]} for p in pools]}, current):
            return "unknown", None
    except (ValueError, TypeError):
        return "unknown", None
    if family == "claude":
        spent = [p for p in pools if p[1] in CLAUDE_POOLS]
    elif family == "antigravity" and pool is not None:
        spent = [p for p in pools if p[1] == pool]
    else:
        spent = pools
    if not spent:
        return ("unknown" if family == "antigravity" and pool is not None else "ok"), None
    if quota_exception:
        return ("out", "out of quota") if any(float(p[3]) == 0 for p in spent) else ("ok", None)
    low = [p for p in spent if float(p[3]) < routing_limit(p[2], threshold, floor)]
    if not low:
        return "ok", None
    if family == "antigravity" and pool is None and len(low) != len(spent):
        return "unknown", None
    reason = "below weekly floor" if floor is not None and all(p[2] == "weekly" for p in low) else "out of quota"
    return "out", reason


def quota_state(lines, family, **options):
    return quota_decision(lines, family, **options)[0]


def quota_decision(lines, family, *, pool=None, labels=None, configured=None, current=None, quota_exception=False):
    """The best expected install's state, or out for a live rate-limit marker."""
    current = current or now()
    agent = _agent(family)
    if agent not in SOURCES:
        return "unknown", None
    quota_exception = quota_exception and labels is not None
    readings, unlimited_labels = {}, set()
    for line in lines:
        marker = MARKED.fullmatch(line)
        if marker:
            try:
                if marker[1] == agent and timestamp(marker[2]) <= current < timestamp(marker[3]):
                    return "out", "out of quota"
            except ValueError:
                pass
            continue
        unlimited = UNLIMITED.fullmatch(line)
        if unlimited and agent == "claude":
            # A live "no plan limits" record wins over a cached reading of the same install, which it supersedes.
            readings[unlimited[1]] = ("ok", None)
            unlimited_labels.add(unlimited[1])
            continue
        match = READING.fullmatch(line)
        if match and match[1] == agent:
            excepted = quota_exception and match[2] in labels
            if not excepted and match[2] in unlimited_labels:
                continue
            decision = install_decision(match[4], match[3], family, pool, current, quota_exception=excepted)
            if excepted and decision[0] == "out":
                return decision  # A matching zero cannot be hidden by another label for this install.
            if match[2] not in unlimited_labels:
                readings[match[2]] = max(readings.get(match[2], decision), decision, key=decision_rank)
    if labels is not None:
        # One install known under several labels (`route_pick`: `default` or `claude`): the labels that have a line.
        expected = {label for label in labels if label in readings} or set(labels)
    elif configured:
        expected = set(configured)
    else:
        expected = set(readings)
    if not expected:
        return "unknown", None
    return min((readings.get(label, ("unknown", None)) for label in expected), key=decision_rank)


def decision_rank(decision):
    state, reason = decision
    return STATES.index(state), reason == "out of quota"


# The merge check's same-family fallback evidence (docs/specs/routing-resolver.md decision 12, owner decision
# 01/12/2026): a live reading the coordinator took right before routing the review, never an inference from cache
# state. Every state this cannot read as plainly successful leaves the family not out.
FRESH_EVIDENCE = timedelta(minutes=15)
BACKOFF_ERRORS = {"", "unfinished", "unverified", "shape", "no-limits", "prompt", "timeout", "output-limit", "execution"}
FRESH_CACHED = re.compile(r"Fresh cached quota (claude|codex|agy)/([^:]+): (.+)")


def quota_changed_at(snap):
    if snap.source is not None:
        revision = machine_settings.quota_revision(snap)
        return timestamp(revision) if revision else None
    try:
        with dr.data_folder(".") as root:
            return datetime.fromtimestamp(os.stat("host.md", dir_fd=root, follow_symlinks=False).st_mtime,
                                          timezone.utc)
    except FileNotFoundError:
        return None


def fresh_evidence(entry, record, current, changed):
    if entry is None or record is None or record["error"] != "" or changed is None:
        return False
    measured = timestamp(entry["measured"])
    return current - FRESH_EVIDENCE <= measured <= current and measured > changed and fresh(entry, current)


def live_evidence(current=None):
    """A strict snapshot for `live_out`: the canonical config's installs (every recorded agent), the cache, the
    backoff records, the rate-limit markers and the time `host.md` last changed. An unreadable or malformed file
    raises ValueError or OSError; a missing state folder raises FileNotFoundError (no evidence)."""
    current = current or now()
    with state_folder(shared=True) as folder:
        snap = machine_settings.load(canonical_only=True)
        configs = canonical_config(inventory=True, strict=True, snap=snap)
        refused = set()
        enabled = config(snap)
        for agent in configs:
            if agent not in enabled:
                refused.add(agent)
                continue
            try:
                checked_executable(agent)
            except ProgramRefused:
                refused.add(agent)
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
        changed = quota_changed_at(snap)
    return {"current": current, "configs": configs, "cache": cache, "backoffs": backoffs, "markers": markers,
            "config_changed": changed, "refused": refused}


def live_out(evidence, family, pool=None, installs=()):
    """Whether `family` is shown out for a run that spends `pool` (Antigravity's model pool; None: every bucket must
    be spent): a live rate-limit marker, or every install the config records for it has a successful reading (its
    backoff record says no error) measured within FRESH_EVIDENCE, not in the future and after the config last
    changed, with a pool the run spends below OUT_PERCENT of its raw remaining fraction. `installs` holds one tuple
    of alternative quota labels per install the assignment matrix can route to (`review_route.install_labels`);
    each must be an install the config records, so an unrecorded, unmeasured matrix install is never shown out.
    Anything else is not out."""
    agent, current = _agent(family), evidence["current"]
    marked = evidence["markers"].get(agent)
    if marked and limited_until(agent, marked, evidence["cache"], current, evidence["backoffs"]):
        return True
    labels = (evidence["configs"].get(agent) or {}).get("configs") or {}
    changed = evidence["config_changed"]
    if not labels or changed is None or agent in evidence.get("refused", ()):
        # no recorded install, no proof of when the config last changed, or a live read this request refuses
        return False
    if any(not any(label in labels for label in names) for names in installs):
        return False  # a matrix install the config does not record has no reading that could show it out
    for label in labels:
        # A delegated run can write its own session folder, so only the program's own reading is evidence.
        entry = program_reading(evidence["cache"].get(agent, {}).get(label))
        record = evidence["backoffs"].get(agent, {}).get(label)
        if not fresh_evidence(entry, record, current, changed):
            return False
        groups = entry["groups"]
        if agent == "claude":
            spent = [g for g in groups if g["name"] in CLAUDE_POOLS]
        elif agent == "agy" and pool is not None:
            spent = [g for g in groups if g["name"] == pool]
        else:
            spent = groups
        low = [g for g in spent if exact_percent(g["remaining_fraction"]) < OUT_PERCENT]
        if not spent or not low or (agent != "codex" and agent != "claude" and pool is None and len(low) != len(spent)):
            return False
    return True


def configured_labels(strict=False, *, snap=None):
    """{family: labels} of the installs the canonical quota config records, for `quota_state`'s `configured`.

    One snapshot lists every selected agent for routing and the merge check alike; a
    family the config does not record reads its installs from the status lines. With `strict` (the merge check's
    fallback evidence) a config that cannot be read raises ValueError, so a broken config is never taken for a
    missing one."""
    entries = (canonical_config(inventory=True, strict=strict) if snap is None else
               canonical_config(inventory=True, strict=strict, snap=snap))
    return {("antigravity" if agent == "agy" else agent): set(entry["configs"])
            for agent, entry in entries.items()}


def exact_percent(fraction):
    """A stored remaining fraction as an exact decimal percent, with no rounding: the parsers store a used percent's
    remainder exactly (`remaining`), so every threshold comparison, display and evidence alike, sees the raw value
    (0.1 is 10, 0.0999999999999 is below 10)."""
    return Decimal(repr(float(fraction))) * 100


def percent_text(fraction):
    """The validated remaining percent, rounded down to one decimal while retaining nonzero fractions.

    Every threshold is a whole percent. Keeping tiny positive values distinct from zero lets the exception
    recognize an exhausted pool without rounding a usable fraction to 0%.
    """
    exact = exact_percent(fraction)
    tenths = int((exact * 10).to_integral_value(rounding=ROUND_FLOOR))
    if not tenths and exact > 0:
        return f"{exact:f}%"
    return f"{tenths // 10}%" if tenths % 10 == 0 else f"{tenths // 10}.{tenths % 10}%"


def short_window_state(lines, family, labels, pool=None):
    """True for a fresh usable 5h window, False for a fresh reading without one, or None without either."""
    if not labels:
        return None
    agent, current = _agent(family), now()
    verified = {match.groups() for line in lines if (match := FRESH_CACHED.fullmatch(line))}
    states = set()
    for line in lines:
        unlimited = UNLIMITED.fullmatch(line)
        if agent == "claude" and unlimited and unlimited[1] in labels:
            return None
        match = READING.fullmatch(line)
        if not match or match[1] != agent or match[2] not in labels:
            continue
        if (match.groups()[:3] not in verified or timestamp(match[3]) < current - FRESH_EVIDENCE
                or install_state(match[4], match[3], family, pool, current) != "ok"):
            return None
        body, threshold, _ = reading_thresholds(match[4])
        groups = [group for part in body.split("; ") if (group := POOL.fullmatch(part))]
        short = [float(group[3]) for group in groups if group[2] == "5h"]
        if agent == "claude" and not short:
            return None  # Claude can omit the session group even when a 5-hour limit applies.
        if short and max(short) < threshold:
            return None
        states.add(bool(short))
    return states.pop() if len(states) == 1 else None


def routing_fresh(entry, agent, label, backoffs, current, changed):
    try:
        record = ({"error": ""} if entry.get("source") == SESSION  # its proof is its own time, not a program run
                  else backoff_record(label, backoffs.get(agent, {}).get(label)))
        return fresh_evidence(entry, record, current, changed)
    except (AttributeError, ValueError, TypeError):
        return False


def reading_failed(entry, agent, label, backoffs, current):
    """Whether the program failed after this value was read. A session reading that is not overdue came later."""
    try:
        return (backoff_record(label, backoffs[agent][label])["error"] not in ("", "unfinished")  # may still run
                and not (entry["source"] == SESSION and not overdue(entry, current)))
    except (KeyError, TypeError, ValueError):
        return False


def status_lines(strict=False, *, snap=None, environment=True, include_expired=False, routing=False,
                 display=False):
    """The status lines every quota consumer reads. `strict` (the merge check's fallback evidence) raises ValueError
    on unreadable or malformed state, so it never reads as no reading; a missing state folder is still no reading.
    Routing can corroborate timestamps with backoff records from the same locked cache snapshot. `display` (the
    `status` command) marks a value as unknown when the reading after it failed."""
    try:
        with state_folder(read_only=not routing, shared=routing) as folder:
            cache = read_cache(folder, strict=strict)
            limits = limit_markers(folder)
            unlimited = no_limits(folder, snap)
            try:
                backoffs = read_json(folder, "backoff.json") if limits or routing or display else {}
            except FileNotFoundError:
                backoffs = {}
            except (OSError, ValueError, OverflowError):
                if strict:
                    raise
                backoffs = {}
        try:
            changed = quota_changed_at(snap) if routing else None
        except (OSError, ValueError, OverflowError):
            changed = None
        lines = [f"Quota claude/{label}: no plan limits (no reading)" for label in sorted(unlimited)]
        for agent, marked in limits.items():
            end = limited_until(agent, marked, cache, now(), backoffs)
            if end:
                lines.append(f"Quota {agent}: rate-limit marker {marked}; out of quota until {stamp(end)} (advisory)")
        threshold = machine_settings.quota_threshold(snap)
        floors = weekly_floors() if snap is None and environment else weekly_floors(snap, environment=environment)
        for agent, labels in cache.items():
            for label, entry in labels.items():
                current = now()
                pools = "; ".join(f"{g['name']} {g['window']}: " +
                                  (f"reset passed at {g['reset_time']}" if not include_expired
                                   and timestamp(g['reset_time']) <= current else
                                   f"{percent_text(g['remaining_fraction'])} remaining, resets {g['reset_time']}")
                                  for g in entry["groups"])
                floor = floors.get(f"{agent}/{label}")
                lines.append(f"Quota {agent}/{label}: measured {entry['measured']}; {pools}" +
                             (f"; weekly floor {floor}%" if floor else "") +
                             (f"; threshold {threshold}%" if threshold != DEFAULT_THRESHOLD else "") +
                             (" (unverified: reset passed or future measurement)" if not fresh(entry, current) else "") +
                             (" (unknown: the last reading failed)" if display and reading_failed(
                                 entry, agent, label, backoffs, current) else ""))
                if changed is not None and routing_fresh(entry, agent, label, backoffs, current, changed):
                    lines.append(f"Fresh cached quota {agent}/{label}: {entry['measured']}")
            lines.extend(workspace_warnings(agent, labels))
        return lines or ["Quota: unverified (no reading)."]
    except FileNotFoundError:
        return ["Quota: unverified (no reading)."]
    except (OSError, ValueError, TypeError, KeyError) as error:
        if routing and isinstance(error, BlockingIOError):
            return status_lines(strict, snap=snap, environment=environment, include_expired=include_expired)
        if strict:
            raise ValueError("quota state unreadable") from error
        return ["Quota: unverified (no reading)."]


def routing_evidence(*, environment=True, snap=None, include_expired=False):
    """Return (status lines, configured labels) from one quota binding, or discard the lines.

    E4 can pass the pair to routing instead of loading status and labels independently. Bracket the
    state read with settings loads: a rebind can publish while a consumer already holds old cache bytes.
    Matrix routing uses environment=False, keeping its canonical floor view.
    Recorded outcomes use expired groups to recognize that their wait has ended.
    """
    before = snap if snap is not None else machine_settings.load(canonical_only=True)
    lines = status_lines(snap=before, environment=environment, include_expired=include_expired, routing=True)
    after = machine_settings.load(canonical_only=True)

    def binding(snap):
        executable = config(snap) if environment else canonical_config(snap=snap)
        return (snap.state("quota_probe"), machine_settings.quota_revision(snap),
                canonical_config(inventory=True, snap=snap), executable, weekly_floors(snap, environment=environment),
                machine_settings.quota_threshold(snap))

    labels = configured_labels(snap=after)
    if binding(before) != binding(after) or after.state("quota_probe") in {"missing", "invalid", "unsupported"}:
        return ["Quota: unverified (no reading)."], labels
    return lines, labels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status")
    read = sub.add_parser("read")
    read.add_argument("--family", choices=tuple(SOURCES), required=True)
    read.add_argument("--max-age-minutes", type=int, default=15)
    args = parser.parse_args()
    if args.action == "read":
        from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
        refuse_in_worker_mode()
    try:
        if args.action == "status":
            refresh_status()
        lines = status_lines(display=True) if args.action == "status" else read_family(args.family, args.max_age_minutes)
        print("\n".join(lines))
    except Exception:
        if args.action == "read":
            print(f"Quota {args.family}/default: unverified; age unknown")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
