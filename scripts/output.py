#!/usr/bin/env python3
"""Find saved tool output or filter a command's standard output."""

import argparse
from contextlib import ExitStack, closing, contextmanager
import io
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
import output_store
from output_secrets import scan
from output_store import MAX_BYTES, RECORD, SESSION, STORE_LIMIT, THRESHOLD as OUTPUT_LIMIT


@contextmanager
def open_store(*, lock=False, temporary=False):
    with ExitStack() as stack:
        parent = None
        try:
            path, parent = stack.enter_context(output_store.open_parent(lock=lock, temporary=temporary))
            store = stack.enter_context(output_store.open_store(path, parent))
        except FileNotFoundError:
            store = None
        yield store, output_store.counter_folder(parent, store)


def sessions(stores, args):
    if args.session is not None:
        name = output_store.session_name(Path.cwd(), args.session)
        return f'Session: {output_store.session_digest(args.session)}', {scope: [name] for scope in stores}
    project = output_store.project_digest(Path.cwd())

    choices = []
    for scope, (store, _) in stores.items():
        for name in os.listdir(store):
            if SESSION.fullmatch(name) and name.startswith(project + '-'):
                try:
                    with data_root.descend(store, name, private=True) as folder:
                        choices.append((os.fstat(folder).st_mtime_ns, name, scope))
                except FileNotFoundError:
                    continue
    if args.project:
        return f'Project: {project}', {scope: sorted(name for _, name, source in choices if source == scope)
                                        for scope in stores}
    if choices:
        _, name, _ = max(choices)
        return f'Session: {name.split("-")[1]}', {scope: [name] for scope in stores}
    return 'No stored session for this project.', {}


@contextmanager
def open_record(folder, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        output_store.check_record(info)
        yield stream, info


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


def scoped_records(stores, names):
    for scope, selected in names.items():
        for record in records(stores[scope][0], selected):
            yield scope, record


def list_rows(stores, names):
    now = time.time()
    for scope, (_, session, _, match, _, info) in scoped_records(stores, names):
        number, kind = match.groups()
        age = max(0, int(now - info.st_mtime))
        yield f'{scope}{session}  {number}  {kind}  {info.st_size} bytes  {age}s old'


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


def read_saved(folder, name, stream, info):
    raw = stream.read(MAX_BYTES + 1)
    if len(raw) != info.st_size:
        raise ValueError('output file changed')
    content = raw.decode('utf-8')
    if not scan(content):
        return content
    try:
        output_store.remove_record(folder, name, info)
    except FileNotFoundError:
        pass
    return None


def find(stores, names, words, heading, full):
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
            for scope, (folder, session, name, _, stream, info) in scoped_records(stores, names):
                content = read_saved(folder, name, stream, info)
                if content is None:
                    removed += 1
                    continue
                db.executemany(insert, index_rows(content, f'{scope}{session}/{name}', words, expression))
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
        reopened = {}

        def emit(data):
            write(data)
            scope = 'temporary/' if data.startswith(b'temporary/') else ''
            start = len(scope) + 17
            sid = data[start:start + 16].decode()
            totals = reopened.setdefault(scope, {})
            totals[sid] = (0, totals.get(sid, output_store.ZERO_SAVINGS)[1] + len(data), 0)

        print_rows((f'{file}:{line}: {text}' for file, line, text in rows), full, used=used, emit=emit)
        for scope, totals in reopened.items():
            output_store.add_savings(stores[scope][1], totals)


def write(data):
    sys.stdout.buffer.write(data)


def print_rows(rows, full, used=0, *, emit=write):
    if full:
        for row in rows:
            emit((row + '\n').encode())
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
            break
        used -= len(pending.pop())
        omitted += 1
    for data in pending:
        emit(data)
    if omitted:
        write(note)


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


def show(args, stream, *, emit=write):
    if args.json is not None:
        print_rows([json_row(stream, args.json)], args.full, emit=emit)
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
        print_rows([str(sum(1 for _ in rows))], args.full, emit=emit)
    elif args.lines is not None:
        print_rows((line for _, line in rows), args.full, emit=emit)
    else:
        print_rows((f'{number}: {line}' for number, line in rows), args.full, emit=emit)


def show_input(args):
    stream = sys.stdin.buffer
    try:
        info = os.fstat(stream.fileno())
    except (OSError, ValueError):
        info = None
    if info is not None and stat.S_ISREG(info.st_mode):
        error = None
        for temporary in output_store.output_scopes():
            with ExitStack() as stack:
                try:
                    store, counters = stack.enter_context(open_store(lock=True, temporary=temporary))
                    files = output_store.inventory(store) if store is not None else ()
                except (OSError, ValueError) as problem:
                    error = problem
                    continue
                for session, name, _, entry in files:
                    if not os.path.samestat(info, entry):
                        continue
                    show_saved(args, stream, store, counters, session, name, entry)
                    return
        if error is not None:
            raise error
    show(args, stream)


def show_saved(args, stream, store, counters, session, name, entry):
    with data_root.descend(store, session, private=True) as folder:
        content = read_saved(folder, name, stream, entry)
    if content is None:
        raise ValueError('stored output removed')
    reopened = 0

    def emit(data):
        nonlocal reopened
        write(data)
        reopened += len(data)

    show(args, io.BytesIO(content.encode()), emit=emit)
    output_store.add_savings(counters, {session[17:]: (0, reopened, 0)})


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
            show_input(args)
        except (OSError, ValueError, KeyError, IndexError, RecursionError):
            print('output.py: invalid or unreadable input.', file=sys.stderr)
            return 2
        return 0
    try:
        if args.command == 'purge':
            failure = None
            for temporary in output_store.output_scopes():
                try:
                    with open_store(lock=True, temporary=temporary) as (store, _):
                        output_store.purge(store)
                except (OSError, ValueError) as error:
                    failure = error
            if failure is not None:
                raise failure
        else:
            with ExitStack() as stack:
                stores = {}
                failure = None
                lock = args.command == 'find'
                for temporary in output_store.output_scopes():
                    try:
                        store, counters = stack.enter_context(open_store(lock=lock, temporary=temporary))
                    except PermissionError as error:
                        failure = error
                        continue
                    if store is not None:
                        stores['temporary/' if temporary else ''] = (store, counters)
                if not stores and failure is not None:
                    raise failure
                heading, names = sessions(stores, args)
                if args.command == 'list':
                    prefix = (heading + '\n').encode()
                    write(prefix)
                    print_rows(list_rows(stores, names), args.full, used=len(prefix))
                else:
                    find(stores, names, ' '.join(args.words), heading, args.full)
    except (OSError, ValueError, RecursionError, sqlite3.Error):
        print('output.py: unsafe or unreadable store, or invalid search.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
