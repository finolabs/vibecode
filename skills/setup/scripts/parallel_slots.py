#!/usr/bin/env python3
"""Read advisory parallel capacity from approved project settings and the ledger."""

import argparse
from contextlib import contextmanager
import os
import stat
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))  # support python -I
import data_root as dr
import project_store as store

FAMILIES = ('claude', 'codex', 'antigravity', 'zcode')
AGENTS = {'claude': 'claude', 'claude-session': 'claude', 'subagent': 'claude',
          'codex': 'codex', 'antigravity': 'antigravity', 'zcode': 'zcode'}
HOST_LIMIT = 262144
LEDGER_LIMIT = 16 * 1024 * 1024  # a coordinator's ledger passed 4 MiB within five weeks
DEFAULT_LIMIT = 3
# agybird 0.4.8 holds one lock per machine for Antigravity desktop runs across all projects
# (docs/specs/antigravity-desktop.md, owner decision 4, 28/11/2026). Raise it in a release that follows
# finolabs/agybird#59 and names the agybird version it follows.
ANTIGRAVITY_MACHINE_SLOTS = 1
# A ready review takes the next free slot before a new implementation; an implementation that waited this many
# minutes stops yielding to reviews that started waiting after it (docs/specs/review-merge-throughput.md part E).
AGING_MINUTES = 30


INSTRUCTION_FILES = ('CLAUDE.MD', 'CLAUDE.LOCAL.MD', 'AGENTS.MD', 'AGENTS.OVERRIDE.MD', 'GEMINI.MD',
                     'COPILOT-INSTRUCTIONS.MD', 'CONVENTIONS.MD', '.CURSORRULES', '.WINDSURFRULES', '.CLINERULES')

# Kept for heavy_run and afk, which read these names from this module.
def host_section(text, title="Project progress"):
    """Return authoritative section bounds, ignoring fenced examples; ambiguity fails closed."""
    headings, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None and re.match(r'^#{1,2} ', line):
            headings.append((offset, offset + len(line), line.strip()))
        offset += len(line)
    indexes = [i for i, (_, _, heading) in enumerate(headings) if heading == '## ' + title]
    if fence is not None or len(indexes) > 1:
        raise ValueError('ambiguous host')
    if not indexes:
        return len(text), len(text), len(text)
    index = indexes[0]
    start, body, _ = headings[index]
    end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
    return start, body, end


LABEL = re.compile(r'[A-Za-z0-9 ._-]{1,40}')


# Repository identity and the settings file are project_store's, shared with project_progress.
def repository_code(root):
    """The validated identity of `project_store`, the same as project_progress's."""
    return store.repository_code(root)


valid_setting = store.valid_setting


@contextmanager
def open_dir(path):
    """Open every absolute component without following symlinks, including ancestors."""
    path = Path(os.path.abspath(path))
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def find_root(cwd):
    start = Path(os.path.abspath(cwd))
    for depth, folder in enumerate((start, *start.parents)):
        if depth >= 20:
            break
        try:
            with open_dir(folder) as fd:
                try:
                    info = os.stat('.git', dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode):
                    return folder
        except OSError:
            return None
    return None


def read_metadata(root_fd, name):
    """Read .git/commondir with project_progress's bounded, owned-file rules."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root_fd)
    try:
        info = os.fstat(fd)
        limit = 512 * 1024
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > limit:
            raise ValueError('invalid repository metadata')
        chunks, size = [], 0
        while size <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - size))
            if not chunk:
                return b''.join(chunks).decode('utf-8', 'replace')
            chunks.append(chunk)
            size += len(chunk)
        raise ValueError('invalid repository metadata')
    finally:
        os.close(fd)


def legacy_limits(text):
    """Detect the retired section, ignoring fenced examples and its contents."""
    fence = None
    for line in text.splitlines():
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            token = match[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None and line.strip() == '## Limits':
            return True
    return False


def parse_config(text, root=None):
    """Settings come only from the repository's approved project file (`project_store.settings_state`). Never
    configured (no approval record) means the default of three with no caps and the folder name as the ledger key;
    an approved file that is now missing, invalid, unsafe or changed raises `SettingsNeedSetup`, so capacity and the
    ledger scope are unknown rather than relaxed. `text` (host.md) only reports the retired `## Limits` section; its
    project settings and global ledger line are never read."""
    state, settings = store.settings_state(root)
    if state == 'broken':
        raise store.SettingsNeedSetup('project settings need setup again')
    code = repository_code(root) if root is not None else None
    total = settings.get('parallel')
    limit = int(total) if total is not None else DEFAULT_LIMIT
    caps = {family: None for family in FAMILIES}
    value = settings.get('parallel-caps')
    if value is not None:
        for item in value.split(','):
            family, count = item.strip().split('=')
            if int(count) > limit:
                raise ValueError('invalid cap')
            caps[family] = int(count)
    scope = None if root is None else dict(
        code=code, project=settings.get('ledger') or root.name)
    return dict(limit=limit, caps=caps, source='project settings' if total is not None else 'default',
                scope=scope, legacy_limits=legacy_limits(text))


def config(repo=None):
    if dr.consent_root() is None:
        raise ValueError('invalid root')
    try:
        text = dr.read_data('host.md', HOST_LIMIT).decode('utf-8')
    except FileNotFoundError:
        text = ''
    return parse_config(text, find_root(os.getcwd() if repo is None else repo))


def _stale(record, now):
    """A start older than its hard cap (budget plus a third, at least 10 minutes) is stale; unknown stays counted."""
    budget, started = record.get('budget_min'), record.get('ts')
    if type(budget) is not int or budget <= 0 or not isinstance(started, str):
        return False
    try:
        begun = datetime.fromisoformat(started)
    except ValueError:
        return False
    if begun.tzinfo is None:
        return False
    return (now - begun).total_seconds() / 60 > max(budget * 4 / 3, budget + 10)


def _unique_keys(pairs):
    """A JSON object whose keys are each given once: a repeated key could hide one value from this reader."""
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError('duplicate key')
    return record


SKIPPED_EVENTS = ('ended', 'bind', 'keep', 'decision', 'question_denied', 'decision_review')
GATEWAY_INSTALL = re.compile(r'claude[a-z0-9]{1,24}')


def _day_old(record, now):
    """Open for more than a day, whatever its budget; an unreadable time is never old."""
    try:
        return (now - datetime.fromisoformat(record.get('ts'))).total_seconds() > 86400
    except (TypeError, ValueError):
        return False


def open_counts(raw, now=None, stale=None, scope=None, other=None, installs=None, old=None, *,
                desktop_only=False):
    """Count open dispatches by family, optionally restricted to Antigravity desktop runs, and optionally collect named
    gateway candidates across all projects. `old` collects the ids in scope that are open for more than a day."""
    now = now or datetime.now(timezone.utc)
    starts, finishes, records = {}, set(), {}
    # ledger.py writes ensure_ascii=False, so split on "\n" only: a label may hold U+2028 or U+0085.
    for line in raw.decode('utf-8').split('\n'):
        if not line.strip():
            continue
        record = json.loads(line, object_pairs_hook=_unique_keys)
        if isinstance(record, dict) and record.get('event') in SKIPPED_EVENTS:
            continue  # evidence and away lines carry no dispatch count
        if (not isinstance(record, dict) or not isinstance(record.get('id'), str)
                or not record['id'] or record.get('event') not in ('start', 'finish')):
            raise ValueError('invalid ledger')
        identity = record['id']
        if record['event'] == 'finish':
            finishes.add(identity)
        else:
            agent = record.get('agent')
            if not isinstance(agent, str) or agent not in AGENTS:
                raise ValueError('invalid agent')
            family = AGENTS[agent]
            if agent == "subagent" and record.get("kind") == "review":
                family = record.get("coordinator", family)
                if family not in FAMILIES:
                    raise ValueError('invalid coordinator')
            if identity in starts and (starts[identity] != family or
                    records[identity].get('project') != record.get('project')):
                raise ValueError('ambiguous start')
            starts[identity] = family
            records.setdefault(identity, record)
    counts = {family: 0 for family in FAMILIES}
    for identity in starts.keys() - finishes:
        record = records[identity]
        matches = scope is None or (scope['project'] is not None and record.get('project') == scope['project'])
        if old is not None and matches and _day_old(record, now):
            old.append(identity)
        if _stale(record, now):
            if stale is not None and matches:
                stale[starts[identity]] = stale.get(starts[identity], 0) + 1
            continue
        if desktop_only and (record['agent'] != 'antigravity' or record.get('model') not in (None, 'app')):
            continue
        if installs is not None:
            install = record.get('install')
            if isinstance(install, str) and GATEWAY_INSTALL.fullmatch(install):
                local = record.get('gateway') is True and record.get('local') is True
                installs[install] = installs.get(install, False) or local
        if matches:
            counts[starts[identity]] += 1
        elif other is not None:
            other['open'] = other.get('open', 0) + 1
    return counts


def status(repo=None, *, installs=None):
    settings = config(repo)
    try:
        raw = dr.read_data('ledger.jsonl', LEDGER_LIMIT)
    except FileNotFoundError:
        raw = b''
    stale, other, old = {}, {}, []
    counts = open_counts(raw, stale=stale, scope=settings['scope'] or {'project': None}, other=other, installs=installs,
                         old=old)
    opened = sum(counts.values())
    families = {family: dict(open=counts[family], cap=settings['caps'][family],
                    free=None if settings['caps'][family] is None else max(0, settings['caps'][family] - counts[family]))
                for family in FAMILIES}
    machine = open_counts(raw, desktop_only=True)['antigravity']
    families['antigravity']['machine'] = dict(open=machine, cap=ANTIGRAVITY_MACHINE_SLOTS,
                                              free=max(0, ANTIGRAVITY_MACHINE_SLOTS - machine))
    return dict(limit=settings['limit'], open=opened, stale=sum(stale.values()), day_old=len(old),
                free=max(0, settings['limit'] - opened), families=families, source=settings['source'],
                scope=settings['scope'], other_projects=other.get('open', 0))


def fits(state, family, count=1, *, transport='cli'):
    available = state['families'][family]['free']
    machine = state['families'][family].get('machine') if transport == 'desktop' else None
    return (count <= state['free'] and (available is None or count <= available)
            and (machine is None or count <= machine['free']))


def _rank(kind, waited):
    """Admission order: reviews and implementations past the aging bound first, then the longest wait (FIFO)."""
    return (kind == 'implementation' and waited < AGING_MINUTES, -waited, kind != 'review')


def ahead(kind, waited, waiting):
    """The first of the other ready items (kind, minutes waited) that goes before this one, or None."""
    earlier = [item for item in waiting if _rank(*item) < _rank(kind, waited)]
    return min(earlier, key=lambda item: _rank(*item)) if earlier else None


def busy_local_gateways(installs):
    """Named open local gateways from the active matrix or standalone bundles' start records."""
    if not installs:
        return []
    try:
        import decision_matrix as dm
    except ImportError:
        return sorted(install for install, local in installs.items() if local)
    source = dm.load_source(dm.host_text())
    return sorted(install for install in installs if dm.local_gateway(source.data, install))


def summary(repo=None, families=FAMILIES):
    """Report the selected families, other open or capped families, and occupied local gateway slots."""
    installs = {}
    try:
        state = status(repo, installs=installs)
    except store.SettingsNeedSetup:
        return 'unknown (project settings need setup again: run /setup delegation)'
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return 'unknown'
    try:
        parts = []
        for family in FAMILIES:
            row = state['families'][family]
            if family not in families and not row['open'] and row['cap'] is None:
                continue
            parts.append(f"{family} {row['open']} open" +
                         (f" of cap {row['cap']}" if row['cap'] is not None else ''))
        tail = f"; {state['stale']} stale not counted" if state['stale'] else ''
        for install in busy_local_gateways(installs):
            tail += '; local gateway %s machine slot in use' % install
        return f"{state['free']} free of {state['limit']} (" + ', '.join(parts) + f"; {state['source']}{tail})"
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return 'unknown'


def positive_count(value):
    if len(value) > 64 or not re.fullmatch(r'[0-9]+', value) or int(value) < 1:
        raise argparse.ArgumentTypeError('count must be a positive integer of at most 64 digits')
    return int(value)


def minutes(value):
    if len(value) > 64 or not re.fullmatch(r'[0-9]+', value):
        raise argparse.ArgumentTypeError('minutes must be a whole number of at most 64 digits')
    return int(value)


def waiting_item(value):
    kind, _, waited = value.partition(':')
    if kind not in ('review', 'implementation'):
        raise argparse.ArgumentTypeError('waiting item must be review:<minutes> or implementation:<minutes>')
    return kind, minutes(waited)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('status', 'check-config', 'check'):
        command = commands.add_parser(name)
        command.add_argument('--repo', type=Path)
        if name == 'check':
            check = command
    check.add_argument('--family', choices=FAMILIES, required=True)
    check.add_argument('--count', type=positive_count, default=1)
    check.add_argument('--transport', choices=('cli', 'desktop'), default='cli',
                       help='use desktop for the Antigravity app slot (default: cli)')
    check.add_argument('--kind', choices=('review', 'implementation'))
    check.add_argument('--waited', type=minutes, default=0)
    check.add_argument('--waiting', type=waiting_item, action='append', default=[])
    args = parser.parse_args(argv)
    if args.command == 'check' and args.kind is None and (args.waiting or args.waited):
        parser.error('--waited and --waiting need --kind')
    try:
        if args.command == 'check-config':
            settings = config(args.repo)
            print(json.dumps({key: settings[key] for key in ('limit', 'caps', 'source', 'legacy_limits')}))
            return 0 if settings['source'] == 'project settings' else 3
        state = status(args.repo)
        if args.command == 'status':
            print(json.dumps(state))
            return 0
        available = fits(state, args.family, args.count, transport=args.transport)
        first = ahead(args.kind, args.waited, args.waiting) if available and args.kind else None
        if first:
            print(f'Parallel slots: wait (a ready {first[0]} that waited {first[1]} min goes first)')
            return 3
        print('Parallel slots: available' if available else 'Parallel slots: full')
        return 0 if available else 3
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        print('Parallel slots: unknown' if args.command == 'check' else 'unknown')
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
