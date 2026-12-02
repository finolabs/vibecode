#!/usr/bin/env python3
"""Preview, enable or remove the load guard in canonical host.md."""
from contextlib import ExitStack
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compact_setup as common
import data_root as dr
from load_guard_config import heavy_jobs, LIMIT, ON, SECTION


def host_change(raw, on):
    if len(raw) > LIMIT:
        raise ValueError('host cap')
    text = raw.decode()
    heading, entries = heavy_jobs(text)
    found = [i for i, line in entries.items() if line.startswith('- Load guard:')]
    if len(found) > 1:
        raise ValueError('duplicate load guard line')
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines(keepends=True)
    delta = []
    if found:
        index = found[0]
        if on and entries[index] == ON:
            return raw, delta
        delta.append('- - Load guard: ' + ('on' if entries[index] == ON else '<previous setting>'))
        lines[index:index + 1] = [ON + newline] if on else []
    elif on and heading is None:
        if text and not text.endswith(newline * 2):
            lines.append(newline if text.endswith(newline) else newline * 2)
        lines.extend((SECTION + newline, newline, ON + newline))
        delta.append('+ ' + SECTION)
    elif on:
        index = heading + 1
        while index < len(lines) and not lines[index].strip():
            index += 1
        if not lines[index - 1].endswith(('\n', '\r')):
            lines[index - 1] += newline
        lines.insert(index, ON + newline)
    if on:
        delta.append('+ ' + ON)
    result = ''.join(lines).encode()
    if len(result) > LIMIT:
        raise ValueError('host cap')
    return result, delta


def configure(on, dry_run):
    with ExitStack() as stack:
        try:
            folder = stack.enter_context(dr.root_folder(create=on and not dry_run))
        except FileNotFoundError:
            if on and not dry_run:
                raise
            folder = None
        if folder is not None and not dry_run:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raw, mode = common.read_target(folder, 'host.md') if folder is not None else (None, 0o600)
        result, delta = host_change(raw or b'', on)
        if dry_run:
            print('Preview in canonical host.md under ' + SECTION)
            print('\n'.join(delta) if delta else 'Change: none')
            if raw is not None and delta:
                print('Backup: ' + common.backup_name(folder, 'host.md'))
        elif delta:
            if raw is not None:
                backup = common.backup_name(folder, 'host.md')
                fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
            common.write_target(folder, 'host.md', result, mode)


def main():
    parser = common.Parser(description=__doc__, allow_abbrev=False)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--on', action='store_true')
    choice.add_argument('--remove', action='store_true')
    confirmation = parser.add_mutually_exclusive_group(required=True)
    confirmation.add_argument('--dry-run', action='store_true')
    confirmation.add_argument('--yes', action='store_true')
    try:
        args = parser.parse_args()
        configure(args.on, args.dry_run)
        if args.yes:
            print('Load guard on.' if args.on else 'Load guard preference removed.')
        return 0
    except (OSError, ValueError, common.Refusal):
        print('Load guard setup refused.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
