#!/usr/bin/env python3
"""Record a shadow verdict for one ended dispatch. Never act on it."""
import fcntl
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


def log_status(ident):
    root = log_scan.run_log_folder()
    named_log = re.compile(re.escape(ident) + r'-.+\.(?:json|log)')
    try:
        os.lstat(root)  # Do not create a missing run-log folder.
        with log_scan.folder_descriptor(root) as folder:
            names = [name for name in os.listdir(folder) if named_log.fullmatch(name)]
        if len(names) == 1:
            return log_scan.scan(root / names[0], root)['status']
    except (OSError, ValueError):
        pass
    return 'not_scanned'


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
        # Lock the stable directory, not the file that atomic_write replaces.
        fcntl.flock(folder, fcntl.LOCK_EX)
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


if __name__ == '__main__' and len(sys.argv) == 2:
    drain(sys.argv[1])
