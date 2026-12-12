#!/usr/bin/env python3
"""Record a shadow verdict for one ended dispatch. Never act on it."""
from contextlib import contextmanager
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import ledger
import log_scan

NAME = 'event-drain.jsonl'
LOCK = 'event-drain.lock'
MAX_ROWS = 2000


def evidence(root, ident):
    kind, code, head = None, None, 'unknown'
    try:
        data = dr.read_file(root, 'ledger.jsonl', 16 * 1024 * 1024).decode('utf-8')
    except (OSError, ValueError):
        return kind, code, head
    for line in data.split('\n'):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get('id') != ident:
            continue
        event = row.get('event')
        bound = None
        if event == 'ended' and ledger.valid_ended(row):
            if code in (None, 0):  # A recorded failure still decides if other evidence is missing.
                code = row['exit']
        elif event == 'start' and ledger.REQUIRED['start'] <= row.keys() and row['kind'] in ledger.KINDS:
            kind = row['kind']
            bound = row.get('head')
        elif event == 'bind' and ledger.BIND <= row.keys():
            # Session-only bind lines have no dispatch id. Never infer a head from their checkout.
            bound = row['head']
        elif event == 'finish' and ledger.REQUIRED['finish'] <= row.keys():
            bound = row.get('head', row.get('reviewed_head'))
        if isinstance(bound, str) and re.fullmatch(r'[0-9a-f]{40}', bound):
            head = bound
    return kind, code, head


@contextmanager
def open_folder(root):
    """A run-log folder opened without creating any part of its path; missing raises FileNotFoundError."""
    root = Path(root)
    if not root.is_absolute() or '..' in root.parts:
        raise ValueError('refused')
    fd = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in root.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError('refused')
        yield fd
    finally:
        os.close(fd)


def find_log(ident):
    """(folder, name) of the run's one log across the supported folders and names; None when absent or ambiguous."""
    named_log = re.compile(re.escape(ident) + r'(?:-.+\.(?:json|log)|\.log)')
    found = []
    for root in log_scan.run_log_folders():
        try:
            with open_folder(root) as folder:
                found += [(root, name) for name in os.listdir(folder) if named_log.fullmatch(name)]
        except FileNotFoundError:
            continue
    return found[0] if len(found) == 1 else None


def scan_log(root, name):
    """The scanner's status for one log, reopening nothing that could create a folder; a vanished log is unscanned."""
    try:
        with open_folder(root) as folder:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            try:
                info = log_scan.check_file(fd)
                result = log_scan.scan_descriptor(fd)
                log_scan.same_file(folder, name, info)
            finally:
                os.close(fd)
        return result['status']
    except (OSError, ValueError):
        return 'not_scanned'


def log_status(ident):
    try:
        found = find_log(ident)
    except (OSError, ValueError):
        return 'not_scanned'
    return scan_log(*found) if found else 'not_scanned'


def verdict(ident, kind, code):
    if code not in (None, 0):
        return 'escalate', 'failed'
    if kind is not None and code == 0:
        status = log_status(ident)
        if status == 'findings':
            return 'escalate', 'scan'
        if status == 'no_findings':
            return ('route', 'review-done') if kind == 'review' else ('record', 'run-done')
    return 'escalate', 'missing-evidence'


def append_shadow(root, row):
    with dr.descend(root, 'state', create=True, private=True) as folder:
        # Serialize drain writers only, on a lock file of their own: never the shared `state` folder, and never the
        # shadow file that atomic_write replaces.
        lock = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
        try:
            info = os.fstat(lock)
            if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_uid != os.getuid() or info.st_nlink != 1):
                raise ValueError('unsafe lock file')
            fcntl.flock(lock, fcntl.LOCK_EX)
            write_shadow(folder, row)
        finally:
            os.close(lock)


def write_shadow(folder, row):
    try:
        info = os.stat(NAME, dir_fd=folder, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid() or info.st_nlink != 1):
            raise ValueError('unsafe shadow file')
        lines = dr.read_file(folder, NAME, 512 * 1024).splitlines()
    except FileNotFoundError:
        lines = []
    if any(json.loads(line)['id'] == row['id'] for line in lines):
        return
    lines.append(json.dumps(row, separators=(',', ':')).encode('utf-8'))
    dr.atomic_write(folder, NAME, b'\n'.join(lines[-MAX_ROWS:]) + b'\n')


def drain(ident):
    if not re.fullmatch(r'd[0-9]{8}-[0-9]{6}-[0-9a-f]{4}', ident):
        return
    try:
        with dr.data_folder() as root:
            kind, code, head = evidence(root, ident)
            decision, reason = verdict(ident, kind, code)
            append_shadow(root, dict(ts=ledger.now(), id=ident, head=head, verdict=decision, reason=reason))
    except Exception:
        pass  # Shadow work is best-effort and emits no diagnostics.


def remove_own_copy():
    """`delegate_env.py` runs this worker from a private `state/drain-<random>` copy (spec I.8); remove that copy."""
    folder = Path(__file__).resolve().parent
    if folder.name.startswith('drain-') and folder.parent.name == 'state':
        import shutil
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == '__main__' and len(sys.argv) == 2:
    try:
        drain(sys.argv[1])
    finally:
        remove_own_copy()
