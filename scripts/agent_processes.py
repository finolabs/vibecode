#!/usr/bin/env python3
"""Read bounded process-group CPU usage for the load guard."""
import math
import os
import selectors
import signal
import stat
import subprocess
import time
from collections import defaultdict

LIMIT = 256 * 1024
SECONDS = 2


def resolve_ps():
    for path in ('/usr/bin/ps', '/bin/ps'):
        try:
            info = os.lstat(path)
            if (stat.S_ISREG(info.st_mode) and info.st_uid == 0
                    and not info.st_mode & 0o022 and info.st_mode & 0o111):
                return path
        except OSError:
            pass
    return None


def group_load(group):
    """Return the child's group CPU (None if gone) and the largest other group CPU."""
    path = resolve_ps()
    if path is None:
        raise OSError('ps unavailable')
    totals = defaultdict(float)
    live = False
    for row in _run(path).splitlines():
        pgid, cpu, state = row.split()
        ident, amount = int(pgid), float(cpu)
        if ident < 0 or not math.isfinite(amount) or amount < 0:
            raise ValueError('invalid ps row')
        totals[ident] += amount
        if not math.isfinite(totals[ident]):
            raise ValueError('invalid ps group CPU')
        if ident == group and state[:1] not in (b'Z', b'X'):
            live = True
    own = totals.pop(group, None)
    return own if live else None, max(totals.values(), default=0)


def _run(path):
    # Separate -o options keep the empty headers unambiguous on macOS and Linux.
    args = ('-ax', '-o', 'pgid=', '-o', 'pcpu=', '-o', 'state=')
    process = subprocess.Popen([path, *args],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, cwd='/',
                               start_new_session=True)
    deadline, output = time.monotonic() + SECONDS, bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError()
                chunk = os.read(process.stdout.fileno(), min(65536, LIMIT + 1 - len(output)))
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > LIMIT:
                    raise ValueError('output cap')
        try:
            code = process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise TimeoutError() from None
        if code:
            raise OSError('exit')
        return bytes(output)
    finally:
        try:
            # An unreaped child reserves its pid. Never send a signal after wait() freed it.
            if process.returncode is None:
                os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.stdout.close()
        process.wait()
