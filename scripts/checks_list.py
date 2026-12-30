#!/usr/bin/env python3
"""Read a repository's check list, its local-receipt mode and the local checks receipts.

The list lives in the main checkout's project data folder (`PROJECT_FOLDERS`), in `checks.json`, and counts only while its exact bytes match
the digest approved in the private state folder; nothing else is read, and the host config is never consulted.
Shared, read-mostly: `checks_setup.py` writes the file and its approval, `checks.py` writes a receipt,
`merge_check.py` reads both. A check is a short name and a JSON argument array, never a shell string, and may carry
`"heavy": false` to mark it light (no key means heavy); light is a mark only, and every check takes the machine-wide
heavy-job lock. A saved `"merge_tree": true`, from the removed merge-tree budget check, stays valid and is ignored. An
invalid file counts as unset and is never repaired here. It runs one fixed Git query, for a repository's root commits,
and no other command, and makes no network call.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import project_store as store

NAME =re.compile(r'[a-z0-9][a-z0-9-]{0,31}')
CODE = re.compile(r'[0-9a-f]{8}')
HEAD = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
DIGEST = re.compile(r'[0-9a-f]{64}')
RECEIPT_MODE = 'local-receipt'  # reserved: never a check name
MAX_CHECKS = 20
MAX_ARGV = 1024
SHELLS = {'sh', 'bash', 'zsh', 'dash', 'ksh', 'mksh', 'fish', 'csh', 'tcsh', 'ash', 'cmd', 'powershell', 'pwsh'}
LAUNCHERS = {'env', 'xargs', 'nohup', 'nice', 'timeout', 'time', 'sudo', 'doas', 'exec', 'eval', 'command',
             'busybox', 'script', 'watch'}
INTERPRETER = re.compile(r'python[0-9.]*|node|nodejs|deno|bun|perl[0-9.]*|ruby[0-9.]*|php[0-9.]*')
INLINE = re.compile(r'-[cerEp].*|--(?:eval|print)(?:=.*)?|-[bBdEiIOPqsSuvx]+c.*|eval')
SHELL_FLAG = re.compile(r'-c.*|--call(?:=.*)?|--shell-mode')
RECEIPTS = 'state/checks-receipts'
MAX_RECEIPTS = 20
RECEIPT_KEYS = {'kind', 'code', 'head', 'digest', 'created'}
BASELINE_KEYS = {'base', 'failed_before'}
RECEIPT_LIMIT = 4096
PROJECT_FOLDERS = store.PROJECT_FOLDERS
PROJECT_FILE = 'checks.json'
PROJECT_LIMIT = 65536
PROJECT_KEYS = {'version', 'checks', 'local_receipt'}
CHECK_KEYS = {'name', 'argv'}
LIGHT_KEYS = CHECK_KEYS | {'heavy'}  # only ever `"heavy": false`; no key means heavy
MERGE_TREE = 'merge_tree'  # ignored: only ever `"merge_tree": true`, in a file saved before the check was removed
MODULE_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,99}(?:\.[A-Za-z_][A-Za-z0-9_]{0,99}){0,9}')
APPROVED = 'state/checks-approved'
APPROVED_KEYS = {'sha256', 'approved'}  # plus 'identity', the full digest of the main checkout, since 0.3.1
MARK = '.folder'  # beside the record, which older releases refuse with an unknown key
CHANGED = 'changed since it was approved'
MOVED = 'approved for another folder: the repository folder moved'
UNAPPROVED = (CHANGED, MOVED)
AGAIN = ("save it again with the setup skill's `checks_setup.py auto`, and ask the user one question only when that "
         "refuses")


# The stored argument form

def program_name(path):
    """Lowercase base name without a Windows suffix, splitting on both kinds of slash."""
    name = re.split(r'[\\/]', path)[-1].lower()
    return re.sub(r'\.(?:exe|cmd|bat|com|ps1)$', '', name)


def refused_program(argv):
    """True when the argument array hands control to a shell, a launcher or inline code (deny on doubt)."""
    name = program_name(argv[0])
    if name in SHELLS or name in LAUNCHERS:
        return True
    rest = argv[1:]
    if name == 'yarn' and 'exec' in rest:
        return True
    runs_package = name == 'npx' or (name in ('npm', 'pnpm') and any(arg in ('exec', 'x', 'dlx') for arg in rest))
    if runs_package and any(SHELL_FLAG.fullmatch(arg) for arg in rest):
        return True
    return bool(INTERPRETER.fullmatch(name)) and any(INLINE.fullmatch(arg) for arg in argv[1:])


def check_argv(argv):
    """Refuse anything that is not a bounded argument list, or that hands a string to a shell, a launcher or inline code."""
    if not isinstance(argv, list) or not argv or len(argv) > 64:
        raise ValueError('argument array')
    for item in argv:
        if not isinstance(item, str) or re.search(r'[\x00-\x1f\x7f]', item):
            raise ValueError('argument')
    if not argv[0]:
        raise ValueError('program')
    encoded = json.dumps(argv, separators=(',', ':'), ensure_ascii=True)
    if len(encoded.encode()) > MAX_ARGV:
        raise ValueError('argument array too long')
    if refused_program(argv):
        raise ValueError('shell, launcher or inline code')
    return encoded


def check_name(name):
    if not isinstance(name, str) or not NAME.fullmatch(name) or name == RECEIPT_MODE:
        raise ValueError('check name')
    return name


def check_list(checks):
    if not isinstance(checks, list) or not 1 <= len(checks) <= MAX_CHECKS:
        raise ValueError('checks')
    names = set()
    for item in checks:
        if not isinstance(item, list) or len(item) != 2 or not isinstance(item[0], str):
            raise ValueError('check')
        if check_name(item[0]) in names:
            raise ValueError('check name')
        check_argv(item[1])
        names.add(item[0])


def plain_unittest(argv):
    """True only for `<python> -m unittest <module> [<module>...]`: named test modules and nothing else (no option,
    no `discover`, no file path). This is the form setup marks light by default; every other form stays heavy."""
    if not isinstance(argv, list) or len(argv) < 4 or not all(isinstance(item, str) for item in argv):
        return False
    name = program_name(argv[0])
    return (name.startswith('python') and bool(INTERPRETER.fullmatch(name)) and argv[1:3] == ['-m', 'unittest']
            and all(MODULE_NAME.fullmatch(item) and item != 'discover' for item in argv[3:]))


def check_light(light, checks):
    """The light names as a frozenset; each must name a check of the list."""
    if not isinstance(light, (set, frozenset, list, tuple)) or not all(isinstance(name, str) for name in light):
        raise ValueError('light')
    light = frozenset(light)
    if not light <= {name for name, _ in checks}:
        raise ValueError('light')
    return light


def list_digest(checks):
    """SHA-256 of the ordered list in its canonical JSON form; any change of name, order or argument changes it."""
    canonical = [[name, json.loads(check_argv(list(argv)))] for name, argv in checks]
    return hashlib.sha256(json.dumps(canonical, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


# Document-only changes: the paths-ignore rule of the cheaper workflow, shared by its writer and `checks.py usage`

DOCUMENT_PATTERNS = ('**/*.md', 'docs/**', 'LICENSE')


def document_path(path):
    """True when one changed path matches a DOCUMENT_PATTERNS entry as GitHub filters read it (case-sensitive)."""
    return isinstance(path, str) and (path.endswith('.md') or path.startswith('docs/') or path == 'LICENSE')


def document_only(paths):
    """True when there is at least one changed path and every one is a document; no paths is never document-only."""
    return bool(paths) and all(document_path(path) for path in paths)


# The project file: checks.json in the main checkout's project data folder, bound to an approved digest in user scope

def layout(root):
    """(main checkout root, git common folder) of a repository root, resolved and validated the way
    `project_progress.repository_code` resolves identity (`project_store.layout`), without running git."""
    return store.layout(root)


def code_of(main):
    return store.code_of(main)


def project_folder(main, create=False):
    """The project data folder under <main> (`project_store.project_folder`): no-follow descent, owner-checked, 0700."""
    return store.project_folder(main, create=create)


def read_project_file(folder, filename=PROJECT_FILE):
    """The project file's bytes; FileNotFoundError when absent, ValueError when linked, unsafe or too large."""
    return store.read_project_file(folder, filename, PROJECT_LIMIT)


def read_project_bytes(main, filename=PROJECT_FILE):
    with project_folder(main) as folder:
        return read_project_file(folder, filename)


def _object(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError('duplicate key')
    return dict(pairs)


def _constant(value):
    raise ValueError('constant')


def parse_project_full(raw):
    """(checks as [[name, argv], ...], local receipt, light names) of the closed schema; anything else raises.

    A check is `{"name", "argv"}` (heavy) or `{"name", "argv", "heavy": false}` (light), either with an ignored
    `"merge_tree": true`; `"heavy": true`, `"merge_tree": false` or any other value is refused, so each list has one
    canonical form."""
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=_object, parse_constant=_constant)
    if (not isinstance(data, dict) or set(data) != PROJECT_KEYS or type(data['version']) is not int
            or data['version'] != 1 or type(data['local_receipt']) is not bool or not isinstance(data['checks'], list)):
        raise ValueError('project file')
    checks, light = [], set()
    for item in data['checks']:
        if not isinstance(item, dict) or set(item) - {MERGE_TREE} not in (CHECK_KEYS, LIGHT_KEYS):
            raise ValueError('check')
        if MERGE_TREE in item and item[MERGE_TREE] is not True:
            raise ValueError('check')
        if 'heavy' in item:
            if item['heavy'] is not False:
                raise ValueError('check')
            light.add(item['name'])
        checks.append([item['name'], item['argv']])
    check_list(checks)
    return checks, data['local_receipt'], frozenset(light)


def parse_project(raw):
    """(checks as [[name, argv], ...], local receipt) of the closed schema; anything else raises."""
    checks, receipt, _ = parse_project_full(raw)
    return checks, receipt


def render_project(checks, receipt, light=frozenset()):
    """The exact bytes a writer stores for this list, mode and light names, in stored order."""
    check_list(checks)
    if type(receipt) is not bool:
        raise ValueError('mode')
    light = check_light(light, checks)
    items = []
    for name, argv in checks:
        item = {'name': name, 'argv': list(argv)}
        if name in light:
            item['heavy'] = False
        items.append(item)
    data = {'version': 1, 'checks': items, 'local_receipt': receipt}
    return (json.dumps(data, indent=2, ensure_ascii=True) + '\n').encode()


def read_record(folder, code):
    record = json.loads(dr.read_file(folder, code + '.json', RECEIPT_LIMIT), object_pairs_hook=_object)
    if (not isinstance(record, dict) or set(record) - {'identity'} != APPROVED_KEYS
            or not isinstance(record['sha256'], str) or not DIGEST.fullmatch(record['sha256'])
            or type(record['approved']) is not int or record['approved'] < 0
            or 'identity' in record and not (isinstance(record['identity'], str) and DIGEST.fullmatch(record['identity']))):
        raise ValueError('invalid approval')
    return record


def read_approved(code, identity=None, *, approvals=APPROVED):
    """The approved SHA-256 of this repository's project file; FileNotFoundError when none, ValueError when invalid.

    A record bound to a main checkout (its full `identity` digest) counts only for that checkout, so another
    repository whose eight-character code collides never inherits it; a record written before 0.3.1 has no binding
    and still counts, as the project settings approvals do, until setup writes it again."""
    if not isinstance(code, str) or not CODE.fullmatch(code):
        raise ValueError('invalid code')
    with dr.data_folder(approvals, private=True) as folder:
        record = read_record(folder, code)
    if ('identity' in record or approvals != APPROVED) and record.get('identity') != identity:
        raise ValueError('approval of another checkout')
    return record['sha256']


def folder_mark(main):
    """The digest that names this repository wherever its folder is, as bytes, or None when it cannot be read.

    The inode number of the common Git folder survives a rename and differs in a copy or a clone; the root commits tell
    a repository from a later one that got the same number. No device number: it can change at a restart."""
    _, common = layout(main)
    try:
        inode = os.stat(common, follow_symlinks=False).st_ino
    except OSError:
        return None
    status, roots = store.git_query(main, '--no-replace-objects', '-c', 'protocol.allow=never', f'--git-dir={common}',
                                    'rev-list', '--max-parents=0', 'HEAD')
    if status or not roots.split():
        return None
    return hashlib.sha256(json.dumps([inode, sorted(roots.split())]).encode()).hexdigest().encode()


def _marks(folder):
    """Every mark filename by repository code, with None for an unreadable mark."""
    marks = {}
    for name in os.listdir(folder):
        code = name.removesuffix(MARK)
        if code != name and CODE.fullmatch(code):
            try:
                marks[code] = dr.read_file(folder, name, RECEIPT_LIMIT)
            except (OSError, ValueError):
                marks[code] = None
    return marks


def last_approval(code, main):
    """(the last approved SHA-256 of this repository's list or None, whether its folder moved since).

    The record of this path decides, else the one whose mark names this same repository. ValueError when there was an
    approval, or may have been, and it cannot be used: only the user's yes replaces it."""
    try:
        return read_approved(code, store.identity_digest(main)), False
    except FileNotFoundError:
        pass
    digests = set()
    try:
        with dr.data_folder(APPROVED, private=True) as folder:
            marks = _marks(folder)
            if code in marks:
                raise ValueError('approval record missing')
            if not marks:
                return None, False
            mark = folder_mark(main)
            if mark is None:
                raise ValueError('repository cannot be told')
            for other in (other for other, kept in marks.items() if kept == mark):
                try:
                    digests.add(read_record(folder, other)['sha256'])
                except FileNotFoundError:
                    raise ValueError('approval record missing') from None
    except FileNotFoundError:
        return None, False
    if len(digests) > 1:
        raise ValueError('approvals differ')
    return (digests.pop(), True) if digests else (None, False)


def automatic():
    """Whether the user turned automatic check lists on (`checks.automatic`); every doubt is off."""
    try:
        import settings
        return settings.automatic_checks()
    except (ImportError, OSError, ValueError):
        return False


def write_approved(code, sha256, identity, *, approvals=APPROVED, main=None):
    """Record the approved digest. With `main`, the main checkout root, also keep the mark that lets the approval follow
    the folder when it moves, and remove what this same repository left under earlier paths; without one, or when it
    cannot be read, an earlier mark is removed."""
    if not isinstance(code, str) or not CODE.fullmatch(code) or not isinstance(sha256, str) \
            or not DIGEST.fullmatch(sha256) or not isinstance(identity, str) or not DIGEST.fullmatch(identity) \
            or identity[:8] != code:
        raise ValueError('invalid approval')
    record = {'sha256': sha256, 'approved': int(time.time()), 'identity': identity}
    mark = None if main is None else folder_mark(main)
    with dr.data_folder(approvals, create=True, private=True) as folder:
        dr.atomic_write(folder, code + '.json', json.dumps(record, sort_keys=True).encode())
        if mark is not None:
            dr.atomic_write(folder, code + MARK, mark)
            _drop_moved(folder, mark, code)
        else:
            _drop(folder, code + MARK)


def _drop(folder, name):
    try:
        os.unlink(name, dir_fd=folder)
    except FileNotFoundError:
        pass


def _drop_moved(folder, mark, code):
    """Remove the records and marks this same repository left under other paths."""
    for other, kept in _marks(folder).items():
        if kept == mark and other != code:
            _drop(folder, other + '.json')
            _drop(folder, other + MARK)


def remove_approved(code, *, approvals=APPROVED, main=None):
    """Remove this repository's approved digest and its mark, if any, and with `main` also those it left under earlier
    paths; a missing record or folder is fine."""
    if not isinstance(code, str) or not CODE.fullmatch(code):
        raise ValueError('invalid code')
    try:
        with dr.data_folder(approvals, private=True) as folder:
            mark = None if main is None else folder_mark(main)
            _drop(folder, code + '.json')
            _drop(folder, code + MARK)
            if mark is not None:
                _drop_moved(folder, mark, code)
            os.fsync(folder)
    except FileNotFoundError:
        return


def read_project(code, root):
    """(checks, receipt, reason); see `read_project_full`."""
    checks, receipt, _, reason = read_project_full(code, root)
    return checks, receipt, reason


def read_project_full(code, root):
    """(checks, receipt, light names, reason): no file reads as 'no entry'.

    A file whose bytes do not match the approved digest, or with none, reads as unset (CHANGED or MOVED): this is what stops
    a committed or branch-supplied file from choosing commands. Never repaired here.
    """
    raw, reason = approved_bytes(code, root)
    if reason:
        return [], False, frozenset(), reason
    try:
        checks, receipt, light = parse_project_full(raw)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return [], False, frozenset(), 'invalid'
    return checks, receipt, light, None


def approved_bytes(code, root, *, filename=PROJECT_FILE, approvals=APPROVED):
    """(the project file's bytes, None) when they match the approved digest, else (None, reason). A check list is matched
    with its last approval (`last_approval`); one from before the folder moved counts only with automatic check lists
    on, and off the reason is MOVED."""
    main, _ = layout(root)
    if code_of(main) != code:
        return None, 'invalid code'
    try:
        raw = read_project_bytes(main, filename)
    except FileNotFoundError:
        return None, 'no entry'
    except (OSError, ValueError):
        return None, 'unreadable'
    try:
        approved, moved = (last_approval(code, main) if approvals == APPROVED else
                           (read_approved(code, store.identity_digest(main), approvals=approvals), False))
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return None, CHANGED
    if approved != hashlib.sha256(raw).hexdigest():
        return None, CHANGED
    return (None, MOVED) if moved and not automatic() else (raw, None)


def checks_for(repository_code, root):
    """Ordered (name, argv) pairs and None, or an empty list and a reason: no entry, invalid, unreadable or CHANGED.

    `root` is the repository root of the caller's checkout. An invalid file counts as unset and is never repaired.
    """
    if not isinstance(repository_code, str) or not CODE.fullmatch(repository_code):
        return [], 'invalid code'
    checks, _, reason = read_project(repository_code, root)
    return ([], reason) if reason else ([(name, argv) for name, argv in checks], None)


def light_for(repository_code, root):
    """(ordered (name, argv) pairs, light names, None) from one read, or ([], frozenset(), reason) as `checks_for`."""
    if not isinstance(repository_code, str) or not CODE.fullmatch(repository_code):
        return [], frozenset(), 'invalid code'
    checks, _, light, reason = read_project_full(repository_code, root)
    if reason:
        return [], frozenset(), reason
    return [(name, argv) for name, argv in checks], light, None


def receipt_mode(repository_code, root):
    """True only when a valid, approved file turns the local-receipt mode on for this repository; every doubt is
    off."""
    if not isinstance(repository_code, str) or not CODE.fullmatch(repository_code):
        return False
    _, receipt, reason = read_project(repository_code, root)
    return reason is None and receipt is True


# The local receipt

def validate_receipt(record):
    if (not isinstance(record, dict) or set(record) not in (RECEIPT_KEYS, RECEIPT_KEYS | BASELINE_KEYS)
            or record['kind'] != 'checks'
            or not isinstance(record['code'], str) or not CODE.fullmatch(record['code'])
            or not isinstance(record['head'], str) or not HEAD.fullmatch(record['head'])
            or not isinstance(record['digest'], str) or not DIGEST.fullmatch(record['digest'])
            or type(record['created']) is not int or record['created'] < 0):
        raise ValueError('invalid checks receipt')
    if 'base' in record:
        base, names = record['base'], record['failed_before']
        if (not isinstance(base, str) or not HEAD.fullmatch(base) or base == record['head']
                or not isinstance(names, list) or not 1 <= len(names) <= MAX_CHECKS
                or not all(isinstance(name, str) and NAME.fullmatch(name) for name in names)
                or len(set(names)) != len(names)):
            raise ValueError('invalid checks baseline receipt')
    return record


def write_receipt(code, head, digest, *, base=None, failed_before=None):
    record = {'kind': 'checks', 'code': code, 'head': head, 'digest': digest, 'created': int(time.time())}
    if base is not None or failed_before is not None:
        record.update(base=base, failed_before=failed_before)
    validate_receipt(record)
    with dr.data_folder(RECEIPTS, create=True, private=True) as parent:
        with dr.descend(parent, code, create=True, private=True) as folder:
            name = head + '.json'
            dr.atomic_write(folder, name, json.dumps(record, sort_keys=True).encode())
            legacy = legacy_receipt(parent, code)
            if legacy is not None and legacy['code'] == code:
                old_name = legacy['head'] + '.json'
                try:
                    os.stat(old_name, dir_fd=folder, follow_symlinks=False)
                except FileNotFoundError:
                    os.rename(code + '.json', old_name, src_dir_fd=parent, dst_dir_fd=folder)
                else:
                    os.unlink(code + '.json', dir_fd=parent)
                os.fsync(parent)
            older = []
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.name != name and entry.name.endswith('.json') and HEAD.fullmatch(entry.name[:-5]):
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISREG(info.st_mode):
                            older.append((info.st_mtime_ns, entry.name))
            for _, oldest in sorted(older)[:max(0, len(older) + 1 - MAX_RECEIPTS)]:
                os.unlink(oldest, dir_fd=folder)
            os.fsync(folder)
    return record


def legacy_receipt(parent, code):
    """A valid old-layout receipt, if any, for the writer to migrate or invalidate."""
    try:
        return validate_receipt(json.loads(dr.read_file(parent, code + '.json', RECEIPT_LIMIT)))
    except (FileNotFoundError, ValueError, RecursionError):
        return None


def remove_receipt(code, head):
    """Invalidate the receipt for this head, including a matching legacy file."""
    if not isinstance(code, str) or not CODE.fullmatch(code):
        raise ValueError('invalid code')
    if not isinstance(head, str) or not HEAD.fullmatch(head):
        raise ValueError('invalid head')
    try:
        with dr.data_folder(RECEIPTS, private=True) as parent:
            legacy = legacy_receipt(parent, code)
            if legacy is not None and legacy['code'] == code and legacy['head'] == head:
                os.unlink(code + '.json', dir_fd=parent)
                os.fsync(parent)
            with dr.descend(parent, code, private=True) as folder:
                os.unlink(head + '.json', dir_fd=folder)
                os.fsync(folder)
    except FileNotFoundError:
        return


def read_receipt(code, head):
    if not isinstance(code, str) or not CODE.fullmatch(code):
        raise ValueError('invalid code')
    if not isinstance(head, str) or not HEAD.fullmatch(head):
        raise ValueError('invalid head')
    with dr.data_folder(RECEIPTS, private=True) as parent:
        try:
            with dr.descend(parent, code, private=True) as folder:
                record = json.loads(dr.read_file(folder, head + '.json', RECEIPT_LIMIT))
        except FileNotFoundError:
            record = json.loads(dr.read_file(parent, code + '.json', RECEIPT_LIMIT))
    return validate_receipt(record)


def baseline_detail(names):
    count = len(names)
    noun = 'check' if count == 1 else 'checks'
    return f'{count} {noun} failed before (' + ', '.join(names) + ')'


def receipt_status(code, head, root, *, base=None):
    """None when the mode is off for this repository; else (matched, reason) for the pull request head."""
    if not receipt_mode(code, root=root):
        return None
    if not isinstance(head, str) or not HEAD.fullmatch(head):
        return False, 'pull request head unknown'
    checks, reason = checks_for(code, root=root)
    if reason:
        return False, 'no check list'
    try:
        record = read_receipt(code, head)
    except FileNotFoundError:
        return False, 'no local receipt'
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        return False, 'local receipt unreadable or invalid'
    if record['code'] != code:
        return False, 'local receipt is for another repository'
    if record['head'] != head:
        return False, 'local receipt is for another head'
    if record['digest'] != list_digest(checks):
        return False, 'local receipt is for another check list'
    if 'base' in record:
        if record['base'] != base:
            return False, 'local receipt has baseline failures and needs the current base commit'
        names = record['failed_before']
        if not set(names) <= {name for name, _ in checks}:
            return False, 'local receipt names unknown baseline checks'
        return True, baseline_detail(names)
    return True, 'matches'
