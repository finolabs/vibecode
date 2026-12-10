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


def configure(on, dry_run, token=None):
    from settings_writer import simple_feature

    def legacy(raw):
        result, delta = host_change(raw, on)
        return result, "Preview in canonical host.md under " + SECTION + "\n" + ("\n".join(delta) or "Change: none")

    def preserve(folder, raw):
        backup = common.backup_name(folder, "host.md")
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())

    result = simple_feature("heavy_jobs", lambda old: {**old, "load_guard": {**old.get("load_guard", {}),
                                                                             "enabled": on}},
                            legacy, dry_run=dry_run, token=token, approvals=["heavy_jobs.load_guard.enabled"],
                            save_legacy=preserve)
    if dry_run:
        print(result)


def main():
    parser = common.Parser(description=__doc__, allow_abbrev=False)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--on', action='store_true')
    choice.add_argument('--remove', action='store_true')
    parser.add_argument('--token')
    confirmation = parser.add_mutually_exclusive_group(required=True)
    confirmation.add_argument('--dry-run', action='store_true')
    confirmation.add_argument('--yes', action='store_true')
    try:
        args = parser.parse_args()
        configure(args.on, args.dry_run, args.token)
        if args.yes:
            print('Load guard on.' if args.on else 'Load guard preference removed.')
        return 0
    except (OSError, ValueError, common.Refusal) as error:
        from settings_writer import diagnostic
        print(diagnostic(error) or 'Load guard setup refused.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
