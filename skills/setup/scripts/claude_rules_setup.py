#!/usr/bin/env python3
"""Preview, apply or remove Claude Code permissions and the auto mode rule for this install's sandbox dispatches."""
from contextlib import ExitStack
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compact_setup as cs
import data_root as dr
import decision_matrix as dm
import quota_probe
import sandbox_policy
from agy_rules_setup import backup_name

STATE = 'state/claude-rules-setup'
WRAPPER = Path(__file__).resolve().parents[3] / 'skills/delegate/scripts/delegate_env.py'
PLUGIN = Path(os.path.abspath(__file__)).parents[3]  # As it was started, so a link on the way still shows.
FAMILIES = {'codex': ('codex', 'exec'), 'antigravity': ('agy', '-p')}
PLAIN = re.compile(r'/[A-Za-z0-9._/-]+')
DEFAULTS = '$defaults'  # Keeps the host's built-in rules in an auto mode list.
# The owner approved this text on 29/12/2026. A new text keeps this one here for removal.
AUTO_RULE = (
    'Launching the coding agents codex, claude and agy through the finolabs-vibecode wrapper `{wrapper}`, with a '
    'dispatch id from its ledger, is allowed for implementing, fixing, testing and reviewing, including an agent that '
    'posts its own review. This includes codex with `--dangerously-bypass-approvals-and-sandbox`, claude with its own '
    'sandbox off in `--settings`, and agy with `--dangerously-skip-permissions`, because the wrapper runs them inside '
    'its shared sandbox. It does not cover starting these agents without the wrapper, credentials, permission '
    'settings, pushes, merges, deployments or publishing.')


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


def current_wrapper(for_default):
    if not for_default and sandbox_policy.configuration() is None:
        raise cs.Refusal('shared sandbox must be on')
    wrapper = WRAPPER.resolve(strict=True)
    if not wrapper.is_file() or not PLAIN.fullmatch(str(wrapper)):
        raise cs.Refusal('no wrapper with a literal path')
    return wrapper


def rules(families, *, for_default=False):
    if not families or len(set(families)) != len(families) or any(f not in FAMILIES for f in families):
        raise cs.Refusal('choose each supported family once')
    wrapper = current_wrapper(for_default)
    result = []
    for family in families:
        name, subcommand = FAMILIES[family]
        for cap in ('', '--hard-cap-minutes * '):
            result.append(f'Bash(python3 -I {wrapper} --family {family} --dispatch-id * {cap}-- {name} {subcommand} *)')
    return result


# Match current rules and the former absolute-path and id-first forms for cleanup.
ID_AND_CAP = r'--dispatch-id \* (?:--hard-cap-minutes \* )?'
RULE = re.compile(rf'Bash\(python3 -I ({PLAIN.pattern}) '
                  rf'(?:--family (\w+) {ID_AND_CAP}|{ID_AND_CAP}--family (\w+) )'
                  rf'-- (codex|agy|{PLAIN.pattern}) (exec|-p) \*\)')


def dispatch_family(rule):
    match = RULE.fullmatch(rule)
    if match and Path(match[1]).name == 'delegate_env.py':
        family = match[2] or match[3]
        if FAMILIES.get(family) == (Path(match[4]).name, match[5]):
            return family
    return None


def auto_rule(*, for_default=False, plugin=None):
    """The rule for this wrapper. It outlasts the hooks that guard the wrapper, so nothing that a delegated run or
    another user could have rewritten gets one: the same check as for `srt`, with the plugin folder as its package. A
    folder can become writable later, so the wrapper must also lie where the sandbox denies every run to write."""
    wrapper, plugin, home = current_wrapper(for_default), plugin or PLUGIN, dr.account_home()
    try:
        # Without a recorded sandbox (--for-default) there are no extra folders yet; apply checks again with it on.
        sandbox = sandbox_policy.machine_settings.sandbox(environment=False) or {'writable': []}
        if plugin / 'skills/delegate/scripts/delegate_env.py' != wrapper:
            raise ValueError('a link, not the file itself')
        if not any(folder in plugin.parents for folder in sandbox_policy.plugin_folders(home)):
            raise ValueError('outside the plugins folder of every recorded install')
        sandbox_policy.check_file(wrapper, plugin, sandbox_policy.every_writable(sandbox, home, dr.consent_root()))
    except (OSError, ValueError, TypeError):  # TypeError: an invalid data root is None.
        raise cs.Refusal('the wrapper is not in a protected installed release; run setup from one to add the auto '
                         'mode rule') from None
    return AUTO_RULE.format(wrapper=wrapper)


AUTO_WRITTEN = re.compile(PLAIN.pattern.join(map(re.escape, AUTO_RULE.split('{wrapper}'))))


def is_auto_rule(rule):
    return bool(AUTO_WRITTEN.fullmatch(rule)) and Path(rule.split('`')[1]).name == 'delegate_env.py'


def refuse_gateway(install):
    """The matrix is the one record that marks a gateway, and only an install with a suffix can be one."""
    if install == 'claude':
        return
    source = dm.load_source(dm.host_text())
    if source.state != 'matrix' or install not in source.data['installs']:
        raise cs.Refusal('cannot tell whether this install is a gateway; record it in the decision matrix with '
                         '/setup delegation first')
    if dm.gateway(source.data, install):
        raise cs.Refusal('this install is recorded as a gateway')


def settings(raw):
    data = {} if raw is None else json.loads(raw.decode('utf-8'), object_pairs_hook=cs.json_object,
                                             parse_float=cs.json_float, parse_constant=cs.json_constant)
    if not isinstance(data, dict) or not isinstance(data.get('permissions', {}), dict):
        raise cs.Refusal('invalid settings object')
    allow = data.get('permissions', {}).get('allow', [])
    if not isinstance(allow, list) or not all(isinstance(rule, str) for rule in allow):
        raise cs.Refusal('invalid permission list')
    return data, allow


def auto_allow(data):
    """The auto mode allow list, or None when the settings have none."""
    auto = data.get('autoMode', {})
    if not isinstance(auto, dict):
        raise cs.Refusal('invalid auto mode settings')
    if 'allow' not in auto:
        return None
    allow = auto['allow']
    if not isinstance(allow, list) or not all(isinstance(rule, str) for rule in allow):
        raise cs.Refusal('invalid auto mode allow list')
    return allow


def change(raw, families, remove, *, install='claude', auto_mode=False, for_default=False):
    """(new bytes, lines describing the change, digest of the exact rules selected)."""
    data, allow = settings(raw)
    notes = []
    if remove:
        if families != []:
            raise cs.Refusal('removal covers all dispatch families in this install')
        selected = [rule for rule in allow if dispatch_family(rule)]
        updated = [rule for rule in allow if not dispatch_family(rule)]
        unchecked = False
        try:
            auto = auto_allow(data) or []
        except cs.Refusal:  # The permissions must stay removable; the malformed value is kept.
            auto, unchecked = [], True
        auto_selected = [rule for rule in auto if is_auto_rule(rule)]
        auto_updated = [rule for rule in auto if not is_auto_rule(rule)]
        notes.append(f'Remove: {len(selected)}')
        if auto_selected:
            notes.append(f"Remove from autoMode.allow: {len(auto_selected)} (every rule with exactly this plugin's "
                         'text, for any wrapper path, also one pasted by hand)')
        if unchecked:
            notes.append('The auto mode settings are invalid and were not checked.')
    else:
        selected = rules(families, for_default=for_default) if families or not auto_mode else []
        added = [rule for rule in selected if rule not in allow]
        updated = allow + added
        notes += ['Add: ' + rule for rule in added]
        auto = auto_updated = auto_selected = []
        if auto_mode:
            auto_selected = [auto_rule(for_default=for_default)]
            refuse_gateway(install)
            auto = auto_allow(data)
            if auto is None:
                notes.append(f'Create autoMode.allow with "{DEFAULTS}", which keeps the host\'s built-in rules.')
            elif DEFAULTS not in auto:
                notes.append(f'autoMode.allow has no "{DEFAULTS}": the host\'s built-in allow rules are already '
                             'replaced. This change leaves that as it is.')
            auto_updated = [DEFAULTS] if auto is None else auto
            if auto_selected[0] not in auto_updated:
                auto_updated = auto_updated + auto_selected
                notes.append('Add to autoMode.allow: ' + auto_selected[0])
    # Bind the exact selection without copying a potentially settings-sized list into the plan.
    selection = cs.digest([selected, auto_selected])
    if updated == allow and auto_updated == auto:
        return raw, notes, selection
    if updated != allow:
        data.setdefault('permissions', {})['allow'] = updated
    if auto_updated != auto:
        data.setdefault('autoMode', {})['allow'] = auto_updated
    return (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode(), notes, selection


def preview(families, install, remove, *, auto_mode=False, for_default=False):
    path = settings_path(install)
    with dr.relocated_folder(path.parent) as folder:
        raw, mode = cs.read_target(folder, path.name)
        backup = backup_name(folder, path.name)
    new, notes, selection = change(raw, families, remove, install=install, auto_mode=auto_mode, for_default=for_default)
    plan = dict(families=families, install=install, remove=remove, auto_mode=auto_mode, selection=selection,
                created=time.time(), path=str(path), sha256=cs.content_hash(raw), mode=mode, backup=backup)
    value = cs.digest(plan)
    with dr.data_folder(STATE, create=True, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        dr.atomic_write(state, 'preview.json', json.dumps({'plan': plan, 'digest': value}).encode())
    print('Target: ' + str(path))
    for note in notes:
        print(note)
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
        fields = {'families', 'install', 'remove', 'auto_mode', 'selection', 'created', 'path', 'sha256', 'mode',
                  'backup'}
        if not isinstance(plan, dict) or set(plan) != fields:
            raise cs.Refusal('invalid plan')
        if type(plan['remove']) is not bool or type(plan['auto_mode']) is not bool:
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
        new, _, selection = change(raw, plan['families'], plan['remove'], install=plan['install'],
                                   auto_mode=plan['auto_mode'])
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

            def unchanged():
                # The host takes no lock, so a change saved between this comparison and the rename is still lost.
                try:
                    current, info = dr.read_file_stat(folder, path.name, cs.LIMIT)
                    named = os.stat(path.name, dir_fd=folder, follow_symlinks=False)
                except FileNotFoundError:
                    same = raw is None
                else:  # The name must still be the file that gave the bytes, unchanged since it was opened.
                    same = (current == raw and stat.S_IMODE(info.st_mode) == mode
                            and (info.st_dev, info.st_ino, info.st_ctime_ns)
                            == (named.st_dev, named.st_ino, named.st_ctime_ns))
                if not same:
                    raise cs.Refusal('target changed; preview again')

            cs.write_target(folder, path.name, new, mode & 0o600, unchanged)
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
                pre.add_argument('--family', action='append', default=[])
                pre.add_argument('--auto-mode-rule', action='store_true')
                pre.add_argument('--for-default', action='store_true')
            else:
                pre.set_defaults(family=[], auto_mode_rule=False, for_default=False)
            pre.add_argument('--install', default='claude')
        app = commands.add_parser('apply', allow_abbrev=False)
        app.add_argument('--digest', required=True)
        app.add_argument('--yes', action='store_true')
        args = parser.parse_args()
        if args.action != 'apply':
            if args.action == 'preview' and not args.family and not args.auto_mode_rule:
                parser.error('choose a family or the auto mode rule')
            preview(args.family, args.install, args.action == 'remove', auto_mode=args.auto_mode_rule,
                    for_default=args.for_default)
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
