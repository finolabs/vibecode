#!/usr/bin/env python3
"""Run or show the current repository's stored checks; optionally write a local receipt.

Usage, from inside the repository:
  checks.py run [--changed] [--base <ref>]   run the stored list in order, stop at the first failure
  checks.py run --dispatch <ledger id>       the same whole run; a pass writes that dispatch's verification receipt
  checks.py show                             print the stored list and the local-receipt mode
  checks.py merge-tree --base <sha> --head <sha>
                                             run the checks marked "merge_tree" on the clean merge of base and head
  checks.py usage --from <runs.json> [--files-from <paths.json>] [--limit-minutes N]
                                             summarise CI runs and minutes from files; no network, no process

Each check is an argument array from the repository's approved check file (written only by setup's
`checks_setup.py`), run with no shell and an allowlisted environment; the checks' own output streams through. A heavy
check (the default) is launched through `heavy_run.py`'s canonical form and queues for the machine-wide lock. A check
the approved file marks `"heavy": false` runs directly, outside the lock and the load gate: it refuses while a pause is
active (exit 77), waits only while macOS memory pressure reads critical (up to the heavy-job wait cap, then exit 75)
runs in its own process group until every member is gone, and that group is stopped after the maximum job time (exit
124). `--changed` keeps only the checks the change since the base touches: a
`python -m unittest discover -s tests` check keeps its discovery and gets one `--pattern <file>` run per module
`select_tests.py` names, only when the tests folder is flat (see `layout_covered`); every other check, unittest form
and layout runs whole.
A run of the whole list first removes any earlier receipt for its head, so the latest full run of that head decides; when
the repository's local-receipt mode is on, a passing run of the whole list on a clean tree whose head did not
move writes a receipt (repository code, head, list digest) in the private state folder. One whole-list run per
repository at a time: it holds a private lock file beside the receipt from before the removal until the receipt is
written or declined, and a second one refuses. `--changed` neither writes nor removes a receipt and takes no lock.
`--dispatch <id>` (never with `--changed`, whatever the local-receipt mode) first removes that dispatch's earlier
verification receipt, then, when the whole list passed on a clean tree whose head and list did not move, writes the
record.py verification receipt for this checkout and head that `ledger.py finish --outcome accepted` requires.
`merge-tree` (review-merge-throughput part D) takes the commands and policy from the approved list, never from the
candidate: it computes the clean merge of the current base and the reviewed head with `git merge-tree` from local
objects, extracts that tree with `git archive` into a private temporary folder outside the checkout (the caller's
working tree and index are never touched; a path an archive's `export-ignore` drops is not in the candidate), runs each
marked check there through `heavy_run.py`, and writes one merge-tree receipt for that head (base, head, tree, marked-check
digest, result, the failing check). It first removes the head's earlier merge-tree receipt; a conflict, an unavailable
object, a check that did not run (heavy_run's exit 75 or 77) or a policy change during the run writes none.
It edits no file of the
repository and makes no network call. Exits: 0 passed, 1 a check failed, 2 refused or unknown, 3 invalid list or malformed
usage input.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I
import checks_list as cl
import heavy_run as hr
import project_progress as pp
import run_env
import select_tests

HEAVY = Path(__file__).resolve().parent / 'heavy_run.py'
MODULE = re.compile(r'tests\.test_[A-Za-z0-9_]{1,100}')
DEFAULT_BASE = 'origin/main'
DISPATCH = re.compile(r'd[0-9]{8}-[0-9]{6}-[0-9a-f]{4}')  # the ids `ledger.py start` prints
VERIFICATION = 'state/verification'  # where record.py keeps the receipts `ledger.py finish` reads


class Refused(Exception):
    pass


def launch_argv(name, argv):
    """The canonical heavy_run.py launch form; the check's own argument array follows `--` unchanged."""
    return [sys.executable, '-I', str(HEAVY), 'run', '--label', 'check ' + name, '--', *argv]


def run_one(name, argv, root):
    done = subprocess.run(launch_argv(name, argv), cwd=root, env=run_env.environment(), check=False)
    return done.returncode


LIGHT_POLL = 15.0
LIGHT_GRACE = 10.0  # seconds between SIGTERM and SIGKILL, and after SIGKILL, as heavy_run.py waits


def light_wait():
    """None when a light check may start now, else (exit code, reason). It never takes the heavy-job lock or reads
    the load: a light check refuses during a pause, checked again at every poll and right before the start, and waits
    only while memory pressure reads critical; an unreadable reading does not wait (the heavy gate's stricter rule is
    for heavy jobs)."""
    if hr.pause_active():
        return 77, 'a pause is active'
    if not hr.memory_gates_available():
        return None
    deadline = time.monotonic() + hr.limits()['wait_minutes'] * 60
    while hr.read_pressure() == 'critical':
        if time.monotonic() >= deadline:
            return 75, 'memory pressure stayed critical until the wait cap'
        time.sleep(LIGHT_POLL)
        if hr.pause_active():
            return 77, 'a pause is active'
    return None


def run_light(argv, root):
    """Run one light check in its own process group and wait until that whole group is gone, so a worker the check
    left behind holds the run like the check itself; after `Max job minutes` the group gets SIGTERM, then SIGKILL."""
    import signal
    blocked = light_wait()
    if blocked is not None:
        print(f'checks: light check not started: {blocked[1]}', file=sys.stderr, flush=True)
        return blocked[0]
    max_seconds = hr.limits()['max_minutes'] * 60
    try:
        child = subprocess.Popen(list(argv), cwd=root, env=run_env.environment(), start_new_session=True)
    except OSError:
        print('checks: could not start the light check', file=sys.stderr, flush=True)
        return 127

    def forward(number, _frame):
        try:
            os.killpg(child.pid, number)
        except OSError:
            pass

    previous = {number: signal.signal(number, forward) for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    limit = time.monotonic() + max_seconds
    timed_out, kill_at, status = False, None, None
    try:
        while True:
            if status is None:
                status = child.poll()
            if status is not None and not hr.group_alive(child.pid):
                break
            now = time.monotonic()
            if not timed_out and now >= limit:
                timed_out, kill_at = True, now + LIGHT_GRACE
                forward(signal.SIGTERM, None)
            elif timed_out and now >= kill_at:
                forward(signal.SIGKILL, None)
                if now >= kill_at + LIGHT_GRACE:
                    break
            time.sleep(0.05)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        if status is None:
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
    if timed_out:
        print('checks: light check stopped after the maximum run time', file=sys.stderr, flush=True)
        return 124
    return status if status >= 0 else 128 - status


def git(root, *args):
    """(exit code, stdout) of a read-only git query with a fixed prefix; never raises for a git failure."""
    try:
        done = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-c', 'core.untrackedCache=false',
                               '-C', str(root), *args], capture_output=True, text=True, encoding='utf-8',
                              timeout=60, check=False, env=run_env.environment())
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return 1, ''
    return done.returncode, done.stdout


def head(root):
    code, out = git(root, 'rev-parse', '--verify', 'HEAD^{commit}')
    out = out.strip()
    return out if code == 0 and cl.HEAD.fullmatch(out) else None


def clean(root):
    code, out = git(root, 'status', '--porcelain', '--untracked-files=all')
    return code == 0 and not out.strip()


def repository():
    root = pp.find_root(os.getcwd())
    if root is None:
        raise Refused('not inside a git repository')
    return root, pp.repository_code(root)


def full_run_lock(code):
    """An open fd holding an exclusive, non-blocking flock on `state/checks-receipts/<code>.lock`, a private
    regular file owned by this account; Refused when another full run holds it or the file is unsafe."""
    import data_root as dr
    import fcntl
    import stat
    if not isinstance(code, str) or not cl.CODE.fullmatch(code):
        raise Refused('invalid repository code')
    try:
        with dr.data_folder(cl.RECEIPTS, create=True, private=True) as folder:
            fd = os.open(code + '.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
                         dir_fd=folder)
    except (OSError, ValueError):
        raise Refused('the full-run lock could not be opened; nothing was run') from None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o077):
            raise Refused('the full-run lock could not be opened; nothing was run')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("another full run of this repository's checks is in progress") from None
        except OSError:
            raise Refused('the full-run lock could not be taken; nothing was run') from None
    except BaseException:
        os.close(fd)
        raise
    return fd


DISCOVERY_OPTIONS = {'-s': 'tests', '-p': 'test_*.py'}


def narrowable(argv):
    """True only for the forms the selector understands: `<python> -m unittest discover -s tests`, optionally with
    `-p test_*.py`, in either order. A bare `unittest` or `discover` starts at the repository root and recurses into
    every importable package, so it runs whole, as does every other form."""
    if not (len(argv) >= 3 and cl.program_name(argv[0]).startswith('python')
            and cl.INTERPRETER.fullmatch(cl.program_name(argv[0])) and argv[1:3] == ['-m', 'unittest']):
        return False
    rest = argv[3:]
    if not rest or rest[0] != 'discover' or len(rest) % 2 == 0:
        return False
    pairs = [(rest[i], rest[i + 1]) for i in range(1, len(rest), 2)]
    flags = [flag for flag, _ in pairs]
    return ('-s' in flags and len(set(flags)) == len(flags)
            and all(DISCOVERY_OPTIONS.get(flag) == value for flag, value in pairs))


def discovery_without_pattern(argv):
    """The stored `discover` argv with any `-p <pattern>` pair removed; `narrowable` has already checked its form."""
    kept = list(argv[:4])
    for index in range(4, len(argv), 2):
        if argv[index] != '-p':
            kept += argv[index:index + 2]
    return kept


def layout_covered(root, argv):
    """True when the selector's flat index of `tests/test_*.py` is exactly what discovery would find: no folder
    under `tests/` holds a Python file (discovery recurses into packages), and with the default pattern `test*.py`
    no top-level file matches it that `test_*.py` does not. Any doubt (a link, an unreadable folder) is False."""
    import fnmatch
    folder = Path(root) / 'tests'
    pattern = 'test_*.py' if '-p' in argv else 'test*.py'
    try:
        if folder.is_symlink() or not folder.is_dir():
            return False
        for entry in folder.iterdir():
            if entry.is_symlink():
                return False
            if entry.is_dir():
                if any(entry.rglob('*.py')):
                    return False
            elif fnmatch.fnmatchcase(entry.name, pattern) and not fnmatch.fnmatchcase(entry.name, 'test_*.py'):
                return False
    except OSError:
        return False
    return True


def narrow(checks, base, root):
    """[(label, argv)] to run and [(name, reason)] skipped, for the change since `base`."""
    if not select_tests.REF.fullmatch(base) or '..' in base:
        raise Refused('refused base')
    try:
        changed = select_tests.changed_files(base, root)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        raise Refused('git diff against the base failed; pass a known --base') from None
    if not changed:
        return [], [(name, 'no changed files') for name, _ in checks]
    modules, _ = select_tests.select(str(root), changed)
    plan, skipped = [], []
    for name, argv in checks:
        if (not narrowable(argv) or not layout_covered(root, argv)
                or not all(MODULE.fullmatch(module) for module in modules)):
            plan.append((name, argv))  # deny on doubt: an odd module name runs the check whole
        elif not modules:
            skipped.append((name, 'no Python test module names a changed file'))
        else:
            # Keep the stored discovery and change only its pattern: the start folder, import path and module names
            # stay those of the whole run, which a rewrite to `unittest tests.test_x` would change.
            stored = discovery_without_pattern(argv)
            for module in modules:
                plan.append((name, [*stored, '--pattern', module.removeprefix('tests.') + '.py']))
    return plan, skipped


def remove_verification(dispatch):
    """Remove the dispatch's verification receipt, if any, in one unlink; a missing receipt is fine."""
    import data_root as dr
    with dr.data_folder(VERIFICATION, create=True, private=True) as folder:
        try:
            os.unlink(dispatch + '.json', dir_fd=folder)
        except FileNotFoundError:
            pass


def write_verification(dispatch, start_head, root):
    """The receipt `ledger.py finish --outcome accepted` reads: this checkout, this head, the whole list passed."""
    import record
    record.write_verification(dispatch, start_head, 'passed', 'passed', [], root)


def run(changed, base, dispatch=None):
    root, code = repository()
    if dispatch and not changed:
        # Drop the dispatch's earlier receipt before any early return, so a changed or missing list leaves none.
        try:
            remove_verification(dispatch)
        except (OSError, ValueError):
            raise Refused('the earlier verification receipt could not be removed; nothing was run') from None
    checks, light, reason = cl.light_for(code, root=root)
    if reason == cl.CHANGED:
        print(f'Repository {code}: no checks (the check file {reason}); nothing was run. To use it, {cl.AGAIN}.',
              file=sys.stderr)
        return 3
    if reason:
        print(f'Repository {code}: no checks ({reason}); nothing was run. Set them with /setup checks.',
              file=sys.stderr)
        return 3 if reason in ('invalid', 'unreadable') else 2
    if changed:
        return run_list(root, code, checks, changed, base, light=light)
    # One full run per repository at a time, separate from (and never inside) the heavy-job lock: taken before the
    # old receipt is removed and the first heavy_run launch, released after the new receipt is written or declined.
    lock = full_run_lock(code)
    try:
        return run_list(root, code, checks, changed, base, dispatch, light)
    finally:
        os.close(lock)


def run_list(root, code, checks, changed, base, dispatch=None, light=frozenset()):
    digest = cl.list_digest(checks)
    mode = cl.receipt_mode(code, root=root)
    start_head = head(root) if not changed else None
    start_clean = (mode or dispatch) and not changed and clean(root)
    if changed:
        plan, skipped = narrow(checks, base, root)
    else:
        plan, skipped = list(checks), []
        # A failed rerun invalidates the receipt for its starting head only.
        try:
            if start_head is not None:
                cl.remove_receipt(code, start_head)
        except (OSError, ValueError):
            raise Refused('the earlier local receipt could not be removed; nothing was run') from None
        if dispatch:
            try:
                remove_verification(dispatch)
            except (OSError, ValueError):
                raise Refused('the earlier verification receipt could not be removed; nothing was run') from None
    for name, why in skipped:
        print(f'skipped {name}: {why}')
    for name, argv in plan:
        outside = name in light
        print(f'check {name}' + (' (light, outside the heavy-job lock)' if outside else '')
              + f': {cl.check_argv(list(argv))}', flush=True)
        result = run_light(argv, root) if outside else run_one(name, argv, root)
        if result != 0:
            print(f'check {name} failed with exit code {result}; later checks were not run.', flush=True)
            if mode:
                print('no local receipt: a check failed')
            if dispatch:
                print('no verification receipt: a check failed')
            return 1
    print(f'{len(plan)} checks passed' + (f', {len(skipped)} skipped' if skipped else '') + '.')
    if not mode and not dispatch:
        return 0
    if changed:
        print('no local receipt: a --changed run covers only part of the list')
        return 0
    end_head = head(root)
    current, reason = cl.checks_for(code, root=root)
    if not start_clean or not clean(root):
        why = 'the working tree is not clean'
    elif start_head is None or end_head != start_head:
        why = 'the head moved during the run'
    elif reason or cl.list_digest(current) != digest:
        why = 'the check list or its mode changed during the run'
    else:
        why = None
    if dispatch:
        if why:
            print('no verification receipt: ' + why)
        else:
            try:
                write_verification(dispatch, start_head, root)
                print(f'verification receipt written for {dispatch} at {start_head[:12]}: the whole approved list '
                      'passed in this checkout.')
            except (ImportError, OSError, ValueError, TypeError, subprocess.SubprocessError):
                print('no verification receipt: the receipt could not be written for this checkout and head')
    if not mode:
        return 0
    if why is None and not cl.receipt_mode(code, root=root):
        why = 'the check list or its mode changed during the run'
    if why is None:
        try:
            cl.write_receipt(code, start_head, digest)
        except (OSError, ValueError):
            print('no local receipt: the private state folder could not be written')
            return 0
        print(f'local receipt written for {start_head[:12]}: self-reported, it proves only that this machine '
              'ran the whole list at that head.')
        return 0
    print('no local receipt: ' + why)
    return 0


def materialize(root, tree, target):
    """Extract `tree` from the clone's objects into the new folder `target`; the data filter refuses links and paths
    that would leave it."""
    target.mkdir(mode=0o700)
    archive = subprocess.Popen(['git', '-c', 'core.fsmonitor=false', '-C', str(root), 'archive', '--format=tar', tree],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                               env=run_env.environment())
    try:
        with tarfile.open(fileobj=archive.stdout, mode='r|') as stream:
            stream.extractall(target, filter='data')
    finally:
        archive.stdout.close()
        code = archive.wait(timeout=60)
    if code != 0:
        raise ValueError('git archive failed')


def merge_tree_run(base, head):
    root, code = repository()
    checks, reason = cl.merge_tree_for(code, root)
    if reason or not checks:
        print(f'Repository {code}: no merge-tree check ({reason or "none is marked in the approved list"}); nothing was '
              'run. Set it with /setup checks.', file=sys.stderr)
        return 3 if reason in ('invalid', 'unreadable', cl.CHANGED) else 2
    try:
        cl.remove_merge_receipt(code, head)
    except (OSError, ValueError):
        raise Refused('the earlier merge-tree receipt could not be removed; nothing was run') from None
    tree, why = cl.merged_tree(root, base, head)
    if why:
        print(f'no merge-tree receipt: {why}; nothing was run')
        return 1
    digest = cl.list_digest(checks)
    failed = None
    with tempfile.TemporaryDirectory(prefix='fnl-merge-tree-') as scratch:
        candidate = Path(scratch).resolve() / 'tree'
        if root.resolve() == candidate or root.resolve() in candidate.parents:
            raise Refused('the temporary folder lies inside the checkout; nothing was run')
        try:
            materialize(root, tree, candidate)
        except (OSError, ValueError, TypeError, tarfile.TarError, subprocess.SubprocessError):
            print('no merge-tree receipt: the merged tree could not be extracted to scratch; nothing was run')
            return 2
        for name, argv in checks:
            print(f'check {name} on the merged tree {tree[:12]}: {cl.check_argv(list(argv))}', flush=True)
            result = run_one(name, argv, candidate)
            if result in hr.RESERVED:
                print(f'no merge-tree receipt: check {name} did not run (exit {result}); no test ran')
                return 1
            if result != 0:
                failed = name
                print(f'check {name} failed on the merged tree with exit code {result}; later checks were not run.')
                break
    current, reason = cl.merge_tree_for(code, root)
    if reason or cl.list_digest(current) != digest:
        print('no merge-tree receipt: the check policy changed during the run')
        return 1
    try:
        cl.write_merge_receipt(code, base, head, tree, digest, failed)
    except (OSError, ValueError):
        print('no merge-tree receipt: the private state folder could not be written')
        return 2
    print(f'merge-tree receipt written for base {base[:12]} and head {head[:12]} (tree {tree[:12]}): '
          + (f'check {failed} failed.' if failed else 'every marked check passed.'))
    return 1 if failed else 0


def show():
    root, code = repository()
    checks, light, reason = cl.light_for(code, root=root)
    if reason:
        print(f'Repository {code}: no checks ({reason}).' + (f' Nothing runs; {cl.AGAIN}.'
                                                              if reason == cl.CHANGED else ''))
        return 3 if reason in ('invalid', 'unreadable', cl.CHANGED) else 0
    print(f'Repository {code}:')
    for name, argv in checks:
        print(f'{name} = {cl.check_argv(list(argv))}' + (' (light)' if name in light else ''))
    print('local receipt: ' + ('on' if cl.receipt_mode(code, root=root) else 'off'))
    return 0


# What the minutes cost: read a run list the agent produced with the host's own command; no network, no process

USAGE_LIMIT = 5 * 1024 * 1024
MAX_RUNS = 5000
RUN_REQUIRED = {'databaseId', 'event', 'workflowName', 'startedAt', 'updatedAt'}
RUN_ALLOWED = RUN_REQUIRED | {'headBranch', 'conclusion', 'createdAt', 'status'}
UTC_TIME = re.compile(r'(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?Z')


class Malformed(Exception):
    pass


def read_json(path, what):
    """The parsed JSON of a regular file of at most USAGE_LIMIT bytes; Refused when it cannot be read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        raise Refused(f'{what} could not be opened') from None
    with os.fdopen(fd, 'rb') as stream:
        import stat
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Refused(f'{what} is not a regular file')
        raw = stream.read(USAGE_LIMIT + 1)
    if len(raw) > USAGE_LIMIT:
        raise Malformed(f'{what} is over 5 MB')
    def unique(pairs):
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            raise ValueError('duplicate key')
        return dict(pairs)
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    except (UnicodeError, ValueError, RecursionError):
        raise Malformed(f'{what} is not valid JSON') from None


def utc_time(value):
    """Seconds since the epoch of a strict ISO 8601 UTC time such as 2026-11-01T10:00:00Z (optional fraction)."""
    import datetime
    match = UTC_TIME.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise Malformed('a time is not ISO 8601 UTC (YYYY-MM-DDTHH:MM:SSZ)')
    try:
        moment = datetime.datetime(*(int(part) for part in match.groups()[:6]), tzinfo=datetime.timezone.utc)
    except ValueError:
        raise Malformed('a time is not a valid date') from None
    return moment.timestamp() + (float('0.' + match[7]) if match[7] else 0.0)


UNNAMED = '(unnamed workflow)'


def read_runs(path):
    data = read_json(path, 'the run list')
    if not isinstance(data, list):
        raise Malformed('the run list is not a JSON array')
    if len(data) > MAX_RUNS:
        raise Malformed('the run list has more than 5,000 runs')
    runs, seen = [], set()
    for item in data:
        if not isinstance(item, dict) or not RUN_REQUIRED <= set(item) or not set(item) <= RUN_ALLOWED:
            raise Malformed('a run lacks a required field or has an unknown one')
        identifier = item['databaseId']
        if type(identifier) is not int or identifier < 0 or identifier in seen:
            raise Malformed('a run has an invalid or repeated databaseId')
        seen.add(identifier)
        for key, shortest in (('event', 1), ('workflowName', 0)):  # gh reports some ruleset runs with no name
            if not isinstance(item[key], str) or not shortest <= len(item[key]) <= 200 or not item[key].isprintable():
                raise Malformed(f'a run has an invalid {key}')
        start, end = utc_time(item['startedAt']), utc_time(item['updatedAt'])
        if 'createdAt' in item:
            utc_time(item['createdAt'])
        if end < start:
            raise Malformed('a run ends before it starts')
        runs.append({'id': identifier, 'event': item['event'], 'workflow': item['workflowName'] or UNNAMED,
                     'start': start, 'end': end, 'minutes': -int(-(end - start) // 60)})
    return runs


def read_files(path):
    data = read_json(path, 'the changed-paths map')
    if not isinstance(data, dict) or len(data) > MAX_RUNS:
        raise Malformed('the changed-paths map is not a JSON object of at most 5,000 runs')
    files = {}
    for key, paths in data.items():
        if not re.fullmatch(r'0|[1-9][0-9]{0,19}', key) or not isinstance(paths, list) or len(paths) > 10000 \
                or not all(isinstance(item, str) and 0 < len(item) <= 4096 for item in paths):
            raise Malformed('the changed-paths map needs run ids mapped to lists of paths')
        files[int(key)] = paths
    return files


def by_minutes(totals):
    return sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))


def usage(source, files_source, limit):
    """Print runs, minutes per workflow and event, the document-only share and days left; 0, 2 or 3."""
    runs = read_runs(source)
    files = read_files(files_source) if files_source else None
    total = sum(run['minutes'] for run in runs)
    print(f'runs: {len(runs)}')
    print(f'minutes: {total} (each run from startedAt to updatedAt, rounded up to whole minutes; GitHub bills each '
          'job this way, so a run with parallel jobs costs more)')
    for title, key in (('by workflow:', 'workflow'), ('by event:', 'event')):
        totals = {}
        for run in runs:
            totals[run[key]] = totals.get(run[key], 0) + run['minutes']
        if totals:
            print(title)
            for name, minutes in by_minutes(totals):
                print(f'  {name}: {minutes}')
    if files is not None:
        documents = [run for run in runs if cl.document_only(files.get(run['id']))]
        unknown = sum(1 for run in runs if run['id'] not in files)
        spent = sum(run['minutes'] for run in documents)
        share = round(100 * spent / total) if total else 0
        print(f'document-only: {len(documents)} run{"" if len(documents) == 1 else "s"}, {spent} minutes '
              f'({share}% of minutes), {unknown} run{"" if unknown == 1 else "s"} without changed paths; '
              'documents are paths matching ' + ', '.join(cl.DOCUMENT_PATTERNS))
    if limit is not None:
        left = limit - total
        if not runs:
            print(f'limit: {limit} minutes, {left} left; no runs to measure a rate')
        elif left <= 0:
            print(f'limit: {limit} minutes; limit reached by the runs in this file')
        else:
            days = max((max(run['end'] for run in runs) - min(run['start'] for run in runs)) / 86400, 1.0)
            rate = total / days
            print(f'limit: {limit} minutes, {left} left; the runs span {days:.1f} days at {rate:.1f} minutes a day, '
                  f'about {left / rate:.0f} days left' if rate else f'limit: {limit} minutes, {left} left')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    commands = parser.add_subparsers(dest='action', required=True)
    runner = commands.add_parser('run')
    runner.add_argument('--changed', action='store_true')
    runner.add_argument('--base', default=DEFAULT_BASE)
    runner.add_argument('--dispatch', help='ledger dispatch id: a passing whole run writes its verification receipt')
    commands.add_parser('show')
    merger = commands.add_parser('merge-tree')
    merger.add_argument('--base', required=True, help='the current base commit')
    merger.add_argument('--head', required=True, help='the reviewed head commit')
    counter = commands.add_parser('usage')
    counter.add_argument('--from', dest='source', required=True)
    counter.add_argument('--files-from')
    counter.add_argument('--limit-minutes', type=int)
    args = parser.parse_args(argv)
    try:
        if args.action == 'usage':
            if args.limit_minutes is not None and not 0 < args.limit_minutes <= 10_000_000:
                raise Refused('--limit-minutes must be a positive whole number')
            try:
                return usage(args.source, args.files_from, args.limit_minutes)
            except Malformed as error:
                print(f'checks: malformed input: {error}', file=sys.stderr)
                return 3
        if args.action == 'show':
            return show()
        if args.action == 'merge-tree':
            if not (cl.HEAD.fullmatch(args.base) and cl.HEAD.fullmatch(args.head)):
                raise Refused('--base and --head take full commit ids')
            return merge_tree_run(args.base, args.head)
        if args.base != DEFAULT_BASE and not args.changed:
            raise Refused('--base needs --changed')
        if args.dispatch is not None:
            if args.changed:
                raise Refused('--dispatch needs a run of the whole list, not --changed')
            if not DISPATCH.fullmatch(args.dispatch):
                raise Refused('invalid dispatch id')
        return run(args.changed, args.base, args.dispatch)
    except Refused as error:
        print(f'checks: refused: {error}', file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, UnicodeError) as error:
        print(f'checks: refused: {type(error).__name__}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
