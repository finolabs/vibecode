#!/usr/bin/env python3
"""Compact failure summary, failure clusters, kept batch output and the cached baseline (docs/specs/review-scope.md I4).

`test_summary.py <batch id>`, run in the checkout that ran the batch, reads the batch that `heavy_run.py run --batch`
kept under `<data root>/state/test-batches/<repository code>/<batch id>/` and prints, per new failure, the test id,
the exception class, the first line of the message cut to 160 characters and the top frame inside the repository as
`file:line`; then the failures grouped by cause (same top repository frame and same normalized message) with their
test ids and the modules to rerun; then the baseline failures by id only. Agents read this summary, never the raw
output. Exit 0 when it printed, 2 on a bad or unknown batch id.

`heavy_run.py` imports this module to keep a batch (folder 0700, files 0600; the 14 days or the 20 newest batches per
repository, whichever is fewer) and the cached baseline: the failing test ids of the base commit per module under
`<data root>/state/test-baselines/<repository code>/<commit>.json`, built once in a detached worktree under that
folder that is removed when the baseline is written. Nothing here sends anything anywhere.
"""
import calendar
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I
import data_root

BATCHES = 'state/test-batches'
BASELINES = 'state/test-baselines'
BATCH_ID = re.compile(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}', re.ASCII)
CODE = re.compile(r'[0-9a-f]{8}', re.ASCII)
COMMIT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}', re.ASCII)
MODULE = re.compile(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*', re.ASCII)
KEEP_DAYS = 14
KEEP_COUNT = 20
MESSAGE_LIMIT = 160
READ_LIMIT = 1024 * 1024
RECEIPT_LIMIT = 4 * 1024 * 1024
GIT_SECONDS = 300
RESULTS = ('passed', 'failed', 'timeout', 'stopped', 'not-run')

SEPARATOR = '=' * 70
RULE = '-' * 70
HEADER = re.compile(r'(FAIL|ERROR): (\S+) \(([^()\s]+)\)')
FRAME = re.compile(r'\s+File "(.+)", line ([0-9]+)')
EXCEPTION = re.compile(r'([A-Za-z_][\w.]*)(?:: ?(.*))?')
SUMMARY = re.compile(r'^Ran ([0-9]+) tests? in [^\n]*\n\n(OK|FAILED)(?: \(([a-z =0-9,]+)\))?[ \t]*$', re.M)
PRINTABLE = re.compile(r'[^\x20-\x7e -￿]')
HEX = re.compile(r'0x[0-9a-fA-F]+|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{7,}\b')
PATH = re.compile(r'(?:[A-Za-z]:)?(?:/[^\s\'"`:,;()<>\[\]]+)+')
NUMBER = re.compile(r'\d+(?:\.\d+)?')


# Parsing a module's unittest output.

def clean(text):
    return PRINTABLE.sub('?', text)


def test_id(name, where):
    """The dotted test id from a failure header: `test (module.Class.test)`, or the older `test (module.Class)`."""
    if where.startswith('unittest.loader._FailedTest.') or where == 'unittest.loader._FailedTest':
        return name  # a module that failed to import: its own name
    return where if where.endswith('.' + name) else where + '.' + name


def top_frame(frames, root):
    """`file:line` of the most recent frame inside `root`, else None."""
    base = os.path.realpath(root) if root else None
    for path, line in reversed(frames):
        if base is None or '/site-packages/' in path:
            continue
        full = os.path.realpath(path if os.path.isabs(path) else os.path.join(base, path))
        if full.startswith(base + os.sep):
            return '%s:%s' % (os.path.relpath(full, base), line)
    return None


def exception_of(body):
    """(class, first message line) of the last traceback in a failure body."""
    last = max((index for index, line in enumerate(body) if FRAME.match(line)), default=-1)
    for line in body[last + 1:]:
        if not line.strip() or line.startswith((' ', '\t')):
            continue
        match = EXCEPTION.fullmatch(line.rstrip())
        if match:
            return match.group(1), clean(match.group(2) or '')[:MESSAGE_LIMIT]
        return '-', clean(line.strip())[:MESSAGE_LIMIT]
    return '-', ''


def parse(text, root):
    """Every FAIL and ERROR block of unittest's report, in order: id, exception, message, frame."""
    lines = text.split('\n')
    found = []
    index = 0
    while index < len(lines):
        header = HEADER.match(lines[index]) if index and lines[index - 1] == SEPARATOR else None
        if not header:
            index += 1
            continue
        start = index + 2 if index + 1 < len(lines) and lines[index + 1] == RULE else index + 1
        end = start
        while end < len(lines) and lines[end] not in (SEPARATOR, RULE):
            end += 1
        body = lines[start:end]
        frames = [(m.group(1), m.group(2)) for m in map(FRAME.match, body) if m]
        exception, message = exception_of(body)
        found.append({'id': test_id(header.group(2), header.group(3)), 'exception': exception, 'message': message,
                      'frame': top_frame(frames, root)})
        index = end
    return found


def counts(text):
    """(failures, errors, other failing outcomes) from the module's one unittest summary, else None."""
    pairs = SUMMARY.findall(text)
    if len(pairs) != 1:
        return None
    fields = {}
    for part in pairs[0][2].split(', ') if pairs[0][2] else ():
        key, _, value = part.partition('=')
        fields[key] = int(value)
    return fields.get('failures', 0), fields.get('errors', 0), fields.get('unexpected successes', 0)


def normalize(message):
    """The message with hex ids, paths and numbers replaced, so failures of one cause compare equal."""
    return NUMBER.sub('<n>', PATH.sub('<path>', HEX.sub('<hex>', message)))


def module_report(name, code, result, output, root, known):
    """One module's result: its failures split into new ones and baseline ones (`known`), and whether every failure
    unittest counted was read (`complete`). Only a complete, failed module can consist of baseline failures only."""
    text = output.decode('utf-8', 'replace').replace('\r\n', '\n')
    failures = parse(text, root) if result == 'failed' else []
    for failure in failures:
        failure['module'] = name
    tally = counts(text) if result == 'failed' else None
    complete = result == 'passed' or (tally is not None and tally[2] == 0 and len(failures) == tally[0] + tally[1]
                                      and len(failures) > 0)
    new = [failure for failure in failures if failure['id'] not in known]
    return {'name': name, 'result': result, 'exit': code, 'complete': complete, 'failures': new,
            'failed_ids': sorted({failure['id'] for failure in new}),
            'known_ids': sorted({failure['id'] for failure in failures if failure['id'] in known})}


def only_known(reports):
    """True when every module passed or failed only tests in the baseline."""
    return all(report['result'] == 'passed' or (report['result'] == 'failed' and report['complete']
                                                and not report['failed_ids']) for report in reports)


def clusters(failures):
    """Failures grouped by cause: the same top repository frame and the same normalized message."""
    groups = {}
    for failure in failures:
        key = (failure['frame'] or '-', normalize(failure['message']))
        group = groups.setdefault(key, {'frame': key[0], 'message': key[1], 'tests': [], 'modules': []})
        if failure['id'] not in group['tests']:
            group['tests'].append(failure['id'])
        if failure['module'] not in group['modules']:
            group['modules'].append(failure['module'])
    return list(groups.values())


def plural(count, word):
    return '%d %s%s' % (count, word, '' if count == 1 else 's')


def summary_lines(reports):
    """The compact summary agents read: new failures, modules without details, clusters, baseline ids."""
    failures, seen = [], set()
    for report in reports:
        for failure in report['failures']:
            key = (failure['id'], failure['exception'], failure['frame'], failure['message'])
            if key not in seen:
                seen.add(key)
                failures.append(failure)
    groups = clusters(failures)
    known = sorted({test for report in reports for test in report['known_ids']})
    lines = ['new failures: %d in %s; baseline failures: %d'
             % (len({f['id'] for f in failures}), plural(len(groups), 'cluster'), len(known))]
    for failure in failures:
        lines.append('%s %s %s %s' % (failure['id'], failure['exception'], failure['frame'] or '-',
                                      failure['message']))
    for report in reports:
        if report['result'] in ('timeout', 'stopped') or (report['result'] == 'failed' and not report['failures']
                                                          and not report['complete']):
            lines.append('%s %s: no failure details' % (report['name'], report['result']))
        elif report['result'] == 'failed' and not report['complete']:
            lines.append('%s failed: failure details incomplete' % report['name'])
    for number, group in enumerate(groups, 1):
        lines.append('cluster %d: %s at %s: %s' % (number, plural(len(group['tests']), 'test'), group['frame'],
                                                   group['message']))
        lines.append('  tests: ' + ' '.join(group['tests']))
        lines.append('  rerun: ' + ' '.join(group['modules']))
    if known:
        lines.append('baseline: ' + ' '.join(known))
    return lines


def receipt_module(report, ran, failures, errors):
    """The metadata kept for one module: never a message, a frame or output. `passed_tests` is how many tests passed
    by the module's one coherent unittest summary on stderr, read in full; 0 when it ran none, skipped every one or
    left no readable summary, so a zero exit alone never proves a pass (code review B1 of PR 557)."""
    return {'name': report['name'], 'result': report['result'], 'exit': report['exit'], 'ran': ran,
            'failures': failures, 'errors': errors, 'failed_ids': report['failed_ids'],
            'known_ids': report['known_ids'], 'complete': report['complete'],
            'passed_tests': report.get('passed_tests', 0)}


# The repository and its private state.

def checkout_code(cwd):
    """The 8-hex repository code of the checkout holding `cwd` (its main checkout for a linked worktree), else None."""
    try:
        import project_store
        found, ident = project_store.identity(cwd)
        return project_store.code_of(ident.main) if found == 'found' else None
    except Exception:
        return None


def _check(pattern, value, what):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError('bad ' + what)
    return value


def new_batch_id(now=None):
    return time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now)) + '-' + os.urandom(3).hex()


def _batch_time(name):
    return calendar.timegm(time.strptime(name[:16], '%Y%m%dT%H%M%SZ'))


def _remove_tree(folder, name):
    """Remove one entry of an opened folder, a folder by a walk that never follows a link."""
    info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    if stat.S_ISDIR(info.st_mode):
        shutil.rmtree(name, dir_fd=folder)
    else:
        os.unlink(name, dir_fd=folder)


def _kept_completion(folder, name):
    """(earliest, latest) completion of one kept batch, read as `batch_at` reads it; a receipt that cannot be read
    counts as one with only its id's second."""
    try:
        with data_root.descend(folder, name, private=True) as batch:
            receipt = json.loads(data_root.read_file(batch, 'batch.json', RECEIPT_LIMIT))
        if isinstance(receipt, dict) and receipt.get('id') == name:
            return _completed(receipt, name)
    except (OSError, ValueError, UnicodeError):
        pass
    return _completed({}, name)


def prune(folder, names, now):
    """Keep the batches younger than KEEP_DAYS among the KEEP_COUNT newest; remove the rest. Never more than
    KEEP_COUNT batches stay, with their raw output (the privacy limit).

    Newest is the order `batch_at` uses, the recorded completion time, never the id's random suffix (pull request
    557, code round 2). A kept batch whose order against a removed one cannot be settled (their completion windows
    overlap, as a receipt with only its id's second can) is removed too, so no ambiguous survivor can decide by
    itself; fewer than KEEP_COUNT may then stay (pull request 557, code and security round 3, B1)."""
    batches = [name for name in names if BATCH_ID.fullmatch(name)]
    windows = {name: _kept_completion(folder, name) for name in batches}
    ordered = sorted(batches, key=lambda name: (windows[name][0], windows[name][1], name), reverse=True)
    newest, dropped = ordered[:KEEP_COUNT], ordered[KEEP_COUNT:]
    while dropped:
        latest = max(windows[name][1] for name in dropped)
        ambiguous = [name for name in newest if windows[name][0] <= latest]
        if not ambiguous:
            break
        newest = [name for name in newest if name not in ambiguous]
        dropped = dropped + ambiguous
    keep = {name for name in newest if now - _batch_time(name) < KEEP_DAYS * 86400}
    for name in sorted(batches):
        if name not in keep:
            _remove_tree(folder, name)


def store_batch(code, batch, receipt, outputs, now=None):
    """Keep one batch: `batch.json` (the receipt) and `<index>.out` per module output, then prune that repository."""
    _check(CODE, code, 'repository code')
    _check(BATCH_ID, batch, 'batch id')
    now = time.time() if now is None else now
    with data_root.data_folder(BATCHES, create=True, private=True):
        pass
    with data_root.data_folder('%s/%s/%s' % (BATCHES, code, batch), create=True, private=True) as folder:
        for index, data in outputs.items():
            data_root.atomic_write(folder, '%d.out' % int(index), bytes(data))
        data_root.atomic_write(folder, 'batch.json', json.dumps(receipt, sort_keys=True).encode())
    with data_root.data_folder('%s/%s' % (BATCHES, code), private=True) as folder:
        prune(folder, os.listdir(folder), now)


def load_batch(code, batch):
    """(receipt, {index: output}) of a kept batch; ValueError or OSError when it is not there."""
    _check(CODE, code, 'repository code')
    _check(BATCH_ID, batch, 'batch id')
    with data_root.data_folder('%s/%s/%s' % (BATCHES, code, batch), private=True) as folder:
        receipt = json.loads(data_root.read_file(folder, 'batch.json', RECEIPT_LIMIT))
        if not isinstance(receipt, dict) or not isinstance(receipt.get('modules'), list):
            raise ValueError('bad receipt')
        outputs = {}
        for index in range(len(receipt['modules'])):
            try:
                outputs[index] = data_root.read_file(folder, '%d.out' % index, READ_LIMIT)
            except FileNotFoundError:
                pass
        return receipt, outputs


def _completed(receipt, name):
    """(earliest, latest) nanosecond a batch can have completed: its recorded `time_ns`, else the whole second its id
    names (a receipt kept before `time_ns` was recorded)."""
    value = receipt.get('time_ns')
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value, value
    start = _batch_time(name) * 10 ** 9
    return start, start + 10 ** 9 - 1


def batch_at(code, head):
    """The receipt of the newest kept batch of this repository whose head is `head`, else None (the merge check's
    test evidence, docs/specs/review-scope.md I4.4). A batch that cannot be read is skipped. The newest is the latest
    recorded completion time, never the id's order (whose random suffix breaks ties within one second); when it cannot
    be told apart from another batch at the head (equal times, or a receipt with only its id's second that overlaps),
    the answer is None, so no receipt decides. Every kept batch is read, never a slice of the id order (pull request
    557, code and security round 3, B1); at most 2 * KEEP_COUNT of the newest ids, as a bound."""
    _check(CODE, code, 'repository code')
    _check(COMMIT, head, 'head')
    try:
        with data_root.data_folder('%s/%s' % (BATCHES, code), private=True) as folder:
            names = sorted((name for name in os.listdir(folder) if BATCH_ID.fullmatch(name)), reverse=True)
    except (FileNotFoundError, NotADirectoryError):
        return None
    found = []
    for name in names[:2 * KEEP_COUNT]:
        try:
            with data_root.data_folder('%s/%s/%s' % (BATCHES, code, name), private=True) as folder:
                receipt = json.loads(data_root.read_file(folder, 'batch.json', RECEIPT_LIMIT))
        except (OSError, ValueError, UnicodeError):
            continue
        if isinstance(receipt, dict) and receipt.get('head') == head and receipt.get('id') == name:
            found.append((_completed(receipt, name), receipt))
    if not found:
        return None
    best = max(found, key=lambda item: item[0][0])
    if any(other is not best and other[0][1] >= best[0][0] for other in found):
        return None
    return best[1]


def load_baseline(code, commit):
    """{module: [failing test ids]} cached for the commit; {} when none is cached or it cannot be read."""
    try:
        _check(CODE, code, 'repository code')
        _check(COMMIT, commit, 'commit')
        data = json.loads(data_root.read_data('%s/%s/%s.json' % (BASELINES, code, commit), RECEIPT_LIMIT))
        modules = data['modules']
        if data['commit'] != commit or not isinstance(modules, dict):
            return {}
        return {name: sorted(ids) for name, ids in modules.items() if MODULE.fullmatch(name)
                and isinstance(ids, list) and all(isinstance(item, str) and MODULE.fullmatch(item) for item in ids)}
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        return {}


def save_baseline(code, commit, modules, now=None):
    """Add the modules' failing test ids to the commit's cached baseline (metadata only), then prune the cache."""
    _check(CODE, code, 'repository code')
    _check(COMMIT, commit, 'commit')
    merged = load_baseline(code, commit)
    merged.update({name: sorted(set(ids)) for name, ids in modules.items()})
    now = time.time() if now is None else now
    with data_root.data_folder(BASELINES, create=True, private=True):
        pass
    with data_root.data_folder('%s/%s' % (BASELINES, code), create=True, private=True) as folder:
        data_root.atomic_write(folder, commit + '.json',
                               json.dumps({'commit': commit, 'modules': merged, 'time': int(now)}).encode())
        cached = []
        for name in os.listdir(folder):
            if name.endswith('.json') and COMMIT.fullmatch(name[:-5]):
                info = os.stat(name, dir_fd=folder, follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    cached.append((info.st_mtime, name))
        cached.sort()
        newest = {name for _, name in cached[-KEEP_COUNT:]}
        for mtime, name in cached:
            if name not in newest or now - mtime >= KEEP_DAYS * 86400:
                os.unlink(name, dir_fd=folder)


def _git(checkout, *args):
    import record
    return subprocess.run(['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'core.untrackedCache=false', '-C', str(checkout), *args],
                          capture_output=True, text=True, timeout=GIT_SECONDS, check=True,
                          env=record.child_environment()).stdout.strip()


def merge_base(checkout, ref):
    """The merge base of `ref` and HEAD in the checkout; ValueError when there is none."""
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}', ref) or '..' in ref or ref.endswith(('/', '.lock')):
        raise ValueError('bad ref')
    try:
        commit = _git(checkout, 'merge-base', '--end-of-options', ref, 'HEAD')
    except (OSError, subprocess.SubprocessError):
        raise ValueError('no merge base') from None
    return _check(COMMIT, commit, 'commit')


def add_baseline_worktree(checkout, code, commit):
    """A detached worktree of the commit under `<data root>/state/test-baselines/<code>/`, never in the repository."""
    _check(CODE, code, 'repository code')
    _check(COMMIT, commit, 'commit')
    with data_root.data_folder(BASELINES, create=True, private=True):
        pass
    with data_root.data_folder('%s/%s' % (BASELINES, code), create=True, private=True):
        pass
    path = data_root.data_root()[0] / BASELINES / code / ('work-' + os.urandom(6).hex())
    _git(checkout, 'worktree', 'add', '--quiet', '--detach', str(path), commit)
    return path


def remove_baseline_worktree(checkout, path):
    """Remove the baseline worktree and its Git record; nothing of it stays."""
    try:
        _git(checkout, 'worktree', 'remove', '--force', str(path))
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        with data_root.data_folder('%s/%s' % (BASELINES, path.parent.name), private=True) as folder:
            if path.name.startswith('work-') and os.path.lexists(path):
                _remove_tree(folder, path.name)
    except (OSError, ValueError):
        pass
    try:
        _git(checkout, 'worktree', 'prune')
    except (OSError, subprocess.SubprocessError):
        pass


# The command.

def summarize(code, batch, root):
    receipt, outputs = load_batch(code, batch)
    reports = []
    for index, module in enumerate(receipt['modules']):
        if not isinstance(module, dict) or module.get('result') not in RESULTS:
            raise ValueError('bad receipt')
        known = set(module.get('known_ids') or ())
        reports.append(module_report(module['name'], module.get('exit'), module['result'],
                                     outputs.get(index, b''), root, known))
    return reports


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv in (['-h'], ['--help']):
        print('usage: test_summary.py <batch id>')
        return 0
    if len(argv) != 1 or not BATCH_ID.fullmatch(argv[0]):
        print('usage: test_summary.py <batch id>', file=sys.stderr)
        return 2
    code = checkout_code(os.getcwd())
    if code is None:
        print('test_summary: run it in the checkout that ran the batch', file=sys.stderr)
        return 2
    try:
        root = _git('.', 'rev-parse', '--show-toplevel')
    except (OSError, subprocess.SubprocessError):
        root = os.getcwd()
    try:
        reports = summarize(code, argv[0], root)
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        print('test_summary: no kept batch %s for this repository' % argv[0], file=sys.stderr)
        return 2
    print('batch %s' % argv[0])
    for line in summary_lines(reports):
        print(line)
    return 0


if __name__ == '__main__':
    sys.exit(main())
