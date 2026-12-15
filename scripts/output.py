#!/usr/bin/env python3
"""Find saved tool output or filter a command's standard output."""

import argparse
from contextlib import ExitStack, closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root
from git_metadata import opened
from project_store import identity, identity_digest
from run_env import worker_mode
from secret_patterns import MAX_BYTES, findings

OUTPUT_LIMIT = 4096
STORE_LIMIT = 256 * 1024 * 1024
SESSION = re.compile(r'[0-9a-f]{16}-[0-9a-f]{16}')
RECORD = re.compile(r'([1-9][0-9]*)-([a-z][a-z0-9]*(?:[-_][a-z0-9]+)*)\.txt')
RUN = re.compile(r'fnl-run-[0-9a-f]{16}')


@contextmanager
def open_store():
    with ExitStack() as stack:
        sandboxed = 'FNL_SHARED_SANDBOX_RUN' in os.environ
        temporary = Path(os.environ.get('TMPDIR', '')) if sandboxed or worker_mode() else Path()
        if sandboxed or temporary.name.startswith('fnl-run-'):
            if not temporary.is_absolute() or '..' in temporary.parts or not RUN.fullmatch(temporary.name):
                raise ValueError('invalid run folder')
            run = stack.enter_context(opened(temporary, directory=True))
            if stat.S_IMODE(os.fstat(run).st_mode) != 0o700:
                raise ValueError('unsafe run folder')
            folder = data_root.descend(run, 'output', private=True)
        else:
            folder = data_root.data_folder('state/output', private=True)
        try:
            store = stack.enter_context(folder)
        except FileNotFoundError:
            store = None
        yield store


def sessions(store, args):
    _, repo = identity(Path.cwd())
    project = identity_digest(repo.main)[:16] if repo else '0' * 16
    if args.session is not None:
        digest = hashlib.sha256(args.session.encode()).hexdigest()[:16]
        name = f'{project}-{digest}'
        return f'Session: {digest}', [name] if store is not None else []

    choices = []
    for name in os.listdir(store) if store is not None else ():
        if SESSION.fullmatch(name) and name.startswith(project + '-'):
            try:
                with data_root.descend(store, name, private=True) as folder:
                    choices.append((os.fstat(folder).st_mtime_ns, name))
            except FileNotFoundError:
                continue
    if args.project:
        return f'Project: {project}', sorted(name for _, name in choices)
    if choices:
        name = max(choices)[1]
        return f'Session: {name.split("-")[1]}', [name]
    return 'No stored session for this project.', []


@contextmanager
def open_record(folder, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        check_record(info)
        yield stream, info


def check_record(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > MAX_BYTES):
        raise ValueError('unsafe output file')


def remove_record(folder, name, info):
    current = os.stat(name, dir_fd=folder, follow_symlinks=False)
    check_record(current)
    if (current.st_dev, current.st_ino, current.st_ctime_ns) != (info.st_dev, info.st_ino, info.st_ctime_ns):
        raise ValueError('output file changed')
    os.unlink(name, dir_fd=folder)


def records(store, names):
    total = 0
    for session in names:
        with ExitStack() as stack:
            try:
                folder = stack.enter_context(data_root.descend(store, session, private=True))
            except FileNotFoundError:
                continue
            for name in sorted(os.listdir(folder), key=lambda name: (len(name.split('-', 1)[0]), name)):
                match = RECORD.fullmatch(name)
                if match:
                    with ExitStack() as entry:
                        try:
                            stream, info = entry.enter_context(open_record(folder, name))
                        except FileNotFoundError:
                            continue
                        total += info.st_size
                        if total > STORE_LIMIT:
                            raise ValueError('output store too large')
                        yield folder, session, name, match, stream, info


def purge(store):
    if store is None:
        return
    for session in os.listdir(store):
        if not SESSION.fullmatch(session):
            continue
        for folder, _, name, _, _, info in records(store, [session]):
            try:
                remove_record(folder, name, info)
            except FileNotFoundError:
                continue
        # A foreign entry keeps its containing folder in place.
        with data_root.descend(store, session, private=True) as folder:
            if not os.listdir(folder):
                os.rmdir(session, dir_fd=store)


def list_rows(store, names):
    now = time.time()
    for _, session, _, match, _, info in records(store, names):
        number, kind = match.groups()
        age = max(0, int(now - info.st_mtime))
        yield f'{session}  {number}  {kind}  {info.st_size} bytes  {age}s old'


def create_index(db, words):
    # FTS tokenizes words, so punctuation queries need literal matching.
    if all(word.isascii() and word.isalnum() for word in words):
        try:
            db.execute('CREATE VIRTUAL TABLE output USING fts5(text, file UNINDEXED, line UNINDEXED)')
        except sqlite3.OperationalError as error:
            if str(error) != 'no such module: fts5':
                raise
        else:
            return ' AND '.join('"' + word.replace('"', '""') + '"' for word in words)
    db.execute('CREATE TABLE output (text, file, line, score)')
    return None


def index_rows(text, file, words, expression):
    for number, line in enumerate(text.split('\n'), 1):
        line = line.removesuffix('\r')
        if not line:
            continue
        if expression is not None:
            yield line, file, number
        else:
            folded = line.casefold()
            counts = [folded.count(word) for word in words]
            if all(counts):
                yield line, file, number, sum(counts)


def find(store, names, words, heading, full):
    words = words.split()
    if not words:
        raise ValueError('search words required')
    prefix = (heading + '\n').encode()
    write(prefix)
    used = len(prefix)
    removed = 0
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('PRAGMA temp_store=MEMORY')
        expression = create_index(db, words)
        words = [word.casefold() for word in words]
        insert = 'INSERT INTO output VALUES (?, ?, ?)' if expression else 'INSERT INTO output VALUES (?, ?, ?, ?)'
        try:
            for folder, session, name, _, stream, info in records(store, names):
                raw = stream.read(MAX_BYTES + 1)
                if len(raw) != info.st_size:
                    raise ValueError('output file changed')
                content = raw.decode('utf-8')
                hits = findings(content)
                if hits:
                    if hits[0]['kind'] == 'match_limit':
                        raise ValueError('secret scan limit')
                    try:
                        remove_record(folder, name, info)
                    except FileNotFoundError:
                        continue
                    removed += 1
                    continue
                db.executemany(insert, index_rows(content, f'{session}/{name}', words, expression))
        finally:
            if removed:
                notice = f'Removed {removed} stored file(s) after finding secrets.\n'.encode()
                write(notice)
                used += len(notice)
        if expression:
            rows = db.execute(
                'SELECT file, line, text FROM output WHERE output MATCH ? ORDER BY rank, rowid',
                (expression,))
        else:
            rows = db.execute('SELECT file, line, text FROM output ORDER BY score DESC, rowid')
        print_rows((f'{file}:{line}: {text}' for file, line, text in rows), full, used=used)


def write(data):
    sys.stdout.buffer.write(data)


def print_rows(rows, full, used=0):
    if full:
        for row in rows:
            write((row + '\n').encode())
        return

    pending, omitted = [], 0
    for row in rows:
        if not omitted:
            data = (row + '\n').encode()
            if used + len(data) <= OUTPUT_LIMIT:
                pending.append(data)
                used += len(data)
                continue
            if not pending and len(data) > OUTPUT_LIMIT:
                # Leave room for a note if further rows will also be omitted.
                suffix = f' ... [{len(data)} bytes omitted. Use --full.]\n'
                room = OUTPUT_LIMIT - used - len(suffix) - 48
                if room > 0:
                    prefix = data[:room].decode('utf-8', errors='ignore').encode()
                    suffix = f' ... [{len(data) - 1 - len(prefix)} bytes omitted. Use --full.]\n'
                    pending.append(prefix + suffix.encode())
                    used += len(pending[-1])
                    continue
        omitted += 1
    while omitted:
        note = f'{omitted} item(s) omitted. Use --full.\n'.encode()
        if used + len(note) <= OUTPUT_LIMIT:
            pending.append(note)
            break
        used -= len(pending.pop())
        omitted += 1
    write(b''.join(pending))


def line_rows(stream, match, bounds):
    low, high = bounds
    number = 0
    while high is None or number < high:
        raw = stream.readline(MAX_BYTES + 1)
        if not raw:
            break
        if len(raw) > MAX_BYTES:
            raise ValueError('input line too large')
        number += 1
        line = raw.decode('utf-8', errors='replace').removesuffix('\n').removesuffix('\r')
        if number >= low and (match is None or match in line.casefold()):
            yield number, line
    # Let the producer finish even after the requested range has been read.
    while stream.read(65536):
        pass


def invalid_constant(_):
    raise ValueError('invalid JSON constant')


def json_row(stream, path):
    raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('JSON input too large')
    value = json.loads(raw.decode('utf-8', errors='replace'), parse_constant=invalid_constant)
    for part in path.split('.'):
        if not part:
            raise ValueError('empty JSON path component')
        if isinstance(value, dict):
            value = value[part]
        elif isinstance(value, list) and re.fullmatch(r'0|[1-9][0-9]*', part):
            value = value[int(part)]
        else:
            raise ValueError('invalid JSON path')
    return json.dumps(value, allow_nan=False)


def show(args):
    stream = sys.stdin.buffer
    if args.json is not None:
        print_rows([json_row(stream, args.json)], args.full)
        return
    low, high = 1, None
    if args.lines is not None:
        bounds = re.fullmatch(r'([1-9][0-9]*)-([1-9][0-9]*)', args.lines)
        if bounds is None:
            raise ValueError('invalid line range')
        low, high = map(int, bounds.groups())
        if low > high:
            raise ValueError('reversed line range')
    match = args.match.casefold() if args.match is not None else None
    if match == '':
        raise ValueError('empty match')
    rows = line_rows(stream, match, (low, high))
    if args.count:
        print_rows([str(sum(1 for _ in rows))], args.full)
    elif args.lines is not None:
        print_rows((line for _, line in rows), args.full)
    else:
        print_rows((f'{number}: {line}' for number, line in rows), args.full)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('find', 'list'):
        command = commands.add_parser(name, allow_abbrev=False)
        scope = command.add_mutually_exclusive_group()
        scope.add_argument('--session', help='use this host session ID')
        scope.add_argument('--project', action='store_true', help='include every session of this repository')
        command.add_argument('--full', action='store_true')
        if name == 'find':
            command.add_argument('words', nargs='+')
    selector = commands.add_parser('show', allow_abbrev=False)
    modes = selector.add_mutually_exclusive_group()
    modes.add_argument('--match', help='case-insensitive literal match')
    modes.add_argument('--lines', metavar='A-B', help='inclusive line range, starting at 1')
    modes.add_argument('--json', metavar='PATH', help='dotted keys and zero-based array indices')
    selector.add_argument('--count', action='store_true', help='count lines, optionally with --match')
    selector.add_argument('--full', action='store_true')
    commands.add_parser('purge', allow_abbrev=False)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == 'show':
        if (args.match is None and args.lines is None and args.json is None and not args.count
                or args.count and (args.lines is not None or args.json is not None)):
            parser.error('show requires --match, --count, --lines or --json')
        try:
            show(args)
        except (OSError, ValueError, KeyError, IndexError, RecursionError):
            print('output.py: invalid or unreadable input.', file=sys.stderr)
            return 2
        return 0
    try:
        with open_store() as store:
            if args.command == 'purge':
                purge(store)
            else:
                heading, names = sessions(store, args)
                if args.command == 'list':
                    prefix = (heading + '\n').encode()
                    write(prefix)
                    print_rows(list_rows(store, names), args.full, used=len(prefix))
                else:
                    find(store, names, ' '.join(args.words), heading, args.full)
    except (OSError, ValueError, RecursionError, sqlite3.Error):
        print('output.py: unsafe or unreadable store, or invalid search.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
