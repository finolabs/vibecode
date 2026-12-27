#!/usr/bin/env python3
"""Local rule 4–6 log scanner. Never reproduce a finding in diagnostics."""
import argparse
from contextlib import contextmanager
import hashlib
import os
import re
from pathlib import Path
import stat
import sys
import time
import unicodedata

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_output import LIMIT as REPORT_LIMIT, bounded_lines
import secret_patterns as sp

STATUSES = ('no_findings', 'findings', 'not_scanned')
CLAUDE_RETRY_BOUNDARY = '\n{"type":"fnl_login_retry"}\n'
# One fixed message for a too-open run-log folder; never a path, and the mode is never changed here.
FOLDER_REFUSED = 'log_scan: run-log folder is open to other users; run chmod 700 on it and retry'


OUTSIDE_REFUSED = "refused: the log is outside this repository's run-log folders"


class OutsideRefused(ValueError):
    def __init__(self):
        super().__init__(OUTSIDE_REFUSED)


class FolderRefused(ValueError):
    def __init__(self):
        super().__init__(FOLDER_REFUSED)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print('not_scanned')
        raise SystemExit(2)


def run_log_folder():
    return Path.cwd() / '.finolabs' / 'logs'


def main_checkout(base):
    """The main checkout of the repository that holds `base` (the parent of git's common dir), or None.

    Read from git's own files with owner and layout checks; no git command runs."""
    try:
        import git_metadata
        _, _, common = git_metadata.checkout_dirs(base)
    except Exception:
        return None
    return common.parent if common.name == '.git' else None


def main_run_log_folder(checkout=None):
    base = Path.cwd() if checkout is None else Path(os.path.abspath(checkout))
    main = main_checkout(base)
    return None if main is None else main / '.finolabs' / 'logs'


def run_log_folder_key(root):
    """Identify a prepared run-log folder without storing an absolute path in the ledger."""
    return hashlib.sha256(os.fsencode(root)).hexdigest()


def run_log_folders(checkout=None):
    """The run-log folders a log may sit in directly: this checkout's, the named checkout's and the main checkout's."""
    roots = [run_log_folder()]
    bases = [Path(os.path.abspath(checkout))] if checkout is not None else []
    for base in [*bases, Path.cwd()]:
        main = main_checkout(base)
        bases += [main] if main is not None else []
    for base in bases:
        root = base / '.finolabs' / 'logs'
        if root not in roots:
            roots.append(root)
    return roots


def log_root(path, checkout=None):
    """The run-log folder that holds `path` directly, or a refusal; nothing is resolved through a symlink."""
    parent = Path(os.path.abspath(path)).parent
    for root in run_log_folders(checkout):
        if parent == root:
            return root
    raise OutsideRefused()


@contextmanager
def folder_descriptor(root=None):
    root = Path(root) if root is not None else run_log_folder()
    if not root.is_absolute() or '..' in root.parts:
        raise ValueError('refused')
    # Resolve no symlink components, including the parent of the logs directory.
    fd = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for index, part in enumerate(root.parts[1:]):
            if index >= len(root.parts) - 3:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode):
            raise ValueError('refused')
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise FolderRefused()
        yield fd
    finally:
        os.close(fd)


def check_file(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise ValueError('refused')
    return info


def same_file(folder, name, info):
    current = os.stat(name, dir_fd=folder, follow_symlinks=False)
    if (current.st_dev, current.st_ino, current.st_nlink, current.st_uid, current.st_size,
        current.st_mtime_ns, current.st_ctime_ns) != (
            info.st_dev, info.st_ino, 1, os.getuid(), info.st_size, info.st_mtime_ns, info.st_ctime_ns):
        raise ValueError('refused')


@contextmanager
def opened_log(path, root=None):
    root = Path(root) if root is not None else log_root(path)
    path = Path(os.path.abspath(path))
    # Only immediate children, never resolve a path through an attacker-controlled symlink.
    if path.parent != root or path.name in ('.', '..'):
        raise ValueError('refused')
    with folder_descriptor(root) as folder:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        try:
            info = check_file(fd)
            same_file(folder, path.name, info)
            yield folder, fd, info
        finally:
            os.close(fd)


def scan_descriptor(fd):
    info = check_file(fd)
    if info.st_size == 0 or info.st_size > sp.MAX_BYTES:
        # An empty log holds nothing that was scanned: never a no_findings receipt.
        return dict(status='not_scanned', hits=[], text=None, digest=None)
    os.lseek(fd, 0, os.SEEK_SET)
    chunks, size = [], 0
    while size <= sp.MAX_BYTES:
        chunk = os.read(fd, min(65536, sp.MAX_BYTES + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    raw = b''.join(chunks)
    after = check_file(fd)
    if (size > sp.MAX_BYTES or b'\0' in raw or
            (after.st_size, after.st_mtime_ns, after.st_ctime_ns) !=
            (info.st_size, info.st_mtime_ns, info.st_ctime_ns)):
        return dict(status='not_scanned', hits=[], text=None, digest=None)
    try:
        text = raw.decode('utf-8')
        if any(ord(c) < 32 and c not in '\t\n\r\x1b' for c in text):
            raise ValueError()
        hits = sp.findings(text, allow_format=True, log_metadata=True)
    except (UnicodeError, ValueError):
        return dict(status='not_scanned', hits=[], text=None, digest=None)
    return dict(status='findings' if hits else 'no_findings', hits=hits, text=text,
                digest=hashlib.sha256(raw).hexdigest())


def scan(path, root=None):
    """Guarded scan for ledger; an invalid file is a refusal, never a receipt."""
    with opened_log(path, root) as (folder, fd, info):
        result = scan_descriptor(fd)
        same_file(folder, Path(path).name, info)
        return result


def safe_view(result):
    if result['status'] == 'not_scanned':
        raise ValueError('refused')
    view = sp.redacted(result['text'], result['hits'])
    if sp.findings(view, allow_format=True, log_metadata=True):
        raise ValueError('refused')
    return view


def display_text(text):
    """Render format characters visibly before writing to the terminal."""
    return sp.NON_ASCII.sub(
        lambda match: ascii(match[0])[1:-1] if unicodedata.category(match[0]) == 'Cf' else match[0],
        text,
    )


def redact(path, *, yes=False, digest=None, root=None):
    with opened_log(path, root) as (folder, fd, info):
        if time.time() - info.st_mtime < 60:
            raise ValueError('refused')
        result = scan_descriptor(fd)
        view = safe_view(result)
        if not yes:
            if digest is not None:
                raise ValueError('refused')
            same_file(folder, Path(path).name, info)
            return result
        if digest != result['digest']:
            raise ValueError('refused')
        temporary = '.redact-' + os.urandom(16).hex()
        target = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         stat.S_IMODE(info.st_mode) & 0o600, dir_fd=folder)
        try:
            with os.fdopen(target, 'wb') as stream:
                os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode) & 0o600)
                stream.write(view.encode('utf-8'))
                stream.flush()
                os.fsync(stream.fileno())
            # Recheck descriptor and pathname immediately before publication.
            check_file(fd)
            same_file(folder, Path(path).name, info)
            os.replace(temporary, Path(path).name, src_dir_fd=folder, dst_dir_fd=folder)
            os.fsync(folder)
        finally:
            try:
                os.unlink(temporary, dir_fd=folder)
            except FileNotFoundError:
                pass
        return result


def scan_lines(result, index=1):
    yield f"{result['status']} file={index}"
    for hit in result['hits']:
        name = f" name={hit['name']}" if hit['name'] else ''
        yield f"{hit['kind']} file={index} line={hit['line']}{name}"


LOG_DIAGNOSTIC = re.compile(
    r"\b(fail(?:ed|ure|ures|s)?|refus(?:al|ed)|block(?:ed|er|ers)?|stop(?:ped)?|missing|error(?:s)?|"
    r"not_scanned|redacted|no tests? ran|timed out|timeout|wait)\b", re.IGNORECASE)



def main():
    parser = Parser(prog=display_text(Path(sys.argv[0]).name), description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest='command', required=True)
    scan_parser = sub.add_parser('scan')
    scan_parser.add_argument('logs', nargs='+')
    scan_parser.add_argument('--full', action='store_true', help='print every scan result')
    show_parser = sub.add_parser('show')
    show_parser.add_argument('log')
    show_parser.add_argument('--full', action='store_true', help='print the complete redacted log')
    redact_parser = sub.add_parser('redact')
    redact_parser.add_argument('log')
    redact_parser.add_argument('--yes', action='store_true')
    redact_parser.add_argument('--digest')
    for command in (scan_parser, show_parser, redact_parser):
        command.add_argument('--checkout', help='also allow the named checkout’s private run-log folder')
    args = parser.parse_args()

    def root(path):
        return log_root(path, args.checkout) if args.checkout is not None else None

    try:
        if args.command == 'scan':
            status = 0
            items, refusals = [], []
            for index, path in enumerate(args.logs, 1):
                try:
                    result = scan(path, root(path))
                except (FolderRefused, OutsideRefused) as refusal:
                    refusals.append(str(refusal))
                    result = dict(status='not_scanned', hits=[])
                except (OSError, ValueError):
                    result = dict(status='not_scanned', hits=[])
                blocked = result['status'] != 'no_findings'
                items.extend((line, blocked) for line in scan_lines(result, index))
                status |= blocked
            reserved = sum(len(message.encode()) + 1 for message in refusals)
            if not args.full and reserved + sum(len(line.encode()) + 1 for line, _ in items) > REPORT_LIMIT:
                verdict = 'findings or unreadable logs' if status else 'no_findings'
                items.insert(0, (f'{verdict}: {len(args.logs)} logs', True))
            for message in refusals:
                print(message, file=sys.stderr)
            for line in bounded_lines(items, full=args.full, reserved=reserved):
                print(line)
            return int(status)
        if args.command == 'show':
            result = scan(args.log, root(args.log))
            try:
                view = display_text(safe_view(result))
            except ValueError:
                print('not_scanned')
                return 2
            if args.full or len(view.encode()) <= REPORT_LIMIT:
                print(view, end='')
            else:
                items = [(result['status'], True)]
                items.extend((line, bool(LOG_DIAGNOSTIC.search(sp.ANSI.sub('', line))))
                             for line in view.removesuffix('\n').split('\n'))
                for line in bounded_lines(items):
                    print(line)
        else:
            result = redact(args.log, yes=args.yes, digest=args.digest, root=root(args.log))
            for line in scan_lines(result):
                print(line)
            if not args.yes:
                print('digest=' + result['digest'])
                print('transcript_stores: ~/.codex/sessions ~/.claude/projects')
        return 0
    except (FolderRefused, OutsideRefused) as refusal:
        print(str(refusal), file=sys.stderr)
        print('not_scanned')
        return 2
    except (OSError, ValueError, UnicodeError):
        print('not_scanned')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
