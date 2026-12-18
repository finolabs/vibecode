"""Private output records shared by the hook, reader and purge."""
from contextlib import ExitStack, contextmanager
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import time

import data_root as dr
from git_metadata import opened
from run_env import worker_mode
from secret_patterns import MAX_BYTES

THRESHOLD = 4096
STORE_LIMIT = 256 * 1024 * 1024
MAX_AGE = 24 * 3600
STORE = "output"
STATE = "state"
COUNTERS = "output-cut-health.json"
SAVINGS = "output-cut-savings.json"
SAVINGS_LIMIT = 256 * 1024
SAVINGS_DAYS = 8
DAY_SECONDS = 86400
ZERO_SAVINGS = (0, 0, 0)
KINDS = ("test", "diff", "git-log", "json", "page", "log", "other")
SESSION = re.compile(r"[0-9a-f]{16}-[0-9a-f]{16}")
RECORD = re.compile(r"([1-9][0-9]*)-(" + "|".join(KINDS) + r")\.txt")
RUN = re.compile(r"fnl-run-[0-9a-f]{16}")
TEMP_PARENT = f"output-cut-{os.getuid()}"


def project_digest(cwd):
    from project_store import identity, identity_digest
    _, repo = identity(cwd)
    return identity_digest(repo.main)[:16] if repo else "0" * 16


def session_digest(session):
    return hashlib.sha256(session.encode()).hexdigest()[:16]


def session_name(cwd, session):
    return f"{project_digest(cwd)}-{session_digest(session)}"


def find_command(session):
    script = shlex.quote(str(Path(__file__).absolute().with_name("output.py")))
    return f"python3 -I {script} find --session {shlex.quote(session)} WORDS"


def run_scoped():
    return worker_mode() or "FNL_SHARED_SANDBOX_RUN" in os.environ


def output_scopes():
    return (False,) if run_scoped() else (False, True)  # canonical, then Codex's temporary fallback


def counter_folder(parent, store):
    return store if run_scoped() else parent


def counter_bytes(folder, name, limit):
    raw, info = dr.read_file_stat(folder, name, limit)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or len(raw) > limit):
        raise ValueError("unsafe output counters")
    return raw


def savings_days(folder, today):
    try:
        raw = counter_bytes(folder, SAVINGS, SAVINGS_LIMIT)
    except FileNotFoundError:
        return {}
    try:
        days = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    if (not isinstance(days, dict) or len(days) > SAVINGS_DAYS
            or any(not re.fullmatch(r"[0-9]{1,8}", day) or not isinstance(sessions, dict)
                   for day, sessions in days.items())
            or any(not re.fullmatch(r"[0-9a-f]{16}", sid) or not isinstance(row, list) or len(row) != 3
                   or any(type(n) is not int or not 0 <= n < 2**63 for n in row)
                   for sessions in days.values() for sid, row in sessions.items())):
        return {}
    return {day: sessions for day, sessions in days.items() if 0 <= today - int(day) < SAVINGS_DAYS}


def add_savings(folder, changes):
    """Under the store lock, add kept-out, reopened and added bytes for each session digest."""
    if not changes:
        return
    try:
        today = int(time.time()) // DAY_SECONDS
        days = savings_days(folder, today)
        sessions = days.setdefault(str(today), {})
        for sid, delta in changes.items():
            sessions[sid] = [a + b for a, b in zip(sessions.get(sid, ZERO_SAVINGS), delta)]
        raw = json.dumps(days, separators=(",", ":")).encode()
        if len(raw) <= SAVINGS_LIMIT:
            dr.atomic_write(folder, SAVINGS, raw)
    except (OSError, ValueError):
        pass


def savings_totals(session):
    today = int(time.time()) // DAY_SECONDS
    try:
        with open_parent() as (path, parent), ExitStack() as stack:
            store = stack.enter_context(open_store(path, parent)) if run_scoped() else None
            days = savings_days(counter_folder(parent, store), today)
    except (OSError, ValueError):
        return None
    if not any(days.values()):
        return None
    sid = session_digest(session) if session else None
    current = tuple(map(sum, zip(ZERO_SAVINGS, *(rows.get(sid, ZERO_SAVINGS) for rows in days.values()))))
    recent = tuple(map(sum, zip(ZERO_SAVINGS, *(row for day, rows in days.items()
                                              if today - int(day) < 7 for row in rows.values()))))
    return current, recent


def parent_path():
    if run_scoped():
        run = Path(os.environ.get("TMPDIR", ""))
        if not run.is_absolute() or ".." in run.parts or not RUN.fullmatch(run.name):
            raise ValueError("invalid run folder")
        return run
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid data root")
    return root / STATE


@contextmanager
def open_parent(*, create=False, lock=False, temporary=False):
    if temporary:
        base = Path(os.environ.get("TMPDIR", ""))
        if not base.is_absolute() or ".." in base.parts:
            raise FileNotFoundError("no temporary output folder")
        # macOS may spell its system temporary path through /var or /tmp.
        base = base.resolve(strict=True)
        with opened(base, directory=True, search=True) as root:
            with dr.descend(root, TEMP_PARENT, create=create, private=True) as fd:
                if lock:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                path = base / TEMP_PARENT
                if not os.path.samestat(os.fstat(fd), path.stat(follow_symlinks=False)):
                    raise ValueError("output parent changed")
                yield path, fd
        return
    path = parent_path()
    if run_scoped():
        parent = opened(path, directory=True)
    else:
        parent = dr.data_folder(STATE, create=create)
    with parent as fd:
        info = os.fstat(fd)
        if run_scoped() and stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("unsafe run folder")
        if lock:
            fcntl.flock(fd, fcntl.LOCK_EX)
        if not os.path.samestat(info, path.stat(follow_symlinks=False)):
            raise ValueError("output parent changed")
        yield path, fd


@contextmanager
def open_store(path, parent, *, create=False):
    created = False
    if create:
        try:
            os.mkdir(STORE, 0o700, dir_fd=parent)
            created = True
        except FileExistsError:
            pass
    with dr.descend(parent, STORE, private=True) as store:
        if created and sys.platform == "darwin":
            import subprocess
            try:
                if os.path.samestat(os.fstat(store), (path / STORE).stat(follow_symlinks=False)):
                    subprocess.run(["/usr/bin/tmutil", "addexclusion", str(path / STORE)],
                                   env={}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=0.1, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
        yield store


def check_record(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > MAX_BYTES):
        raise ValueError("unsafe output file")


def remove_record(folder, name, info):
    current = os.stat(name, dir_fd=folder, follow_symlinks=False)
    check_record(current)
    if (current.st_dev, current.st_ino, current.st_ctime_ns) != (info.st_dev, info.st_ino, info.st_ctime_ns):
        raise ValueError("output file changed")
    os.unlink(name, dir_fd=folder)


def inventory(store, *, only=None):
    files = []
    for session in ([only] if only is not None else os.listdir(store)):
        if session in (COUNTERS, SAVINGS) and run_scoped():
            continue
        if not SESSION.fullmatch(session):
            raise ValueError("unknown output folder")
        with dr.descend(store, session, private=True) as folder:
            for name in os.listdir(folder):
                match = RECORD.fullmatch(name)
                if not match:
                    raise ValueError("unknown output file")
                info = os.stat(name, dir_fd=folder, follow_symlinks=False)
                check_record(info)
                files.append((session, name, int(match[1]), info))
    return files


def compact_outputs(cwd, session, budget):
    if len(session) > 256 or budget <= 0:
        return ""
    command = find_command(session)
    if any(ord(char) < 32 or ord(char) == 127 for char in command):
        return ""
    files = []
    for temporary in output_scopes():
        try:
            with open_parent(temporary=temporary) as (path, parent), open_store(path, parent) as store:
                files = inventory(store, only=session_name(cwd, session))
        except (OSError, ValueError, RuntimeError):
            continue
        if files:
            break  # numbers restart in each store, so one list never mixes them
    oldest = time.time_ns() - MAX_AGE * 10**9
    recent = sorted((row for row in files if row[3].st_mtime_ns >= oldest),
                    key=lambda row: (row[3].st_mtime_ns, row[2]), reverse=True)[:5]
    rows = [f"#{number} {RECORD.fullmatch(name)[2]} {info.st_size} B" for _, name, number, info in recent]
    while rows:
        text = "\nStored outputs: " + ", ".join(rows) + f"\nFind: {command}\n"
        if len(text) <= budget:
            return text
        rows.pop()
    return ""


def trim(store, files, incoming=0, *, expire_only=False):
    if incoming > min(MAX_BYTES, STORE_LIMIT):
        raise ValueError("output store full")
    total = sum(info.st_size for _, _, _, info in files)
    oldest = time.time_ns() - MAX_AGE * 10**9
    for session, name, _, info in sorted(files, key=lambda row: row[3].st_mtime_ns):
        if info.st_mtime_ns >= oldest and (expire_only or total + incoming <= STORE_LIMIT):
            break
        with dr.descend(store, session, private=True) as folder:
            remove_record(folder, name, info)
            if not os.listdir(folder):
                os.rmdir(session, dir_fd=store)
        total -= info.st_size


def record_name(number, kind):
    return f"{number}-{kind}.txt"


@contextmanager
def new_record(store, session, name, data, *, sample=False):
    with dr.descend(store, session, create=True, private=True) as folder:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        saved = False
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            yield
            saved = not sample
        finally:
            if not saved:
                os.unlink(name, dir_fd=folder)
                if not os.listdir(folder):
                    os.rmdir(session, dir_fd=store)


def purge(store):
    """Remove records and empty session folders, keeping entries this store does not own."""
    removed = 0
    for session in os.listdir(store) if store is not None else ():
        if not SESSION.fullmatch(session):
            continue
        with ExitStack() as stack:
            try:
                folder = stack.enter_context(dr.descend(store, session, private=True))
            except FileNotFoundError:
                continue
            for name in os.listdir(folder):
                if RECORD.fullmatch(name):
                    try:
                        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
                        remove_record(folder, name, info)
                    except FileNotFoundError:
                        continue
                    removed += 1
            if not os.listdir(folder):
                os.rmdir(session, dir_fd=store)
    return removed
