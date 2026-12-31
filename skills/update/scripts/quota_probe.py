#!/usr/bin/env python3
"""Opt-in, bounded usage reads. Every number comes from a live reply and is never stored."""

import argparse
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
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
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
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
LOCK_WAIT = 5
RENEWAL_AGE = timedelta(minutes=30)
SUBSCRIPTION = re.compile(r"\byour subscription\b", re.I)  # not an API answer such as "only for subscription plans"
USAGE_LINE_ERRORS = {"line", "percent", "zone", "hour", "date", "missing line", "reset beyond window"}
CLAUDE_TEST_PROMPT = "Reply with OK."
SOURCES = {"agy": "agy-usage", "claude": "claude-usage", "codex": "codex-rate-limits"}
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
    """Whether a Codex reading repeats a known window. Durations other than 5 hours and a week are all named
    `unknown`, so distinct ones can share that name."""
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
        if float(used) > 100:
            raise ShapeError("percent")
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
def state_folder(*, create=False, shared=False):
    """The private state folder under its lock: shared while a program starts, exclusive for a change. Both are held
    briefly, so a caller waits for its turn; after LOCK_WAIT seconds BlockingIOError is raised."""
    with dr.data_folder("state/quota", create=create, private=True) as folder:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(folder, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        yield folder


def unique_keys(pairs):
    """`object_pairs_hook` that refuses a JSON object repeating a key, so an ambiguous file is never read."""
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
    if agent == "claude":  # otherwise every reading leaves a transcript; `agy` does not take the option
        argv.append("--no-session-persistence")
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


# A failed reading's reason is a fixed word from this file, so no reply text can reach it.
REASON = re.compile(r"[a-z][a-z -]{0,23}")
Reply = namedtuple("Reply", "state reason measured groups", defaults=("", None, ()))  # read, no-limits, unverified, off
REPLIES = {}  # this process's replies by (family, label, folder): one reply per install serves the whole command
MODELS = {}  # the models this process's `agy models` listed


class Unselected(Exception):
    """Setup removed the install, or turned the probe off, before its program started."""


def forget():
    """Drop this process's replies (tests)."""
    REPLIES.clear()
    MODELS.clear()


def offered_models():
    """The Antigravity models listed beside this command's reading, or None without a list."""
    return MODELS.get("agy")


def install_records(folder):
    """{Claude label: {"renewed": time, "limits": true}}, the only state kept. None when it cannot be read."""
    try:
        records = read_json(folder, "installs.json")["claude"]
        for label, record in records.items():
            if not LABEL.fullmatch(label) or record.keys() - {"renewed", "limits"} or record.get("limits", True) is not True:
                raise ValueError("record")
            if "renewed" in record:
                timestamp(record["renewed"])
        return records
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def update_record(folder, label, **fields):
    """Store one Claude install's facts, and drop installs that are no longer recorded. The caller holds the exclusive
    lock and has checked the install's binding under it (`ask`'s `admit`). An unreadable file proves nothing, so then
    every install counts as one that has shown a plan limit."""
    records, recorded = install_records(folder), config().get("claude", {}).get("configs", {})
    if records is None:
        records = {known: {"limits": True} for known in recorded}
    records = {known: record for known, record in records.items() if known in recorded}
    if fields.items() <= records.get(label, {}).items():
        return
    records.setdefault(label, {}).update(fields)
    write_json(folder, "installs.json", {"claude": records})


def shown_limits(label):
    with state_folder(create=True, shared=True) as folder:
        records = install_records(folder)
    return records is None or "limits" in records.get(label, {})


def note_limits(label, admit):
    try:
        with admit(shared=False) as folder:
            update_record(folder, label, limits=True)
    except (OSError, ValueError):
        pass  # the reading itself stands


def renew_login(entry, label, admit):
    """Run the fixed one-turn call, so the program can renew its login: at most once per install in 30 minutes, and
    never when that time cannot be stored first."""
    @contextmanager
    def reserved():
        with admit(shared=False) as folder:
            current = now()
            record = (install_records(folder) or {}).get(label, {})
            if "renewed" in record and abs(current - timestamp(record["renewed"])) < RENEWAL_AGE:
                raise ProgramRefused("renewed recently")
            update_record(folder, label, renewed=stamp(current))
            yield

    try:
        command("claude", entry, label, reserved, renew=True)
    except (OSError, OverflowError, ValueError, Unselected, subprocess.SubprocessError):
        pass  # the program can renew its login before the short turn fails


def ask(agent, label, entry, selected):
    """One install's live reply. A failed try is repeated once at once."""
    @contextmanager
    def admit(shared=True):
        with state_folder(create=True, shared=shared) as folder:  # setup changes the installs under the exclusive lock
            if not selected():
                raise Unselected()
            yield folder

    reason = ""
    for last in (False, True):
        try:
            measured = now()
            groups = parse(agent, command(agent, entry, label, admit), measured)
            if agent == "claude":
                note_limits(label, admit)
            if fresh({"measured": stamp(measured), "groups": groups}, now()):
                return Reply("read", "", stamp(measured), groups) if selected() else Reply("off")
            reason = "reset passed"
        except Unselected:
            return Reply("off")
        except ProgramRefused as refusal:
            reason = str(refusal)
        except NoLimitsError as reply:
            try:
                if reply.args[0] != "subscription" and not shown_limits(label):
                    return Reply("no-limits") if selected() else Reply("off")
            except (OSError, ValueError):
                pass  # unknown history: a failed reading
            reason = "no usage lines"
        except ShapeError as shape:
            reason = shape.args[0] if shape.args else "shape"
            if agent == "claude" and reason in USAGE_LINE_ERRORS:
                try:
                    note_limits(label, admit)  # usage lines this version cannot read still prove plan limits
                except Unselected:
                    return Reply("off")
            if agent == "claude" and not last and not isinstance(shape, PromptError):
                renew_login(entry, label, admit)
        except (TimeoutError, subprocess.TimeoutExpired):
            reason = "timeout"
        except OverflowError:
            reason = "output-limit"
        except (OSError, ValueError, RuntimeError):
            reason = "execution"
    return Reply("unverified", reason if REASON.fullmatch(reason) else "execution")


def list_models(entry, selected):
    """The models the installed `agy` offers, or None."""
    @contextmanager
    def admit():
        with state_folder(create=True, shared=True):
            if not selected():
                raise Unselected()
            yield

    try:
        raw = command("agy", entry, "default", admit, models=True)
        fields = (line.partition("\t") for line in raw.decode("utf-8").split("\n"))
        pattern = agy_model_pattern()
        return sorted({model for model, tab, _ in fields if tab and pattern.fullmatch(model)})
    except (OSError, ValueError, KeyError, IndexError, OverflowError, Unselected, subprocess.SubprocessError):
        return None


def read_installs(wanted):
    """{(family, label): Reply} for every wanted install, from replies this process received. The programs not asked
    yet run side by side, so the wait is that of the slowest one. An unselected install, or the off switch, is `off`.

    A reset can pass while a slower install still answers. So when the last reply is in, one instant judges the whole
    set: a reply whose reset has passed by then becomes a failed reading, on its own. Every later check takes that
    verdict and reads no clock again."""
    configs = config()
    wanted = list(dict.fromkeys((_agent(family), label) for family, label in wanted))

    def key(agent, label):
        return agent, label, configs[agent]["configs"][label]

    def bound(agent, label):
        """Whether the install is still selected with the same folder, asked again at each launch and reply."""
        folder = configs[agent]["configs"][label]
        return lambda: config().get(agent, {}).get("configs", {}).get(label, ...) == folder

    chosen = [(agent, label) for agent, label in wanted if label in configs.get(agent, {}).get("configs", {})]
    missing = [pair for pair in chosen if key(*pair) not in REPLIES]
    if missing:
        with ThreadPoolExecutor(len(missing) + 1) as pool:
            models = [pool.submit(list_models, configs[agent], bound(agent, label)) for agent, label in missing if agent == "agy"]
            answers = [pool.submit(ask, agent, label, configs[agent], bound(agent, label)) for agent, label in missing]
            for pair, answer in zip(missing, answers):
                REPLIES[key(*pair)] = answer.result()
            for listing in models:
                MODELS["agy"] = listing.result()
        decided = now()
        for known, reply in REPLIES.items():
            if reply.state == "read" and not fresh({"measured": reply.measured, "groups": reply.groups}, decided):
                REPLIES[known] = Reply("unverified", "reset passed")
    return {pair: REPLIES[key(*pair)] if pair in chosen else Reply("off") for pair in wanted}


def reply_lines(replies, snap=None):
    """The text every quota consumer reads: one line per install, then the workspace warnings."""
    lines, threshold, floors = [], machine_settings.quota_threshold(snap), weekly_floors(snap)
    for (agent, label), reply in replies.items():
        if reply.state == "read":
            floor = floors.get(f"{agent}/{label}")
            lines.append(f"Quota {agent}/{label}: measured {reply.measured}; " + "; ".join(
                f"{g['name']} {g['window']}: {percent_text(g['remaining_fraction'])} remaining, resets {g['reset_time']}"
                for g in reply.groups) + (f"; weekly floor {floor}%" if floor else "")
                + (f"; threshold {threshold}%" if threshold != DEFAULT_THRESHOLD else ""))
        elif reply.state == "no-limits":
            lines.append(f"Quota {agent}/{label}: no plan limits (no reading)")
        else:
            lines.append(f"Quota {agent}/{label}: {reply.state}" + (f"; reason {reply.reason}" if reply.reason else ""))
    for agent in dict.fromkeys(agent for agent, _ in replies):
        lines.extend(workspace_warnings(agent, {label: reply.groups for (family, label), reply in replies.items()
                                                if family == agent and reply.state == "read"}))
    return lines


def status_lines(family=None):
    """Ask every recorded install, or one family's, now."""
    recorded = canonical_config()
    agents = recorded if family is None else {family: recorded.get(family, {"configs": {"default": None}})}
    return (reply_lines(read_installs((agent, label) for agent, entry in agents.items() for label in entry["configs"]))
            or ["Quota: unverified (no reading)."])


WORKSPACE_PREFIX = "Quota workspace warning: "
WORKSPACE_SUFFIX = " look like the same account or workspace"


def workspace_warnings(family, readings):
    """Compare the groups in this snapshot without inferring a shared quota or storing an identity."""
    matching = {}
    for label, groups in readings.items():
        signature = tuple(sorted((g["window"], g["remaining_fraction"], g["reset_time"]) for g in groups))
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


def fresh(entry, current):
    """An install's reading expires at its earliest group reset, never by fixed age. `read_installs` asks this once for
    a command's whole set of replies."""
    return (timestamp(entry["measured"]) <= current and bool(entry["groups"])
            and all(timestamp(g["reset_time"]) > current
                    and reset_within_window(g, timestamp(entry["measured"])) for g in entry["groups"]))


# The quota decision for this command's live replies (docs/specs/routing-resolver.md). It reads `reply_lines` output.
DEFAULT_THRESHOLD = machine_settings.DEFAULT_QUOTA_THRESHOLD
OUT_PERCENT = 10  # Raw quota evidence for same-family security fallback.
CLAUDE_POOLS = {"session", "week-all"}  # `week-model` has no mapping to the routed model
STATES = ("ok", "unknown", "out")
READING = re.compile(r"Quota (claude|codex|agy)/([^:]+): measured ([^;]+); (.+)")
POOL = re.compile(r"([a-zA-Z0-9_-]+) ([^:;]+): (\d+(?:\.\d+)?)% remaining, resets ([^ ;]+)")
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
    """The state and drop reason for one install's quota reading. Without `current` the reading stands as
    `read_installs` decided it, and only its form is checked."""
    try:
        current = current or timestamp(measured)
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
    """The best expected install's state."""
    agent = _agent(family)
    if agent not in SOURCES:
        return "unknown", None
    quota_exception = quota_exception and labels is not None
    readings = {}
    for line in lines:
        unlimited = UNLIMITED.fullmatch(line)
        if unlimited and agent == "claude":
            readings[unlimited[1]] = ("ok", None)
            continue
        match = READING.fullmatch(line)
        if match and match[1] == agent:
            excepted = quota_exception and match[2] in labels
            decision = install_decision(match[4], match[3], family, pool, current, quota_exception=excepted)
            if excepted and decision[0] == "out":
                return decision  # A matching zero cannot be hidden by another label for this install.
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


# The merge check's same-family fallback evidence (docs/specs/routing-resolver.md decision 12): only live replies of
# this command show a family out.
def live_evidence(families=None):
    """The recorded installs and the live reply of each one of these families (None: every family). A config that
    cannot be read raises ValueError."""
    configs = canonical_config(inventory=True, strict=True)
    agents = configs if families is None else {_agent(family) for family in families}
    return {"configs": configs, "replies": read_installs(
        (agent, label) for agent, entry in configs.items() if agent in agents for label in entry["configs"])}


def live_out(evidence, family, pool=None, installs=()):
    """Whether `family` is shown out for a run that spends `pool` (Antigravity's model pool; None: every bucket must
    be spent): every install the config records for it answered with a pool the run spends below OUT_PERCENT of its
    raw remaining fraction (`read_installs` has already failed an expired reply). `installs` holds one tuple of alternative
    quota labels per install the assignment matrix can route to (`review_route.install_labels`); each must be recorded.
    Anything else is not out."""
    agent = _agent(family)
    labels = (evidence["configs"].get(agent) or {}).get("configs") or {}
    if not labels or any(not any(label in labels for label in names) for names in installs):
        return False
    for label in labels:
        reply = evidence["replies"].get((agent, label), Reply("off"))
        if reply.state != "read":
            return False
        if agent == "claude":
            spent = [g for g in reply.groups if g["name"] in CLAUDE_POOLS]
        elif agent == "agy" and pool is not None:
            spent = [g for g in reply.groups if g["name"] == pool]
        else:
            spent = reply.groups
        low = [g for g in spent if exact_percent(g["remaining_fraction"]) < OUT_PERCENT]
        if not low or agent == "agy" and pool is None and len(low) != len(spent):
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
    """True for a usable 5h window, False for a reading without one, or None without either."""
    if not labels:
        return None
    agent, states = _agent(family), set()
    for line in lines:
        unlimited = UNLIMITED.fullmatch(line)
        if agent == "claude" and unlimited and unlimited[1] in labels:
            return None
        match = READING.fullmatch(line)
        if not match or match[1] != agent or match[2] not in labels:
            continue
        if install_state(match[4], match[3], family, pool) != "ok":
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="ask every recorded install now")
    read = sub.add_parser("read", help="ask one family's installs now")
    read.add_argument("--family", choices=tuple(SOURCES), required=True)
    read.add_argument("--max-age-minutes", type=int, help="ignored; accepted for one release")
    args = parser.parse_args()
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    try:
        print("\n".join(status_lines(getattr(args, "family", None))))
    except Exception:
        print("Quota: unverified (no reading).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
