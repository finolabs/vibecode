#!/usr/bin/env python3
"""Admit heavy commands or light commands in shared slots on this machine.

`run [--label L] [--pass-env NAME]... -- <command...>` waits for the machine-wide lock and for load and memory to
allow a start, then runs the command and returns its exit status. A command the heavy-job gate's patterns mark heavy
holds one of the heavy locks, and so does a run that asks for more than 15 minutes. Any other command holds the main
lock shared plus one of `Light slots` slot files, starts at or below the lower of `Light load` and `Load limit`, and waits while a heavy job holds or waits for a lock.
Beside one heavy job of another repository it can start too: it holds the second heavy lock shared when that job has the
main lock, and the main lock shared when that job has the second one (docs/specs/heavy-memory-slots.md part C). A light
run that gives no time stops after 15 minutes, or after the saved `max_minutes` when that is lower.
On macOS the whole window before the start needs acceptable pressure (normal, or warning without low free memory) and swap-outs averaging at most the limit.
An unreadable swap-out reading waits. When pressure is unreadable, light commands can use a free-memory estimate of
at least 4 GB and the configured minimum, even with the exclusive lock. Plain targeted unittests use their own
minimum. Admission by estimate keeps the full swap-out window. Three consecutive polls without readable pressure
end admission with exit 75 for heavy commands and for other light commands when the estimate is also unreadable.
Only a plain targeted unittest can start on the first normal poll. After admission its process group
must stay within the sampled RSS ceiling (exit 125 on an over-limit or unreadable sample). `status` reports whether the lock is
held, the light slots in use, the load limits and light-slot count with their sources, and whether a heavy job is
waiting. Exit 64: detached work refused; 75: admission ended
without a start; 76: command already passed at this head; 77: a pause is active (`pause.py`, checked at entry and
again with the lock held; a missing, invalid or expired marker or any error means not paused); 78: the lock location
is unsafe; 124: stopped after the maximum run time; 2: bad usage. Exit 75 means no command ran;
exit 77 means a pause refused the start; a command that itself exits 75, 76 or 77 is reported as 1.

`run --batch [--max-minutes-each N] -- python3 -m unittest <module>...` is admitted as its modules would be one by one
and runs each module as its own child. A heavy batch runs one module at a time under one exclusive lock. A
light batch runs up to `--jobs N` at once (default `auto`: the machine's light slots): each extra worker is a batch of
its own over a share of the modules, with its own admission, lock and light slot, so the machine-wide cap and a waiting
heavy job's turn hold; one that finds no slot at once runs nothing and its modules run in the first worker.
`--together a,b` keeps modules that depend on each other in one worker, in that order. One receipt covers them all.
Before each later module a cheap recheck (one-minute load and pressure level, no swap-out window) waits with the
lock held, up to the wait cap. If a heavy job is waiting, a light worker releases its slot and shared lock between
modules. The first worker queues for ordinary light admission within its remaining admission wait budget and batch
time limit. Extra workers hand their unfinished modules back. The batch reports any unstarted modules as `NOT RUN`. Each
module has its own maximum run time; `--max-minutes` then caps the whole batch. It prints one `=== <module> rc=<n>
<seconds>s <outcome>` line per module, one `=== batch:` summary line and the failure summary of `test_summary.py`
(never the raw output, which it keeps privately as a batch in a repository), and exits 0 when every module passed or
failed only tests in the baseline, 128 + the signal after a signal, else 1. `--baseline <ref>` compares against the
failing test ids of the merge base of <ref> and HEAD, cached per commit and built once in a temporary worktree under
the data root's private state.

The lock is a kernel advisory lock on one regular file in the plugin's fixed anchor folder, so it does not move
when the data root is relocated. The wrapper holds it until the command's process group is empty or the maximum
run time ends. The kernel locks are taken on read-only descriptors that the command inherits (the main lock and a
light run's slot, never the intent lock or a writable descriptor), so a killed wrapper leaves them held for as long as
the command or a process that kept them runs. The wrapper keeps the only writable descriptor and writes the holder
record through it: the lock file (a light run's slot file) records the command's process group, and a later start
still waits for as long as that group is alive, however old the record is, which covers members that closed the
inherited descriptors. A recycled process group id can keep a start waiting until the wait cap
(exit 75); the message says why and `status` shows it. A worker that starts its own session or process group and
closes the inherited descriptors is not tracked. The lock keeps cooperating jobs apart; it does not stop code running
as the same user from reopening the lock files or releasing an advisory lock. Nothing here prints or stores the
environment or the command, except that in worker mode a plain targeted unittest also adds one run to the dispatch's
test receipt (`record.append_test_run`): the head, the checkout identity digest, whether it ran at the checkout's top
level and with extra environment names, the clean state before and after, the module names, the exit code and counts,
and the time (docs/specs/worker-mode.md).
"""
import argparse
import base64
from contextlib import closing, suppress
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import select
import selectors
import signal
import stat
import subprocess
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I
from artificial_load import artificial_load
from heavy_gate_hook import UNREADABLE_UNITTEST_GROUP, unittest_targets
import data_root
import record as pass_records
from host_limits import HEAVY_DEFAULTS as DEFAULTS, heavy_limit_details, heavy_limits, light_load_limit
import parallel_slots as slots
import run_env

LOCK_NAME = 'heavy.lock'
SECOND_NAME = 'heavy-2.lock'
SECOND_MEMORY_GB = 12
SECOND_MIN_AGE = 60
INTENT_NAME = 'heavy-intent.lock'
SLOT_NAME = 'light-%d.lock'
SLOT_MAX = 6
LIGHT_MINUTES = 15  # a run that asks for more is a heavy job; a light run that gives no time stops after this long
LABEL = re.compile(r'[A-Za-z0-9 ._-]{1,40}')
CODE = re.compile(r'[A-Za-z0-9_-]{1,40}')
DISPATCH = re.compile(r'[A-Za-z0-9-]{1,40}')
POLL_SECONDS = 15
SHARE_WAIT_SECONDS = 5  # an extra worker of a batch gives up on a light slot this soon
PID_LIMIT = 2 ** 31
PS_LIMIT = 256 * 1024
PGREP_PIDS = 200
EXE = re.compile(r'[A-Za-z0-9._+-]{1,40}')
PRESSURE_LEVELS = {1: 'normal', 2: 'warning', 4: 'critical'}
MODULE = re.compile(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*', re.ASCII)
ALREADY_PASSED = 76
RESERVED = (75, ALREADY_PASSED, 77)  # heavy_run's own no-command codes
TOOLS = {'vm_stat': '/usr/bin/vm_stat', 'ps': '/bin/ps', 'memory_pressure': '/usr/bin/memory_pressure',
         'sysctl': '/usr/sbin/sysctl', 'pgrep': '/usr/bin/pgrep'}


class Refused(Exception):
    """The lock location is not a private regular file owned by this account."""


def limits():
    """Machine defaults with saved overrides."""
    return heavy_limits()[0]


def read_load():
    try:
        return os.getloadavg()[0]
    except OSError:
        return None


PROBE_DEADLINE = None  # the monotonic cap for memory probes between batch modules


class ProbeLate(subprocess.SubprocessError):
    """The recheck's cap passed before a probe could start; the probe is skipped and reads as unreadable."""


def probe_timeout():
    """Seconds one memory probe may take: 5, cut to the time left before a batch recheck's cap. Called as the last
    argument before each launch, after the environment is prepared; raises ProbeLate when no time is left."""
    if PROBE_DEADLINE is None:
        return 5
    left = PROBE_DEADLINE - time.monotonic()
    if left <= 0:
        raise ProbeLate('the wait cap ended before the probe')
    return min(5, left)


def probe_late():
    return PROBE_DEADLINE is not None and time.monotonic() >= PROBE_DEADLINE


def read_free_gb():
    """Free GB by the kernel's own figure, else by the `vm_stat` estimate; None when neither is readable."""
    kernel = kernel_free_gb()
    if kernel is not None or probe_late():
        return kernel
    return vm_stat_free_gb()


def kernel_free_gb():
    """`memory_pressure` free percentage times `hw.memsize`, in GB; None when either cannot be read or parsed.

    Only the one percentage line (0 to 100) and the byte count are parsed; nothing else is kept."""
    try:
        env = run_env.environment()
        pressure = subprocess.run([TOOLS['memory_pressure']], env=env, capture_output=True, text=True,
                                  timeout=probe_timeout())
        if probe_late():
            return None
        sized = subprocess.run([TOOLS['sysctl'], '-n', 'hw.memsize'], env=env, capture_output=True, text=True,
                               timeout=probe_timeout())
        if pressure.returncode != 0 or sized.returncode != 0:
            return None
        found = re.search(r'^System-wide memory free percentage:\s*(\d{1,3})%', pressure.stdout, re.MULTILINE)
        total = int(sized.stdout.strip())
        if found is None or int(found[1]) > 100 or total <= 0:
            return None
        return int(found[1]) / 100 * total / 2 ** 30
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return None


def vm_stat_free_gb():
    """Memory the kernel can give back without a start-time cost, in GB, from `vm_stat`; None when unreadable.

    free + the larger of (inactive + speculative) and the file-backed pages. File-backed pages (the clean file cache,
    speculative ones included) are droppable even while active, which inactive + speculative alone misses; taking the
    larger of the two avoids counting the same page twice. Purgeable pages are not added: they can already sit inside
    the inactive count and their overlap cannot be measured, so the fallback stays conservative. Compressed memory is
    never added: it is already holding data. The file-backed line is optional (0 when absent)."""
    try:
        done = subprocess.run([TOOLS['vm_stat']], env=run_env.environment(), capture_output=True, text=True,
                              timeout=probe_timeout())
        if done.returncode != 0:
            return None
        page = int(re.search(r'page size of (\d+) bytes', done.stdout)[1])
        if page <= 0:
            return None

        def pages(label, required=True):
            found = re.search(r'^%s:\s+(\d+)' % label, done.stdout, re.MULTILINE)
            if found is None and required:
                raise ValueError(label)
            return int(found[1]) if found else 0

        total = pages('Pages free') + max(pages('Pages inactive') + pages('Pages speculative'), pages('File-backed pages', False))
        return total * page / 2 ** 30
    except (OSError, subprocess.SubprocessError, TypeError, ValueError, IndexError):
        return None


def memory_gates_available():
    """True where the kernel readings the pressure and swap-out gates use exist (macOS)."""
    return sys.platform == 'darwin'


def read_pressure():
    """'normal', 'warning' or 'critical' from `kern.memorystatus_vm_pressure_level`; None when unreadable."""
    try:
        done = subprocess.run([TOOLS['sysctl'], '-n', 'kern.memorystatus_vm_pressure_level'], env=run_env.environment(),
                              capture_output=True, text=True, timeout=probe_timeout())
        if done.returncode != 0:
            return None
        return PRESSURE_LEVELS.get(int(done.stdout.strip()))
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return None


def read_swapout_bytes():
    """Bytes swapped out since boot, from the `vm_stat` Swapouts count and page size; None when unreadable."""
    try:
        done = subprocess.run([TOOLS['vm_stat']], env=run_env.environment(), capture_output=True,
                              timeout=probe_timeout(), text=True)
        if done.returncode != 0:
            return None
        page = int(re.search(r'page size of (\d+) bytes', done.stdout)[1])
        return int(re.search(r'^Swapouts:\s+(\d+)', done.stdout, re.MULTILINE)[1]) * page
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return None


def estimate_minimum(config, unit_test):
    return config['memory_gb'] if unit_test else max(config['memory_gb'], 4)


class MemoryWatch:
    """Pressure and swap-out readings across the polls of one wait.

    A start needs acceptable pressure at every poll for the whole window and swap-outs since the newest earlier sample
    at least a window old averaging at most the limit. Each poll is stamped when its readings have completed. A
    blocking pressure, an unreadable required reading, or a falling swap-out count restarts the window.

    A plain targeted unit test starts at the first poll that reads normal pressure and enough free memory: it is small
    and its group is stopped at its own memory ceiling (docs/specs/heavy-jobs.md part F)."""

    def __init__(self, *, light=False, unit_test=False):
        self.use_estimate = light or unit_test
        self.unit_test = unit_test
        self.missing_reading_polls = 0
        self.healthy_since = None
        self.samples = []

    def reason(self, config, now=None, *, free=None):
        if not memory_gates_available():
            return None
        return self.check(config, read_pressure(), free, now)

    def check(self, config, level, free, now=None):
        window, limit = config['memory_window_seconds'], config['swapout_mb_per_second']
        swapped = read_swapout_bytes()
        missing = level is None and not self.unit_test and (not self.use_estimate or free is None)
        self.missing_reading_polls = self.missing_reading_polls + 1 if missing else 0
        blocked = level == 'critical' or (level == 'warning' and free is not None and free < config['memory_gb'])
        minimum = estimate_minimum(config, self.unit_test)
        pressure_unknown = level is None and (not self.use_estimate or free is None or free < minimum)
        now = time.monotonic() if now is None else now
        if swapped is not None and self.samples and swapped < self.samples[-1][1]:
            self.samples, self.healthy_since = [], None
        if blocked or pressure_unknown or swapped is None:
            self.healthy_since = None
        elif self.healthy_since is None:
            self.healthy_since = now
        if swapped is not None:
            self.samples.append((now, swapped))
        if pressure_unknown:
            if self.use_estimate and not self.unit_test and free is not None:
                return 'memory minimum %.1f GB exceeds free memory %.1f GB' % (minimum, free)
            return 'memory pressure is unreadable'
        if blocked:
            return 'memory pressure is %s' % level
        if swapped is None:
            return 'the swap-out count is unreadable'
        if level == 'normal' and self.unit_test and free is not None and free >= config['memory_gb']:
            return None
        if now - self.healthy_since < window:
            return 'memory pressure has been acceptable for %d of %d s' % (now - self.healthy_since, window)
        old = [sample for sample in self.samples if now - sample[0] >= window and sample[0] < now]
        if not old:
            return 'the swap-out rate needs %d s of readings' % window
        since, base = old[-1]
        self.samples = self.samples[self.samples.index(old[-1]):]
        rate = (swapped - base) / (now - since) / 2 ** 20
        if rate > limit:
            return 'swap-out %.1f MB/s over %d s is above %.1f MB/s' % (rate, now - since, limit)
        return None


def heavy_run_action(words):
    """True for `[/usr/bin/env] python* [options] .../heavy_run.py [options] run`; the program word must be Python."""
    if words and words[0] == '/usr/bin/env':
        words = words[1:]
    if not words or not os.path.basename(words[0]).lower().startswith('python'):
        return False
    rest = [word for word in words[1:] if not word.startswith('-')]
    if not rest or os.path.basename(rest[0]) != 'heavy_run.py':
        return False
    after = words[words.index(rest[0]) + 1:]
    after = [word for word in after if word != '--poll' and not re.fullmatch(r'[0-9.]+', word)]
    return after[:1] == ['run']


def bounded_output(argv):
    """(exit code, text) of a fixed-path program, read to at most PS_LIMIT bytes within five seconds.

    None when the output is larger than the limit; a timeout or read failure raises. The whole process group is
    killed and reaped on every path."""
    process = subprocess.Popen(argv, env=run_env.environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    deadline, output = time.monotonic() + 5, bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError()
                chunk = os.read(process.stdout.fileno(), min(65536, PS_LIMIT + 1 - len(output)))
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > PS_LIMIT:
                    return None
        code = process.wait(timeout=max(0, deadline - time.monotonic()))
        return code, output.decode('utf-8', errors='replace')
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.stdout.close()
        process.wait()


def mac_group_rss_bytes(group):
    """Read the launched group's RSS through macOS libproc, without launching ps inside the sandbox."""
    import ctypes
    import errno

    # sys/proc_info.h: struct proc_taskinfo, returned by PROC_PIDTASKINFO.
    class TaskInfo(ctypes.Structure):
        _fields_ = [('virtual_bytes', ctypes.c_uint64), ('resident_bytes', ctypes.c_uint64),
                    ('cpu_times', ctypes.c_uint64 * 4), ('task_counters', ctypes.c_int32 * 12)]

    lib = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    lib.proc_listpids.argtypes = (ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int)
    lib.proc_pidinfo.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
    pids = (ctypes.c_int * (PGREP_PIDS + 1))()
    deadline = time.monotonic() + 5
    size = lib.proc_listpids(2, group, pids, ctypes.sizeof(pids))  # PROC_PGRP_ONLY, result in bytes
    if size <= 0 or size >= ctypes.sizeof(pids) or size % ctypes.sizeof(ctypes.c_int):
        return None  # denied, empty, or potentially truncated
    info, total = TaskInfo(), None
    for pid in pids[:size // ctypes.sizeof(ctypes.c_int)]:
        if pid <= 0 or time.monotonic() >= deadline:
            return None
        ctypes.set_errno(0)
        count = lib.proc_pidinfo(pid, 4, 0, ctypes.byref(info), ctypes.sizeof(info))
        if count != ctypes.sizeof(info):
            if count <= 0 and ctypes.get_errno() == errno.ESRCH:
                continue  # this member exited after enumeration
            return None
        total = (total or 0) + info.resident_bytes
    return total if time.monotonic() < deadline else None


def group_rss_bytes(group):
    """Collect one bounded numeric snapshot. An incomplete or unavailable reading is unknown."""
    try:
        if sys.platform == 'darwin':
            return mac_group_rss_bytes(group)
        listed = bounded_output([TOOLS['ps'], '-ax', '-o', 'pgid=', '-o', 'rss='])
        if listed is None or listed[0] != 0:
            return None
        total = None
        for line in listed[1].splitlines():
            pgid, kib = map(int, line.split())
            if kib < 0 or pgid < 0:
                return None
            if pgid == group:
                total = (total or 0) + kib * 1024
        return total
    except (OSError, ValueError, ImportError, AttributeError, subprocess.SubprocessError):
        return None


def read_waiting_ps():
    """Command lines of the processes that mention `heavy_run.py`, or None when they cannot be read.

    A whole `ps` listing is not bounded (about 450 KB on a busy machine with long command lines), so `pgrep -f`
    first names the few candidate pids and `ps -p` then prints only their lines."""
    found = bounded_output([TOOLS['pgrep'], '-f', r'heavy_run\.py'])
    if found is None:
        return None
    code, text = found
    if code == 1 and not text.strip():
        return ''
    if code != 0:
        return None
    pids = [word for word in text.split() if word.isdigit() and int(word) < PID_LIMIT]
    if len(pids) > PGREP_PIDS:
        return None  # more candidates than one bounded listing holds: unknown, never a count that misses a runner
    if not pids:
        return ''
    listed = bounded_output([TOOLS['ps'], '-o', 'pid=,command=', '-p', ','.join(pids)])
    if listed is None:
        return None
    code, text = listed
    # `ps -p` exits 1 when one of the pids ended meanwhile but still prints the others.
    return text if code == 0 or (code == 1 and text.strip()) else None


def waiting_count():
    """Number of other `heavy_run.py run` processes, from `ps`; None when it cannot be read. Counts only; no text kept."""
    try:
        output = read_waiting_ps()
        if output is None:
            return None
        count = 0
        for line in output.splitlines():
            words = line.split()
            if len(words) < 3 or not words[0].isdigit() or int(words[0]) == os.getpid():
                continue
            if heavy_run_action(words[1:]):
                count += 1
        return count
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def open_lock(name=LOCK_NAME):
    """Open a lock file under the fixed anchor; refuse anything but a private regular file we own."""
    fd = None
    for attempt in range(5):
        try:
            with data_root.anchor_folder(create=True) as folder:
                fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=folder)
            break
        except FileNotFoundError as error:
            # Two processes creating the file at the same instant can make macOS report a missing file once.
            if attempt == 4:
                raise Refused('lock location refused') from error
            time.sleep(0.01 * (attempt + 1))
        except (OSError, ValueError) as error:
            raise Refused('lock location refused') from error
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or info.st_mode & 0o077):
        os.close(fd)
        raise Refused('lock location refused')
    return fd


def open_twin(fd, name):
    """A second, read-only open file description of the lock file `fd` has open, with the same safety checks. It is
    the one that takes the kernel lock, so the command can inherit the lock without a writable descriptor."""
    twin = open_record(name)
    if twin is None:
        raise Refused('lock location refused')
    info, mine = os.fstat(twin), os.fstat(fd)
    if (info.st_dev, info.st_ino) != (mine.st_dev, mine.st_ino):
        os.close(twin)
        raise Refused('lock location refused')
    return twin


def lock_identity():
    fd = open_lock()
    try:
        info = os.fstat(fd)
        return info.st_dev, info.st_ino
    finally:
        os.close(fd)


def lock_state(name=LOCK_NAME):
    """'held' or 'free' from a non-blocking probe; 'refused' when the location is unsafe.

    For the main lock, 'held' means a heavy job holds it; light runs sharing it leave it 'free'."""
    try:
        fd = open_lock(name)
    except Refused:
        return 'refused'
    try:
        return 'held' if held_exclusively(fd) else 'free'
    finally:
        os.close(fd)


def intent_state():
    """'held' while a heavy run waits (heavy waiters hold the intent lock shared), 'admitting' while only a light run's
    admission holds it (exclusively), 'free', or 'refused' when the location is unsafe."""
    try:
        fd = open_lock(INTENT_NAME)
    except Refused:
        return 'refused'
    try:
        return intent_lock_state(fd)
    finally:
        os.close(fd)


def intent_lock_state(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return 'admitting'
        fcntl.flock(fd, fcntl.LOCK_UN)
        return 'held'
    fcntl.flock(fd, fcntl.LOCK_UN)
    return 'free'


def held_exclusively(fd):
    """True while another open file holds an exclusive lock on `fd`'s file (a shared probe would block)."""
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    fcntl.flock(fd, fcntl.LOCK_UN)
    return False


def slot_held(index):
    """True while a light run holds slot `index`; False when free, missing or its location is refused. The probe opens
    the slot read-only, as exclusive admission does, so a sandbox that allows only the main lock still sees it."""
    try:
        fd = open_record(SLOT_NAME % index)
    except Refused:
        return False
    if fd is None:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def slot_orphaned(index):
    """True when free slot `index` records a live process group whose wrapper stopped. Read-only, like `slot_held`."""
    try:
        fd = open_record(SLOT_NAME % index)
    except Refused:
        return False
    if fd is None:
        return False
    try:
        return previous_group_running(fd, strict=True)
    finally:
        os.close(fd)


def heavy_patterns(text):
    """The `Heavy command:` patterns under `## Heavy jobs` in `text` (an empty list: the built-in list); None when a
    line is empty or `shlex` cannot split it."""
    import shlex
    patterns, in_section = [], False
    for line in text.splitlines():
        if line.startswith('## '):
            in_section = line.strip() == '## Heavy jobs'
            continue
        entry = line.strip()
        entry = entry[2:] if entry.startswith('- ') else entry
        if in_section and entry.startswith('Heavy command:'):
            try:
                words = shlex.split(entry[len('Heavy command:'):])
            except ValueError:
                return None
            if not words:
                return None
            patterns.append(words)
    return patterns


def unittest_discovery(argv):
    """`python -m unittest` or `python3 -m unittest` with a `discover` argument in any letter case (spec part B)."""
    return (len(argv) > 3 and argv[0].rsplit('/', 1)[-1] in ('python', 'python3') and argv[1:3] == ['-m', 'unittest']
            and any(word.lower() == 'discover' for word in argv[3:]))


def heavy_command(argv):
    """True when the heavy-job gate's matcher marks the command heavy: the machine settings' heavy commands (on a
    legacy install the host config's `Heavy command:` patterns), else the built-in list; unittest discovery in any letter case is always heavy. The host config is read once, and
    an unreadable or unparsable user pattern list makes every command heavy (fail closed)."""
    import heavy_gate_hook as gate
    import settings
    try:
        snap = settings.load(canonical_only=True)
    except (OSError, ValueError, UnicodeError):
        snap = None
    if snap is not None and snap.source is not None:
        # After conversion the patterns live in settings.json (`heavy_jobs.gate.commands`), as the gate reads them.
        patterns = settings.heavy_gate(snap)[1]
    else:
        # The snapshot's own host text, so the check and the match use one read.
        patterns = heavy_patterns(snap.host() if snap is not None else '')
    if patterns is None or unittest_discovery(argv):
        return True
    return gate.heavy(argv, patterns)


def mac_process_age(pid):
    """Whole seconds since the process started, from `sysctl` kern.proc.pid; None when it is gone or unreadable."""
    import ctypes
    import struct
    name, raw = (ctypes.c_int * 4)(1, 14, 1, pid), ctypes.create_string_buffer(648)  # one struct kinfo_proc
    size = ctypes.c_size_t(len(raw))
    try:
        failed = ctypes.CDLL(None).sysctl(name, 4, raw, ctypes.byref(size), None, ctypes.c_size_t(0))
    except (OSError, AttributeError):
        return None
    if failed or size.value != len(raw) or struct.unpack_from('i', raw, 40)[0] != pid:  # p_pid
        return None
    return max(0, int(time.time() - struct.unpack_from('q', raw, 0)[0]))  # p_starttime.tv_sec


def process_age(pid):
    """Seconds since the process started, from `ps`; None when it is gone or unreadable. The macOS shared sandbox
    refuses `ps`, so a run inside it reads the kernel's own start time."""
    try:
        try:
            done = subprocess.run([TOOLS['ps'], '-o', 'etime=', '-p', str(pid)], env=run_env.environment(),
                                  capture_output=True, timeout=5, text=True)
        except OSError:
            return mac_process_age(pid) if sys.platform == 'darwin' else None
        match = re.fullmatch(r'\s*(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)\s*', done.stdout)
        days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
        return ((days * 24 + hours) * 60 + minutes) * 60 + seconds
    except (OSError, subprocess.SubprocessError, AttributeError, ValueError):
        return None


def repository():
    try:
        root = slots.find_root(os.getcwd())
        if root is not None:
            return slots.repository_code(root), root.name if slots.LABEL.fullmatch(root.name) else None
    except (OSError, ValueError):
        pass
    return None, None


def source(label, command, max_seconds, child=None, now=None, *, heavy=False):
    """What an investigator needs to find who started the job: no paths, no arguments, no environment values."""
    repo, name = repository()
    dispatch = os.environ.get('FNL_DISPATCH_ID')
    exe = os.path.basename(command[0]) if command else ''
    now = int(time.time() if now is None else now)
    return {'v': 1, 'pid': os.getpid(), 'child': child, 'started': now, 'deadline': now + int(max_seconds),
            'label': label, 'repo': repo, 'repo_name': name,
            'dispatch': dispatch if dispatch and DISPATCH.fullmatch(dispatch) else None,
            'exe': exe if EXE.fullmatch(exe) else None, **({'heavy': True} if heavy else {})}


def valid_record(data):
    """True only for a record whose every field has the expected type and format."""
    def whole(key, high=2 ** 40):
        value = data.get(key)
        return isinstance(value, int) and not isinstance(value, bool) and 1 <= value < high

    def text(key, pattern):
        value = data.get(key)
        return value is None or (isinstance(value, str) and pattern.fullmatch(value) is not None)

    return (isinstance(data, dict) and data.get('v') == 1 and whole('pid', PID_LIMIT) and whole('started') and whole('deadline')
            and data['deadline'] >= data['started'] and (data.get('child') is None or whole('child', PID_LIMIT))
            and isinstance(data.get('label'), str) and LABEL.fullmatch(data['label']) is not None
            and type(data.get('heavy', False)) is bool
            and text('repo', CODE) and text('repo_name', LABEL) and text('dispatch', DISPATCH) and text('exe', EXE))


def read_record(fd):
    return parse_record(os.pread(fd, 1024, 0))


def parse_record(raw):
    try:
        data = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError, RecursionError):
        return None
    return data if valid_record(data) else None


def group_alive(group):
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError, ValueError):
        return True
    return True


def read_holder(fd):
    try:
        data = read_record(fd)
    except OSError:
        return None
    if data is None:
        return None
    age = process_age(data['pid'])
    if age is None or time.time() - age > data['started'] + 5:
        return None
    return data


def ancestor_links():
    """Yield ancestor PIDs and groups as far as the kernel lets us read the chain."""
    try:
        if sys.platform == 'darwin':
            import ctypes
            lib = ctypes.CDLL('/usr/lib/libproc.dylib')
            info = (ctypes.c_uint32 * 16)()  # struct proc_bsdshortinfo in sys/proc_info.h
            lib.proc_pidinfo.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
        pid, seen = os.getppid(), {os.getpid()}
        while 0 < pid and pid not in seen:
            seen.add(pid)
            if sys.platform == 'darwin':
                size = ctypes.sizeof(info)
                if lib.proc_pidinfo(pid, 13, 0, ctypes.byref(info), size) != size or info[0] != pid:
                    return  # PROC_PIDT_SHORTBSDINFO
                parent, group = info[1:3]
            else:
                with open('/proc/%d/stat' % pid, 'rb') as process:
                    # The command name can contain spaces and parentheses.
                    parent, group = map(int, process.read(512).rpartition(b') ')[2].split()[1:3])
            yield pid, group
            pid = parent
    except (AttributeError, OSError, ValueError):
        return


def inside_run():
    """Only an exclusive holder with a readable record can identify a nested run."""
    ancestors = None
    for name in (LOCK_NAME, SECOND_NAME, *(SLOT_NAME % index for index in range(1, SLOT_MAX + 1))):
        try:
            fd = open_record(name)
            if fd is None:
                continue
            try:
                raw = os.pread(fd, 1024, 0)
                data = parse_record(raw)
                wrapper, child = (starting_pid(raw), None) if data is None else (data['pid'], data.get('child'))
                if wrapper is None:
                    continue
                if ancestors is None:
                    ancestors = tuple(ancestor_links())
                    if not ancestors:
                        return False
                if any(pid == wrapper or group == child for pid, group in ancestors) and held_exclusively(fd):
                    return True
            finally:
                os.close(fd)
        except (OSError, Refused):
            continue
    return False


def holder(name=LOCK_NAME):
    """The recorded source when its process is alive and started before the record; else None."""
    try:
        fd = open_record(name)
    except Refused:
        return None
    if fd is None:
        return None
    try:
        return read_holder(fd)
    finally:
        os.close(fd)


def heavy_holder():
    return holder() or holder(SECOND_NAME)


def whose(who):
    """Whether a holder record belongs to the repository of this run, in the fixed words verify_claim.py reads."""
    own = repository()[0]
    if not own or not who.get('repo'):
        return 'an unknown repository'
    return 'this repository' if who['repo'] == own else 'another repository'


def describe(data):
    """One investigator-friendly block; every value was validated when read."""
    now = int(time.time())
    lines = ['  label: %s' % data['label']]
    if data.get('repo') or data.get('repo_name'):
        lines.append('  repo: %s (%s)' % (data.get('repo_name') or 'unnamed', data.get('repo') or 'no code'))
    if data.get('dispatch'):
        lines.append('  dispatch: %s' % data['dispatch'])
    if data.get('exe'):
        lines.append('  command: %s' % data['exe'])
    lines.append('  pid: %d%s' % (data['pid'], ', child %d' % data['child'] if isinstance(data.get('child'), int) else ''))
    running = max(0, now - data['started'])
    limit = data['deadline'] - data['started']
    over = now - data['deadline']
    lines.append('  running: %d s of at most %d s%s' % (running, limit, ' (overdue by %d s)' % over if over > 0 else ''))
    return '\n'.join(lines)


REPORT_SECONDS = 60


def waiting_line(kind, waited, remaining, who=None, reason=None):
    """One queue report: the lock holder by its validated run label or dispatch id (else unknown), the elapsed wait,
    the wait budget left and the cause (lock, load, memory, orphan or cap)."""
    name = 'unknown'
    if who:
        name = 'dispatch %s' % who['dispatch'] if who.get('dispatch') else who['label']
    detail = '; ' + reason if reason and ('second heavy' in reason or BESIDE in reason) else ''
    return 'heavy_run: waiting on %s; holder %s; waited %d s; %d s of the wait budget left%s' % (
        kind, name, max(0, int(waited)), max(0, int(remaining)), detail)


def record(fd, data):
    """Publish the record, writing the rest after a short write; a record left partial reads as held (fail closed)."""
    raw = (json.dumps(data, separators=(',', ':')) + '\n').encode('utf-8')
    if len(raw) <= 1024:
        write_whole(fd, raw)


def write_whole(fd, raw):
    """Replace the file's text. The old text is cut only after the new one is written, so no reader finds it empty."""
    done = 0
    while done < len(raw):
        written = os.pwrite(fd, raw[done:], done)
        if written <= 0:
            break
        done += written
    os.ftruncate(fd, done)


def resource_wait(config, watch=None):
    """None when a start is allowed, else the reason to keep waiting. The memory watch is read at every call."""
    return resource_wait_kind(config, watch)[0]


def load_wait(config):
    load = read_load()
    if load is None:
        return 'load is unreadable'
    limit = float(config['load'])
    if load > limit:
        source = config.get('sources', {}).get('load')
        reason = f'load {load:.1f} is above {limit}'
        return f'{reason} ({source})' if source else reason
    return None


def resource_wait_kind(config, watch=None, *, second=False):
    """(reason, kind) to keep waiting, kind `load` or `memory`; (None, None) when the resources allow a start."""
    free = read_free_gb()
    memory = watch.reason(config, free=free) if watch is not None else None
    reason = load_wait(config)
    if reason is not None:
        return reason, 'load'
    if memory in ('memory pressure is warning', 'memory pressure is critical'):
        return memory, 'memory'
    if free is None and memory_gates_available():
        return 'free memory is unreadable', 'memory'
    if free is not None and free < config['memory_gb']:
        return 'memory minimum %.1f GB exceeds free memory %.1f GB' % (config['memory_gb'], free), 'memory'
    if second:
        # A unit test's own lower minimum does not count beside a heavy job.
        minimum = max(SECOND_MEMORY_GB, config['memory_gb'], config.get('heavy_memory_gb', 0))
        if free is None:
            return 'needs a free memory reading', 'memory'
        if free < minimum:
            return 'needs %.1f GB free memory (%.1f GB free)' % (minimum, free), 'memory'
    return (memory, 'memory') if memory is not None else (None, None)


TICKETS = 'heavy-waiting'
TICKET = re.compile(r'[1-9][0-9]{0,6}', re.ASCII)
TICKET_MAX_PID = 4194304
TICKET_SCAN = 200
QUEUE_CAP = 99


def metrics_module():
    import fnl_metrics
    return fnl_metrics


def enqueue():
    """(queue, ticket): other live waiters (capped) and this wrapper's ticket, only with metrics consent.

    (None, None) without consent, under the off rule, or when the ticket folder is refused; (None, ticket) when the
    count is unknown. The ticket is an empty file named by this pid in one owner-checked folder of the anchor."""
    try:
        metrics = metrics_module()
        if metrics.command_writes_off() or not metrics.enabled():
            return None, None
    except Exception:
        return None, None
    folder = None
    try:
        with data_root.anchor_folder(create=True) as anchor:
            try:
                os.mkdir(TICKETS, 0o700, dir_fd=anchor)
            except FileExistsError:
                pass
            folder = os.open(TICKETS, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=anchor)
        info = os.fstat(folder)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('ticket folder refused')
        name = str(os.getpid())
        handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        try:
            made = os.fstat(handle)
        finally:
            os.close(handle)
        ticket = (folder, name, made.st_dev, made.st_ino)
    except Exception:
        if folder is not None:
            os.close(folder)
        return None, None
    try:
        return queue_count(folder, name), ticket
    except Exception:
        return None, ticket


def queue_count(folder, own):
    """Live tickets of other wrappers, pruning dead ones; None past TICKET_SCAN entries."""
    count, examined = 0, 0
    copy = os.dup(folder)
    try:
        with os.scandir(copy) as entries:
            for entry in entries:
                examined += 1
                if examined > TICKET_SCAN:
                    return None
                name = entry.name
                if TICKET.fullmatch(name) is None:  # the whole name, ASCII digits only
                    continue
                pid = int(name)
                if pid > TICKET_MAX_PID or name == own:
                    continue
                try:
                    first = os.stat(name, dir_fd=folder, follow_symlinks=False)
                except FileNotFoundError:  # its wrapper removed it meanwhile
                    continue
                if (not stat.S_ISREG(first.st_mode) or first.st_uid != os.getuid()
                        or stat.S_IMODE(first.st_mode) != 0o600 or first.st_size != 0):
                    continue
                try:
                    os.kill(pid, 0)
                except PermissionError:
                    count += 1
                except ProcessLookupError:
                    try:
                        again = os.stat(name, dir_fd=folder, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if (again.st_dev, again.st_ino) == (first.st_dev, first.st_ino):
                        os.unlink(name, dir_fd=folder)
                else:
                    count += 1
    finally:
        os.close(copy)
    return min(count, QUEUE_CAP)


def dequeue(ticket):
    """Remove this wrapper's own ticket, only while it is still the file enqueue created, then close the folder."""
    if ticket is None:
        return
    folder, name, device, inode = ticket
    try:
        info = os.stat(name, dir_fd=folder, follow_symlinks=False)
        if (info.st_dev, info.st_ino) == (device, inode):
            os.unlink(name, dir_fd=folder)
    except Exception:
        pass
    finally:
        try:
            os.close(folder)
        except OSError:
            pass


def record_job(outcome, result, last_wait, wait_s, run_s, queue):
    """One `heavy_job` usage event through the checked command writer; prints nothing, never raises."""
    try:
        def seconds(value):
            return None if value is None else max(0, min(86400, int(value)))

        cwd = None if result == 'gate' else os.getcwd()
        metrics_module().record_command('heavy_job', cwd, outcome=outcome, result=result, last_wait=last_wait,
                                        wait_s=seconds(wait_s), run_s=seconds(run_s), queue=queue)
    except Exception:
        pass


# Option arities of the supported CLIs: (long options taking a value, short letters taking a value, boolean options).
# An option that is in none of these makes the arity unknown, so a command that may start detached work is refused.
DOCKER_GLOBAL = ({'--config', '--context', '--host', '--log-level', '--tlscacert', '--tlscert', '--tlskey'}, set('Hcl'),
                 {'--debug', '--tls', '--tlsverify', '--version', '--help', '-D', '-v', '-h'})
COMPOSE_GLOBAL = ({'--file', '--project-name', '--profile', '--project-directory', '--env-file', '--ansi', '--parallel',
                   '--progress'}, set('fp'),
                  {'--all-resources', '--compatibility', '--dry-run', '--verbose', '--no-ansi', '--help', '--version',
                   '-v', '-h'})
RUN_OPTIONS = ({'--add-host', '--annotation', '--attach', '--blkio-weight', '--blkio-weight-device', '--cap-add',
                '--cap-drop', '--cgroup-parent', '--cgroupns', '--cidfile', '--cpu-period', '--cpu-quota',
                '--cpu-rt-period', '--cpu-rt-runtime', '--cpu-shares', '--cpus', '--cpuset-cpus', '--cpuset-mems',
                '--detach-keys', '--device', '--device-cgroup-rule', '--device-read-bps', '--device-read-iops',
                '--device-write-bps', '--device-write-iops', '--dns', '--dns-option', '--dns-search', '--domainname',
                '--entrypoint', '--env', '--env-file', '--expose', '--gpus', '--group-add', '--health-cmd',
                '--health-interval', '--health-retries', '--health-start-interval', '--health-start-period',
                '--health-timeout', '--hostname', '--ip', '--ip6', '--ipc', '--isolation', '--kernel-memory', '--label',
                '--label-file', '--link', '--link-local-ip', '--log-driver', '--log-opt', '--mac-address', '--memory',
                '--memory-reservation', '--memory-swap', '--memory-swappiness', '--mount', '--name', '--net',
                '--net-alias', '--network', '--network-alias', '--oom-score-adj', '--pid', '--pids-limit', '--platform',
                '--publish', '--pull', '--restart', '--runtime', '--security-opt', '--shm-size', '--stop-signal',
                '--stop-timeout', '--storage-opt', '--sysctl', '--tmpfs', '--ulimit', '--user', '--userns', '--uts',
                '--volume', '--volume-driver', '--volumes-from', '--workdir'}, set('acehlmpuvw'),
               {'--detach', '--interactive', '--tty', '--rm', '--privileged', '--read-only', '--init', '--sig-proxy',
                '--oom-kill-disable', '--publish-all', '--no-healthcheck', '--quiet', '--disable-content-trust',
                '--help', '--no-deps', '--build', '--use-aliases', '--service-ports', '--quiet-pull', '--remove-orphans',
                '--no-TTY', '-d', '-i', '-t', '-P', '-q', '-T'})


class UnknownArity(Exception):
    """An option was met whose arity the tables do not describe."""


def options_until_positional(words, long_values, short_values, booleans):
    """(option tokens, remaining words) up to the first word that is not an option or an option's value."""
    flags, index = [], 0
    while index < len(words):
        word = words[index]
        if word == '--':
            return flags, words[index + 1:]
        if word.startswith('--'):
            name = word.split('=', 1)[0]
            flags.append(word)
            if name in long_values:
                if '=' not in word:
                    index += 1
            elif name not in booleans:
                raise UnknownArity(name)
        elif word.startswith('-') and len(word) > 1:
            for position, letter in enumerate(word[1:], 1):
                flags.append('-' + letter)
                if letter in short_values:
                    if position == len(word) - 1:
                        index += 1
                    break
                if '-' + letter not in booleans:
                    raise UnknownArity(letter)
        else:
            return flags, words[index:]
        index += 1
    return flags, []


FALSE_WORDS = {'0', 'f', 'F', 'false', 'FALSE', 'False'}


def asks_detach(flags):
    """True for -d, --detach and Compose's --wait (which implies detach), unless an explicit value is a false spelling."""
    for flag in flags:
        name, _, value = flag.partition('=')
        if name in ('-d', '--detach', '--wait') and (flag == name or value not in FALSE_WORDS):
            return True
    return False


def detached(argv):
    """True for Docker or Compose commands that ask for detached work, or whose options cannot be read with certainty."""
    base = os.path.basename(argv[0]) if argv else ''
    try:
        return _detached(argv, base)
    except UnknownArity:
        # Refuse only when the command could still start containers.
        return base in ('docker', 'docker-compose') and any(word in ('run', 'up') for word in argv[1:])


def _detached(argv, base):
    kind = None
    if base == 'docker-compose':
        words, kind = argv[1:], 'compose'
    elif base == 'docker':
        _flags, rest = options_until_positional(argv[1:], *DOCKER_GLOBAL)
        if rest[:1] == ['compose']:
            words, kind = rest[1:], 'compose'
        elif rest[:1] == ['run']:
            words, kind = rest[1:], 'run'
        elif rest[:2] == ['container', 'run']:
            words, kind = rest[2:], 'run'
    if kind is None:
        return False
    if kind == 'run':
        return asks_detach(options_until_positional(words, *RUN_OPTIONS)[0])
    _flags, rest = options_until_positional(words, *COMPOSE_GLOBAL)
    if rest[:1] == ['up']:
        for word in rest[1:]:
            if word == '--':
                break
            if asks_detach([word]) or (word.startswith('-') and not word.startswith('--') and 'd' in word[1:]):
                return True
    elif rest[:1] == ['run']:
        return asks_detach(options_until_positional(rest[1:], *RUN_OPTIONS)[0])
    return False


def pause_active():
    """True only for a valid, unexpired pause marker. Any error, including a failed import, means not paused."""
    try:
        import pause
        return pause.paused() is True
    except Exception:
        return False


def refuse_paused():
    print('heavy_run: refused: a pause is active; run pause.py resume when the machine is back', file=sys.stderr)
    return 77


def plain_unit_test(argv):
    """Only the direct contribution-check form, with one or two module names and no options or discovery."""
    return (argv[:3] == ['python3', '-m', 'unittest'] and 4 <= len(argv) <= 5
            and all(word.lower() != 'discover' and MODULE.fullmatch(word) for word in argv[3:]))


TAIL_BYTES = 8192
SUMMARY_RAN = re.compile(rb'^Ran ([0-9]{1,7}) tests? in ', re.M)
SUMMARY_END = re.compile(rb'^(OK|FAILED)(?: \(([a-z =0-9,]{1,200})\))?[ \t]*\r?$', re.M)
# unittest's summary: the `Ran` line, the blank line it prints, then the status line.
SUMMARY = re.compile(rb'^Ran ([0-9]{1,7}) tests? in [^\r\n]*\r?\n\r?\n(OK|FAILED)(?: \(([a-z =0-9,]{1,200})\))?[ \t]*\r?$',
                     re.M)
COPY_GRACE = 10  # seconds the stderr copy may take to drain after the command's group is gone


def receipt_dispatch(command):
    """The worker's dispatch id when this run records a test receipt, else None (docs/specs/worker-mode.md A4)."""
    try:
        return os.environ['FNL_DISPATCH_ID'] if plain_unit_test(command) and run_env.worker_mode() else None
    except Exception:
        return None


def worktree_state():
    """(HEAD, clean) of the working folder; raises when either cannot be read."""
    import record
    return record.current_head('.'), not record.git('.', 'status', '--porcelain', '--untracked-files=all')


def refuse_repeat(args, state, extra):
    if state and args.again is None and os.environ.get('FNL_NO_RERUN') != 'off':
        timestamp = pass_records.recorded_passes().get(pass_records.pass_key(state, args.command, extra))
        if timestamp is not None:
            when = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(timestamp))
            print(f"the command already passed at this head at {when}; rerun only tests that failed, "
                  "or tests of files changed since; pass --again '<reason>' to run it anyway.", file=sys.stderr)
            return True
    return False


def test_counts(tail):
    """(passed, failed, skipped) from the one coherent unittest summary in `tail`, else None.

    The `Ran` line and the status line right after its blank line must form the only pair, with no other `Ran` or
    status line in the tail; anything else is ambiguous (docs/specs/worker-mode.md A4)."""
    pairs = SUMMARY.findall(tail)
    if len(pairs) != 1 or len(SUMMARY_RAN.findall(tail)) != 1 or len(SUMMARY_END.findall(tail)) != 1:
        return None
    total, word, detail = int(pairs[0][0]), pairs[0][1], pairs[0][2]
    fields = {}
    for part in detail.decode('ascii').split(', ') if detail else ():
        key, _, value = part.partition('=')
        if key not in ('failures', 'errors', 'skipped', 'expected failures', 'unexpected successes') or key in fields:
            return None
        fields[key] = int(value)
    failed = fields.get('failures', 0) + fields.get('errors', 0) + fields.get('unexpected successes', 0)
    skipped = fields.get('skipped', 0)
    # An expected failure is neither a pass nor a failure: it is counted apart, so `passed` holds only ordinary passing
    # tests and a module whose only outcomes are expected failures supplies no passing evidence (pull request 557,
    # code round 2 B1, security round 2 B1).
    expected = fields.get('expected failures', 0)
    if (word == b'OK') != (failed == 0) or failed + skipped + expected > total:
        return None
    return total - failed - skipped - expected, failed, skipped


def write_stderr(view):
    """Write every byte to stderr, waiting while a short or would-block write leaves some; False once it is closed."""
    while view:
        try:
            view = view[os.write(2, view):]
        except BlockingIOError:
            pass
        except OSError:
            return False
        if view:
            select.select([], [2], [], 1)
    return True


def copy_stderr(stream, tail, finished):
    """Pass every byte of the command's stderr through unchanged; keep only the last TAIL_BYTES to parse.

    `finished` gets True only when the stream reached its end with no read error: the capture is complete."""
    try:
        sink = True
        while True:
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                finished.append(True)
                return
            sink = sink and write_stderr(memoryview(chunk))  # a closed stderr loses the copy, never the drain
            tail += chunk
            del tail[:-TAIL_BYTES]
    except Exception:
        return


def write_receipt(dispatch, modules, before, status, tail, extra_env, after=None):
    """Record one finished run; any failure writes nothing and changes nothing else.

    A summary that cannot be parsed (a setup error that ran no test included) is recorded as a failed run, so a later
    failure always hides an earlier pass (docs/specs/worker-mode.md A4)."""
    try:
        import record
        counts = test_counts(bytes(tail)) or (0, 1, 0)
        head, clean = before
        if after is None:
            try:
                after = worktree_state()
            except Exception:
                after = (None, False)
        # Only the two facts reuse needs about the invocation's context, never the folder or a name or value.
        at_top = Path(record.git('.', 'rev-parse', '--show-toplevel')).resolve() == Path.cwd().resolve()
        record.append_test_run(dispatch, {
            'head': head, 'checkout_id': record.checkout_identity('.'), 'at_top': at_top, 'extra_env': bool(extra_env),
            'clean_before': clean, 'clean_after': after == (head, True),
            'modules': list(modules),
            'exit': status, 'passed': counts[0], 'failed': counts[1], 'skipped': counts[2], 'time': int(time.time())})
        return True
    except Exception:
        return False


def signal_group(group, number):
    try:
        os.killpg(group, number)
    except OSError:
        pass


def supervise(child, started, limit, ceiling, poll):
    """Wait for the child's process group to end, stopping it at `limit` or over the RSS `ceiling`.

    Returns (status, stop message or None, stop code). One deadline covers the command and anything it left running
    in its process group; a stop sends SIGTERM, then SIGKILL after 10 s, and gives up waiting 10 s later."""
    next_sample = started
    stop_message, stop_code, kill_at, status = None, 124, None, None
    while True:
        if status is None:
            status = child.poll()
        if status is not None and not group_alive(child.pid):
            break
        now = time.monotonic()
        if kill_at is None and now >= limit:
            stop_message = 'heavy_run: stopped after the maximum run time'
        elif kill_at is None and ceiling is not None and now >= next_sample:
            rss = group_rss_bytes(child.pid)
            now = time.monotonic()
            next_sample = now + POLL_SECONDS
            if rss is None:
                # A short job can finish while its group is being sampled.
                status = child.poll()
                if status is not None and not group_alive(child.pid):
                    break
                stop_message = 'heavy_run: could not check Unit test memory ceiling GB'
            elif rss > ceiling:
                stop_message = 'heavy_run: Unit test memory ceiling GB exceeded'
            if stop_message:
                stop_code = 125
        if stop_message and kill_at is None:
            kill_at = now + 10
            signal_group(child.pid, signal.SIGTERM)
        elif kill_at is not None and now >= kill_at:
            signal_group(child.pid, signal.SIGKILL)
            if now >= kill_at + 10:
                break
        time.sleep(min(poll, 0.1))
    return status, stop_message, stop_code


BATCH_OUTPUT_BYTES = 64 * 1024  # the most of one module's output kept in memory and in the kept batch
RESULT_WORDS = {'OK': 'passed', 'TIMEOUT': 'timeout'}  # any other outcome: `FAILED ...` failed, `STOPPED ...` stopped
BATCH_OUTPUT_GRACE = 30  # seconds the batch's own output may take to drain after the lock is released
BATCH_QUEUE_BYTES = 256 * 1024  # the most failure-tail text the whole batch keeps queued behind a slow sink
BATCH_INTERPRETERS = ('python', 'python3')


def batch_modules(command):
    """The module names of `<python> -m unittest <module>...` (module names only, no option, no discovery); else None.

    The interpreter word must be a bare `python` or `python3`, or a path to the wrapper's own interpreter: the batch
    always launches `sys.executable`, so a look-alike program is refused rather than run."""
    if len(command) < 4 or command[1:3] != ['-m', 'unittest'] or not sys.executable:
        return None
    if command[0] not in BATCH_INTERPRETERS:
        try:
            if os.path.realpath(command[0]) != os.path.realpath(sys.executable):
                return None
        except (OSError, ValueError):
            return None
    if not all(word.lower() != 'discover' and MODULE.fullmatch(word) for word in command[3:]):
        return None
    return command[3:]


def batch_command(module):
    """The form a batch module is classified and recorded as; it is launched with the wrapper's own interpreter."""
    return ['python3', '-m', 'unittest', module]


def batch_launch(module):
    """The argv a batch module is launched with; admission classifies it as well as `batch_command`."""
    return [sys.executable, '-m', 'unittest', module]


def batch_recheck(config, deadline=None, *, unit_test=False, watch=None):
    """(reason, kind) to wait before the next module of a batch, else (None, None).

    A cheap reading only: the one-minute load and, where the memory gates exist, the kernel's pressure level (a
    warning blocks only below the memory minimum, as at admission). If pressure is unreadable, plain unit tests
    keep the cheap estimate check and other light commands need the full window. With a `deadline` (monotonic),
    no probe starts at or after it and each probe's timeout ends at it."""
    global PROBE_DEADLINE
    reason = load_wait(config)
    if reason is not None:
        return reason, 'load'
    if not memory_gates_available():
        return None, None
    PROBE_DEADLINE = deadline
    try:
        if probe_late():
            return 'the wait cap ended before the memory pressure reading', 'memory'
        level = read_pressure()
        if watch is not None and level is not None:
            watch.healthy_since = None
        if level is None and not unit_test and watch is None:
            return 'memory pressure is unreadable', 'memory'
        if level == 'critical':
            return 'memory pressure is critical', 'memory'
        if level is None or level == 'warning':
            if probe_late():
                return 'the wait cap ended before the free memory reading', 'memory'
            free = read_free_gb()
            if level is None and watch is not None:
                if probe_late():
                    return 'the wait cap ended before the swap-out reading', 'memory'
                reason = watch.check(config, level, free)
                return (reason, 'memory') if reason is not None else (None, None)
            if free is None or free < config['memory_gb']:
                if level is None:
                    return 'memory pressure is unreadable', 'memory'
                return 'memory pressure is warning', 'memory'
        return None, None
    finally:
        PROBE_DEADLINE = None


def batch_wait(config, wait, poll, stopped, end, out, *, light=False, unit_test=False):
    """None once the recheck passes; else the reason to stop: the last reading when the wait cap ends, or the stop
    that `stopped()` names (a signal or the batch's own end). The wait never runs past `end` (a monotonic time or
    None); the lock stays held throughout, and progress goes through `out` once a minute."""
    began = time.monotonic()
    deadline, next_report = began + wait, None
    if end is not None:
        deadline = min(deadline, end)
    reason = 'no reading was taken'
    watch = MemoryWatch(light=True) if light and not unit_test else None
    while True:
        why = stopped()
        if why:
            return why
        if time.monotonic() >= deadline:  # never start a reading past the cap
            return stopped() or 'the wait cap ended before the next module: %s' % reason
        reason, kind = batch_recheck(config, deadline, unit_test=unit_test, watch=watch)
        now = time.monotonic()
        if reason is None:
            # A healthy reading counts only when it came back within the cap.
            if now > deadline:
                return stopped() or 'the wait cap ended before the next module: the last reading ended past the cap'
            return stopped() or None
        if now >= deadline:
            return stopped() or 'the wait cap ended before the next module: %s' % reason
        if next_report is None or now >= next_report:
            out.put('heavy_run: batch waiting on %s (%s) with the lock held; waited %d s; %d s of the wait budget left'
                    % (kind, reason, now - began, deadline - now), err=True)
            next_report = now + REPORT_SECONDS
        time.sleep(min(poll, max(deadline - now, 0)))


class BatchOutput:
    """The batch's own output, handed to one writer thread so code that holds the lock never waits on the sink.

    A stalled reader of stdout or stderr can then hold only the writer; the batch still honours its deadline and
    signals, and releases the lock. `close` waits a bounded time for the rest after the lock is released."""

    def __init__(self):
        self.items = []
        self.queued = 0  # bytes of failure tails waiting in `items`
        self.dropped = 0
        self.ready = threading.Condition()
        self.closed = False
        # Whatever was buffered before goes out now; from here on the writer writes to the descriptors directly, so a
        # writer blocked on a full pipe holds no buffered-stream lock that interpreter shutdown would need.
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except Exception:
                pass
        self.thread = threading.Thread(target=self.drain, daemon=True)
        self.thread.start()

    def put(self, text, err=False, diagnostic=False):
        """Queue one line; a failure tail (`diagnostic`) is dropped and counted when the batch's queued tails would
        pass BATCH_QUEUE_BYTES. Status lines always pass."""
        with self.ready:
            if diagnostic:
                size = len(text.encode('utf-8', 'replace'))  # bytes, as the writer encodes them, not code points
                if self.queued + size > BATCH_QUEUE_BYTES:
                    self.dropped += 1
                    return
                self.queued += size
            self.items.append((err, text, diagnostic))
            self.ready.notify()

    def drain(self):
        while True:
            with self.ready:
                while not self.items and not self.closed:
                    self.ready.wait()
                if not self.items:
                    return
                err, text, diagnostic = self.items.pop(0)
                if diagnostic:
                    self.queued -= len(text.encode('utf-8', 'replace'))
            try:
                emit(sys.stderr if err else sys.stdout, text + '\n')
            except Exception:
                pass

    def close(self, timeout):
        with self.ready:
            if self.dropped:
                self.items.append((False, 'heavy_run: %d failure tails dropped: the output sink was too slow'
                                   % self.dropped, False))
            self.closed = True
            self.ready.notify()
        self.thread.join(timeout)


def emit(stream, text):
    """Write `text` to the stream's descriptor when it has one (no buffered lock held while blocked), else through the
    stream itself."""
    try:
        fileno = stream.fileno()
    except Exception:
        fileno = None
    if fileno is None:
        stream.write(text)
        stream.flush()
        return
    data = text.encode(getattr(stream, 'encoding', None) or 'utf-8', 'replace')
    while data:
        data = data[os.write(fileno, data):]


def keep_output(stream, keeps, finished):
    """Read one of the module's streams to its end into each (buffer, limit, guard) of `keeps`, keeping only the last
    `limit` bytes of each; `finished` gets True only when the stream reached its end with no read error."""
    try:
        while True:
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                finished.append(True)
                return
            for kept, limit, guard in keeps:
                with guard:
                    kept += chunk
                    del kept[:-limit]
    except Exception:
        return


def start_readers(child, display, errors, finished, report=None):
    """Start the stdout and stderr readers of one module: both feed the display tail; stderr alone feeds the tail
    that the unittest summary and the test receipt are read from, and `report`, the bounded stderr capture the
    failure ids and the baseline decision are read from, so stdout can never displace them (code review B4 of PR 557)."""
    guard, own, kept = threading.Lock(), threading.Lock(), threading.Lock()
    readers = []
    errs = [(display, BATCH_OUTPUT_BYTES, guard), (errors, TAIL_BYTES, own)]
    if report is not None:
        errs.append((report, BATCH_OUTPUT_BYTES, kept))
    for stream, keeps in ((child.stdout, [(display, BATCH_OUTPUT_BYTES, guard)]), (child.stderr, errs)):
        done = []
        finished.append(done)
        reader = threading.Thread(target=keep_output, args=(stream, keeps, done), daemon=True)
        reader.start()
        readers.append(reader)
    return readers


def summary_counts(tail):
    """(tests ran, failures, errors) from the one coherent unittest summary in a stderr `tail`; None when it is
    missing, ambiguous or malformed (never an exception)."""
    try:
        if test_counts(tail) is None:
            return None
        total, _, detail = SUMMARY.findall(tail)[0]
        fields = {}
        for part in detail.decode('ascii').split(', ') if detail else ():
            key, _, value = part.partition('=')
            fields[key] = int(value)
        return int(total), fields.get('failures', 0), fields.get('errors', 0)
    except (ValueError, UnicodeError, IndexError, TypeError):
        return None


def module_result(status, stop_message, stop_code, errors):
    """(exit code, outcome words, failures, errors, tests ran) for one module, counts read from its stderr tail."""
    counts = summary_counts(bytes(errors))
    ran, failures, failed_errors = counts if counts else (0, 0, 0)
    if stop_message:
        return stop_code, 'TIMEOUT' if stop_code == 124 else 'STOPPED (memory ceiling)', failures, failed_errors, ran
    code = status if status >= 0 else 128 - status
    if code == 0:
        return 0, 'OK', failures, failed_errors, ran
    if counts is None:
        return code, 'FAILED (no unittest summary)', 0, 0, 0
    return code, 'FAILED (failures=%d, errors=%d)' % (failures, failed_errors), failures, failed_errors, ran


def result_word(words):
    return RESULT_WORDS.get(words) or ('stopped' if words.startswith('STOPPED') else 'failed')


def batch_root():
    """The checkout's top level, where frames are read relative to; the working folder outside a repository."""
    try:
        import record
        return record.git('.', 'rev-parse', '--show-toplevel')
    except Exception:
        return os.getcwd()


def version_batch_note(modules):
    """Remind once for the full suite when local refs show one open release branch."""
    try:
        import project_store
        import settings

        found, ident = project_store.identity(os.getcwd())
        if found != 'found':
            return
        root = ident.checkout
        suite = {f'tests.{path.stem}' for path in (root / 'tests').glob('test_*.py') if path.is_file()}
        if not suite or set(modules) != suite:
            return
        source, values = project_store.release_project_settings(root)
        if source not in ('repository', 'default'):
            return
        enabled = values['release-branch'] == 'on' if 'release-branch' in values else settings.release_flow().get('release_branch')
        if not enabled:
            return
        git = project_store.git_query
        status, default = git(root, 'symbolic-ref', '--quiet', 'refs/remotes/origin/HEAD')
        default = default.strip() if status == 0 else 'refs/heads/main'
        status, refs = git(root, '--no-lazy-fetch', 'for-each-ref', f'--no-merged={default}', '--format=%(refname)',
                           'refs/heads/dev/v*', 'refs/remotes/origin/dev/v*')
        branches = {ref.split('/dev/', 1)[1] for ref in refs.splitlines()
                    if re.fullmatch(r'refs/(?:heads|remotes/origin)/dev/v[0-9]+\.[0-9]+\.[0-9]+', ref)}
        if status != 0 or len(branches) != 1:
            return
        _, current = git(root, 'symbolic-ref', '--quiet', 'HEAD')
        if current.strip() != f'refs/heads/dev/{branches.pop()}':
            print('heavy_run: the full suite belongs to the version test stage on the release branch.', file=sys.stderr)
    except (ImportError, OSError, ValueError, TypeError, KeyError):
        pass  # An advisory never changes what the batch can run.


def keep_batch(code, before, reports, outputs, baseline, launch=None):
    """Keep the batch's receipt and output privately (docs/specs/review-scope.md I4) and return its id. `launch` is
    (at_top, extra_env): whether the head modules ran at the checkout's top level, and with names `--pass-env` added
    to the standard environment (security review B3 of PR 557); `time_ns` orders batches of one head (code B6)."""
    import test_summary
    if code is None:
        raise ValueError('no repository')
    batch = test_summary.new_batch_id()
    head, clean = before if before else (None, None)
    try:
        after = worktree_state()
    except Exception:
        after = None
    try:
        import record
        checkout = record.checkout_identity('.')
    except Exception:
        checkout = None
    at_top, extra_env = launch if launch else (False, True)
    receipt = {'kind': 'test-batch', 'id': batch, 'head': head, 'checkout_id': checkout, 'clean_before': clean,
               'clean_after': None if after is None or head is None else after == (head, True),
               'at_top': at_top, 'extra_env': extra_env,
               'baseline': baseline, 'time': int(time.time()), 'time_ns': time.time_ns(), 'modules': reports}
    test_summary.store_batch(code, batch, receipt, {index: kept[0] for index, kept in outputs.items()},
                             evidence={index: kept[1] for index, kept in outputs.items()})
    return batch


def stop_group(child):
    """SIGTERM the child's group, SIGKILL it after 10 s, and reap the child; True when the group is gone."""
    for number, grace in ((signal.SIGTERM, 10), (signal.SIGKILL, 10)):
        signal_group(child.pid, number)
        until = time.monotonic() + grace
        while time.monotonic() < until:
            if child.poll() is not None and not group_alive(child.pid):
                return True
            time.sleep(0.05)
    try:
        child.wait(1)
    except Exception:
        pass
    return not group_alive(child.pid)


def close_pipes(child):
    for stream in (child.stdout, child.stderr):
        try:
            if stream is not None:
                stream.close()
        except OSError:
            pass


def batch_units(modules, together):
    """[[module positions]] in the given order: one unit per module, or per `--together` group. None on bad usage: a
    group of fewer than two modules, a module the batch does not name exactly once, or one in two groups."""
    groups = [[name for name in group.split(',')] for group in together]
    named = [name for group in groups for name in group]
    if (any(len(group) < 2 for group in groups) or len(set(named)) != len(named)
            or any(modules.count(name) != 1 for name in named)):
        return None
    grouped = {name: [modules.index(item) for item in group] for group in groups for name in group}
    units, placed = [], set()
    for position, module in enumerate(modules):
        if position not in placed:
            unit = grouped.get(module, [position])
            units.append(unit)
            placed.update(unit)
    return units


def asked_seconds(args):
    """The run time the caller asked for, None when it gave none: a batch's limit per module, else the whole run's. A
    saved `max_minutes` asks for nothing."""
    pairs = [(args.max_seconds, args.max_minutes)]
    if args.batch:  # a light batch gives way to heavy jobs between modules, so one module is its longest hold
        pairs.insert(0, (args.max_seconds_each, args.max_minutes_each))
    for seconds, minutes in pairs:
        if seconds is not None or minutes is not None:
            return seconds if seconds is not None else minutes * 60
    return None


def batch_jobs(args, config, light):
    """How many workers a batch may use: one in the heavy tier, else `--jobs` up to the machine's light slots."""
    if not light:
        return 1
    slots = int(config['light_slots'])
    return slots if args.jobs == 'auto' else min(int(args.jobs), slots)


def share_launch(options):
    """The argv of one extra worker: this same script, which admits itself and takes its own light slot."""
    return [sys.executable, *(['-I'] if sys.flags.isolated else []), os.path.abspath(__file__), *options]


class Share:
    """One extra worker of a parallel batch: a `run --batch` of its own over a share of the modules. It holds its own
    lock and slot, so every rule of a serial batch holds per worker, and it hands its results back through a pipe once its lock is released."""

    def __init__(self, args, modules, positions, commit, end):
        self.positions = positions
        self.pass_write_failed = self.module_limit = False
        reader, writer = os.pipe()
        self.file = os.fdopen(reader, 'rb')
        options = ['--poll', str(min(args.poll, SHARE_WAIT_SECONDS / 5)), 'run', '--batch', '--jobs', '1',
                   '--label', args.label, '--share-fd', str(writer),
                   '--wait-seconds', str(SHARE_WAIT_SECONDS)]
        if args.again is not None:
            options += ['--again', 'batch override']  # retain the flag without copying the user's reason
        assigned = {modules[position] for position in positions}
        for group in args.together:
            if set(group.split(',')) <= assigned:
                options += ['--together', group]
        for name in args.pass_env:
            options += ['--pass-env', name]
        if commit:
            options += ['--baseline', commit]
        each = args.max_seconds_each if args.max_seconds_each is not None else (
            args.max_minutes_each * 60 if args.max_minutes_each is not None else None)
        if each is not None:
            options += ['--max-seconds-each', str(each)]
        if end is not None:
            options += ['--max-seconds', str(max(end - time.monotonic(), 0.001))]
        command = ['python3', '-m', 'unittest', *(modules[position] for position in positions)]
        try:
            # Its waiting lines would repeat this batch's own, so only its module lines are shown.
            env = run_env.environment(names=args.pass_env)
            if 'FNL_SHARED_SANDBOX_RUN' in os.environ:
                env['FNL_SHARED_SANDBOX_RUN'] = ''  # only presence matters to the batch worker
            self.child = subprocess.Popen(share_launch([*options, '--', *command]), stdin=subprocess.DEVNULL,
                                          env=env,
                                          stderr=subprocess.DEVNULL, pass_fds=(writer,))
        except OSError:
            self.file.close()
            raise
        finally:
            os.close(writer)  # only the worker holds it, so its end is the end of the results

    def results(self):
        """({position: (result, report, kept output or None)}, why it stopped or None), once the worker has ended. A
        module it did not run is absent. A worker that handed nothing back took no slot and ran nothing."""
        with self.file:
            raw = self.file.read()
        code = self.child.wait()
        if not raw:
            return {}, None if code == 75 else 'a parallel worker ended without its results'
        data = json.loads(raw)
        self.pass_write_failed, self.module_limit = data['pass_write_failed'], data['module_limit']
        rows = {}
        for position, (result, report, kept) in zip(self.positions, data['rows']):
            rows[position] = (tuple(result), report, None if kept is None else tuple(map(base64.b64decode, kept)))
        return rows, data['stopped']


def send_share(number, results, reports, outputs, stop_reason, pass_write_failed, module_limit):
    """Hand a worker's results to the batch that started it."""
    rows = [(result, report, None if index not in outputs else
             [base64.b64encode(part).decode('ascii') for part in outputs[index]])
            for index, (result, report) in enumerate(zip(results, reports))]
    # A wait that ended only leaves modules for the batch to run itself; any other stop ends the whole batch.
    stopped = stop_reason if stop_reason and not stop_reason.startswith('the wait cap ended') else None
    with os.fdopen(number, 'w', encoding='utf-8') as stream:
        json.dump({'rows': rows, 'stopped': stopped, 'pass_write_failed': pass_write_failed,
                   'module_limit': module_limit}, stream)


def batch_readmit(args, config, lock, intent, began, deadline, stopped, out, *, unit_test):
    """Queue for normal light admission after a yield. Return the slot, stop reason and last wait kind."""
    _, ticket = enqueue()
    reason, last_wait, next_report = YIELD_TO_HEAVY, 'lock', began
    watch = MemoryWatch(light=True, unit_test=unit_test)
    try:
        while True:
            why = stopped()
            if why:
                return None, why, last_wait
            if time.monotonic() >= deadline:
                return None, 'the wait cap ended before the next module: %s' % reason, last_wait
            reason, kind, slot = try_admission(config, watch, lock, intent, True, deadline=deadline)
            why = stopped()
            now = time.monotonic()
            if slot is not None:
                if now >= deadline:
                    why = why or 'the wait cap ended before the next module: admission ended past the cap'
                return slot, why, last_wait
            if why:
                return None, why, kind
            last_wait = kind
            if watch.missing_reading_polls >= 3:
                return None, reason, kind
            if now >= next_report:
                out.put(waiting_line(kind, now - began, deadline - now, heavy_holder(), reason), err=True)
                next_report = now + REPORT_SECONDS
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(args.poll, remaining))
    finally:
        dequeue(ticket)


YIELD_TO_HEAVY = 'a heavy job is waiting for the lock'
BATCH_ENDED = 'the batch reached its maximum run time'
PASS_WRITE_WARNING = 'heavy_run: could not keep the test pass record'


def run_batch(args, config, modules, unit_test, extra, wait, held, entry, last_wait, queue, intent, wait_left, *, light):
    """Run each module as its own child with the caller's admission, yielding between light modules for heavy work.

    Each module runs as `sys.executable -m unittest <module>`. With `--baseline`, the modules the cached baseline of
    the merge base lacks run first in a detached worktree of that commit under the data root's private state, removed
    once their failing test ids are cached. Per module one `=== <module> rc=<n> <seconds>s <outcome>` line on stdout
    (`=== baseline <module> ...` for the baseline's), then one `=== batch:` summary line and the failure summary of
    `test_summary.py`, all written by one writer thread so a stalled sink never holds the lock; the raw output is kept
    privately for test_summary.py, never printed. Before
    every module after the first, a cheap recheck of load and memory pressure waits, lock held, up to the wait cap or
    the batch's end. A light worker that sees a heavy waiter releases its slot and shared lock. The first worker
    queues again within its remaining admission wait budget and the batch's end; extra workers return their results
    and leave the rest to the first worker. The end and a signal are checked again right before each launch. From a successful launch on,
    every child is supervised or, when its setup fails, stopped and reaped. Exit 0 when every module passed or failed
    only tests in the baseline, 128 + the signal number after a forwarded signal, else 1.

    A light batch shares its units out to up to `--jobs` workers (`Share`), itself the first. A worker that finds no
    free light slot at once runs nothing, and its modules run here afterwards; one receipt covers them all."""
    import test_summary
    fd, lock, slot = held
    sharing = args.share_fd is not None
    each = args.max_seconds_each if args.max_seconds_each is not None else (
        args.max_minutes_each if args.max_minutes_each is not None else config['max_minutes']) * 60
    overall = args.max_seconds if args.max_seconds is not None else (
        args.max_minutes * 60 if args.max_minutes is not None else None)
    ceiling = config['unit_test_ceiling_gb'] * 2 ** 30 if unit_test else None
    started, started_wall = time.monotonic(), time.time()
    end = None if overall is None else started + overall
    state = {'child': None, 'signal': None}
    readmit_wait = 0

    def forward(number, _frame):
        state['signal'] = state['signal'] or number
        if state['child'] is not None:
            signal_group(state['child'].pid, number)
        for share in shares:
            if share.child.poll() is None:
                with suppress(OSError):
                    share.child.send_signal(number)

    def stopped():
        if state['signal']:
            return 'a signal stopped the batch'
        if end is not None and time.monotonic() >= end:
            return BATCH_ENDED
        return None

    def cannot_start():
        return stopped() or ('a pause is active' if pause_active() else None)

    def before_next():
        why = cannot_start()
        if why:
            return why
        if intent is not None and (intent_lock_state(intent) == 'held' or heavy_pending(intent)
                                   and heavy_pending(intent, explained_marks(running_peer(lock) or second_job()))):
            return YIELD_TO_HEAVY
        return None

    commit = getattr(args, 'baseline_commit', None)
    code = getattr(args, 'repo_code', None) or test_summary.checkout_code(os.getcwd())
    known = test_summary.load_baseline(code, commit) if commit else {}
    missing = [module for module in dict.fromkeys(modules) if commit and module not in known]
    units = batch_units(modules, args.together)
    root = batch_root() if code is not None else os.getcwd()
    batch_state = pass_records.pass_checkout(root)
    grouping = {modules[position]: [modules[item] for item in unit]
                for unit in units if len(unit) > 1 for position in unit}

    def module_key(module, state):
        group = grouping.get(module)
        context = ['together', group, extra] if group else extra
        return pass_records.pass_key(state, batch_launch(module), context)

    skipped = set()
    if batch_state and not sharing and args.again is None and os.environ.get('FNL_NO_RERUN') != 'off':
        passes = pass_records.recorded_passes()
        for unit in units:
            if all(module_key(modules[position], batch_state) in passes for position in unit):
                skipped.update(unit)
        units = [unit for unit in units if unit[0] not in skipped]
    # The baseline's modules run first and alone; the next batch finds them cached and shares its modules out.
    workers = 1 if missing or slot is None else max(1, min(batch_jobs(args, config, True), len(units)))
    split = [[position for unit in units[worker::workers] for position in unit] for worker in range(workers)]
    shares, shared = [], {}
    order = list(split[0])  # the positions of the modules this process runs, in its order
    plan = [('baseline', module) for module in missing] + [('head', modules[position]) for position in order]
    # Head modules run at the checkout's top level, whatever the caller's folder, so a module name resolves to the
    # checkout's own test module; the receipt records whether that held (security review B3 of PR 557).
    at_top = code is not None and os.path.lexists(os.path.join(root, '.git'))
    previous = {}
    results, stop_reason, out, receipts = [], None, None, []
    passes_to_keep, override = {}, None
    module_limit = batch_limit = False  # which deadline stopped a module: its own limit, or the batch's end
    built, worktree, before, outputs, reports, baseline_note = {}, None, None, {}, [], None
    try:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            previous[number] = signal.signal(number, forward)
        out = BatchOutput()
        try:
            before = worktree_state() if code is not None else None
        except Exception:
            before = None
        if missing:
            try:
                worktree = test_summary.add_baseline_worktree('.', code, commit)
            except Exception:
                baseline_note, commit, known, missing = 'unavailable: its worktree could not be made', None, {}, []
                plan = [step for step in plan if step[0] == 'head']
        for positions in split[1:]:
            if stopped():
                break
            try:
                shares.append(Share(args, modules, positions, commit, end))
            except OSError:
                order += positions
                plan += [('head', modules[position]) for position in positions]

        def steps():
            """The plan, then what the workers left over, so every module runs while this batch still holds its slot."""
            yield from plan
            for share in shares:
                rows, why = share.results()
                shared.update(rows)
                if why:
                    stops.append(why)
                left = [position for position in share.positions if position not in rows]
                for position in left if not stops else ():
                    order.append(position)
                    yield 'head', modules[position]
        stops = []
        for index, (phase, module) in enumerate(steps()):
            stop_reason = stopped()
            if stop_reason:
                break
            if index:
                # A pause stops the wait too, so a batch never keeps admission through an unhealthy wait (final round B2).
                stop_reason = batch_wait(config, wait, args.poll, before_next, end, out,
                                         light=light, unit_test=unit_test)
                if stop_reason == YIELD_TO_HEAVY:
                    # The previous group is gone; only this wrapper holds the slot and shared lock now.
                    release(lock, slot)
                    slot = None
                    if sharing:
                        stop_reason = None
                        break
                    began = time.monotonic()
                    deadline = began + max(0, wait_left - readmit_wait)
                    if end is not None:
                        deadline = min(deadline, end)
                    slot, stop_reason, last_wait = batch_readmit(args, config, lock, intent, began, deadline,
                                                                 cannot_start, out, unit_test=unit_test)
                    readmit_wait += time.monotonic() - began
                if stop_reason:
                    break
                if pause_active():
                    stop_reason = 'a pause is active'
                    break
            if phase == 'head' and worktree is not None:
                known.update(built)
                try:
                    test_summary.save_baseline(code, commit, built)
                except Exception:
                    pass
                test_summary.remove_baseline_worktree('.', worktree)
                worktree = None
            command = batch_command(module)
            module_state = pass_records.pass_checkout(root) if phase == 'head' else None
            dispatch, module_before = (receipt_dispatch(command) if phase == 'head' else None), None
            if dispatch is not None:
                try:
                    module_before = worktree_state()
                except Exception:
                    dispatch = None
            stop_reason = stopped()  # the last check before committing to the launch
            if stop_reason:
                break
            begin, begin_wall = time.monotonic(), time.time()
            own_limit = end is None or begin + each <= end  # else the batch's end governs this module
            limit = begin + each if own_limit else end
            inherited = inherited_locks(lock, slot)
            own = fd if slot is None else slot[0]
            record_starting(own)
            try:
                # A baseline is merge evidence only in the standard environment, so its modules never get the
                # --pass-env names (security review of PR 557, round 2).
                child = subprocess.Popen(batch_launch(module),
                                         env=run_env.environment(names=extra if phase == 'head' else []),
                                         close_fds=True, pass_fds=inherited, start_new_session=True,
                                         cwd=str(worktree) if phase == 'baseline' else (root if at_top else None),
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except OSError:
                if phase == 'head':
                    results.append((module, 127, 0.0, 'FAILED (could not start)', 0, 0, 0))
                    reports.append(test_summary.module_report(module, 127, 'failed', b'', root, set()))
                out.put('=== %s%s rc=127 0.0s FAILED (could not start)'
                        % ('baseline ' if phase == 'baseline' else '', module))
                continue
            # From here on the child holds the inherited lock: it is supervised, or stopped and reaped.
            display, errors, stderr, finished, readers = bytearray(), bytearray(), bytearray(), [], []
            if args.again is not None and not sharing and override is None:
                override = int(begin_wall)
            try:
                state['child'] = child
                record_start = begin_wall if light else started_wall
                record(own, source(args.label, command, begin_wall - record_start + limit - begin,
                                   child.pid, now=record_start, heavy=not light))
                readers = start_readers(child, display, errors, finished, stderr)
                if state['signal']:  # a signal that came between the launch and the handler's view of the child
                    signal_group(child.pid, state['signal'])
                status, stop_message, stop_code = supervise(child, begin, limit, ceiling, args.poll)
            except Exception:
                state['child'] = None
                gone = stop_group(child)
                close_pipes(child)
                if phase == 'head':
                    results.append((module, 1, time.monotonic() - begin, 'STOPPED (setup failed)', 0, 0, 0))
                    reports.append(test_summary.module_report(module, 1, 'stopped', b'', root, set()))
                out.put('=== %s%s rc=1 %.1fs STOPPED (setup failed)'
                        % ('baseline ' if phase == 'baseline' else '', module, time.monotonic() - begin))
                stop_reason = 'a module could not be supervised' + ('' if gone else '; its group is still running')
                if gone:
                    try:
                        os.ftruncate(own, 0)
                    except OSError:
                        pass
                else:
                    # A surviving group keeps a recoverable record; when even that cannot be written, the lock stays
                    # held here until the group is gone, so an empty record never lets a job start beside it.
                    try:
                        record(own, source(args.label, command, limit - begin, child.pid, now=begin_wall))
                    except Exception:
                        while group_alive(child.pid):
                            time.sleep(max(args.poll, 0.05))
                break
            state['child'] = None
            for reader in readers:
                reader.join(COPY_GRACE)
            close_pipes(child)
            seconds = time.monotonic() - begin
            rc, words, failures, failed_errors, ran = module_result(status, stop_message, stop_code, errors)
            complete = len(finished) == 2 and all(finished) and not any(reader.is_alive() for reader in readers)
            output = bytes(display)  # stdout and stderr together, kept for test_summary.py's diagnostics only
            evidence = bytes(stderr)  # failure ids and the baseline decision come from stderr alone (code B4)
            if words == 'TIMEOUT':
                module_limit, batch_limit = module_limit or own_limit, batch_limit or not own_limit
            if phase == 'baseline':
                out.put('=== baseline %s rc=%d %.1fs %s' % (module, rc, seconds, words))
                report = test_summary.module_report(module, rc, result_word(words), evidence, str(worktree), set())
                if report['complete'] and complete:
                    built[module] = report['failed_ids']
            else:
                counts = test_counts(bytes(errors))
                full_pass = status == 0 and counts is not None and counts[0] > 0 and counts[1] == counts[2] == 0
                if status == 0 and not stop_message and module_state and pass_records.pass_checkout(root) == module_state:
                    finished_at = int(time.time())
                    passes_to_keep[module_key(module, module_state)] = finished_at
                    if complete and full_pass and not extra:
                        key = pass_records.pass_key(module_state, batch_launch(module), pass_records.BATCH_MODULE_PASS)
                        passes_to_keep[key] = finished_at
                if dispatch is not None and not stop_message and complete and not full_pass:
                    # Keep negative evidence in the dispatch receipt, including a zero exit with skips or no tests.
                    # The clean-state evidence is read at this module's boundary; the receipt is published after the
                    # lock is released, so a stalled receipt writer never holds admission (security round 2 B3).
                    try:
                        after = worktree_state()
                    except Exception:
                        after = (None, False)
                    receipts.append((dispatch, [module], module_before, status, bytearray(errors), extra, after))
                results.append((module, rc, seconds, words, failures, failed_errors, ran))
                out.put('=== %s rc=%d %.1fs %s' % (module, rc, seconds, words))
                report = test_summary.module_report(module, rc, result_word(words), evidence, root,
                                                    set(known.get(module, ())))
                # A pass counts as evidence only with a complete capture and one coherent summary that shows a test
                # passed: a zero exit with no summary, no test or only skips is no pass (code B1, security B1). Some
                # skips beside passing tests still count here, unlike the dispatch receipt's full pass.
                report['passed_tests'] = (counts[0] if status == 0 and complete and counts is not None
                                          and counts[0] > 0 and counts[1] == 0 else 0)
                if report['result'] == 'passed' and not report['passed_tests']:
                    report['complete'] = False
                if report['result'] == 'failed' and not complete:
                    report['complete'] = False
                reports.append(report)
                if words != 'OK':
                    outputs[len(reports) - 1] = (output, evidence)
            if group_alive(child.pid):
                stop_reason = 'a module left processes running in its group'
                break
            try:
                if slot is not None and len(slot) == 3:
                    write_whole(own, STARTING)  # between modules too, an older version sees the slot held
                else:
                    os.ftruncate(own, 0)
            except OSError:
                pass
        stop_reason = stop_reason or (stops[0] if stops else BATCH_ENDED if batch_limit else None)
        if not stop_reason and len(results) + len(shared) < len(modules):
            stop_reason = stopped()
    finally:
        for share in shares:
            if not share.file.closed:  # this batch stopped first: its workers stop too, and what they ran still counts
                with suppress(OSError):
                    share.child.terminate()
                with suppress(Exception):
                    shared.update(share.results()[0])
        if worktree is not None:
            try:
                if built and not state['signal']:
                    test_summary.save_baseline(code, commit, built)
            except Exception:
                pass
            test_summary.remove_baseline_worktree('.', worktree)
        if slot is not None:
            close_slot(slot)
        os.close(lock)
        os.close(fd)
        for number, handler in previous.items():
            try:
                signal.signal(number, handler)
            except (OSError, ValueError, TypeError):
                pass
        if out is not None and sys.exc_info()[0] is not None:
            out.close(0)
    for receipt in receipts:
        write_receipt(*receipt[:6], after=receipt[6])
    if sharing:
        kept = pass_records.keep_passes(passes_to_keep)
        out.close(BATCH_OUTPUT_GRACE)
        send_share(args.share_fd, results, reports, outputs, stop_reason, not kept, module_limit)
        return 128 + state['signal'] if state['signal'] else 0
    for index, (result, report) in enumerate(zip(results, reports)):
        shared[order[index]] = (result, report, outputs.get(index))
    results, reports, outputs, not_run, counts = [], [], {}, [], []
    for position, module in enumerate(modules):  # in the order given, whichever worker ran them
        if position in shared:
            result, report, kept = shared[position]
            results.append(result)
            counts.append((result[6], result[4], result[5]))
            if kept is not None:
                outputs[position] = kept
        else:
            report = test_summary.module_report(module, None, 'not-run', b'', root, set())
            counts.append((0, 0, 0))
            if position in skipped:
                out.put('=== %s SKIPPED (already passed at this head)' % module)
            else:
                not_run.append(module)
                out.put('=== %s NOT RUN' % module)
        reports.append(report)
    passed = sum(1 for result in results if result[3] == 'OK')
    timeouts = sum(1 for result in results if result[3] == 'TIMEOUT')
    failed = len(results) - passed - timeouts
    out.put('=== batch: %d modules, %d OK, %d FAILED, %d TIMEOUT, %d NOT RUN; tests ran %d, failures %d, errors %d; %.1fs%s'
            % (len(modules), passed, failed, timeouts, len(not_run), sum(result[6] for result in results),
               sum(result[4] for result in results), sum(result[5] for result in results), time.monotonic() - started,
               ('; %d SKIPPED' % len(skipped) if skipped else '')
               + ('; stopped: %s' % stop_reason if stop_reason else '')))
    if light and args.max_minutes_each is None and args.max_seconds_each is None and (
            module_limit or any(share.module_limit for share in shares)):
        out.put(light_stop(each, '--max-minutes-each'), err=True)
    if commit:
        known_count = len({test for report in reports for test in report['known_ids']})
        out.put('=== baseline %s %s: %d known failure%s' % (commit[:12], 'built' if missing else 'cached', known_count,
                                                          '' if known_count == 1 else 's'))
    elif baseline_note:
        out.put('=== baseline %s' % baseline_note)
    metadata = [test_summary.receipt_module(report, *numbers) for report, numbers in zip(reports, counts)]
    try:
        batch = keep_batch(code, before, metadata, outputs, commit, (at_top, bool(extra)))
        out.put('=== kept as batch %s; test_summary.py %s prints this again' % (batch, batch))
    except Exception:
        out.put('heavy_run: output not kept, so test_summary.py cannot print it again; the summary below is all there '
                'is', err=True)
    executed = [report for position, report in enumerate(reports) if position not in skipped]
    if any(report['result'] != 'passed' for report in executed) or commit:
        for line in test_summary.summary_lines(executed):
            out.put(line)
    successful = not state['signal'] and test_summary.only_known(executed)
    if successful and batch_state and pass_records.pass_checkout(root) == batch_state:
        context = ['batch', args.together, args.baseline, extra]
        passes_to_keep[pass_records.pass_key(batch_state, args.command, context)] = int(time.time())
    kept = pass_records.keep_passes(passes_to_keep, override)
    if (not kept and passes_to_keep) or any(share.pass_write_failed for share in shares):
        out.put(PASS_WRITE_WARNING, err=True)
    out.close(BATCH_OUTPUT_GRACE)  # the lock is already released: only this wrapper waits on a slow sink
    clean = passed + len(skipped) == len(modules)
    record_job('ran', 'ok' if clean else ('stopped' if stop_reason or timeouts else 'failed'), last_wait,
               started - entry + readmit_wait, max(0, time.monotonic() - started - readmit_wait), queue)
    if state['signal']:
        return 128 + state['signal']
    return 0 if successful else 1


def light_stop(seconds, option):
    return ('heavy_run: stopped after %g minutes, the limit of a light run that gives no time; %s sets another one, and '
            'above %g minutes the run counts as a heavy job' % (seconds / 60, option, LIGHT_MINUTES))


def run(args):
    if not LABEL.fullmatch(args.label):
        print('heavy_run: label must be 1 to 40 plain characters', file=sys.stderr)
        return 2
    if args.again is not None and (not args.again.strip() or len(args.again) > 200):
        print('heavy_run: --again needs a reason of 1 to 200 characters', file=sys.stderr)
        return 2
    try:
        extra = [run_env.validate_name(name) for name in args.pass_env]
        run_env.environment(names=extra)
    except ValueError:
        print('heavy_run: refused environment name', file=sys.stderr)
        return 2
    if not args.command:
        print('heavy_run: a command is required after --', file=sys.stderr)
        return 2
    if artificial_load(args.command):
        print('artificial load is not allowed (checks "Proportion")', file=sys.stderr)
        return 2
    for number in (args.poll, args.wait_seconds, args.max_seconds, args.max_minutes, args.max_minutes_each,
                   args.max_seconds_each, args.total_seconds):
        if number is not None and not (0 < number < 10 ** 7):
            print('heavy_run: times must be positive finite numbers', file=sys.stderr)
            return 2
    modules = None
    if args.batch:
        modules = batch_modules(args.command)
        if modules is None:
            print('heavy_run: --batch needs `python3 -m unittest <module> ...`: module names only, and python3, python '
                  'or this interpreter as the program', file=sys.stderr)
            return 2
    elif args.max_minutes_each is not None or args.max_seconds_each is not None:
        print('heavy_run: --max-minutes-each needs --batch', file=sys.stderr)
        return 2
    if not args.batch and (args.together or args.jobs != 'auto' or args.share_fd is not None):
        print('heavy_run: --jobs and --together need --batch', file=sys.stderr)
        return 2
    if args.jobs != 'auto' and not re.fullmatch(r'[1-9][0-9]?', args.jobs, re.ASCII):
        print('heavy_run: --jobs needs a number from 1 to 99, or auto', file=sys.stderr)
        return 2
    if modules is not None and batch_units(modules, args.together) is None:
        print('heavy_run: --together needs two or more modules of this batch, each in one group only', file=sys.stderr)
        return 2
    if args.share_fd is None and inside_run():
        print('heavy_run: this run is inside another heavy_run; call the inner command directly', file=sys.stderr)
        record_job('denied', 'gate', 'none', 0, None, None)
        return 78
    if modules is not None and args.share_fd is None:
        version_batch_note(modules)
    if args.baseline is not None:
        if not args.batch:
            print('heavy_run: --baseline needs --batch', file=sys.stderr)
            return 2
        import test_summary
        args.repo_code = test_summary.checkout_code(os.getcwd())
        try:
            if args.repo_code is None:
                raise ValueError('no repository')
            args.baseline_commit = test_summary.merge_base('.', args.baseline)
        except ValueError:
            print('heavy_run: --baseline needs a branch or commit that shares a merge base with HEAD here',
                  file=sys.stderr)
            return 2
    # A batch is classified and admitted as its modules would be one by one: each runs as `<prefix> <module>`.
    commands = [batch_command(module) for module in modules] if modules else [args.command]
    # The argv the batch launches is classified too, so a host rule for this interpreter applies (security round 2 B1).
    launches = [batch_launch(module) for module in modules] if modules else []
    entry = time.monotonic()
    if detached(args.command):
        print('heavy_run: detached launches are refused; wrap a foreground script that starts, tests and tears down', file=sys.stderr)
        record_job('denied', 'detached', 'none', 0, None, None)
        return 64
    if pause_active():
        record_job('denied', 'paused', 'none', 0, None, None)
        return refuse_paused()
    if modules is None and refuse_repeat(args, pass_records.pass_checkout('.'), extra):
        record_job('denied', 'already-passed', 'none', 0, None, None)
        return ALREADY_PASSED
    config, _, sources = heavy_limit_details()
    config['sources'] = sources
    light = not any(heavy_command(command) for command in commands + launches)
    asked = asked_seconds(args)
    if light and asked is not None and asked > LIGHT_MINUTES * 60:
        light = False
        print('heavy_run: this run asks for %g minutes, above the %d minute limit of a light run, so it counts as a '
              'heavy job' % (asked / 60, LIGHT_MINUTES), file=sys.stderr)
    if light:
        # A light command never starts above the lower limit, even when it falls back to the exclusive lock below.
        config['load'], sources['load'] = light_load_limit(config, sources)
        config['max_minutes'] = min(config['max_minutes'], LIGHT_MINUTES)  # for a run, or a batch module, without a time
    elif args.batch and args.jobs not in ('auto', '1'):
        print('heavy_run: a heavy batch runs one module at a time; --jobs does not apply', file=sys.stderr)
    # A command the heavy list names keeps the heavy memory tier even when its argv is a plain unit test run.
    unit_test = light and all(plain_unit_test(command) for command in commands)
    if unit_test:
        config['heavy_memory_gb'], config['memory_gb'] = config['memory_gb'], config['unit_test_memory_gb']
    wait = args.wait_seconds if args.wait_seconds is not None else config['wait_minutes'] * 60
    max_seconds = args.max_seconds if args.max_seconds is not None else (
        args.max_minutes if args.max_minutes is not None else config['max_minutes']) * 60
    if args.total_seconds is not None:
        wait = min(wait, args.total_seconds)
    try:
        fd = open_lock()  # the only writable descriptor: it writes the holder record and never takes the lock
        try:
            lock = open_twin(fd, LOCK_NAME)  # read-only: it takes the lock and the command inherits it
        except Refused:
            os.close(fd)
            raise
    except Refused as error:
        print('heavy_run: %s' % error, file=sys.stderr)
        record_job('denied', 'unsafe-lock', 'none', 0, None, None)
        return 78
    intent = optional_lock(INTENT_NAME)
    use_slots = light and intent is not None and slots_usable(config['light_slots'])
    if light and not use_slots:
        # A sandbox that allows only the lock file still runs every job, one at a time as before light slots.
        print('heavy_run: light slots unavailable (lock location refused); waiting for the lock alone', file=sys.stderr)
    queue, ticket = enqueue()
    slot = None
    keep_intent = False
    try:
        deadline = time.monotonic() + wait
        reason = None
        last_wait = 'none'
        next_report = None
        watch = MemoryWatch(light=light, unit_test=unit_test)
        while True:
            if not use_slots and not stand_aside(intent, lock, deadline):
                announce_waiting(intent, until=deadline)
            reason, wait_kind, slot = try_admission(config, watch, lock, intent, use_slots, second=not light)
            if reason is None:
                if not use_slots and slot is not None:  # the second heavy lock replaces the main pair
                    os.close(lock)
                    os.close(fd)
                    fd, lock = slot
                    slot = None
                if time.monotonic() > deadline:
                    release(lock, slot)
                    slot = None
                    reason, wait_kind = 'the wait cap ended before the start', 'cap'
                else:
                    if not use_slots:
                        os.ftruncate(fd, 0)
                    break
            last_wait = wait_kind
            pressure_unreadable = watch.missing_reading_polls >= 3
            remaining = deadline - time.monotonic()
            if next_report is None or time.monotonic() >= next_report:
                print(waiting_line(wait_kind, time.monotonic() - entry, remaining, heavy_holder(), reason), file=sys.stderr)
                next_report = time.monotonic() + REPORT_SECONDS
            if remaining > 0 and not pressure_unreadable:
                time.sleep(min(args.poll, remaining))
            if pressure_unreadable or remaining <= 0 or time.monotonic() >= deadline:
                if pressure_unreadable:
                    reason = 'memory pressure cannot be read here. Run the command outside the sandbox.'
                    if modules is None and len(unittest_targets(args.command) or []) > 2:
                        reason = UNREADABLE_UNITTEST_GROUP
                who = heavy_holder()
                tail = ' (holder: %s, repo %s, %d s running, %s)' % (
                    who['label'], who.get('repo_name') or who.get('repo') or 'unknown',
                    max(0, int(time.time()) - who['started']), whose(who)) if who else ''
                print('no test ran: %s%s' % (reason, tail), file=sys.stderr)
                os.close(lock)
                os.close(fd)
                if args.share_fd is None:  # a batch's extra worker is part of that batch's own record
                    record_job('gave-up-memory' if last_wait == 'memory' else 'gave-up-timeout', 'none', last_wait,
                               time.monotonic() - entry, None, queue)
                return 75
        # Second pause check, with the lock held, for a pause that began while this wrapper waited. The spec accepts the
        # window between this check and the start below (docs/specs/pause.md, "Ordering"): a command that has started is
        # never touched.
        if pause_active():
            release(lock, slot)
            os.close(lock)
            os.close(fd)
            record_job('denied', 'paused', last_wait, time.monotonic() - entry, None, queue)
            return refuse_paused()
        keep_intent = modules is not None and slot is not None
    finally:
        dequeue(ticket)
        if intent is not None and not keep_intent:
            os.close(intent)  # a heavy run stops announcing itself once it holds the lock or gives up
    if modules is not None:
        try:
            return run_batch(args, config, modules, unit_test, extra, wait, (fd, lock, slot), entry, last_wait, queue,
                             intent if keep_intent else None, deadline - time.monotonic(), light=light)
        finally:
            if keep_intent:
                os.close(intent)
    pass_state = pass_records.pass_checkout('.')
    if refuse_repeat(args, pass_state, extra):
        release(lock, slot)
        os.close(lock)
        os.close(fd)
        record_job('denied', 'already-passed', last_wait, time.monotonic() - entry, None, queue)
        return ALREADY_PASSED
    dispatch, before, tail, copier, finished = receipt_dispatch(args.command), None, bytearray(), None, []
    if dispatch is not None:
        try:
            before = worktree_state()
        except Exception:
            dispatch = None
    # One start instant, taken before the launch, sets both the enforced maximum run time and the recorded deadline.
    started, started_wall = time.monotonic(), time.time()
    waited = started - entry
    default_stop = light_stop(max_seconds, '--max-minutes') if light and asked is None else None
    if args.total_seconds is not None and args.total_seconds - waited < max_seconds:
        max_seconds, default_stop = max(0, args.total_seconds - waited), None
    child, pending, previous = None, [], {}

    def forward(number, _frame):
        if child is None:
            pending.append(number)
        else:
            signal_group(child.pid, number)

    try:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            previous[number] = signal.signal(number, forward)
        own = fd if slot is None else slot[0]  # a light run records itself in its slot file, never in the lock file
        try:
            # Only the read-only descriptions that hold the kernel locks reach the command, so a killed wrapper leaves
            # them held by the command's group. A light run inherits both the shared lock and its light slot.
            inherited = inherited_locks(lock, slot)
            record_starting(own)
            child = subprocess.Popen(args.command, env=run_env.environment(names=extra), close_fds=True,
                                     pass_fds=inherited, start_new_session=True,
                                     stderr=subprocess.PIPE if dispatch is not None else None)
        except OSError:
            with suppress(OSError):
                os.ftruncate(own, 0)
            print('heavy_run: could not start the command', file=sys.stderr)
            record_job('ran', 'start-failed', last_wait, waited, 0, queue)
            return 127
        # A signal can arrive inside Popen, before it returns the child's process group.
        for number in pending:
            signal_group(child.pid, number)
        if dispatch is not None:
            copier = threading.Thread(target=copy_stderr, args=(child.stderr, tail, finished), daemon=True)
            copier.start()
        record(own, source(args.label, args.command, max_seconds, child.pid, now=started_wall, heavy=not light))
        limit = started + max_seconds
        ceiling = config['unit_test_ceiling_gb'] * 2 ** 30 if unit_test else None
        status, stop_message, stop_code = supervise(child, started, limit, ceiling, args.poll)
        if stop_message and stop_code == 124:
            stop_message = default_stop or stop_message
        passed = status == 0 and not stop_message and pass_state and pass_records.pass_checkout('.') == pass_state
        passed_at = int(time.time()) if passed else None
        # Keep the record while any member of the group is still alive, so the next start keeps waiting.
        if not group_alive(child.pid):
            try:
                os.ftruncate(own, 0)
            except OSError:
                pass
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        if slot is not None:
            close_slot(slot)
        os.close(lock)
        os.close(fd)
        if copier is not None:
            # The group is gone and the lock released. The copy gets a bounded grace to drain; a process that left the
            # group can hold the pipe open, and a slow sink can hold the copy, so past the grace the read end is closed,
            # the exit status stays as it is and no receipt is written (the capture did not finish).
            copier.join(COPY_GRACE)
            child.stderr.close()
    passes = {pass_records.pass_key(pass_state, args.command, extra): passed_at} if passed else {}
    kept = pass_records.keep_passes(passes, int(started_wall) if args.again is not None else None)
    if not kept and passes:
        with suppress(OSError):
            emit(sys.stderr, PASS_WRITE_WARNING + '\n')
    ran = time.monotonic() - started
    if stop_message:
        print(stop_message, file=sys.stderr)
        record_job('ran', 'stopped', last_wait, waited, ran, queue)
        return stop_code
    if finished and not copier.is_alive():  # only a capture that reached its end cleanly is evidence
        write_receipt(dispatch, args.command[3:], before, status, tail, extra)
    record_job('ran', 'ok' if status == 0 else 'failed', last_wait, waited, ran, queue)
    if status in RESERVED:
        print('heavy_run: the command exited %d, a code heavy_run reserves; reported as 1' % status, file=sys.stderr)
        return 1
    return status if status >= 0 else 128 - status


# Beside a heavy job, a light run's slot holds this text while it has no command. The kernel locks decide for this
# version. An older one, which reads the slot records and does not know the second lock, takes it for a held slot.
STARTING = b'starting\n'
PARTIAL_CHILD = re.compile(rb'"child":([1-9][0-9]{0,9})[,}]')


def record_starting(fd):
    """Publish the wrapper before a fast child can nest. Older readers still see a slot marked held."""
    with suppress(OSError):
        write_whole(fd, STARTING + f'{os.getpid()}\n'.encode('ascii'))


def starting_pid(raw):
    match = re.fullmatch(rb'starting\n([1-9][0-9]{0,9})\n', raw)
    if match and (pid := int(match[1])) < PID_LIMIT:
        return pid
    return None


def previous_group_running(fd, strict=False):
    """True when the record left by an earlier wrapper names a process group that is alive. With `strict` (a light
    slot's record), an empty record is free and a nonempty one that cannot be decoded or validated (an interrupted or
    short publication) counts as held, unless the complete `child` field it still shows names a group that is gone
    (fail closed); without it, an invalid record reads as unknown and holds nothing."""
    raw = os.pread(fd, 1024, 0)
    data = parse_record(raw)
    if data is not None:
        return bool(data.get('child') and group_alive(data['child']))
    if not strict or not raw or raw == STARTING or starting_pid(raw) is not None:
        return False
    match = PARTIAL_CHILD.search(raw)
    if match and int(match.group(1)) < PID_LIMIT:
        return group_alive(int(match.group(1)))
    return True


def open_record(name):
    """A read-only descriptor of an existing lock file, None when it does not exist; Refused when it cannot be opened
    or is not a private regular file we own. Reading a record needs no write access, so a sandbox that allows only
    the main lock can still check the slots."""
    try:
        with data_root.anchor_folder() as folder:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Refused('lock location refused') from error
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or info.st_mode & 0o077):
        os.close(fd)
        raise Refused('lock location refused')
    return fd


def light_group_running():
    """Why exclusive admission must wait for a light run's leftovers, else None. A slot file that exists but cannot be
    opened or read safely counts as held by an unknown live group (fail closed); a missing one is free. A run whose
    wrapper still holds the slot is no leftover: it started beside the heavy job."""
    for index in range(1, SLOT_MAX + 1):
        try:
            fd = open_record(SLOT_NAME % index)
        except Refused:
            return 'a light slot record cannot be checked'
        if fd is None:
            continue
        try:
            if previous_group_running(fd, strict=True):
                who = read_record(fd)
                if who is not None and held_exclusively(fd) and not mark_process_exited(who['pid']):
                    return LIGHT_HELD
                return 'a light run started by a stopped wrapper is still running'
        except OSError:
            return 'a light slot record cannot be checked'
        finally:
            os.close(fd)
    return None


def leftover_wait():
    leftover = light_group_running()
    return leftover, 'lock' if leftover == LIGHT_HELD else 'orphan'


def optional_lock(name):
    """The lock file's descriptor, or None when its location is refused."""
    try:
        return open_lock(name)
    except Refused:
        return None


def slots_usable(count):
    """True when every configured slot file can be opened."""
    for index in range(1, count + 1):
        fd = optional_lock(SLOT_NAME % index)
        if fd is None:
            return False
        os.close(fd)
    return True


REGISTER_PAUSE = 0.01
# A heavy waiter registered with no wait cap keeps light admissions out this long after its last try.
PENDING_NS = 5 * 10 ** 9
MARK = b'%010d %020d\n'
MARK_LEN = 32
# Each heavy waiter keeps its own record, so one waiter that leaves never erases another's.
MARK_RECORDS = 16
# After the marks, one record per mark names the waiter's pid and repository. An older version reads the marks alone.
REPO_MARK = b'%010d %-40s\n'
REPO_LEN = 52


def mark_process_exited(pid):
    """A wrapper can exit before its caller reaps it, while kill(pid, 0) still succeeds."""
    try:
        if sys.platform == 'linux':
            try:
                with open('/proc/%d/stat' % pid, 'rb') as process:
                    # The command name can contain spaces and parentheses. The state follows its closing parenthesis.
                    return process.read(512).rpartition(b') ')[2][:1] in (b'Z', b'X')
            except FileNotFoundError:
                os.kill(pid, 0)  # ESRCH if it is gone; otherwise /proc is unavailable
        if sys.platform == 'darwin':
            with closing(select.kqueue()) as queue:
                watch = select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                                      fflags=select.KQ_NOTE_EXIT)
                queue.control([watch], 0, 0)  # ESRCH if it already exited, including a zombie
                return bool(queue.control(None, 1, 0))
    except ProcessLookupError:
        return True
    except OSError:
        pass  # unavailable probe: keep treating the PID as live
    return False


def mark_live(record, now):
    """True when `record` is one whole mark naming a live pid before its wait cap; None when it is not a whole mark."""
    parts = record[:-1].split(b' ')
    if (len(record) != MARK_LEN or not record.endswith(b'\n') or len(parts) != 2 or len(parts[0]) != 10
            or len(parts[1]) != 20 or not all(part.isdigit() for part in parts)):
        return None
    pid, deadline = int(parts[0]), int(parts[1])
    if now >= deadline:
        return False
    if pid <= 1:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return not mark_process_exited(pid)


def mark_pending(intent, until=None):
    """Write, before each try to register, this wrapper's pid and the system-wide monotonic time of its wait cap into
    its own record, so light admissions refuse while this heavy waiter lives and may still start. The record is the one
    that already names this pid, else the first that is empty or names no live waiter, else the pid's own index.
    Writing needs no lock, so the mark is in place even while a light admission holds the intent lock exclusively.
    True only when the whole record was written."""
    now = time.monotonic_ns()
    deadline = now + PENDING_NS if until is None else int(until * 10 ** 9)
    own = b'%010d ' % os.getpid()
    mark = MARK % (os.getpid(), max(deadline, 0))
    taken = set()
    try:
        for _ in range(MARK_RECORDS):
            raw = os.pread(intent, MARK_LEN * MARK_RECORDS, 0)
            records = [raw[k:k + MARK_LEN] for k in range(0, MARK_LEN * MARK_RECORDS, MARK_LEN)]
            index = next((k for k, record in enumerate(records) if record.startswith(own)), None)
            if index is None:
                index = next((k for k, record in enumerate(records) if k not in taken and (
                    not record.strip(b'\0') or mark_live(record, now) is False)), os.getpid() % MARK_RECORDS)
            if os.pwrite(intent, mark, index * MARK_LEN) != MARK_LEN:
                return False
            # Two new waiters may pick the same free record; the one whose write did not stay moves to another.
            if os.pread(intent, MARK_LEN, index * MARK_LEN) == mark:
                mark_repository(intent, index)
                return True
            taken.add(index)
        return False
    except OSError:
        return False


def mark_repository(intent, index):
    """Name this waiter's repository beside its mark. Without it the mark stops every light run."""
    repo = repository()[0]
    with suppress(OSError):
        os.pwrite(intent, REPO_MARK % (os.getpid(), (repo or '').encode('ascii', 'replace')),
                  MARK_LEN * MARK_RECORDS + index * REPO_LEN)


def marked_repository(intent, index, pid):
    raw = os.pread(intent, REPO_LEN, MARK_LEN * MARK_RECORDS + index * REPO_LEN)
    if len(raw) != REPO_LEN or not raw.startswith(b'%010d ' % pid):
        return None
    return raw[11:-1].decode('ascii', 'replace').strip() or None


def explained_marks(who):
    """Which marks do not stop a light run beside the running heavy job `who`: the marks that the running jobs left,
    and those of waiters from the job's own repository, which cannot start before it ends. None: every mark counts."""
    if who is None:
        return None
    second = holder(SECOND_NAME)
    running = {who['pid'], second['pid'] if second else who['pid']}
    return lambda pid, repo: pid in running or bool(repo and repo == who.get('repo'))


def stand_aside(intent, lock, until):
    """True when this heavy waiter is behind a running job of its own repository and keeps only its mark, so light
    runs can start beside that job. The mark stops them again as soon as the job ends."""
    if intent is None:
        return False
    who = running_peer(lock) or second_job()
    if who is None or not who.get('repo') or who['repo'] != repository()[0] or not mark_pending(intent, until):
        return False
    fcntl.flock(intent, fcntl.LOCK_UN)
    return True


def heavy_pending(intent, explained=None):
    """True when any heavy waiter's record names a live wrapper before its wait cap and `explained(pid, repository)`,
    when given, does not account for it. An empty intent file holds no
    mark; one that cannot be read counts as pending, and so does a record that is not one whole mark while the file
    was written in the last `PENDING_NS` (fail closed: a waiter whose write was cut short rewrites it on its next try)."""
    try:
        raw = os.pread(intent, MARK_LEN * MARK_RECORDS, 0)
        written = os.fstat(intent).st_mtime_ns
    except OSError:
        return True
    now = time.monotonic_ns()
    for k in range(0, len(raw), MARK_LEN):
        record = raw[k:k + MARK_LEN]
        if not record.strip(b'\0'):
            continue
        live = mark_live(record, now)
        if live and explained is not None:
            pid = int(record[:10])
            with suppress(OSError):
                if explained(pid, marked_repository(intent, k // MARK_LEN, pid)):
                    continue
        if live or (live is None and time.time_ns() - written < PENDING_NS):
            return True
    return False


def announce_waiting(intent, until=None):
    """Hold the intent lock shared while a heavy run waits, so no new light run is admitted; every heavy waiter holds it
    at once. A light admission holds it exclusively for a moment, so a try that collides with one is retried at once,
    until it holds or `until` (a monotonic time) passes. Each try is preceded by the pending mark, which every light
    admission reads under the exclusive lock, so no light run passes during the pause between tries; when the mark
    cannot be written, the try is repeated without a pause instead."""
    if intent is None:
        return
    while True:
        marked = mark_pending(intent, until)
        try:
            fcntl.flock(intent, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if until is None or time.monotonic() >= until:
                return
            time.sleep(REGISTER_PAUSE if marked else 0)


def slot_busy(index):
    """True when slot `index` is held, names a live group, or cannot be checked; False when free or missing."""
    try:
        fd = open_record(SLOT_NAME % index)
    except Refused:
        return True
    if fd is None:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return previous_group_running(fd, strict=True)
    except OSError:
        return True
    finally:
        os.close(fd)


def release(lock, slot):
    fcntl.flock(lock, fcntl.LOCK_UN)
    if slot is not None:
        close_slot(slot)


def close_slot(slot):
    """Give up a light slot, and the second heavy lock when the run holds it shared."""
    with suppress(OSError):
        raw = os.pread(slot[0], 1024, 0)
        if raw == STARTING or starting_pid(raw) is not None:
            os.ftruncate(slot[0], 0)
    for fd in slot:
        os.close(fd)


def inherited_locks(lock, slot):
    """The read-only descriptors that hold a run's kernel locks: beside a heavy job, the second lock and not the main."""
    if slot is None:
        return (lock,)
    return (slot[2] if len(slot) == 3 else lock), slot[1]


HEAVY_HELD = 'another heavy job holds the lock'
HEAVY_ORPHAN = 'a heavy job started by a stopped wrapper is still running'
LIGHT_HELD = 'light runs still hold their slots'
SECOND_REFUSED = 'the second heavy lock cannot be checked'
SECOND_BUSY = 'the first and second heavy slots are in use'
SECOND_ORPHAN = 'a second heavy job started by a stopped wrapper is still running'
SECOND_JOB = 'second heavy job'
BESIDE = 'light run beside a heavy job'


def try_lock(fd, mode):
    try:
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def try_exclusive(fd):
    return try_lock(fd, fcntl.LOCK_EX)


def running_peer(peer):
    """The valid record of the heavy job that runs under `peer`'s lock, else None."""
    who = read_holder(peer)
    if (who is None or not who.get('heavy') or not who.get('child') or not group_alive(who['child'])
            or mark_process_exited(who['pid'])):
        return None
    return who


def second_job():
    """The valid record of the heavy job that holds the second lock, else None."""
    try:
        peer = open_record(SECOND_NAME)
    except Refused:
        return None
    if peer is None:
        return None
    try:
        who = running_peer(peer)
        return who if who is not None and held_exclusively(peer) else None
    except OSError:
        return None
    finally:
        os.close(peer)


def peer_wait(peer, subject=SECOND_JOB):
    """(record, reason, kind) from the peer's published record alone; the reason is None when `subject`, a second job
    or a light run, may try."""
    who = running_peer(peer)
    if who is None:
        return who, HEAVY_HELD + '; %s needs a valid heavy holder record' % subject, 'lock'
    repo, _ = repository()
    if not repo or not who.get('repo'):
        return who, subject + ' needs both repository codes', 'lock'
    if repo == who['repo']:
        return who, subject + ' must be from a different repository', 'lock'
    if time.time() - who['started'] < SECOND_MIN_AGE:
        return who, subject + ' waits until the other job has run for 60 s', 'lock'
    return who, None, None


def second_job_wait(peer, config, watch, subject=SECOND_JOB):
    """Check the published peer and take fresh readings while this admission holds its own lock."""
    who, reason, kind = peer_wait(peer, subject)
    if reason is not None:
        return reason, kind
    reason, kind = resource_wait_kind(config, watch, second=True)
    if reason is not None:
        return (subject if subject == BESIDE else 'second heavy admission') + ': ' + reason, kind
    if not held_exclusively(peer) or read_record(peer) != who:
        return 'second heavy admission changed while checking the other job', 'lock'
    return None, None


def check_second_lock(config=None, watch=None, subject=SECOND_JOB):
    """Check the second lock while holding the main lock: alone for a heavy job, shared for a light run (`BESIDE`).
    With a `config`, `subject` may start beside the job that holds the second lock when it meets the conditions.
    A reader can see a running job even if writes are denied."""
    try:
        peer = open_record(SECOND_NAME)
    except Refused:
        return (SECOND_REFUSED, 'lock') if config is None or subject == BESIDE else (None, None)
    if peer is None:
        return None, None
    try:
        if not held_exclusively(peer):
            if previous_group_running(peer):
                return SECOND_ORPHAN, 'orphan'
            return None, None
        if config is not None:
            writable = optional_lock(SECOND_NAME)
            if writable is not None:
                os.close(writable)
                return second_job_wait(peer, config, watch, subject)
        return 'a second heavy job holds the lock', 'lock'
    except OSError:
        return SECOND_REFUSED, 'lock'
    finally:
        os.close(peer)


def lights_beside(name=SECOND_NAME):
    """True while light runs hold the lock shared. The probe takes that lock alone for a moment."""
    try:
        fd = open_record(name)
    except Refused:
        return False
    if fd is None:
        return False
    try:
        return not try_exclusive(fd) and not held_exclusively(fd)
    except OSError:
        return False
    finally:
        os.close(fd)


def shared_beside(name):
    """True while light runs that started beside a heavy job hold this lock shared. On the main lock, which every light
    run shares, that is so while a heavy job holds the second lock: it started when the main lock was held alone."""
    return (name == SECOND_NAME or lock_state(SECOND_NAME) == 'held') and lights_beside(name)


def primary_wait(fd, config, watch, allow_second):
    if previous_group_running(fd):
        return HEAVY_ORPHAN, 'orphan'
    if lights_beside():  # they outlived the heavy job that they started beside
        return LIGHT_HELD, 'lock'
    leftover, kind = leftover_wait()
    if leftover:
        return leftover, kind
    return check_second_lock(config if allow_second else None, watch)


def second_lock_pair():
    fd = optional_lock(SECOND_NAME)
    if fd is None:
        return None
    try:
        return fd, open_twin(fd, SECOND_NAME)
    except Refused:
        os.close(fd)
        return None


def take_heavy(lock, config, watch, allow_second):
    """On success, keep the main lock or return the pair of descriptors for the second lock."""
    if try_exclusive(lock):
        reason, kind = primary_wait(lock, config, watch, allow_second)
        if reason is not None:
            fcntl.flock(lock, fcntl.LOCK_UN)
        return reason, kind, None
    # The peer's record comes first: a start that cannot be second never takes the second lock, so a main holder still
    # in admission (no valid record yet) does not see it held and give way.
    _, early, early_kind = peer_wait(lock) if allow_second else (None, None, None)
    pair = second_lock_pair() if allow_second else None
    if pair is None:
        return (HEAVY_HELD if held_exclusively(lock) else LIGHT_HELD), 'lock', None
    fd, twin = pair
    admitted = False
    try:
        if early is not None:
            # Name the same state as a start that takes the lock. The shared probe runs only beside a live second group.
            if not held_exclusively(lock):
                return LIGHT_HELD, 'lock', None
            if previous_group_running(fd):
                if held_exclusively(twin):
                    return SECOND_BUSY, 'lock', None
                return SECOND_ORPHAN, 'orphan', None
            leftover, kind = leftover_wait()
            return (leftover, kind, None) if leftover and leftover != LIGHT_HELD else (early, early_kind, None)
        if not try_exclusive(twin):
            both = held_exclusively(lock) and held_exclusively(twin)
            return (SECOND_BUSY if both else LIGHT_HELD), 'lock', None
        # Only a still-exclusive peer can make this a second admission. If the main lock is shared or just became
        # free, drop the second lock and retry from the main lock at the next poll.
        if not held_exclusively(lock):
            return LIGHT_HELD, 'lock', None
        if previous_group_running(fd):
            return SECOND_ORPHAN, 'orphan', None
        leftover, kind = leftover_wait()
        if leftover:
            return leftover, kind, None
        try:
            reason, kind = second_job_wait(lock, config, watch)
        except OSError:
            return HEAVY_HELD + '; second heavy job cannot check the holder record', 'lock', None
        admitted = reason is None
        return reason, kind, pair if admitted else None
    finally:
        if not admitted:
            os.close(twin)
            os.close(fd)


def take_slot(fd, intent, config, watch):
    """(None, None, slot) with the lock shared and one light slot held, else (reason, wait kind, None); the slot is
    (writable descriptor, read-only descriptor that holds the slot's kernel lock). A run admitted beside a heavy job
    holds the second lock shared in place of the main one, on a third descriptor of its slot.

    The intent lock is held exclusively across the whole admission, so no heavy waiter can register unseen in between,
    and a heavy waiter whose try collided with an earlier admission has left its pending mark."""
    if not try_exclusive(intent):
        return YIELD_TO_HEAVY, 'lock', None
    try:
        # Marks come first, so a light run that must give way never takes the main lock.
        marked = heavy_pending(intent)
        if (marked and unexplained_marks(intent)) or not try_lock(fd, fcntl.LOCK_SH):
            return admit_beside(fd, intent, config, watch)
        return admit_light(fd, intent if marked else None, config, watch)
    finally:
        fcntl.flock(intent, fcntl.LOCK_UN)


def unexplained_marks(intent):
    """True when a heavy waiter's mark stops a light run, with the job that holds the second lock, if any, taken as the
    only heavy job."""
    return heavy_pending(intent, explained_marks(second_job()))


def admit_beside(fd, intent, config, watch):
    """Admit a light run beside the one heavy job that holds the main lock `fd`, with the second lock held shared.

    The main lock comes first and is only read, the second lock and the slot follow, and no try blocks, so an
    admission never waits while it holds a lock. The slot reads as held before the last look at the main lock: a
    heavy job that takes the main lock after that look finds the shared second lock, and one of an older version,
    which does not know that lock, finds the slot."""
    who, reason, kind = peer_wait(fd, BESIDE)
    running = who if who is not None and held_exclusively(fd) else None
    if heavy_pending(intent, explained_marks(running)):
        return YIELD_TO_HEAVY, 'lock', None
    if reason is not None:
        return reason, kind, None
    pair = second_lock_pair()
    if pair is None:
        return HEAVY_HELD + '; ' + SECOND_REFUSED, 'lock', None
    os.close(pair[0])
    second, slot = pair[1], None
    admitted = False
    try:
        if not try_lock(second, fcntl.LOCK_SH):
            return SECOND_BUSY, 'lock', None
        if previous_group_running(second):
            return SECOND_ORPHAN, 'orphan', None
        reason, kind = second_job_wait(fd, config, watch, BESIDE)
        if reason is not None:
            return reason, kind, None
        reason, kind, slot = free_slot(config)
        if reason is not None:
            return reason, kind, None
        write_whole(slot[0], STARTING)
        if not held_exclusively(fd) or read_record(fd) != who or not group_alive(who['child']):
            return BESIDE + ': the heavy job ended during the check', 'lock', None
        admitted = True
        return None, None, (*slot, second)
    except OSError:
        return BESIDE + ': the locks cannot be checked', 'lock', None
    finally:
        if not admitted:
            close_slot((*slot, second)) if slot else os.close(second)


def try_admission(config, watch, lock, intent, light, *, deadline=None, second=False):
    """Check resources then acquire the kernel locks, both at entry and when a light batch queues again."""
    global PROBE_DEADLINE
    PROBE_DEADLINE = deadline
    try:
        reason, kind = resource_wait_kind(config, watch)
        if reason is not None:
            return reason, kind, None
        if deadline is not None and time.monotonic() >= deadline:
            return 'the last reading ended past the cap', 'cap', None
        if light:
            return take_slot(lock, intent, config, watch)
        return take_heavy(lock, config, watch, second)
    finally:
        PROBE_DEADLINE = None


def admit_light(fd, intent, config, watch):
    """Admit a light run under the main lock `fd`, which the caller holds shared, also beside a heavy job that holds the
    second lock. No heavy job can start while the main lock is shared, so that job stays the only one. `intent` is
    given when that job explained the marks there; it can have ended since, so they are read again."""
    slot = None
    if previous_group_running(fd):
        reason, kind = HEAVY_ORPHAN, 'orphan'
    else:
        reason, kind = check_second_lock(config, watch, BESIDE)
    if reason is None and intent is not None and unexplained_marks(intent):
        reason, kind = YIELD_TO_HEAVY, 'lock'
    if reason is None:
        reason, kind, slot = free_slot(config)
    if reason is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
    return reason, kind, slot


def free_slot(config):
    """(None, None, slot) with one light slot held, else (reason, wait kind, None)."""
    count, source = config['light_slots'], config.get('sources', {}).get('light_slots')
    # Slots above a lowered limit may still be held; they count against it. Every light admission holds the intent
    # lock exclusively, so no slot is taken between this count and the take below.
    full = f'all {count} light slots are in use'
    if source:
        full += f' ({source})'
    if sum(slot_busy(index) for index in range(1, SLOT_MAX + 1)) >= count:
        return full, 'lock', None
    for index in range(1, count + 1):
        try:
            slot = open_lock(SLOT_NAME % index)
        except Refused:
            continue
        try:
            held = open_twin(slot, SLOT_NAME % index)
        except Refused:
            os.close(slot)
            continue
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(held)
            os.close(slot)
            continue
        if previous_group_running(slot, strict=True):
            os.close(held)
            os.close(slot)
            continue
        os.ftruncate(slot, 0)
        return None, None, (slot, held)
    return full, 'lock', None


SHARED_BY_LIGHTS = ': shared by light runs that started beside a heavy job'


def waiter_state():
    """yes, no or unknown: a heavy waiter holds the intent lock, or its live mark names no running job's wrapper."""
    state = intent_state()
    if state != 'free':
        return {'held': 'yes', 'admitting': 'no'}.get(state, 'unknown')
    fd = optional_lock(INTENT_NAME)
    if fd is None:
        return 'unknown'
    try:
        if not heavy_pending(fd):
            return 'no'
        owners = [holder(name) for name in (LOCK_NAME, SECOND_NAME) if lock_state(name) == 'held']
        if None in owners:
            return 'unknown'
        return 'yes' if heavy_pending(fd, lambda pid, _repo: pid in [who['pid'] for who in owners]) else 'no'
    finally:
        os.close(fd)


def print_heavy_status(name, title):
    try:
        fd = open_record(name)
        if fd is not None:
            try:
                if held_exclusively(fd):
                    who = read_holder(fd)
                    print(title + ': held' + ('\n' + describe(who) if who else ', owner unknown'))
                    return 'held'
                if previous_group_running(fd):
                    print(title + ': free, but a job from a stopped wrapper is still running')
                    return 'orphan'
                if shared_beside(name):
                    print(title + SHARED_BY_LIGHTS)
                    return 'shared'
            finally:
                os.close(fd)
    except (Refused, OSError):
        print(title + ': location refused')
        return 'refused'
    print(title + ': free')
    return 'free'


def status():
    state = print_heavy_status(LOCK_NAME, 'heavy lock')
    if state == 'refused':
        return 78
    second = print_heavy_status(SECOND_NAME, 'second heavy lock')
    in_use = [index for index in range(1, SLOT_MAX + 1) if slot_held(index)]
    stopped = [index for index in range(1, SLOT_MAX + 1) if index not in in_use and slot_orphaned(index)]
    config, _, sources = heavy_limit_details()
    print(f"light slots: {len(in_use) + len(stopped)} of {config['light_slots']} in use ({sources['light_slots']})")
    for index in sorted(in_use + stopped):
        if index in stopped:
            print("light slot %d: held by a stopped wrapper's live group" % index)
            continue
        who = holder(SLOT_NAME % index)
        print('light slot %d: owner unknown' % index if not who else 'light slot %d:\n' % index + describe(who))
    print('heavy job waiting: %s' % waiter_state())
    processes = waiting_count()
    running = (state == 'held') + (second == 'held') + len(in_use)
    waiting = None if processes is None else max(0, processes - running)
    print('waiting: %s' % ('unknown' if waiting is None else 'about %d' % waiting))
    load, free = read_load(), read_free_gb()
    light_load, light_source = light_load_limit(config, sources)
    print(f"load limit: {config['load']:g} ({sources['load']})")
    print(f"light load limit: {light_load:g} ({light_source})")
    print('load: %s' % ('unknown' if load is None else '%.1f' % load))
    print('memory: %s' % ('unknown' if free is None else '%.1f GB free' % free))
    if memory_gates_available():
        print('pressure: %s' % (read_pressure() or 'unknown'))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='heavy_run.py')
    parser.add_argument('--poll', type=float, default=POLL_SECONDS, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest='action', required=True)
    runner = sub.add_parser('run')
    runner.add_argument('--label', default='heavy job')
    runner.add_argument('--again', metavar='REASON', help='run despite a previous pass at this head')
    runner.add_argument('--pass-env', action='append', default=[], metavar='NAME')
    runner.add_argument('--max-minutes', type=float, default=None,
                        help='stop the command after this long (default 90, a light run %d); above %d the run '
                             'counts as a heavy job' % (LIGHT_MINUTES, LIGHT_MINUTES))
    runner.add_argument('--wait-seconds', type=float, default=None, help=argparse.SUPPRESS)
    runner.add_argument('--max-seconds', type=float, default=None, help=argparse.SUPPRESS)
    # The caller's limit for the wait and the command together (verify_claim.py); it only shortens the two limits above.
    runner.add_argument('--total-seconds', type=float, default=None, help=argparse.SUPPRESS)
    runner.add_argument('--batch', action='store_true',
                        help='run each unittest module as its own child; light workers yield to waiting heavy jobs')
    runner.add_argument('--max-minutes-each', type=float, default=None,
                        help='with --batch: stop one module after this long (default 90, a light run %d); above %d '
                             'the run counts as a heavy job' % (LIGHT_MINUTES, LIGHT_MINUTES))
    runner.add_argument('--max-seconds-each', type=float, default=None, help=argparse.SUPPRESS)
    runner.add_argument('--baseline', default=None, metavar='REF',
                        help='with --batch: report only failures not already failing at the merge base with REF')
    runner.add_argument('--jobs', default='auto', metavar='N',
                        help='with --batch: run up to N light modules at once (default auto: the light slots)')
    runner.add_argument('--together', action='append', default=[], metavar='MODULE,MODULE',
                        help='with --batch: modules that depend on each other, run in this order by one worker')
    runner.add_argument('--share-fd', type=int, default=None, help=argparse.SUPPRESS)
    runner.add_argument('command', nargs=argparse.REMAINDER)
    sub.add_parser('status')
    args = parser.parse_args(argv)
    if args.action == 'status':
        return status()
    if args.command[:1] == ['--']:
        args.command = args.command[1:]
    return run(args)


if __name__ == '__main__':
    sys.exit(main())
