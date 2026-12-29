#!/usr/bin/env python3
"""Preview, apply, check or remove the opt-in shared sandbox (docs/specs/shared-sandbox.md part I).

`preview --on` checks the `srt` it finds (or `--srt`) and the Antigravity desktop command, runs `srt` for its version
and one dry run per install, shows the `## Sandbox` section and the policy for the current repository, and
stores a plan with a digest. `preview --remove` shows the section going away. `apply --digest <hex> --yes` writes the
stored plan to canonical host.md and keeps a backup. `check` reports the recorded setup and repeats the dry runs. The
path rules are `sandbox_policy.py`'s, the ones every run applies. It never installs `srt`.
"""
import datetime
import difflib
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compact_setup as common
import data_root as dr
import settings_writer as writer
import load_guard_config
import quota_probe
import run_env
import sandbox_policy as sp

Refusal = common.Refusal
STATE = 'state/sandbox-setup'
PACKAGE = '@anthropic-ai/sandbox-runtime'
TESTED = '0.0.83'  # the version the spec read; a newer one works when its dry run passes
COMMANDS = {'claude': 'claude', 'codex': 'codex', 'antigravity': 'agy'}
NAMES = {'claude': 'Claude Code', 'codex': 'Codex', 'antigravity': 'Antigravity CLI'}
LINKED = 'its config.toml is a link the sandbox cannot read, so every run would fail'
PLAN = {'on', 'created', 'root', 'sha256', 'mode', 'backup', 'section'}
ADVICE = f'''Install srt yourself; setup never does. Give it a folder of its own outside every git work tree: npm's global folder
is often an nvm clone or Homebrew's, and both are refused.
  npm install --prefix "$HOME/.local/opt/sandbox-runtime-{TESTED}" --save-exact {PACKAGE}@{TESTED}
Then preview again with:
  --srt "$HOME/.local/opt/sandbox-runtime-{TESTED}/node_modules/{PACKAGE}/dist/cli.js"
srt needs Node 22.12 or later and starts the first `node` on PATH, so that one must be outside every git work tree
too: not nvm's. Homebrew's is accepted.'''


def checked_root(on=True):
    root = dr.consent_root()
    if root is None:
        raise Refusal('invalid data root')
    if on and sys.platform not in sp.PLATFORMS:
        raise Refusal('the shared sandbox is offered on macOS only; on Linux every covered run would be refused')
    return root


def find_srt(given, settings, env):
    """The path to record: the one named, as it is, or the target of the `srt` on PATH."""
    path = given
    if path is None:
        found = shutil.which('srt', path=env.get('PATH', ''))
        if found is None or not os.path.isabs(found):
            raise Refusal('srt: not found on PATH\n' + ADVICE)
        path = os.path.realpath(found)
    try:
        [path] = sp.folders(path)
        sp.check_srt(Path(path), sp.every_writable(settings, dr.account_home(), checked_root()), env.get('PATH', ''))
    except FileNotFoundError:
        raise Refusal('srt: no such file\n' + ADVICE) from None
    except (OSError, ValueError) as error:
        target = os.path.realpath(path)
        hint = f'; pass its target, {target}' if target != path and os.path.isabs(path) else ''
        raise Refusal(f'srt: {reason(error)}{hint}\n' + ADVICE) from None
    return Path(path)


def reason(error):
    """A fixed message of the path rules; anything an operating system call reports stays out of the terminal."""
    if isinstance(error, sp.git_metadata.NoCheckout):
        return 'this folder is not in a git repository'
    if isinstance(error, FileNotFoundError):
        return 'a folder or program it needs is missing'
    if isinstance(error, (OSError, UnicodeError)) or not str(error):
        return 'a path could not be read safely'
    return str(error)


def version_of(srt, env):
    try:
        result = sp.probe(str(srt), ['--version'], env)
    except (OSError, sp.subprocess.SubprocessError):
        result = None
    version = result.stdout.decode('ascii', 'replace').strip() if result is not None and not result.returncode else ''
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?', version):
        raise Refusal('srt: it does not report a version when run\n' + ADVICE)
    return version


def desktop_paths(script, node, env):
    """The exact command that may start outside the sandbox, or none."""
    if script is None:
        if node is not None:
            raise Refusal('--desktop-node needs --desktop-script')
        return []
    if node is None:
        found = shutil.which('node', path=env.get('PATH', ''))
        if found is None or not os.path.isabs(found):
            raise Refusal('Antigravity desktop: node was not found on PATH')
        node = os.path.realpath(found)
    return [node, script]


def check_writable(settings):
    """Every run of this release is denied the `plugins` folders, but an older release that is still loaded reads the
    same settings without that denial, so a grant that overlaps one is never recorded."""
    plugins = sp.plugin_folders(dr.account_home())
    if any(sp.inside(folder, item) or sp.inside(item, folder) for folder in settings['writable'] for item in plugins):
        raise Refusal('--extra-writable cannot contain, be or lie in the plugins folder of a recorded Claude Code install: '
                      'an older loaded release would let a run change the plugin there')


def section(settings):
    lines = [sp.SECTION, '', f'- Shared sandbox: on ({datetime.date.today().isoformat()})',
             f'- srt: {settings["srt"]}, version {settings["version"]}', '- Network: ' + ', '.join(settings['hosts'])]
    for name, key in (('Extra writable', 'writable'), ('Extra read-denied', 'read_denied'),
                      ('Antigravity desktop', 'desktop')):
        if settings[key]:
            lines.append(f'- {name}: ' + ', '.join(settings[key]))
    return lines


def host_change(raw, new):
    """host.md with its one active `## Sandbox` section replaced by `new` lines, or taken out when `new` is empty.
    The section is found by the reader every run uses, so an example in a fence or a comment is never touched."""
    text = raw.decode() if raw is not None else ''
    try:
        heading, entries = load_guard_config.heavy_jobs(text, sp.SECTION)
    except ValueError:
        raise Refusal('host.md has two Sandbox sections or an unclosed example; fix it by hand first') from None
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines(keepends=True)
    if heading is None:
        if not new:
            return raw
        if text and not text.endswith(newline * 2):
            lines.append(newline if text.endswith(newline) else newline * 2)
        lines += [line + newline for line in new]
    else:
        gone = {heading, *entries}
        after = any(index not in gone for index in range(heading, len(lines)))
        block = [line + newline for line in new] + ([newline] if new and after else [])
        lines = lines[:heading] + block + [line for index, line in enumerate(lines)
                                           if index > heading and index not in gone]
    result = ''.join(lines).encode()
    if len(result) > load_guard_config.LIMIT:
        raise Refusal('host file too large')
    if sp.reading(result.decode()) != (sp.reading('\n'.join(new)) if new else None):
        raise Refusal('host.md would not read back as shown')
    return result


def installs(env):
    """{(family, its name in the output): command} for each default command on PATH and each install the quota config
    records under a name of its own."""
    found = {(family, NAMES[family]): command for family, command in COMMANDS.items()
             if shutil.which(command, path=env.get('PATH', ''))}
    for family, entry in quota_probe.canonical_config(inventory=True).items():
        if family in ('claude', 'codex'):
            found.update({(family, f'{NAMES[family]} {label}'): family + label
                          for label, folder in entry['configs'].items() if label != 'default' and folder})
    return found


def trial(family, command, settings, env):
    """(the policy a run of this install would get here, None or `LINKED`), or (None, why such a run would be refused).
    Runs `srt --version` and the policy around `true`; the policy file is removed."""
    run = sp.Run()
    try:
        run.start(family, [command], env, settings)
        body = json.loads(json.dumps(run.policy).replace(run.temporary.name, 'fnl-run-<random>'))
        return body, LINKED if sp.hidden_config(family, run.config, run.policy) else None
    except (OSError, ValueError, sp.subprocess.SubprocessError) as error:
        return None, reason(error)
    finally:
        run.close()


def trials(settings, env):
    return {install: trial(install[0], command, settings, env) for install, command in installs(env).items()}


def family_lines(results):
    lines = []
    for family in COMMANDS:
        real = f'; real run: {sp.RECORDED_RUNS.get(family, "unverified")}'
        own = [f'{name}: ' + ('dry run passed' if problem is None else problem if problem == LINKED else
                              f'every run would be refused: {problem}') + real
               for (item, name), (_, problem) in results.items() if item == family]
        lines += own or [f'{NAMES[family]}: no dry run{real}']
    return lines


def show_policy(results):
    """What all installs share once, then what each adds."""
    bodies = {name: body for (_, name), (body, _) in results.items() if body is not None}
    groups = (('May write', 'filesystem', 'allowWrite'), ('May never write', 'filesystem', 'denyWrite'),
              ('May not read', 'filesystem', 'denyRead'),
              ('May read all the same, inside those', 'filesystem', 'allowRead'), ('May connect to', 'network', 'allowedDomains'),
              ('May never connect to', 'network', 'deniedDomains'))
    for title, part, key in groups:
        values = {name: body[part][key] for name, body in bodies.items()}
        if not any(values.values()):
            continue
        shared = [item for item in next(iter(values.values())) if all(item in found for found in values.values())]
        print(f'{title}:')
        for item in shared:
            print('  ' + item)
        for name, found in values.items():
            for item in found:
                if item not in shared:
                    print(f'  {item} ({name})')


def area_edit(lines):
    return lambda _: writer.section_value("sandbox", "\n".join(lines)) if lines else {"enabled": False}


def preview(args):
    root, env = checked_root(args.on), run_env.environment()
    if args.on:
        for host in args.network:
            if not sp.HOST.fullmatch(host) or host in sp.PUSH_HOSTS:
                raise Refusal('--network takes one literal host name; to let runs push, use --push')
        settings = {'hosts': list(dict.fromkeys((sp.API_HOST, *args.network, *[sp.PUSH_HOST] * args.push))), 'writable': args.extra_writable,
                    'read_denied': args.extra_read_denied,
                    'desktop': desktop_paths(args.desktop_script, args.desktop_node, env)}
        try:
            for folder in (*settings['writable'], *settings['read_denied']):
                if sp.folders(folder) != [folder]:
                    raise ValueError
        except ValueError:
            raise Refusal('--extra-writable and --extra-read-denied take one literal absolute folder each') from None
        check_writable(settings)
        settings['srt'] = find_srt(args.srt, settings, env)
        check_desktop(settings, root, env)
        settings['version'] = version_of(settings['srt'], env)
        results = trials(settings, env)
        if not results:
            raise Refusal('no claude, codex or agy command is on PATH')
        if all(body is None for body, _ in results.values()):
            raise Refusal('no agent passed its dry run\n' + '\n'.join(family_lines(results)))
    new = section(settings) if args.on else []
    if args.on and sp.reading('\n'.join(new)) != settings:
        raise Refusal('host.md would not read back as shown')
    raw, mode, backup = read_host()
    host_digest = common.content_hash(raw)
    update = writer.feature_preview(root, 'sandbox', area_edit(new))
    if update:
        raw, result = writer.encode(update.before.get("sandbox")), writer.encode(update.after["sandbox"])
    else:
        result = host_change(raw, new)
    plan = {'on': args.on, 'created': time.time(), 'root': str(root), 'sha256': host_digest,
            'mode': mode, 'backup': backup, 'section': new}
    plan['settings_token'] = update.token if update else None
    value = common.digest(plan)
    with dr.data_folder(STATE, create=True, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)  # never under an apply that is writing the last preview
        dr.atomic_write(state, 'preview.json', json.dumps({'plan': plan, 'digest': value}).encode())
    if args.on:
        print(f'srt: {settings["srt"]}\nsrt version: {settings["version"]}')
        if settings['desktop']:
            print('Antigravity desktop, the one command that may start outside the sandbox, with nothing before it:')
            print('  ' + '\n  '.join(settings['desktop']))
        else:
            print('Antigravity desktop: none, so every desktop run is refused while the sandbox is on')
        print('\n'.join(family_lines(results)))
        print('\nPolicy for this repository:')
        show_policy(results)
        print('\nWhile it is on, a Codex, Claude Code or Antigravity command-line run started by delegate_env.py runs '
              'inside this policy or is refused; it never starts without it. FNL_SHARED_SANDBOX=off turns it off.')
    else:
        print('Claude Code dispatch permissions and the auto mode rule remain in each install until removed. '
              'Preview their removal with claude_rules_setup.py remove for each install that has them.')
    print('\nTarget: ' + str(root / ('settings.json' if update else 'host.md')))
    if result == raw:
        print('No difference.')
    else:
        print(''.join(line if line.endswith('\n') else line + '\n' for line in difflib.unified_diff(
            (raw or b'').decode().splitlines(), result.decode().splitlines(), 'before', 'after', n=0, lineterm='')), end='')
        if (update.old_file if update else raw) is not None:
            print('Backup: ' + str(root / (writer.BACKUPS if update else backup)))
    print('Digest: ' + value)
    print('The preview expires in 60 minutes; host.md is unchanged.')


def check_desktop(settings, root, env):
    if not settings['desktop']:
        return
    try:
        sp.folders(', '.join(settings['desktop']))
        if [Path(item).name for item in settings['desktop']] != ['node', 'desktop.mjs']:
            raise ValueError('only `node` with agybird\'s `desktop.mjs` can be recorded')
        sp.check_desktop(settings['desktop'], sp.every_writable(settings, dr.account_home(), root), env.get('PATH', ''))
    except (OSError, ValueError) as error:
        raise Refusal('Antigravity desktop: ' + reason(error)) from None


def read_host():
    try:
        with dr.root_folder() as folder:
            return (*common.read_target(folder, 'host.md'), common.backup_name(folder, 'host.md'))
    except FileNotFoundError:
        return None, 0o600, 'host.md.bak'


def apply(value, yes):
    if not yes or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise Refusal('clear yes and full 64-hex preview digest required')
    with dr.data_folder(STATE, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = json.loads(common.read_plan(state))
        plan = saved['plan']
        if saved['digest'] != value or common.digest(plan) != value or set(plan) - {"settings_token"} != PLAN:
            raise Refusal('digest mismatch; preview again')
        root = checked_root(plan['on'])
        if plan['root'] != str(root):
            raise Refusal('data root changed; preview again')
        if not 0 <= time.time() - plan['created'] <= 3600:
            raise Refusal('preview expired; preview again')
        if plan['on']:
            # The same checks again: an hour may have passed, and the yes was for this srt and this command.
            settings = sp.reading('\n'.join(plan['section']))
            if settings is None:
                raise Refusal('invalid plan')
            env = run_env.environment()
            find_srt(str(settings['srt']), settings, env)
            if version_of(settings['srt'], env) != settings['version']:
                raise Refusal('srt changed its version; preview again')
            check_desktop(settings, root, env)
        with dr.root_folder(create=True) as folder:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if plan['on']:
                check_writable(settings)  # under the lock: an install may have been recorded since the preview
            raw, mode = common.read_target(folder, 'host.md')
            if common.content_hash(raw) != plan['sha256'] or mode != plan['mode']:
                raise Refusal('host.md changed; preview again')
            approvals = ["sandbox.enabled"] if plan["on"] else []
            if plan["on"] and sp.PUSH_HOST in settings["hosts"]:
                approvals.append("sandbox.network.github.com")
            update = writer.feature_apply(folder, root, "sandbox", area_edit(plan["section"]),
                                          plan.get("settings_token"), approvals)
            if update:
                writer.publish(folder, update)
            elif (result := host_change(raw, plan['section'])) != raw:
                if raw is not None:
                    fd = os.open(plan['backup'], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                                 dir_fd=folder)
                    with os.fdopen(fd, 'wb') as stream:
                        stream.write(raw)
                        stream.flush()
                        os.fsync(stream.fileno())
                common.write_target(folder, 'host.md', result, mode)
        os.unlink('preview.json', dir_fd=state)
    print('Shared sandbox on.' if plan['on'] else 'Shared sandbox section removed; srt stays installed.')


def check():
    """0 when off, or when every install found passes; 1 when some run would be refused or could not read its config."""
    snap = writer.settings.load(canonical_only=True)
    if sp.switched_off():
        print('shared sandbox: off (FNL_SHARED_SANDBOX=off)')
        return 0
    settings = writer.settings.sandbox(snap)
    if settings is None:
        invalid = writer.settings.sandbox_malformed(snap) if snap.source is None else snap.source in ("invalid", "unsupported")
        print('shared sandbox: off' + ('; the Sandbox section in host.md is not valid, so runs start without it'
                                       if invalid and snap.source is None else '; settings refused' if invalid else ''))
        return int(invalid)
    root, env = checked_root(), run_env.environment()
    print('shared sandbox: on')
    try:
        find_srt(str(settings['srt']), settings, env)
        version = version_of(settings['srt'], env)
    except Refusal as error:
        print('\n'.join([str(error), *family_lines({})]) + '\nEvery covered run is refused until /setup delegation records a working srt.')
        return 1
    print(f'srt: {settings["srt"]}, version {version}' + ('' if version == settings['version'] else
          f'; recorded {settings["version"]}, so every covered run is refused until /setup delegation records it again'))
    results = trials(settings, env)
    print('\n'.join(family_lines(results)))
    if not results:
        print('No agent command is on PATH, so no policy was tried.')
    failed = version != settings['version'] or not results or any(problem is not None for _, problem in results.values())
    try:
        check_desktop(settings, root, env)
        print('Antigravity desktop: ' + ('the confirmed command may start outside the sandbox' if settings['desktop'] else
                                         'none recorded, so desktop runs are refused'))
    except Refusal as error:
        print(f'{error}, so desktop runs are refused until /setup delegation records it again')
        failed = True
    return int(failed)


def main(argv=None):
    parser = common.Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='action', required=True)
    pre = commands.add_parser('preview', allow_abbrev=False)
    choice = pre.add_mutually_exclusive_group(required=True)
    choice.add_argument('--on', action='store_true')
    choice.add_argument('--remove', action='store_true')
    pre.add_argument('--push', action='store_true')
    pre.add_argument('--srt')
    pre.add_argument('--desktop-script')
    pre.add_argument('--desktop-node')
    for name in ('--network', '--extra-writable', '--extra-read-denied'):
        pre.add_argument(name, action='append', default=[])
    app = commands.add_parser('apply', allow_abbrev=False)
    app.add_argument('--digest', required=True)
    app.add_argument('--yes', action='store_true')
    commands.add_parser('check', allow_abbrev=False)
    try:
        args = parser.parse_args(argv)
        if args.action == 'check':
            return check()
        preview(args) if args.action == 'preview' else apply(args.digest, args.yes)
        return 0
    except Refusal as error:
        print('Shared sandbox setup refused: ' + str(error), file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(writer.diagnostic(error) or 'Shared sandbox setup refused: unsafe, unreadable or invalid file or plan', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
