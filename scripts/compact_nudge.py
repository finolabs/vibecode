#!/usr/bin/env python3
"""Codex UserPromptSubmit: one handover reminder near automatic compaction."""
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

INPUT_LIMIT = 64 * 1024
TAIL = 256 * 1024
MAX_MARKS = 200
MARK_LIMIT = 32
TOKENS = (1000, 10000000)
FOLDER = "state/compaction-nudge"
MESSAGE = ("Save the tidy handover and write back decisions and lessons. "
           "Continue your work and let Codex compact automatically.\n")


def transcript_tail(value, sessions):
    """Bytes of the last 256 KiB of a regular, non-symlink file inside `sessions`, else None."""
    if not isinstance(value, str) or not os.path.isabs(value) or "\0" in value:
        return None
    path = Path(value)
    real = Path(os.path.realpath(path))
    root = Path(os.path.realpath(sessions))
    if root not in real.parents:
        return None
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode):
        return None
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            return None
        start = max(0, opened.st_size - TAIL)
        os.lseek(fd, start, os.SEEK_SET)
        data, size = bytearray(), 0
        while size < TAIL:
            chunk = os.read(fd, TAIL - size)
            if not chunk:
                break
            data.extend(chunk)
            size += len(chunk)
        if start:
            data = data[data.find(b"\n") + 1:] if b"\n" in data else bytearray()
        return bytes(data)
    finally:
        os.close(fd)


def codex_home(environ):
    selected = environ.get("CODEX_HOME", "")
    if os.path.isabs(selected):
        return Path(selected)
    import data_root as dr
    return dr.account_home() / ".codex"


def codex_usage(tail):
    """(used, window) from the latest `token_count` event with info; no other field is kept."""
    lines = tail.split(b"\n")
    if not tail.endswith(b"\n"):
        lines = lines[:-1]  # only complete lines
    for line in reversed(lines):
        if b'"token_count"' not in line:
            continue
        try:
            entry = json.loads(line)
        except (ValueError, UnicodeError, RecursionError):
            continue
        payload = entry.get("payload") if isinstance(entry, dict) else None
        if not isinstance(payload, dict) or payload.get("type") != "token_count":
            continue
        info = payload.get("info")
        if not isinstance(info, dict):
            continue
        last = info.get("last_token_usage")
        used = last.get("total_tokens") if isinstance(last, dict) else None
        window = integer(info.get("model_context_window"))
        if type(used) is int and 0 < used <= 100000000 and window is not None:
            return used, window
        return None
    return None


def codex_threshold(home, window):
    """min(top-level model_auto_compact_token_limit, 9/10 of the window), as Codex resolves it; None when unreadable."""
    from compact_setup import read_settings
    default = window * 9 // 10
    path = home / "config.toml"
    if not os.path.lexists(path):
        return default
    raw = read_settings(path)
    if raw is None:
        return None
    try:
        import tomllib
        data = tomllib.loads(raw.decode("utf-8"))
    except (ImportError, ValueError, UnicodeError, RecursionError):
        return None
    configured = data.get("model_auto_compact_token_limit")
    if configured is None:
        return default
    configured = integer(configured)
    if configured is None:
        return None
    return min(configured, default)


def integer(value):
    return value if type(value) is int and TOKENS[0] <= value <= TOKENS[1] else None


def safe_mark(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1 and info.st_size <= MARK_LIMIT)


def decide(session, used, limit):
    """Claim one reminder under the private directory lock before printing it."""
    import data_root as dr
    from compaction_bands import configured
    name = hashlib.sha256(session.encode()).hexdigest()[:16]
    band = configured()[0]
    reached = used * 100 >= band * limit
    try:
        with dr.data_folder(FOLDER, create=reached, private=True) as folder:
            fcntl.flock(folder, fcntl.LOCK_EX)
            try:
                info = os.stat(name, dir_fd=folder, follow_symlinks=False)
            except FileNotFoundError:
                if not reached:
                    return False
                marks = []
                for entry in os.listdir(folder):
                    if re.fullmatch(r"[0-9a-f]{16}", entry):
                        marks.append((os.stat(entry, dir_fd=folder, follow_symlinks=False).st_mtime_ns, entry))
                for _, entry in sorted(marks)[:max(0, len(marks) - MAX_MARKS + 1)]:
                    os.unlink(entry, dir_fd=folder)
            else:
                if not safe_mark(info):
                    return False
                raw = dr.read_file(folder, name, MARK_LIMIT).decode("ascii")
                if not re.fullmatch(r"0|[1-9][0-9]{0,9}", raw):
                    return False
                previous_limit, previous_band = divmod(int(raw), 100)
                if previous_limit and not (900 <= previous_limit <= TOKENS[1] and 50 <= previous_band <= 98):
                    return False
                if previous_limit and not reached and used * 100 < previous_limit * previous_band:
                    # A sampled count below both bands re-arms the reminder after compaction.
                    dr.atomic_write(folder, name, b"0")
                if limit <= previous_limit or not reached:
                    return False
            # One integer encodes the threshold and band. Old two-band marks have no threshold.
            dr.atomic_write(folder, name, str(limit * 100 + band).encode("ascii"))
            return True
    except FileNotFoundError:
        return False


def main(argv=()):
    try:
        argv = list(argv)
        if argv != ["--host", "codex"]:
            return 0
        environ = os.environ
        if environ.get("FNL_COMPACT_NUDGE", "").strip().lower() == "off":
            return 0
        from run_env import worker_mode
        if worker_mode(environ):
            return 0  # a delegated run's context is its coordinator's to manage (docs/specs/worker-mode.md)
        raw = sys.stdin.buffer.read(INPUT_LIMIT + 1)
        if len(raw) > INPUT_LIMIT:
            return 0
        event = json.loads(raw)
        if not isinstance(event, dict):
            return 0
        session = event.get("session_id")
        if (not isinstance(session, str) or not 0 < len(session) <= 128
                or not isinstance(event.get("transcript_path"), str)):
            return 0
        home = codex_home(environ)
        tail = transcript_tail(event["transcript_path"], home / "sessions")
        found = codex_usage(tail) if tail is not None else None
        if found is None:
            return 0
        used, window = found
        limit = codex_threshold(home, window)
        if limit is not None and decide(session, used, limit):
            os.write(1, MESSAGE.encode("ascii"))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except BaseException:
        pass
    raise SystemExit(0)
