#!/usr/bin/env python3
"""Detect, preview and apply one repository's check list and local-receipt mode in its own
`checks.json` in the main checkout's project data folder with an approved digest in the private state folder, install
or remove the optional git pre-push hook, and write one cheaper CI workflow file from the stored list
(`ci preview|apply`, never committed or pushed). `auto` saves a list without a preview while `checks.automatic` is on,
and only when no saved command is lost or changed and each new one is declared as on the default branch of `origin`.
Never read or write the host config for checks; make no network call.

A check is a short name and a JSON argument array, never a shell string. A check that names test modules
(`<python> -m unittest <module>...`) is saved light by default (`"heavy": false`). `checks.py` sends every check
through `heavy_run.py`, which enforces the machine-wide heavy-job lock. `--light NAME` and `--heavy NAME`
override the default per check, and the preview shows the result before the approval. Only this script writes the
check file and its approval. Detection runs no command. The list and the mode run only fixed local git queries, for the
repository's root commits, which bind an approval to it, and for `auto` also its index and `origin`'s default branch;
the hook commands run only fixed git queries, with no shell, to find where git reads hooks.
"""
try:
    import fcntl
except ImportError:
    raise ImportError("finolabs-vibecode needs POSIX file APIs (pwd, fcntl) and supports macOS and Linux; on Windows run it under WSL.") from None
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root as dr
import checks_list as cl
import compact_setup as cs
import project_progress as pp
import run_env
import setup_features as sf

CAP = sf.CAP
STATE = 'state/checks-setup'
HOOK_STATE = 'state/checks-hook'
NAME, CODE = cl.NAME, cl.CODE
MAX_CHECKS, MAX_ARGV = cl.MAX_CHECKS, cl.MAX_ARGV
PLAN_KEYS = {'action', 'code', 'repo', 'main', 'common', 'content', 'previous', 'backup', 'exclude', 'add_exclude',
             'root', 'created'}
ACTIONS = ('save', 'mode', 'remove')
EXCLUDE_LINE = b'.finolabs/\n'
EXCLUDE_FORMS = {'.finolabs/', '.finolabs', '/.finolabs/', '/.finolabs', '.finolabs/*', '/.finolabs/*'}
APPROVAL_NOTICE = ("Apply records the SHA-256 of these exact bytes as approved in your private state folder. A file "
                   "that differs from it (edited by hand, committed or checked out on a branch) or has no approval "
                   "reads as unset: nothing runs and the local receipt is off until it is saved again.")
HOOK_KEYS = {'action', 'repo', 'hooks', 'content', 'existing', 'ours', 'backup', 'root', 'created'}
HOOK_MARK = '# fnl-checks pre-push hook'  # kept: hooks installed before 0.2.5 carry it
HOOK_LIMIT = 65536
SAFE_PATH = re.compile(r'/[A-Za-z0-9/._+@ -]{1,1023}')  # no quote, so the path is safe inside single quotes
REF = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/@{}^~-]{0,199}')
RECEIPT_NOTICE = ("A passing checks.py run of the whole list (never from a --changed run), on a clean working tree whose head "
                  "did not move, writes a receipt in the private state folder; merge_check.py then accepts it in place of "
                  "missing or failing hosted checks, only for that head and this exact list.\n"
                  "With --baseline <base sha>, eligible failures with the same exit code on the clean base can "
                  "count as failed before. The receipt then also needs that base to match.\n"
                  "What could go wrong: the receipt is self-reported. It proves only that this machine ran the list at that "
                  "head, on this operating system, and it gives a reviewer nothing they can check. It is meant for a "
                  "repository one person works on.")
SOURCE_LIMIT = 256 * 1024
MAX_WORKFLOWS = 50
MAX_TEST_FILES = 20
MAX_EVIDENCE = 200
EVIDENCE_WIDTH = 120
CI_HEADING = 'found in CI, add with --check if you want it'
PREVIEW_NOTICE = ("Review every array before you approve. These commands run the repository's own code, as cloud CI does; nothing runs now.\nThe refusal of shells, launchers and inline code is a best-effort guard, not a sandbox: an allowed program can still start a shell.\nWhat holds: the plugin never runs an array through a shell itself, and a repository cannot change the stored list: only the bytes you approve here count.")
PACKAGE_SCRIPTS = ('lint', 'test', 'typecheck', 'build')
MAKE_TARGETS = ('test', 'lint', 'check')
# A manifest whose ecosystem has one standard test command. Any other language is declared with --check.
TEST_COMMANDS = (
    ('go.mod', 'go-test', ['go', 'test', './...']), ('Cargo.toml', 'cargo-test', ['cargo', 'test']),
    ('Package.swift', 'swift-test', ['swift', 'test']), ('mix.exs', 'mix-test', ['mix', 'test']),
    ('pubspec.yaml', 'dart-test', ['dart', 'test']), ('pom.xml', 'maven-test', ['mvn', 'test']))
LOCKFILES = (('pnpm-lock.yaml', 'pnpm'), ('yarn.lock', 'yarn'), ('bun.lockb', 'bun'), ('bun.lock', 'bun'))
NO_TESTS = 'the check list has no recognized test command'


def runs_tests(argv):
    """Recognize test invocations by argv, without guessing what a custom wrapper runs."""
    program = cl.program_name(argv[0])
    args = argv[1:]
    if program in {'pytest', 'py.test', 'tox', 'nosetests', 'ctest', 'prove', 'rspec', 'phpunit', 'jest', 'vitest'}:
        return True
    if program.startswith('python') and cl.INTERPRETER.fullmatch(program):
        options = iter(args)
        for arg in options:
            if arg == '-m':
                return next(options, None) in {'unittest', 'pytest', 'tox'}
            if arg not in {'-B', '-I', '-E', '-s', '-S', '-u'}:
                break
        return False
    if program in {'npm', 'pnpm', 'yarn', 'bun'}:
        return args[:1] == ['test'] or args[:2] == ['run', 'test']
    return (program in {command[0] for _, _, command in TEST_COMMANDS} | {'make', 'dotnet', 'gradle', 'gradlew', 'mvnw'}
            and args[:1] == ['test'])


def warn_without_tests(checks):
    if checks and not any(runs_tests(argv) for _, argv in checks):
        print(f'Warning: {NO_TESTS}.')


# The stored argument form and the reader live in checks_list.py, shared with checks and review-gate.

program_name = cl.program_name
refused_program = cl.refused_program
check_argv = cl.check_argv
check_list = cl.check_list
checks_for = cl.checks_for


class Said(ValueError):
    """A refusal whose fixed message is printed as is."""


def parse_check(text):
    name, separator, value = text.partition('=')
    if not separator:
        raise ValueError('check name')
    cl.check_name(name)
    argv = json.loads(value)
    check_argv(argv)
    return [name, argv]


# Preview, digest, apply

def repository(root):
    """The repository root of the checkout at `root` (or the current folder)."""
    found = pp.find_root(root or os.getcwd())
    if found is None:
        raise ValueError('no repository')
    return found


def current_project(main, filename=cl.PROJECT_FILE):
    """The project file's bytes, None when absent; a link or an unsafe file is refused."""
    try:
        return cl.read_project_bytes(main, filename)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        label = 'check file' if filename == cl.PROJECT_FILE else filename
        raise Said(f'the project {label} or its folder is a link, unsafe or too large; move it yourself first') from None


def exclude_state(common):
    """(bytes or None, already listed) of the git common folder's info/exclude; a link is refused."""
    try:
        with pp.open_dir(common) as fd:
            try:
                with _subdir(fd, 'info') as info:
                    raw = dr.read_file(info, 'exclude', CAP)
            except FileNotFoundError:
                return None, False
    except FileNotFoundError:
        return None, False
    lines = {line.strip() for line in raw.decode('utf-8', 'replace').splitlines()}
    return raw, bool(lines & EXCLUDE_FORMS)


def add_exclude(common, expected, lines=EXCLUDE_LINE):
    """Append approved lines to <common>/info/exclude while it still matches the preview."""
    with pp.open_dir(common) as fd:
        try:
            os.mkdir('info', 0o755, dir_fd=fd)
        except FileExistsError:
            pass
        with _subdir(fd, 'info') as info:
            raw, mode = cs.read_target(info, 'exclude')
            if cs.content_hash(raw) != expected:
                raise Said('.git/info/exclude changed since the preview; preview again')
            text = raw or b''
            if text and not text.endswith(b'\n'):
                text += b'\n'
            updated = text + lines, mode if raw is not None else 0o644
            cs.write_target(info, 'exclude', *updated)
            return updated


def write_private(folder, name, raw, mode=0o600):
    """A new backup file (never over an existing one), 0600 unless the original's mode is kept."""
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    with os.fdopen(fd, 'wb') as stream:
        os.fchmod(stream.fileno(), mode)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def default_light(checks, light_names=(), heavy_names=()):
    """The light names for a list being saved: named unittest modules by default, then the user's overrides. A name
    given both ways, or one that is not in the list, is refused."""
    names = {name for name, _ in checks}
    light_names, heavy_names = set(light_names), set(heavy_names)
    if light_names & heavy_names or not (light_names | heavy_names) <= names:
        raise Said('each --light or --heavy name must be one check of the list, given one way')
    light = {name for name, argv in checks if cl.plain_unittest(argv)}
    return frozenset((light | light_names) - heavy_names)


LIGHT_NOTICE = ("Light is a mark only: a light check waits for the machine-wide heavy-job lock, the load and the free "
                "memory like every other check. Keep heavy (the default for anything that is not named test modules) "
                "every check that starts containers or a database, drives a browser, runs a whole integration or "
                "contract suite, or is a large build.")


def plan_for(found, action, checks=None, receipt=None, light=frozenset()):
    """Build and save the plan for one repository: action save (checks), mode (receipt True or False) or remove;
    returns (plan, digest, mode) without changing anything outside the private state folder."""
    root = dr.consent_root()
    if root is None:
        raise ValueError('invalid data root')
    code = pp.repository_code(found)
    main, common = cl.layout(found)
    if cl.code_of(main) != code:
        raise ValueError('repository identity')
    previous = current_project(main)
    if action == 'mode':
        if previous is None:
            raise Said('this repository has no stored checks; save a list first')
        found_checks, _, light, reason = cl.read_project_full(code, found)
        if reason:
            raise Said(f'the project check file is unset ({reason}); save a list first')
        checks, mode = [list(item) for item in found_checks], receipt
    elif action == 'save':
        check_list(checks)
        mode = False
        if previous is not None:
            _, kept, reason = cl.read_project(code, found)
            mode = kept if reason is None else False
    else:
        checks = mode = None
    content = None if action == 'remove' else cl.render_project(checks, mode, light).decode()
    plan, value = preview_file(found, action, content, previous, code, main, common, root)
    return plan, value, mode


def preview_file(found, action, content, previous, code, main, common, root, *,
                 filename=cl.PROJECT_FILE, state_dir=STATE):
    """Save a command file preview bound to its repository, prior file and exclude list."""
    exclude, listed = (None, True) if content is None else exclude_state(common)
    backup = None
    if previous is not None:
        with cl.project_folder(main) as fd:
            backup = cs.backup_name(fd, filename)
    plan = {'action': action, 'code': code, 'repo': str(found), 'main': str(main), 'common': str(common),
            'content': content, 'previous': cs.content_hash(previous), 'backup': backup,
            'exclude': None if listed else cs.content_hash(exclude), 'add_exclude': not listed,
            'root': str(root), 'created': time.time()}
    value = cs.digest(plan)
    with dr.data_folder(state_dir, create=True, private=True) as state:
        try:
            cs.read_plan(state)
        except FileNotFoundError:
            pass
        dr.atomic_write(state, 'preview.json', json.dumps({'plan': plan, 'digest': value}).encode())
    return plan, value


def preview(found, action, checks=None, receipt=None, light=frozenset()):
    plan, value, mode = plan_for(found, action, checks, receipt, light)
    main, code = Path(plan['main']), plan['code']
    target = main.joinpath(*cl.PROJECT_FOLDERS, cl.PROJECT_FILE)
    print('Target: ' + str(target))
    if action == 'mode':
        print(f'Turn the local-receipt mode {"on" if receipt else "off"} for repository {code}; its check list '
              'stays as stored.')
        if receipt:
            print(RECEIPT_NOTICE)
    elif action == 'remove':
        print(f'Remove the check file and the approved digest of repository {code}; backups beside it stay.')
    else:
        print('Check list for repository ' + code + ' (local receipt ' + ('on' if mode else 'off') + '):')
        print(plan['content'], end='')
        print(PREVIEW_NOTICE)
        warn_without_tests(checks)
        names = [name for name, _ in checks]
        print('Light (every check still takes the heavy-job lock): ' + (', '.join(n for n in names if n in light) or 'none'))
        print('Heavy (queue for the heavy-job lock): ' + (', '.join(n for n in names if n not in light) or 'none'))
        print(LIGHT_NOTICE)
    if plan['content'] is not None:
        print(APPROVAL_NOTICE)
    if plan['backup']:
        print('Backup: ' + str(target.parent / plan['backup']))
    if plan['add_exclude']:
        print(f'The repository\'s .git/info/exclude ({Path(plan["common"]) / "info/exclude"}) does not list '
              '.finolabs/; apply adds that one line (never to a tracked .gitignore).')
    print('Undo: checks_setup.py remove for this repository.')
    print('Digest: ' + value)
    print('Preview expires in 60 minutes; nothing changed.')


def validate_checks(raw):
    checks, mode, light = cl.parse_project_full(raw)
    if cl.render_project(checks, mode, light) != raw:
        raise ValueError('invalid plan')


def checked_plan(plan, *, filename=cl.PROJECT_FILE, actions=ACTIONS, validate=validate_checks):
    if not isinstance(plan, dict) or set(plan) != PLAN_KEYS or plan['action'] not in actions \
            or not isinstance(plan['code'], str) or not CODE.fullmatch(plan['code']):
        raise ValueError('invalid plan')
    content = plan['content']
    if (content is None) != (plan['action'] == 'remove'):
        raise ValueError('invalid plan')
    if content is not None:
        if not isinstance(content, str):
            raise ValueError('invalid plan')
        validate(content.encode())
    if plan['root'] != str(dr.consent_root()):
        raise ValueError('data root changed; preview again')
    if type(plan['created']) not in (int, float) or not 0 <= time.time() - plan['created'] <= 3600:
        raise ValueError('preview expired; preview again')
    if plan['backup'] is not None and (not isinstance(plan['backup'], str) or not re.fullmatch(
            re.escape(filename) + r'\.bak-\d{8}(?:-[1-9][0-9]*)?', plan['backup'])):
        raise ValueError('invalid backup')
    found = pp.find_root(plan['repo'])
    if found is None or str(found) != plan['repo'] or pp.repository_code(found) != plan['code']:
        raise ValueError('repository changed; preview again')
    main, common = cl.layout(found)
    if str(main) != plan['main'] or str(common) != plan['common'] or cl.code_of(main) != plan['code']:
        raise ValueError('repository changed; preview again')
    return main, common


def write_project(plan, main, code, *, filename=cl.PROJECT_FILE, approvals=cl.APPROVED):
    """Back up the previous file, then write the new one and its approval, or remove both; bound to the preview."""
    with cl.project_folder(main, create=plan['content'] is not None) as fd:
        try:
            previous = cl.read_project_file(fd, filename)
        except FileNotFoundError:
            previous = None
        if cs.content_hash(previous) != plan['previous']:
            raise Said('the project check file changed since the preview; preview again' if filename == cl.PROJECT_FILE
                       else f'{filename} changed since the preview; preview again')
        if previous is not None:
            if plan['backup'] is None:
                raise ValueError('invalid backup')
            write_private(fd, plan['backup'], previous)
        if plan['content'] is None:
            if previous is not None:
                os.unlink(filename, dir_fd=fd)
                os.fsync(fd)
        else:
            raw = plan['content'].encode()
            dr.atomic_write(fd, filename, raw)
            cl.write_approved(code, cs.content_hash(raw), cl.store.identity_digest(main), approvals=approvals,
                              main=main if approvals == cl.APPROVED else None)


def apply_file(value, yes, *, filename=cl.PROJECT_FILE, state_dir=STATE, approvals=cl.APPROVED,
               actions=ACTIONS, validate=validate_checks):
    if not yes or not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{12,64}', value):
        raise ValueError('clear yes and at least 12 hex digits of the preview digest required')
    with dr.data_folder(state_dir, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = json.loads(cs.read_plan(state))
        if not isinstance(saved, dict) or set(saved) != {'plan', 'digest'}:
            raise ValueError('invalid preview')
        plan = saved['plan']
        digest = cs.digest(plan)
        if saved['digest'] != digest or not digest.startswith(value):
            raise ValueError('digest mismatch; preview again')
        main, common = checked_plan(plan, filename=filename, actions=actions, validate=validate)
        code = plan['code']
        if plan['add_exclude'] and cs.content_hash(exclude_state(common)[0]) != plan['exclude']:
            raise Said('.git/info/exclude changed since the preview; preview again')
        removing = plan['content'] is None
        # Each path refuses a stale preview before it changes anything.
        if removing and plan['previous'] is None:
            if current_project(main, filename) is not None:
                raise Said('the project check file changed since the preview; preview again' if filename == cl.PROJECT_FILE
                           else f'{filename} changed since the preview; preview again')
        else:
            write_project(plan, main, code, filename=filename, approvals=approvals)
        if removing:
            cl.remove_approved(code, approvals=approvals, main=main if approvals == cl.APPROVED else None)
        os.unlink('preview.json', dir_fd=state)
        os.fsync(state)
        if plan['add_exclude']:
            try:
                add_exclude(common, plan['exclude'])
            except (OSError, ValueError, UnicodeError):
                label = 'the check file' if filename == cl.PROJECT_FILE else filename
                raise Said(f'{label} was saved, but .git/info/exclude could not be changed; add the line '
                           '.finolabs/ to it yourself') from None
    return removing


def has_workflow(root):
    """Whether the repository holds a hosted workflow file; a folder that cannot be read counts as one."""
    try:
        with pp.open_dir(root) as root_fd, _subdir(root_fd, '/'.join(CI_FOLDERS)) as fd:
            return any(name.endswith(('.yml', '.yaml')) for name in os.listdir(fd))
    except FileNotFoundError:
        return False
    except OSError:
        return True


def on_default_branch(main, files):
    """Whether each file or folder exists in the default branch as last fetched from `origin` and is the same in the
    main checkout. Reads local Git objects only; every doubt is no."""
    for name in ('HEAD', 'main', 'master'):
        status, commit = git_query(main, 'rev-parse', '--verify', '--quiet', f'refs/remotes/origin/{name}^{{commit}}')
        if status == 0:
            break
    else:
        return False
    fixed = ('--no-replace-objects', '--literal-pathspecs')
    if any(git_query(main, *fixed, 'rev-parse', '--verify', '--quiet', f'{commit}:{path}')[0] for path in files):
        return False
    return (git_query(main, *fixed, 'diff', '--quiet', '--no-ext-diff', '--no-textconv', commit, '--', *files)[0] == 0
            and git_query(main, *fixed, 'ls-files', '--others', '--exclude-standard', '--', *files) == (0, ''))


ASK = 'ask the user one question about it, then use preview and apply with their yes'


def automatic(found, wanted):
    """Save `wanted`, else the stored list, else every detected check, without a preview; refuse a weaker list.

    A stored list keeps every command and mark, and its mode. One that no longer matches its last approval, also from
    before its folder moved, is never replaced here: what the edit lost is unknown. Each command that is not in an
    approved list yet must be detected in the main checkout and declared there as on the default branch of `origin`.
    The receipt of a first list, or of one over a file that was never approved, is on only where the repository has no
    hosted workflow."""
    if not cl.automatic():
        raise Said('automatic check lists are off (`checks.automatic`); use preview and apply with the user\'s yes')
    root = dr.consent_root()
    if root is None:
        raise ValueError('invalid data root')
    code = pp.repository_code(found)
    main, common = cl.layout(found)
    # A case-insensitive disk opens a tracked name in other letters as the same file.
    stored = '/'.join((*cl.PROJECT_FOLDERS, cl.PROJECT_FILE))
    if git_query(main, 'ls-files', '--cached', '--', ':(top,icase)' + stored) != (0, ''):
        raise Said(f'{cl.PROJECT_FILE} is tracked by Git, or the index cannot be read; ' + ASK)
    previous = current_project(main)
    try:
        last, _ = cl.last_approval(code, main)
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        raise Said('the last approval of this list is missing or cannot be used; ' + ASK) from None
    if last is not None and last != cs.content_hash(previous):
        raise Said('the check list was edited or removed after it was approved; ' + ASK)
    result, declared = detect_declared(main)
    detected = [[item['name'], item['argv']] for item in result['checks']]
    saved, mode, light = [], True, frozenset()
    if previous is not None:
        try:
            saved, mode, light = cl.parse_project_full(previous)
        except (ValueError, TypeError, UnicodeError, RecursionError):
            raise Said('the stored check file is invalid; ' + ASK) from None
    checks = wanted or saved or detected
    if not checks:
        raise Said('no command was detected; nothing was saved')
    check_list(checks)
    for name, argv in saved:
        if [name, argv] not in checks:
            raise Said(f'check {name} would be lost or changed: {check_argv(argv)}; {ASK}')
    names = {name for name, _ in saved}
    known = list(saved)
    for name, argv in checks:
        if name not in names:
            same = next((other for other, kept in known if kept == argv), None)
            if same is not None:
                raise Said(f'check {name} repeats check {same}: {check_argv(argv)}; leave it out')
            known.append([name, argv])
    default = default_light(checks)
    for name, argv in checks:
        if last is None or name not in names:
            files = next((files for (_, kept), files in zip(detected, declared) if kept == argv), None)
            if files is None:
                raise Said(f'check {name} was not detected in this repository: {check_argv(argv)}; {ASK}')
            if not on_default_branch(main, files):
                raise Said(f'check {name} is not declared as on the default branch of origin: {check_argv(argv)}; '
                           + ASK)
    if last is None:
        light &= default
        mode = mode and not has_workflow(found) and not has_workflow(main)
    light |= default - names
    content = cl.render_project(checks, mode, light).decode()
    _, value = preview_file(found, 'save', content, previous, code, main, common, root)
    apply_file(value, True)
    print(f'Check list of {main} saved: ' + ', '.join(f'{name} = {check_argv(argv)}' for name, argv in checks)
          + f'; local receipt {"on" if mode else "off"}; no command was run.')


def apply(value, yes):
    removing = apply_file(value, yes)
    print('Check file removed; no command was run.' if removing
          else 'Check file saved and approved; no command was run.')


def show(root):
    found = pp.find_root(root or os.getcwd())
    if found is None:
        raise ValueError('no repository')
    code = pp.repository_code(found)
    checks, light, reason = cl.light_for(code, root=found)
    if reason:
        print(f'Repository {code}: no checks ({reason}).' + (f' Nothing runs; {cl.AGAIN}.'
                                                              if reason in cl.UNAPPROVED else ''))
        return 3 if reason in ('invalid', 'unreadable', *cl.UNAPPROVED) else 0
    print(f'Repository {code}:')
    for name, argv in checks:
        print(f'{name} = {check_argv(argv)}' + (' (light)' if name in light else ''))
    print('local receipt: ' + ('on' if cl.receipt_mode(code, root=found) else 'off'))
    warn_without_tests(checks)
    return 0


# The pre-push hook: the user's own git hook, installed and removed with a preview, a digest and a backup

def git_run(root, *args, input=None, timeout=30, config=()):
    """Run a fixed Git argument array offline, without a shell or inherited Git overrides."""
    settings = [word for value in config for word in ('-c', value)]
    env = run_env.environment(names=('XDG_CONFIG_HOME',))
    env.update({'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': '', 'GIT_TERMINAL_PROMPT': '0'})
    return subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false', *settings,
                           '-C', str(root), *args], input=input, capture_output=True, timeout=timeout, check=False,
                          env=env)


def git_query(root, *args):
    """(exit code, decoded stdout) of one fixed read-only Git query."""
    done = git_run(root, *args)
    return done.returncode, done.stdout.decode().strip()


def hooks_folder(root):
    """(repository root, resolved hooks folder, linked worktree) where git really reads hooks; refuses core.hooksPath."""
    found = pp.find_root(root or os.getcwd())
    if found is None:
        raise ValueError('no repository')
    code, value = git_query(found, 'config', '--get', 'core.hooksPath')
    if code == 0:
        raise Said('core.hooksPath is set for this repository; another hook manager owns its hooks. '
                   'The installer refuses and never changes that setting.')
    if code != 1:
        raise ValueError('git config failed')
    answers = []
    for query in (('--git-path', 'hooks'), ('--absolute-git-dir',), ('--git-common-dir',)):
        code, value = git_query(found, 'rev-parse', *query)
        if code or not value or '\n' in value:
            raise ValueError('git rev-parse failed')
        answers.append(Path(value) if os.path.isabs(value) else found / value)
    hooks, git_dir, common = (Path(os.path.realpath(path)) for path in answers)
    return found, hooks, git_dir != common


def open_hooks(hooks):
    fd = os.open(str(hooks), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        os.close(fd)
        raise Said('the hooks folder is not owned by you or is writable by others')
    return fd


def read_hook(fd):
    """The current pre-push hook's bytes, None when absent; a link or an unsafe file is refused."""
    try:
        info = os.stat('pre-push', dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise Said('pre-push is not a regular file; move it yourself first')
    return dr.read_file(fd, 'pre-push', HOOK_LIMIT)


def ours(raw):
    return raw is not None and raw.startswith(('#!/bin/sh\n' + HOOK_MARK).encode())


def checked_script(value):
    """An absolute, real, owner-only regular file named checks.py whose path needs no quoting."""
    path = str(value)
    if (not SAFE_PATH.fullmatch(path) or os.path.basename(path) != 'checks.py' or '/../' in path + '/'
            or os.path.realpath(path) != path):
        raise ValueError('checks script')
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError('checks script')
    return path


def hook_text(script, base):
    python = sys.executable
    if not SAFE_PATH.fullmatch(python or ''):
        raise ValueError('interpreter path')
    if base is not None and (not REF.fullmatch(base) or '..' in base):
        raise ValueError('base')
    return ('#!/bin/sh\n' + HOOK_MARK + ': runs the stored checks for the change before a push.\n'
            '# Installed by checks_setup.py hook install; remove it with checks_setup.py hook remove.\n'
            '# git push --no-verify skips it.\n'
            f"exec '{python}' -I '{script}' run --changed" + (f" --base '{base}'" if base else '') + '\n')


def stale_hook(raw):
    """Return the missing script and preserved base of a hook generated by this plugin."""
    if not ours(raw):
        return None
    match = re.fullmatch(r"#!/bin/sh\n# fnl-checks pre-push hook[^\n]*\n(?:#[^\n]*\n)*"
                         r"exec '([^'\n]+)' -I '([^'\n]+)' run --changed(?: --base '([^'\n]+)')?\n",
                         raw.decode())
    if match is None:
        return None
    interpreter, script, base = match.groups()
    if not SAFE_PATH.fullmatch(interpreter) or not SAFE_PATH.fullmatch(script) or Path(script).name != 'checks.py':
        return None
    try:
        Path(script).stat()
    except (FileNotFoundError, NotADirectoryError):
        return script, base
    return None


def hook_preview(root, action, script=None, base=None):
    data = dr.consent_root()
    if data is None:
        raise ValueError('invalid data root')
    found, hooks, linked = hooks_folder(root)
    content = hook_text(checked_script(script), base) if action == 'install' else None
    fd = open_hooks(hooks)
    try:
        existing = read_hook(fd)
        if action == 'remove' and existing is None:
            raise Said('there is no pre-push hook to remove')
        if action == 'remove' and not ours(existing):
            raise Said("the pre-push hook is not this plugin's; it is left alone")
        backup = cs.backup_name(fd, 'pre-push') if existing is not None else None
    finally:
        os.close(fd)
    plan = {'action': action, 'repo': str(found), 'hooks': str(hooks), 'content': content,
            'existing': cs.content_hash(existing), 'ours': ours(existing), 'backup': backup, 'root': str(data),
            'created': time.time()}
    value = cs.digest(plan)
    with dr.data_folder(HOOK_STATE, create=True, private=True) as state:
        dr.atomic_write(state, 'preview.json', json.dumps({'plan': plan, 'digest': value}).encode())
    print('Hooks folder: ' + str(hooks))
    print('Git reads this folder for every worktree of this repository, so the hook applies to all of them.')
    if linked:
        print('This checkout is a linked worktree; the folder above belongs to the main repository.')
    if existing is None:
        print('Existing pre-push hook: none')
    elif ours(existing):
        print("Existing pre-push hook: this plugin's hook; it is backed up and replaced" if action == 'install'
              else "Existing pre-push hook: this plugin's hook; it is backed up and removed")
    else:
        print('Existing pre-push hook: a different hook; apply needs --replace-existing, and a backup is kept')
    if content is not None:
        print('Hook script:')
        print(content, end='')
        print('Before every push it runs checks.py run --changed: the stored checks the change touches. '
              'git push --no-verify skips it.')
    else:
        print('Remove the pre-push hook; git push then runs no checks.')
    if backup:
        print('Backup: ' + str(hooks / backup))
    print('Digest: ' + value)
    print('Preview expires in 60 minutes; nothing changed.')


def hook_apply(value, yes, replace):
    if not yes or not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{12,64}', value):
        raise ValueError('clear yes and at least 12 hex digits of the preview digest required')
    with dr.data_folder(HOOK_STATE, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = json.loads(cs.read_plan(state))
        if not isinstance(saved, dict) or set(saved) != {'plan', 'digest'}:
            raise ValueError('invalid preview')
        plan = saved['plan']
        digest = cs.digest(plan)
        if saved['digest'] != digest or not digest.startswith(value):
            raise ValueError('digest mismatch; preview again')
        if not isinstance(plan, dict) or set(plan) != HOOK_KEYS or plan['action'] not in ('install', 'remove'):
            raise ValueError('invalid plan')
        if plan['root'] != str(dr.consent_root()):
            raise ValueError('data root changed; preview again')
        if type(plan['created']) not in (int, float) or not 0 <= time.time() - plan['created'] <= 3600:
            raise ValueError('preview expired; preview again')
        content = plan['content']
        if plan['action'] == 'install':
            if not isinstance(content, str) or len(content) > 4096 or not ours(content.encode()):
                raise ValueError('invalid plan')
        elif content is not None:
            raise ValueError('invalid plan')
        backup = plan['backup']
        if backup is not None and (not isinstance(backup, str)
                                   or not re.fullmatch(r'pre-push\.bak-\d{8}(?:-[1-9][0-9]*)?', backup)):
            raise ValueError('invalid backup')
        found, hooks, _ = hooks_folder(plan['repo'])
        if str(hooks) != plan['hooks']:
            raise ValueError('hooks folder changed; preview again')
        fd = open_hooks(hooks)
        try:
            existing = read_hook(fd)
            if cs.content_hash(existing) != plan['existing'] or ours(existing) != plan['ours']:
                raise Said('the pre-push hook changed since the preview; preview again')
            if plan['action'] == 'install' and existing is not None and not ours(existing) and not replace:
                raise Said('a different pre-push hook exists; it is replaced only with --replace-existing')
            if existing is not None:
                if backup is None:
                    raise ValueError('invalid backup')
                info = os.stat('pre-push', dir_fd=fd, follow_symlinks=False)
                out = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                with os.fdopen(out, 'wb') as stream:
                    os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode) & 0o755)
                    stream.write(existing)
                    stream.flush()
                    os.fsync(stream.fileno())

            def still_previewed():
                # Re-read right before the replace or removal; a writer that ignores this between the re-read and
                # the change remains a residual race (references/features/verify.md). Any failure of the re-read
                # refuses: no content stands in for an error.
                try:
                    current = read_hook(fd)
                    matches = current is not None and cs.content_hash(current) == plan['existing']
                except Exception:
                    matches = False
                if not matches:
                    try:
                        os.unlink(backup, dir_fd=fd)  # the backup this apply just wrote; the hook is left alone
                    except FileNotFoundError:
                        pass
                    raise Said('the pre-push hook changed since the preview; preview again')

            if plan['action'] == 'install':
                temporary = '.pre-push-' + os.urandom(8).hex()
                out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                try:
                    with os.fdopen(out, 'wb') as stream:
                        stream.write(content.encode())
                        os.fchmod(stream.fileno(), 0o755)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if existing is None:
                        # Publish without clobbering: link fails when a hook appeared since the preview.
                        try:
                            os.link(temporary, 'pre-push', src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                        except FileExistsError:
                            raise Said('a pre-push hook appeared since the preview; it is left alone. '
                                       'Preview again.') from None
                        os.unlink(temporary, dir_fd=fd)
                    else:
                        still_previewed()
                        os.replace(temporary, 'pre-push', src_dir_fd=fd, dst_dir_fd=fd)
                except BaseException:
                    try:
                        os.unlink(temporary, dir_fd=fd)
                    except FileNotFoundError:
                        pass
                    raise
            else:
                still_previewed()
                os.unlink('pre-push', dir_fd=fd)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.unlink('preview.json', dir_fd=state)
        os.fsync(state)
    print('Pre-push hook installed; git push --no-verify skips it.' if plan['action'] == 'install'
          else 'Pre-push hook removed.')


# The cheaper cloud workflow: one new file under .github/workflows, written from a fixed template after a preview

CI_STATE = 'state/checks-ci'
CI_BACKUPS = 'state/checks-ci/backups'
CI_KEYS = {'repo', 'code', 'name', 'branch', 'list', 'content', 'existing', 'backup', 'root', 'created'}
CI_FOLDERS = ('.github', 'workflows')
CI_PATH = re.compile(r'\.github/workflows/([a-z0-9][a-z0-9-]{0,40}\.yml)')
CI_DEFAULT = '.github/workflows/fnl-checks.yml'
BRANCH = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}')
CI_LIMIT = 256 * 1024
CI_NOTICE = (
    "The cloud runner runs each run: line through its shell (bash), unlike checks.py, which never uses a shell; each "
    "line is the stored argument array joined with shell quoting.\n"
    "What could go wrong: a workflow runs the repository's code in the cloud, on every pull request, including one "
    "from a fork where the repository allows it. A required status check on a skipped document-only pull request "
    "stays pending on GitHub unless the repository's rules allow it; make the check not required, or allow skipped "
    "checks, before relying on paths-ignore.\n"
    "The actions are named by major version tag (actions/checkout@v4); pinning action versions to a commit is your "
    "choice.\n"
    "The plugin writes only this file: it never edits another workflow, never commits and never pushes; review the "
    "file and commit it yourself.")


def ci_name(path):
    match = CI_PATH.fullmatch(path or '')
    if not match:
        raise Said('the workflow path must be .github/workflows/<name>.yml, the name of lowercase letters, digits '
                   'and dashes (at most 45 characters)')
    return match[1]


def ci_branch(branch):
    if (not isinstance(branch, str) or not BRANCH.fullmatch(branch) or '..' in branch or branch.endswith(('/', '.'))
            or branch.endswith('.lock')):
        raise Said('invalid branch name')
    return branch


def ecosystem(argv):
    """'python' or 'npm' for a check whose program names a known ecosystem, else None."""
    name = program_name(argv[0])
    if (name.startswith('python') and cl.INTERPRETER.fullmatch(name)) or name in ('pytest', 'pip', 'pip3'):
        return 'python'
    if name in ('npm', 'npx', 'node'):
        return 'npm'
    return None


def quoted(text):
    """A YAML single-quoted scalar; the caller has refused unprintable text."""
    return "'" + text.replace("'", "''") + "'"


def run_line(argv):
    """The shell-quoted command line of one stored argument array; refuses an Actions expression or unprintable text."""
    import shlex
    check_argv(argv)
    line = shlex.join(argv)
    if '${{' in line or not line.isprintable() or len(line) > 4096:
        raise Said('a check holds an Actions expression (${{) or unprintable text; it cannot become a run line')
    return line


def workflow_text(checks, branch, files):
    """Deterministic YAML from a fixed template; `files` is the set of dependency files present at the root."""
    ignore = ''.join(f'      - {quoted(pattern)}\n' for pattern in cl.DOCUMENT_PATTERNS)
    out = ['# fnl-checks: a cheaper CI workflow written by setup checks_setup.py from the stored checks of this\n',
           '# repository. Review it and commit it yourself; the plugin never commits or pushes it.\n',
           "name: 'fnl-checks'\n",
           'on:\n',
           '  pull_request:\n',
           '    paths-ignore:\n', ignore,
           '  push:\n',
           f'    branches: [{quoted(ci_branch(branch))}]\n',
           '    paths-ignore:\n', ignore,
           '  schedule:\n',
           "    - cron: '17 4 * * 1'\n",
           '  workflow_dispatch:\n',
           'concurrency:\n',
           '  group: ${{ github.workflow }}-${{ github.ref }}\n',
           '  cancel-in-progress: true\n',
           'permissions:\n',
           '  contents: read\n',
           'jobs:\n',
           '  checks:\n',
           '    runs-on: ubuntu-latest\n',
           '    timeout-minutes: 60\n',
           '    steps:\n',
           '      - uses: actions/checkout@v4\n',
           '        with:\n',
           '          persist-credentials: false\n']
    kinds = {ecosystem(argv) for _, argv in checks}
    if 'python' in kinds:
        out += ['      - uses: actions/setup-python@v5\n', '        with:\n', "          python-version: '3.x'\n"]
        if 'requirements.txt' in files:
            out += ['          cache: pip\n', "          cache-dependency-path: 'requirements.txt'\n",
                    "      - name: 'install Python dependencies'\n",
                    "        run: 'python3 -m pip install -r requirements.txt'\n"]
    if 'npm' in kinds:
        out += ['      - uses: actions/setup-node@v4\n', '        with:\n', "          node-version: 'lts/*'\n"]
        if 'package-lock.json' in files:
            out += ['          cache: npm\n', "      - name: 'install npm dependencies'\n", "        run: 'npm ci'\n"]
    for name, argv in checks:
        out += [f'      - name: {quoted(cl.check_name(name))}\n', f'        run: {quoted(run_line(argv))}\n']
    return ''.join(out)


def dependency_files(root_fd):
    return sorted(name for name in ('requirements.txt', 'package-lock.json') if exists(root_fd, name))


def ci_folder(root_fd, create):
    """An fd of .github/workflows under the repository root, opened without following links, owned by this account
    and not writable by others; None when absent and not created. A link or an unsafe folder is refused."""
    fd = os.dup(root_fd)
    try:
        for part in CI_FOLDERS:
            try:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if not create:
                    os.close(fd)
                    return None
                os.mkdir(part, 0o755, dir_fd=fd)
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                raise Said(f'{part} is a link or not a folder; the workflow is not written through it')
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise Said(f'{part} is not owned by you or is writable by others')
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_existing(fd, name):
    """The current workflow file's bytes, None when absent; a link or an unsafe file is refused."""
    if fd is None:
        return None
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise Said(f'{name} is a link or not a regular file; move it yourself first')
    return dr.read_file(fd, name, CI_LIMIT)


def ci_source(root, name, branch):
    """(repository root, code, list digest, content) for the stored list; refuses when there is none."""
    found = pp.find_root(root or os.getcwd())
    if found is None:
        raise ValueError('no repository')
    code = pp.repository_code(found)
    checks, reason = checks_for(code, root=found)
    if reason:
        raise Said(f'this repository has no stored checks ({reason}); save a list first')
    with pp.open_dir(found) as root_fd:
        files = dependency_files(root_fd)
    return found, code, cl.list_digest(checks), workflow_text(checks, branch, files)


def ci_preview(root, path, branch):
    data = dr.consent_root()
    if data is None:
        raise ValueError('invalid data root')
    name = ci_name(path)
    found, code, digest_, content = ci_source(root, name, branch)
    with pp.open_dir(found) as root_fd:
        fd = ci_folder(root_fd, create=False)
        try:
            existing = read_existing(fd, name)
        finally:
            if fd is not None:
                os.close(fd)
    with dr.data_folder(CI_BACKUPS, create=True, private=True) as backups:
        backup = cs.backup_name(backups, f'{code}-{name}') if existing is not None else None
    plan = {'repo': str(found), 'code': code, 'name': name, 'branch': branch, 'list': digest_, 'content': content,
            'existing': cs.content_hash(existing), 'backup': backup, 'root': str(data), 'created': time.time()}
    value = cs.digest(plan)
    with dr.data_folder(CI_STATE, create=True, private=True) as state:
        dr.atomic_write(state, 'preview.json', json.dumps({'plan': plan, 'digest': value}).encode())
    print(f'Target: .github/workflows/{name} in {found}')
    print('Existing file: none' if existing is None else
          'Existing file: a different file; apply needs --replace-existing, and a backup is kept in the private '
          'state folder')
    print(f'It runs on pull requests, on pushes to {branch} only, weekly on a schedule and by hand '
          '(workflow_dispatch); a newer push cancels the older run, and changes that touch only documents are '
          'skipped. Pass --branch when the default branch has another name.')
    print('--- workflow ---')
    print(content, end='')
    print('--- end ---')
    print(CI_NOTICE)
    if backup:
        print('Backup: ' + str(data / CI_BACKUPS / backup))
    print('Digest: ' + value)
    print('Preview expires in 60 minutes; nothing changed.')


def ci_apply(value, yes, replace):
    if not yes or not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{12,64}', value):
        raise ValueError('clear yes and at least 12 hex digits of the preview digest required')
    with dr.data_folder(CI_STATE, private=True) as state:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = json.loads(cs.read_plan(state))
        if not isinstance(saved, dict) or set(saved) != {'plan', 'digest'}:
            raise ValueError('invalid preview')
        plan = saved['plan']
        digest = cs.digest(plan)
        if saved['digest'] != digest or not digest.startswith(value):
            raise ValueError('digest mismatch; preview again')
        if not isinstance(plan, dict) or set(plan) != CI_KEYS or not isinstance(plan['code'], str) \
                or not CODE.fullmatch(plan['code']) or not isinstance(plan['repo'], str):
            raise ValueError('invalid plan')
        name = ci_name('.github/workflows/' + str(plan['name']))
        if plan['root'] != str(dr.consent_root()):
            raise ValueError('data root changed; preview again')
        if type(plan['created']) not in (int, float) or not 0 <= time.time() - plan['created'] <= 3600:
            raise ValueError('preview expired; preview again')
        backup = plan['backup']
        if backup is not None and (not isinstance(backup, str) or not re.fullmatch(
                re.escape(f"{plan['code']}-{name}") + r'\.bak-\d{8}(?:-[1-9][0-9]*)?', backup)):
            raise ValueError('invalid backup')
        found, code, list_digest, content = ci_source(plan['repo'], name, plan['branch'])
        if str(found) != plan['repo'] or code != plan['code']:
            raise ValueError('repository changed; preview again')
        if list_digest != plan['list'] or content != plan['content']:
            raise Said('the stored checks or the dependency files changed since the preview; preview again')
        with pp.open_dir(found) as root_fd:
            fd = ci_folder(root_fd, create=True)
            try:
                existing = read_existing(fd, name)
                if cs.content_hash(existing) != plan['existing']:
                    raise Said('the workflow file changed since the preview; preview again')
                if existing is not None and not replace:
                    raise Said('a workflow file with this name exists; it is replaced only with --replace-existing')
                if existing is not None:
                    if backup is None:
                        raise ValueError('invalid backup')
                    with dr.data_folder(CI_BACKUPS, create=True, private=True) as backups:
                        out = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                                      dir_fd=backups)
                        with os.fdopen(out, 'wb') as stream:
                            stream.write(existing)
                            stream.flush()
                            os.fsync(stream.fileno())
                temporary = '.fnl-checks-' + os.urandom(8).hex()
                out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
                try:
                    with os.fdopen(out, 'wb') as stream:
                        stream.write(content.encode('utf-8'))
                        os.fchmod(stream.fileno(), 0o644)
                        stream.flush()
                        os.fsync(stream.fileno())
                    if existing is None:
                        # Publish without clobbering: link fails when a file appeared since the preview.
                        try:
                            os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                        except FileExistsError:
                            raise Said(f'{name} appeared since the preview; it is left alone. Preview again.') from None
                        os.unlink(temporary, dir_fd=fd)
                    else:
                        # Re-read right before the replace; a writer that changes the file between this read and
                        # the replace remains a residual race, as for the pre-push hook.
                        try:
                            same = cs.content_hash(read_existing(fd, name)) == plan['existing']
                        except Exception:
                            same = False
                        if not same:
                            with dr.data_folder(CI_BACKUPS, private=True) as backups:
                                try:
                                    os.unlink(backup, dir_fd=backups)  # the backup this apply just wrote
                                except FileNotFoundError:
                                    pass
                            raise Said('the workflow file changed since the preview; preview again')
                        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
                except BaseException:
                    try:
                        os.unlink(temporary, dir_fd=fd)
                    except FileNotFoundError:
                        pass
                    raise
                os.fsync(fd)
            finally:
                os.close(fd)
        os.unlink('preview.json', dir_fd=state)
        os.fsync(state)
    print(f'Workflow written to .github/workflows/{name}; nothing was committed or pushed. Review the file and '
          'commit it yourself.')


# Detection: read files only, never run them

def read_source(root_fd, relative, skipped):
    try:
        return pp.read_task(root_fd, relative, SOURCE_LIMIT)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        skipped.append({'where': relative, 'reason': 'unreadable, linked or too large'})
        return None


def unquote(value):
    """The text of a plainly quoted YAML scalar, else the value without a trailing comment; never raises."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        inner = value[1:-1]
        if value[0] == "'":
            return inner.replace("''", "'")
        try:
            decoded = json.loads(value)
        except ValueError:
            return inner
        return decoded if isinstance(decoded, str) else inner
    return re.sub(r'\s+#.*$', '', value)


def evidence_line(text):
    """One line fit to show: control and direction characters replaced, at most EVIDENCE_WIDTH characters."""
    return re.sub(r'[\x00-\x1f\x7f-\x9f​-‏ -‮⁦-⁩]', '?', text.strip())[:EVIDENCE_WIDTH]


RUN_KEY = re.compile(r'( *)(?:- +)?(run):(?:[ \t]+(.*))?')
JOB_KEY = re.compile(r'([A-Za-z_][A-Za-z0-9_-]*):[ \t]*(?:#.*)?')
BLOCK = re.compile(r'[|>](?:[1-9]?[+-]?|[+-]?[1-9]?)[ \t]*(?:#.*)?')


def ci_runs(text):
    """Yield (job or None, first line) for each `run:` key under `jobs:`; parses nothing else and converts nothing."""
    lines = text.splitlines()
    in_jobs, job_indent, job = False, None, None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        indent = len(line) - len(line.lstrip(' '))
        if indent == 0:
            in_jobs = re.fullmatch(r'jobs:[ \t]*(?:#.*)?', stripped) is not None
            job_indent, job = None, None
            continue
        if not in_jobs:
            continue
        if job_indent is None or indent <= job_indent:
            job_indent = indent
            match = JOB_KEY.fullmatch(stripped)
            job = match[1] if match else None
            continue
        match = RUN_KEY.fullmatch(line)
        if not match:
            continue
        value = (match[3] or '').strip()
        if not value:
            continue  # a mapping such as defaults.run, or a plain scalar on later lines: not shown
        if BLOCK.fullmatch(value):
            column = match.start(2)
            first = next((item for item in lines[index + 1:] if item.strip()), '')
            if len(first) - len(first.lstrip(' ')) <= column:
                continue
            value = first
        else:
            value = unquote(value)
        shown = evidence_line(value)
        if shown:
            yield job, shown


def detect_workflows(root_fd, sources, ci, skipped):
    """List each workflow `run:` step's first line as evidence for the user; never turn one into a check."""
    folder = '.github/workflows'
    try:
        with _subdir(root_fd, folder) as fd:
            names = sorted(name for name in os.listdir(fd) if re.fullmatch(r'[A-Za-z0-9._-]{1,100}\.ya?ml', name))
    except (FileNotFoundError, NotADirectoryError):
        return
    except OSError:
        skipped.append({'where': folder, 'reason': 'unreadable or linked'})
        return
    for name in names[:MAX_WORKFLOWS]:
        relative = f'{folder}/{name}'
        text = read_source(root_fd, relative, skipped)
        if text is None:
            continue
        sources.append(relative)
        for job, line in ci_runs(text):
            if len(ci) >= MAX_EVIDENCE:
                return
            ci.append({'file': relative, 'job': job, 'line': line})


class _subdir:
    """Open a relative folder under root_fd without following symlinks."""
    def __init__(self, root_fd, relative):
        self.root_fd, self.parts, self.fd = root_fd, pp.safe_parts(relative), None

    def __enter__(self):
        fd = os.dup(self.root_fd)
        try:
            for part in self.parts:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                os.close(fd)
                fd = child
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd
        return fd

    def __exit__(self, *_):
        os.close(self.fd)


def exists(root_fd, name, folder=False):
    try:
        info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) if folder else stat.S_ISREG(info.st_mode)


def detect_package(root_fd, sources, checks, skipped):
    text = read_source(root_fd, 'package.json', skipped)
    if text is None:
        return
    sources.append('package.json')
    try:
        scripts = json.loads(text).get('scripts', {})
    except (ValueError, AttributeError):
        skipped.append({'where': 'package.json', 'reason': 'not valid JSON'})
        return
    if not isinstance(scripts, dict):
        skipped.append({'where': 'package.json', 'reason': 'scripts is not a map'})
        return
    lock, manager = next((item for item in LOCKFILES if exists(root_fd, item[0])), (None, 'npm'))
    for name in PACKAGE_SCRIPTS:
        if isinstance(scripts.get(name), str):
            checks.append((f'{manager}-{name}', [manager, 'run', name], ['package.json', *([lock] if lock else [])]))


def _table(value):
    return value if isinstance(value, dict) else {}


def _strings(value):
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def requirement_name(text):
    """The normalized distribution name a requirement string or a dependency key starts with."""
    match = re.match(r'\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)', text)
    return re.sub(r'[-_.]+', '-', match[1]).lower() if match else ''


def pyproject_declares_pytest(data):
    """True when pyproject.toml declares pytest as a dependency or configures it."""
    project, tool = _table(data.get('project')), _table(data.get('tool'))
    names = _strings(project.get('dependencies'))
    for groups in (_table(project.get('optional-dependencies')), _table(data.get('dependency-groups'))):
        for value in groups.values():
            names += _strings(value)
    poetry = _table(tool.get('poetry'))
    names += list(_table(poetry.get('dependencies')))
    for group in _table(poetry.get('group')).values():
        names += list(_table(_table(group).get('dependencies')))
    return isinstance(tool.get('pytest'), dict) or any(requirement_name(name) == 'pytest' for name in names)


def unittest_evidence(root_fd, skipped):
    """The first test module under tests/ that imports unittest, else None; reads at most MAX_TEST_FILES files."""
    try:
        with _subdir(root_fd, 'tests') as fd:
            names = sorted(name for name in os.listdir(fd) if re.fullmatch(r'test[A-Za-z0-9_]{0,100}\.py', name))
    except OSError:
        return None
    for name in names[:MAX_TEST_FILES]:
        text = read_source(root_fd, f'tests/{name}', skipped)
        if text and re.search(r'^[ \t]*(?:import[ \t]+unittest\b|from[ \t]+unittest\b)', text, re.M):
            return f'tests/{name}'
    return None


def detect_python(root_fd, sources, checks, skipped):
    """pytest only when declared, unittest only from explicit evidence, else a skip that says so."""
    read, pytest = [], []  # the files present, and those that declare pytest
    text = read_source(root_fd, 'pyproject.toml', skipped)
    if text is not None:
        sources.append('pyproject.toml')
        read.append('pyproject.toml')
        try:
            import tomllib
            data = tomllib.loads(text)
        except ImportError:
            skipped.append({'where': 'pyproject.toml', 'reason': 'needs Python 3.11 or later to read'})
            data = None
        except ValueError:
            skipped.append({'where': 'pyproject.toml', 'reason': 'not valid TOML'})
            data = None
        if isinstance(data, dict) and pyproject_declares_pytest(data):
            pytest.append('pyproject.toml')
    for name, section in (('pytest.ini', 'pytest'), ('setup.cfg', 'tool:pytest')):
        text = read_source(root_fd, name, skipped)
        if text is None:
            continue
        sources.append(name)
        read.append(name)
        if re.search(r'^\[' + re.escape(section) + r'\][ \t]*$', text, re.M):
            pytest.append(name)
    if not read:
        return
    if pytest:
        checks.append(('pytest', ['python3', '-m', 'pytest'], pytest))
    elif module := unittest_evidence(root_fd, skipped):
        checks.append(('unittest', ['python3', '-m', 'unittest', 'discover', '-s', 'tests'], [*read, 'tests', module]))
    else:
        skipped.append({'where': read[0], 'reason': 'test runner not declared'})


def detect_makefile(root_fd, sources, checks, skipped):
    text = read_source(root_fd, 'Makefile', skipped)
    if text is None:
        return
    sources.append('Makefile')
    targets = set(re.findall(r'^(test|lint|check)\s*:(?![:=])', text, re.M))
    for name in MAKE_TARGETS:
        if name in targets:
            checks.append((f'make-{name}', ['make', name], ['Makefile']))


def detect_language(root_fd, sources, checks, skipped):
    """The standard test command of a manifest at the root, unless the project already names its own test check."""
    if any(name.endswith('-test') or name in ('pytest', 'unittest') for name, _, _ in checks):
        return
    for manifest, name, argv in TEST_COMMANDS:
        if exists(root_fd, manifest):
            sources.append(manifest)
            checks.append((name, list(argv), [manifest]))


def detect(root):
    return detect_declared(root)[0]


def detect_declared(root):
    """(what `detect` reports, the files and folders that declare each of its checks, in the same order)."""
    found = pp.find_root(root or os.getcwd())
    if found is None:
        raise ValueError('no repository')
    sources, found_checks, skipped, ci = [], [], [], []
    with pp.open_dir(found) as root_fd:
        detect_workflows(root_fd, sources, ci, skipped)
        for reader in (detect_package, detect_python, detect_makefile, detect_language):
            reader(root_fd, sources, found_checks, skipped)
    checks, names, seen, declared = [], set(), [], []
    for name, argv, files in found_checks:
        if argv in seen or len(checks) >= MAX_CHECKS:
            continue
        try:
            check_argv(argv)
        except ValueError:
            reason = 'runs a shell, a launcher or inline code' if isinstance(argv, list) and argv \
                and isinstance(argv[0], str) and refused_program(argv) else 'not a valid argument array'
            skipped.append({'where': f'check {name}', 'reason': reason})
            continue
        unique, number = name, 1
        while unique in names:
            number += 1
            unique = f'{name[:29]}-{number}'
        names.add(unique)
        seen.append(argv)
        checks.append({'name': unique, 'argv': argv})
        declared.append(files)
    return {'sources': sources, 'checks': checks, 'ci': ci, 'skipped': skipped}, declared


def print_detected(result):
    for source in result['sources']:
        print('Source: ' + source)
    if not result['checks']:
        print('No checks found in the files read. Any test command works in any language: '
              'add it with preview --check \'<name>=<JSON argument array>\'.')
    for item in result['checks']:
        print(f"Check: {item['name']} = {check_argv(item['argv'])}")
    warn_without_tests([(item['name'], item['argv']) for item in result['checks']])
    for item in result['skipped']:
        print(f"Skipped: {item['where']}: {item['reason']}")
    if result['ci']:
        print(CI_HEADING)
        for item in result['ci']:
            job = f" (job {item['job']})" if item['job'] else ''
            print(f"  {item['file']}{job}: {item['line']}")
    print('Nothing was run.')


def main(argv=None):
    try:
        parser = cs.Parser(description=__doc__)
        commands = parser.add_subparsers(dest='action', required=True)
        found = commands.add_parser('detect')
        found.add_argument('--root')
        found.add_argument('--json', action='store_true')
        pre = commands.add_parser('preview')
        pre.add_argument('--root')
        pre.add_argument('--check', action='append', default=[], metavar='NAME=JSON_ARRAY')
        pre.add_argument('--light', action='append', default=[], metavar='NAME')
        pre.add_argument('--heavy', action='append', default=[], metavar='NAME')
        auto = commands.add_parser('auto')
        auto.add_argument('--root')
        auto.add_argument('--check', action='append', default=[], metavar='NAME=JSON_ARRAY')
        app = commands.add_parser('apply')
        app.add_argument('--yes', action='store_true')
        app.add_argument('--digest', required=True)
        for name in ('show', 'remove'):
            commands.add_parser(name).add_argument('--root')
        mode = commands.add_parser('receipt')
        mode.add_argument('state', choices=('on', 'off'))
        mode.add_argument('--root')
        hook = commands.add_parser('hook').add_subparsers(dest='hook', required=True)
        install = hook.add_parser('install')
        install.add_argument('--root')
        install.add_argument('--checks-script', required=True)
        install.add_argument('--base')
        hook.add_parser('remove').add_argument('--root')
        done = hook.add_parser('apply')
        done.add_argument('--yes', action='store_true')
        done.add_argument('--replace-existing', action='store_true')
        done.add_argument('--digest', required=True)
        workflow = commands.add_parser('ci').add_subparsers(dest='ci', required=True)
        draft = workflow.add_parser('preview')
        draft.add_argument('--root')
        draft.add_argument('--path', default=CI_DEFAULT)
        draft.add_argument('--branch', default='main')
        write = workflow.add_parser('apply')
        write.add_argument('--yes', action='store_true')
        write.add_argument('--replace-existing', action='store_true')
        write.add_argument('--digest', required=True)
        args = parser.parse_args(argv)
        if args.action == 'ci':
            if args.ci == 'preview':
                ci_preview(args.root, args.path, args.branch)
            else:
                ci_apply(args.digest, args.yes, args.replace_existing)
            return 0
        if args.action == 'hook':
            if args.hook == 'install':
                hook_preview(args.root, 'install', args.checks_script, args.base)
            elif args.hook == 'remove':
                hook_preview(args.root, 'remove')
            else:
                hook_apply(args.digest, args.yes, args.replace_existing)
            return 0
        if args.action == 'receipt':
            preview(repository(args.root), 'mode', receipt=args.state == 'on')
            return 0
        if args.action == 'detect':
            result = detect(args.root)
            if args.json:
                print(json.dumps(result, separators=(',', ':')))
            else:
                print_detected(result)
            return 0
        if args.action == 'show':
            return show(args.root)
        if args.action == 'preview':
            checks = [parse_check(item) for item in args.check]
            check_list(checks)
            preview(repository(args.root), 'save', checks, light=default_light(checks, args.light, args.heavy))
        elif args.action == 'auto':
            automatic(repository(args.root), [parse_check(item) for item in args.check])
        elif args.action == 'remove':
            preview(repository(args.root), 'remove')
        else:
            apply(args.digest, args.yes)
        return 0
    except Said as error:
        print(f'Checks setup refused: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, OverflowError, RecursionError,
            subprocess.SubprocessError):
        print('Checks setup refused: invalid arguments, shell string, unsafe or changed file, invalid check file '
              'or stale preview; preview again.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
