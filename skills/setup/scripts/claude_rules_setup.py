#!/usr/bin/env python3
"""Preview, apply or remove Claude Code permissions for this install's sandbox dispatches."""
from contextlib import ExitStack
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compact_setup as cs
import data_root as dr
import quota_probe
import sandbox_policy
from agy_rules_setup import backup_name

STATE = 'state/claude-rules-setup'
WRAPPER = Path(__file__).resolve().parents[3] / 'skills/delegate/scripts/delegate_env.py'
FAMILIES = {'codex': ('codex', 'exec'), 'antigravity': ('agy', '-p')}
PLAIN = re.compile(r'/[A-Za-z0-9._/-]+')


def settings_path(install):
    if install == 'claude':
        return dr.account_home() / '.claude/settings.json'
    if not re.fullmatch(r'claude[a-z0-9]+', install):
        raise cs.Refusal('choose a listed Claude install')
    entry = quota_probe.canonical_config(inventory=True, strict=True).get('claude', {})
    labels = set(entry.get('configs', {})).intersection((install[len('claude'):], install))
    if len(labels) != 1:
        raise cs.Refusal('choose a listed Claude install')
    folder = quota_probe.install_folder('claude', entry, labels.pop())
    if folder is None:
        raise cs.Refusal('choose a listed Claude install')
    return Path(folder) / 'settings.json'


def rules(families):
    if not families or len(set(families)) != len(families) or any(f not in FAMILIES for f in families):
        raise cs.Refusal('choose each supported family once')
    if sandbox_policy.configuration() is None:
        raise cs.Refusal('shared sandbox must be on')
    wrapper = WRAPPER.resolve(strict=True)
    if not wrapper.is_file() or not PLAIN.fullmatch(str(wrapper)):
        raise cs.Refusal('no wrapper with a literal path')
    config = quota_probe.canonical_config(strict=True)
    result = []
    for family in families:
        name, subcommand = FAMILIES[family]
        entry = config.get(name, {})
        path = entry.get('executable', '')
        if (not PLAIN.fullmatch(path) or Path(path).name != name or not Path(path).is_file()
                or not os.access(path, os.X_OK) or str(Path(path).resolve(strict=True)) != entry.get('resolved')):
            raise cs.Refusal('no confirmed executable with a literal path')
        for cap in ('', '--hard-cap-minutes * '):
            result.append(f'Bash(python3 -I {wrapper} --family {family} --dispatch-id * {cap}-- {path} {subcommand} *)')
    return result


# Match only forms setup can emit, including the former id-first spelling for cleanup.
ID_AND_CAP = r'--dispatch-id \* (?:--hard-cap-minutes \* )?'
RULE = re.compile(rf'Bash\(python3 -I ({PLAIN.pattern}) '
                  rf'(?:--family (\w+) {ID_AND_CAP}|{ID_AND_CAP}--family (\w+) )'
                  rf'-- ({PLAIN.pattern}) (exec|-p) \*\)')


def dispatch_family(rule):
    match = RULE.fullmatch(rule)
    if match and Path(match[1]).name == 'delegate_env.py':
        family = match[2] or match[3]
        if FAMILIES.get(family) == (Path(match[4]).name, match[5]):
            return family
    return None


def settings(raw):
    data = {} if raw is None else json.loads(raw.decode('utf-8'), object_pairs_hook=cs.json_object,
                                             parse_float=cs.json_float, parse_constant=cs.json_constant)
    if not isinstance(data, dict) or not isinstance(data.setdefault('permissions', {}), dict):
        raise cs.Refusal('invalid settings object')
    allow = data['permissions'].setdefault('allow', [])
    if not isinstance(allow, list) or not all(isinstance(rule, str) for rule in allow):
        raise cs.Refusal('invalid permission list')
    return data, allow


def change(raw, families, remove):
    data, allow = settings(raw)
    if remove:
        if families != []:
            raise cs.Refusal('removal covers all dispatch families in this install')
        selected = [rule for rule in allow if dispatch_family(rule)]
        added, removed = [], len(selected)
        removing = set(selected)
        updated = [rule for rule in allow if rule not in removing]
    else:
        selected = rules(families)
        added = [rule for rule in selected if rule not in allow]
        removed = 0
        updated = allow + added
    # Bind the exact selection without copying a potentially settings-sized list into the plan.
    selection = cs.digest(selected)
    if not added and not removed:
        return raw, added, removed, selection
    data['permissions']['allow'] = updated
    return (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode(), added, removed, selection


def preview(families, install, remove):
    path = settings_path(install)
    with dr.relocated_folder(path.parent) as folder:
        raw, mode = cs.read_target(folder, path.name)
        backup = backup_name(folder, path.name)
    new, added, removed, selection = change(raw, families, remove)
    plan = dict(families=families, install=install, remove=remove, selection=selection, created=time.time(),
                path=str(path), sha256=cs.content_hash(raw), mode=mode, backup=backup)
    value = cs.digest(plan)
    with dr.data_folder(STATE, create=True, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        dr.atomic_write(state, 'preview.json', json.dumps({'plan': plan, 'digest': value}).encode())
    print('Target: ' + str(path))
    for rule in added:
        print('Add: ' + rule)
    if remove:
        print(f'Remove: {removed}')
    if new == raw:
        print('No change.')
    else:
        print('Backup: ' + str(path.parent / backup) if raw is not None else 'Backup: none (new file)')
    print('Digest: ' + value)


def apply(value, yes):
    if not yes or not isinstance(value, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', value):
        raise cs.Refusal('clear yes and full 64-hex preview digest required')
    value = value.lower()
    with ExitStack() as stack:
        state = stack.enter_context(dr.data_folder(STATE, private=True))
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = json.loads(cs.read_plan(state))
        if (not isinstance(saved, dict) or set(saved) != {'plan', 'digest'}
                or saved['digest'] != value or cs.digest(saved['plan']) != value):
            raise cs.Refusal('digest mismatch; preview again')
        plan = saved['plan']
        fields = {'families', 'install', 'remove', 'selection', 'created', 'path', 'sha256', 'mode', 'backup'}
        if not isinstance(plan, dict) or set(plan) != fields:
            raise cs.Refusal('invalid plan')
        if type(plan['remove']) is not bool:
            raise cs.Refusal('rules changed; preview again')
        if type(plan['created']) not in (int, float) or not 0 <= time.time() - plan['created'] <= 3600:
            raise cs.Refusal('preview expired; preview again')
        path = settings_path(plan['install'])
        if plan['path'] != str(path):
            raise cs.Refusal('invalid target path; preview again')
        folder = stack.enter_context(dr.relocated_folder(path.parent))
        raw, mode = cs.read_target(folder, path.name)
        if cs.content_hash(raw) != plan['sha256'] or mode != plan['mode']:
            raise cs.Refusal('target changed; preview again')
        if not re.fullmatch(re.escape(path.name) + r'\.bak-[0-9]{8}-[0-9]{6}-[1-9][0-9]*', plan['backup']):
            raise cs.Refusal('invalid backup name')
        new, _, _, selection = change(raw, plan['families'], plan['remove'])
        if selection != plan['selection']:
            raise cs.Refusal('rules changed; preview again')
        if new != raw:
            if raw is not None:
                fd = os.open(plan['backup'], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
                with os.fdopen(fd, 'wb') as stream:
                    os.fchmod(stream.fileno(), mode & 0o600)
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
            cs.write_target(folder, path.name, new, mode & 0o600)
        os.unlink('preview.json', dir_fd=state)
        os.fsync(state)
    print('Claude dispatch rules saved.' if new != raw else 'No change.')


def main():
    try:
        parser = cs.Parser(description=__doc__, allow_abbrev=False)
        commands = parser.add_subparsers(dest='action', required=True)
        for action in ('preview', 'remove'):
            pre = commands.add_parser(action, allow_abbrev=False)
            if action == 'preview':
                pre.add_argument('--family', action='append', required=True)
            else:
                pre.set_defaults(family=[])
            pre.add_argument('--install', default='claude')
        app = commands.add_parser('apply', allow_abbrev=False)
        app.add_argument('--digest', required=True)
        app.add_argument('--yes', action='store_true')
        args = parser.parse_args()
        if args.action != 'apply':
            preview(args.family, args.install, args.action == 'remove')
        else:
            apply(args.digest, args.yes)
        return 0
    except cs.Refusal as error:
        print('Claude rule setup refused: ' + str(error), file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError, RecursionError):
        print('Claude rule setup refused: unsafe, unreadable or invalid file or plan', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
