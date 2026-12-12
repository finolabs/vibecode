#!/usr/bin/env python3
"""Opt-in Antigravity PreInvocation stop; size only, local, fail open."""

MESSAGE = 'The conversation is large. Run /compact, or start a fresh session with a short handover, then continue.'
STOP = {'injectSteps': [{'errorMessage': {'userMessage': MESSAGE}}], 'terminationBehavior': 'terminate'}


def limit_bytes(text=None):
    """The effective stop limit, or the legacy view of explicitly supplied host text."""
    from settings import Snapshot, compaction_stop
    return compaction_stop(Snapshot(text) if text is not None else None)


def read_event():
    if sys.stdin.isatty():
        return None
    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError):
        raw = sys.stdin.buffer.read(65537)
    else:
        deadline, raw = time.monotonic() + 0.5, b''
        while len(raw) <= 65536:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
                return None
            chunk = os.read(fd, min(8192, 65537 - len(raw)))
            if not chunk:
                break
            raw += chunk
    return json.loads(raw) if len(raw) <= 65536 else None


def safe_mark(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 64)


def decide(event):
    if os.environ.get('FNL_COMPACT_STOP') == 'off':
        return {}
    if (not isinstance(event, dict) or type(event.get('invocationNum')) is not int
            or event['invocationNum'] != 0):
        return {}
    limit = limit_bytes()
    if limit is None:
        return {}
    session, value = event.get('conversationId'), event.get('transcriptPath')
    if (not isinstance(session, str) or not re.fullmatch(r'[0-9a-f-]{36}', session)
            or not isinstance(value, str)):
        return {}
    path = Path(value)
    info = path.lstat()  # Never open the transcript, even to measure it.
    if not stat.S_ISREG(info.st_mode):
        return {}
    expected = (dr.account_home() / '.gemini/antigravity-cli/brain' / session
                / '.system_generated/logs/transcript_full.jsonl')
    if not path.is_absolute() or path.resolve(strict=True) != expected:
        return {}
    size = info.st_size
    name = hashlib.sha256(session.encode('utf-8')).hexdigest()[:16] + '.json'
    with dr.data_folder('state/compact-stop', create=size > limit, private=True) as folder:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            info = os.lstat(name, dir_fd=folder)
        except FileNotFoundError:
            mark = None
        else:
            if not safe_mark(info):
                return {}
            mark = json.loads(dr.read_file(folder, name, 64))
            if type(mark) is not int or mark < 0:
                return {}
        if mark is not None and size < mark:
            if not safe_mark(os.lstat(name, dir_fd=folder)):
                return {}
            os.unlink(name, dir_fd=folder)
            os.fsync(folder)
            return {}
        if size <= limit or (mark is not None and (size * 10 < mark * 11 or size - mark < 20000)):
            return {}
        files = []
        for entry in os.listdir(folder):
            if re.fullmatch(r'[0-9a-f]{16}\.json', entry):
                info = os.lstat(entry, dir_fd=folder)
                if not safe_mark(info):
                    return {}
                if entry != name:
                    files.append((info.st_mtime, entry))
        dr.atomic_write(folder, name, str(size).encode('ascii'))
        # Reserve one slot for the current mark regardless of other mtimes.
        for _, entry in sorted(files)[:max(0, len(files) - 199)]:
            if not safe_mark(os.lstat(entry, dir_fd=folder)):
                return {}
            os.unlink(entry, dir_fd=folder)
        return STOP


def main():
    global fcntl, hashlib, json, os, Path, re, select, stat, sys, time, dr
    output = '{}'
    try:
        # Imports and path resolution must fail open during plugin updates too.
        import sys
        sys.dont_write_bytecode = True
        import fcntl
        import hashlib
        import json
        import os
        from pathlib import Path
        import re
        import select
        import stat
        import time
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import data_root as dr

        if sys.argv[1:] == ['--host', 'antigravity', '--event', 'PreInvocation']:
            output = json.dumps(decide(read_event()), separators=(',', ':'))
    except Exception:
        pass
    try:
        print(output)
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
