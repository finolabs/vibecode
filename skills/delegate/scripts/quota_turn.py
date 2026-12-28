"""Claude Code's local, per-session typed quota exception mark."""

from contextlib import ExitStack, contextmanager, suppress
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
from itertools import islice
import json
import os
import re
import stat
import time

import data_root as dr

FOLDER = "state/quota-turn"
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_AGE_NS = 24 * 60 * 60 * 10**9
SWEEP_LIMIT = 128


def digest(value):
    if isinstance(value, str) and 0 < len(value) <= 256 and "\0" not in value:
        try:
            return hashlib.sha256(value.encode()).hexdigest()
        except UnicodeError:
            pass
    return None


@contextmanager
def locked_marks(*, create=False):
    with dr.data_folder(FOLDER, private=True, create=create) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX)
        yield folder


def read_mark(folder, session):
    name = f"{session}.json"
    info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    if info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("unsafe quota turn mark")
    mark = json.loads(dr.read_file(folder, name, 256))
    if (not isinstance(mark, dict) or set(mark) != {"turn", "time"} or not isinstance(mark["turn"], str)
            or not DIGEST.fullmatch(mark["turn"]) or type(mark["time"]) is not int
            or not 0 < mark["time"] <= time.time_ns()):
        raise ValueError("invalid quota turn mark")
    return mark


def remove_mark(folder, session):
    try:
        os.unlink(f"{session}.json", dir_fd=folder)
    except FileNotFoundError:
        pass


def prune_marks(folder, cutoff):
    with os.scandir(folder) as entries:
        for entry in islice(entries, SWEEP_LIMIT):
            key, suffix = os.path.splitext(entry.name)
            if suffix != ".json" or not DIGEST.fullmatch(key):
                continue
            with suppress(OSError, ValueError, TypeError, RecursionError):
                if read_mark(folder, key)["time"] < cutoff:
                    remove_mark(folder, key)


def update(session, turn, command):
    try:
        from quota_probe import config

        create = bool(command and turn and config())
    except Exception:
        turn, create = None, False
    if command and not create:
        turn = None
    try:
        with locked_marks(create=create) as folder:
            try:
                try:
                    previous = read_mark(folder, session)
                except FileNotFoundError:
                    previous = None
                if previous is not None and previous["turn"] == turn:
                    return
                remove_mark(folder, session)
                if create:
                    now = time.time_ns()
                    payload = json.dumps({"turn": turn, "time": now}).encode()
                    dr.atomic_write(folder, f"{session}.json", payload)
                    with suppress(OSError):
                        prune_marks(folder, now - MAX_AGE_NS)
            except Exception:
                remove_mark(folder, session)
    except FileNotFoundError:
        pass


@contextmanager
def held_mark(session):
    """Keep a matching mark current through the caller's ledger append."""
    with ExitStack() as state:
        marked = False
        try:
            if (key := digest(session)) is not None:
                folder = state.enter_context(locked_marks())
                marked = read_mark(folder, key)["time"] >= time.time_ns() - MAX_AGE_NS
        except (OSError, ValueError, TypeError, RecursionError):
            pass
        if not marked:
            state.close()
        yield marked
